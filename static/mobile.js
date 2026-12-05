/* 手机版交互：底部弹层、看板列切换。桌面端相关元素被 CSS 隐藏，脚本无副作用。 */
(function () {
  "use strict";

  // ---------------------------------------------------------------------------
  // 底部弹层（sheet）
  // ---------------------------------------------------------------------------
  var openSheet = null;
  var lastTrigger = null;

  function showSheet(sheet, trigger) {
    if (openSheet && openSheet !== sheet) {
      hideSheet(openSheet, true);
    }
    lastTrigger = trigger || null;
    sheet.hidden = false;
    // 强制回流，保证过渡动画生效
    void sheet.offsetWidth;
    sheet.classList.add("is-open");
    document.body.classList.add("sheet-open");
    openSheet = sheet;
    var focusTarget = sheet.querySelector(".m-sheet-panel");
    if (focusTarget) {
      focusTarget.focus({ preventScroll: true });
    }
  }

  function hideSheet(sheet, immediate) {
    sheet.classList.remove("is-open");
    document.body.classList.remove("sheet-open");
    if (openSheet === sheet) {
      openSheet = null;
    }
    var finish = function () {
      if (!sheet.classList.contains("is-open")) {
        sheet.hidden = true;
      }
    };
    if (immediate) {
      finish();
    } else {
      setTimeout(finish, 260);
    }
    if (lastTrigger && !immediate) {
      lastTrigger.focus({ preventScroll: true });
      lastTrigger = null;
    }
  }

  document.addEventListener("click", function (event) {
    var opener = event.target.closest("[data-sheet-open]");
    if (opener) {
      var sheet = document.getElementById(opener.getAttribute("data-sheet-open"));
      if (sheet) {
        event.preventDefault();
        showSheet(sheet, opener);
      }
      return;
    }
    var closer = event.target.closest("[data-sheet-close]");
    if (closer && openSheet) {
      event.preventDefault();
      hideSheet(openSheet);
    }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && openSheet) {
      hideSheet(openSheet);
    }
  });

  // 页面从缓存恢复（浏览器返回）时确保弹层关闭
  window.addEventListener("pageshow", function () {
    if (openSheet) {
      hideSheet(openSheet, true);
    }
  });

  // ---------------------------------------------------------------------------
  // 看板：顶部列标签 ⇄ 横向滑动的列
  // ---------------------------------------------------------------------------
  var tabsNav = document.querySelector("[data-board-tabs]");
  var kanban = document.querySelector("[data-board]");
  if (!tabsNav || !kanban) {
    return;
  }

  var tabs = Array.prototype.slice.call(tabsNav.querySelectorAll("[data-target]"));
  var columns = Array.prototype.slice.call(kanban.querySelectorAll(".kanban-column"));

  function paddingLeft() {
    return parseFloat(window.getComputedStyle(kanban).paddingLeft) || 0;
  }

  function setActive(status) {
    tabs.forEach(function (tab) {
      tab.classList.toggle("is-active", tab.getAttribute("data-target") === status);
    });
  }

  tabs.forEach(function (tab) {
    tab.addEventListener("click", function () {
      var status = tab.getAttribute("data-target");
      var column = kanban.querySelector('.kanban-column[data-status="' + status + '"]');
      if (!column) {
        return;
      }
      setActive(status);
      kanban.scrollTo({ left: column.offsetLeft - paddingLeft(), behavior: "smooth" });
    });
  });

  var scrollTimer = null;
  kanban.addEventListener(
    "scroll",
    function () {
      clearTimeout(scrollTimer);
      scrollTimer = setTimeout(function () {
        var left = kanban.scrollLeft + paddingLeft();
        var best = null;
        var bestDistance = Infinity;
        columns.forEach(function (column) {
          var distance = Math.abs(column.offsetLeft - left);
          if (distance < bestDistance) {
            bestDistance = distance;
            best = column;
          }
        });
        if (best) {
          setActive(best.getAttribute("data-status"));
        }
      }, 60);
    },
    { passive: true }
  );

  // board.js 更新列计数后，同步到顶部标签，并给变化的标签一个轻提示
  function syncCounts() {
    columns.forEach(function (column) {
      var status = column.getAttribute("data-status");
      var source = column.querySelector(".count");
      var target = tabsNav.querySelector('[data-tab-count="' + status + '"]');
      if (!source || !target) {
        return;
      }
      if (target.textContent !== source.textContent) {
        target.textContent = source.textContent;
        var tab = target.closest(".m-board-tab");
        if (tab) {
          tab.classList.remove("is-bumped");
          void tab.offsetWidth;
          tab.classList.add("is-bumped");
        }
      }
    });
  }

  if (window.MutationObserver) {
    new MutationObserver(syncCounts).observe(kanban, {
      childList: true,
      characterData: true,
      subtree: true
    });
  }
})();
