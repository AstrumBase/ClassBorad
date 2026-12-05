(function () {
  "use strict";

  // 通用复制按钮：<button data-copy="文本">复制</button>
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-copy]");
    if (!button) {
      return;
    }
    var text = button.getAttribute("data-copy");
    if (!text) {
      return;
    }
    if (!button.hasAttribute("data-label")) {
      button.setAttribute("data-label", button.textContent);
    }

    function done() {
      button.classList.add("is-copied");
      button.textContent = "已复制";
      clearTimeout(button._copyTimer);
      button._copyTimer = setTimeout(function () {
        button.classList.remove("is-copied");
        button.textContent = button.getAttribute("data-label");
      }, 1600);
    }

    function fallback() {
      var textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      var ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (err) {
        ok = false;
      }
      document.body.removeChild(textarea);
      if (ok) {
        done();
      } else {
        window.prompt("请手动复制：", text);
      }
    }

    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done, fallback);
    } else {
      fallback();
    }
  });
})();
