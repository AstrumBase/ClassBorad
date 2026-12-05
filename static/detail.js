/* detail.js —— 班级通知页：清单勾选即时保存 */
(function () {
  "use strict";

  function post(url, data) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data || {})
    }).then(function (res) {
      if (!res.ok) throw new Error("HTTP " + res.status);
      return res.json();
    });
  }

  function refreshProgress(list) {
    var article = list.closest(".notice") || document;
    var holder = article.querySelector("[data-item-progress]");
    if (!holder) return;
    var boxes = list.querySelectorAll("input[type=checkbox]");
    var done = list.querySelectorAll("input[type=checkbox]:checked").length;
    var pct = boxes.length ? Math.round((done / boxes.length) * 100) : 0;
    var bar = holder.querySelector("b");
    if (bar) bar.style.width = pct + "%";
    var counter = holder.querySelector("[data-item-count]");
    if (counter) counter.textContent = done + " / " + boxes.length;
  }

  document.addEventListener("change", function (event) {
    var box = event.target;
    if (!box.matches || !box.matches("[data-item-id]")) return;
    var row = box.closest(".item-row");
    var list = box.closest("[data-item-list]");
    if (row) row.classList.toggle("is-done", box.checked);

    post("/api/items/" + box.getAttribute("data-item-id") + "/toggle", {
      done: box.checked
    })
      .then(function (data) {
        if (list) refreshProgress(list);
        if (data && data.all_done && list) {
          list.classList.add("is-complete");
        }
      })
      .catch(function () {
        // 失败回滚，避免界面与服务端不一致
        box.checked = !box.checked;
        if (row) row.classList.toggle("is-done", box.checked);
      });
  });
})();
