(function () {
  "use strict";

  var board = document.querySelector("[data-board]");
  if (!board) {
    return;
  }

  var draggedCard = null;

  function clearDragStyles() {
    Array.prototype.forEach.call(
      board.querySelectorAll(".kanban-column"),
      function (column) {
        column.classList.remove("drag-over");
      }
    );
  }

  function setBusy(card, busy) {
    card.classList.toggle("is-saving", busy);
    Array.prototype.forEach.call(
      card.querySelectorAll("button"),
      function (button) {
        button.disabled = busy;
      }
    );
  }

  function getCardStatus(card) {
    if (card.classList.contains("status-todo")) return "todo";
    if (card.classList.contains("status-doing")) return "doing";
    if (card.classList.contains("status-done")) return "done";
    var col = card.closest(".kanban-column");
    return col ? col.getAttribute("data-status") : "todo";
  }

  function ensureEmptyPlaceholder(column, status) {
    var body = column.querySelector(".column-body");
    if (!body) return;
    var cards = body.querySelectorAll(".todo-card");
    var empty = body.querySelector(".column-empty");
    if (cards.length === 0 && !empty) {
      var div = document.createElement("div");
      div.className = "column-empty";
      div.innerHTML =
        "<span>这一列还是空的</span>" +
        (status === "todo"
          ? "<small>管理员发布带截止时间的通知后会自动出现</small>"
          : "<small>拖动卡片到这里</small>");
      body.appendChild(div);
    } else if (cards.length > 0 && empty) {
      empty.remove();
    }
  }

  function renderActionButtons(actionsEl, targetStatus, card) {
    if (!actionsEl) return;
    if (targetStatus === "todo") {
      actionsEl.innerHTML = '<button type="button" data-set-status="doing">开始处理</button>';
    } else if (targetStatus === "doing") {
      actionsEl.innerHTML =
        '<button type="button" class="subtle" data-set-status="todo">退回待办</button> ' +
        '<button type="button" data-set-status="done">标记完成</button>';
    } else if (targetStatus === "done") {
      actionsEl.innerHTML = '<button type="button" class="subtle" data-set-status="todo">重新打开</button>';
    }
    bindButtonEvents(actionsEl, card);
  }

  function bindButtonEvents(actionsEl, card) {
    Array.prototype.forEach.call(
      actionsEl.querySelectorAll("[data-set-status]"),
      function (button) {
        button.addEventListener("click", function (event) {
          event.preventDefault();
          event.stopPropagation();
          updateStatus(card, button.getAttribute("data-set-status"));
        });
      }
    );
  }

  function updateStatus(card, targetStatus) {
    var todoId = card.getAttribute("data-todo-id");
    if (!todoId || card.classList.contains("is-saving")) {
      return;
    }

    var sourceColumn = card.closest(".kanban-column");
    var targetColumn = board.querySelector('.kanban-column[data-status="' + targetStatus + '"]');
    if (!sourceColumn || !targetColumn) {
      return;
    }

    var currentStatus = getCardStatus(card);
    if (currentStatus === targetStatus && sourceColumn === targetColumn) {
      return;
    }

    // 记录回滚快照 (Rollback snapshot)
    var prevParent = card.parentNode;
    var prevNextSibling = card.nextSibling;
    var actionsEl = card.querySelector(".todo-actions");
    var prevActionsHtml = actionsEl ? actionsEl.innerHTML : "";

    // 乐观更新 1: 移动 DOM 到目标列顶部
    var targetBody = targetColumn.querySelector(".column-body");
    var targetEmpty = targetBody.querySelector(".column-empty");
    if (targetEmpty) {
      targetEmpty.remove();
    }
    if (targetBody.firstChild) {
      targetBody.insertBefore(card, targetBody.firstChild);
    } else {
      targetBody.appendChild(card);
    }

    // 乐观更新 2: 更新卡片状态样式类与操作按钮
    card.classList.remove("status-todo", "status-doing", "status-done");
    card.classList.add("status-" + targetStatus);
    renderActionButtons(actionsEl, targetStatus, card);

    // 乐观更新 3: 更新两列空状态提示
    ensureEmptyPlaceholder(sourceColumn, sourceColumn.getAttribute("data-status"));
    ensureEmptyPlaceholder(targetColumn, targetStatus);

    // 乐观更新 4: 更新列计数徽标
    var srcCountEl = sourceColumn.querySelector(".count");
    var tgtCountEl = targetColumn.querySelector(".count");
    if (srcCountEl) {
      srcCountEl.textContent = Math.max(0, parseInt(srcCountEl.textContent, 10) - 1);
    }
    if (tgtCountEl) {
      tgtCountEl.textContent = Math.max(0, parseInt(tgtCountEl.textContent, 10) + 1);
    }

    setBusy(card, true);

    // 发起异步请求
    fetch("/api/todos/" + encodeURIComponent(todoId) + "/status", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ status: targetStatus })
    })
      .then(function (response) {
        return response
          .json()
          .catch(function () {
            return { ok: false, error: "服务器响应无法解析（HTTP " + response.status + "）" };
          })
          .then(function (data) {
            if (!response.ok || !data.ok) {
              throw new Error(data.error || "HTTP " + response.status);
            }
            return data;
          });
      })
      .then(function () {
        setBusy(card, false);
        card.classList.add("is-updated");
        setTimeout(function () {
          card.classList.remove("is-updated");
        }, 1200);
        applyFilters();
      })
      .catch(function (error) {
        // 请求失败，执行无缝回滚 (Rollback)
        setBusy(card, false);
        if (prevParent) {
          if (prevNextSibling && prevNextSibling.parentNode === prevParent) {
            prevParent.insertBefore(card, prevNextSibling);
          } else {
            prevParent.appendChild(card);
          }
        }
        card.classList.remove("status-todo", "status-doing", "status-done");
        card.classList.add("status-" + currentStatus);
        if (actionsEl) {
          actionsEl.innerHTML = prevActionsHtml;
          bindButtonEvents(actionsEl, card);
        }
        if (srcCountEl) {
          srcCountEl.textContent = Math.max(0, parseInt(srcCountEl.textContent, 10) + 1);
        }
        if (tgtCountEl) {
          tgtCountEl.textContent = Math.max(0, parseInt(tgtCountEl.textContent, 10) - 1);
        }
        ensureEmptyPlaceholder(sourceColumn, sourceColumn.getAttribute("data-status"));
        ensureEmptyPlaceholder(targetColumn, targetStatus);
        window.alert("状态更新失败：" + error.message);
      });
  }

  // 绑定现有所有卡片的拖拽与按钮事件
  Array.prototype.forEach.call(board.querySelectorAll(".todo-card"), function (card) {
    card.addEventListener("dragstart", function (event) {
      draggedCard = card;
      card.classList.add("dragging");
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", card.getAttribute("data-todo-id"));
    });

    card.addEventListener("dragend", function () {
      card.classList.remove("dragging");
      draggedCard = null;
      clearDragStyles();
    });

    var actionsEl = card.querySelector(".todo-actions");
    if (actionsEl) {
      bindButtonEvents(actionsEl, card);
    }
  });

  // 列放置区事件
  Array.prototype.forEach.call(board.querySelectorAll(".kanban-column"), function (column) {
    column.addEventListener("dragenter", function (event) {
      event.preventDefault();
      column.classList.add("drag-over");
    });

    column.addEventListener("dragover", function (event) {
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
      column.classList.add("drag-over");
    });

    column.addEventListener("dragleave", function (event) {
      if (!column.contains(event.relatedTarget)) {
        column.classList.remove("drag-over");
      }
    });

    column.addEventListener("drop", function (event) {
      event.preventDefault();
      clearDragStyles();

      var todoId = event.dataTransfer.getData("text/plain");
      var card = draggedCard;
      if (!card && todoId) {
        card = board.querySelector('.todo-card[data-todo-id="' + todoId + '"]');
      }
      if (!card) {
        return;
      }

      var targetStatus = column.getAttribute("data-status");
      var currentColumn = card.closest(".kanban-column");
      if (currentColumn === column) {
        return;
      }
      updateStatus(card, targetStatus);
    });
  });

  // ---------------------------------------------------------------------------
  // 实时搜索、紧急度与标签过滤
  // ---------------------------------------------------------------------------
  var searchInput = document.getElementById("board-search");
  var searchClear = document.getElementById("board-search-clear");
  var tagSelect = document.getElementById("board-tag-filter");
  var filterChips = document.querySelectorAll(".filter-chip");
  var currentFilter = "all";
  var currentTag = "all";

  function applyFilters() {
    var query = (searchInput ? searchInput.value : "").trim().toLowerCase();
    if (searchClear) {
      searchClear.style.display = query ? "block" : "none";
    }

    var allCards = board.querySelectorAll(".todo-card");
    Array.prototype.forEach.call(allCards, function (card) {
      var text = card.textContent.toLowerCase();
      var matchesQuery = !query || text.indexOf(query) !== -1;
      var matchesFilter = true;
      var cardTag = card.getAttribute("data-tag") || "general";
      var matchesTag = currentTag === "all" || cardTag === currentTag;

      if (currentFilter === "urgent") {
        matchesFilter =
          card.classList.contains("due-soon") || card.classList.contains("due-overdue");
      }

      card.style.display = matchesQuery && matchesFilter && matchesTag ? "" : "none";
    });
  }

  if (searchInput) {
    searchInput.addEventListener("input", applyFilters);
  }

  if (tagSelect) {
    tagSelect.addEventListener("change", function () {
      currentTag = tagSelect.value || "all";
      applyFilters();
    });
  }

  if (searchClear) {
    searchClear.addEventListener("click", function () {
      if (searchInput) {
        searchInput.value = "";
        applyFilters();
        searchInput.focus();
      }
    });
  }

  Array.prototype.forEach.call(filterChips, function (chip) {
    chip.addEventListener("click", function () {
      Array.prototype.forEach.call(filterChips, function (c) {
        c.classList.remove("active");
      });
      chip.classList.add("active");
      currentFilter = chip.getAttribute("data-filter") || "all";
      applyFilters();
    });
  });
})();
