"""ClassBoard 创新功能模块（创新思维实践课作品加分项）。

提供：
  * 每日一言（hitokoto 缓存，离线有内置兜底）
  * 位置天气（UAPI 天气 + 行政区划搜索/逆地理编码 + IP 定位，30 分钟内存缓存）
  * 智能优先级 Top3（截止时间 + 状态 + 任务龄综合打分）
  * 学习热力图（近 16 周完成情况）
  * 番茄专注（25 分钟计时 + 专注统计）
  * 通知智能拆条（把通知正文里的清单行变成可勾选子任务）
  * 全局命令面板搜索

设计原则：
  * 不新增第三方依赖（服务器 Python 3.6 + Flask 2.0.3）
  * 外部接口全部带超时与兜底，断网不影响主流程
  * 表结构用 CREATE TABLE IF NOT EXISTS 幂等创建，不改动既有表
"""

import ipaddress
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from flask import Blueprint, g, jsonify, request

bp = Blueprint("innovation", __name__)


@bp.before_request
def _require_login():
    """所有创新接口都要求登录，未登录直接 401，避免 500。"""
    if getattr(g, "user", None) is None:
        return jsonify(ok=False, error="请先登录"), 401
    return None

FALLBACK_QUOTES = [
    ("不积跬步，无以至千里；不积小流，无以成江海。", "荀子 · 劝学"),
    ("路漫漫其修远兮，吾将上下而求索。", "屈原 · 离骚"),
    ("纸上得来终觉浅，绝知此事要躬行。", "陆游 · 冬夜读书示子聿"),
    ("莫等闲，白了少年头，空悲切。", "岳飞 · 满江红"),
    ("业精于勤，荒于嬉；行成于思，毁于随。", "韩愈 · 进学解"),
    ("天行健，君子以自强不息。", "周易 · 乾卦"),
    ("博学之，审问之，慎思之，明辨之，笃行之。", "礼记 · 中庸"),
    ("长风破浪会有时，直挂云帆济沧海。", "李白 · 行路难"),
    ("千淘万漉虽辛苦，吹尽狂沙始到金。", "刘禹锡 · 浪淘沙"),
    ("少年易学老难成，一寸光阴不可轻。", "朱熹 · 偶成"),
    ("合抱之木，生于毫末；九层之台，起于累土。", "老子 · 道德经"),
    ("锲而舍之，朽木不折；锲而不舍，金石可镂。", "荀子 · 劝学"),
    ("黑发不知勤学早，白首方悔读书迟。", "颜真卿 · 劝学"),
    ("读书破万卷，下笔如有神。", "杜甫 · 奉赠韦左丞丈"),
    ("非淡泊无以明志，非宁静无以致远。", "诸葛亮 · 诫子书"),
    ("宝剑锋从磨砺出，梅花香自苦寒来。", "警世贤文"),
    ("会当凌绝顶，一览众山小。", "杜甫 · 望岳"),
    ("穷则变，变则通，通则久。", "周易 · 系辞"),
    ("知之者不如好之者，好之者不如乐之者。", "论语 · 雍也"),
    ("苟日新，日日新，又日新。", "礼记 · 大学"),
]

# UAPI 天气与地理信息接口（完全免费、无需注册，也可通过环境变量 UAPI_KEY 提高额度）
UAPI_BASE = "https://uapis.cn/api/v1"
UAPI_KEY = os.environ.get("UAPI_KEY", "").strip()

# UAPI (和风风格) weather_icon 图标码 → emoji
UAPI_ICON_EMOJI = {
    "100": "☀️",
    "101": "⛅",
    "102": "🌤️",
    "103": "⛅",
    "104": "☁️",
    "150": "🌙",
    "151": "☁️",
    "152": "☁️",
    "153": "☁️",
    "300": "🌦️",
    "301": "🌧️",
    "302": "⛈️",
    "303": "⛈️",
    "304": "⛈️",
    "305": "🌦️",
    "306": "🌧️",
    "307": "🌧️",
    "308": "⛈️",
    "309": "🌦️",
    "310": "⛈️",
    "311": "⛈️",
    "312": "⛈️",
    "313": "🌧️",
    "314": "🌦️",
    "315": "🌧️",
    "316": "🌧️",
    "317": "⛈️",
    "318": "⛈️",
    "350": "🌦️",
    "351": "🌧️",
    "399": "🌧️",
    "400": "🌨️",
    "401": "❄️",
    "402": "❄️",
    "403": "❄️",
    "404": "🌨️",
    "405": "🌨️",
    "406": "🌨️",
    "407": "🌨️",
    "408": "🌨️",
    "409": "❄️",
    "410": "❄️",
    "456": "🌨️",
    "457": "🌨️",
    "499": "❄️",
    "500": "🌫️",
    "501": "🌫️",
    "502": "🌫️",
    "503": "🌫️",
    "504": "🌫️",
    "507": "🌪️",
    "508": "🌪️",
    "509": "🌫️",
    "510": "🌫️",
    "511": "🌫️",
    "512": "🌫️",
    "513": "🌫️",
    "514": "🌫️",
    "515": "🌫️",
}

MUNICIPALITIES = set(["北京市", "上海市", "天津市", "重庆市"])

SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_quotes (
    day       TEXT PRIMARY KEY,
    text      TEXT NOT NULL,
    source    TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS focus_sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    todo_id    INTEGER,
    minutes    INTEGER NOT NULL DEFAULT 25,
    started_at TEXT NOT NULL,
    ended_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_focus_user ON focus_sessions (user_id, ended_at);

CREATE TABLE IF NOT EXISTS notice_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_id  INTEGER NOT NULL,
    title      TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (notice_id) REFERENCES notices (id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_notice_items_notice ON notice_items (notice_id);

CREATE TABLE IF NOT EXISTS item_done (
    user_id   INTEGER NOT NULL,
    item_id   INTEGER NOT NULL,
    done_at   TEXT NOT NULL,
    PRIMARY KEY (user_id, item_id)
);

CREATE TABLE IF NOT EXISTS personal_todos (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    title      TEXT NOT NULL,
    note       TEXT NOT NULL DEFAULT '',
    priority   TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('low', 'normal', 'high')),
    status     TEXT NOT NULL DEFAULT 'todo' CHECK (status IN ('todo', 'doing', 'done')),
    due_date   TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_personal_todos_user ON personal_todos (user_id, status, updated_at);

CREATE TABLE IF NOT EXISTS user_prefs (
    user_id    INTEGER PRIMARY KEY,
    prefs_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);
"""

_weather_cache = {}
_geo_cache = {}
_ip_cache = {}
_city_search_cache = {}


# ---------------------------------------------------------------------------
# 建表
# ---------------------------------------------------------------------------


def ensure_schema(db):
    db.executescript(SCHEMA)
    db.commit()


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------


def _get(url, timeout=6):
    req = urllib.request.Request(
        url, headers={"User-Agent": "curl/7.88 ClassBoard/2.0"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def _today():
    return datetime.now().strftime("%Y-%m-%d")


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _parse(value):
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------
# 每日一言
# ---------------------------------------------------------------------------


@bp.route("/api/quote")
def api_quote():
    db = g.db if hasattr(g, "db") else None
    from db import get_db

    db = get_db()
    day = _today()
    row = db.execute(
        "SELECT text, source FROM daily_quotes WHERE day = ?", (day,)
    ).fetchone()
    if row is not None and request.args.get("refresh") != "1":
        return jsonify(ok=True, text=row["text"], source=row["source"], day=day)

    text, source = None, "一言"
    try:
        raw = _get("https://v1.hitokoto.cn/?c=i&c=k&c=d&encode=json", timeout=5)
        data = json.loads(raw)
        text = (data.get("hitokoto") or "").strip()
        source = (data.get("from") or "").strip() or "一言"
    except Exception:
        text = None

    if not text:
        if request.args.get("refresh") == "1" and row is not None:
            pool = [q for q in FALLBACK_QUOTES if q[0] != row["text"]]
            index = int(time.time() * 1000) % len(pool) if pool else 0
            text, source = (pool or FALLBACK_QUOTES)[index]
        else:
            index = int(day.replace("-", "")) % len(FALLBACK_QUOTES)
            text, source = FALLBACK_QUOTES[index]

    db.execute(
        "INSERT OR REPLACE INTO daily_quotes (day, text, source, fetched_at) "
        "VALUES (?, ?, ?, ?)",
        (day, text, source, _now()),
    )
    db.commit()
    return jsonify(ok=True, text=text, source=source, day=day)


# ---------------------------------------------------------------------------
# 天气、定位与城市搜索（基于 UAPI: https://uapis.cn）
# ---------------------------------------------------------------------------


def _cache_get(cache, key, ttl):
    hit = cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    return None


def _cache_set(cache, key, value, max_size=500):
    if len(cache) >= max_size:
        cache.clear()
    cache[key] = (time.time(), value)


def _uapi_get(path, params=None, timeout=8):
    """请求 UAPI JSON 接口，返回 (status_code, data_dict)。"""
    url = UAPI_BASE + path
    if params:
        clean = {k: v for k, v in params.items() if v is not None and v != ""}
        if clean:
            url += "?" + urllib.parse.urlencode(clean)
    headers = {"User-Agent": "ClassBoard/2.0", "Accept": "application/json"}
    if UAPI_KEY:
        headers["X-API-Key"] = UAPI_KEY
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", "replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"message": raw}
        return err.code, body


def _pick_weather_emoji(icon_code, weather_text):
    code = str(icon_code or "").strip()
    if code in UAPI_ICON_EMOJI:
        return UAPI_ICON_EMOJI[code]
    text = weather_text or ""
    if "雷" in text:
        return "⛈️"
    if "暴雪" in text or "大雪" in text:
        return "❄️"
    if "雪" in text or "冰" in text:
        return "🌨️"
    if "暴雨" in text or "大雨" in text or "中雨" in text:
        return "🌧️"
    if "雨" in text:
        return "🌦️"
    if "雾" in text or "霾" in text or "沙" in text or "尘" in text:
        return "🌫️"
    if "阴" in text:
        return "☁️"
    if "云" in text:
        return "⛅"
    if "晴" in text:
        return "☀️"
    return "🌤️"


def _fmt_num(value):
    """格式化温度等数值：整数不带 .0，小数保留 1 位。"""
    if value is None or value == "":
        return "--"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(num - round(num)) < 0.05:
        return str(int(round(num)))
    return "{:.1f}".format(num)


def _clean_city_name(city, province=""):
    city = (city or "").strip()
    province = (province or "").strip()
    if city.endswith("城区") and province in MUNICIPALITIES:
        return province[:-1]
    if city in MUNICIPALITIES:
        return city[:-1]
    return city


def _format_location_label(city, district="", province="", fallback=""):
    clean_city = _clean_city_name(city, province)
    district = (district or "").strip()
    if clean_city and district and district != clean_city and district != city:
        return "{} · {}".format(clean_city, district)
    if clean_city:
        return clean_city
    if district:
        return district
    if province:
        return province[:-1] if province in MUNICIPALITIES else province
    return fallback or "当前位置"


def _format_wind(direction, power):
    direction = (direction or "").strip()
    power = (str(power) if power is not None else "").strip()
    if power and power[0].isdigit() and "级" not in power:
        power = power + "级"
    parts = [p for p in (direction, power) if p]
    return " ".join(parts)


def _weather_advice(weather_text, temp_val, wind_power, aqi_val):
    text = weather_text or ""
    advice = "天气不错，适合专注学习"
    try:
        t = float(temp_val)
    except (TypeError, ValueError):
        t = None

    if "雷" in text or "暴雨" in text or "大雨" in text:
        advice = "雨势较大，出门上课务必带伞"
    elif "雨" in text:
        advice = "有雨，出门记得带伞"
    elif "雪" in text or "冰" in text:
        advice = "有雪，路面可能湿滑，注意保暖"
    elif any(k in text for k in ("雾", "霾", "沙", "尘")) or (
        isinstance(aqi_val, (int, float)) and aqi_val >= 150
    ):
        advice = "空气或能见度一般，适合在室内自习"
    elif t is not None:
        if t >= 33:
            advice = "高温天气，注意防晒补水"
        elif t >= 27:
            advice = "有点热，适合去有空调的自习室"
        elif t <= 0:
            advice = "气温跌破冰点，穿厚实再出门"
        elif t <= 8:
            advice = "天冷了，记得多穿一件外套"
        elif t <= 15:
            advice = "早晚偏凉，出门带件薄外套"

    wind_nums = [int(n) for n in re.findall(r"\d+", str(wind_power or ""))]
    if wind_nums and max(wind_nums) >= 5:
        advice += "；风比较大"
    return advice


def _build_uapi_weather(payload, source="ip", label_hint=""):
    province = (payload.get("province") or "").strip()
    raw_city = (payload.get("city") or "").strip()
    district = (payload.get("district") or "").strip()
    adcode = str(payload.get("adcode") or "").strip()
    weather_text = (payload.get("weather") or "").strip() or "未知"
    icon_code = str(payload.get("weather_icon") or "").strip()

    temp_raw = payload.get("temperature")
    feels_raw = payload.get("feels_like")
    humidity = payload.get("humidity")
    wind_dir = payload.get("wind_direction") or ""
    wind_power = payload.get("wind_power") or ""
    aqi = payload.get("aqi")
    aqi_category = (payload.get("aqi_category") or "").strip()
    report_time = (payload.get("report_time") or "").strip()

    label = _format_location_label(raw_city, district, province, fallback=label_hint)
    clean_city = _clean_city_name(raw_city, province) or label_hint or label

    return {
        "ok": True,
        "source": source,
        "label": label,
        "city": clean_city,
        "district": district,
        "province": province,
        "adcode": adcode,
        "emoji": _pick_weather_emoji(icon_code, weather_text),
        "icon": icon_code,
        "desc": weather_text,
        "temp": _fmt_num(temp_raw),
        "feels": _fmt_num(feels_raw) if feels_raw is not None else "",
        "humidity": str(humidity) if humidity is not None else "",
        "wind": _format_wind(wind_dir, wind_power),
        "aqi": aqi,
        "aqi_category": aqi_category,
        "advice": _weather_advice(weather_text, temp_raw, wind_power, aqi),
        "report_time": report_time,
    }


def _extract_client_ip():
    """提取真实访客 IP（兼容 Cloudflare 与常规反向代理）。"""
    candidates = [
        request.headers.get("CF-Connecting-IP"),
        (request.headers.get("X-Forwarded-For") or "").split(",")[0],
        request.headers.get("X-Real-IP"),
        request.remote_addr,
    ]
    for raw in candidates:
        ip = (raw or "").strip()
        if ip:
            return ip
    return ""


def _is_public_ip(ip_text):
    if not ip_text:
        return False
    try:
        addr = ipaddress.ip_address(ip_text)
        return (
            addr.is_global
            and not addr.is_private
            and not addr.is_loopback
            and not addr.is_multicast
            and not addr.is_reserved
        )
    except ValueError:
        return False


def _reverse_geocode(lat, lon):
    """通过 UAPI /misc/district 根据经纬度反查最近的区县或城市。"""
    cache_key = "{:.2f},{:.2f}".format(lat, lon)
    cached = _cache_get(_geo_cache, cache_key, 6 * 3600)
    if cached is not None:
        return cached

    status, payload = _uapi_get(
        "/misc/district",
        {"lat": "{:.5f}".format(lat), "lng": "{:.5f}".format(lon), "limit": "12"},
        timeout=6,
    )
    if status != 200:
        return None

    results = payload.get("results") or []
    if not results:
        return None

    def dist_sq(item):
        center = item.get("center") or {}
        try:
            dlat = float(center.get("lat")) - lat
            dlng = float(center.get("lng")) - lon
            return dlat * dlat + dlng * dlng
        except (TypeError, ValueError):
            return 999999.0

    # 优先选离坐标最近的区县（带 adcode），其次城市，再次任意结果
    districts = [r for r in results if r.get("level") == "district" and r.get("adcode")]
    cities = [r for r in results if r.get("level") == "city" and (r.get("adcode") or r.get("name"))]
    provinces = [r for r in results if r.get("level") == "province" and r.get("adcode")]

    picked = None
    if districts:
        picked = min(districts, key=dist_sq)
    elif cities:
        picked = min(cities, key=dist_sq)
    elif provinces:
        picked = min(provinces, key=dist_sq)
    else:
        picked = results[0]

    info = {
        "adcode": str(picked.get("adcode") or "").strip(),
        "city": (picked.get("city") or picked.get("name") or "").strip(),
        "district": (picked.get("district") or "").strip(),
        "province": (picked.get("province") or "").strip(),
        "name": (picked.get("name") or "").strip(),
    }
    _cache_set(_geo_cache, cache_key, info)
    return info


def _locate_by_ip(ip_text):
    """通过 UAPI /network/ipinfo 解析公网访客 IP 所在城市。"""
    cached = _cache_get(_ip_cache, ip_text, 1800)
    if cached is not None:
        return cached

    try:
        status, payload = _uapi_get("/network/ipinfo", {"ip": ip_text}, timeout=5)
    except Exception:
        return None
    if status != 200:
        return None

    info = None
    lat = payload.get("latitude")
    lon = payload.get("longitude")
    if lat is not None and lon is not None:
        try:
            info = _reverse_geocode(float(lat), float(lon))
        except Exception:
            info = None

    if not info:
        region = (payload.get("region") or "").strip()
        parts = [p for p in region.split() if p and p not in ("中国", "内网IP", "保留")]
        if parts:
            info = {"city": parts[-1], "adcode": ""}

    if info:
        _cache_set(_ip_cache, ip_text, info)
    return info


@bp.route("/api/weather/cities")
def api_weather_cities():
    """搜索国内外城市与区县（由 UAPI /misc/district 驱动）。"""
    keyword = (request.args.get("q") or "").strip()
    if not keyword:
        return jsonify(ok=True, items=[])
    if len(keyword) > 40:
        keyword = keyword[:40]

    cache_key = keyword.lower()
    cached = _cache_get(_city_search_cache, cache_key, 3600)
    if cached is not None:
        return jsonify(ok=True, items=cached)

    try:
        status, payload = _uapi_get(
            "/misc/district", {"keywords": keyword, "limit": "15"}, timeout=6
        )
    except Exception:
        return jsonify(ok=False, error="城市搜索服务暂时不可用", items=[]), 503

    if status == 429:
        return jsonify(ok=False, error="搜索过于频繁，请稍后再试或直接按名称查询", items=[]), 429
    if status != 200:
        return jsonify(ok=True, items=[])

    raw_results = payload.get("results") or []
    # 先保留 city / district / 直辖市，没有时再兼容 street（映射到其上级区县）
    rank_order = {"city": 0, "district": 1, "province": 2, "street": 3}
    has_non_street = any(r.get("level") in ("city", "district", "province") for r in raw_results)

    items = []
    seen = set()
    for row in sorted(raw_results, key=lambda r: rank_order.get(r.get("level"), 9)):
        level = row.get("level") or ""
        if level == "street" and has_non_street:
            continue

        province = (row.get("province") or "").strip()
        city = (row.get("city") or "").strip()
        district = (row.get("district") or "").strip()
        country = (row.get("country") or "").strip()
        name = (row.get("name") or "").strip()
        adcode = str(row.get("adcode") or "").strip()

        # 非直辖市的省级结果放后面或略过（除非没有同名市/区）
        if level == "province" and province not in MUNICIPALITIES and any(
            r.get("level") in ("city", "district") for r in raw_results
        ):
            continue

        if level == "street":
            display_name = district or city or name
            query_city = _clean_city_name(city, province) or display_name
            label = _format_location_label(city, district, province, fallback=display_name)
            sub_parts = [p for p in (province, city) if p and p != display_name]
        elif level == "district":
            display_name = district or name
            query_city = _clean_city_name(city, province) or display_name
            label = _format_location_label(city, display_name, province, fallback=display_name)
            if province in MUNICIPALITIES:
                sub_parts = [province]
            else:
                sub_parts = [p for p in (province, query_city) if p and p != display_name]
        elif level == "province" and province in MUNICIPALITIES:
            display_name = province[:-1]
            query_city = display_name
            label = display_name
            sub_parts = ["直辖市"]
        else:
            display_name = _clean_city_name(name, province)
            query_city = display_name
            label = display_name
            sub_parts = [p for p in (province, country) if p and p != name and p != display_name]
            if country == "中国":
                sub_parts = [p for p in (province,) if p and p != name and p != display_name]

        if not display_name:
            continue

        dedup_key = (adcode or display_name.lower(), label)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        # 去重 sub_parts
        sub_clean = []
        for s in sub_parts:
            if s not in sub_clean:
                sub_clean.append(s)

        items.append(
            {
                "name": display_name,
                "label": label,
                "sub": " · ".join(sub_clean),
                "adcode": adcode,
                "city": query_city,
                "level": level,
            }
        )
        if len(items) >= 10:
            break

    _cache_set(_city_search_cache, cache_key, items)
    return jsonify(ok=True, items=items)


@bp.route("/api/weather")
def api_weather():
    lat_raw = (request.args.get("lat") or "").strip()
    lon_raw = (request.args.get("lon") or "").strip()
    adcode = (request.args.get("adcode") or "").strip()
    city = (request.args.get("city") or "").strip()
    label_hint = (request.args.get("label") or "").strip()

    source = "city"
    query_params = {"extended": "true"}
    cache_key = ""

    if lat_raw and lon_raw:
        try:
            lat = float(lat_raw)
            lon = float(lon_raw)
            if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                raise ValueError("out of range")
        except ValueError:
            return jsonify(ok=False, error="坐标格式不正确"), 400

        source = "geo"
        try:
            geo = _reverse_geocode(lat, lon)
        except Exception:
            geo = None

        if geo and geo.get("adcode"):
            query_params["adcode"] = geo["adcode"]
            cache_key = "adcode:" + geo["adcode"]
            label_hint = _format_location_label(
                geo.get("city"), geo.get("district"), geo.get("province"), geo.get("name")
            )
        elif geo and (geo.get("city") or geo.get("name")):
            city_name = geo.get("city") or geo.get("name")
            query_params["city"] = city_name
            cache_key = "city:" + city_name.lower()
            label_hint = city_name
        else:
            # 反查失败时回退到 IP 定位，避免直接报错
            source = "ip"
            cache_key = "ip:auto"
    elif adcode:
        query_params["adcode"] = adcode
        cache_key = "adcode:" + adcode
    elif city:
        query_params["city"] = city
        cache_key = "city:" + city.lower()
        if not label_hint:
            label_hint = city
    else:
        source = "ip"
        client_ip = _extract_client_ip()
        if _is_public_ip(client_ip):
            located = _locate_by_ip(client_ip)
            if located and located.get("adcode"):
                query_params["adcode"] = located["adcode"]
                cache_key = "adcode:" + located["adcode"]
            elif located and located.get("city"):
                query_params["city"] = located["city"]
                cache_key = "city:" + located["city"].lower()
            else:
                cache_key = "ip:auto"
        else:
            # 本机开发或内网访问：不传 city/adcode，由 UAPI 自动按出口公网 IP 定位
            cache_key = "ip:local"

    cached = _cache_get(_weather_cache, cache_key, 1800)
    if cached is not None:
        result = dict(cached)
        result["source"] = source
        return jsonify(result)

    try:
        status, payload = _uapi_get("/misc/weather", query_params, timeout=8)
    except Exception:
        return jsonify(ok=False, error="天气服务暂时不可用"), 503

    # 如果按 adcode 查不到且同时有 city，自动用 city 兜底一次
    if status != 200 and query_params.get("adcode") and city:
        try:
            status, payload = _uapi_get(
                "/misc/weather", {"city": city, "extended": "true"}, timeout=8
            )
        except Exception:
            return jsonify(ok=False, error="天气服务暂时不可用"), 503

    # 自动 IP 模式若定位失败，回落到北京保证卡片可用
    if status != 200 and source == "ip" and query_params.get("city") != "北京":
        try:
            status, payload = _uapi_get(
                "/misc/weather", {"city": "北京", "extended": "true"}, timeout=8
            )
        except Exception:
            return jsonify(ok=False, error="天气服务暂时不可用"), 503

    if status == 404:
        return jsonify(ok=False, error="未找到该城市的天气数据"), 404
    if status == 429:
        return jsonify(ok=False, error="天气查询过于频繁，请稍后再试"), 429
    if status != 200 or not isinstance(payload, dict) or payload.get("temperature") is None:
        return jsonify(ok=False, error=payload.get("message") or "天气服务暂时不可用"), 503

    data = _build_uapi_weather(payload, source=source, label_hint=label_hint)
    _cache_set(_weather_cache, cache_key, data)
    return jsonify(data)


# ---------------------------------------------------------------------------
# 智能优先级
# ---------------------------------------------------------------------------


def priority_score(todo):
    """给一条待办打分：越大概率今天该做，分数越高。"""
    status = todo.get("status")
    if status == "done":
        return 0

    score = 10.0
    due = _parse(todo.get("due_at"))
    reason = "没有截止时间，可以安排在后面"

    if due is not None:
        hours = (due - datetime.now()).total_seconds() / 3600.0
        if hours < 0:
            score = 100 + min(20, abs(hours) / 24.0)
            reason = "已经逾期，先去处理它"
        elif hours <= 6:
            score = 90
            reason = "6 小时内截止，时间很紧"
        elif hours <= 24:
            score = 76
            reason = "24 小时内截止"
        elif hours <= 72:
            score = 56
            reason = "3 天内截止"
        elif hours <= 24 * 7:
            score = 36
            reason = "本周内截止"
        else:
            score = 22
            reason = "还早，但可以先规划"

    if status == "doing":
        score += 9
        reason += "，且你已经在推进"
    else:
        score += 3

    created = _parse(todo.get("created_at"))
    if created is not None:
        age_days = (datetime.now() - created).total_seconds() / 86400.0
        score += min(8.0, max(0.0, age_days) * 0.6)

    return round(score, 1), reason


@bp.route("/api/top3")
def api_top3():
    from db import get_db

    db = get_db()
    rows = db.execute(
        """
        SELECT t.id, t.status, t.due_at, t.created_at, n.title, n.content,
               c.id AS class_id, c.name AS class_name
        FROM todos t
        JOIN notices n ON n.id = t.notice_id
        JOIN classes c ON c.id = n.class_id
        WHERE t.user_id = ? AND t.status != 'done'
        """,
        (g.user["id"],),
    ).fetchall()

    scored = []
    for row in rows:
        item = dict(row)
        score, reason = priority_score(item)
        item["score"] = score
        item["reason"] = reason
        scored.append(item)

    scored.sort(key=lambda x: (-x["score"], x["due_at"] or "9999"))
    return jsonify(ok=True, items=scored[:3], total=len(scored))


# ---------------------------------------------------------------------------
# 学习热力图 + 个人统计
# ---------------------------------------------------------------------------


@bp.route("/api/heatmap")
def api_heatmap():
    from db import get_db

    weeks = 16
    db = get_db()
    since = (datetime.now() - timedelta(days=7 * weeks + 7)).strftime("%Y-%m-%d")
    rows = db.execute(
        """
        SELECT substr(updated_at, 1, 10) AS day, COUNT(*) AS cnt
        FROM todos
        WHERE user_id = ? AND status = 'done' AND updated_at >= ?
        GROUP BY day
        """,
        (g.user["id"], since),
    ).fetchall()
    counts = {row["day"]: row["cnt"] for row in rows}

    # 以周一为起点，生成完整网格
    today = datetime.now().date()
    start = today - timedelta(days=today.weekday() + 7 * (weeks - 1))
    days = []
    for i in range(weeks * 7):
        d = start + timedelta(days=i)
        key = d.strftime("%Y-%m-%d")
        count = counts.get(key, 0)
        level = 0
        if count >= 5:
            level = 4
        elif count >= 3:
            level = 3
        elif count >= 2:
            level = 2
        elif count >= 1:
            level = 1
        days.append({"date": key, "count": count, "level": level})

    total = sum(counts.values())
    active_days = len([k for k, v in counts.items() if v > 0])
    return jsonify(
        ok=True,
        days=days,
        total=total,
        active_days=active_days,
        weeks=weeks,
        start=start.strftime("%Y-%m-%d"),
    )


@bp.route("/api/me/stats")
def api_me_stats():
    from db import get_db

    db = get_db()
    uid = g.user["id"]

    # 专注统计
    focus = db.execute(
        """
        SELECT COUNT(*) AS sessions,
               COALESCE(SUM(minutes), 0) AS minutes
        FROM focus_sessions WHERE user_id = ?
        """,
        (uid,),
    ).fetchone()
    focus_week = db.execute(
        """
        SELECT COALESCE(SUM(minutes), 0) AS minutes
        FROM focus_sessions WHERE user_id = ? AND ended_at >= ?
        """,
        (uid, (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")),
    ).fetchone()

    # 本周 / 上周完成数
    week_ago = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    two_weeks = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d %H:%M:%S")
    this_week = db.execute(
        "SELECT COUNT(*) FROM todos WHERE user_id = ? AND status = 'done' AND updated_at >= ?",
        (uid, week_ago),
    ).fetchone()[0]
    last_week = db.execute(
        "SELECT COUNT(*) FROM todos WHERE user_id = ? AND status = 'done' "
        "AND updated_at >= ? AND updated_at < ?",
        (uid, two_weeks, week_ago),
    ).fetchone()[0]

    # 我的完成率
    total = db.execute("SELECT COUNT(*) FROM todos WHERE user_id = ?", (uid,)).fetchone()[0]
    done = db.execute(
        "SELECT COUNT(*) FROM todos WHERE user_id = ? AND status = 'done'", (uid,)
    ).fetchone()[0]
    rate = int(round(done * 100.0 / total)) if total else 0

    # 班级排名（按完成率）
    rank, class_total = 0, 0
    rows = db.execute(
        """
        SELECT t.user_id,
               SUM(CASE WHEN t.status = 'done' THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS r
        FROM todos t
        JOIN notices n ON n.id = t.notice_id
        WHERE n.class_id IN (SELECT class_id FROM memberships WHERE user_id = ?)
        GROUP BY t.user_id
        ORDER BY r DESC
        """,
        (uid,),
    ).fetchall()
    class_total = len(rows)
    for index, row in enumerate(rows, start=1):
        if row["user_id"] == uid:
            rank = index
            break

    return jsonify(
        ok=True,
        focus={
            "sessions": focus["sessions"],
            "minutes": focus["minutes"],
            "week_minutes": focus_week["minutes"],
        },
        week={"this": this_week, "last": last_week},
        completion={"rate": rate, "done": done, "total": total},
        rank={"rank": rank, "of": class_total},
    )


# ---------------------------------------------------------------------------
# 番茄专注
# ---------------------------------------------------------------------------


@bp.route("/api/focus", methods=["POST"])
def api_focus():
    from db import get_db

    payload = request.get_json(silent=True) or request.form
    try:
        minutes = int(payload.get("minutes") or 25)
    except (TypeError, ValueError):
        minutes = 25
    minutes = max(1, min(180, minutes))
    todo_id = payload.get("todo_id")
    try:
        todo_id = int(todo_id) if todo_id else None
    except (TypeError, ValueError):
        todo_id = None

    db = get_db()
    if todo_id is not None:
        owned = db.execute(
            "SELECT 1 FROM todos WHERE id = ? AND user_id = ?", (todo_id, g.user["id"])
        ).fetchone()
        if owned is None:
            todo_id = None

    started = (datetime.now() - timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")
    db.execute(
        "INSERT INTO focus_sessions (user_id, todo_id, minutes, started_at, ended_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (g.user["id"], todo_id, minutes, started, _now()),
    )
    db.commit()
    total = db.execute(
        "SELECT COALESCE(SUM(minutes), 0) FROM focus_sessions WHERE user_id = ?",
        (g.user["id"],),
    ).fetchone()[0]
    return jsonify(ok=True, minutes=minutes, total_minutes=total)


# ---------------------------------------------------------------------------
# 通知智能拆条
# ---------------------------------------------------------------------------

_BULLET_RE = re.compile(
    r"^\s*(?:[-*•·—]+\s*|\d{1,2}\s*[.、)）]\s*|[（(]\d{1,2}[)）]\s*|[①②③④⑤⑥⑦⑧⑨⑩]\s*)"
)


def extract_checklist(content):
    """从通知正文里提取清单行，返回最多 8 条子任务标题。"""
    items = []
    seen = set()
    for raw_line in (content or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _BULLET_RE.match(line):
            title = _BULLET_RE.sub("", line).strip(" 。；;，,")
            if 2 <= len(title) <= 60 and title not in seen:
                seen.add(title)
                items.append(title)
        if len(items) >= 8:
            break
    return items


def save_checklist(db, notice_id, content):
    items = extract_checklist(content)
    for index, title in enumerate(items):
        db.execute(
            "INSERT INTO notice_items (notice_id, title, sort_order) VALUES (?, ?, ?)",
            (notice_id, title, index),
        )
    return len(items)


def load_checklist(db, notice_ids, user_id):
    """批量取通知清单，附带我的勾选状态。"""
    if not notice_ids:
        return {}
    placeholders = ",".join("?" for _ in notice_ids)
    rows = db.execute(
        "SELECT i.id, i.notice_id, i.title, i.sort_order, "
        "(SELECT 1 FROM item_done d WHERE d.item_id = i.id AND d.user_id = ?) AS done "
        "FROM notice_items i WHERE i.notice_id IN ({}) ORDER BY i.sort_order".format(
            placeholders
        ),
        [user_id] + list(notice_ids),
    ).fetchall()
    grouped = {}
    for row in rows:
        grouped.setdefault(row["notice_id"], []).append(
            {"id": row["id"], "title": row["title"], "done": bool(row["done"])}
        )
    return grouped


@bp.route("/api/items/<int:item_id>/toggle", methods=["POST"])
def api_toggle_item(item_id):
    from db import get_db

    db = get_db()
    row = db.execute(
        """
        SELECT i.id FROM notice_items i
        JOIN notices n ON n.id = i.notice_id
        JOIN memberships m ON m.class_id = n.class_id
        WHERE i.id = ? AND m.user_id = ?
        """,
        (item_id, g.user["id"]),
    ).fetchone()
    if row is None:
        return jsonify(ok=False, error="清单项不存在"), 404

    done = db.execute(
        "SELECT 1 FROM item_done WHERE user_id = ? AND item_id = ?",
        (g.user["id"], item_id),
    ).fetchone()
    if done:
        db.execute(
            "DELETE FROM item_done WHERE user_id = ? AND item_id = ?",
            (g.user["id"], item_id),
        )
        state = False
    else:
        db.execute(
            "INSERT INTO item_done (user_id, item_id, done_at) VALUES (?, ?, ?)",
            (g.user["id"], item_id, _now()),
        )
        state = True
    db.commit()
    return jsonify(ok=True, done=state, item_id=item_id)


# ---------------------------------------------------------------------------
# 全局搜索（命令面板）
# ---------------------------------------------------------------------------


@bp.route("/api/search")
def api_search():
    from db import get_db

    db = get_db()
    keyword = (request.args.get("q") or "").strip()
    uid = g.user["id"]

    # 空关键词：给出「最近的通知 + 我的班级」，打开面板就能直接跳转
    if not keyword:
        recent = db.execute(
            """
            SELECT n.id, n.title, n.created_at, c.id AS class_id, c.name AS class_name
            FROM notices n
            JOIN classes c ON c.id = n.class_id
            JOIN memberships m ON m.class_id = c.id
            WHERE m.user_id = ?
              AND (
                  COALESCE(n.target_scope, 'all') != 'selected'
                  OR m.role = 'admin'
                  OR EXISTS (
                      SELECT 1 FROM notice_targets nt
                      WHERE nt.notice_id = n.id AND nt.user_id = m.user_id
                  )
              )
            ORDER BY n.id DESC
            LIMIT 8
            """,
            (uid,),
        ).fetchall()
        items = [
            {
                "kind": "通知",
                "title": row["title"],
                "subtitle": "{} · {}".format(row["class_name"], (row["created_at"] or "")[:16]),
                "url": "/classes/{}".format(row["class_id"]),
            }
            for row in recent
        ]
        return jsonify(ok=True, items=items, keyword="")

    like = "%{}%".format(keyword)
    classes = db.execute(
        """
        SELECT c.id, c.name, c.semester
        FROM classes c JOIN memberships m ON m.class_id = c.id
        WHERE m.user_id = ? AND (c.name LIKE ? OR c.semester LIKE ?)
        LIMIT 5
        """,
        (uid, like, like),
    ).fetchall()
    notices = db.execute(
        """
        SELECT n.id, n.title, n.content, n.created_at,
               c.id AS class_id, c.name AS class_name
        FROM notices n
        JOIN classes c ON c.id = n.class_id
        JOIN memberships m ON m.class_id = c.id
        WHERE m.user_id = ? AND (n.title LIKE ? OR n.content LIKE ?)
          AND (
              COALESCE(n.target_scope, 'all') != 'selected'
              OR m.role = 'admin'
              OR EXISTS (
                  SELECT 1 FROM notice_targets nt
                  WHERE nt.notice_id = n.id AND nt.user_id = m.user_id
              )
          )
        ORDER BY n.id DESC
        LIMIT 8
        """,
        (uid, like, like),
    ).fetchall()

    items = []
    for row in classes:
        items.append(
            {
                "kind": "班级",
                "title": row["name"],
                "subtitle": row["semester"] or "",
                "url": "/classes/{}".format(row["id"]),
            }
        )
    for row in notices:
        content = (row["content"] or "").replace("\n", " ")
        items.append(
            {
                "kind": "通知",
                "title": row["title"],
                "subtitle": "{} · {}".format(row["class_name"], content[:46]),
                "url": "/classes/{}".format(row["class_id"]),
            }
        )

    return jsonify(
        ok=True,
        items=items,
        keyword=keyword,
        classes=[dict(row) for row in classes],
        todos=[
            {
                "id": row["id"],
                "title": row["title"],
                "class_id": row["class_id"],
                "class_name": row["class_name"],
            }
            for row in notices
        ],
    )


# ---------------------------------------------------------------------------
# 学习周报（每周复盘卡片）
# ---------------------------------------------------------------------------

WEEKDAY_CN = ["一", "二", "三", "四", "五", "六", "日"]


def _fmt_day(d):
    return d.strftime("%Y-%m-%d")


def _week_bounds(offset_weeks=0):
    """返回 (周一, 周日) 的 date，offset_weeks=-1 表示上一周。"""
    today = datetime.now().date()
    monday = today - timedelta(days=today.weekday()) + timedelta(weeks=offset_weeks)
    return monday, monday + timedelta(days=6)


def _range_stats(db, user_id, start_day, end_day):
    since = start_day.strftime("%Y-%m-%d 00:00:00")
    until = end_day.strftime("%Y-%m-%d 23:59:59")
    done = db.execute(
        "SELECT COUNT(*) FROM todos WHERE user_id = ? AND status = 'done' "
        "AND updated_at BETWEEN ? AND ?",
        (user_id, since, until),
    ).fetchone()[0]
    total = db.execute(
        "SELECT COUNT(*) FROM todos WHERE user_id = ? AND created_at <= ?",
        (user_id, until),
    ).fetchone()[0]
    focus = db.execute(
        "SELECT COALESCE(SUM(minutes), 0) FROM focus_sessions WHERE user_id = ? "
        "AND ended_at BETWEEN ? AND ?",
        (user_id, since, until),
    ).fetchone()[0]
    return {
        "done": done,
        "total": total,
        "rate": int(round(done * 100.0 / total)) if total else 0,
        "focus": int(focus or 0),
    }


def weekly_report(db, user_id):
    """生成本周 + 上周对比数据，供 /report 页面渲染。"""
    monday, sunday = _week_bounds(0)
    last_monday, last_sunday = _week_bounds(-1)

    this_week = _range_stats(db, user_id, monday, sunday)
    last_week = _range_stats(db, user_id, last_monday, last_sunday)

    # 本周逐日完成数
    rows = db.execute(
        "SELECT substr(updated_at, 1, 10) AS day, COUNT(*) AS cnt FROM todos "
        "WHERE user_id = ? AND status = 'done' AND updated_at BETWEEN ? AND ? "
        "GROUP BY day",
        (user_id, monday.strftime("%Y-%m-%d 00:00:00"), sunday.strftime("%Y-%m-%d 23:59:59")),
    ).fetchall()
    day_counts = {row["day"]: row["cnt"] for row in rows}
    days = []
    peak = 1
    for offset in range(7):
        day = monday + timedelta(days=offset)
        count = day_counts.get(_fmt_day(day), 0)
        peak = max(peak, count)
        days.append(
            {
                "date": _fmt_day(day),
                "label": WEEKDAY_CN[offset],
                "count": count,
                "is_today": day == datetime.now().date(),
            }
        )
    for item in days:
        item["percent"] = int(round(item["count"] * 100.0 / peak)) if peak else 0

    # 本周按班级完成情况
    class_rows = db.execute(
        "SELECT c.id, c.name, "
        "SUM(CASE WHEN t.status = 'done' AND t.updated_at BETWEEN ? AND ? THEN 1 ELSE 0 END) AS done_cnt, "
        "COUNT(t.id) AS total_cnt "
        "FROM classes c "
        "JOIN memberships m ON m.class_id = c.id AND m.user_id = ? "
        "LEFT JOIN notices n ON n.class_id = c.id "
        "LEFT JOIN todos t ON t.notice_id = n.id AND t.user_id = ? "
        "GROUP BY c.id, c.name ORDER BY c.id",
        (
            monday.strftime("%Y-%m-%d 00:00:00"),
            sunday.strftime("%Y-%m-%d 23:59:59"),
            user_id,
            user_id,
        ),
    ).fetchall()
    classes = []
    for row in class_rows:
        total_cnt = row["total_cnt"] or 0
        done_cnt = row["done_cnt"] or 0
        classes.append(
            {
                "id": row["id"],
                "name": row["name"],
                "done": done_cnt,
                "total": total_cnt,
                "percent": int(round(done_cnt * 100.0 / total_cnt)) if total_cnt else 0,
            }
        )

    # 本周新增 / 逾期
    new_count = db.execute(
        "SELECT COUNT(*) FROM todos WHERE user_id = ? AND created_at BETWEEN ? AND ?",
        (user_id, monday.strftime("%Y-%m-%d 00:00:00"), sunday.strftime("%Y-%m-%d 23:59:59")),
    ).fetchone()[0]
    now_text_ = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    overdue = db.execute(
        "SELECT COUNT(*) FROM todos WHERE user_id = ? AND status != 'done' "
        "AND due_at IS NOT NULL AND due_at < ?",
        (user_id, now_text_),
    ).fetchone()[0]

    # 连续完成天数
    streak = 0
    cursor = datetime.now().date()
    all_done_days = {
        r["day"]
        for r in db.execute(
            "SELECT DISTINCT substr(updated_at, 1, 10) AS day FROM todos "
            "WHERE user_id = ? AND status = 'done'",
            (user_id,),
        ).fetchall()
    }
    guard = 0
    while guard < 400:
        key = _fmt_day(cursor)
        if key in all_done_days:
            streak += 1
            cursor -= timedelta(days=1)
        elif streak == 0 and key == _fmt_day(datetime.now().date()):
            cursor -= timedelta(days=1)
        else:
            break
        guard += 1

    delta = this_week["done"] - last_week["done"]
    if this_week["done"] == 0:
        headline = "本周暂无完成记录"
        advice = "先挑一件最快的待办处理掉吧。"
        mood = "warn"
    elif delta > 0:
        headline = "比上周多完成 %d 项" % delta
        advice = "这周推进得不错，继续保持。"
        mood = "up"
    elif delta == 0:
        headline = "和上周持平"
        advice = "节奏比较稳定，按计划推进即可。"
        mood = "flat"
    else:
        headline = "比上周少完成 %d 项" % abs(delta)
        advice = "这周完成得少一些，有大任务可以先拆小一点做。"
        mood = "down"

    return {
        "monday": _fmt_day(monday),
        "sunday": _fmt_day(sunday),
        "this_week": this_week,
        "last_week": last_week,
        "delta": delta,
        "days": days,
        "classes": classes,
        "new_count": new_count,
        "overdue": overdue,
        "streak": streak,
        "headline": headline,
        "advice": advice,
        "mood": mood,
        "max_day": peak,
    }


# ---------------------------------------------------------------------------
# 8. 个人私密待办（仅本人可见，支持一键状态循环与排序）
# ---------------------------------------------------------------------------

_PT_PRIORITIES = ("high", "normal", "low")
_PT_STATUSES = ("todo", "doing", "done")
_PT_CYCLE = {"todo": "doing", "doing": "done", "done": "todo"}
_PT_STATUS_LABELS = {"todo": "待办", "doing": "进行中", "done": "已完成"}
_PT_PRIORITY_LABELS = {"high": "高优", "normal": "普通", "low": "低"}

_WB_ACCENTS = ("cobalt", "violet", "emerald", "amber")
_WB_DENSITIES = ("comfortable", "compact")
_WB_WIDGET_IDS = ("upcoming", "classes")
_WB_SPANS = ("narrow", "half", "wide", "full")

DEFAULT_WORKBENCH_PREFS = {
    "accent": "cobalt",
    "density": "comfortable",
    "live_alerts": True,
    "widgets": [
        {"id": "upcoming", "visible": True, "span": "wide"},
        {"id": "classes", "visible": True, "span": "narrow"},
    ],
}


def _normalize_due_date(raw):
    val = (raw or "").strip()
    if not val:
        return ""
    if re.match(r"^\d{4}-\d{2}-\d{2}$", val):
        try:
            datetime.strptime(val, "%Y-%m-%d")
            return val
        except ValueError:
            return ""
    return ""


def _serialize_personal_todo(row):
    due_date = row["due_date"] or ""
    due_state = "none"
    due_label = ""
    if due_date:
        today = datetime.now().date()
        try:
            d = datetime.strptime(due_date, "%Y-%m-%d").date()
            diff = (d - today).days
            if row["status"] == "done":
                due_state = "done"
                due_label = due_date[5:]
            elif diff < 0:
                due_state = "overdue"
                due_label = "逾期 %d 天" % abs(diff)
            elif diff == 0:
                due_state = "soon"
                due_label = "今天截止"
            elif diff == 1:
                due_state = "soon"
                due_label = "明天截止"
            elif diff <= 3:
                due_state = "soon"
                due_label = "%d 天内" % diff
            else:
                due_state = "normal"
                due_label = due_date[5:]
        except ValueError:
            due_date = ""
    return {
        "id": row["id"],
        "title": row["title"],
        "note": row["note"] or "",
        "priority": row["priority"],
        "priority_label": _PT_PRIORITY_LABELS.get(row["priority"], "普通"),
        "status": row["status"],
        "status_label": _PT_STATUS_LABELS.get(row["status"], "待办"),
        "due_date": due_date,
        "due_state": due_state,
        "due_label": due_label,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_personal_todos(db, user_id):
    rows = db.execute(
        """
        SELECT id, title, note, priority, status, due_date, created_at, updated_at
        FROM personal_todos
        WHERE user_id = ?
        ORDER BY
            CASE status WHEN 'doing' THEN 0 WHEN 'todo' THEN 1 ELSE 2 END,
            CASE priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END,
            CASE WHEN due_date = '' THEN 1 ELSE 0 END,
            due_date ASC,
            id DESC
        """,
        (user_id,),
    ).fetchall()
    return [_serialize_personal_todo(r) for r in rows]


def _sanitize_workbench_prefs(raw):
    if not isinstance(raw, dict):
        raw = {}
    accent = raw.get("accent") if raw.get("accent") in _WB_ACCENTS else DEFAULT_WORKBENCH_PREFS["accent"]
    density = raw.get("density") if raw.get("density") in _WB_DENSITIES else DEFAULT_WORKBENCH_PREFS["density"]
    live_alerts = bool(raw.get("live_alerts", True))

    default_map = {w["id"]: dict(w) for w in DEFAULT_WORKBENCH_PREFS["widgets"]}
    seen = set()
    widgets = []
    raw_widgets = raw.get("widgets")
    if isinstance(raw_widgets, list):
        for item in raw_widgets:
            if not isinstance(item, dict):
                continue
            wid = item.get("id")
            if wid not in default_map or wid in seen:
                continue
            seen.add(wid)
            span = item.get("span") if item.get("span") in _WB_SPANS else default_map[wid]["span"]
            widgets.append({
                "id": wid,
                "visible": bool(item.get("visible", True)),
                "span": span,
            })
    for w in DEFAULT_WORKBENCH_PREFS["widgets"]:
        if w["id"] not in seen:
            widgets.append(dict(w))

    return {
        "accent": accent,
        "density": density,
        "live_alerts": live_alerts,
        "widgets": widgets,
    }


def load_user_prefs(db, user_id):
    row = db.execute(
        "SELECT prefs_json FROM user_prefs WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if not row or not row["prefs_json"]:
        return _sanitize_workbench_prefs({})
    try:
        parsed = json.loads(row["prefs_json"])
    except Exception:
        parsed = {}
    return _sanitize_workbench_prefs(parsed)


@bp.route("/api/personal-todos", methods=["GET", "POST"])
def api_personal_todos():
    from db import get_db

    db = get_db()
    if request.method == "GET":
        items = list_personal_todos(db, g.user["id"])
        open_cnt = sum(1 for x in items if x["status"] != "done")
        return jsonify(ok=True, items=items, open_count=open_cnt, total=len(items))

    data = request.get_json(silent=True) or request.form or {}
    title = (data.get("title") or "").strip()
    if not title:
        return jsonify(ok=False, error="请输入待办内容"), 400
    if len(title) > 100:
        title = title[:100]

    note = (data.get("note") or "").strip()[:240]
    priority = (data.get("priority") or "normal").strip()
    if priority not in _PT_PRIORITIES:
        priority = "normal"
    due_date = _normalize_due_date(data.get("due_date"))
    ts = _now()

    cur = db.execute(
        """
        INSERT INTO personal_todos (user_id, title, note, priority, status, due_date, created_at, updated_at)
        VALUES (?, ?, ?, ?, 'todo', ?, ?, ?)
        """,
        (g.user["id"], title, note, priority, due_date, ts, ts),
    )
    db.commit()
    row = db.execute(
        "SELECT id, title, note, priority, status, due_date, created_at, updated_at "
        "FROM personal_todos WHERE id = ? AND user_id = ?",
        (cur.lastrowid, g.user["id"]),
    ).fetchone()
    return jsonify(ok=True, item=_serialize_personal_todo(row)), 201


@bp.route("/api/personal-todos/<int:pid>/cycle", methods=["POST"])
def api_personal_todo_cycle(pid):
    from db import get_db

    db = get_db()
    row = db.execute(
        "SELECT id, status FROM personal_todos WHERE id = ? AND user_id = ?",
        (pid, g.user["id"]),
    ).fetchone()
    if not row:
        return jsonify(ok=False, error="待办不存在"), 404

    data = request.get_json(silent=True) or {}
    requested = (data.get("status") or "").strip()
    new_status = requested if requested in _PT_STATUSES else _PT_CYCLE.get(row["status"], "todo")
    db.execute(
        "UPDATE personal_todos SET status = ?, updated_at = ? WHERE id = ? AND user_id = ?",
        (new_status, _now(), pid, g.user["id"]),
    )
    db.commit()
    updated = db.execute(
        "SELECT id, title, note, priority, status, due_date, created_at, updated_at "
        "FROM personal_todos WHERE id = ? AND user_id = ?",
        (pid, g.user["id"]),
    ).fetchone()
    return jsonify(ok=True, item=_serialize_personal_todo(updated))


@bp.route("/api/personal-todos/<int:pid>/delete", methods=["POST"])
def api_personal_todo_delete(pid):
    from db import get_db

    db = get_db()
    cur = db.execute(
        "DELETE FROM personal_todos WHERE id = ? AND user_id = ?",
        (pid, g.user["id"]),
    )
    db.commit()
    if cur.rowcount == 0:
        return jsonify(ok=False, error="待办不存在"), 404
    return jsonify(ok=True, deleted_id=pid)


# ---------------------------------------------------------------------------
# 9. 工作台偏好配置（定制排版 + 主题强调色，跨电脑/手机同步）
# ---------------------------------------------------------------------------


@bp.route("/api/workbench/prefs", methods=["GET", "POST"])
def api_workbench_prefs():
    from db import get_db

    db = get_db()
    if request.method == "GET":
        return jsonify(ok=True, prefs=load_user_prefs(db, g.user["id"]))

    raw = request.get_json(silent=True) or {}
    if raw.get("reset"):
        prefs = _sanitize_workbench_prefs({})
    else:
        prefs = _sanitize_workbench_prefs(raw)

    db.execute(
        """
        INSERT OR REPLACE INTO user_prefs (user_id, prefs_json, updated_at)
        VALUES (?, ?, ?)
        """,
        (g.user["id"], json.dumps(prefs, ensure_ascii=False), _now()),
    )
    db.commit()
    return jsonify(ok=True, prefs=prefs)


# ---------------------------------------------------------------------------
# 10. 轻量实时动态脉冲（新通知 / 审核结果 / 班委新待审，零额外依赖）
# ---------------------------------------------------------------------------


@bp.route("/api/live/pulse")
def api_live_pulse():
    from db import get_db

    db = get_db()
    uid = g.user["id"]

    # 1) 最新一条对当前用户可见的班级通知（严格遵守定向通知权限隔离）
    latest_notice = db.execute(
        """
        SELECT n.id, n.class_id, n.title, n.target_scope, n.created_at, c.name AS class_name
        FROM notices n
        JOIN classes c ON c.id = n.class_id
        JOIN memberships m ON m.class_id = n.class_id AND m.user_id = ?
        WHERE (
            COALESCE(n.target_scope, 'all') != 'selected'
            OR m.role = 'admin'
            OR EXISTS (
                SELECT 1 FROM notice_targets nt
                WHERE nt.notice_id = n.id AND nt.user_id = ?
            )
        )
        ORDER BY n.id DESC
        LIMIT 1
        """,
        (uid, uid),
    ).fetchone()

    # 2) 当前用户最新审核状态变动（被驳回 / 已通过）
    latest_review = db.execute(
        """
        SELECT s.id, s.notice_id, s.review_status, s.review_note,
               COALESCE(s.reviewed_at, s.updated_at) AS review_ts,
               n.class_id, n.title, c.name AS class_name
        FROM submissions s
        JOIN notices n ON n.id = s.notice_id
        JOIN classes c ON c.id = n.class_id
        WHERE s.user_id = ? AND s.review_status IN ('approved', 'rejected')
        ORDER BY COALESCE(s.reviewed_at, s.updated_at) DESC, s.id DESC
        LIMIT 1
        """,
        (uid,),
    ).fetchone()

    rejected_count = db.execute(
        "SELECT COUNT(*) FROM submissions WHERE user_id = ? AND review_status = 'rejected'",
        (uid,),
    ).fetchone()[0]

    # 3) 若为班委，汇总待审核提交总数及最新一份待审任务
    pending_row = db.execute(
        """
        SELECT COUNT(*) AS cnt,
               MAX(s.id) AS max_sub_id
        FROM submissions s
        JOIN notices n ON n.id = s.notice_id
        JOIN memberships m ON m.class_id = n.class_id AND m.user_id = ? AND m.role = 'admin'
        WHERE s.review_status = 'pending'
          AND n.require_submission = 1
        """,
        (uid,),
    ).fetchone()
    pending_total = (pending_row["cnt"] or 0) if pending_row else 0
    latest_pending_sub_id = (pending_row["max_sub_id"] or 0) if pending_row else 0
    latest_pending = None
    if latest_pending_sub_id:
        pinfo = db.execute(
            """
            SELECT s.id, s.notice_id, n.class_id, n.title, c.name AS class_name, u.name AS student_name
            FROM submissions s
            JOIN notices n ON n.id = s.notice_id
            JOIN classes c ON c.id = n.class_id
            JOIN users u ON u.id = s.user_id
            WHERE s.id = ?
            """,
            (latest_pending_sub_id,),
        ).fetchone()
        if pinfo:
            latest_pending = {
                "sub_id": pinfo["id"],
                "title": pinfo["title"],
                "class_name": pinfo["class_name"],
                "student_name": pinfo["student_name"],
                "url": "/classes/%d/notices/%d/submissions?state=pending" % (pinfo["class_id"], pinfo["notice_id"]),
            }

    return jsonify(
        ok=True,
        server_time=_now(),
        latest_notice=(
            {
                "id": latest_notice["id"],
                "title": latest_notice["title"],
                "class_name": latest_notice["class_name"],
                "is_targeted": latest_notice["target_scope"] == "selected",
                "url": "/classes/%d#notice-%d" % (latest_notice["class_id"], latest_notice["id"]),
            }
            if latest_notice
            else None
        ),
        latest_review=(
            {
                "key": "%d:%s:%s" % (latest_review["id"], latest_review["review_status"], latest_review["review_ts"] or ""),
                "status": latest_review["review_status"],
                "title": latest_review["title"],
                "class_name": latest_review["class_name"],
                "note": latest_review["review_note"] or "",
                "url": "/classes/%d/notices/%d/submit" % (latest_review["class_id"], latest_review["notice_id"]),
            }
            if latest_review
            else None
        ),
        rejected_count=int(rejected_count or 0),
        pending_total=int(pending_total or 0),
        latest_pending=latest_pending,
    )


def register(app):
    app.register_blueprint(bp)
