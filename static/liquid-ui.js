/* ==========================================================================
   ClassBoard · Spatial Liquid Glass 交互引擎 (liquid-ui.js · 60fps Mobile)
   能力：
     1. 顶部液态玻璃弹出层（切换班级 / 账号菜单，支持点击外部与 ESC 关闭）
     2. 流体液态玻璃滑块胶囊（.lg-nav-pills / .tabs / .segmented / .m-board-tabs / .m-tabbar）
     3. 通知页实时关键词筛选（#notice-quick-search，零刷新即时过滤）
     4. 全站 ⌘K / Ctrl+K / / 快捷搜索命令面板（与首页 home.js 无冲突协同）
     5. 悬浮液态玻璃 Toast 提示 + Flash 提示关闭按钮
     6. 手机端底部抽屉 60fps 下拉手势关闭（translate3d 硬件加速）
     7. 桌面鼠标悬停微镜面折射（触屏设备完全不注册监听，零开销）
     8. 悬浮返回顶部胶囊
   ========================================================================== */
(function () {
  "use strict";

  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var canHover = window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches;

  // ==========================================================================
  // 1. 悬浮液态玻璃 Toast
  // ==========================================================================
  var toastStack = null;
  function ensureToastStack() {
    if (toastStack) return toastStack;
    toastStack = document.createElement("div");
    toastStack.className = "lg-toast-stack";
    toastStack.setAttribute("aria-live", "polite");
    document.body.appendChild(toastStack);
    return toastStack;
  }

  function showToast(message, tone) {
    if (!message) return;
    var stack = ensureToastStack();
    var item = document.createElement("div");
    item.className = "lg-toast" + (tone ? " is-" + tone : "");
    var dot = document.createElement("span");
    dot.className = "lg-toast-dot";
    dot.setAttribute("aria-hidden", "true");
    var txt = document.createElement("span");
    txt.textContent = message;
    item.appendChild(dot);
    item.appendChild(txt);
    stack.appendChild(item);

    void item.offsetWidth;
    item.classList.add("is-show");

    setTimeout(function () {
      item.classList.remove("is-show");
      setTimeout(function () {
        if (item.parentNode) item.parentNode.removeChild(item);
      }, 240);
    }, 2000);
  }

  window.cbToast = showToast;

  document.addEventListener("click", function (event) {
    var copyBtn = event.target.closest("[data-copy]");
    if (copyBtn && copyBtn.getAttribute("data-copy")) {
      showToast("已复制到剪贴板", "success");
    }
    var themeBtn = event.target.closest("[data-theme-toggle]");
    if (themeBtn) {
      setTimeout(function () {
        var mode = document.documentElement.getAttribute("data-theme-mode");
        var map = { system: "外观：跟随系统", light: "外观：浅色模式", dark: "外观：深色模式" };
        if (map[mode]) showToast(map[mode]);
      }, 30);
    }
  });

  function enhanceFlashes() {
    var flashes = document.querySelectorAll(".flash");
    for (var i = 0; i < flashes.length; i += 1) {
      var el = flashes[i];
      if (el.querySelector(".flash-dismiss")) continue;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "flash-dismiss";
      btn.setAttribute("aria-label", "关闭提示");
      btn.textContent = "×";
      btn.addEventListener("click", (function (target) {
        return function () {
          target.classList.add("is-leaving");
          setTimeout(function () {
            if (target.parentNode) target.parentNode.removeChild(target);
          }, 200);
        };
      })(el));
      el.appendChild(btn);
    }
  }

  // ==========================================================================
  // 2. 顶部液态玻璃弹出层（切换班级 / 账号）
  // ==========================================================================
  function initPopovers() {
    var openPop = null;
    var openBtn = null;

    function closePop() {
      if (!openPop) return;
      var p = openPop;
      var b = openBtn;
      p.classList.remove("is-open");
      if (b) b.setAttribute("aria-expanded", "false");
      openPop = null;
      openBtn = null;
      setTimeout(function () {
        if (!p.classList.contains("is-open")) p.hidden = true;
      }, 180);
    }

    document.addEventListener("click", function (event) {
      var btn = event.target.closest("[data-pop-toggle]");
      if (btn) {
        event.preventDefault();
        event.stopPropagation();
        var id = btn.getAttribute("data-pop-toggle");
        var pop = document.getElementById(id);
        if (!pop) return;
        if (openPop === pop) {
          closePop();
          return;
        }
        closePop();
        pop.hidden = false;
        void pop.offsetWidth;
        pop.classList.add("is-open");
        btn.setAttribute("aria-expanded", "true");
        openPop = pop;
        openBtn = btn;
        return;
      }
      if (openPop && !event.target.closest(".lg-popover")) {
        closePop();
      }
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && openPop) {
        closePop();
      }
    });
  }

  // ==========================================================================
  // 3. 流体液态玻璃滑块胶囊
  // ==========================================================================
  var sliderGroups = [];

  function syncSlider(group, instant) {
    var container = group.container;
    var slider = group.slider;
    if (!container || !slider) return;

    var active = container.querySelector(group.activeSelector);
    if (!active || container.offsetParent === null) {
      slider.classList.remove("is-ready");
      return;
    }

    var cRect = container.getBoundingClientRect();
    var aRect = active.getBoundingClientRect();
    if (aRect.width <= 0 || aRect.height <= 0) {
      slider.classList.remove("is-ready");
      return;
    }

    var x = aRect.left - cRect.left - container.clientLeft + container.scrollLeft;
    var y = aRect.top - cRect.top - container.clientTop + container.scrollTop;

    if (instant) slider.classList.add("is-instant");
    slider.style.width = aRect.width.toFixed(1) + "px";
    slider.style.height = aRect.height.toFixed(1) + "px";
    slider.style.transform = "translate3d(" + x.toFixed(1) + "px," + y.toFixed(1) + "px,0)";
    slider.classList.add("is-ready");
    if (instant) {
      void slider.offsetWidth;
      slider.classList.remove("is-instant");
    }
  }

  function setupSliderContainer(container, activeSelector) {
    if (!container || container.getAttribute("data-lg-slider-init")) return;
    container.setAttribute("data-lg-slider-init", "1");
    container.classList.add("has-lg-slider");

    var slider = document.createElement("span");
    slider.className = "lg-slider";
    slider.setAttribute("aria-hidden", "true");
    container.insertBefore(slider, container.firstChild);

    var group = { container: container, slider: slider, activeSelector: activeSelector };
    sliderGroups.push(group);

    syncSlider(group, true);

    container.addEventListener("click", function () {
      requestAnimationFrame(function () {
        syncSlider(group, false);
      });
    });

    if (window.MutationObserver) {
      new MutationObserver(function () {
        requestAnimationFrame(function () {
          syncSlider(group, false);
        });
      }).observe(container, { attributes: true, subtree: true, attributeFilter: ["class"] });
    }
  }

  function initSliders() {
    var configs = [
      { sel: ".lg-nav-pills", active: ".lg-pill-link.is-active" },
      { sel: ".tabs", active: ".tab.is-active" },
      { sel: ".segmented", active: ".filter-chip.active" },
      { sel: ".m-board-tabs", active: ".m-board-tab.is-active" },
      { sel: ".m-tabbar", active: ".m-tab.is-active" }
    ];
    for (var i = 0; i < configs.length; i += 1) {
      var nodes = document.querySelectorAll(configs[i].sel);
      for (var j = 0; j < nodes.length; j += 1) {
        setupSliderContainer(nodes[j], configs[i].active);
      }
    }

    var resizeTimer = 0;
    window.addEventListener("resize", function () {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(function () {
        for (var k = 0; k < sliderGroups.length; k += 1) {
          syncSlider(sliderGroups[k], true);
        }
      }, 100);
    });
  }

  // ==========================================================================
  // 4. 通知页实时关键词筛选（#notice-quick-search）
  // ==========================================================================
  function initNoticeQuickSearch() {
    var input = document.getElementById("notice-quick-search");
    var list = document.querySelector("#notices .notice-list");
    if (!input || !list) return;

    var cards = Array.prototype.slice.call(list.querySelectorAll(".notice"));
    var emptyEl = null;

    input.addEventListener("input", function () {
      var kw = input.value.trim().toLowerCase();
      var shown = 0;
      for (var i = 0; i < cards.length; i += 1) {
        var text = (cards[i].textContent || "").toLowerCase();
        var match = !kw || text.indexOf(kw) !== -1;
        cards[i].style.display = match ? "" : "none";
        if (match) shown += 1;
      }
      if (!shown && kw) {
        if (!emptyEl) {
          emptyEl = document.createElement("div");
          emptyEl.className = "notice-quick-empty";
          list.appendChild(emptyEl);
        }
        emptyEl.textContent = "本页没有包含「" + input.value.trim() + "」的通知";
        emptyEl.style.display = "";
      } else if (emptyEl) {
        emptyEl.style.display = "none";
      }
    });
  }

  // ==========================================================================
  // 5. 桌面鼠标悬停微镜面折射（手机/触屏设备完全跳过，0 开销）
  // ==========================================================================
  var SPECULAR_SEL = ".hero, .panel, .class-tile, .report-card, .auth-card";
  function initSpecularSheen() {
    if (!canHover || reduceMotion) return;
    var activeCard = null;
    var rafId = 0;
    var pendingX = 0;
    var pendingY = 0;

    function flush() {
      rafId = 0;
      if (!activeCard) return;
      var rect = activeCard.getBoundingClientRect();
      activeCard.style.setProperty("--lg-mx", (pendingX - rect.left).toFixed(1) + "px");
      activeCard.style.setProperty("--lg-my", (pendingY - rect.top).toFixed(1) + "px");
    }

    document.addEventListener(
      "pointermove",
      function (event) {
        if (event.pointerType && event.pointerType !== "mouse") return;
        var card = event.target && event.target.closest ? event.target.closest(SPECULAR_SEL) : null;
        if (card !== activeCard) {
          if (activeCard) activeCard.classList.remove("is-lg-hover");
          activeCard = card;
          if (activeCard) activeCard.classList.add("is-lg-hover");
        }
        if (!activeCard) return;
        pendingX = event.clientX;
        pendingY = event.clientY;
        if (!rafId) rafId = requestAnimationFrame(flush);
      },
      { passive: true }
    );
  }

  // ==========================================================================
  // 6. 全站 ⌘K / Ctrl+K / / 快捷搜索命令面板（首页让位于 home.js）
  // ==========================================================================
  function initGlobalCommandPalette() {
    if (!document.body.classList.contains("layout-app")) return;
    if (document.querySelector('script[src*="home.js"]')) return;

    var overlay = null;
    var input = null;
    var results = null;
    var timer = 0;
    var selectedIdx = -1;

    var QUICK_ACTIONS = [
      { kind: "页面", title: "返回概览首页", sub: "查看近期截止与我的班级", url: "/" },
      { kind: "私密", title: "打开个人私密待办", sub: "仅自己可见的私人复习计划与备忘", url: "/personal" },
      { kind: "页面", title: "查看学习周报与学习节奏", sub: "复盘本周完成率、目标圆环与近 12 周趋势", url: "/report" },
      { kind: "操作", title: "加入新班级", sub: "输入班委分享的邀请码快速入班", url: "/classes/join" },
      { kind: "操作", title: "创建新班级", sub: "建立班级看板并生成邀请码", url: "/classes/new" },
      { kind: "账号", title: "修改登录密码", sub: "更新当前账号密码", url: "/account/password" }
    ];

    function buildPalette() {
      if (overlay) return overlay;
      overlay = document.createElement("div");
      overlay.className = "command-overlay";
      overlay.setAttribute("role", "dialog");
      overlay.setAttribute("aria-modal", "true");
      overlay.setAttribute("aria-label", "全站快捷搜索");
      overlay.innerHTML =
        '<div class="command-box">' +
        '  <div class="command-input">' +
        '    <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/></svg>' +
        '    <input type="search" placeholder="搜索通知、待办或班级，回车直达…" autocomplete="off">' +
        '    <kbd>ESC</kbd>' +
        '  </div>' +
        '  <div class="command-results"></div>' +
        '</div>';
      document.body.appendChild(overlay);
      input = overlay.querySelector("input");
      results = overlay.querySelector(".command-results");

      overlay.addEventListener("click", function (event) {
        if (event.target === overlay) closePalette();
      });

      input.addEventListener("input", function () {
        var q = input.value.trim();
        clearTimeout(timer);
        if (!q) {
          renderItems(QUICK_ACTIONS, "快捷直达");
          return;
        }
        timer = setTimeout(function () {
          searchRemote(q);
        }, 160);
      });

      input.addEventListener("keydown", function (event) {
        var items = results.querySelectorAll(".command-item");
        if (!items.length) return;
        if (event.key === "ArrowDown") {
          event.preventDefault();
          selectedIdx = (selectedIdx + 1) % items.length;
          updateSelection(items);
        } else if (event.key === "ArrowUp") {
          event.preventDefault();
          selectedIdx = (selectedIdx - 1 + items.length) % items.length;
          updateSelection(items);
        } else if (event.key === "Enter" && selectedIdx >= 0 && items[selectedIdx]) {
          event.preventDefault();
          items[selectedIdx].click();
        }
      });

      return overlay;
    }

    function updateSelection(items) {
      for (var i = 0; i < items.length; i += 1) {
        items[i].classList.toggle("is-selected", i === selectedIdx);
      }
    }

    function renderItems(list, heading) {
      results.innerHTML = "";
      selectedIdx = list.length ? 0 : -1;
      if (!list.length) {
        var empty = document.createElement("p");
        empty.className = "command-empty";
        empty.textContent = "没有找到相关通知、待办或班级";
        results.appendChild(empty);
        return;
      }
      if (heading) {
        var hd = document.createElement("div");
        hd.className = "command-section-title";
        hd.textContent = heading;
        results.appendChild(hd);
      }
      for (var i = 0; i < list.length; i += 1) {
        var row = list[i];
        var a = document.createElement("a");
        a.className = "command-item" + (i === 0 ? " is-selected" : "");
        a.href = row.url;

        var kind = document.createElement("span");
        kind.className = "command-kind";
        kind.textContent = row.kind || "结果";
        var title = document.createElement("span");
        title.className = "command-title";
        title.textContent = row.title || "";
        var sub = document.createElement("span");
        sub.className = "command-sub";
        sub.textContent = row.sub || "";

        a.appendChild(kind);
        a.appendChild(title);
        a.appendChild(sub);
        results.appendChild(a);
      }
    }

    function searchRemote(q) {
      results.innerHTML = '<p class="command-empty">搜索中…</p>';
      fetch("/api/search?q=" + encodeURIComponent(q), { credentials: "same-origin" })
        .then(function (res) {
          if (!res.ok) throw new Error("HTTP " + res.status);
          return res.json();
        })
        .then(function (data) {
          var rows = [];
          var classes = (data && data.classes) || [];
          var notices = (data && data.notices) || [];
          var todos = (data && data.todos) || [];
          for (var i = 0; i < classes.length; i += 1) {
            rows.push({ kind: "班级", title: classes[i].name, sub: classes[i].semester || "", url: classes[i].url });
          }
          for (var j = 0; j < notices.length; j += 1) {
            rows.push({ kind: "通知", title: notices[j].title, sub: notices[j].class_name || "", url: notices[j].url });
          }
          for (var k = 0; k < todos.length; k += 1) {
            rows.push({ kind: "待办", title: todos[k].title, sub: todos[k].class_name || "", url: todos[k].url });
          }
          renderItems(rows, rows.length ? "搜索结果" : "");
        })
        .catch(function () {
          results.innerHTML = '<p class="command-empty">搜索暂不可用，请稍后重试</p>';
        });
    }

    function openPalette() {
      buildPalette();
      overlay.classList.add("is-open");
      input.value = "";
      renderItems(QUICK_ACTIONS, "快捷直达");
      setTimeout(function () {
        input.focus();
      }, 20);
    }

    function closePalette() {
      if (overlay) overlay.classList.remove("is-open");
    }

    document.addEventListener("click", function (event) {
      var trigger = event.target.closest("[data-command-open]");
      if (trigger) {
        event.preventDefault();
        openPalette();
      }
    });

    document.addEventListener("keydown", function (event) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        if (overlay && overlay.classList.contains("is-open")) closePalette();
        else openPalette();
        return;
      }
      if (event.key === "Escape" && overlay && overlay.classList.contains("is-open")) {
        closePalette();
        return;
      }
      if (event.key === "/" && !event.metaKey && !event.ctrlKey && !event.altKey) {
        var tag = (event.target && event.target.tagName) || "";
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (event.target && event.target.isContentEditable)) {
          return;
        }
        event.preventDefault();
        openPalette();
      }
    });
  }

  // ==========================================================================
  // 7. 手机端底抽屉 60fps 下拉手势关闭（translate3d）
  // ==========================================================================
  function initSheetSwipeDismiss() {
    var sheets = document.querySelectorAll(".m-sheet");
    for (var i = 0; i < sheets.length; i += 1) {
      (function (sheet) {
        var panel = sheet.querySelector(".m-sheet-panel");
        var backdrop = sheet.querySelector(".m-sheet-backdrop");
        if (!panel) return;

        var startY = 0;
        var deltaY = 0;
        var dragging = false;

        panel.addEventListener(
          "touchstart",
          function (e) {
            if (!sheet.classList.contains("is-open") || e.touches.length !== 1) return;
            if (panel.scrollTop > 2) return;
            startY = e.touches[0].clientY;
            deltaY = 0;
            dragging = true;
          },
          { passive: true }
        );

        panel.addEventListener(
          "touchmove",
          function (e) {
            if (!dragging) return;
            var dy = e.touches[0].clientY - startY;
            if (dy <= 0) {
              deltaY = 0;
              return;
            }
            deltaY = dy;
            panel.classList.add("is-dragging");
            panel.style.transform = "translate3d(0," + dy.toFixed(1) + "px,0)";
            if (backdrop) {
              backdrop.style.opacity = Math.max(0.15, 1 - dy / 320).toFixed(2);
            }
          },
          { passive: true }
        );

        function endDrag() {
          if (!dragging) return;
          dragging = false;
          panel.classList.remove("is-dragging");
          panel.style.transform = "";
          if (backdrop) backdrop.style.opacity = "";
          if (deltaY > 82) {
            var closer = sheet.querySelector("[data-sheet-close]");
            if (closer) closer.click();
          }
          deltaY = 0;
        }

        panel.addEventListener("touchend", endDrag, { passive: true });
        panel.addEventListener("touchcancel", endDrag, { passive: true });
      })(sheets[i]);
    }
  }

  // ==========================================================================
  // 8. 返回顶部悬浮胶囊（被动监听 + 仅变化时写 DOM）
  // ==========================================================================
  function initBackTop() {
    var backBtn = document.createElement("button");
    backBtn.type = "button";
    backBtn.className = "lg-backtop";
    backBtn.setAttribute("aria-label", "返回顶部");
    backBtn.title = "返回顶部";
    backBtn.innerHTML =
      '<svg viewBox="0 0 16 16" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 13V3.5M3.5 7.5 8 3l4.5 4.5"/></svg>';
    document.body.appendChild(backBtn);

    backBtn.addEventListener("click", function () {
      window.scrollTo({ top: 0, behavior: reduceMotion ? "auto" : "smooth" });
    });

    var visible = false;
    var ticking = false;
    window.addEventListener(
      "scroll",
      function () {
        if (ticking) return;
        ticking = true;
        requestAnimationFrame(function () {
          ticking = false;
          var shouldShow = (window.scrollY || window.pageYOffset || 0) > 480;
          if (shouldShow !== visible) {
            visible = shouldShow;
            backBtn.classList.toggle("is-visible", visible);
          }
        });
      },
      { passive: true }
    );
  }

  // ==========================================================================
  // 8b. 学习节奏交互视图（今日目标圆环 + 虚线目标基准 + 悬停/触控跟手滑查）
  // ==========================================================================
  function initRhythmWidget() {
    var panel = document.querySelector("[data-rhythm-panel]");
    if (!panel) return;
    var jsonEl = panel.querySelector("[data-rhythm-json]");
    var stage = panel.querySelector("[data-rhythm-stage]");
    var readout = panel.querySelector("[data-rhythm-readout]");
    var subtitle = panel.querySelector("[data-rhythm-subtitle]");
    var weekEl = panel.querySelector("[data-rhythm-week]");
    var m30El = panel.querySelector("[data-rhythm-m30]");
    var goalBtn = panel.querySelector("[data-rhythm-goal-btn]");
    var ringEl = panel.querySelector("[data-rhythm-ring]");
    var pctEl = panel.querySelector("[data-rhythm-pct]");
    var goalTextEl = panel.querySelector("[data-rhythm-goal-text]");
    if (!jsonEl || !stage) return;

    var days = [];
    try {
      days = JSON.parse(jsonEl.textContent || "[]");
    } catch (e) {
      days = [];
    }
    if (!days.length) return;

    var todayIso = panel.getAttribute("data-today") || days[days.length - 1].date;
    var WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"];
    var GOAL_PRESETS = [1, 2, 3, 5];
    var GOAL_KEY = "cb.daily_goal";
    var RING_CIRC = 119.38;
    var currentMode = "7d";

    function readGoal() {
      try {
        var v = parseInt(localStorage.getItem(GOAL_KEY), 10);
        if (GOAL_PRESETS.indexOf(v) !== -1) return v;
      } catch (e) {}
      return 2;
    }

    function writeGoal(v) {
      try {
        localStorage.setItem(GOAL_KEY, String(v));
      } catch (e) {}
    }

    var dailyGoal = readGoal();

    function parseParts(iso) {
      var p = (iso || "").split("-");
      return { y: parseInt(p[0], 10) || 2026, m: parseInt(p[1], 10) || 1, d: parseInt(p[2], 10) || 1 };
    }

    function fmtCN(iso) {
      var p = parseParts(iso);
      return p.m + "月" + p.d + "日" + (iso === todayIso ? "（今天）" : "");
    }

    function fmtShort(iso) {
      var p = parseParts(iso);
      return p.m + "/" + p.d;
    }

    var todayIdx = days.length - 1;
    for (var i = 0; i < days.length; i += 1) {
      if (days[i].date === todayIso) {
        todayIdx = i;
        break;
      }
    }
    var todayCount = (days[todayIdx] && days[todayIdx].count) || 0;

    // 汇总：本周完成 & 近 30 天活跃天数
    var weekStartIdx = Math.floor(todayIdx / 7) * 7;
    var thisWeekSum = 0;
    for (var w = weekStartIdx; w <= todayIdx; w += 1) {
      thisWeekSum += days[w].count || 0;
    }
    var m30Start = Math.max(0, todayIdx - 29);
    var m30Active = 0;
    for (var m = m30Start; m <= todayIdx; m += 1) {
      if ((days[m].count || 0) > 0) m30Active += 1;
    }
    if (weekEl) weekEl.innerHTML = thisWeekSum + "<em>项</em>";
    if (m30El) m30El.innerHTML = m30Active + "<em>天</em>";

    function updateGoalRing() {
      var ratio = Math.min(1, todayCount / Math.max(1, dailyGoal));
      var pct = Math.round(ratio * 100);
      if (ringEl) {
        ringEl.style.strokeDashoffset = (RING_CIRC * (1 - ratio)).toFixed(2);
      }
      if (pctEl) pctEl.textContent = pct + "%";
      if (goalBtn) goalBtn.classList.toggle("is-complete", todayCount >= dailyGoal);
      if (goalTextEl) {
        goalTextEl.textContent =
          todayCount >= dailyGoal
            ? "已达成 " + todayCount + " / " + dailyGoal + " 项 · 点此调目标"
            : "已完成 " + todayCount + " / " + dailyGoal + " 项 · 点此调目标";
      }
    }

    if (goalBtn) {
      goalBtn.addEventListener("click", function () {
        var idx = GOAL_PRESETS.indexOf(dailyGoal);
        dailyGoal = GOAL_PRESETS[(idx + 1) % GOAL_PRESETS.length];
        writeGoal(dailyGoal);
        updateGoalRing();
        showToast("每日目标已设为 " + dailyGoal + " 项", "success");
        if (currentMode === "7d") render7d();
      });
    }

    function setReadout(text) {
      if (readout) readout.textContent = text;
    }

    // 通用手势滑查 + 桌面悬停联动（像 Apple 健康柱状图一样跟手）
    function attachScrub(container, itemSelector, onActivate) {
      var lastActive = null;
      function activate(el) {
        if (!el || el === lastActive || el.disabled) return;
        lastActive = el;
        var all = container.querySelectorAll(itemSelector);
        for (var k = 0; k < all.length; k += 1) all[k].classList.remove("is-selected");
        el.classList.add("is-selected");
        onActivate(el);
      }

      container.addEventListener("click", function (e) {
        var el = e.target.closest(itemSelector);
        if (el) activate(el);
      });

      if (canHover) {
        container.addEventListener("pointerover", function (e) {
          if (e.pointerType && e.pointerType !== "mouse") return;
          var el = e.target.closest(itemSelector);
          if (el) activate(el);
        });
      }

      container.addEventListener(
        "touchmove",
        function (e) {
          if (!e.touches || !e.touches.length) return;
          var t = e.touches[0];
          var hit = document.elementFromPoint(t.clientX, t.clientY);
          var el = hit && hit.closest ? hit.closest(itemSelector) : null;
          if (el && container.contains(el)) activate(el);
        },
        { passive: true }
      );
    }

    function render7d() {
      var slice = days.slice(Math.max(0, todayIdx - 6), todayIdx + 1);
      var total = 0;
      var maxVal = Math.max(dailyGoal, 1);
      for (var i = 0; i < slice.length; i += 1) {
        var c = slice[i].count || 0;
        total += c;
        if (c > maxVal) maxVal = c;
      }
      if (subtitle) subtitle.textContent = "近 7 天累计完成 " + total + " 项 · 滑动可探查";

      var wrap = document.createElement("div");
      wrap.className = "rhythm-bars";

      // 目标虚线基准
      var goalPct = Math.min(92, Math.max(18, Math.round((dailyGoal / maxVal) * 82)));
      var goalLine = document.createElement("div");
      goalLine.className = "rhythm-goal-line";
      goalLine.style.bottom = (36 + Math.round((goalPct / 100) * 82)) + "px";
      goalLine.innerHTML = '<span class="rhythm-goal-tag">目标 ' + dailyGoal + "</span>";
      wrap.appendChild(goalLine);

      for (var j = 0; j < slice.length; j += 1) {
        var item = slice[j];
        var idxInAll = Math.max(0, todayIdx - 6) + j;
        var count = item.count || 0;
        var pct = count > 0 ? Math.max(18, Math.round((count / maxVal) * 100)) : 7;
        var isToday = item.date === todayIso;
        var hitGoal = count >= dailyGoal;
        var wd = WEEKDAYS[idxInAll % 7];

        var col = document.createElement("button");
        col.type = "button";
        col.className =
          "rhythm-col" +
          (count > 0 ? " has-data" : "") +
          (hitGoal ? " is-goal-hit" : "") +
          (isToday ? " is-today is-selected" : "");
        col.setAttribute(
          "data-rhythm-msg",
          fmtCN(item.date) + " · 完成 " + count + " 项" + (hitGoal ? "（已达标）" : "")
        );
        col.innerHTML =
          '<span class="rhythm-val">' + count + "</span>" +
          '<span class="rhythm-track"><i class="rhythm-fill" style="--bar-h:' + pct + "%;--bar-delay:" + (j * 28) + 'ms"></i></span>' +
          '<span class="rhythm-lbl"><strong>' + (isToday ? "今天" : "周" + wd) + "</strong><small>" + fmtShort(item.date) + "</small></span>";
        wrap.appendChild(col);
      }

      attachScrub(wrap, ".rhythm-col", function (el) {
        setReadout(el.getAttribute("data-rhythm-msg") || "");
      });

      stage.innerHTML = "";
      stage.appendChild(wrap);
      var todayItem = slice[slice.length - 1];
      var tCnt = todayItem.count || 0;
      setReadout(fmtCN(todayItem.date) + " · 完成 " + tCnt + " 项" + (tCnt >= dailyGoal ? "（已达标）" : ""));
    }

    function render28d() {
      var startIdx = Math.max(0, days.length - 28);
      var slice = days.slice(startIdx);
      var total = 0;
      var active = 0;
      for (var i = 0; i < slice.length; i += 1) {
        if (slice[i].date <= todayIso) {
          var c = slice[i].count || 0;
          total += c;
          if (c > 0) active += 1;
        }
      }
      if (subtitle) subtitle.textContent = "近 4 周完成 " + total + " 项 · 活跃 " + active + " 天";

      var frag = document.createDocumentFragment();
      var hd = document.createElement("div");
      hd.className = "rhythm-cal-weekdays";
      for (var w = 0; w < 7; w += 1) {
        var sp = document.createElement("span");
        sp.textContent = WEEKDAYS[w];
        hd.appendChild(sp);
      }
      frag.appendChild(hd);

      var grid = document.createElement("div");
      grid.className = "rhythm-cal-grid";
      for (var j = 0; j < slice.length; j += 1) {
        var item = slice[j];
        var isFuture = item.date > todayIso;
        var isToday = item.date === todayIso;
        var count = item.count || 0;
        var parts = parseParts(item.date);
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className =
          "rhythm-cal-cell lvl-" + (isFuture ? 0 : item.level || 0) +
          (isFuture ? " is-future" : "") +
          (isToday ? " is-today is-selected" : "");
        btn.style.setProperty("--bar-delay", Math.min(200, j * 8) + "ms");
        if (isFuture) btn.disabled = true;
        btn.setAttribute("data-rhythm-msg", fmtCN(item.date) + " · 完成 " + count + " 项任务");
        btn.innerHTML =
          "<strong>" + (parts.d === 1 ? parts.m + "月" : parts.d) + "</strong>" +
          (count > 0 ? "<small>" + count + "项</small>" : "");
        grid.appendChild(btn);
      }

      attachScrub(grid, ".rhythm-cal-cell", function (el) {
        setReadout(el.getAttribute("data-rhythm-msg") || "");
      });

      frag.appendChild(grid);
      stage.innerHTML = "";
      stage.appendChild(frag);
      setReadout(fmtCN(days[todayIdx].date) + " · 完成 " + todayCount + " 项任务");
    }

    function render12w() {
      var weeks = [];
      var grandTotal = 0;
      var maxWeek = 1;
      for (var w = 0; w < days.length; w += 7) {
        var chunk = days.slice(w, w + 7);
        if (!chunk.length) continue;
        var sum = 0;
        for (var k = 0; k < chunk.length; k += 1) {
          if (chunk[k].date <= todayIso) sum += chunk[k].count || 0;
        }
        grandTotal += sum;
        if (sum > maxWeek) maxWeek = sum;
        weeks.push({
          start: chunk[0].date,
          end: chunk[chunk.length - 1].date,
          sum: sum,
          isCurrent: w <= todayIdx && todayIdx < w + 7
        });
      }
      if (subtitle) subtitle.textContent = "近 " + weeks.length + " 周累计完成 " + grandTotal + " 项";

      var wrap = document.createElement("div");
      wrap.className = "rhythm-bars is-12w";
      for (var i = 0; i < weeks.length; i += 1) {
        var wk = weeks[i];
        var pct = wk.sum > 0 ? Math.max(16, Math.round((wk.sum / maxWeek) * 100)) : 7;
        var col = document.createElement("button");
        col.type = "button";
        col.className = "rhythm-col" + (wk.sum > 0 ? " has-data" : "") + (wk.isCurrent ? " is-today is-selected" : "");
        col.setAttribute(
          "data-rhythm-msg",
          fmtShort(wk.start) + " ~ " + fmtShort(wk.end) + (wk.isCurrent ? "（本周）" : "") + " · 完成 " + wk.sum + " 项"
        );
        var labelMain = wk.isCurrent ? "本周" : (i % 2 === 0 ? fmtShort(wk.start) : "");
        col.innerHTML =
          '<span class="rhythm-val">' + (wk.sum > 0 ? wk.sum : "") + "</span>" +
          '<span class="rhythm-track"><i class="rhythm-fill" style="--bar-h:' + pct + "%;--bar-delay:" + (i * 20) + 'ms"></i></span>' +
          '<span class="rhythm-lbl"><strong>' + labelMain + "</strong></span>";
        wrap.appendChild(col);
      }

      attachScrub(wrap, ".rhythm-col", function (el) {
        setReadout(el.getAttribute("data-rhythm-msg") || "");
      });

      stage.innerHTML = "";
      stage.appendChild(wrap);
      var cur = weeks[weeks.length - 1];
      setReadout(fmtShort(cur.start) + " ~ " + fmtShort(cur.end) + "（本周）· 完成 " + cur.sum + " 项");
    }

    function switchMode(mode) {
      currentMode = mode;
      stage.classList.add("is-swapping");
      setTimeout(function () {
        if (mode === "28d") render28d();
        else if (mode === "12w") render12w();
        else render7d();
        requestAnimationFrame(function () {
          stage.classList.remove("is-swapping");
        });
      }, 95);
    }

    var modeButtons = panel.querySelectorAll("[data-rhythm-mode]");
    for (var b = 0; b < modeButtons.length; b += 1) {
      modeButtons[b].addEventListener("click", function () {
        var mode = this.getAttribute("data-rhythm-mode");
        if (mode === currentMode) return;
        for (var x = 0; x < modeButtons.length; x += 1) {
          var active = modeButtons[x] === this;
          modeButtons[x].classList.toggle("active", active);
          modeButtons[x].setAttribute("aria-selected", active ? "true" : "false");
        }
        switchMode(mode);
      });
    }

    requestAnimationFrame(updateGoalRing);
    render7d();
  }

  // ==========================================================================
  // 9. 个人私密待办（仅本人可见，支持一键循环状态、筛选、新增与删除）
  // ==========================================================================
  function initPersonalTodos() {
    var panel = document.querySelector("[data-personal-panel]");
    if (!panel) return;
    var jsonEl = panel.querySelector("[data-pt-json]");
    var form = panel.querySelector("[data-pt-form]");
    var listEl = panel.querySelector("[data-pt-list]");
    var emptyEl = panel.querySelector("[data-pt-empty]");
    var filterBtns = panel.querySelectorAll("[data-pt-filter]");
    if (!listEl) return;

    var items = [];
    try {
      items = JSON.parse((jsonEl && jsonEl.textContent) || "[]");
    } catch (e) {
      items = [];
    }
    var filterMode = "open";

    function postJSON(url, payload) {
      return fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload || {})
      }).then(function (res) {
        return res.json().then(function (data) {
          if (!res.ok || !data.ok) throw new Error((data && data.error) || "操作失败");
          return data;
        });
      });
    }

    function sortItems() {
      var sRank = { doing: 0, todo: 1, done: 2 };
      var pRank = { high: 0, normal: 1, low: 2 };
      items.sort(function (a, b) {
        var ds = (sRank[a.status] || 1) - (sRank[b.status] || 1);
        if (ds !== 0) return ds;
        var dp = (pRank[a.priority] || 1) - (pRank[b.priority] || 1);
        if (dp !== 0) return dp;
        if (a.due_date && !b.due_date) return -1;
        if (!a.due_date && b.due_date) return 1;
        if (a.due_date && b.due_date && a.due_date !== b.due_date) {
          return a.due_date < b.due_date ? -1 : 1;
        }
        return (b.id || 0) - (a.id || 0);
      });
    }

    function statusSymbol(status) {
      if (status === "done") return "✓";
      if (status === "doing") return "◐";
      return "○";
    }

    function render() {
      sortItems();
      var statOpen = document.querySelector("[data-pt-stat-open]");
      var statDoing = document.querySelector("[data-pt-stat-doing]");
      var statDone = document.querySelector("[data-pt-stat-done]");
      if (statOpen || statDoing || statDone) {
        var cOpen = 0;
        var cDoing = 0;
        var cDone = 0;
        for (var s = 0; s < items.length; s += 1) {
          if (items[s].status === "done") cDone += 1;
          else {
            cOpen += 1;
            if (items[s].status === "doing") cDoing += 1;
          }
        }
        if (statOpen) statOpen.textContent = String(cOpen);
        if (statDoing) statDoing.textContent = String(cDoing);
        if (statDone) statDone.textContent = String(cDone);
      }

      var visible = [];
      for (var i = 0; i < items.length; i += 1) {
        var it = items[i];
        if (filterMode === "open" && it.status === "done") continue;
        if (filterMode === "done" && it.status !== "done") continue;
        visible.push(it);
      }

      listEl.innerHTML = "";
      if (!visible.length) {
        if (emptyEl) {
          emptyEl.hidden = false;
          var p = emptyEl.querySelector("p");
          if (p) {
            p.textContent =
              filterMode === "done"
                ? "还没有已完成的私人待办"
                : items.length
                  ? "未完成的私人待办已全部清零"
                  : "还没有私人待办";
          }
        }
        return;
      }
      if (emptyEl) emptyEl.hidden = true;

      for (var j = 0; j < visible.length; j += 1) {
        (function (item) {
          var li = document.createElement("li");
          li.className = "pt-item" + (item.status === "done" ? " is-done" : "");

          var cycleBtn = document.createElement("button");
          cycleBtn.type = "button";
          cycleBtn.className = "pt-cycle-btn is-" + item.status;
          cycleBtn.title = "点击循环切换状态：待办 → 进行中 → 已完成";
          cycleBtn.textContent = statusSymbol(item.status) + " " + (item.status_label || "待办");
          cycleBtn.addEventListener("click", function () {
            cycleBtn.disabled = true;
            postJSON("/api/personal-todos/" + item.id + "/cycle", {})
              .then(function (data) {
                for (var k = 0; k < items.length; k += 1) {
                  if (items[k].id === item.id) {
                    items[k] = data.item;
                    break;
                  }
                }
                render();
                showToast("已切换为「" + data.item.status_label + "」", data.item.status === "done" ? "success" : "");
              })
              .catch(function (err) {
                showToast(err.message || "更新失败", "danger");
              })
              .then(function () {
                cycleBtn.disabled = false;
              });
          });

          var main = document.createElement("div");
          main.className = "pt-item-main";
          var titleEl = document.createElement("span");
          titleEl.className = "pt-item-title";
          titleEl.textContent = item.title;
          main.appendChild(titleEl);

          var meta = document.createElement("div");
          meta.className = "pt-item-meta";
          var pri = document.createElement("span");
          pri.className = "pt-pri is-" + (item.priority || "normal");
          pri.textContent = item.priority_label || "普通";
          meta.appendChild(pri);
          if (item.due_label) {
            var due = document.createElement("span");
            due.className = "due-tag due-" + (item.due_state || "normal");
            due.textContent = item.due_label;
            meta.appendChild(due);
          }
          main.appendChild(meta);

          var delBtn = document.createElement("button");
          delBtn.type = "button";
          delBtn.className = "pt-del-btn";
          delBtn.setAttribute("aria-label", "删除这条待办");
          delBtn.title = "删除";
          delBtn.textContent = "×";
          delBtn.addEventListener("click", function () {
            delBtn.disabled = true;
            postJSON("/api/personal-todos/" + item.id + "/delete", {})
              .then(function () {
                items = items.filter(function (x) { return x.id !== item.id; });
                render();
                showToast("已删除私人待办");
              })
              .catch(function (err) {
                showToast(err.message || "删除失败", "danger");
                delBtn.disabled = false;
              });
          });

          li.appendChild(cycleBtn);
          li.appendChild(main);
          li.appendChild(delBtn);
          listEl.appendChild(li);
        })(visible[j]);
      }
    }

    if (form) {
      form.addEventListener("submit", function (event) {
        event.preventDefault();
        var titleInput = form.querySelector('[name="title"]');
        var priSelect = form.querySelector('[name="priority"]');
        var dueInput = form.querySelector('[name="due_date"]');
        var submitBtn = form.querySelector('button[type="submit"]');
        var title = titleInput ? titleInput.value.trim() : "";
        if (!title) return;
        if (submitBtn) submitBtn.disabled = true;
        postJSON("/api/personal-todos", {
          title: title,
          priority: priSelect ? priSelect.value : "normal",
          due_date: dueInput ? dueInput.value : ""
        })
          .then(function (data) {
            items.unshift(data.item);
            if (titleInput) titleInput.value = "";
            if (dueInput) dueInput.value = "";
            if (filterMode === "done") {
              filterMode = "open";
              for (var f = 0; f < filterBtns.length; f += 1) {
                filterBtns[f].classList.toggle("active", filterBtns[f].getAttribute("data-pt-filter") === "open");
              }
            }
            render();
            showToast("已添加到个人私密待办", "success");
          })
          .catch(function (err) {
            showToast(err.message || "添加失败", "danger");
          })
          .then(function () {
            if (submitBtn) submitBtn.disabled = false;
          });
      });
    }

    for (var f = 0; f < filterBtns.length; f += 1) {
      filterBtns[f].addEventListener("click", function () {
        filterMode = this.getAttribute("data-pt-filter") || "open";
        for (var k = 0; k < filterBtns.length; k += 1) {
          filterBtns[k].classList.toggle("active", filterBtns[k] === this);
        }
        render();
      });
    }

    render();
  }

  // ==========================================================================
  // 10. 定制工作台与排版（强调色 / 密度 / 卡片排序 / 显隐 / 宽度，跨端同步）
  // ==========================================================================
  var globalPrefs = null;
  var savePrefsTimer = 0;

  function loadInitialPrefs() {
    if (globalPrefs) return globalPrefs;
    var el = document.getElementById("cb-user-prefs");
    try {
      globalPrefs = JSON.parse((el && el.textContent) || "{}");
    } catch (e) {
      globalPrefs = {};
    }
    if (!globalPrefs.accent) globalPrefs.accent = "cobalt";
    if (!globalPrefs.density) globalPrefs.density = "comfortable";
    if (typeof globalPrefs.live_alerts !== "boolean") globalPrefs.live_alerts = true;
    if (!Array.isArray(globalPrefs.widgets)) globalPrefs.widgets = [];
    return globalPrefs;
  }

  function persistPrefs(prefs, immediate) {
    globalPrefs = prefs;
    document.documentElement.setAttribute("data-accent", prefs.accent || "cobalt");
    document.documentElement.setAttribute("data-density", prefs.density || "comfortable");
    document.body.setAttribute("data-live-alerts", prefs.live_alerts ? "1" : "0");

    var liveLabels = document.querySelectorAll("[data-live-label]");
    for (var i = 0; i < liveLabels.length; i += 1) {
      liveLabels[i].textContent = prefs.live_alerts ? "已开启" : "已静音";
    }

    var doSave = function () {
      fetch("/api/workbench/prefs", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(prefs)
      }).catch(function () {});
    };
    clearTimeout(savePrefsTimer);
    if (immediate) doSave();
    else savePrefsTimer = setTimeout(doSave, 220);
  }

  function initWorkbenchCustomizer() {
    var prefs = loadInitialPrefs();

    // 全局实时提醒开关（顶栏菜单 & 手机账号抽屉均可随时切）
    document.addEventListener("click", function (event) {
      var btn = event.target.closest("[data-live-toggle]");
      if (!btn) return;
      event.preventDefault();
      prefs.live_alerts = !prefs.live_alerts;
      persistPrefs(prefs, true);
      showToast(prefs.live_alerts ? "轻量实时提醒已开启" : "实时提醒已静音");
    });

    var modal = document.getElementById("wb-customizer");
    var board = document.querySelector("[data-wb-board]");
    if (!modal || !board) return;

    var moduleList = modal.querySelector("[data-wb-module-list]");
    var accentBtns = modal.querySelectorAll("[data-accent-pick]");
    var densityBtns = modal.querySelectorAll("[data-density-pick]");
    var liveBtn = modal.querySelector("[data-wb-live-btn]");
    var resetBtn = modal.querySelector("[data-wb-reset]");

    var SPAN_CYCLE = ["half", "wide", "narrow", "full"];
    var SPAN_LABELS = { narrow: "窄栏 5列", half: "半宽 6列", wide: "主宽 7列", full: "通栏 12列" };
    var MODULE_NAMES = {
      upcoming: "近期截止",
      classes: "我的班级"
    };

    function applyBoardLayout() {
      var widgets = prefs.widgets || [];
      for (var i = 0; i < widgets.length; i += 1) {
        var w = widgets[i];
        var card = board.querySelector('[data-wb-id="' + w.id + '"]');
        if (!card) continue;
        card.hidden = !w.visible;
        card.style.order = String(i + 1);
        card.classList.remove("wb-span-narrow", "wb-span-half", "wb-span-wide", "wb-span-full");
        card.classList.add("wb-span-" + (w.span || "half"));
        card.setAttribute("data-wb-span", w.span || "half");
      }
      // 同步内部滑块尺寸
      requestAnimationFrame(function () {
        for (var k = 0; k < sliderGroups.length; k += 1) {
          syncSlider(sliderGroups[k], true);
        }
      });
    }

    function syncModalUI() {
      for (var i = 0; i < accentBtns.length; i += 1) {
        accentBtns[i].classList.toggle("is-active", accentBtns[i].getAttribute("data-accent-pick") === prefs.accent);
      }
      for (var j = 0; j < densityBtns.length; j += 1) {
        densityBtns[j].classList.toggle("active", densityBtns[j].getAttribute("data-density-pick") === prefs.density);
      }
      if (liveBtn) {
        liveBtn.classList.toggle("is-on", !!prefs.live_alerts);
        liveBtn.setAttribute("aria-pressed", prefs.live_alerts ? "true" : "false");
        liveBtn.textContent = prefs.live_alerts ? "已开启" : "已静音";
      }
      if (!moduleList) return;
      moduleList.innerHTML = "";
      var widgets = prefs.widgets || [];
      for (var m = 0; m < widgets.length; m += 1) {
        (function (w, idx) {
          var li = document.createElement("li");
          li.className = "wb-mod-row" + (w.visible ? "" : " is-hidden");

          var left = document.createElement("div");
          left.className = "wb-mod-left";
          var title = document.createElement("strong");
          title.textContent = MODULE_NAMES[w.id] || w.id;
          left.appendChild(title);

          var ops = document.createElement("div");
          ops.className = "wb-mod-ops";

          var spanBtn = document.createElement("button");
          spanBtn.type = "button";
          spanBtn.className = "wb-mini-btn wb-mod-span-btn";
          spanBtn.textContent = SPAN_LABELS[w.span] || "半宽";
          spanBtn.title = "点击切换桌面端宽度";
          spanBtn.addEventListener("click", function () {
            var cur = SPAN_CYCLE.indexOf(w.span);
            w.span = SPAN_CYCLE[(cur + 1) % SPAN_CYCLE.length];
            applyBoardLayout();
            syncModalUI();
            persistPrefs(prefs);
          });

          var upBtn = document.createElement("button");
          upBtn.type = "button";
          upBtn.className = "wb-mini-btn";
          upBtn.textContent = "↑";
          upBtn.title = "上移";
          upBtn.disabled = idx === 0;
          upBtn.addEventListener("click", function () {
            if (idx <= 0) return;
            var tmp = widgets[idx - 1];
            widgets[idx - 1] = widgets[idx];
            widgets[idx] = tmp;
            applyBoardLayout();
            syncModalUI();
            persistPrefs(prefs);
          });

          var downBtn = document.createElement("button");
          downBtn.type = "button";
          downBtn.className = "wb-mini-btn";
          downBtn.textContent = "↓";
          downBtn.title = "下移";
          downBtn.disabled = idx === widgets.length - 1;
          downBtn.addEventListener("click", function () {
            if (idx >= widgets.length - 1) return;
            var tmp = widgets[idx + 1];
            widgets[idx + 1] = widgets[idx];
            widgets[idx] = tmp;
            applyBoardLayout();
            syncModalUI();
            persistPrefs(prefs);
          });

          var visBtn = document.createElement("button");
          visBtn.type = "button";
          visBtn.className = "wb-mini-btn" + (w.visible ? " is-on" : "");
          visBtn.textContent = w.visible ? "显示" : "隐藏";
          visBtn.addEventListener("click", function () {
            var shownCnt = widgets.filter(function (x) { return x.visible; }).length;
            if (w.visible && shownCnt <= 1) {
              showToast("至少保留 1 个显示模块", "warn");
              return;
            }
            w.visible = !w.visible;
            applyBoardLayout();
            syncModalUI();
            persistPrefs(prefs);
          });

          ops.appendChild(spanBtn);
          ops.appendChild(upBtn);
          ops.appendChild(downBtn);
          ops.appendChild(visBtn);
          li.appendChild(left);
          li.appendChild(ops);
          moduleList.appendChild(li);
        })(widgets[m], m);
      }
    }

    function openModal() {
      syncModalUI();
      modal.hidden = false;
      void modal.offsetWidth;
      modal.classList.add("is-open");
      requestAnimationFrame(function () {
        for (var k = 0; k < sliderGroups.length; k += 1) syncSlider(sliderGroups[k], true);
      });
    }

    function closeModal() {
      modal.classList.remove("is-open");
      setTimeout(function () {
        if (!modal.classList.contains("is-open")) modal.hidden = true;
      }, 220);
    }

    document.addEventListener("click", function (event) {
      if (event.target.closest("[data-wb-open]")) {
        event.preventDefault();
        openModal();
        return;
      }
      if (event.target.closest("[data-wb-close]") && !modal.hidden) {
        event.preventDefault();
        closeModal();
      }
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !modal.hidden) closeModal();
    });

    for (var a = 0; a < accentBtns.length; a += 1) {
      accentBtns[a].addEventListener("click", function () {
        prefs.accent = this.getAttribute("data-accent-pick") || "cobalt";
        syncModalUI();
        persistPrefs(prefs);
        showToast("已切换主题强调色", "success");
      });
    }

    for (var d = 0; d < densityBtns.length; d += 1) {
      densityBtns[d].addEventListener("click", function () {
        prefs.density = this.getAttribute("data-density-pick") || "comfortable";
        syncModalUI();
        persistPrefs(prefs);
      });
    }

    if (liveBtn) {
      liveBtn.addEventListener("click", function () {
        prefs.live_alerts = !prefs.live_alerts;
        syncModalUI();
        persistPrefs(prefs, true);
        showToast(prefs.live_alerts ? "轻量实时提醒已开启" : "实时提醒已静音");
      });
    }

    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        fetch("/api/workbench/prefs", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reset: true })
        })
          .then(function (r) { return r.json(); })
          .then(function (data) {
            if (data && data.ok && data.prefs) {
              prefs = data.prefs;
              globalPrefs = prefs;
              persistPrefs(prefs, false);
              applyBoardLayout();
              syncModalUI();
              showToast("已恢复默认工作台排版", "success");
            }
          })
          .catch(function () {});
      });
    }

    applyBoardLayout();
  }

  // ==========================================================================
  // 11. 轻量实时动态脉冲（可见标签页低频拉取，有新通知/审核/提交立即浮现气泡）
  // ==========================================================================
  function initLivePulse() {
    if (!document.body.classList.contains("layout-app")) return;
    var STATE_KEY = "cb.live.snapshot.v1";
    var liveStack = null;

    function ensureLiveStack() {
      if (liveStack) return liveStack;
      liveStack = document.createElement("div");
      liveStack.className = "lg-live-stack";
      liveStack.setAttribute("aria-live", "polite");
      document.body.appendChild(liveStack);
      return liveStack;
    }

    function showLiveAlert(title, sub, url, actionText, tone) {
      var stack = ensureLiveStack();
      var pill = document.createElement("div");
      pill.className = "lg-live-pill" + (tone ? " is-" + tone : "");

      var dot = document.createElement("span");
      dot.className = "lg-live-dot";
      dot.setAttribute("aria-hidden", "true");

      var body = document.createElement("div");
      body.className = "lg-live-body";
      var strong = document.createElement("strong");
      strong.textContent = title;
      var small = document.createElement("small");
      small.textContent = sub || "";
      body.appendChild(strong);
      if (sub) body.appendChild(small);

      var go = document.createElement("a");
      go.className = "lg-live-go";
      go.href = url || "/";
      go.textContent = actionText || "查看 →";

      var close = document.createElement("button");
      close.type = "button";
      close.className = "lg-live-close";
      close.setAttribute("aria-label", "关闭提醒");
      close.textContent = "×";

      function dismiss() {
        pill.classList.remove("is-show");
        setTimeout(function () {
          if (pill.parentNode) pill.parentNode.removeChild(pill);
        }, 240);
      }
      close.addEventListener("click", dismiss);

      pill.appendChild(dot);
      pill.appendChild(body);
      pill.appendChild(go);
      pill.appendChild(close);
      stack.appendChild(pill);

      void pill.offsetWidth;
      pill.classList.add("is-show");
      setTimeout(dismiss, 9500);
    }

    function readSnap() {
      try {
        var raw = sessionStorage.getItem(STATE_KEY);
        return raw ? JSON.parse(raw) : null;
      } catch (e) {
        return null;
      }
    }

    function writeSnap(snap) {
      try {
        sessionStorage.setItem(STATE_KEY, JSON.stringify(snap));
      } catch (e) {}
    }

    function pollOnce() {
      if (document.visibilityState === "hidden") return;
      if (document.body.getAttribute("data-live-alerts") === "0") return;

      fetch("/api/live/pulse", { credentials: "same-origin" })
        .then(function (r) {
          if (!r.ok) return null;
          return r.json();
        })
        .then(function (data) {
          if (!data || !data.ok) return;
          var prev = readSnap();
          var cur = {
            notice_id: data.latest_notice ? data.latest_notice.id : 0,
            review_key: data.latest_review ? data.latest_review.key : "",
            pending_sub_id: data.latest_pending ? data.latest_pending.sub_id : 0,
            pending_total: data.pending_total || 0
          };
          writeSnap(cur);
          if (!prev) return; // 首次建立基线，不误报历史数据

          if (data.latest_notice && cur.notice_id > (prev.notice_id || 0)) {
            var prefix = data.latest_notice.is_targeted ? "定向通知：" : "新通知：";
            showLiveAlert(
              prefix + "《" + data.latest_notice.title + "》",
              data.latest_notice.class_name,
              data.latest_notice.url,
              "去查看 →",
              ""
            );
          }

          if (data.latest_review && cur.review_key && cur.review_key !== prev.review_key) {
            var isRej = data.latest_review.status === "rejected";
            showLiveAlert(
              (isRej ? "提交被驳回：" : "审核已通过：") + "《" + data.latest_review.title + "》",
              isRej ? (data.latest_review.note || "请尽快修改重交") : data.latest_review.class_name,
              data.latest_review.url,
              isRej ? "去修改 →" : "查看 →",
              isRej ? "danger" : "success"
            );
          }

          if (
            data.latest_pending &&
            cur.pending_sub_id > (prev.pending_sub_id || 0) &&
            cur.pending_total > 0
          ) {
            showLiveAlert(
              "收到新提交待审核（共 " + cur.pending_total + " 份）",
              data.latest_pending.student_name + " 提交了《" + data.latest_pending.title + "》",
              data.latest_pending.url,
              "去审核 →",
              "warn"
            );
          }
        })
        .catch(function () {});
    }

    // 首屏后延迟 2.5s 建立基线，之后页面可见时每 25s 轻量脉冲一次
    setTimeout(pollOnce, 2500);
    setInterval(pollOnce, 25000);
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible") {
        setTimeout(pollOnce, 800);
      }
    });
  }

  function boot() {
    enhanceFlashes();
    initPopovers();
    initSliders();
    initNoticeQuickSearch();
    initSpecularSheen();
    initGlobalCommandPalette();
    initSheetSwipeDismiss();
    initBackTop();
    initRhythmWidget();
    initPersonalTodos();
    initWorkbenchCustomizer();
    initLivePulse();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
