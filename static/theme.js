/* ==========================================================================
   ClassBoard · 主题切换（浅色 / 深色 / 跟随系统）
   三态循环：system → light → dark → system
   存储：localStorage["cb.theme"] = "system" | "light" | "dark"
   ========================================================================== */
(function () {
  "use strict";

  var KEY = "cb.theme";
  var MODES = ["system", "light", "dark"];
  var LABELS = { system: "跟随系统", light: "浅色", dark: "深色" };
  var THEME_COLORS = { light: "#edf2f9", dark: "#070b14" };

  var mq = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function readMode() {
    try {
      var saved = localStorage.getItem(KEY);
      if (saved === "light" || saved === "dark" || saved === "system") {
        return saved;
      }
    } catch (e) {
      /* 隐私模式下 localStorage 可能抛错，退回系统 */
    }
    return "system";
  }

  function writeMode(mode) {
    try {
      localStorage.setItem(KEY, mode);
    } catch (e) {
      /* 忽略：本次会话仍然生效 */
    }
  }

  function resolved(mode) {
    if (mode === "light" || mode === "dark") {
      return mode;
    }
    return mq && mq.matches ? "dark" : "light";
  }

  function apply(mode) {
    var theme = resolved(mode);
    var root = document.documentElement;
    root.setAttribute("data-theme", theme);
    root.setAttribute("data-theme-mode", mode);

    var meta = document.querySelector("[data-theme-color]");
    if (meta) {
      meta.setAttribute("content", THEME_COLORS[theme] || THEME_COLORS.light);
    }

    var buttons = document.querySelectorAll("[data-theme-toggle]");
    for (var i = 0; i < buttons.length; i += 1) {
      buttons[i].setAttribute("data-mode", mode);
      buttons[i].setAttribute(
        "aria-label",
        "当前主题：" + LABELS[mode] + "，点击切换"
      );
      buttons[i].setAttribute("title", "当前主题：" + LABELS[mode] + "，点击切换");
    }

    var labels = document.querySelectorAll("[data-theme-label]");
    for (var j = 0; j < labels.length; j += 1) {
      labels[j].textContent = LABELS[mode];
    }
  }

  function next(mode) {
    var index = MODES.indexOf(mode);
    return MODES[(index + 1) % MODES.length];
  }

  function onToggle(event) {
    event.preventDefault();
    var root = document.documentElement;
    root.classList.add("theme-switching");
    var current = readMode();
    var upcoming = next(current);
    writeMode(upcoming);
    apply(upcoming);
    /* 强制刷新一帧后恢复过渡，避免全页颜色异步发糊 */
    void root.offsetHeight;
    requestAnimationFrame(function () {
      root.classList.remove("theme-switching");
    });
  }

  function bind() {
    var buttons = document.querySelectorAll("[data-theme-toggle]");
    for (var i = 0; i < buttons.length; i += 1) {
      buttons[i].addEventListener("click", onToggle);
    }
    apply(readMode());
  }

  /* 跟随系统时，系统主题变化实时生效 */
  if (mq) {
    var onChange = function () {
      if (readMode() === "system") {
        apply("system");
      }
    };
    if (mq.addEventListener) {
      mq.addEventListener("change", onChange);
    } else if (mq.addListener) {
      mq.addListener(onChange);
    }
  }

  /* 多标签页同步 */
  window.addEventListener("storage", function (event) {
    if (event.key === KEY) {
      apply(readMode());
    }
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bind);
  } else {
    bind();
  }

  /* 首屏内联脚本可能已设过，这里再按存档校准一次（防止两个标签页不同步） */
  apply(readMode());
})();
