(function () {
  "use strict";

  var card = document.querySelector("[data-report-card]");
  if (!card) return;

  var copyBtn = document.querySelector("[data-report-copy]");
  if (copyBtn) {
    copyBtn.addEventListener("click", function () {
      var original = copyBtn.textContent;
      copyBtn.disabled = true;
      fetch("/api/report/text", { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : Promise.reject(new Error("bad status")); })
        .then(function (data) {
          var text = (data && data.text) || "";
          return writeClipboard(text);
        })
        .then(function () {
          copyBtn.textContent = "已复制 ✓";
        })
        .catch(function () {
          copyBtn.textContent = "复制失败，请长按选择";
        })
        .then(function () {
          setTimeout(function () {
            copyBtn.textContent = original;
            copyBtn.disabled = false;
          }, 1800);
        });
    });
  }

  function writeClipboard(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "readonly");
      area.style.position = "fixed";
      area.style.top = "-1000px";
      document.body.appendChild(area);
      area.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      document.body.removeChild(area);
      ok ? resolve() : reject(new Error("execCommand failed"));
    });
  }

  var printBtn = document.querySelector("[data-report-print]");
  if (printBtn) {
    printBtn.addEventListener("click", function () { window.print(); });
  }
})();
