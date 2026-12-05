"""班级管理员权限、任务产物提交（文字 / 照片 / 视频 / 文档）与自动收集导出模块。

兼容 Python 3.6 + Flask 2.0.3，无新增第三方依赖。
"""

import csv
import io
import json
import mimetypes
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from werkzeug.security import generate_password_hash

from db import get_db
import features

bp = Blueprint("class_admin", __name__)

INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

NOTICE_TAGS = [
    ("homework", "课程作业"),
    ("lab", "实验报告"),
    ("contest", "学科竞赛"),
    ("material", "学工材料"),
    ("meeting", "班会活动"),
    ("general", "一般通知"),
]
NOTICE_TAG_MAP = dict(NOTICE_TAGS)

REVIEW_STATUS_MAP = {
    "pending": "待审核",
    "approved": "已通过",
    "rejected": "已打回",
}

SUBMISSION_TYPES = [
    ("text", "文字"),
    ("image", "照片"),
    ("video", "视频"),
    ("doc", "文档"),
]
SUBMISSION_TYPE_MAP = dict(SUBMISSION_TYPES)
ALL_SUBMISSION_TYPES = [k for k, _ in SUBMISSION_TYPES]

KIND_EXTENSIONS = {
    "image": (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic"),
    "video": (".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"),
    "doc": (
        ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
        ".txt", ".md", ".csv", ".zip", ".rar", ".7z",
    ),
}
EXT_TO_KIND = {}
for _kind, _exts in KIND_EXTENSIONS.items():
    for _ext in _exts:
        EXT_TO_KIND[_ext] = _kind

MAX_FILES_PER_SUBMISSION = 10
MAX_ATTACHMENTS_PER_NOTICE = 10

EXPORT_FILE_PRESETS = [
    ("{学号}_{姓名}_{原文件名}", "学号_姓名_原文件名"),
    ("{学号}{姓名}", "学号+姓名（无下划线）"),
    ("{班级}-{姓名}-{说明}", "班级-姓名-说明/作品名"),
    ("{班级}_{学号}_{姓名}", "班级_学号_姓名"),
    ("{原文件名}", "保留原文件名"),
]

EXPORT_ZIP_PRESETS = [
    ("{班级}_{任务}_产物汇总", "班级_任务_产物汇总"),
    ("{班级}+{人数}人", "班级+人数（如 计科2601+32人）"),
    ("{班级}-{任务}-{人数}人", "班级-任务-人数"),
]

FORM_FIELD_PRESETS = [
    ("联系电话\n报名意愿\n备注", "活动报名"),
    ("队伍名称\n队长及队员\n指导教师\n联系电话\n作品/参赛方向", "竞赛组队"),
    ("作品名称\n作品类型\n指导老师\n联系电话", "作品征集"),
    ("联系电话\n情况说明\n备注", "信息摸排"),
]

MAX_FORM_FIELDS = 15

ONLINE_FORM_PLATFORMS = (
    ("docs.qq.com", "tencent", "腾讯文档"),
    ("kdocs.cn", "wps", "金山文档 · WPS"),
    ("wps.cn", "wps", "金山文档 · WPS"),
    ("wps.com", "wps", "金山文档 · WPS"),
    ("wjx.cn", "wjx", "问卷星"),
    ("wjx.top", "wjx", "问卷星"),
    ("wenjuan.com", "wjx", "腾讯问卷"),
    ("wj.qq.com", "tencent", "腾讯问卷"),
    ("feishu.cn", "feishu", "飞书文档"),
    ("shimo.im", "shimo", "石墨文档"),
    ("jinshuju.net", "form", "金数据"),
    ("mikecrm.com", "form", "麦客表单"),
)

SUBMISSION_SCHEMA = """
CREATE TABLE IF NOT EXISTS notice_attachments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_id   INTEGER NOT NULL,
    orig_name   TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    mime_type   TEXT NOT NULL DEFAULT '',
    file_size   INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    FOREIGN KEY (notice_id) REFERENCES notices (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS notice_targets (
    notice_id INTEGER NOT NULL,
    user_id   INTEGER NOT NULL,
    PRIMARY KEY (notice_id, user_id),
    FOREIGN KEY (notice_id) REFERENCES notices (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS submissions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_id     INTEGER NOT NULL,
    user_id       INTEGER NOT NULL,
    content_text  TEXT NOT NULL DEFAULT '',
    submitted_at  TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending', 'approved', 'rejected')),
    review_note   TEXT NOT NULL DEFAULT '',
    reviewed_by   INTEGER,
    reviewed_at   TEXT,
    UNIQUE (notice_id, user_id),
    FOREIGN KEY (notice_id) REFERENCES notices (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS submission_files (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id INTEGER NOT NULL,
    notice_id     INTEGER NOT NULL,
    user_id       INTEGER NOT NULL,
    file_kind     TEXT NOT NULL CHECK (file_kind IN ('image', 'video', 'doc')),
    orig_name     TEXT NOT NULL,
    stored_path   TEXT NOT NULL,
    mime_type     TEXT NOT NULL DEFAULT '',
    file_size     INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    FOREIGN KEY (submission_id) REFERENCES submissions (id) ON DELETE CASCADE,
    FOREIGN KEY (notice_id) REFERENCES notices (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_submissions_notice ON submissions (notice_id);
CREATE INDEX IF NOT EXISTS idx_submission_files_notice ON submission_files (notice_id, user_id);
CREATE INDEX IF NOT EXISTS idx_notice_attachments_notice ON notice_attachments (notice_id);
CREATE INDEX IF NOT EXISTS idx_notice_targets_user ON notice_targets (user_id, notice_id);
"""


# ---------------------------------------------------------------------------
# 数据库迁移与通用工具
# ---------------------------------------------------------------------------


def ensure_schema(db):
    """幂等升级既有数据库：为 notices 增加标签/提交/导出配置列，创建附件与提交表。"""
    cols = {
        row["name"]
        for row in db.execute("PRAGMA table_info(notices)").fetchall()
    }
    if "tag" not in cols:
        db.execute(
            "ALTER TABLE notices ADD COLUMN tag TEXT NOT NULL DEFAULT 'general'"
        )
    if "require_submission" not in cols:
        db.execute(
            "ALTER TABLE notices ADD COLUMN require_submission INTEGER NOT NULL DEFAULT 0"
        )
    if "submission_types" not in cols:
        db.execute(
            "ALTER TABLE notices ADD COLUMN submission_types TEXT NOT NULL DEFAULT ''"
        )
    if "submission_hint" not in cols:
        db.execute(
            "ALTER TABLE notices ADD COLUMN submission_hint TEXT NOT NULL DEFAULT ''"
        )
    if "export_zip_tpl" not in cols:
        db.execute(
            "ALTER TABLE notices ADD COLUMN export_zip_tpl TEXT NOT NULL DEFAULT ''"
        )
    if "export_file_tpl" not in cols:
        db.execute(
            "ALTER TABLE notices ADD COLUMN export_file_tpl TEXT NOT NULL DEFAULT ''"
        )
    if "export_layout" not in cols:
        db.execute(
            "ALTER TABLE notices ADD COLUMN export_layout TEXT NOT NULL DEFAULT 'folder'"
        )
    if "export_include_meta" not in cols:
        db.execute(
            "ALTER TABLE notices ADD COLUMN export_include_meta INTEGER NOT NULL DEFAULT 1"
        )
    if "action_guide" not in cols:
        db.execute(
            "ALTER TABLE notices ADD COLUMN action_guide TEXT NOT NULL DEFAULT ''"
        )
    if "external_form_url" not in cols:
        db.execute(
            "ALTER TABLE notices ADD COLUMN external_form_url TEXT NOT NULL DEFAULT ''"
        )
    if "external_form_title" not in cols:
        db.execute(
            "ALTER TABLE notices ADD COLUMN external_form_title TEXT NOT NULL DEFAULT ''"
        )
    if "form_fields" not in cols:
        db.execute(
            "ALTER TABLE notices ADD COLUMN form_fields TEXT NOT NULL DEFAULT ''"
        )
    if "target_scope" not in cols:
        db.execute(
            "ALTER TABLE notices ADD COLUMN target_scope TEXT NOT NULL DEFAULT 'all'"
        )
    db.executescript(SUBMISSION_SCHEMA)

    sub_cols = {
        row["name"]
        for row in db.execute("PRAGMA table_info(submissions)").fetchall()
    }
    if "form_answers" not in sub_cols:
        db.execute(
            "ALTER TABLE submissions ADD COLUMN form_answers TEXT NOT NULL DEFAULT ''"
        )
    if "review_status" not in sub_cols:
        db.execute(
            "ALTER TABLE submissions ADD COLUMN review_status TEXT NOT NULL DEFAULT 'pending'"
        )
    if "review_note" not in sub_cols:
        db.execute(
            "ALTER TABLE submissions ADD COLUMN review_note TEXT NOT NULL DEFAULT ''"
        )
    if "reviewed_by" not in sub_cols:
        db.execute("ALTER TABLE submissions ADD COLUMN reviewed_by INTEGER")
    if "reviewed_at" not in sub_cols:
        db.execute("ALTER TABLE submissions ADD COLUMN reviewed_at TEXT")

    db.commit()


def _now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _parse_datetime(value):
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def _normalize_deadline(raw_value):
    value = (raw_value or "").strip()
    if not value:
        return None
    value = value.replace("T", " ")
    if len(value) == 16:
        value += ":00"
    parsed = _parse_datetime(value)
    if parsed is None:
        raise ValueError("截止时间格式不正确")
    return parsed.strftime("%Y-%m-%d %H:%M:%S")


def _format_due(value):
    parsed = _parse_datetime(value)
    return parsed.strftime("%Y-%m-%d %H:%M") if parsed else ""


def _deadline_input_value(value):
    parsed = _parse_datetime(value)
    return parsed.strftime("%Y-%m-%dT%H:%M") if parsed else ""


def _make_invite_code():
    return "".join(secrets.choice(INVITE_ALPHABET) for _ in range(7))


def upload_root():
    """把上传目录放在数据库文件同级的 uploads/ 下，避免测试污染正式目录。"""
    db_path = os.path.abspath(current_app.config["DATABASE"])
    root = os.path.join(os.path.dirname(db_path), "uploads")
    if not os.path.isdir(root):
        os.makedirs(root)
    return root


def _resolve_upload_path(stored_path):
    """把相对存储路径还原为绝对路径并防止路径穿越。"""
    base = os.path.abspath(upload_root())
    full = os.path.abspath(os.path.join(base, stored_path))
    if not (full == base or full.startswith(base + os.sep)):
        abort(403)
    return full


def _remove_file_quietly(stored_path):
    if not stored_path:
        return
    try:
        full = _resolve_upload_path(stored_path)
        if os.path.isfile(full):
            os.remove(full)
    except Exception:
        pass


def delete_notice_uploads(class_id, notice_id):
    target = os.path.join(upload_root(), "class_{}".format(class_id), "notice_{}".format(notice_id))
    if os.path.isdir(target):
        shutil.rmtree(target, ignore_errors=True)


def delete_class_uploads(class_id):
    target = os.path.join(upload_root(), "class_{}".format(class_id))
    if os.path.isdir(target):
        shutil.rmtree(target, ignore_errors=True)


def safe_filename(name):
    """保留中文与常见字符，移除路径分隔符与非法文件名字符。"""
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", base)
    cleaned = cleaned.strip(". ")
    if not cleaned:
        return "file"
    if len(cleaned) > 120:
        stem, ext = os.path.splitext(cleaned)
        cleaned = stem[: 120 - len(ext)] + ext
    return cleaned


def format_file_size(num_bytes):
    try:
        size = int(num_bytes or 0)
    except (TypeError, ValueError):
        return "0 B"
    if size < 1024:
        return "{} B".format(size)
    if size < 1024 * 1024:
        return "{:.1f} KB".format(size / 1024.0)
    return "{:.2f} MB".format(size / (1024.0 * 1024.0))


def normalize_tag(raw):
    val = (raw or "").strip()
    return val if val in NOTICE_TAG_MAP else "general"


def tag_label(tag):
    return NOTICE_TAG_MAP.get(tag or "general", "一般通知")


def review_label(status):
    return REVIEW_STATUS_MAP.get(status or "pending", "待审核")


def parse_allowed_types(raw_csv):
    raw = (raw_csv or "").strip()
    if not raw:
        return list(ALL_SUBMISSION_TYPES)
    items = [t.strip() for t in raw.split(",") if t.strip() in SUBMISSION_TYPE_MAP]
    return items or list(ALL_SUBMISSION_TYPES)


def parse_submission_form(form):
    """解析发布/编辑通知表单中的提交配置。"""
    require = 1 if form.get("require_submission") in ("1", "on", "true", "yes") else 0
    selected = [
        t for t in form.getlist("submission_types") if t in SUBMISSION_TYPE_MAP
    ]
    if require and not selected:
        selected = list(ALL_SUBMISSION_TYPES)
    hint = (form.get("submission_hint") or "").strip()[:300]
    return require, ",".join(selected) if require else "", hint if require else ""


def parse_export_form(form):
    """解析通知表单中的软编码导出打包配置。"""
    zip_tpl = (form.get("export_zip_tpl") or "").strip()[:120]
    file_tpl = (form.get("export_file_tpl") or "").strip()[:120]
    layout = (form.get("export_layout") or "folder").strip()
    if layout not in ("flat", "folder"):
        layout = "folder"
    include_meta_raw = form.get("export_include_meta")
    if include_meta_raw is None:
        # 表单提交时未勾选 checkbox -> 0；但若表单根本没带 export_form_present 标记则默认 1
        include_meta = 0 if form.get("export_form_present") == "1" else 1
    else:
        include_meta = 1 if include_meta_raw in ("1", "on", "true", "yes") else 0
    return zip_tpl, file_tpl, layout, include_meta


def notice_export_config(notice):
    """安全读取通知上保存的导出规则（兼容旧库记录）。"""
    keys = set(notice.keys()) if hasattr(notice, "keys") else set()
    zip_tpl = (notice["export_zip_tpl"] or "").strip() if "export_zip_tpl" in keys else ""
    file_tpl = (notice["export_file_tpl"] or "").strip() if "export_file_tpl" in keys else ""
    layout = (notice["export_layout"] or "folder").strip() if "export_layout" in keys else "folder"
    if layout not in ("flat", "folder"):
        layout = "folder"
    include_meta = bool(notice["export_include_meta"]) if "export_include_meta" in keys else True
    return {
        "zip_tpl": zip_tpl,
        "file_tpl": file_tpl,
        "layout": layout,
        "include_meta": include_meta,
    }


def load_ai_config():
    """读取大模型配置：环境变量优先，其次读取项目根目录 data/ai_config.json（已加入 .gitignore）。"""
    api_key = os.environ.get("AI_API_KEY", "").strip()
    base_url = os.environ.get("AI_BASE_URL", "").strip()
    model = os.environ.get("AI_MODEL", "").strip()
    if not api_key and os.environ.get("CLASSBOARD_DISABLE_AI_CONFIG") != "1":
        cfg_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "data", "ai_config.json"
        )
        if os.path.isfile(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    api_key = (data.get("AI_API_KEY") or "").strip()
                    if not base_url:
                        base_url = (data.get("AI_BASE_URL") or "").strip()
                    if not model:
                        model = (data.get("AI_MODEL") or "").strip()
            except Exception:
                pass
    return {
        "api_key": api_key,
        "base_url": (base_url or "https://api.deepseek.com/v1").rstrip("/"),
        "model": model or "deepseek-chat",
    }


def parse_action_guide_steps(raw_text):
    """把多行操作提示拆分为干净的步骤列表，供页面按编号渲染。"""
    raw = (raw_text or "").strip()
    if not raw:
        return []
    steps = []
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            continue
        s = re.sub(r"^(?:\d+[.、)）]\s*|[①②③④⑤⑥⑦⑧⑨⑩]\s*|[-*•·]\s*)", "", s).strip()
        if s:
            steps.append(s)
    return steps[:8]


def detect_online_form_platform(url, title=""):
    """根据链接域名或标题识别在线表格平台，返回 (platform_key, platform_label)。"""
    low_url = (url or "").lower()
    low_title = (title or "").lower()
    for domain, key, label in ONLINE_FORM_PLATFORMS:
        if domain in low_url:
            return key, label
    if "腾讯文档" in low_title or "腾讯表格" in low_title:
        return "tencent", "腾讯文档"
    if "金山文档" in low_title or "wps" in low_title:
        return "wps", "金山文档 · WPS"
    if "问卷星" in low_title:
        return "wjx", "问卷星"
    if "飞书" in low_title:
        return "feishu", "飞书文档"
    return "form", "在线表格"


def normalize_external_form_url(raw_url):
    """校验并规范化外部在线表格链接；非法协议返回 (None, error)。"""
    s = (raw_url or "").strip()
    if not s:
        return "", None
    if len(s) > 600:
        return None, "在线表格链接过长，请检查是否粘贴了多余内容。"
    if not re.match(r"^https?://", s, re.I):
        # 兼容同学直接粘贴不带协议头的常见文档域名
        if re.match(r"^(?:www\.)?(?:docs\.qq\.com|kdocs\.cn|wps\.cn|wjx\.cn|wjx\.top|wenjuan\.com|wj\.qq\.com|feishu\.cn|shimo\.im|jinshuju\.net)/", s, re.I):
            s = "https://" + s
        else:
            return None, "在线表格链接需以 http:// 或 https:// 开头。"
    parsed = urllib.parse.urlparse(s)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None, "在线表格链接格式不正确，请粘贴完整的分享链接。"
    return s, None


def parse_form_fields_input(raw_text):
    """把班委输入的站内填表列名（换行或逗号分隔）解析为去重后的 JSON 字符串。"""
    raw = (raw_text or "").strip()
    if not raw:
        return ""
    parts = re.split(r"[\r\n,，;；]+", raw)
    fields = []
    seen = set()
    for p in parts:
        name = re.sub(r"^\d+[.、)）]\s*", "", p.strip()).strip("：:")
        if not name:
            continue
        name = name[:24]
        if name not in seen:
            seen.add(name)
            fields.append(name)
        if len(fields) >= MAX_FORM_FIELDS:
            break
    return json.dumps(fields, ensure_ascii=False) if fields else ""


def load_form_fields(raw_json):
    """安全反序列化 notices.form_fields 为列名列表。"""
    if not raw_json:
        return []
    try:
        data = json.loads(raw_json)
        if isinstance(data, list):
            return [str(x).strip()[:24] for x in data if str(x).strip()][:MAX_FORM_FIELDS]
    except Exception:
        pass
    return []


def load_form_answers(raw_json):
    """安全反序列化 submissions.form_answers 为 {列名: 填报值} 字典。"""
    if not raw_json:
        return {}
    try:
        data = json.loads(raw_json)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    except Exception:
        pass
    return {}


def parse_guide_and_form_config(form):
    """解析发布/编辑通知表单中的操作提示、外部在线表格与站内填表字段。"""
    action_guide = (form.get("action_guide") or "").strip()[:1500]
    ext_url, url_err = normalize_external_form_url(form.get("external_form_url"))
    if url_err:
        return None, None, None, None, url_err
    ext_title = (form.get("external_form_title") or "").strip()[:120]
    if ext_url and not ext_title:
        _, plat_label = detect_online_form_platform(ext_url)
        ext_title = "{}报名 / 登记表".format(plat_label)
    form_fields_json = parse_form_fields_input(form.get("form_fields_text"))
    return action_guide, ext_url, ext_title, form_fields_json, None


def render_export_template(tpl, ctx, fallback):
    """渲染软编码命名模板（支持 {班级}{任务}{人数}{日期}{学号}{姓名}{说明}{原文件名}{序号}）。"""
    raw = (tpl or "").strip()
    if not raw:
        raw = fallback

    def _replace(match):
        key = match.group(1)
        return str(ctx.get(key, ""))

    rendered = re.sub(r"\{([^{}]{1,20})\}", _replace, raw)
    # 清理变量为空时留下的连续分隔符与首尾分隔符
    rendered = re.sub(r"[-_＋+]{2,}", lambda m: m.group(0)[0], rendered)
    rendered = rendered.strip(" -_＋+·")
    cleaned = safe_filename(rendered)
    return cleaned if cleaned and cleaned != "file" else safe_filename(fallback)


def validate_notice_attachments(file_storages, existing_count=0):
    """校验通知附件列表，返回 (validated_list, error_msg)。"""
    valid_files = [f for f in (file_storages or []) if f and f.filename]
    if existing_count + len(valid_files) > MAX_ATTACHMENTS_PER_NOTICE:
        return [], "单条通知最多上传 {} 个附件。".format(MAX_ATTACHMENTS_PER_NOTICE)
    validated = []
    for storage in valid_files:
        orig_name = safe_filename(storage.filename)
        ext = os.path.splitext(orig_name)[1].lower()
        kind = EXT_TO_KIND.get(ext)
        if kind is None:
            return [], "通知附件不支持的文件格式：{}。".format(orig_name)
        validated.append((storage, orig_name, ext, kind))
    return validated, None


def save_notice_attachments(db, class_id, notice_id, validated):
    """保存已校验的通知附件到磁盘并写入 notice_attachments，返回已写入路径列表。"""
    if not validated:
        return []
    rel_dir = os.path.join("class_{}".format(class_id), "notice_{}".format(notice_id), "attachments")
    abs_dir = os.path.join(upload_root(), rel_dir)
    if not os.path.isdir(abs_dir):
        os.makedirs(abs_dir)

    now_str = _now_text()
    saved_paths = []
    try:
        for storage, orig_name, ext, _kind in validated:
            stored_name = "{}{}".format(secrets.token_hex(10), ext)
            rel_path = os.path.join(rel_dir, stored_name)
            abs_path = os.path.join(abs_dir, stored_name)
            storage.save(abs_path)
            saved_paths.append(rel_path)
            file_size = os.path.getsize(abs_path)
            mime_type = (
                storage.mimetype
                or mimetypes.guess_type(orig_name)[0]
                or "application/octet-stream"
            )
            db.execute(
                """
                INSERT INTO notice_attachments
                    (notice_id, orig_name, stored_path, mime_type, file_size, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (notice_id, orig_name, rel_path, mime_type, file_size, now_str),
            )
    except Exception:
        for p in saved_paths:
            _remove_file_quietly(p)
        raise
    return saved_paths


def load_notice_attachments(db, notice_ids):
    """批量加载多条通知的附件列表，按 notice_id 分组返回。"""
    if not notice_ids:
        return {}
    placeholders = ",".join("?" for _ in notice_ids)
    rows = db.execute(
        """
        SELECT * FROM notice_attachments
        WHERE notice_id IN ({})
        ORDER BY id ASC
        """.format(placeholders),
        list(notice_ids),
    ).fetchall()
    grouped = {}
    for row in rows:
        item = dict(row)
        ext = os.path.splitext(item["orig_name"])[1].lower()
        item["file_kind"] = EXT_TO_KIND.get(ext, "doc")
        item["size_display"] = format_file_size(item["file_size"])
        grouped.setdefault(item["notice_id"], []).append(item)
    return grouped


def accept_attr_for_types(types):
    tokens = []
    if "image" in types:
        tokens.append("image/*")
        tokens.extend(KIND_EXTENSIONS["image"])
    if "video" in types:
        tokens.append("video/*")
        tokens.extend(KIND_EXTENSIONS["video"])
    if "doc" in types:
        tokens.extend(KIND_EXTENSIONS["doc"])
    return ",".join(tokens)


def type_labels(types):
    return [SUBMISSION_TYPE_MAP[t] for t in types if t in SUBMISSION_TYPE_MAP]


def load_notice_submission_summary(db, notice_ids, user_id):
    """批量加载：我是否已提交/审核状态/附件数，以及每条通知的提交与审核统计。"""
    if not notice_ids:
        return {}, {}
    placeholders = ",".join("?" for _ in notice_ids)

    mine_rows = db.execute(
        """
        SELECT s.notice_id, s.updated_at, s.review_status, s.review_note,
               (CASE WHEN TRIM(s.content_text) != '' THEN 1 ELSE 0 END) AS has_text,
               (SELECT COUNT(*) FROM submission_files f WHERE f.submission_id = s.id) AS file_count
        FROM submissions s
        WHERE s.user_id = ? AND s.notice_id IN ({})
        """.format(placeholders),
        [user_id] + list(notice_ids),
    ).fetchall()
    mine = {}
    for row in mine_rows:
        item = dict(row)
        item["review_label"] = review_label(item.get("review_status"))
        mine[row["notice_id"]] = item

    count_rows = db.execute(
        """
        SELECT notice_id,
               COUNT(*) AS cnt,
               SUM(CASE WHEN review_status = 'approved' THEN 1 ELSE 0 END) AS approved_cnt,
               SUM(CASE WHEN review_status = 'rejected' THEN 1 ELSE 0 END) AS rejected_cnt,
               SUM(CASE WHEN review_status = 'pending' THEN 1 ELSE 0 END) AS pending_cnt
        FROM submissions
        WHERE notice_id IN ({})
        GROUP BY notice_id
        """.format(placeholders),
        list(notice_ids),
    ).fetchall()
    counts = {
        row["notice_id"]: {
            "total": row["cnt"] or 0,
            "approved": row["approved_cnt"] or 0,
            "rejected": row["rejected_cnt"] or 0,
            "pending": row["pending_cnt"] or 0,
        }
        for row in count_rows
    }
    return mine, counts


def _require_login_redirect():
    if getattr(g, "user", None) is None:
        flash("请先登录后再继续。", "error")
        return redirect(url_for("login"))
    return None


def _require_class_membership(class_id):
    row = get_db().execute(
        """
        SELECT c.id, c.name, c.semester, c.invite_code, c.admin_id, c.created_at,
               m.role, m.joined_at
        FROM classes c
        JOIN memberships m ON m.class_id = c.id
        WHERE c.id = ? AND m.user_id = ?
        """,
        (class_id, g.user["id"]),
    ).fetchone()
    if row is None:
        abort(404)
    return row


def _require_class_admin(class_id):
    klass = _require_class_membership(class_id)
    if klass["role"] != "admin":
        abort(403)
    return klass


def _load_notice_in_class(class_id, notice_id):
    row = get_db().execute(
        """
        SELECT n.*, u.name AS creator_name
        FROM notices n
        JOIN users u ON u.id = n.created_by
        WHERE n.id = ? AND n.class_id = ?
        """,
        (notice_id, class_id),
    ).fetchone()
    if row is None:
        abort(404)
    return row


# ---------------------------------------------------------------------------
# 班级管理（管理员权限）
# ---------------------------------------------------------------------------


@bp.route("/classes/<int:class_id>/manage")
def manage_class(class_id):
    guard = _require_login_redirect()
    if guard:
        return guard
    klass = _require_class_admin(class_id)
    db = get_db()

    member_rows = db.execute(
        """
        SELECT u.id, u.student_id, u.name, m.role, m.joined_at,
               (SELECT COUNT(*)
                  FROM todos t
                  JOIN notices n ON n.id = t.notice_id
                 WHERE n.class_id = ? AND t.user_id = u.id) AS total_todos,
               (SELECT COUNT(*)
                  FROM todos t
                  JOIN notices n ON n.id = t.notice_id
                 WHERE n.class_id = ? AND t.user_id = u.id AND t.status = 'done') AS done_todos,
               (SELECT COUNT(*)
                  FROM submissions s
                  JOIN notices n ON n.id = s.notice_id
                 WHERE n.class_id = ? AND s.user_id = u.id) AS submission_count
        FROM memberships m
        JOIN users u ON u.id = m.user_id
        WHERE m.class_id = ?
        ORDER BY CASE WHEN u.id = ? THEN 0 WHEN m.role = 'admin' THEN 1 ELSE 2 END,
                 u.student_id ASC
        """,
        (class_id, class_id, class_id, class_id, klass["admin_id"]),
    ).fetchall()

    members = [dict(r) for r in member_rows]
    admin_count = len([m for m in members if m["role"] == "admin"])
    is_creator = klass["admin_id"] == g.user["id"]

    return render_template(
        "class_manage.html",
        klass=klass,
        members=members,
        member_count=len(members),
        admin_count=admin_count,
        is_creator=is_creator,
    )


@bp.route("/classes/<int:class_id>/settings", methods=["POST"])
def update_class_settings(class_id):
    guard = _require_login_redirect()
    if guard:
        return guard
    _require_class_admin(class_id)

    name = (request.form.get("name") or "").strip()
    semester = (request.form.get("semester") or "").strip()
    if not (1 <= len(name) <= 60):
        flash("班级名称不能为空，且不能超过 60 个字符。", "error")
    elif not (1 <= len(semester) <= 30):
        flash("学期不能为空，且不能超过 30 个字符。", "error")
    else:
        db = get_db()
        db.execute(
            "UPDATE classes SET name = ?, semester = ? WHERE id = ?",
            (name, semester, class_id),
        )
        db.commit()
        flash("班级信息已更新。", "success")
    return redirect(url_for("class_admin.manage_class", class_id=class_id))


@bp.route("/classes/<int:class_id>/invite/reset", methods=["POST"])
def reset_invite_code(class_id):
    guard = _require_login_redirect()
    if guard:
        return guard
    _require_class_admin(class_id)

    db = get_db()
    code = None
    for _ in range(30):
        candidate = _make_invite_code()
        if not db.execute(
            "SELECT 1 FROM classes WHERE invite_code = ?", (candidate,)
        ).fetchone():
            code = candidate
            break
    if code is None:
        flash("重置邀请码失败，请稍后重试。", "error")
    else:
        db.execute("UPDATE classes SET invite_code = ? WHERE id = ?", (code, class_id))
        db.commit()
        flash("邀请码已重置为 {}，旧邀请码已失效。".format(code), "success")
    return redirect(url_for("class_admin.manage_class", class_id=class_id))


@bp.route("/classes/<int:class_id>/members/<int:user_id>/role", methods=["POST"])
def change_member_role(class_id, user_id):
    guard = _require_login_redirect()
    if guard:
        return guard
    klass = _require_class_admin(class_id)
    target_role = (request.form.get("role") or "").strip()
    if target_role not in ("admin", "member"):
        flash("无效的角色设置。", "error")
        return redirect(url_for("class_admin.manage_class", class_id=class_id))

    if user_id == klass["admin_id"] and target_role != "admin":
        flash("班级创建者的管理员身份不能取消。", "error")
        return redirect(url_for("class_admin.manage_class", class_id=class_id))

    db = get_db()
    member = db.execute(
        """
        SELECT m.role, u.name FROM memberships m
        JOIN users u ON u.id = m.user_id
        WHERE m.class_id = ? AND m.user_id = ?
        """,
        (class_id, user_id),
    ).fetchone()
    if member is None:
        flash("该成员不在班级中。", "error")
        return redirect(url_for("class_admin.manage_class", class_id=class_id))

    if member["role"] == "admin" and target_role == "member":
        admin_cnt = db.execute(
            "SELECT COUNT(*) FROM memberships WHERE class_id = ? AND role = 'admin'",
            (class_id,),
        ).fetchone()[0]
        if admin_cnt <= 1:
            flash("班级至少保留一位管理员。", "error")
            return redirect(url_for("class_admin.manage_class", class_id=class_id))

    db.execute(
        "UPDATE memberships SET role = ? WHERE class_id = ? AND user_id = ?",
        (target_role, class_id, user_id),
    )
    db.commit()
    if target_role == "admin":
        flash("已将 {} 设为班级管理员。".format(member["name"]), "success")
    else:
        flash("已取消 {} 的管理员权限。".format(member["name"]), "info")
    return redirect(url_for("class_admin.manage_class", class_id=class_id))


@bp.route("/classes/<int:class_id>/members/<int:user_id>/remove", methods=["POST"])
def remove_member(class_id, user_id):
    guard = _require_login_redirect()
    if guard:
        return guard
    klass = _require_class_admin(class_id)

    if user_id == klass["admin_id"]:
        flash("不能移出班级创建者。", "error")
        return redirect(url_for("class_admin.manage_class", class_id=class_id))
    if user_id == g.user["id"]:
        flash("不能移出你自己。", "error")
        return redirect(url_for("class_admin.manage_class", class_id=class_id))

    db = get_db()
    member = db.execute(
        """
        SELECT m.role, u.name FROM memberships m
        JOIN users u ON u.id = m.user_id
        WHERE m.class_id = ? AND m.user_id = ?
        """,
        (class_id, user_id),
    ).fetchone()
    if member is None:
        flash("该成员不在班级中。", "error")
        return redirect(url_for("class_admin.manage_class", class_id=class_id))

    # 普通管理员不能移出其他管理员，仅创建者可移出管理员
    if member["role"] == "admin" and klass["admin_id"] != g.user["id"]:
        flash("只有班级创建者可以移出其他管理员。", "error")
        return redirect(url_for("class_admin.manage_class", class_id=class_id))

    file_rows = db.execute(
        """
        SELECT f.stored_path FROM submission_files f
        JOIN notices n ON n.id = f.notice_id
        WHERE n.class_id = ? AND f.user_id = ?
        """,
        (class_id, user_id),
    ).fetchall()

    db.execute(
        """
        DELETE FROM todos
        WHERE user_id = ? AND notice_id IN (SELECT id FROM notices WHERE class_id = ?)
        """,
        (user_id, class_id),
    )
    db.execute(
        """
        DELETE FROM submissions
        WHERE user_id = ? AND notice_id IN (SELECT id FROM notices WHERE class_id = ?)
        """,
        (user_id, class_id),
    )
    db.execute(
        "DELETE FROM memberships WHERE class_id = ? AND user_id = ?",
        (class_id, user_id),
    )
    db.commit()

    for row in file_rows:
        _remove_file_quietly(row["stored_path"])

    flash("已将 {} 移出班级。".format(member["name"]), "info")
    return redirect(url_for("class_admin.manage_class", class_id=class_id))


_TEMP_PW_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


@bp.route("/classes/<int:class_id>/members/<int:user_id>/reset-password", methods=["POST"])
def reset_member_password(class_id, user_id):
    """班委帮忘记密码的成员重置为随机 8 位临时密码（仅展示一次）。"""
    guard = _require_login_redirect()
    if guard:
        return guard
    klass = _require_class_admin(class_id)

    if user_id == g.user["id"]:
        flash("修改本人密码请使用「修改密码」页面。", "info")
        return redirect(url_for("change_password"))
    if user_id == klass["admin_id"]:
        flash("不能重置班级创建者的密码。", "error")
        return redirect(url_for("class_admin.manage_class", class_id=class_id))

    db = get_db()
    member = db.execute(
        """
        SELECT m.role, u.name, u.student_id
        FROM memberships m
        JOIN users u ON u.id = m.user_id
        WHERE m.class_id = ? AND m.user_id = ?
        """,
        (class_id, user_id),
    ).fetchone()
    if member is None:
        flash("该成员不在班级中。", "error")
        return redirect(url_for("class_admin.manage_class", class_id=class_id))

    if member["role"] == "admin" and klass["admin_id"] != g.user["id"]:
        flash("只有班级创建者可以重置其他管理员的密码。", "error")
        return redirect(url_for("class_admin.manage_class", class_id=class_id))

    temp_pw = "".join(secrets.choice(_TEMP_PW_ALPHABET) for _ in range(8))
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(temp_pw), user_id),
    )
    db.commit()
    flash(
        "已将 {}（{}）的登录密码重置为临时密码：{} ，请私发给对方并提醒登录后尽快修改。".format(
            member["name"], member["student_id"], temp_pw
        ),
        "success",
    )
    return redirect(url_for("class_admin.manage_class", class_id=class_id))


@bp.route("/classes/<int:class_id>/delete", methods=["POST"])
def delete_class(class_id):
    guard = _require_login_redirect()
    if guard:
        return guard
    klass = _require_class_admin(class_id)
    if klass["admin_id"] != g.user["id"]:
        abort(403)

    confirm = (request.form.get("confirm_name") or "").strip()
    if confirm != klass["name"]:
        flash("输入的班级名称不一致，未执行解散。", "error")
        return redirect(url_for("class_admin.manage_class", class_id=class_id))

    db = get_db()
    db.execute("DELETE FROM classes WHERE id = ?", (class_id,))
    db.commit()
    delete_class_uploads(class_id)
    flash("班级「{}」已解散。".format(klass["name"]), "info")
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# 通知管理：编辑与删除（管理员权限）
# ---------------------------------------------------------------------------


@bp.route("/classes/<int:class_id>/notices/<int:notice_id>/edit", methods=["GET", "POST"])
def edit_notice(class_id, notice_id):
    guard = _require_login_redirect()
    if guard:
        return guard
    klass = _require_class_admin(class_id)
    notice = _load_notice_in_class(class_id, notice_id)
    db = get_db()
    existing_attachments = load_notice_attachments(db, [notice_id]).get(notice_id, [])

    if request.method == "POST":
        form = request.form
        title = (form.get("title") or "").strip()
        content = (form.get("content") or "").strip()
        raw_deadline = (form.get("deadline") or "").strip()
        tag = normalize_tag(form.get("tag"))
        require_sub, sub_types, sub_hint = parse_submission_form(form)
        exp_zip, exp_file, exp_layout, exp_meta = parse_export_form(form)
        action_guide, ext_url, ext_title, form_fields_json, gf_err = parse_guide_and_form_config(form)
        target_scope, target_ids, tgt_err = parse_target_form(db, class_id, form)
        if form_fields_json and not require_sub:
            require_sub = 1
            sub_types = "text"
        error = None
        deadline = None

        remove_att_ids = set()
        for raw_id in form.getlist("remove_attachment_ids"):
            try:
                remove_att_ids.add(int(raw_id))
            except ValueError:
                continue
        kept_att_count = len([a for a in existing_attachments if a["id"] not in remove_att_ids])
        new_atts, att_err = validate_notice_attachments(
            request.files.getlist("attachments"), existing_count=kept_att_count
        )

        if not (1 <= len(title) <= 120):
            error = "通知标题不能为空，且不能超过 120 个字符。"
        elif not content:
            error = "通知正文不能为空。"
        elif len(content) > 5000:
            error = "通知正文不能超过 5000 个字符。"
        elif tgt_err:
            error = tgt_err
        elif gf_err:
            error = gf_err
        elif att_err:
            error = att_err
        else:
            try:
                deadline = _normalize_deadline(raw_deadline)
            except ValueError:
                error = "截止时间格式不正确，请重新选择。"

        if error is None:
            now_str = _now_text()
            to_unlink = []
            saved_paths = []
            try:
                db.execute(
                    """
                    UPDATE notices
                    SET title = ?, content = ?, deadline = ?, tag = ?,
                        require_submission = ?, submission_types = ?, submission_hint = ?,
                        export_zip_tpl = ?, export_file_tpl = ?, export_layout = ?, export_include_meta = ?,
                        action_guide = ?, external_form_url = ?, external_form_title = ?, form_fields = ?,
                        target_scope = ?
                    WHERE id = ? AND class_id = ?
                    """,
                    (
                        title, content, deadline, tag,
                        require_sub, sub_types, sub_hint,
                        exp_zip, exp_file, exp_layout, exp_meta,
                        action_guide, ext_url, ext_title, form_fields_json,
                        target_scope,
                        notice_id, class_id,
                    ),
                )
                save_notice_targets(db, notice_id, target_scope, target_ids)
                if remove_att_ids:
                    for old in existing_attachments:
                        if old["id"] in remove_att_ids:
                            db.execute(
                                "DELETE FROM notice_attachments WHERE id = ? AND notice_id = ?",
                                (old["id"], notice_id),
                            )
                            to_unlink.append(old["stored_path"])
                saved_paths = save_notice_attachments(db, class_id, notice_id, new_atts)
                if deadline is not None:
                    if target_scope == "selected" and target_ids:
                        db.executemany(
                            """
                            INSERT OR IGNORE INTO todos
                                (notice_id, user_id, status, due_at, created_at, updated_at)
                            VALUES (?, ?, 'todo', ?, ?, ?)
                            """,
                            [(notice_id, uid, deadline, now_str, now_str) for uid in target_ids],
                        )
                        placeholders = ",".join("?" for _ in target_ids)
                        db.execute(
                            "DELETE FROM todos WHERE notice_id = ? AND user_id NOT IN ({})".format(
                                placeholders
                            ),
                            [notice_id] + list(target_ids),
                        )
                    else:
                        # 全班模式：为全班补齐待办
                        db.execute(
                            """
                            INSERT OR IGNORE INTO todos
                                (notice_id, user_id, status, due_at, created_at, updated_at)
                            SELECT ?, user_id, 'todo', ?, ?, ?
                            FROM memberships
                            WHERE class_id = ?
                            """,
                            (notice_id, deadline, now_str, now_str, class_id),
                        )
                    db.execute(
                        "UPDATE todos SET due_at = ? WHERE notice_id = ?",
                        (deadline, notice_id),
                    )
                elif target_scope == "selected" and target_ids:
                    placeholders = ",".join("?" for _ in target_ids)
                    db.execute(
                        "DELETE FROM todos WHERE notice_id = ? AND user_id NOT IN ({})".format(
                            placeholders
                        ),
                        [notice_id] + list(target_ids),
                    )
                if content != notice["content"]:
                    # 仅在尚无人勾选旧清单时重建清单，避免丢失已有勾选记录
                    has_checked = db.execute(
                        """
                        SELECT 1 FROM item_done d
                        JOIN notice_items i ON i.id = d.item_id
                        WHERE i.notice_id = ?
                        LIMIT 1
                        """,
                        (notice_id,),
                    ).fetchone()
                    if has_checked is None:
                        db.execute("DELETE FROM notice_items WHERE notice_id = ?", (notice_id,))
                        features.save_checklist(db, notice_id, content)
                db.commit()
            except Exception:
                db.rollback()
                for p in saved_paths:
                    _remove_file_quietly(p)
                flash("保存修改失败，请重试。", "error")
                return redirect(request.url)

            for p in to_unlink:
                _remove_file_quietly(p)
            flash("通知已更新。", "success")
            return redirect(url_for("class_detail", class_id=class_id) + "#notices")

        flash(error, "error")
        selected_types = (
            form.getlist("submission_types") if form.getlist("submission_types") else list(ALL_SUBMISSION_TYPES)
        )
        form_data = {
            "title": title,
            "content": content,
            "deadline": raw_deadline,
            "tag": tag,
            "require_submission": bool(require_sub),
            "submission_types": selected_types,
            "submission_hint": sub_hint,
            "export_zip_tpl": exp_zip,
            "export_file_tpl": exp_file,
            "export_layout": exp_layout,
            "export_include_meta": bool(exp_meta),
            "action_guide": (form.get("action_guide") or "").strip(),
            "external_form_url": (form.get("external_form_url") or "").strip(),
            "external_form_title": (form.get("external_form_title") or "").strip(),
            "form_fields_text": (form.get("form_fields_text") or "").strip(),
            "target_scope": target_scope,
        }
        selected_target_ids = set(target_ids)
    else:
        exp_cfg = notice_export_config(notice)
        nkeys = set(notice.keys())
        cur_fields = load_form_fields(notice["form_fields"] if "form_fields" in nkeys else "")
        cur_scope = (notice["target_scope"] or "all") if "target_scope" in nkeys else "all"
        existing_targets = load_notice_targets_map(db, [notice_id]).get(notice_id, [])
        selected_target_ids = {t["user_id"] for t in existing_targets}
        form_data = {
            "title": notice["title"],
            "content": notice["content"],
            "deadline": _deadline_input_value(notice["deadline"]),
            "tag": normalize_tag(notice["tag"] if "tag" in nkeys else "general"),
            "require_submission": bool(notice["require_submission"]),
            "submission_types": parse_allowed_types(notice["submission_types"]),
            "submission_hint": notice["submission_hint"] or "",
            "export_zip_tpl": exp_cfg["zip_tpl"],
            "export_file_tpl": exp_cfg["file_tpl"],
            "export_layout": exp_cfg["layout"],
            "export_include_meta": exp_cfg["include_meta"],
            "action_guide": (notice["action_guide"] or "") if "action_guide" in nkeys else "",
            "external_form_url": (notice["external_form_url"] or "") if "external_form_url" in nkeys else "",
            "external_form_title": (notice["external_form_title"] or "") if "external_form_title" in nkeys else "",
            "form_fields_text": "\n".join(cur_fields),
            "target_scope": cur_scope,
        }

    class_members = load_class_members_brief(db, class_id)
    return render_template(
        "notice_edit.html",
        klass=klass,
        notice=notice,
        form_data=form_data,
        notice_tags=NOTICE_TAGS,
        submission_type_options=SUBMISSION_TYPES,
        existing_attachments=existing_attachments,
        export_file_presets=EXPORT_FILE_PRESETS,
        export_zip_presets=EXPORT_ZIP_PRESETS,
        form_field_presets=FORM_FIELD_PRESETS,
        class_members=class_members,
        selected_target_ids=selected_target_ids,
        max_attachments=MAX_ATTACHMENTS_PER_NOTICE,
    )


@bp.route("/classes/<int:class_id>/notices/<int:notice_id>/confirm-done", methods=["POST"])
def confirm_notice_done(class_id, notice_id):
    """成员在通知页一键确认已完成（尤其适用于腾讯文档 / 金山文档外链填表后的打卡同步）。"""
    guard = _require_login_redirect()
    if guard:
        return guard
    klass = _require_class_membership(class_id)
    notice = _load_notice_in_class(class_id, notice_id)
    if not can_user_access_notice(get_db(), notice, g.user["id"], klass["role"]):
        abort(403)

    action = (request.form.get("action") or "done").strip()
    target_status = "todo" if action == "undo" else "done"
    now_str = _now_text()
    db = get_db()
    existing_todo = db.execute(
        "SELECT id FROM todos WHERE notice_id = ? AND user_id = ?",
        (notice_id, g.user["id"]),
    ).fetchone()
    if existing_todo is None:
        db.execute(
            """
            INSERT INTO todos (notice_id, user_id, status, due_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (notice_id, g.user["id"], target_status, notice["deadline"], now_str, now_str),
        )
    else:
        db.execute(
            "UPDATE todos SET status = ?, updated_at = ? WHERE id = ?",
            (target_status, now_str, existing_todo["id"]),
        )
    db.commit()
    if target_status == "done":
        flash("已标记为完成，班委可同步看到你的完成进度。", "success")
    else:
        flash("已取消完成标记。", "info")
    return redirect(url_for("class_detail", class_id=class_id) + "#notice-{}".format(notice_id))


@bp.route("/classes/<int:class_id>/notices/<int:notice_id>/delete", methods=["POST"])
def delete_notice(class_id, notice_id):
    guard = _require_login_redirect()
    if guard:
        return guard
    _require_class_admin(class_id)
    notice = _load_notice_in_class(class_id, notice_id)

    db = get_db()
    db.execute("DELETE FROM notices WHERE id = ? AND class_id = ?", (notice_id, class_id))
    db.commit()
    delete_notice_uploads(class_id, notice_id)
    flash("已删除通知「{}」。".format(notice["title"]), "info")
    return redirect(url_for("class_detail", class_id=class_id) + "#notices")


# ---------------------------------------------------------------------------
# 任务产物提交（文字 / 照片 / 视频 / 文档）
# ---------------------------------------------------------------------------


@bp.route("/classes/<int:class_id>/notices/<int:notice_id>/submit", methods=["GET", "POST"])
def submit_notice(class_id, notice_id):
    guard = _require_login_redirect()
    if guard:
        return guard
    klass = _require_class_membership(class_id)
    notice = _load_notice_in_class(class_id, notice_id)
    if not can_user_access_notice(get_db(), notice, g.user["id"], klass["role"]):
        abort(403)
    nkeys = set(notice.keys())
    form_fields = load_form_fields(notice["form_fields"] if "form_fields" in nkeys else "")
    if not notice["require_submission"] and not form_fields:
        flash("这条通知不需要提交材料。", "info")
        return redirect(url_for("class_detail", class_id=class_id))

    allowed_types = parse_allowed_types(notice["submission_types"])
    allow_text = "text" in allowed_types
    allow_files = any(t in allowed_types for t in ("image", "video", "doc"))

    db = get_db()
    existing = db.execute(
        "SELECT * FROM submissions WHERE notice_id = ? AND user_id = ?",
        (notice_id, g.user["id"]),
    ).fetchone()
    existing_answers = load_form_answers(
        existing["form_answers"] if (existing is not None and "form_answers" in existing.keys()) else ""
    )
    existing_files = []
    if existing is not None:
        existing_files = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM submission_files WHERE submission_id = ? ORDER BY id ASC",
                (existing["id"],),
            ).fetchall()
        ]
        for f in existing_files:
            f["size_display"] = format_file_size(f["file_size"])

    if request.method == "POST":
        content_text = (request.form.get("content_text") or "").strip() if allow_text else ""
        if len(content_text) > 5000:
            flash("文字说明不能超过 5000 个字符。", "error")
            return redirect(request.url)

        answers = {}
        for idx, fname in enumerate(form_fields):
            val = (request.form.get("ff_{}".format(idx)) or "").strip()[:300]
            answers[fname] = val
        has_form_answer = any(bool(v) for v in answers.values())
        form_answers_json = json.dumps(answers, ensure_ascii=False) if form_fields else ""

        remove_ids = set()
        for raw_id in request.form.getlist("remove_file_ids"):
            try:
                remove_ids.add(int(raw_id))
            except ValueError:
                continue

        uploaded_raw = request.files.getlist("files") if allow_files else []
        new_files = [f for f in uploaded_raw if f and f.filename]

        kept_files = [f for f in existing_files if f["id"] not in remove_ids]
        if len(kept_files) + len(new_files) > MAX_FILES_PER_SUBMISSION:
            flash("单条任务最多保留 {} 个附件。".format(MAX_FILES_PER_SUBMISSION), "error")
            return redirect(request.url)

        validated = []
        for storage in new_files:
            orig_name = safe_filename(storage.filename)
            ext = os.path.splitext(orig_name)[1].lower()
            kind = EXT_TO_KIND.get(ext)
            if kind is None:
                flash("不支持的文件格式：{}。".format(orig_name), "error")
                return redirect(request.url)
            if kind not in allowed_types:
                flash(
                    "该任务不允许提交{}文件（{}）。".format(
                        SUBMISSION_TYPE_MAP.get(kind, kind), orig_name
                    ),
                    "error",
                )
                return redirect(request.url)
            validated.append((storage, orig_name, ext, kind))

        if not content_text and not has_form_answer and not kept_files and not validated:
            flash("请至少填写表格内容、文字说明或上传一个附件后再提交。", "error")
            return redirect(request.url)

        now_str = _now_text()
        if existing is None:
            cursor = db.execute(
                """
                INSERT INTO submissions
                    (notice_id, user_id, content_text, form_answers, submitted_at, updated_at,
                     review_status, review_note, reviewed_by, reviewed_at)
                VALUES (?, ?, ?, ?, ?, ?, 'pending', '', NULL, NULL)
                """,
                (notice_id, g.user["id"], content_text, form_answers_json, now_str, now_str),
            )
            submission_id = cursor.lastrowid
        else:
            submission_id = existing["id"]
            db.execute(
                """
                UPDATE submissions
                SET content_text = ?, form_answers = ?, updated_at = ?,
                    review_status = 'pending', review_note = '',
                    reviewed_by = NULL, reviewed_at = NULL
                WHERE id = ?
                """,
                (content_text, form_answers_json, now_str, submission_id),
            )

        # 删除用户勾选移除的旧附件
        to_unlink = []
        if remove_ids:
            for old in existing_files:
                if old["id"] in remove_ids:
                    db.execute(
                        "DELETE FROM submission_files WHERE id = ? AND submission_id = ?",
                        (old["id"], submission_id),
                    )
                    to_unlink.append(old["stored_path"])

        # 保存新上传文件到 data/uploads/class_<id>/notice_<id>/
        saved_paths = []
        rel_dir = os.path.join("class_{}".format(class_id), "notice_{}".format(notice_id))
        abs_dir = os.path.join(upload_root(), rel_dir)
        if validated and not os.path.isdir(abs_dir):
            os.makedirs(abs_dir)

        try:
            for storage, orig_name, ext, kind in validated:
                stored_name = "{}_{}{}".format(g.user["id"], secrets.token_hex(8), ext)
                rel_path = os.path.join(rel_dir, stored_name)
                abs_path = os.path.join(abs_dir, stored_name)
                storage.save(abs_path)
                saved_paths.append(rel_path)
                file_size = os.path.getsize(abs_path)
                mime_type = (
                    storage.mimetype
                    or mimetypes.guess_type(orig_name)[0]
                    or "application/octet-stream"
                )
                db.execute(
                    """
                    INSERT INTO submission_files
                        (submission_id, notice_id, user_id, file_kind, orig_name,
                         stored_path, mime_type, file_size, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        submission_id,
                        notice_id,
                        g.user["id"],
                        kind,
                        orig_name,
                        rel_path,
                        mime_type,
                        file_size,
                        now_str,
                    ),
                )

            # 提交后自动把本人的对应待办标记为「已完成」
            db.execute(
                "UPDATE todos SET status = 'done', updated_at = ? WHERE notice_id = ? AND user_id = ?",
                (now_str, notice_id, g.user["id"]),
            )
            db.commit()
        except Exception:
            db.rollback()
            for p in saved_paths:
                _remove_file_quietly(p)
            flash("保存提交失败，请重试。", "error")
            return redirect(request.url)

        for p in to_unlink:
            _remove_file_quietly(p)

        flash("已提交任务产物，对应待办已同步标记为完成。", "success")
        return redirect(url_for("class_admin.submit_notice", class_id=class_id, notice_id=notice_id))

    notice_atts = load_notice_attachments(db, [notice_id]).get(notice_id, [])
    action_guide_steps = parse_action_guide_steps(
        notice["action_guide"] if "action_guide" in nkeys else ""
    )
    ext_url = (notice["external_form_url"] or "") if "external_form_url" in nkeys else ""
    ext_title = (notice["external_form_title"] or "") if "external_form_title" in nkeys else ""
    ext_platform = detect_online_form_platform(ext_url, ext_title) if ext_url else ("", "")
    # 预填常见的姓名/学号/班级列，减少同学重复打字
    prefill_answers = {}
    for fname in form_fields:
        if fname in existing_answers:
            prefill_answers[fname] = existing_answers[fname]
        elif fname in ("姓名", "学生姓名"):
            prefill_answers[fname] = g.user["name"]
        elif fname in ("学号",):
            prefill_answers[fname] = g.user["student_id"]
        elif fname in ("班级", "专业班级"):
            prefill_answers[fname] = klass["name"]
        else:
            prefill_answers[fname] = ""
    return render_template(
        "notice_submit.html",
        klass=klass,
        notice=notice,
        notice_tag=normalize_tag(notice["tag"] if "tag" in nkeys else "general"),
        notice_tag_label=tag_label(notice["tag"] if "tag" in nkeys else "general"),
        deadline_display=_format_due(notice["deadline"]),
        allowed_types=allowed_types,
        allowed_labels=type_labels(allowed_types),
        allow_text=allow_text,
        allow_files=allow_files,
        accept_attr=accept_attr_for_types(allowed_types),
        existing=existing,
        existing_review_label=review_label(existing["review_status"]) if existing else "",
        existing_files=existing_files,
        notice_attachments=notice_atts,
        action_guide_steps=action_guide_steps,
        external_form_url=ext_url,
        external_form_title=ext_title,
        external_form_platform=ext_platform,
        form_fields=form_fields,
        prefill_answers=prefill_answers,
        max_files=MAX_FILES_PER_SUBMISSION,
    )


@bp.route("/notices/attachments/<int:att_id>")
def serve_notice_attachment(att_id):
    """下载或预览通知附件（仅该班成员可访问）。"""
    guard = _require_login_redirect()
    if guard:
        return guard
    db = get_db()
    row = db.execute(
        """
        SELECT a.*, n.class_id, n.target_scope
        FROM notice_attachments a
        JOIN notices n ON n.id = a.notice_id
        WHERE a.id = ?
        """,
        (att_id,),
    ).fetchone()
    if row is None:
        abort(404)

    member = db.execute(
        "SELECT role FROM memberships WHERE class_id = ? AND user_id = ?",
        (row["class_id"], g.user["id"]),
    ).fetchone()
    if member is None:
        abort(403)
    if member["role"] != "admin" and (row["target_scope"] or "all") == "selected":
        targeted = db.execute(
            "SELECT 1 FROM notice_targets WHERE notice_id = ? AND user_id = ?",
            (row["notice_id"], g.user["id"]),
        ).fetchone()
        if targeted is None:
            abort(403)

    abs_path = _resolve_upload_path(row["stored_path"])
    if not os.path.isfile(abs_path):
        abort(404)

    ext = os.path.splitext(row["orig_name"])[1].lower()
    kind = EXT_TO_KIND.get(ext, "doc")
    as_download = request.args.get("download") == "1" or kind != "image"
    return send_file(
        abs_path,
        mimetype=row["mime_type"] or "application/octet-stream",
        as_attachment=as_download,
        download_name=row["orig_name"],
    )


@bp.route("/submissions/files/<int:file_id>")
def serve_submission_file(file_id):
    guard = _require_login_redirect()
    if guard:
        return guard
    db = get_db()
    row = db.execute(
        """
        SELECT f.*, n.class_id
        FROM submission_files f
        JOIN notices n ON n.id = f.notice_id
        WHERE f.id = ?
        """,
        (file_id,),
    ).fetchone()
    if row is None:
        abort(404)

    # 权限校验：仅提交本人或该班管理员可查看/下载
    if row["user_id"] != g.user["id"]:
        is_admin = db.execute(
            "SELECT 1 FROM memberships WHERE class_id = ? AND user_id = ? AND role = 'admin'",
            (row["class_id"], g.user["id"]),
        ).fetchone()
        if is_admin is None:
            abort(403)

    abs_path = _resolve_upload_path(row["stored_path"])
    if not os.path.isfile(abs_path):
        abort(404)

    as_download = request.args.get("download") == "1" or row["file_kind"] == "doc"
    resp = send_file(
        abs_path,
        mimetype=row["mime_type"] or "application/octet-stream",
        as_attachment=as_download,
        download_name=row["orig_name"],
    )
    return resp


# ---------------------------------------------------------------------------
# 自动收集与一键打包导出（管理员权限）
# ---------------------------------------------------------------------------


def _collect_notice_submissions(db, class_id, notice_id):
    """查询目标成员（全班或定向名单）对某条通知的提交记录、审核状态与附件，自动归类统计。"""
    n_row = db.execute(
        "SELECT target_scope FROM notices WHERE id = ?", (notice_id,)
    ).fetchone()
    is_targeted = bool(n_row is not None and (n_row["target_scope"] or "all") == "selected")
    if is_targeted:
        member_rows = db.execute(
            """
            SELECT u.id AS user_id, u.student_id, u.name, m.role,
                   s.id AS submission_id, s.content_text, s.form_answers, s.submitted_at, s.updated_at,
                   s.review_status, s.review_note, s.reviewed_at,
                   ru.name AS reviewer_name
            FROM notice_targets nt
            JOIN memberships m ON m.class_id = ? AND m.user_id = nt.user_id
            JOIN users u ON u.id = m.user_id
            LEFT JOIN submissions s ON s.notice_id = ? AND s.user_id = u.id
            LEFT JOIN users ru ON ru.id = s.reviewed_by
            WHERE nt.notice_id = ?
            ORDER BY u.student_id ASC
            """,
            (class_id, notice_id, notice_id),
        ).fetchall()
    else:
        member_rows = db.execute(
            """
            SELECT u.id AS user_id, u.student_id, u.name, m.role,
                   s.id AS submission_id, s.content_text, s.form_answers, s.submitted_at, s.updated_at,
                   s.review_status, s.review_note, s.reviewed_at,
                   ru.name AS reviewer_name
            FROM memberships m
            JOIN users u ON u.id = m.user_id
            LEFT JOIN submissions s ON s.notice_id = ? AND s.user_id = u.id
            LEFT JOIN users ru ON ru.id = s.reviewed_by
            WHERE m.class_id = ?
            ORDER BY u.student_id ASC
            """,
            (notice_id, class_id),
        ).fetchall()

    file_rows = db.execute(
        """
        SELECT * FROM submission_files
        WHERE notice_id = ?
        ORDER BY user_id ASC, id ASC
        """,
        (notice_id,),
    ).fetchall()

    files_by_user = {}
    kind_counts = {"text": 0, "image": 0, "video": 0, "doc": 0}
    for row in file_rows:
        item = dict(row)
        item["size_display"] = format_file_size(item["file_size"])
        files_by_user.setdefault(item["user_id"], []).append(item)
        if item["file_kind"] in kind_counts:
            kind_counts[item["file_kind"]] += 1

    entries = []
    submitted_count = 0
    review_counts = {"pending": 0, "approved": 0, "rejected": 0}
    for row in member_rows:
        entry = dict(row)
        ufiles = files_by_user.get(entry["user_id"], [])
        entry["files"] = ufiles
        entry["images"] = [f for f in ufiles if f["file_kind"] == "image"]
        entry["videos"] = [f for f in ufiles if f["file_kind"] == "video"]
        entry["docs"] = [f for f in ufiles if f["file_kind"] == "doc"]
        entry["submitted"] = entry["submission_id"] is not None
        has_text = bool((entry.get("content_text") or "").strip())
        entry["has_text"] = has_text
        entry["form_answers"] = load_form_answers(entry.get("form_answers"))
        entry["has_form_answers"] = any(bool(v.strip()) for v in entry["form_answers"].values())
        if has_text:
            kind_counts["text"] += 1
        if entry["submitted"]:
            submitted_count += 1
            rs = entry.get("review_status") or "pending"
            entry["review_status"] = rs
            entry["review_label"] = review_label(rs)
            if rs in review_counts:
                review_counts[rs] += 1
        else:
            entry["review_status"] = ""
            entry["review_label"] = ""
        entries.append(entry)

    total = len(entries)
    summary = {
        "total": total,
        "submitted": submitted_count,
        "missing": total - submitted_count,
        "approved": review_counts["approved"],
        "rejected": review_counts["rejected"],
        "pending": review_counts["pending"],
        "percent": int(round(submitted_count * 100.0 / total)) if total else 0,
        "kinds": kind_counts,
        "total_files": len(file_rows),
    }
    return entries, summary


def _deadline_remaining_hint(deadline_str, now=None):
    """把截止时间转为适合群内催交的剩余时长提示。"""
    parsed = _parse_datetime(deadline_str)
    if parsed is None:
        return ""
    now = now or datetime.now()
    delta = parsed - now
    total_sec = int(delta.total_seconds())
    if total_sec < 0:
        over_hours = int(abs(total_sec) // 3600)
        if over_hours >= 24:
            return "已截止 {} 天".format(over_hours // 24)
        if over_hours >= 1:
            return "已超过截止时间 {} 小时".format(over_hours)
        return "已超过截止时间"
    if total_sec < 3600:
        mins = max(1, total_sec // 60)
        return "仅剩约 {} 分钟".format(mins)
    hours = total_sec // 3600
    if hours < 24:
        return "距截止还剩约 {} 小时".format(hours)
    days = hours // 24
    rem_hours = hours % 24
    if days <= 2 and rem_hours:
        return "距截止还剩 {} 天 {} 小时".format(days, rem_hours)
    return "距截止还剩 {} 天".format(days)


def build_reminder_payload(klass, notice, entries, summary, submit_url):
    """构造群内催交文案所需的数据载荷。"""
    missing_names = [e["name"] for e in entries if not e["submitted"]]
    rejected_items = [
        {
            "name": e["name"],
            "note": (e.get("review_note") or "").strip(),
        }
        for e in entries
        if e["submitted"] and e.get("review_status") == "rejected"
    ]
    return {
        "class_name": klass["name"],
        "title": notice["title"],
        "deadline_display": _format_due(notice["deadline"]),
        "due_hint": _deadline_remaining_hint(notice["deadline"]),
        "total": summary["total"],
        "submitted": summary["submitted"],
        "missing_count": len(missing_names),
        "rejected_count": len(rejected_items),
        "missing_names": missing_names,
        "rejected_items": rejected_items,
        "submission_hint": (notice["submission_hint"] or "").strip(),
        "submit_url": submit_url,
    }


def _format_name_list(names, at_prefix=False):
    if not names:
        return ""
    if at_prefix:
        return " ".join("@" + n for n in names)
    return "、".join(names)


def render_reminder_text(
    payload,
    style="gentle",
    include_names=True,
    at_prefix=False,
    include_link=True,
):
    """按语气与开关生成适合直接粘贴到 QQ / 微信群的催交文案。"""
    title = payload.get("title") or ""
    total = payload.get("total") or 0
    submitted = payload.get("submitted") or 0
    missing_names = payload.get("missing_names") or []
    rejected_items = payload.get("rejected_items") or []
    rejected_names = [item["name"] for item in rejected_items]
    deadline_display = payload.get("deadline_display") or ""
    due_hint = payload.get("due_hint") or ""
    hint = payload.get("submission_hint") or ""
    submit_url = payload.get("submit_url") or ""

    if not missing_names and not rejected_names:
        return "【已收齐】《{}》全班 {} 人已全部提交完成，辛苦大家配合！".format(title, total)

    lines = []
    if style == "urgent":
        lines.append("【临期催交】《{}》".format(title))
        if deadline_display:
            lines.append(
                "截止时间：{}{}".format(
                    deadline_display, "（{}）".format(due_hint) if due_hint else ""
                )
            )
        lines.append("当前进度：{} / {} 人已提交，请以下同学尽快处理：".format(submitted, total))
    elif style == "compact":
        head = "《{}》进度 {}/{}".format(title, submitted, total)
        if deadline_display:
            head += "，截止 {}".format(deadline_display)
        lines.append(head)
    else:
        lines.append("【提交提醒】《{}》".format(title))
        if deadline_display:
            lines.append(
                "截止时间：{}{}".format(
                    deadline_display, "（{}）".format(due_hint) if due_hint else ""
                )
            )
        status_parts = ["目前 {} / {} 人已交".format(submitted, total)]
        if missing_names:
            status_parts.append("还有 {} 位同学未提交".format(len(missing_names)))
        if rejected_names:
            status_parts.append("{} 位同学需修改重交".format(len(rejected_names)))
        lines.append("，".join(status_parts) + "。")

    if include_names:
        if missing_names:
            lines.append("未提交：{}".format(_format_name_list(missing_names, at_prefix)))
        if rejected_names:
            lines.append("待修改重交：{}".format(_format_name_list(rejected_names, at_prefix)))

    if hint and style != "compact":
        lines.append("提交要求：{}".format(hint))

    if style == "urgent":
        lines.append("麻烦看到消息后尽快提交，避免逾期，谢谢配合！")
    elif style != "compact":
        lines.append("辛苦还没交或需修改的同学抽空处理一下，谢谢大家～")

    if include_link and submit_url:
        lines.append("提交入口：{}".format(submit_url))

    return "\n".join(lines)


def build_todo_reminder_text(klass, notice, uncompleted_members, stats, notice_url):
    """为班级通知页的「未完成名单」生成一键群内催办文案。"""
    names = [m["name"] for m in uncompleted_members]
    if not names:
        return ""
    deadline_display = _format_due(notice.get("deadline"))
    due_hint = _deadline_remaining_hint(notice.get("deadline"))
    lines = ["【任务提醒】《{}》".format(notice["title"])]
    if deadline_display:
        lines.append(
            "截止时间：{}{}".format(
                deadline_display, "（{}）".format(due_hint) if due_hint else ""
            )
        )
    lines.append(
        "当前完成进度：{} / {} 人，还有 {} 位同学未完成：".format(
            stats.get("done", 0), stats.get("total", 0), len(names)
        )
    )
    lines.append("未完成：{}".format("、".join(names)))
    ext_url = (notice.get("external_form_url") or "").strip()
    if ext_url:
        lines.append("在线表格：{}".format(ext_url))
        lines.append("辛苦相关同学点击上方在线表格完成填写，填完后回到班级看板点「已填表」确认，谢谢大家～")
    else:
        lines.append("辛苦相关同学尽快完成并在看板更新状态，谢谢大家～")
    if notice_url:
        lines.append("查看详情：{}".format(notice_url))
    return "\n".join(lines)


@bp.route("/classes/<int:class_id>/notices/<int:notice_id>/submissions")
def notice_submissions(class_id, notice_id):
    guard = _require_login_redirect()
    if guard:
        return guard
    klass = _require_class_admin(class_id)
    notice = _load_notice_in_class(class_id, notice_id)

    entries, summary = _collect_notice_submissions(get_db(), class_id, notice_id)
    state_filter = (request.args.get("state") or "all").strip()
    if state_filter == "submitted":
        visible = [e for e in entries if e["submitted"]]
    elif state_filter == "missing":
        visible = [e for e in entries if not e["submitted"]]
    elif state_filter == "pending":
        visible = [e for e in entries if e["submitted"] and e["review_status"] == "pending"]
    elif state_filter == "approved":
        visible = [e for e in entries if e["submitted"] and e["review_status"] == "approved"]
    elif state_filter == "rejected":
        visible = [e for e in entries if e["submitted"] and e["review_status"] == "rejected"]
    else:
        state_filter = "all"
        visible = entries

    allowed_types = parse_allowed_types(notice["submission_types"])
    notice_tag = normalize_tag(notice["tag"] if "tag" in notice.keys() else "general")
    submit_url = url_for(
        "class_admin.submit_notice",
        class_id=class_id,
        notice_id=notice_id,
        _external=True,
    )
    reminder_payload = build_reminder_payload(klass, notice, entries, summary, submit_url)
    reminder_initial = render_reminder_text(reminder_payload, style="gentle")
    export_cfg = notice_export_config(notice)
    sample_entry = next((e for e in entries if e["submitted"]), None) or (entries[0] if entries else None)
    sample_orig = "报名表.docx"
    sample_note = "《作品名称》-作品类型"
    if sample_entry:
        if sample_entry.get("files"):
            sample_orig = sample_entry["files"][0]["orig_name"]
        if sample_entry.get("has_text"):
            first_line = (sample_entry.get("content_text") or "").strip().splitlines()[0].strip()
            if first_line:
                sample_note = first_line[:36]
    sample_stem, sample_ext = os.path.splitext(sample_orig)
    export_sample = {
        "class_name": klass["name"],
        "title": notice["title"],
        "count_all": summary["submitted"],
        "count_approved": summary["approved"],
        "date": datetime.now().strftime("%Y%m%d"),
        "student_id": sample_entry["student_id"] if sample_entry else "20261501",
        "name": sample_entry["name"] if sample_entry else "张三",
        "note": sample_note,
        "orig_stem": sample_stem or "材料",
        "orig_ext": sample_ext or ".docx",
    }
    form_fields = load_form_fields(
        notice["form_fields"] if "form_fields" in notice.keys() else ""
    )
    is_targeted = (
        (notice["target_scope"] or "all") == "selected"
        if "target_scope" in notice.keys()
        else False
    )
    return render_template(
        "notice_submissions.html",
        klass=klass,
        notice=notice,
        notice_tag=notice_tag,
        notice_tag_label=tag_label(notice_tag),
        deadline_display=_format_due(notice["deadline"]),
        allowed_labels=type_labels(allowed_types),
        entries=visible,
        all_entries=entries,
        summary=summary,
        state_filter=state_filter,
        member_count=summary["total"],
        is_targeted=is_targeted,
        reminder_payload=reminder_payload,
        reminder_initial=reminder_initial,
        export_cfg=export_cfg,
        export_sample=export_sample,
        export_file_presets=EXPORT_FILE_PRESETS,
        export_zip_presets=EXPORT_ZIP_PRESETS,
        form_fields=form_fields,
    )


@bp.route("/classes/<int:class_id>/notices/<int:notice_id>/form-export.csv")
def export_form_csv(class_id, notice_id):
    """把站内结构化填表记录一键导出为 UTF-8-SIG CSV（Excel / WPS 直接打开不乱码）。"""
    guard = _require_login_redirect()
    if guard:
        return guard
    klass = _require_class_admin(class_id)
    notice = _load_notice_in_class(class_id, notice_id)
    form_fields = load_form_fields(
        notice["form_fields"] if "form_fields" in notice.keys() else ""
    )
    entries, _ = _collect_notice_submissions(get_db(), class_id, notice_id)
    scope = (request.args.get("scope") or "all").strip()
    if scope == "approved":
        rows_out = [e for e in entries if e["submitted"] and e["review_status"] == "approved"]
    elif scope == "submitted":
        rows_out = [e for e in entries if e["submitted"]]
    else:
        rows_out = entries

    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf)
    header = ["学号", "姓名", "填报状态", "审核状态", "最近提交时间"] + form_fields + ["补充说明"]
    writer.writerow(header)
    for e in rows_out:
        ans = e.get("form_answers") or {}
        row = [
            e["student_id"],
            e["name"],
            "已提交" if e["submitted"] else "未提交",
            e["review_label"] if e["submitted"] else "",
            e["updated_at"] or "",
        ]
        for f in form_fields:
            row.append(ans.get(f, ""))
        row.append((e.get("content_text") or "").replace("\r\n", "\n"))
        writer.writerow(row)

    data = ("\ufeff" + csv_buf.getvalue()).encode("utf-8")
    buf = io.BytesIO(data)
    buf.seek(0)
    fname = safe_filename("{}_{}_报名汇总表".format(klass["name"], notice["title"])) + ".csv"
    return send_file(buf, mimetype="text/csv; charset=utf-8", as_attachment=True, download_name=fname)


@bp.route("/classes/<int:class_id>/notices/<int:notice_id>/reminder")
def notice_reminder_api(class_id, notice_id):
    """返回指定风格的群内催交文案 JSON（仅班级管理员可用）。"""
    if getattr(g, "user", None) is None:
        return jsonify(ok=False, error="请先登录"), 401
    klass = _require_class_admin(class_id)
    notice = _load_notice_in_class(class_id, notice_id)
    entries, summary = _collect_notice_submissions(get_db(), class_id, notice_id)
    submit_url = url_for(
        "class_admin.submit_notice",
        class_id=class_id,
        notice_id=notice_id,
        _external=True,
    )
    payload = build_reminder_payload(klass, notice, entries, summary, submit_url)
    style = (request.args.get("style") or "gentle").strip()
    if style not in ("gentle", "urgent", "compact"):
        style = "gentle"
    include_names = request.args.get("names", "1") != "0"
    at_prefix = request.args.get("at", "0") == "1"
    include_link = request.args.get("link", "1") != "0"
    text = render_reminder_text(
        payload,
        style=style,
        include_names=include_names,
        at_prefix=at_prefix,
        include_link=include_link,
    )
    return jsonify(ok=True, style=style, text=text, meta=payload)


@bp.route(
    "/classes/<int:class_id>/notices/<int:notice_id>/submissions/<int:user_id>/review",
    methods=["POST"],
)
def review_submission(class_id, notice_id, user_id):
    """班委审核成员提交的产物：通过或打回重交（并同步更新成员待办状态）。"""
    guard = _require_login_redirect()
    if guard:
        return guard
    _require_class_admin(class_id)
    _load_notice_in_class(class_id, notice_id)

    action = (request.form.get("action") or "").strip()
    note = (request.form.get("review_note") or "").strip()[:300]
    if action not in ("approved", "rejected", "pending"):
        flash("无效的审核操作。", "error")
        return redirect(
            url_for("class_admin.notice_submissions", class_id=class_id, notice_id=notice_id)
        )

    db = get_db()
    sub = db.execute(
        """
        SELECT s.id, u.name
        FROM submissions s
        JOIN users u ON u.id = s.user_id
        WHERE s.notice_id = ? AND s.user_id = ?
        """,
        (notice_id, user_id),
    ).fetchone()
    if sub is None:
        flash("该成员尚未提交材料，无法审核。", "error")
        return redirect(
            url_for("class_admin.notice_submissions", class_id=class_id, notice_id=notice_id)
        )

    now_str = _now_text()
    if action == "rejected" and not note:
        note = "请按要求修改后重新提交"

    db.execute(
        """
        UPDATE submissions
        SET review_status = ?, review_note = ?, reviewed_by = ?, reviewed_at = ?
        WHERE id = ?
        """,
        (
            action,
            note if action != "pending" else "",
            g.user["id"] if action != "pending" else None,
            now_str if action != "pending" else None,
            sub["id"],
        ),
    )

    # 同步成员个人待办：打回时自动退回「进行中」，通过时确保为「已完成」
    if action == "rejected":
        db.execute(
            "UPDATE todos SET status = 'doing', updated_at = ? WHERE notice_id = ? AND user_id = ?",
            (now_str, notice_id, user_id),
        )
        flash("已打回 {} 的提交，对方待办已退回待修改。".format(sub["name"]), "info")
    elif action == "approved":
        db.execute(
            "UPDATE todos SET status = 'done', updated_at = ? WHERE notice_id = ? AND user_id = ?",
            (now_str, notice_id, user_id),
        )
        flash("已通过 {} 的提交。".format(sub["name"]), "success")
    else:
        flash("已重置 {} 的审核状态为待审核。".format(sub["name"]), "info")

    db.commit()
    back_state = (request.form.get("state") or "all").strip()
    return redirect(
        url_for(
            "class_admin.notice_submissions",
            class_id=class_id,
            notice_id=notice_id,
            state=back_state,
        )
    )


@bp.route(
    "/classes/<int:class_id>/notices/<int:notice_id>/submissions/approve-all",
    methods=["POST"],
)
def approve_all_pending_submissions(class_id, notice_id):
    """班委一键将本任务所有「待审核」提交全部标为通过（不影响已打回记录）。"""
    guard = _require_login_redirect()
    if guard:
        return guard
    _require_class_admin(class_id)
    _load_notice_in_class(class_id, notice_id)

    db = get_db()
    pending_rows = db.execute(
        "SELECT id, user_id FROM submissions WHERE notice_id = ? AND review_status = 'pending'",
        (notice_id,),
    ).fetchall()
    if not pending_rows:
        flash("当前没有待审核的提交。", "info")
    else:
        now_str = _now_text()
        user_ids = [r["user_id"] for r in pending_rows]
        db.execute(
            """
            UPDATE submissions
            SET review_status = 'approved',
                review_note = CASE WHEN TRIM(review_note) = '' THEN '' ELSE review_note END,
                reviewed_by = ?,
                reviewed_at = ?
            WHERE notice_id = ? AND review_status = 'pending'
            """,
            (g.user["id"], now_str, notice_id),
        )
        placeholders = ",".join("?" for _ in user_ids)
        db.execute(
            "UPDATE todos SET status = 'done', updated_at = ? WHERE notice_id = ? AND user_id IN ({})".format(
                placeholders
            ),
            [now_str, notice_id] + user_ids,
        )
        db.commit()
        flash("已一键通过全部 {} 份待审核提交。".format(len(pending_rows)), "success")

    back_state = (request.form.get("state") or "all").strip()
    return redirect(
        url_for(
            "class_admin.notice_submissions",
            class_id=class_id,
            notice_id=notice_id,
            state=back_state,
        )
    )


@bp.route("/classes/<int:class_id>/notices/<int:notice_id>/submissions/export")
def export_submissions_zip(class_id, notice_id):
    guard = _require_login_redirect()
    if guard:
        return guard
    klass = _require_class_admin(class_id)
    notice = _load_notice_in_class(class_id, notice_id)

    db = get_db()
    entries, summary = _collect_notice_submissions(db, class_id, notice_id)

    # 读取任务默认导出配置，并允许通过 URL 参数临时覆写或保存为新默认规则
    cfg = notice_export_config(notice)
    zip_tpl = (
        request.args.get("zip_tpl").strip()[:120]
        if "zip_tpl" in request.args
        else cfg["zip_tpl"]
    )
    file_tpl = (
        request.args.get("file_tpl").strip()[:120]
        if "file_tpl" in request.args
        else cfg["file_tpl"]
    )
    layout = (request.args.get("layout") or cfg["layout"]).strip()
    if layout not in ("flat", "folder"):
        layout = "folder"
    if "include_meta" in request.args:
        include_meta = request.args.get("include_meta") in ("1", "true", "on", "yes")
    else:
        include_meta = cfg["include_meta"]
    scope = (request.args.get("scope") or "all").strip()
    if scope not in ("all", "approved"):
        scope = "all"

    if request.args.get("save") == "1":
        db.execute(
            """
            UPDATE notices
            SET export_zip_tpl = ?, export_file_tpl = ?, export_layout = ?, export_include_meta = ?
            WHERE id = ? AND class_id = ?
            """,
            (zip_tpl, file_tpl, layout, 1 if include_meta else 0, notice_id, class_id),
        )
        db.commit()

    exported_entries = [
        e for e in entries
        if e["submitted"] and (scope != "approved" or e.get("review_status") == "approved")
    ]
    today_compact = datetime.now().strftime("%Y%m%d")

    form_fields = load_form_fields(
        notice["form_fields"] if "form_fields" in notice.keys() else ""
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        csv_buf = io.StringIO()
        writer = csv.writer(csv_buf)
        writer.writerow(
            ["学号", "姓名", "提交状态", "审核状态", "审核意见", "最近提交时间"]
            + form_fields
            + ["文字说明", "附件数量", "导出文件名"]
        )
        text_lines = [
            "班级：{}".format(klass["name"]),
            "任务：{}".format(notice["title"]),
            "统计：本次导出 {} 人（全班已提交 {} / {} 人 · 已通过 {} · 待审核 {} · 已打回 {}）".format(
                len(exported_entries),
                summary["submitted"],
                summary["total"],
                summary["approved"],
                summary["pending"],
                summary["rejected"],
            ),
            "=" * 48,
            "",
        ]

        global_used_paths = set()
        exported_id_set = {e["user_id"] for e in exported_entries}

        for entry in entries:
            is_included = entry["user_id"] in exported_id_set
            exported_names = []

            if is_included:
                note_first = ""
                if entry["has_text"]:
                    raw_lines = [ln.strip() for ln in entry["content_text"].splitlines() if ln.strip()]
                    if raw_lines:
                        note_first = raw_lines[0][:40]

                folder = safe_filename("{}_{}".format(entry["student_id"], entry["name"]))
                if entry["has_text"]:
                    text_lines.append(
                        "【{} {}】（{} · {}）".format(
                            entry["student_id"],
                            entry["name"],
                            entry["review_label"],
                            entry["updated_at"],
                        )
                    )
                    text_lines.append(entry["content_text"].strip())
                    text_lines.append("")
                    # 有附件时按目录结构放文字说明；纯文字提交在平铺模式下也输出 .txt
                    if layout == "folder" or not entry["files"]:
                        txt_ctx = {
                            "班级": klass["name"],
                            "任务": notice["title"],
                            "日期": today_compact,
                            "学号": entry["student_id"],
                            "姓名": entry["name"],
                            "说明": note_first,
                            "原文件名": "文字说明",
                            "序号": "1",
                        }
                        if layout == "flat":
                            txt_stem = render_export_template(
                                file_tpl, txt_ctx, "{}_{}_文字说明".format(entry["student_id"], entry["name"])
                            )
                            txt_arc = txt_stem + ".txt"
                        else:
                            txt_arc = "产物/{}/文字说明.txt".format(folder)
                        if txt_arc in global_used_paths:
                            s_part, e_part = os.path.splitext(txt_arc)
                            n_i = 2
                            while "{}_{}{}".format(s_part, n_i, e_part) in global_used_paths:
                                n_i += 1
                            txt_arc = "{}_{}{}".format(s_part, n_i, e_part)
                        global_used_paths.add(txt_arc)
                        if layout == "folder" and not include_meta and entry["files"]:
                            # 纯净模式且有实体文件时，不额外塞文字说明.txt
                            global_used_paths.discard(txt_arc)
                        else:
                            zf.writestr(txt_arc, entry["content_text"].strip().encode("utf-8"))
                            if not entry["files"]:
                                exported_names.append(os.path.basename(txt_arc))

                for idx, f in enumerate(entry["files"], start=1):
                    abs_path = _resolve_upload_path(f["stored_path"])
                    if not os.path.isfile(abs_path):
                        continue
                    orig_stem, orig_ext = os.path.splitext(f["orig_name"])
                    file_ctx = {
                        "班级": klass["name"],
                        "任务": notice["title"],
                        "日期": today_compact,
                        "学号": entry["student_id"],
                        "姓名": entry["name"],
                        "说明": note_first,
                        "原文件名": orig_stem or "file",
                        "序号": str(idx),
                    }
                    if file_tpl:
                        rendered_stem = render_export_template(file_tpl, file_ctx, orig_stem or "file")
                        if len(entry["files"]) > 1 and "{序号}" not in file_tpl and "{原文件名}" not in file_tpl:
                            rendered_stem = "{}_{}".format(rendered_stem, idx)
                        final_name = rendered_stem + orig_ext
                    else:
                        final_name = f["orig_name"]

                    if layout == "flat":
                        arc_path = final_name
                    else:
                        base_dir = "产物/{}".format(folder) if include_meta else folder
                        arc_path = "{}/{}".format(base_dir, final_name)

                    if arc_path in global_used_paths:
                        p_stem, p_ext = os.path.splitext(arc_path)
                        dup_i = 2
                        while "{}_{}{}".format(p_stem, dup_i, p_ext) in global_used_paths:
                            dup_i += 1
                        arc_path = "{}_{}{}".format(p_stem, dup_i, p_ext)
                    global_used_paths.add(arc_path)
                    zf.write(abs_path, arc_path)
                    exported_names.append(os.path.basename(arc_path))

            ans = entry.get("form_answers") or {}
            writer.writerow(
                [
                    entry["student_id"],
                    entry["name"],
                    "已提交" if entry["submitted"] else "未提交",
                    entry["review_label"] if entry["submitted"] else "",
                    entry.get("review_note") or "",
                    entry["updated_at"] or "",
                ]
                + [ans.get(f, "") for f in form_fields]
                + [
                    (entry["content_text"] or "").replace("\r\n", "\n"),
                    len(entry["files"]),
                    " ; ".join(exported_names),
                ]
            )

        if include_meta:
            zf.writestr("汇总表.csv", ("\ufeff" + csv_buf.getvalue()).encode("utf-8"))
            zf.writestr("文字提交汇总.txt", "\n".join(text_lines).encode("utf-8"))

    buf.seek(0)
    zip_ctx = {
        "班级": klass["name"],
        "任务": notice["title"],
        "人数": str(len(exported_entries)),
        "日期": today_compact,
    }
    zip_stem = render_export_template(
        zip_tpl, zip_ctx, "{}_{}_产物汇总".format(klass["name"], notice["title"])
    )
    if not zip_stem.lower().endswith(".zip"):
        zip_name = zip_stem + ".zip"
    else:
        zip_name = zip_stem
    return send_file(
        buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name=zip_name,
    )


# ---------------------------------------------------------------------------
# 一键智能解析群通知（本地规则引擎 + 可选 OpenAI 兼容 AI 增强）
# ---------------------------------------------------------------------------

_TAG_KEYWORDS = [
    ("lab", ("实验", "上机", "代码", "运行截图", "实训", "调试", "源码", "实验报告")),
    ("contest", ("竞赛", "比赛", "大赛", "挑战杯", "互联网+", "大创", "蓝桥杯", "ACM", "参赛", "赛题", "双创", "赛道")),
    ("homework", ("作业", "习题", "课后", "练习", "论文", "读书报告", "课设", "课程设计", "选题")),
    ("material", ("材料", "表格", "登记", "申请表", "证明", "体检", "体测", "汇总", "信息收集", "报名表", "奖学金", "助学金", "团员")),
    ("meeting", ("班会", "开会", "集合", "活动", "团日", "志愿", "讲座", "宣讲", "宣教", "签到", "晚点名", "到梦空间", "雪场", "滑雪")),
]

_CN_WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}

_TASK_PLATFORMS = (
    "到梦空间", "第二课堂", "超星学习通", "学习通", "雨课堂", "青年大学习",
    "易班", "智慧树", "中国大学MOOC", "教务系统", "智慧校园", "PU口袋校园",
    "腾讯文档", "金山文档", "WPS云文档", "问卷星", "腾讯问卷", "飞书文档",
)

_ACTION_KEYWORDS = (
    ("报名", "报名"),
    ("签到", "签到"),
    ("打卡", "打卡"),
    ("集合", "集合"),
    ("参会", "参会"),
    ("开班会", "开班会"),
    ("填报", "填报"),
    ("填写", "填写"),
    ("提交", "提交"),
    ("上交", "上交"),
    ("上传", "上传"),
    ("打包", "打包提交"),
    ("评选", "评选"),
    ("测评", "测评"),
    ("投票", "投票"),
    ("答题", "答题"),
    ("考试", "考试"),
    ("体测", "体测"),
    ("预约", "预约"),
    ("选课", "选课"),
    ("缴费", "缴费"),
    ("核对", "核对"),
    ("确认", "确认"),
    ("讲座", "讲座"),
    ("参加", "参加"),
)

_BOOK_PLACEHOLDERS = {
    "作品名称", "作品名", "姓名", "题目", "标题", "论文题目", "主题", "活动名称", "文件名称",
}

_EXTERNAL_FORM_CUES = (
    "腾讯文档", "腾讯在线文档", "腾讯表格", "金山文档", "wps云文档", "wps文档",
    "共享表格", "在线表格", "在线文档", "共享文档", "问卷星", "腾讯问卷",
    "飞书文档", "石墨文档", "docs.qq.com", "kdocs.cn", "wjx.cn", "wenjuan.com",
)


def _apply_cn_period(hour, period):
    if period in ("下午", "晚上", "今晚", "晚") and 1 <= hour <= 11:
        return hour + 12
    if period == "中午" and 1 <= hour <= 5:
        return hour + 12
    return hour


def _extract_time_of_day(text):
    """从中文片段里解析时分，时间段（如 7:00-12:30 / 13:30-20:00）取结束时间，返回 (hour, minute) 或 None。"""
    # 1. 时间段 HH:MM - HH:MM（优先取结束时间）
    m = re.search(
        r"(上午|早上|中午|下午|晚上|今晚|晚)?\s*\d{1,2}\s*[:：]\s*\d{2}\s*[-~～至到—–]+\s*(上午|早上|中午|下午|晚上|今晚|晚)?\s*(\d{1,2})\s*[:：]\s*(\d{2})",
        text,
    )
    if m:
        p_start, p_end = m.group(1) or "", m.group(2) or ""
        hour, minute = int(m.group(3)), int(m.group(4))
        hour = _apply_cn_period(hour, p_end or p_start)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute

    # 2. 中文时间段 X点 - Y点半
    m = re.search(
        r"(上午|早上|中午|下午|晚上|今晚|晚)?\s*\d{1,2}\s*[点时](?:半|\d{1,2}分?)?\s*[-~～至到—–]+\s*(上午|早上|中午|下午|晚上|今晚|晚)?\s*(\d{1,2})\s*[点时](?:(半)|(\d{1,2})\s*分?)?",
        text,
    )
    if m:
        p_start, p_end = m.group(1) or "", m.group(2) or ""
        hour = int(m.group(3))
        minute = 30 if m.group(4) else (int(m.group(5)) if m.group(5) else 0)
        hour = _apply_cn_period(hour, p_end or p_start)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute

    # 3. 单个 HH:MM
    m = re.search(r"(上午|早上|中午|下午|晚上|今晚|晚)?\s*(\d{1,2})\s*[:：]\s*(\d{2})", text)
    if m:
        period, hour, minute = m.group(1) or "", int(m.group(2)), int(m.group(3))
        hour = _apply_cn_period(hour, period)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute

    # 4. 单个 X点(半/Y分)
    m = re.search(r"(上午|早上|中午|下午|晚上|今晚|晚)?\s*(\d{1,2})\s*[点时](?:(半)|(\d{1,2})\s*分?)?", text)
    if m:
        period = m.group(1) or ""
        hour = int(m.group(2))
        minute = 30 if m.group(3) else (int(m.group(4)) if m.group(4) else 0)
        hour = _apply_cn_period(hour, period)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    return None


def _resolve_month_day(year, month, day, hour, minute, now):
    try:
        dt = datetime(year, month, day, hour, minute)
    except ValueError:
        return None
    if (now - dt).days > 180:
        try:
            dt = datetime(year + 1, month, day, hour, minute)
        except ValueError:
            return None
    return dt


def _extract_deadline_from_text(text, now=None):
    """按子句上下文识别最符合班级任务要求的截止/集合时间，返回 YYYY-MM-DDTHH:MM 或空串。"""
    now = now or datetime.now()
    clauses = [c.strip() for c in re.split(r"[\n。！？!?；;]+", text or "") if c.strip()]
    candidates = []

    date_pattern = re.compile(
        r"(?P<full>(?P<fy>20\d{2})\s*[-/年.]\s*(?P<fm>\d{1,2})\s*[-/月.]\s*(?P<fd>\d{1,2})\s*[日号]?)"
        r"|(?P<md>(?<!\d)(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*[日号])"
        r"|(?P<rel>大后天|后天|明天|明晚|今天|今晚)"
        r"|(?P<wk>(?P<wpre>下周|本周|这周)?(?:周|星期)(?P<wday>[一二三四五六日天]))"
    )

    for clause in clauses:
        # 跳过“一、活动时间”标题行本身（时间通常在下一行）
        matches = list(date_pattern.finditer(clause))
        if not matches:
            continue

        # 如果是跨天区间（如“组队报名：2026年11月27日-12月15日”或“创作开发：12月20日-2月28日”），
        # 归类为一般赛程区间，权重低于明确带“前/截止/提交/集合”的班级截止时间
        is_date_range_schedule = bool(
            re.search(r"[日号]\s*[-~～至到—–]+\s*(?:20\d{2}年)?\d{1,2}月\d{1,2}[日号]", clause)
        )
        is_incidental = bool(
            re.search(r"签到码|验证码|开放|公布|发布|左右发|发送到群|发到群|线上培训|创作开发|初赛|复赛|决赛|评审", clause)
        )
        has_explicit_ddl = bool(
            re.search(r"截止|之前|以前|\d\s*前|须在|务必在|提交|上交|上传|发送至|发给|打包|集合|开班会|开会|准时|到场", clause)
        )
        has_action_word = bool(
            re.search(r"报名|签到(?!码)|打卡|填报|填写|完成|考试|体测|讲座|宣教", clause)
        )

        # 若句内已有具体 M月D日（如“12月2日（周三）中午 11:50”），先过滤掉附带的星期匹配，避免截断后面的时刻
        if re.search(r"\d{1,2}\s*月\s*\d{1,2}\s*[日号]", clause):
            matches = [m for m in matches if not m.group("wk")]
            if not matches:
                continue

        # 若句内有“日期A-日期B”且无明确截止词，只取结束日期 B 作为该句候选
        iter_matches = [matches[-1]] if (is_date_range_schedule and len(matches) >= 2) else matches

        for idx, m in enumerate(iter_matches):
            seg_end = iter_matches[idx + 1].start() if idx + 1 < len(iter_matches) else len(clause)
            # 保留当前日期及后面紧跟的时间说明（最多到下一个日期前）
            local_seg = clause[m.start():seg_end]
            tod = _extract_time_of_day(local_seg)
            has_tod = tod is not None
            hour, minute = tod if tod else (23, 59)

            dt = None
            if m.group("full"):
                try:
                    dt = datetime(int(m.group("fy")), int(m.group("fm")), int(m.group("fd")), hour, minute)
                except ValueError:
                    dt = None
            elif m.group("md"):
                dt = _resolve_month_day(now.year, int(m.group("m")), int(m.group("d")), hour, minute, now)
            elif m.group("rel"):
                kw = m.group("rel")
                offset_map = {"大后天": 3, "后天": 2, "明天": 1, "明晚": 1, "今天": 0, "今晚": 0}
                if kw in ("今晚", "明晚") and not has_tod:
                    hour, minute = 22, 0
                dt = (now + timedelta(days=offset_map[kw])).replace(
                    hour=hour, minute=minute, second=0, microsecond=0
                )
            elif m.group("wk"):
                # 若同一句里已经有具体 M月D日（例如“12月2日（周三）中午 11:50”），跳过括号里的星期避免重复
                if re.search(r"\d{1,2}\s*月\s*\d{1,2}\s*[日号]", clause):
                    continue
                prefix = m.group("wpre") or ""
                target_wd = _CN_WEEKDAY[m.group("wday")]
                monday = now.date() - timedelta(days=now.weekday())
                if prefix == "下周":
                    target_date = monday + timedelta(days=7 + target_wd)
                else:
                    target_date = monday + timedelta(days=target_wd)
                    if not prefix and target_date < now.date():
                        target_date += timedelta(days=7)
                dt = datetime(target_date.year, target_date.month, target_date.day, hour, minute)

            if dt is None:
                continue

            score = 0
            if has_explicit_ddl:
                score += 5
            elif has_action_word:
                score += 3
            if has_tod:
                score += 2
            if is_date_range_schedule and not has_explicit_ddl:
                score -= 3
            if is_incidental and not has_explicit_ddl:
                score -= 4
            candidates.append((score, dt))

    if not candidates:
        return ""
    best_score = max(c[0] for c in candidates)
    top_dts = [c[1] for c in candidates if c[0] == best_score]
    # 同优先级（如同一天先报名 7:00-12:30 再签到 13:30-20:00）取最终截止时间
    chosen = max(top_dts)
    return chosen.strftime("%Y-%m-%dT%H:%M")


def _strip_notice_noise(line):
    """去掉通知行首的 @所有人、装饰符号、泛化标签与客套称呼。"""
    s = (line or "").strip()
    if not s:
        return ""
    s = re.sub(r"^[\s⚠️❗‼️⭐🌟📢🔔📌🔴🟢🔵✅⭕👉▶►•·\-—*_#]+", "", s)
    prev = None
    while s and s != prev:
        prev = s
        s = re.sub(r"^@(?:所有人|全体成员|全体同学|[\w\u4e00-\u9fa5]{1,12})\s*", "", s)
        s = re.sub(
            r"^【(?:重要通知|紧急通知|通知|提醒|温馨提示|转发|必看|活动通知|作业通知|班级通知)】\s*",
            "",
            s,
        )
        s = re.sub(
            r"^(?:各位同学(?:们)?|全体同学|本班同学|各班同学|同学们|大家好|各位|通知|重要通知|紧急通知|温馨提示|转发|转|收到请回复|收到扣1|麻烦大家)[：:，,、!\s！]*",
            "",
            s,
        )
        s = re.sub(
            r"^(?:请|麻烦|务必|请务必)\s*(?:本班同学|全体同学|各位同学|各班同学|各班团支书|各班班长|各班负责人|大家|同学们|各位|所有同学|每[位个]同学)?[：:，,\s]*",
            "",
            s,
        )
    return s.strip()


def _safe_trim_title(text, limit=28):
    """安全裁剪标题：不截断在书名号/括号中间，不留残缺标点。"""
    s = re.sub(r"\s+", " ", (text or "")).strip()
    s = re.sub(r"[\s，,、。；;：:！!？?（(《“\"'①②③④⑤]+$", "", s)
    # 清除末尾未闭合的书名号/括号
    if s.count("《") > s.count("》"):
        cut = s.rfind("《")
        if cut >= 4:
            s = s[:cut].rstrip(" ，,、：:①②③④⑤")
    if s.count("（") > s.count("）"):
        cut = s.rfind("（")
        if cut >= 4:
            s = s[:cut].rstrip(" ，,、：:")
    if len(s) <= limit:
        return s

    # 优先在自然分隔符处截断
    for sep in ("，", "、", "；", "：", " "):
        pos = s.rfind(sep, 8, limit + 1)
        if pos >= 8:
            cand = s[:pos].strip()
            if cand.count("《") == cand.count("》"):
                return cand

    # 避免切在《…》中间
    trimmed = s[: limit - 1]
    if trimmed.count("《") > trimmed.count("》"):
        pos = trimmed.rfind("《")
        if pos >= 6:
            trimmed = trimmed[:pos]
    trimmed = re.sub(r"[\s，,、。；;：:！!？?（(《“\"'①②③④⑤的在和与及]+$", "", trimmed)
    return (trimmed + "…") if trimmed else s[:limit]


def _extract_actions_from_text(text, max_count=2):
    found = []
    # 排除“签到码”误命中“签到”
    probe = text.replace("签到码", "")
    for kw, label in _ACTION_KEYWORDS:
        if kw in probe and label not in found:
            if label == "参加" and any(x in found for x in ("报名", "参会", "开班会")):
                continue
            if label == "讲座" and "参会" in found:
                continue
            found.append(label)
        if len(found) >= max_count:
            break
    return found


def _extract_title_from_text(raw_text):
    """智能提取贴合现实习惯的通知标题（去掉 @所有人/客套话，支持活动主题/多书名号归并）。"""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return ""
    raw_lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]

    # 1. 显式分节标题：“一、活动主题 / 活动名称 / 主题”的下一行或同行内容（如电信杯通知）
    m_theme = re.search(
        r"(?:^|\n)\s*(?:[一二三四五六七八九十]+[、.．]\s*)?(?:活动主题|竞赛主题|比赛名称|活动名称|会议主题)\s*[：:\n]\s*([^\n]{4,40})",
        cleaned,
    )
    if m_theme:
        cand = _strip_notice_noise(m_theme.group(1))
        if 4 <= len(cand) <= 34:
            if "报名" in cleaned and "报名" not in cand and len(cand) <= 26:
                cand += "报名"
            return _safe_trim_title(cand, 30)

    # 2. 正式公文式“关于……的通知/公告/安排”
    m_about = re.search(
        r"关于(?:开展|组织|举办|做好|落实|进行)?\s*([^\n，,。；;！!？?]{4,40}?)\s*(?:的通知|的公告|的安排|事宜)",
        cleaned[:240],
    )
    if m_about:
        return _safe_trim_title(m_about.group(1).strip(), 30)

    # 3. 过滤掉纯 @所有人 / 纯称呼 / 平台顶栏行，整理有效行
    meaningful = []
    for ln in raw_lines:
        if re.match(r"^(?:金山文档|腾讯文档|WPS云文档|小程序)(?:\s*[|｜/]\s*.*)?$", ln, re.I):
            continue
        if re.match(r"^所有人可编辑|^由\s+.+\s+创建$", ln):
            continue
        stripped = _strip_notice_noise(ln)
        if stripped:
            meaningful.append((ln, stripped))

    # 4. 如果首条有效行本身就是干净短标题（如“附件1 “心赴志愿，薪火相传”主题作品征集活动报名表”）
    if meaningful:
        raw0, s0 = meaningful[0]
        s0_unwrapped = re.sub(r"^【(.{4,26})】$", r"\1", s0)
        s0_unwrapped = re.sub(r"^附件\s*\d+\s*", "", s0_unwrapped).strip()
        # 引号内部的逗号（如“心赴志愿，薪火相传”）不视为分句逗号
        s0_no_quote = re.sub(r"“[^”\n]*”|\"[^\"\n]*\"|《[^》\n]*》", "X", s0_unwrapped)
        if (
            4 <= len(s0_unwrapped) <= 30
            and not re.search(r"[。；;！!？?]", s0_no_quote)
            and not re.search(r"，.{6,}", s0_no_quote)
            and not re.match(r"^(?:[一二三四五六七八九十\d]+[、.．]|20\d{2}|[01]?\d月|今天|明天|本周|下周)", s0_unwrapped)
            and "集合" not in s0_unwrapped
        ):
            return _safe_trim_title(s0_unwrapped, 30)

    # 5. 提取完整书名号《…》（排除命名示例占位符如《作品名称》）
    books = []
    for b in re.findall(r"《([^《》\n]{2,42})》", cleaned):
        b_clean = b.strip(" \"'“”")
        if b_clean and b_clean not in _BOOK_PLACEHOLDERS and b_clean not in books:
            books.append(b_clean)

    platform = next((p for p in _TASK_PLATFORMS if p in cleaned), "")
    actions = _extract_actions_from_text(cleaned, max_count=2)
    action_str = "与".join(actions) if len(actions) == 2 else (actions[0] if actions else "")

    if len(books) >= 2:
        if sum(len(b) for b in books[:2]) <= 14:
            combo = "《{}》《{}》{}".format(books[0], books[1], action_str)
            return _safe_trim_title(combo, 28)
        cn_num = {2: "两", 3: "三", 4: "四", 5: "五"}.get(len(books), str(len(books)))
        joined_books = " ".join(books) + " " + cleaned
        if "主题活动" in joined_books:
            noun, measure = "主题活动", "项"
        elif "活动" in joined_books:
            noun, measure = "活动", "项"
        elif "讲座" in joined_books:
            noun, measure = "讲座", "场"
        elif any(k in joined_books for k in ("比赛", "大赛", "竞赛")):
            noun, measure = "赛事", "项"
        elif "作业" in joined_books:
            noun, measure = "作业", "项"
        else:
            noun, measure = "任务", "项"
        title_core = "{}{}{}{}{}".format(platform, cn_num, measure, noun, action_str)
        return _safe_trim_title(title_core, 28)

    if len(books) == 1:
        b = books[0]
        suffix = action_str if (action_str and action_str not in b) else ""
        if platform and platform not in b and len(platform) + len(b) + len(suffix) <= 24:
            return _safe_trim_title("{}《{}》{}".format(platform, b, suffix), 28)
        if len(b) + len(suffix) + 2 <= 28:
            return _safe_trim_title("《{}》{}".format(b, suffix), 28)
        return _safe_trim_title(b, 28)

    # 6. 宣教讲座 / 班会 / 集合类口语短行通知（如图二滑雪集合、图三艾滋病讲座）
    m_lecture = re.search(r"开展([^\n，,。；;]{3,22}?(?:讲座|宣讲|培训|活动|比赛|竞赛))", cleaned)
    if m_lecture:
        base = m_lecture.group(1).strip()
        if "报名" in cleaned and "报名" not in base and len(base) <= 20:
            base += "报名与参会" if any(k in cleaned for k in ("参会", "到场", "考勤")) else "报名"
        return _safe_trim_title(base, 28)

    if "滑雪" in cleaned or ("雪场" in cleaned and "集合" in cleaned):
        bus_m = re.search(r"(\d+号车)", cleaned)
        bus_suffix = "（{}）".format(bus_m.group(1)) if bus_m else ""
        return _safe_trim_title("滑雪课集合与场地流程{}".format(bus_suffix), 28)

    # 7. 常规子句核心动作提取：跳过命名规则/注意事项，去掉句首时间短语
    time_lead_re = re.compile(
        r"^(?:在|于)?(?:20\d{2}年)?(?:\d{1,2}月\d{1,2}[日号]|大后天|后天|明天|明晚|今天|今晚|(?:本周|下周|这周)?(?:周|星期)[一二三四五六日天])?"
        r"(?:上午|早上|中午|下午|晚上|今晚|晚)?"
        r"(?:\d{1,2}\s*[:：]\s*\d{2}(?:\s*[-~～至到—–]+\s*\d{1,2}\s*[:：]\s*\d{2})?|\d{1,2}\s*[点时](?:半|\d{1,2}分?)?)?"
        r"(?:时间段之间|之间|之前|以前|前|左右)?[\s，,]*"
    )
    meta_lead_re = re.compile(r"^(?:作品命名|文件命名|压缩包命名|命名格式|命名规则|注意|温馨提示|详情见|本次活动设有|否则|注[：:])")
    verb_re = re.compile(r"提交|上交|上传|填写|填报|报名|签到|打卡|开班会|开会|集合|参加|参会|完成|打包|发送|核对|确认|考试|体测|预约|选课|缴费")

    best_clause = ""
    fallback_clause = ""
    for seg in re.split(r"[\n。！？!?；;，,]+", cleaned):
        c = _strip_notice_noise(seg)
        if not c or meta_lead_re.match(c):
            continue
        c_core = time_lead_re.sub("", c).strip()
        c_core = re.sub(r"^(?:请|须|务必|需要|要)\s*", "", c_core).strip()
        if not c_core or len(c_core) < 3:
            c_core = c
        if not fallback_clause and len(c_core) >= 4:
            fallback_clause = c_core
        if verb_re.search(c_core) and len(c_core) >= 4:
            best_clause = c_core
            break

    chosen = best_clause or fallback_clause or (meaningful[0][1] if meaningful else cleaned)
    return _safe_trim_title(chosen, 28)


def _extract_external_form_local(raw_text):
    """识别原文中的腾讯文档 / 金山文档 / 问卷星链接或共享表格提及。"""
    text = raw_text or ""
    low = text.lower()
    url = ""
    for m in re.finditer(r"https?://[^\s<>\"'）)】》\u4e00-\u9fa5]+", text):
        cand = m.group(0).rstrip(".,;!?，。；！？")
        url = cand
        break
    if not url:
        m_bare = re.search(
            r"(?:www\.)?(?:docs\.qq\.com|kdocs\.cn|wps\.cn|wjx\.cn|wjx\.top|wenjuan\.com|wj\.qq\.com|feishu\.cn|shimo\.im)/[^\s<>\"'）)】》\u4e00-\u9fa5]+",
            text,
            re.I,
        )
        if m_bare:
            url = "https://" + m_bare.group(0).rstrip(".,;!?，。；！？")

    mentions_form = any(cue in low for cue in _EXTERNAL_FORM_CUES)
    needs_form = bool(url) or mentions_form

    form_title = ""
    if needs_form:
        # 优先取“报名表 / 共享表格 / 登记表 / 统计表”前面的完整名称（允许引号内带逗号，如“心赴志愿，薪火相传”主题作品征集活动报名表）
        m_ft = re.search(
            r"((?:“[^”\n]{2,26}”|《[^》\n]{2,26}》|[^\n，,。；;：:]{1,20}){1,3}(?:报名表|登记表|统计表|信息表|共享表格|在线表格))",
            text,
        )
        if m_ft:
            cand_ft = _strip_notice_noise(m_ft.group(1))
            cand_ft = re.sub(r"^(?:附件\s*\d+\s*|报名的同学请填写下方的|请填写下方的|填写下方的|填写)", "", cand_ft).strip(" 的")
            if len(cand_ft) >= 3:
                form_title = cand_ft
        if not form_title:
            _, plat_label = detect_online_form_platform(url, text)
            form_title = "{}在线填报".format(plat_label)

    return {
        "external_form_url": url,
        "external_form_title": form_title[:120] if needs_form else "",
        "needs_external_form": needs_form,
    }


def _extract_action_guide_local(raw_text, deadline="", external_form=None):
    """本地规则提炼 2-5 条面向同学的分步操作提示，帮同学快速看懂流程和关键注意项。"""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return ""
    ext = external_form or {}
    steps = []

    def add_step(s):
        s = re.sub(r"\s+", " ", (s or "")).strip(" ；;。")
        if not s or len(s) < 4:
            return
        if len(s) > 72:
            s = _safe_trim_title(s, 70)
        # 避免重复添加高度相似的步骤
        for old in steps:
            if s in old or old in s:
                return
        steps.append(s)

    # 场景1：到梦空间多步报名+签到
    if "到梦空间" in cleaned and "报名" in cleaned:
        if any(k in cleaned for k in ("名单上的同学", "名单内", "不要乱报")):
            add_step("先确认自己在参与名单内（不在名单请勿乱报，避免扣分或拉黑）")
        m_reg = re.search(r"(\d{1,2}月\d{1,2}[日号]\s*\d{1,2}[:：]\d{2}\s*[-~至]\s*\d{1,2}[:：]\d{2})[^。；;\n]{0,16}报名", cleaned)
        if m_reg:
            add_step("{} 登录到梦空间APP搜索指定活动完成报名".format(m_reg.group(1)))
        else:
            add_step("登录到梦空间APP搜索指定活动完成报名")
        m_code = re.search(r"签到码[^。；;\n]{2,28}", cleaned)
        if m_code:
            add_step("关注群内消息：{}".format(m_code.group(0)))
        m_sign = re.search(r"(\d{1,2}月\d{1,2}[日号]\s*\d{1,2}[:：]\d{2}\s*[-~至]\s*\d{1,2}[:：]\d{2})[^。；;\n]{0,16}签到", cleaned)
        if m_sign:
            add_step("{} 在到梦空间完成活动签到（报名与签到缺一不可，逾期无法补录）".format(m_sign.group(1)))
        elif "签到" in cleaned:
            add_step("按要求完成活动签到，避免扣信誉分或漏加学分")
        if steps:
            return "\n".join("{}. {}".format(i + 1, st) for i, st in enumerate(steps[:5]))

    # 场景2：短行口语流程通知（如滑雪课集合、外出集合等）
    raw_lines = [_strip_notice_noise(ln) for ln in cleaned.splitlines()]
    raw_lines = [ln for ln in raw_lines if ln and len(ln) >= 3]
    if 4 <= len(raw_lines) <= 12 and all(len(ln) <= 36 for ln in raw_lines) and not any(re.match(r"^[一二三四五六七八九十]+[、.]", ln) for ln in raw_lines):
        # 合并过于零碎的相邻短行
        buf = []
        for ln in raw_lines:
            if buf and len(buf[-1]) + len(ln) <= 28:
                buf[-1] = buf[-1] + "，" + ln
            else:
                buf.append(ln)
        for st in buf[:5]:
            add_step(st)
        return "\n".join("{}. {}".format(i + 1, st) for i, st in enumerate(steps[:5]))

    # 场景3：通用结构化提取（填表/组队 -> 地点时间 -> 提交要求 -> 关键注意项）
    if ext.get("needs_external_form"):
        if "QQ群" in cleaned or "微信群" in cleaned:
            add_step("先点击上方在线表格完成报名填写，并按要求加入通知群")
        else:
            add_step("先点击上方在线表格完成登记 / 报名填写，填完回来标记已完成")

    m_team = re.search(r"(每队[^。\n]{4,36})", cleaned)
    if m_team:
        add_step("组队要求：{}".format(m_team.group(1)))

    m_place = re.search(r"(?:活动地点|地点)\s*[：:\n]\s*([^\n。；;]{2,26})", cleaned)
    if m_place:
        place = m_place.group(1).strip()
        time_hint = _format_due(deadline.replace("T", " ") + ":00") if deadline and len(deadline) == 16 else ""
        if time_hint:
            add_step("于 {} 前准时到达「{}」参加活动".format(time_hint, place))
        else:
            add_step("按通知时间准时到达「{}」参加活动".format(place))

    for seg in re.split(r"[\n。！？!?；;]+", cleaned):
        s = _strip_notice_noise(seg)
        if not s or len(s) < 6:
            continue
        if any(k in s for k in ("考勤", "签字", "命名", "截止", "前提交", "前上交", "前以班级为单位", "至少上交", "不要迟到", "缺一不可", "扣信誉分", "无法补")):
            add_step(s)
        if len(steps) >= 5:
            break

    if not steps and deadline:
        t_str = deadline.replace("T", " ")
        add_step("请在 {} 前按正文要求完成本次任务".format(t_str))

    return "\n".join("{}. {}".format(i + 1, st) for i, st in enumerate(steps[:5]))


def _convert_cn_naming_expr(expr, is_zip=False):
    """把中文命名表达式（如 班级-姓名-《作品名称》-作品类型 / 班级+上交人数）转为软编码模板。"""
    s = (expr or "").strip()
    s = re.sub(r"^[为是：:\s]+", "", s)
    s = re.sub(r"(?:命名|即可|格式|上传|提交|发给.*|发送.*)$", "", s).strip(" 。，,；;\"'“”")
    if not s:
        return ""

    # 1. 特殊形式：以2026150开头+姓名 / 以计科开头_姓名
    m_prefix = re.match(
        r"^以\s*([A-Za-z0-9\u4e00-\u9fa5_-]{2,20})\s*开头(?:\s*([+＋_\-—])\s*(.+))?$",
        s,
    )
    if m_prefix:
        prefix = m_prefix.group(1)
        sep = m_prefix.group(2) or ""
        tail = (m_prefix.group(3) or "").strip()
        tail_tpl = _convert_cn_naming_expr(tail, is_zip=is_zip) if tail else ""
        # 中文里“以2026150开头+姓名”的“+”通常表示拼接而非字面加号
        joiner = "" if sep in ("+", "＋") else sep
        return prefix + joiner + (tail_tpl or "{姓名}")

    # 2. 按常见分隔符切分并映射变量；无分隔符时按从左到右扫描字段名（如“按学号姓名命名”）
    sep_match = re.search(r"([_\-—+＋])", s)
    raw_sep = sep_match.group(1) if sep_match else ""
    out_sep = "+" if (is_zip and raw_sep in ("+", "＋")) else ("_" if raw_sep in ("+", "＋") else raw_sep)

    if raw_sep:
        tokens = re.split(r"\s*[_\-—+＋]\s*", s)
    else:
        found = [
            m.group(0)
            for m in re.finditer(
                r"《[^》]+》|专业班级|班级|学号|姓名|名字|上交人数|提交人数|人数|任务名?|作业名?|活动名|作品名称|作品名|作品类型|原文件名|文件名",
                s,
            )
        ]
        tokens = found if found else [s]

    mapped = []
    for tok in tokens:
        t = tok.strip(" \"'“”()（）")
        if not t:
            continue
        if is_zip and re.search(r"人数", t):
            mapped.append("{人数}人")
        elif re.search(r"班级|专业班", t):
            mapped.append("{班级}")
        elif re.search(r"学号", t):
            mapped.append("{学号}")
        elif re.search(r"姓名|名字", t):
            mapped.append("{姓名}")
        elif re.search(r"任务|作业|活动名", t):
            mapped.append("{任务}")
        elif re.search(r"《[^》]+》|作品|题目|标题|主题|类型|名称|说明", t):
            if not mapped or mapped[-1] != "{说明}":
                mapped.append("{说明}")
        elif re.search(r"原文件|文件名", t):
            mapped.append("{原文件名}")
        elif re.match(r"^[A-Za-z0-9\u4e00-\u9fa5]{1,16}$", t):
            mapped.append(t)

    if not mapped:
        return ""
    if not any("{" in m for m in mapped):
        return ""
    return (out_sep if out_sep else "_").join(mapped)


def _extract_export_rules_from_text(text):
    """从通知原文里自动识别文件命名格式、压缩包命名格式与推荐目录结构。"""
    file_tpl = ""
    zip_tpl = ""
    layout = "folder"
    include_meta = True

    # 识别压缩包命名格式
    m_zip = re.search(
        r"压缩包命名(?:规则|格式|方式|要求)?(?:为|是)?\s*[：:]?\s*([^\n，,。；;]{2,40})",
        text,
    )
    if m_zip:
        zip_tpl = _convert_cn_naming_expr(m_zip.group(1), is_zip=True)

    # 识别单份文件/作品命名格式
    m_file = re.search(
        r"(?:文件|作品|材料|附件|报名表)命名(?:规则|格式|方式|要求)?(?:为|是)?\s*[：:]?\s*([^\n，,。；;]{2,50})",
        text,
    )
    if not m_file:
        m_file = re.search(
            r"(?:按|以)\s*([^\n，,。；;]{3,36}?)\s*(?:格式)?命名",
            text,
        )
    if m_file:
        file_tpl = _convert_cn_naming_expr(m_file.group(1), is_zip=False)

    # 如果通知明确提到“压缩包”或“以班级为单位上交/打包”，自动推荐平铺纯净包
    if zip_tpl or any(k in text for k in ("打包成压缩包", "以班级为单位", "压缩包发送")):
        layout = "flat"
        include_meta = False

    return {
        "export_zip_tpl": zip_tpl,
        "export_file_tpl": file_tpl,
        "export_layout": layout,
        "export_include_meta": include_meta,
    }


def _parse_notice_local(raw_text):
    """零依赖本地中文规则解析器：提取标题、标签、截止时间、操作提示、在线表格、提交要求与命名模板。"""
    cleaned = (raw_text or "").strip()
    title = _extract_title_from_text(cleaned)

    # 自动归类标签
    best_tag, best_score = "general", 0
    lower = cleaned.lower()
    for tag_key, keywords in _TAG_KEYWORDS:
        score = sum(1 for kw in keywords if kw.lower() in lower)
        if score > best_score:
            best_tag, best_score = tag_key, score

    # 提取截止时间
    deadline = _extract_deadline_from_text(cleaned)

    # 识别腾讯文档 / 金山文档 / 问卷星等在线表格填报
    ext_form = _extract_external_form_local(cleaned)

    # 判断是否需要在 ClassBoard 内提交文件/材料（避免把“去到梦空间/填共享表格/现场集合”误判为交文件）
    file_submit_triggers = (
        "提交", "上交", "上传", "交到", "交上来", "发给", "收集", "汇总",
        "上传至", "发我", "发至", "交一份", "附截图", "附照片", "发送至", "打包",
    )
    has_file_submit_verb = any(k in cleaned for k in file_submit_triggers)
    # “填写报名表”（非外部共享表格）才算站内提交
    has_offline_form_fill = ("填写报名表" in cleaned or "电子版报名表" in cleaned) and not ext_form["needs_external_form"]
    need_submit = has_file_submit_verb or has_offline_form_fill

    sub_types = []
    if any(k in lower for k in ("照片", "图片", "截图", "合影", "拍照", "jpg", "png", "jpeg", "webp")):
        sub_types.append("image")
    if any(k in lower for k in ("视频", "录像", "录屏", "演示视频", "vlog", "mp4", "mov")):
        sub_types.append("video")
    if any(
        k in lower
        for k in ("文档", "报告", "pdf", "word", "docx", "doc", "ppt", "excel", "报名表", "压缩包", "zip", "代码", "源码", "作业本", "作品")
    ):
        # 若只是“共享表格/金山文档/腾讯文档”且没要求上传电子版或交文件，不要误判为站内交 doc
        if not (ext_form["needs_external_form"] and not has_file_submit_verb):
            sub_types.append("doc")
    if any(k in lower for k in ("文字", "心得", "选题", "理由", "总结", "作品名称", "作品类型")):
        sub_types.append("text")

    export_rules = _extract_export_rules_from_text(cleaned)
    if export_rules["export_file_tpl"] or export_rules["export_zip_tpl"]:
        need_submit = True

    # 只有确实触发了提交意图、或明确提到具体文件类型（且非纯外链在线表格）时才开启站内提交
    if sub_types and (has_file_submit_verb or has_offline_form_fill or export_rules["export_file_tpl"]):
        need_submit = True
    elif ext_form["needs_external_form"] and not has_file_submit_verb:
        need_submit = False
    elif sub_types:
        need_submit = True
    elif need_submit:
        sub_types = ["text", "image", "doc"]

    # 保持标准顺序
    sub_types = [t for t in ALL_SUBMISSION_TYPES if t in sub_types]

    # 提取提交格式/命名要求
    hint = ""
    for seg in re.split(r"[。！？!?\n；;]", cleaned):
        s = _strip_notice_noise(seg)
        if any(k in s for k in ("命名", "格式", "要求", "PDF", "pdf", "学号", "电子版", "至少上交")) and 4 <= len(s) <= 120:
            hint = s
            break

    action_guide = _extract_action_guide_local(cleaned, deadline=deadline, external_form=ext_form)
    checklist = features.extract_checklist(cleaned)
    return {
        "ok": True,
        "engine": "local",
        "title": title,
        "content": cleaned,
        "tag": best_tag,
        "tag_label": tag_label(best_tag),
        "deadline": deadline,
        "action_guide": action_guide,
        "external_form_url": ext_form["external_form_url"],
        "external_form_title": ext_form["external_form_title"],
        "needs_external_form": ext_form["needs_external_form"],
        "form_fields": [],
        "require_submission": bool(need_submit),
        "submission_types": sub_types if need_submit else list(ALL_SUBMISSION_TYPES),
        "submission_hint": hint if need_submit else "",
        "export_zip_tpl": export_rules["export_zip_tpl"],
        "export_file_tpl": export_rules["export_file_tpl"],
        "export_layout": export_rules["export_layout"],
        "export_include_meta": export_rules["export_include_meta"],
        "checklist_preview": checklist,
    }


def _parse_notice_with_ai(raw_text):
    """DeepSeek / OpenAI 兼容大模型结构化提取，失败时自动降级到本地规则引擎。"""
    cfg = load_ai_config()
    api_key = cfg["api_key"]
    if not api_key:
        return None
    base_url = cfg["base_url"]
    model = cfg["model"]
    today_str = datetime.now().strftime("%Y-%m-%d %H:%M (%A)")
    prompt = (
        "你是中国大学班级通知结构化提取助手。当前时间是 " + today_str + "。\n"
        "请阅读下面的班级群通知，提炼出真正贴合学生现实需求的标题、截止时间、操作流程提示与填报/提交方式，只输出严格 JSON（不要输出 Markdown 代码块或任何多余说明）：\n"
        "{\n"
        '  "title": "8-26字简明中文标题：去掉@所有人/各位同学/客套话，概括核心主题与操作，绝不能半截截断书名号",\n'
        '  "tag": "homework(课程作业)|lab(实验报告)|contest(学科竞赛)|material(学工材料/报名表/登记表)|meeting(班会/讲座/集合/到梦空间/实践与志愿活动)|general(仅以上都不适用时)",\n'
        '  "deadline": "对本班同学最关键的截止或集合时间 YYYY-MM-DDTHH:MM，无则空串；规则：时间段(如7:00-12:30)取结束时间；多阶段同日流程(先报名再签到)取最后一步结束时间；若有明确的班级提交截止(如12月9日18:00前交报名表)优先于整个大赛跨月赛程；忽略签到码发送/通道开放等非截止时间",\n'
        '  "action_guide": "面向同学的2-5条清晰操作步骤，用\\n换行，每条以 1. 2. 3. 开头，写清先后流程、关键时间地点、填表/进群/签到/交材料步骤及重要避坑提醒(如名单外勿报、结束后考勤、扣信誉分等)",\n'
        '  "needs_external_form": true或false（原文是否要求填写腾讯文档/金山文档/WPS云文档/共享表格/在线表格/问卷星）,\n'
        '  "external_form_url": "原文里的在线表格/问卷链接，没有则空串",\n'
        '  "external_form_title": "在线表格或报名表名称，没有则空串",\n'
        '  "require_submission": true或false（只有需要同学在班级系统上传文件/图片/视频/文字作业或电子版报名表给班委收齐时才为true；若只是去到梦空间APP报名签到、现场集合、讲座参会或仅填外部在线表格，则为false）,\n'
        '  "submission_types": ["text","image","video","doc"]的子集,\n'
        '  "submission_hint": "给同学看的提交格式或命名要求(仅require_submission为true时填写，否则空串)",\n'
        '  "export_file_tpl": "若原文有单份文件命名规则，转为软编码模板(变量可用{班级}{学号}{姓名}{任务}{说明}{原文件名})，无则空串",\n'
        '  "export_zip_tpl": "若原文有压缩包命名规则，转为软编码模板(变量可用{班级}{任务}{人数}人{日期})，无则空串"\n'
        "}\n\n通知原文：\n"
        + raw_text[:3000]
    )
    body = json.dumps(
        {
            "model": model,
            "temperature": 0.1,
            "messages": [{"role": "user", "content": prompt}],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        base_url + "/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key,
            "User-Agent": "ClassBoard/2.1",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=18) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
        content = payload["choices"][0]["message"]["content"].strip()
        m = re.search(r"\{[\s\S]*\}", content)
        if not m:
            return None
        parsed = json.loads(m.group(0))
        local_fallback = _parse_notice_local(raw_text)

        title = _safe_trim_title((parsed.get("title") or "").strip(), 40)
        if not title:
            title = local_fallback["title"]
        tag = normalize_tag(parsed.get("tag"))
        raw_dl = (parsed.get("deadline") or "").strip()
        deadline = ""
        if raw_dl:
            try:
                deadline = _deadline_input_value(_normalize_deadline(raw_dl))
            except ValueError:
                deadline = local_fallback["deadline"]

        raw_guide = parsed.get("action_guide")
        if isinstance(raw_guide, list):
            action_guide = "\n".join(str(x).strip() for x in raw_guide if str(x).strip())
        else:
            action_guide = (raw_guide or "").strip()
        if not action_guide:
            action_guide = local_fallback["action_guide"]

        ext_url_raw = (parsed.get("external_form_url") or "").strip() or local_fallback["external_form_url"]
        ext_url, url_err = normalize_external_form_url(ext_url_raw)
        if url_err:
            ext_url = local_fallback["external_form_url"]
        needs_ext = bool(parsed.get("needs_external_form")) or bool(ext_url) or local_fallback["needs_external_form"]
        ext_title = (parsed.get("external_form_title") or "").strip()[:120] or local_fallback["external_form_title"]

        req_sub = bool(parsed.get("require_submission"))
        stypes = [t for t in (parsed.get("submission_types") or []) if t in SUBMISSION_TYPE_MAP]
        if req_sub and not stypes:
            stypes = list(ALL_SUBMISSION_TYPES)

        exp_file = local_fallback["export_file_tpl"] or (parsed.get("export_file_tpl") or "").strip()[:120]
        exp_zip = local_fallback["export_zip_tpl"] or (parsed.get("export_zip_tpl") or "").strip()[:120]
        if exp_file or exp_zip:
            req_sub = True

        return {
            "ok": True,
            "engine": "ai",
            "model": model,
            "title": title[:120],
            "content": raw_text.strip(),
            "tag": tag,
            "tag_label": tag_label(tag),
            "deadline": deadline,
            "action_guide": action_guide[:1500],
            "external_form_url": ext_url or "",
            "external_form_title": ext_title if needs_ext else "",
            "needs_external_form": needs_ext,
            "form_fields": [],
            "require_submission": req_sub,
            "submission_types": stypes if req_sub else list(ALL_SUBMISSION_TYPES),
            "submission_hint": (parsed.get("submission_hint") or "").strip()[:300] if req_sub else "",
            "export_zip_tpl": exp_zip,
            "export_file_tpl": exp_file,
            "export_layout": local_fallback["export_layout"],
            "export_include_meta": local_fallback["export_include_meta"],
            "checklist_preview": features.extract_checklist(raw_text),
        }
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 定向通知：目标名单读写 + 零依赖表格解析（xlsx/docx/csv/txt）+ AI 人员匹配
# ---------------------------------------------------------------------------

MAX_ROSTER_FILE_BYTES = 5 * 1024 * 1024


def load_class_members_brief(db, class_id):
    """查询本班成员精简列表，供发布/编辑通知页定向勾选与花名册匹配使用。"""
    rows = db.execute(
        """
        SELECT u.id, u.student_id, u.name, m.role
        FROM memberships m
        JOIN users u ON u.id = m.user_id
        WHERE m.class_id = ?
        ORDER BY u.student_id ASC, u.id ASC
        """,
        (class_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def parse_target_form(db, class_id, form):
    """解析发布/编辑表单中的通知范围与定向名单，严格校验成员属于当前班级。"""
    scope = (form.get("target_scope") or "all").strip()
    if scope != "selected":
        return "all", [], None

    raw_ids = form.getlist("target_user_ids")
    picked = []
    for raw_val in raw_ids:
        try:
            picked.append(int(raw_val))
        except (TypeError, ValueError):
            continue
    if not picked:
        return "selected", [], "定向通知请至少选择 1 位本班成员。"

    valid_ids = {
        row["user_id"]
        for row in db.execute(
            "SELECT user_id FROM memberships WHERE class_id = ?", (class_id,)
        ).fetchall()
    }
    clean_ids = []
    seen = set()
    for uid in picked:
        if uid in valid_ids and uid not in seen:
            seen.add(uid)
            clean_ids.append(uid)
    if not clean_ids:
        return "selected", [], "所选定向成员均不在当前班级中，请重新选择。"
    return "selected", clean_ids, None


def save_notice_targets(db, notice_id, target_scope, target_ids):
    """写入或清空某条通知的定向接收人列表。"""
    db.execute("DELETE FROM notice_targets WHERE notice_id = ?", (notice_id,))
    if target_scope == "selected" and target_ids:
        db.executemany(
            "INSERT OR IGNORE INTO notice_targets (notice_id, user_id) VALUES (?, ?)",
            [(notice_id, uid) for uid in target_ids],
        )


def load_notice_targets_map(db, notice_ids):
    """批量加载多条通知的定向名单，返回 {notice_id: [{user_id, student_id, name}]}。"""
    if not notice_ids:
        return {}
    placeholders = ",".join("?" for _ in notice_ids)
    rows = db.execute(
        """
        SELECT nt.notice_id, nt.user_id, u.student_id, u.name
        FROM notice_targets nt
        JOIN users u ON u.id = nt.user_id
        WHERE nt.notice_id IN ({})
        ORDER BY u.student_id ASC, u.id ASC
        """.format(placeholders),
        list(notice_ids),
    ).fetchall()
    out = {}
    for r in rows:
        out.setdefault(r["notice_id"], []).append(dict(r))
    return out


def can_user_access_notice(db, notice, user_id, role):
    """判断成员是否有权查看/操作某条通知（管理员恒允许；定向通知仅限名单内成员）。"""
    if role == "admin":
        return True
    nkeys = set(notice.keys()) if hasattr(notice, "keys") else set()
    scope = (notice["target_scope"] or "all") if "target_scope" in nkeys else "all"
    if scope != "selected":
        return True
    hit = db.execute(
        "SELECT 1 FROM notice_targets WHERE notice_id = ? AND user_id = ?",
        (notice["id"], user_id),
    ).fetchone()
    return hit is not None


def _xml_local_tag(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _clean_cell_text(val):
    s = (val or "").strip()
    # Excel 数值型学号（如 20260001.0）去掉尾部无意义 .0
    if re.match(r"^\d{5,20}\.0+$", s):
        s = s.split(".", 1)[0]
    return re.sub(r"\s+", " ", s)


def _parse_xlsx_bytes(raw_bytes):
    """零依赖解析 .xlsx 文件（ZIP + XML），返回二维字符串行列表。"""
    rows = []
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        names = set(zf.namelist())
        shared_strings = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root:
                if _xml_local_tag(si.tag) != "si":
                    continue
                parts = []
                for elem in si.iter():
                    if _xml_local_tag(elem.tag) == "t" and elem.text:
                        parts.append(elem.text)
                shared_strings.append("".join(parts))

        sheet_files = sorted(
            n for n in names if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)
        )
        for sf in sheet_files[:5]:
            root = ET.fromstring(zf.read(sf))
            for row_el in root.iter():
                if _xml_local_tag(row_el.tag) != "row":
                    continue
                row_vals = []
                for cell in row_el:
                    if _xml_local_tag(cell.tag) != "c":
                        continue
                    ctype = cell.attrib.get("t", "")
                    val = ""
                    if ctype == "s":
                        v_el = next((ch for ch in cell if _xml_local_tag(ch.tag) == "v"), None)
                        if v_el is not None and v_el.text is not None:
                            try:
                                idx = int(v_el.text.strip())
                                if 0 <= idx < len(shared_strings):
                                    val = shared_strings[idx]
                            except ValueError:
                                val = v_el.text
                    elif ctype == "inlineStr":
                        val = "".join(
                            el.text for el in cell.iter() if _xml_local_tag(el.tag) == "t" and el.text
                        )
                    else:
                        v_el = next((ch for ch in cell if _xml_local_tag(ch.tag) == "v"), None)
                        if v_el is not None and v_el.text is not None:
                            val = v_el.text
                    cleaned = _clean_cell_text(val)
                    if cleaned:
                        row_vals.append(cleaned)
                if row_vals:
                    rows.append(row_vals)
                if len(rows) >= 500:
                    break
            if len(rows) >= 500:
                break
    return rows


def _parse_docx_bytes(raw_bytes):
    """零依赖解析 .docx 文件中的表格行与段落文本。"""
    rows = []
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        if "word/document.xml" not in zf.namelist():
            return rows
        root = ET.fromstring(zf.read("word/document.xml"))
        # 先抽表格行
        in_table_ps = set()
        for tr in root.iter():
            if _xml_local_tag(tr.tag) != "tr":
                continue
            row_vals = []
            for tc in tr:
                if _xml_local_tag(tc.tag) != "tc":
                    continue
                for p in tc.iter():
                    if _xml_local_tag(p.tag) == "p":
                        in_table_ps.add(id(p))
                text = "".join(
                    el.text for el in tc.iter() if _xml_local_tag(el.tag) == "t" and el.text
                )
                cleaned = _clean_cell_text(text)
                if cleaned:
                    row_vals.append(cleaned)
            if row_vals:
                rows.append(row_vals)
            if len(rows) >= 500:
                break

        # 再补非表格段落
        if len(rows) < 500:
            for p in root.iter():
                if _xml_local_tag(p.tag) != "p" or id(p) in in_table_ps:
                    continue
                text = "".join(
                    el.text for el in p.iter() if _xml_local_tag(el.tag) == "t" and el.text
                )
                cleaned = _clean_cell_text(text)
                if cleaned:
                    rows.append([cleaned])
                if len(rows) >= 500:
                    break
    return rows


def _decode_text_bytes(raw_bytes):
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", "replace")


def _parse_csv_or_text_bytes(raw_bytes, ext):
    text = _decode_text_bytes(raw_bytes)
    rows = []
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        reader = csv.reader(io.StringIO(text), delimiter=delim)
        for r in reader:
            cleaned = [_clean_cell_text(c) for c in r if _clean_cell_text(c)]
            if cleaned:
                rows.append(cleaned)
            if len(rows) >= 500:
                break
    else:
        for line in text.splitlines():
            s = line.strip()
            if not s:
                continue
            parts = [_clean_cell_text(p) for p in re.split(r"[\t,，、;；]+", s) if _clean_cell_text(p)]
            if parts:
                rows.append(parts)
            if len(rows) >= 500:
                break
    return rows


def extract_roster_rows_from_storage(storage):
    """从上传的表格/文档文件中提取行数据，返回 (rows, filename, error)。"""
    if storage is None or not storage.filename:
        return [], "", None
    orig_name = safe_filename(storage.filename)
    ext = os.path.splitext(orig_name)[1].lower()
    if ext in (".xls", ".doc"):
        return (
            [],
            orig_name,
            "暂不支持旧版 {} 二进制格式，请在 Excel/WPS 中另存为 .xlsx/.docx/.csv，或直接复制表格内容粘贴到下方文本框。".format(
                ext
            ),
        )
    if ext not in (".xlsx", ".docx", ".csv", ".tsv", ".txt"):
        return [], orig_name, "名单文件仅支持 .xlsx / .docx / .csv / .tsv / .txt 格式。"

    raw_bytes = storage.read(MAX_ROSTER_FILE_BYTES + 1)
    if not raw_bytes:
        return [], orig_name, "上传的名单文件内容为空。"
    if len(raw_bytes) > MAX_ROSTER_FILE_BYTES:
        return [], orig_name, "名单文件不能超过 5 MB。"

    try:
        if ext == ".xlsx":
            rows = _parse_xlsx_bytes(raw_bytes)
        elif ext == ".docx":
            rows = _parse_docx_bytes(raw_bytes)
        else:
            rows = _parse_csv_or_text_bytes(raw_bytes, ext)
    except Exception:
        return [], orig_name, "无法解析「{}」，请确认文件未加密且格式正确，或直接复制表格内容粘贴识别。".format(orig_name)

    return rows, orig_name, None


def _match_roster_exact(members, rows=None, raw_text=""):
    """本地确定性精准匹配：优先学号精确命中，其次姓名精确命中，并汇总疑似未入班人名。"""
    rows = rows or []
    combined_lines = ["\t".join(r) for r in rows]
    if raw_text:
        combined_lines.extend(ln.strip() for ln in raw_text.splitlines() if ln.strip())
    full_text = "\n".join(combined_lines)
    full_lower = full_text.lower()

    matched_map = {}
    for m in members:
        sid = (m["student_id"] or "").strip()
        name = (m["name"] or "").strip()
        if sid and len(sid) >= 4 and sid.lower() in full_lower:
            matched_map[m["id"]] = {
                "id": m["id"],
                "student_id": sid,
                "name": name,
                "reason": "学号匹配",
            }
            continue
        if name and len(name) >= 2 and name in full_text:
            matched_map[m["id"]] = {
                "id": m["id"],
                "student_id": sid,
                "name": name,
                "reason": "姓名匹配",
            }

    # 提取名单中可能存在但本班未匹配到的中文姓名（帮助班委排查未入班/外班人员）
    member_names = {m["name"] for m in members}
    unmatched = []
    seen_un = set()
    skip_words = {
        "姓名", "学号", "班级", "专业", "学院", "序号", "备注", "状态", "通过", "入选", "名单",
        "联系人", "负责人", "电话", "手机", "性别", "年级", "队长", "队员", "指导", "老师",
        "计科", "软件", "计算机", "报名", "签到", "参加", "活动", "同意", "未通过", "不通过",
    }

    # 识别表头里“姓名”所在列（若存在）
    name_col = -1
    if rows:
        for cidx, cell in enumerate(rows[0]):
            if any(k in cell for k in ("姓名", "名字", "学生")):
                name_col = cidx
                break

    candidate_tokens = []
    if name_col >= 0:
        for r in rows[1:]:
            if name_col < len(r):
                candidate_tokens.append(r[name_col])
    else:
        for r in rows:
            candidate_tokens.extend(r)
        if raw_text:
            candidate_tokens.extend(re.split(r"[\s,，、;；:：\t]+", raw_text))

    for tok in candidate_tokens:
        t = tok.strip(" \"'“”()（）[]【】")
        if not re.match(r"^[\u4e00-\u9fa5]{2,4}$", t):
            continue
        if t in member_names or t in skip_words or t in seen_un:
            continue
        seen_un.add(t)
        unmatched.append(t)
        if len(unmatched) >= 15:
            break

    matched_list = [matched_map[m["id"]] for m in members if m["id"] in matched_map]
    return {
        "engine": "local",
        "matched_ids": [x["id"] for x in matched_list],
        "matched_members": matched_list,
        "unmatched_names": unmatched,
        "note": "按本班花名册学号与姓名精确匹配到 {} 人".format(len(matched_list)),
    }


def _match_roster_with_ai(class_name, members, rows=None, raw_text="", filter_hint=""):
    """调用 DeepSeek AI 结合表格表头、班级列与状态筛选条件精准识别本班目标成员。"""
    cfg = load_ai_config()
    if not cfg["api_key"]:
        return None
    if not members:
        return None

    roster_lines = ["{}\t{}".format(m["student_id"], m["name"]) for m in members]
    source_parts = []
    if rows:
        for r in rows[:150]:
            source_parts.append(" | ".join(r))
    if raw_text:
        source_parts.append(raw_text.strip()[:3000])
    source_blob = "\n".join(source_parts)[:6000]
    if not source_blob.strip():
        return None

    prompt = (
        "你是大学班级定向通知名单识别助手。请从下面的「原始名单/表格内容」中，精准找出应该接收本次通知的「本班成员」。\n"
        "当前班级：{cls}\n"
        "{hint_line}"
        "规则：\n"
        "1. 只能从下方「本班花名册」中挑选真实存在的成员，优先按学号比对，其次按姓名比对。\n"
        "2. 如果表格包含多班数据，只挑选属于本班（或学号命中本班）的同学；如果表格包含状态/审核/入选列（如“是否通过”“入选”“淘汰”“已取消”“退出”），只挑选符合通知条件/入选的同学，排除明确未通过或取消的人。\n"
        "3. 如果名单里提到了看似本班同学、但不在下方本班花名册中的人名，列入 unmatched_candidates（最多10个）。\n"
        "4. 只输出严格 JSON，不要输出 Markdown 或多余文字：\n"
        '{{"matched_student_ids":["学号1"],"matched_names":["姓名1"],"unmatched_candidates":["未入班姓名"],"note":"一句话说明筛选依据"}}\n\n'
        "【本班花名册（学号\\t姓名）】\n{roster}\n\n"
        "【原始名单 / 表格内容】\n{source}"
    ).format(
        cls=class_name,
        hint_line=("班委补充筛选要求：" + filter_hint.strip() + "\n") if filter_hint.strip() else "",
        roster="\n".join(roster_lines[:200]),
        source=source_blob,
    )

    body = json.dumps(
        {
            "model": cfg["model"],
            "temperature": 0.1,
            "messages": [{"role": "user", "content": prompt}],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        cfg["base_url"] + "/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + cfg["api_key"],
            "User-Agent": "ClassBoard/2.2",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
        content = payload["choices"][0]["message"]["content"].strip()
        m = re.search(r"\{[\s\S]*\}", content)
        if not m:
            return None
        parsed = json.loads(m.group(0))

        ai_sids = {str(x).strip().lower() for x in (parsed.get("matched_student_ids") or []) if str(x).strip()}
        ai_names = {str(x).strip() for x in (parsed.get("matched_names") or []) if str(x).strip()}

        # 严格按本班花名册白名单落地，绝不混入不存在的人员
        matched_list = []
        for mem in members:
            sid_low = (mem["student_id"] or "").strip().lower()
            name = (mem["name"] or "").strip()
            if sid_low and sid_low in ai_sids:
                matched_list.append(
                    {"id": mem["id"], "student_id": mem["student_id"], "name": name, "reason": "AI + 学号确认"}
                )
            elif name and name in ai_names:
                matched_list.append(
                    {"id": mem["id"], "student_id": mem["student_id"], "name": name, "reason": "AI + 姓名确认"}
                )

        member_names = {mem["name"] for mem in members}
        unmatched = [
            str(x).strip()
            for x in (parsed.get("unmatched_candidates") or [])
            if str(x).strip() and str(x).strip() not in member_names
        ][:15]
        note = (parsed.get("note") or "").strip()[:140] or "DeepSeek AI 已完成名单筛选"
        return {
            "engine": "ai",
            "matched_ids": [x["id"] for x in matched_list],
            "matched_members": matched_list,
            "unmatched_names": unmatched,
            "note": note,
        }
    except Exception:
        return None


def match_roster_to_class_members(
    db, class_id, class_name, rows=None, raw_text="", filter_hint="", use_ai=True
):
    """综合 DeepSeek AI 与本地花名册精确比对，返回匹配结果。"""
    members = load_class_members_brief(db, class_id)
    if not members:
        return {
            "engine": "local",
            "matched_ids": [],
            "matched_members": [],
            "unmatched_names": [],
            "note": "当前班级暂无成员。",
        }
    if use_ai:
        ai_res = _match_roster_with_ai(
            class_name, members, rows=rows, raw_text=raw_text, filter_hint=filter_hint
        )
        if ai_res is not None:
            return ai_res
    return _match_roster_exact(members, rows=rows, raw_text=raw_text)


@bp.route("/classes/<int:class_id>/api/match-targets", methods=["POST"])
def api_match_targets(class_id):
    """管理员上传表格（xlsx/docx/csv/txt）或粘贴名单，AI 识别并匹配本班定向接收人。"""
    if getattr(g, "user", None) is None:
        return jsonify(ok=False, error="请先登录"), 401
    klass = _require_class_admin(class_id)

    rows = []
    file_label = ""
    if request.content_type and "multipart/form-data" in request.content_type:
        raw_text = (request.form.get("raw_text") or "").strip()
        filter_hint = (request.form.get("filter_hint") or "").strip()[:120]
        storage = request.files.get("roster_file")
        if storage and storage.filename:
            rows, file_label, file_err = extract_roster_rows_from_storage(storage)
            if file_err:
                return jsonify(ok=False, error=file_err), 400
    else:
        payload = request.get_json(silent=True) or request.form
        raw_text = (payload.get("raw_text") or "").strip()
        filter_hint = (payload.get("filter_hint") or "").strip()[:120]

    if not rows and not raw_text:
        return jsonify(ok=False, error="请先上传名单表格（.xlsx/.docx/.csv/.txt）或粘贴名单文字。"), 400

    res = match_roster_to_class_members(
        get_db(),
        class_id,
        klass["name"],
        rows=rows,
        raw_text=raw_text,
        filter_hint=filter_hint,
        use_ai=True,
    )
    return jsonify(
        ok=True,
        engine=res["engine"],
        file_name=file_label,
        row_count=len(rows),
        matched_ids=res["matched_ids"],
        matched_members=res["matched_members"],
        unmatched_names=res["unmatched_names"],
        note=res["note"],
    )


@bp.route("/api/notices/parse", methods=["POST"])
def api_parse_notice():
    if getattr(g, "user", None) is None:
        return jsonify(ok=False, error="请先登录"), 401
    payload = request.get_json(silent=True) or request.form
    raw = (payload.get("raw") or "").strip()
    if not raw:
        return jsonify(ok=False, error="请先粘贴要识别的通知原文"), 400
    if len(raw) > 5000:
        raw = raw[:5000]

    result = _parse_notice_with_ai(raw)
    if result is None or not result.get("title"):
        result = _parse_notice_local(raw)

    # 检测原文是否提示“仅限名单内人员”，并顺手尝试从正文里匹配本班具体人员
    mentions_target = any(
        cue in raw
        for cue in ("名单上的同学", "名单内", "仅限以下", "以下同学", "定向通知", "指定同学", "名单如下")
    )
    result["mentions_target_list"] = mentions_target
    result["suggested_target_ids"] = []
    result["suggested_target_names"] = []

    raw_cid = payload.get("class_id")
    if raw_cid:
        try:
            cid = int(raw_cid)
        except (TypeError, ValueError):
            cid = None
        if cid:
            db = get_db()
            is_adm = db.execute(
                "SELECT 1 FROM memberships WHERE class_id = ? AND user_id = ? AND role = 'admin'",
                (cid, g.user["id"]),
            ).fetchone()
            if is_adm is not None:
                members = load_class_members_brief(db, cid)
                exact = _match_roster_exact(members, raw_text=raw)
                hits = exact["matched_members"]
                # 仅在命中 ≥2 人、或含学号匹配、或原文明确提到名单/定向时才自动推荐勾选，避免正文中偶现负责人单名误触发
                has_sid_hit = any(h["reason"] == "学号匹配" for h in hits)
                if hits and (len(hits) >= 2 or has_sid_hit or mentions_target):
                    result["suggested_target_ids"] = [h["id"] for h in hits]
                    result["suggested_target_names"] = [h["name"] for h in hits]

    return jsonify(result)


def register(app):
    app.register_blueprint(bp)
