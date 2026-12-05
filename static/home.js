/* home.js —— 首页增强：每日一言、位置天气、专注计时、命令面板 */
(function () {
  "use strict";

  // ---------- 小工具 ----------
  function $(sel, root) {
    return (root || document).querySelector(sel);
  }
  function text(el, value) {
    if (el) el.textContent = value;
  }
  function getJSON(url) {
    return fetch(url, { credentials: "same-origin" }).then(function (res) {
      if (!res.ok) throw new Error("HTTP " + res.status);
      return res.json();
    });
  }
  function postJSON(url, data) {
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
  function store(key, value) {
    try {
      if (arguments.length > 1) localStorage.setItem(key, value);
      else return localStorage.getItem(key);
    } catch (err) {
      return null;
    }
  }

  // ---------- 每日一言 ----------
  var quoteCard = $("[data-quote-card]");
  var quoteRefresh = $("[data-quote-refresh]", quoteCard);
  var quoteCopy = $("[data-quote-copy]", quoteCard);
  var quoteBusy = false;

  function renderQuote(data, animate) {
    if (!quoteCard || !data) return;
    var textEl = $("[data-quote-text]", quoteCard);
    var srcEl = $("[data-quote-source]", quoteCard);
    text(textEl, data.text || "");
    text(srcEl, (data.source || "").replace(/^——\s*/, ""));
    quoteCard.classList.add("is-ready");
    if (animate) {
      quoteCard.classList.remove("is-fresh");
      void quoteCard.offsetWidth;
      quoteCard.classList.add("is-fresh");
    }
  }

  function loadQuote(refresh) {
    if (!quoteCard || quoteBusy) return;
    quoteBusy = true;
    quoteCard.classList.add("is-loading");
    if (quoteRefresh) {
      quoteRefresh.disabled = true;
      if (refresh) quoteRefresh.classList.add("is-spin");
    }
    getJSON("/api/quote" + (refresh ? "?refresh=1" : ""))
      .then(function (data) {
        renderQuote(data, Boolean(refresh));
      })
      .catch(function () {
        /* 服务端已给兜底文案，静默失败 */
      })
      .then(function () {
        quoteBusy = false;
        quoteCard.classList.remove("is-loading");
        if (quoteRefresh) {
          quoteRefresh.disabled = false;
          quoteRefresh.classList.remove("is-spin");
        }
      });
  }

  if (quoteRefresh) {
    quoteRefresh.addEventListener("click", function () {
      loadQuote(true);
    });
  }

  if (quoteCopy && quoteCard) {
    quoteCopy.addEventListener("click", function () {
      var content = ($("[data-quote-text]", quoteCard) || {}).textContent || "";
      var source = ($("[data-quote-source]", quoteCard) || {}).textContent || "";
      var full = source ? content.trim() + " —— " + source.trim() : content.trim();
      if (!full) return;

      function markCopied() {
        quoteCopy.classList.add("is-copied");
        quoteCopy.title = "已复制";
        clearTimeout(quoteCopy._timer);
        quoteCopy._timer = setTimeout(function () {
          quoteCopy.classList.remove("is-copied");
          quoteCopy.title = "复制这句";
        }, 1600);
      }

      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(full).then(markCopied, function () {
          window.prompt("复制每日一言：", full);
        });
      } else {
        var ta = document.createElement("textarea");
        ta.value = full;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        try {
          if (document.execCommand("copy")) markCopied();
          else window.prompt("复制每日一言：", full);
        } catch (err) {
          window.prompt("复制每日一言：", full);
        }
        document.body.removeChild(ta);
      }
    });
  }

  loadQuote(false);

  // ---------- 天气（UAPI + 浏览器/IP 定位 + 国内外城市搜索） ----------
  var weatherCard = $("[data-weather-card]");
  var WEATHER_PREF_KEY = "cb.weather.pref";
  var WEATHER_RECENT_KEY = "cb.weather.recent";
  var HOT_CITIES = [
    { name: "北京", adcode: "110000" },
    { name: "上海", adcode: "310000" },
    { name: "广州", adcode: "440100" },
    { name: "深圳", adcode: "440300" },
    { name: "杭州", adcode: "330100" },
    { name: "南京", adcode: "320100" },
    { name: "成都", adcode: "510100" },
    { name: "武汉", adcode: "420100" },
    { name: "西安", adcode: "610100" },
    { name: "重庆", adcode: "500000" },
    { name: "天津", adcode: "120000" },
    { name: "苏州", adcode: "320500" },
    { name: "长沙", adcode: "430100" },
    { name: "郑州", adcode: "410100" },
    { name: "青岛", adcode: "370200" },
    { name: "厦门", adcode: "350200" },
    { name: "沈阳", adcode: "210100" },
    { name: "长春", adcode: "220100" },
    { name: "哈尔滨", adcode: "230100" },
    { name: "济南", adcode: "370100" }
  ];

  var weatherReqId = 0;
  var adviceRestoreTimer = null;
  var currentWeather = null;
  var geoBtn = $("[data-weather-geo]", weatherCard);
  var pickerOpenBtn = $("[data-weather-picker-open]", weatherCard);

  function readJSONStore(key, fallback) {
    var raw = store(key);
    if (!raw) return fallback;
    try {
      return JSON.parse(raw);
    } catch (err) {
      return fallback;
    }
  }

  function loadWeatherPref() {
    var pref = readJSONStore(WEATHER_PREF_KEY, null);
    if (pref && pref.mode) return pref;
    // 兼容旧版存储字段并迁移
    var oldGeo = readJSONStore("cb.weather.geo", null);
    if (oldGeo && oldGeo.lat != null && oldGeo.lon != null) {
      pref = { mode: "geo", lat: oldGeo.lat, lon: oldGeo.lon };
      store(WEATHER_PREF_KEY, JSON.stringify(pref));
      store("cb.weather.geo", "");
      return pref;
    }
    var oldCity = store("cb.weather.city");
    if (oldCity) {
      pref = { mode: "city", city: oldCity, label: oldCity };
      store(WEATHER_PREF_KEY, JSON.stringify(pref));
      store("cb.weather.city", "");
      return pref;
    }
    return { mode: "auto" };
  }

  function saveWeatherPref(pref) {
    store(WEATHER_PREF_KEY, JSON.stringify(pref || { mode: "auto" }));
  }

  function getRecentCities() {
    var list = readJSONStore(WEATHER_RECENT_KEY, []);
    return Array.isArray(list) ? list : [];
  }

  function pushRecentCity(item) {
    if (!item || (!item.city && !item.label)) return;
    var label = item.label || item.name || item.city;
    var city = item.city || item.name || label;
    var adcode = item.adcode || "";
    var list = getRecentCities().filter(function (x) {
      if (adcode && x.adcode) return x.adcode !== adcode;
      return (x.label || x.city) !== label;
    });
    list.unshift({ label: label, city: city, adcode: adcode });
    store(WEATHER_RECENT_KEY, JSON.stringify(list.slice(0, 6)));
  }

  function fetchWeatherJSON(url) {
    return fetch(url, { credentials: "same-origin" }).then(function (res) {
      return res.json().catch(function () {
        return { ok: false, error: "天气服务响应异常" };
      }).then(function (data) {
        if (!res.ok || !data.ok) {
          throw new Error(data.error || "天气暂不可用");
        }
        return data;
      });
    });
  }

  function renderWeather(data, fallbackNote) {
    if (!weatherCard) return;
    currentWeather = data;
    text($("[data-weather-emoji]", weatherCard), data.emoji || "🌤️");
    text($("[data-weather-temp]", weatherCard), String(data.temp != null ? data.temp : "--"));
    text($("[data-weather-label]", weatherCard), data.label || data.city || "当前位置");
    text($("[data-weather-desc]", weatherCard), data.desc || "");

    var extras = [];
    if (data.feels && data.feels !== "--" && data.feels !== String(data.temp)) {
      extras.push("体感 " + data.feels + "°");
    }
    if (data.humidity) {
      extras.push("湿度 " + data.humidity + "%");
    }
    if (data.aqi_category) {
      extras.push("空气" + data.aqi_category);
    } else if (data.wind) {
      extras.push(data.wind);
    }
    text($("[data-weather-meta]", weatherCard), extras.length ? " · " + extras.join(" · ") : "");

    var adviceEl = $("[data-weather-advice]", weatherCard);
    if (adviceRestoreTimer) {
      clearTimeout(adviceRestoreTimer);
      adviceRestoreTimer = null;
    }
    if (fallbackNote && adviceEl) {
      adviceEl.textContent = fallbackNote;
      adviceEl.classList.add("is-note");
      adviceRestoreTimer = setTimeout(function () {
        adviceEl.textContent = data.advice || "";
        adviceEl.classList.remove("is-note");
      }, 5000);
    } else if (adviceEl) {
      adviceEl.textContent = data.advice || "";
      adviceEl.classList.remove("is-note");
    }

    if (geoBtn) {
      geoBtn.classList.toggle("is-active", data.source === "geo");
    }
    weatherCard.classList.remove("is-loading");
    weatherCard.classList.add("is-ready");
  }

  function loadWeather(opts) {
    if (!weatherCard) return;
    opts = opts || {};
    var reqId = ++weatherReqId;
    weatherCard.classList.add("is-loading");
    if (opts.label) {
      text($("[data-weather-label]", weatherCard), opts.label);
    }

    var query = [];
    if (opts.mode === "geo" && opts.lat != null && opts.lon != null) {
      query.push("lat=" + encodeURIComponent(opts.lat));
      query.push("lon=" + encodeURIComponent(opts.lon));
    } else if (opts.adcode) {
      query.push("adcode=" + encodeURIComponent(opts.adcode));
      if (opts.city) query.push("city=" + encodeURIComponent(opts.city));
      if (opts.label) query.push("label=" + encodeURIComponent(opts.label));
    } else if (opts.city) {
      query.push("city=" + encodeURIComponent(opts.city));
      if (opts.label) query.push("label=" + encodeURIComponent(opts.label));
    }

    fetchWeatherJSON("/api/weather" + (query.length ? "?" + query.join("&") : ""))
      .then(function (data) {
        if (reqId !== weatherReqId) return;
        renderWeather(data, opts.fallbackNote || "");
        if (opts.mode === "city") {
          saveWeatherPref({
            mode: "city",
            city: data.city || opts.city || "",
            adcode: data.adcode || opts.adcode || "",
            label: data.label || opts.label || opts.city || ""
          });
          if (opts.recordRecent) {
            pushRecentCity({
              label: data.label || opts.label || opts.city,
              city: data.city || opts.city,
              adcode: data.adcode || opts.adcode || ""
            });
          }
        } else if (opts.mode === "geo") {
          saveWeatherPref({
            mode: "geo",
            lat: opts.lat,
            lon: opts.lon,
            adcode: data.adcode || "",
            label: data.label || ""
          });
        }
      })
      .catch(function (err) {
        if (reqId !== weatherReqId) return;
        text($("[data-weather-desc]", weatherCard), "天气暂不可用");
        text($("[data-weather-meta]", weatherCard), "");
        text($("[data-weather-advice]", weatherCard), (err && err.message) || "稍后再试，或手动切换城市");
        weatherCard.classList.remove("is-loading");
      });
  }

  function locateByIP(note) {
    saveWeatherPref({ mode: "auto" });
    text($("[data-weather-label]", weatherCard), "IP 定位中");
    loadWeather({ mode: "auto", fallbackNote: note || "" });
  }

  function locateByBrowser() {
    if (!weatherCard) return;
    if (!navigator.geolocation) {
      locateByIP("当前浏览器不支持定位，已切换 IP 定位");
      return;
    }
    var isLocalHost =
      window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1";
    if (!window.isSecureContext && !isLocalHost) {
      locateByIP("非 HTTPS 环境无法精确定位，已切换 IP 定位");
      return;
    }

    if (geoBtn) geoBtn.classList.add("is-spin");
    weatherCard.classList.add("is-loading");
    text($("[data-weather-label]", weatherCard), "定位中…");
    text($("[data-weather-advice]", weatherCard), "正在获取你的当前位置…");

    navigator.geolocation.getCurrentPosition(
      function (pos) {
        if (geoBtn) geoBtn.classList.remove("is-spin");
        var payload = {
          mode: "geo",
          lat: pos.coords.latitude,
          lon: pos.coords.longitude
        };
        saveWeatherPref(payload);
        loadWeather(payload);
      },
      function (err) {
        if (geoBtn) geoBtn.classList.remove("is-spin");
        var msg = "定位失败，已切换 IP 定位";
        if (err) {
          if (err.code === 1) msg = "未授予定位权限，已切换 IP 定位";
          else if (err.code === 2) msg = "无法获取位置信息，已切换 IP 定位";
          else if (err.code === 3) msg = "定位超时，已切换 IP 定位";
        }
        locateByIP(msg);
      },
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 5 * 60 * 1000 }
    );
  }

  if (weatherCard) {
    var initialPref = loadWeatherPref();
    loadWeather(initialPref);
  }

  if (geoBtn) {
    geoBtn.addEventListener("click", function (event) {
      event.stopPropagation();
      closeCityPop();
      locateByBrowser();
    });
  }

  // ---------- 城市选择浮层（桌面弹层 / 手机底部抽屉，支持搜索国内外城市） ----------
  var cityShell = null;
  var citySearchTimer = null;
  var citySearchSeq = 0;

  function closeCityPop() {
    if (cityShell) {
      cityShell.remove();
      cityShell = null;
      document.body.classList.remove("city-sheet-open");
    }
    if (citySearchTimer) {
      clearTimeout(citySearchTimer);
      citySearchTimer = null;
    }
  }

  function isCurrentCity(adcode, name) {
    if (!currentWeather) return false;
    if (adcode && currentWeather.adcode && currentWeather.adcode === adcode) return true;
    return Boolean(name && (currentWeather.city === name || currentWeather.label === name));
  }

  function pickCity(item) {
    closeCityPop();
    loadWeather({
      mode: "city",
      city: item.city || item.name || "",
      adcode: item.adcode || "",
      label: item.label || item.name || item.city || "",
      recordRecent: true
    });
  }

  function openCityPop(anchor) {
    closeCityPop();

    var overlay = document.createElement("div");
    overlay.className = "city-overlay";

    var backdrop = document.createElement("div");
    backdrop.className = "city-backdrop";
    backdrop.addEventListener("click", closeCityPop);

    var pop = document.createElement("div");
    pop.className = "city-pop";
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-modal", "true");
    pop.setAttribute("aria-label", "选择城市");
    pop.addEventListener("click", function (event) {
      event.stopPropagation();
    });

    pop.innerHTML =
      '<div class="city-pop-handle" aria-hidden="true"></div>' +
      '<div class="city-pop-head">' +
      "<strong>切换城市</strong>" +
      '<button type="button" class="city-pop-close" aria-label="关闭">×</button>' +
      "</div>" +
      '<div class="city-search">' +
      '<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/></svg>' +
      '<input type="search" placeholder="搜索城市或区县（如：杭州、海淀、Tokyo）" autocomplete="off" data-city-search>' +
      '<button type="button" class="city-search-clear" data-city-clear hidden aria-label="清空">×</button>' +
      "</div>" +
      '<div class="city-pop-loc">' +
      '<button type="button" class="city-loc-btn" data-city-geo>◎ 浏览器精确定位</button>' +
      '<button type="button" class="city-loc-btn is-subtle" data-city-ip>自动 IP 定位</button>' +
      "</div>" +
      '<div class="city-pop-body" data-city-body></div>';

    overlay.appendChild(backdrop);
    overlay.appendChild(pop);
    document.body.appendChild(overlay);
    cityShell = overlay;

    var isMobile = window.matchMedia("(max-width: 768px)").matches;
    if (isMobile) {
      document.body.classList.add("city-sheet-open");
    } else if (anchor) {
      var rect = anchor.getBoundingClientRect();
      var popWidth = 304;
      var left = Math.max(12, Math.min(window.innerWidth - popWidth - 12, rect.right - popWidth));
      var top = Math.min(window.innerHeight - 360, rect.bottom + 8);
      if (top < 12) top = 12;
      pop.style.top = top + "px";
      pop.style.left = left + "px";
    }

    var closeBtn = $(".city-pop-close", pop);
    var searchInput = $("[data-city-search]", pop);
    var clearBtn = $("[data-city-clear]", pop);
    var bodyEl = $("[data-city-body]", pop);

    closeBtn.addEventListener("click", closeCityPop);
    $("[data-city-geo]", pop).addEventListener("click", function () {
      closeCityPop();
      locateByBrowser();
    });
    $("[data-city-ip]", pop).addEventListener("click", function () {
      closeCityPop();
      locateByIP("");
    });

    function renderDefaultSections() {
      bodyEl.innerHTML = "";
      var recents = getRecentCities();
      if (recents.length) {
        var rTitle = document.createElement("div");
        rTitle.className = "city-sec-title";
        rTitle.textContent = "最近选择";
        bodyEl.appendChild(rTitle);

        var rGrid = document.createElement("div");
        rGrid.className = "city-pop-list is-recent";
        recents.forEach(function (item) {
          var btn = document.createElement("button");
          btn.type = "button";
          btn.className =
            "city-pop-item" + (isCurrentCity(item.adcode, item.label) ? " is-active" : "");
          btn.textContent = item.label || item.city;
          btn.title = item.label || item.city;
          btn.addEventListener("click", function () {
            pickCity(item);
          });
          rGrid.appendChild(btn);
        });
        bodyEl.appendChild(rGrid);
      }

      var hTitle = document.createElement("div");
      hTitle.className = "city-sec-title";
      hTitle.textContent = "热门城市";
      bodyEl.appendChild(hTitle);

      var hGrid = document.createElement("div");
      hGrid.className = "city-pop-list";
      HOT_CITIES.forEach(function (item) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className =
          "city-pop-item" + (isCurrentCity(item.adcode, item.name) ? " is-active" : "");
        btn.textContent = item.name;
        btn.addEventListener("click", function () {
          pickCity({ name: item.name, city: item.name, label: item.name, adcode: item.adcode });
        });
        hGrid.appendChild(btn);
      });
      bodyEl.appendChild(hGrid);
    }

    function renderSearchResults(keyword, items, failed) {
      bodyEl.innerHTML = "";
      if (items && items.length) {
        var list = document.createElement("div");
        list.className = "city-results";
        items.forEach(function (item) {
          var row = document.createElement("button");
          row.type = "button";
          row.className =
            "city-result-item" + (isCurrentCity(item.adcode, item.label) ? " is-active" : "");
          var nameSpan = document.createElement("span");
          nameSpan.className = "city-result-name";
          nameSpan.textContent = item.label || item.name;
          row.appendChild(nameSpan);
          if (item.sub) {
            var subSpan = document.createElement("span");
            subSpan.className = "city-result-sub";
            subSpan.textContent = item.sub;
            row.appendChild(subSpan);
          }
          row.addEventListener("click", function () {
            pickCity(item);
          });
          list.appendChild(row);
        });
        bodyEl.appendChild(list);
      } else {
        var empty = document.createElement("p");
        empty.className = "city-empty";
        empty.textContent = failed ? "城市联想暂时不可用，可直接按名称查询" : "未找到匹配的行政区划";
        bodyEl.appendChild(empty);
      }

      // 始终提供直接查询兜底（兼容国际城市或别名）
      var direct = document.createElement("button");
      direct.type = "button";
      direct.className = "city-direct-btn";
      direct.textContent = "直接查询「" + keyword + "」的天气";
      direct.addEventListener("click", function () {
        pickCity({ name: keyword, city: keyword, label: keyword, adcode: "" });
      });
      bodyEl.appendChild(direct);
    }

    function triggerCitySearch() {
      var keyword = searchInput.value.trim();
      clearBtn.hidden = !keyword;
      if (citySearchTimer) clearTimeout(citySearchTimer);
      if (!keyword) {
        citySearchSeq++;
        renderDefaultSections();
        return;
      }
      var seq = ++citySearchSeq;
      bodyEl.innerHTML = '<p class="city-empty">搜索中…</p>';
      citySearchTimer = setTimeout(function () {
        getJSON("/api/weather/cities?q=" + encodeURIComponent(keyword))
          .then(function (data) {
            if (seq !== citySearchSeq || !cityShell) return;
            renderSearchResults(keyword, (data && data.items) || [], false);
          })
          .catch(function () {
            if (seq !== citySearchSeq || !cityShell) return;
            var kw = keyword.toLowerCase();
            var localHits = HOT_CITIES.filter(function (c) {
              return c.name.toLowerCase().indexOf(kw) !== -1;
            }).map(function (c) {
              return { name: c.name, label: c.name, city: c.name, adcode: c.adcode, sub: "热门城市" };
            });
            renderSearchResults(keyword, localHits, true);
          });
      }, 350);
    }

    searchInput.addEventListener("input", triggerCitySearch);
    searchInput.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        var first = $(".city-result-item", bodyEl);
        if (first) {
          first.click();
        } else {
          var kw = searchInput.value.trim();
          if (kw) pickCity({ name: kw, city: kw, label: kw, adcode: "" });
        }
      }
    });
    clearBtn.addEventListener("click", function () {
      searchInput.value = "";
      triggerCitySearch();
      searchInput.focus();
    });

    renderDefaultSections();
    if (!isMobile) {
      setTimeout(function () {
        if (searchInput) searchInput.focus();
      }, 30);
    }
  }

  if (pickerOpenBtn) {
    pickerOpenBtn.addEventListener("click", function (event) {
      event.stopPropagation();
      if (cityShell) closeCityPop();
      else openCityPop(pickerOpenBtn);
    });
  }
  document.addEventListener("click", function () {
    closeCityPop();
  });

  // ---------- 专注计时（番茄钟） ----------
  var FOCUS_KEY = "cb.focus.until";
  var timerShell = null;
  var timerHandle = null;

  function buildTimerShell() {
    var shell = document.createElement("div");
    shell.className = "focus-timer";
    shell.innerHTML =
      '<span class="focus-ring"><span data-focus-left>25:00</span></span>' +
      '<span class="focus-meta"><strong data-focus-title>专注中</strong><small>完成一次 +1 次专注</small></span>' +
      '<button type="button" class="focus-stop" data-focus-stop>结束</button>';
    document.body.appendChild(shell);
    return shell;
  }

  function stopTimer(save) {
    if (timerHandle) {
      clearInterval(timerHandle);
      timerHandle = null;
    }
    store(FOCUS_KEY, "");
    if (timerShell) {
      timerShell.classList.remove("is-open");
    }
    if (save) {
      postJSON("/api/focus", { minutes: 25 }).catch(function () {});
    }
  }

  function tick() {
    if (!timerShell) return;
    var until = Number(store(FOCUS_KEY) || 0);
    var left = Math.max(0, Math.round((until - Date.now()) / 1000));
    var mins = Math.floor(left / 60);
    var secs = left % 60;
    text(
      $("[data-focus-left]", timerShell),
      (mins < 10 ? "0" : "") + mins + ":" + (secs < 10 ? "0" : "") + secs
    );
    if (left <= 0) {
      stopTimer(true);
    }
  }

  function startTimer(title) {
    if (!timerShell) timerShell = buildTimerShell();
    var until = Date.now() + 25 * 60 * 1000;
    store(FOCUS_KEY, String(until));
    text($("[data-focus-title]", timerShell), title || "专注中");
    timerShell.classList.add("is-open");
    if (timerHandle) clearInterval(timerHandle);
    tick();
    timerHandle = setInterval(tick, 1000);
  }

  var pendingFocus = Number(store(FOCUS_KEY) || 0);
  if (pendingFocus && pendingFocus > Date.now()) {
    if (!timerShell) timerShell = buildTimerShell();
    timerShell.classList.add("is-open");
    timerHandle = setInterval(tick, 1000);
    tick();
  } else if (pendingFocus) {
    store(FOCUS_KEY, "");
  }

  document.addEventListener("click", function (event) {
    var starter = event.target.closest("[data-focus-todo]");
    if (starter) {
      startTimer(starter.getAttribute("data-focus-title") || "专注中");
      return;
    }
    var stopper = event.target.closest("[data-focus-stop]");
    if (stopper) {
      stopTimer(false);
    }
  });

  // ---------- 命令面板（快速搜索） ----------
  var palette = null;
  var paletteInput = null;
  var paletteList = null;
  var paletteTimer = null;

  function buildPalette() {
    var shell = document.createElement("div");
    shell.className = "command-overlay";
    shell.innerHTML =
      '<div class="command-box" role="dialog" aria-modal="true" aria-label="快速搜索">' +
      '<div class="command-input"><svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/></svg>' +
      '<input type="search" placeholder="搜索通知、待办、班级…" data-command-input autocomplete="off">' +
      '<kbd>Esc</kbd></div>' +
      '<div class="command-results" data-command-results></div>' +
      "</div>";
    document.body.appendChild(shell);
    palette = shell;
    paletteInput = $("[data-command-input]", shell);
    paletteList = $("[data-command-results]", shell);

    shell.addEventListener("click", function (event) {
      if (event.target === shell) closePalette();
    });
    paletteInput.addEventListener("input", function () {
      if (paletteTimer) clearTimeout(paletteTimer);
      var value = paletteInput.value.trim();
      paletteTimer = setTimeout(function () {
        runSearch(value);
      }, 180);
    });
    return shell;
  }

  function renderResults(items) {
    if (!paletteList) return;
    paletteList.innerHTML = "";
    if (!items || !items.length) {
      paletteList.innerHTML =
        '<p class="command-empty">没有匹配结果，换个关键词试试。</p>';
      return;
    }
    items.forEach(function (item) {
      var link = document.createElement("a");
      link.className = "command-item";
      link.href = item.url || "#";
      link.innerHTML =
        '<span class="command-kind">' + (item.kind || "通知") + "</span>" +
        "<span class=\"command-title\"></span>" +
        '<span class="command-sub"></span>';
      link.querySelector(".command-title").textContent = item.title || "";
      link.querySelector(".command-sub").textContent = item.subtitle || "";
      paletteList.appendChild(link);
    });
  }

  function runSearch(keyword) {
    var url = "/api/search" + (keyword ? "?q=" + encodeURIComponent(keyword) : "");
    getJSON(url)
      .then(function (data) {
        renderResults(data.items || []);
      })
      .catch(function () {
        renderResults([]);
      });
  }

  function openPalette() {
    if (!palette) buildPalette();
    palette.classList.add("is-open");
    paletteInput.value = "";
    runSearch("");
    setTimeout(function () {
      paletteInput.focus();
    }, 30);
  }
  function closePalette() {
    if (palette) palette.classList.remove("is-open");
  }
  function togglePalette() {
    if (palette && palette.classList.contains("is-open")) closePalette();
    else openPalette();
  }

  document.addEventListener("click", function (event) {
    if (event.target.closest("[data-command-open]")) {
      event.preventDefault();
      openPalette();
    }
  });

  document.addEventListener("keydown", function (event) {
    var tag = (event.target.tagName || "").toLowerCase();
    var typing = tag === "input" || tag === "textarea" || event.target.isContentEditable;
    if (event.key === "Escape") {
      closePalette();
      closeCityPop();
      return;
    }
    if (!typing && (event.key === "/" || ((event.metaKey || event.ctrlKey) && event.key === "k"))) {
      event.preventDefault();
      togglePalette();
      return;
    }
    if (!typing && event.key === "f" && !event.metaKey && !event.ctrlKey) {
      var first = document.querySelector("[data-focus-todo]");
      if (first) {
        event.preventDefault();
        startTimer(first.getAttribute("data-focus-title") || "专注中");
      }
    }
  });

  // ---------- 热力图：月份刻度 + tooltip ----------
  var heatGrid = $("[data-heat-grid]");
  function fitHeatCells() {
    var wrap = $("[data-heat-wrap]");
    if (!heatGrid || !wrap) return 0;
    var cells = heatGrid.querySelectorAll(".heat-cell");
    if (cells.length < 8) return 12;
    var weeks = Math.round(cells.length / 7);
    var GAP = 3;
    var cs = window.getComputedStyle(wrap);
    var padX = (parseFloat(cs.paddingLeft) || 0) + (parseFloat(cs.paddingRight) || 0);
    var avail = wrap.clientWidth - padX - (20 /* 星期标签 */ + 6 /* gap */ + 2);
    var size = Math.floor((avail - (weeks - 1) * GAP) / weeks);
    if (size > 14) size = 14;
    if (size < 8) size = 8;
    wrap.style.setProperty("--heat-cell", size + "px");
    return size;
  }

  function renderHeatMonths() {
    var box = $("[data-heat-months]");
    if (!heatGrid || !box) return;
    var cells = heatGrid.querySelectorAll(".heat-cell");
    if (!cells.length) return;
    var size = fitHeatCells();
    var pitch = size + 3;
    var html = "";
    var lastMonth = -1;
    var lastCol = -99;
    for (var i = 0; i < cells.length; i++) {
      var d = cells[i].getAttribute("data-date");
      if (!d) continue;
      var parts = d.split("-");
      var month = parseInt(parts[1], 10);
      var day = parseInt(parts[2], 10);
      if (day === 1 || i === 0) {
        var col = Math.floor(i / 7);
        if (month !== lastMonth && col - lastCol >= 2) {
          html += '<span style="grid-column:' + (col + 1) + '">' + month + "月</span>";
          lastMonth = month;
          lastCol = col;
        }
      }
    }
    box.innerHTML = html;
    box.style.gridAutoColumns = pitch + "px";
  }
  renderHeatMonths();

  var heatResize = null;
  window.addEventListener("resize", function () {
    clearTimeout(heatResize);
    heatResize = setTimeout(renderHeatMonths, 160);
  });

  // 数据比服务端渲染更新时用接口覆盖
  function paintHeat() {
    if (!heatGrid || !window.fetch) return;
    fetch("/api/heatmap", { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d || !d.ok || !d.days || !d.days.length) return;
        var cells = heatGrid.querySelectorAll(".heat-cell");
        var start = 0;
        var firstCell = cells[0] && cells[0].getAttribute("data-date");
        if (firstCell) {
          for (var k = 0; k < d.days.length; k++) {
            if (d.days[k].date === firstCell) { start = k; break; }
          }
        }
        for (var i = 0; i < cells.length && start + i < d.days.length; i++) {
          var item = d.days[start + i];
          cells[i].className = "heat-cell heat-l" + item.level;
          cells[i].setAttribute("data-count", item.count);
          cells[i].setAttribute("title", item.date + " · 完成 " + item.count + " 项");
        }
      })
      .catch(function () {});
  }
  paintHeat();
  if (heatGrid) {
    heatGrid.addEventListener("mouseover", function (event) {
      var cell = event.target.closest(".heat-cell");
      if (!cell) return;
      cell.classList.add("is-hover");
    });
    heatGrid.addEventListener("mouseout", function (event) {
      var cell = event.target.closest(".heat-cell");
      if (cell) cell.classList.remove("is-hover");
    });
  }
})();
