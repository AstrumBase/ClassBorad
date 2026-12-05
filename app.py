"""班级通知与待办看板 —— Flask + SQLite 初版。

本地运行:
    python3 db.py
    python3 app.py
默认地址: http://127.0.0.1:5000
"""

import os
import re
import secrets
import sqlite3
from datetime import datetime
from functools import wraps

from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

import features
import submissions

from db import DEFAULT_DB_PATH, close_db, get_db, init_db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.environ.get("CLASSBOARD_DB", DEFAULT_DB_PATH)
INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
STATUS_NAMES = {"todo": "待办", "doing": "进行中", "done": "已完成"}

# 静态资源版本号：部署后改动这个字符串即可让浏览器/Cloudflare 立刻取到新文件
ASSET_VERSION = "20261204q"


def _live_asset_version():
    """结合 CSS 文件修改时间生成动态版本号，避免未重启 Flask 时 Cloudflare/浏览器命中旧缓存。"""
    try:
        css_path = os.path.join(BASE_DIR, "static", "liquid-glass.css")
        return "%s_%d" % (ASSET_VERSION, int(os.path.getmtime(css_path)))
    except OSError:
        return ASSET_VERSION

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get(
        "CLASSBOARD_SECRET_KEY", "classboard-local-dev-key-change-me"
    ),
    DATABASE=DATABASE,
    MAX_CONTENT_LENGTH=100 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    TEMPLATES_AUTO_RELOAD=True,
    SEND_FILE_MAX_AGE_DEFAULT=0,
)
app.teardown_appcontext(close_db)

if not os.path.exists(DATABASE):
    init_db(DATABASE)

# 创新功能模块 & 班级管理 / 任务提交产物模块
features.register(app)
submissions.register(app)
with app.app_context():
    _boot_db = get_db()
    features.ensure_schema(_boot_db)
    submissions.ensure_schema(_boot_db)


@app.errorhandler(413)
def handle_file_too_large(_err):
    flash("上传文件总大小超过限制（单次最多 100 MB），请压缩或分批上传。", "error")
    return redirect(request.referrer or url_for("index"))


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------


def now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_datetime(value):
    """解析数据库里的 YYYY-MM-DD HH:MM[:SS] 时间。"""
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def normalize_deadline(raw_value):
    """把 datetime-local 的值规范成数据库格式；空值返回 None。"""
    value = (raw_value or "").strip()
    if not value:
        return None
    value = value.replace("T", " ")
    if len(value) == 16:
        value += ":00"
    parsed = parse_datetime(value)
    if parsed is None:
        raise ValueError("截止时间格式不正确")
    return parsed.strftime("%Y-%m-%d %H:%M:%S")


def format_due(value):
    parsed = parse_datetime(value)
    if parsed is None:
        return ""
    return parsed.strftime("%Y-%m-%d %H:%M")


def deadline_state(value):
    """返回 (样式类, 文案)，用于临近截止高亮。"""
    parsed = parse_datetime(value)
    if parsed is None:
        return "none", "无截止时间"
    seconds = (parsed - datetime.now()).total_seconds()
    if seconds < 0:
        return "overdue", "已逾期"
    if seconds <= 6 * 3600:
        return "soon", "6 小时内截止"
    if seconds <= 24 * 3600:
        return "soon", "24 小时内截止"
    if seconds <= 72 * 3600:
        return "upcoming", "3 天内截止"
    return "normal", "进行中"


def decorate_todo(row):
    item = dict(row)
    item["due_display"] = format_due(item.get("due_at"))
    item["due_state"], item["due_label"] = deadline_state(item.get("due_at"))
    item["status_name"] = STATUS_NAMES.get(item.get("status"), item.get("status"))
    return item


def make_invite_code():
    return "".join(secrets.choice(INVITE_ALPHABET) for _ in range(7))


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            flash("请先登录后再继续。", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


@app.before_request
def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT id, student_id, name, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if g.user is None:
            session.clear()


@app.context_processor
def inject_nav_classes():
    """侧边栏与全局提示用：当前用户加入的班级、未完成待办数、被驳回提交与班委待审核提交。"""
    user = getattr(g, "user", None)
    if user is None:
        return {
            "nav_classes": [],
            "nav_rejected_subs": [],
            "nav_rejected_by_class": {},
            "nav_pending_reviews": [],
            "nav_pending_review_total": 0,
            "nav_pending_by_class": {},
            "nav_personal_open": 0,
            "user_prefs": features.DEFAULT_WORKBENCH_PREFS,
        }
    db = get_db()
    rows = db.execute(
        """
        SELECT c.id, c.name, m.role,
               (SELECT COUNT(*)
                  FROM todos t
                  JOIN notices n ON n.id = t.notice_id
                 WHERE n.class_id = c.id AND t.user_id = ? AND t.status != 'done')
                   AS open_todos
        FROM classes c
        JOIN memberships m ON m.class_id = c.id
        WHERE m.user_id = ?
        ORDER BY c.created_at DESC, c.id DESC
        """,
        (user["id"], user["id"]),
    ).fetchall()
    rejected_rows = db.execute(
        """
        SELECT s.notice_id, s.review_note, s.reviewed_at,
               n.title, n.class_id, c.name AS class_name
        FROM submissions s
        JOIN notices n ON n.id = s.notice_id
        JOIN classes c ON c.id = n.class_id
        JOIN memberships m ON m.class_id = c.id AND m.user_id = s.user_id
        WHERE s.user_id = ? AND s.review_status = 'rejected'
        ORDER BY COALESCE(s.reviewed_at, s.updated_at) DESC
        """,
        (user["id"],),
    ).fetchall()
    nav_rejected_subs = [dict(r) for r in rejected_rows]
    by_class = {}
    for item in nav_rejected_subs:
        cid = item["class_id"]
        by_class[cid] = by_class.get(cid, 0) + 1

    pending_rows = db.execute(
        """
        SELECT n.id AS notice_id, n.title, n.class_id, n.deadline, c.name AS class_name,
               COUNT(s.id) AS pending_count,
               MAX(s.updated_at) AS latest_at
        FROM submissions s
        JOIN notices n ON n.id = s.notice_id
        JOIN classes c ON c.id = n.class_id
        JOIN memberships m ON m.class_id = c.id AND m.user_id = ? AND m.role = 'admin'
        WHERE s.review_status = 'pending' AND n.require_submission = 1
        GROUP BY n.id
        ORDER BY latest_at DESC
        """,
        (user["id"],),
    ).fetchall()
    nav_pending_reviews = [dict(r) for r in pending_rows]
    pending_by_class = {}
    pending_total = 0
    for item in nav_pending_reviews:
        cnt = item["pending_count"] or 0
        pending_total += cnt
        cid = item["class_id"]
        pending_by_class[cid] = pending_by_class.get(cid, 0) + cnt

    nav_personal_open = db.execute(
        "SELECT COUNT(*) FROM personal_todos WHERE user_id = ? AND status != 'done'",
        (user["id"],),
    ).fetchone()[0]

    return {
        "nav_classes": rows,
        "nav_rejected_subs": nav_rejected_subs,
        "nav_rejected_by_class": by_class,
        "nav_pending_reviews": nav_pending_reviews,
        "nav_pending_review_total": pending_total,
        "nav_pending_by_class": pending_by_class,
        "nav_personal_open": int(nav_personal_open or 0),
        "user_prefs": features.load_user_prefs(db, user["id"]),
    }


@app.context_processor
def inject_time_context():
    """页面通用时间信息：问候语、日期、星期、学期进度。"""
    now = datetime.now()
    hour = now.hour
    if 5 <= hour < 11:
        greeting = "早上好"
    elif 11 <= hour < 14:
        greeting = "中午好"
    elif 14 <= hour < 18:
        greeting = "下午好"
    elif 18 <= hour < 23:
        greeting = "晚上好"
    else:
        greeting = "夜深了"
    weekday_names = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    return {
        "greeting": greeting,
        "today_text": now.strftime("%Y 年 %m 月 %d 日"),
        "today_weekday": weekday_names[now.weekday()],
        "today_iso": now.strftime("%Y-%m-%d"),
        "now_hour": hour,
        "fallback_quote": features.FALLBACK_QUOTES[
            int(now.strftime("%Y%m%d")) % len(features.FALLBACK_QUOTES)
        ],
        "asset_version": _live_asset_version(),
    }


def require_membership(class_id):
    membership = get_db().execute(
        """
        SELECT c.id, c.name, c.semester, c.invite_code, c.admin_id, c.created_at,
               m.role, m.joined_at
        FROM classes c
        JOIN memberships m ON m.class_id = c.id
        WHERE c.id = ? AND m.user_id = ?
        """,
        (class_id, g.user["id"]),
    ).fetchone()
    if membership is None:
        abort(404)
    return membership


def create_todos_for_notice(db, notice_id, class_id, due_at, target_scope="all", target_ids=None):
    """给全班成员或定向名单成员生成待办。"""
    timestamp = now_text()
    if target_scope == "selected":
        if not target_ids:
            return
        db.executemany(
            """
            INSERT OR IGNORE INTO todos
                (notice_id, user_id, status, due_at, created_at, updated_at)
            VALUES (?, ?, 'todo', ?, ?, ?)
            """,
            [(notice_id, uid, due_at, timestamp, timestamp) for uid in target_ids],
        )
        return
    db.execute(
        """
        INSERT OR IGNORE INTO todos
            (notice_id, user_id, status, due_at, created_at, updated_at)
        SELECT ?, user_id, 'todo', ?, ?, ?
        FROM memberships
        WHERE class_id = ?
        """,
        (notice_id, due_at, timestamp, timestamp, class_id),
    )


# ---------------------------------------------------------------------------
# 账号
# ---------------------------------------------------------------------------


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for("index"))

    form = request.form
    if request.method == "POST":
        student_id = form.get("student_id", "").strip()
        name = form.get("name", "").strip()
        password = form.get("password", "")
        password_confirm = form.get("password_confirm", "")
        error = None

        if not re.match(r"^[A-Za-z0-9_-]{4,20}$", student_id):
            error = "学号需为 4-20 位字母、数字、下划线或短横线。"
        elif not (1 <= len(name) <= 30):
            error = "姓名不能为空，且不能超过 30 个字符。"
        elif len(password) < 6:
            error = "密码至少 6 位。"
        elif password != password_confirm:
            error = "两次输入的密码不一致。"

        if error is None:
            db = get_db()
            try:
                cursor = db.execute(
                    """
                    INSERT INTO users (student_id, name, password_hash, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (student_id, name, generate_password_hash(password), now_text()),
                )
                db.commit()
            except sqlite3.IntegrityError:
                db.rollback()
                error = "该学号已注册，请直接登录。"
            else:
                session.clear()
                session["user_id"] = cursor.lastrowid
                flash("注册成功，欢迎你，{}。".format(name), "success")
                return redirect(url_for("index"))

        flash(error, "error")

    return render_template("register.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("index"))

    form = request.form
    if request.method == "POST":
        student_id = form.get("student_id", "").strip()
        password = form.get("password", "")
        user = get_db().execute(
            "SELECT * FROM users WHERE student_id = ?", (student_id,)
        ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("学号或密码不正确。", "error")
        else:
            session.clear()
            session["user_id"] = user["id"]
            flash("已登录，{}。".format(user["name"]), "success")
            return redirect(url_for("index"))

    return render_template("login.html", form=form)


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    flash("已退出登录。", "info")
    return redirect(url_for("login"))


@app.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    """成员自助修改登录密码。"""
    if request.method == "POST":
        old_pw = request.form.get("old_password", "")
        new_pw = request.form.get("new_password", "")
        confirm_pw = request.form.get("confirm_password", "")
        db = get_db()
        row = db.execute(
            "SELECT password_hash FROM users WHERE id = ?", (g.user["id"],)
        ).fetchone()
        error = None
        if row is None or not check_password_hash(row["password_hash"], old_pw):
            error = "当前密码不正确。"
        elif len(new_pw) < 6:
            error = "新密码至少需要 6 位。"
        elif new_pw != confirm_pw:
            error = "两次输入的新密码不一致。"
        elif new_pw == old_pw:
            error = "新密码不能与当前密码相同。"

        if error is None:
            db.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new_pw), g.user["id"]),
            )
            db.commit()
            flash("密码已更新，下次登录请使用新密码。", "success")
            return redirect(url_for("index"))
        flash(error, "error")

    return render_template("password_change.html")


# ---------------------------------------------------------------------------
# 班级
# ---------------------------------------------------------------------------


@app.route("/")
@login_required
def index():
    db = get_db()
    classes = db.execute(
        """
        SELECT c.id, c.name, c.semester, c.invite_code, c.created_at, m.role,
               (SELECT COUNT(*) FROM memberships m2 WHERE m2.class_id = c.id)
                   AS member_count,
               (SELECT COUNT(*)
                  FROM todos t
                  JOIN notices n ON n.id = t.notice_id
                 WHERE n.class_id = c.id AND t.user_id = ? AND t.status != 'done')
                   AS open_todos
        FROM classes c
        JOIN memberships m ON m.class_id = c.id
        WHERE m.user_id = ?
        ORDER BY c.created_at DESC, c.id DESC
        """,
        (g.user["id"], g.user["id"]),
    ).fetchall()

    all_todos = db.execute(
        """
        SELECT t.id, t.status, t.due_at, n.id AS notice_id, n.title, n.deadline, n.tag,
               c.id AS class_id, c.name AS class_name
        FROM todos t
        JOIN notices n ON n.id = t.notice_id
        JOIN classes c ON c.id = n.class_id
        WHERE t.user_id = ?
        ORDER BY CASE WHEN t.due_at IS NULL THEN 1 ELSE 0 END, t.due_at ASC
        """,
        (g.user["id"],),
    ).fetchall()
    todos = []
    for row in all_todos:
        item = decorate_todo(row)
        item["tag"] = submissions.normalize_tag(item.get("tag"))
        item["tag_label"] = submissions.tag_label(item["tag"])
        todos.append(item)

    rejected_subs = db.execute(
        """
        SELECT s.notice_id, s.review_note, s.reviewed_at,
               n.title, n.class_id, c.name AS class_name
        FROM submissions s
        JOIN notices n ON n.id = s.notice_id
        JOIN classes c ON c.id = n.class_id
        WHERE s.user_id = ? AND s.review_status = 'rejected'
        ORDER BY s.reviewed_at DESC
        """,
        (g.user["id"],),
    ).fetchall()
    stats = {
        "classes": len(classes),
        "open": len([item for item in todos if item["status"] != "done"]),
        "done": len([item for item in todos if item["status"] == "done"]),
        "soon": len(
            [
                item
                for item in todos
                if item["status"] != "done"
                and item["due_state"] in ("soon", "overdue")
            ]
        ),
    }
    upcoming = [item for item in todos if item["status"] != "done"][:5]

    # ---- 创新功能：智能优先级 Top3 ----
    scored = []
    for item in todos:
        if item["status"] == "done":
            continue
        score, reason = features.priority_score(item)
        scored.append({"todo": item, "score": score, "reason": reason})
    scored.sort(key=lambda x: (-x["score"], x["todo"].get("due_at") or "9999"))
    top3 = scored[:3]

    # ---- 学习节奏连续天数（首页 KPI 卡片展示） ----
    rhythm = _build_rhythm_context(db, g.user["id"])

    # 专注累计
    focus_total = db.execute(
        "SELECT COALESCE(SUM(minutes), 0) FROM focus_sessions WHERE user_id = ?",
        (g.user["id"],),
    ).fetchone()[0]

    return render_template(
        "dashboard.html",
        classes=classes,
        stats=stats,
        upcoming=upcoming,
        top3=top3,
        streak=rhythm["streak"],
        focus_total=focus_total,
        rejected_subs=rejected_subs,
    )


def _build_rhythm_context(db, user_id):
    """计算近 12 周学习节奏与连续活跃天数，供概览与学习周报复用。"""
    from datetime import timedelta

    within_days = 7 * 53 + 14
    since = (datetime.now() - timedelta(days=within_days)).strftime("%Y-%m-%d %H:%M:%S")
    heat_rows = db.execute(
        """
        SELECT substr(updated_at, 1, 10) AS day, COUNT(*) AS cnt
        FROM todos
        WHERE user_id = ? AND status = 'done' AND updated_at >= ?
        GROUP BY day
        """,
        (user_id, since),
    ).fetchall()
    heat_counts = {row["day"]: row["cnt"] for row in heat_rows}
    today = datetime.now().date()
    start = today - timedelta(days=today.weekday() + 7 * 52)
    heat_days = []
    for offset in range(53 * 7):
        day = start + timedelta(days=offset)
        key = day.strftime("%Y-%m-%d")
        count = heat_counts.get(key, 0)
        level = 0
        if count >= 5:
            level = 4
        elif count >= 3:
            level = 3
        elif count >= 2:
            level = 2
        elif count >= 1:
            level = 1
        heat_days.append({"date": key, "count": count, "level": level})

    streak = 0
    cursor_day = today
    while True:
        key = cursor_day.strftime("%Y-%m-%d")
        if heat_counts.get(key, 0) > 0:
            streak += 1
            cursor_day -= timedelta(days=1)
        else:
            if streak == 0 and cursor_day == today:
                cursor_day -= timedelta(days=1)
                continue
            break

    return {
        "heat_days": heat_days,
        "today_iso": today.strftime("%Y-%m-%d"),
        "heat_total": sum(heat_counts.values()),
        "heat_active": len([v for v in heat_counts.values() if v > 0]),
        "streak": streak,
    }


@app.route("/personal")
@login_required
def personal_todos_page():
    """一级页面：个人私密待办（仅本人可见，独立于班级任务）。"""
    db = get_db()
    items = features.list_personal_todos(db, g.user["id"])
    return render_template("personal.html", personal_todos=items)


@app.route("/report")
@login_required
def weekly_report_page():
    """学习周报 + 学习节奏：把本周复盘与近 7 天/4 周/12 周趋势汇总在一页。"""
    db = get_db()
    report = features.weekly_report(db, g.user["id"])
    rhythm = _build_rhythm_context(db, g.user["id"])
    return render_template("report.html", report=report, **rhythm)


@app.route("/api/report/text")
@login_required
def weekly_report_text():
    """给「复制周报」按钮用：返回纯文本版本。"""
    db = get_db()
    report = features.weekly_report(db, g.user["id"])
    lines = [
        "学习周报 · %s ~ %s" % (report["monday"], report["sunday"]),
        "本周完成 %d 项（上周 %d 项），完成率 %d%%"
        % (report["this_week"]["done"], report["last_week"]["done"], report["this_week"]["rate"]),
        "专注 %d 分钟 · 连续 %d 天有完成记录" % (report["this_week"]["focus"], report["streak"]),
        "%s。%s" % (report["headline"], report["advice"]),
    ]
    for item in report["classes"]:
        lines.append("· %s：完成 %d / %d" % (item["name"], item["done"], item["total"]))
    return jsonify(ok=True, text="\n".join(lines), report=report)


@app.route("/classes/new", methods=["GET", "POST"])
@login_required
def create_class():
    form = request.form
    if request.method == "POST":
        name = form.get("name", "").strip()
        semester = form.get("semester", "").strip()
        if not (1 <= len(name) <= 60):
            flash("班级名称不能为空，且不能超过 60 个字符。", "error")
        elif not (1 <= len(semester) <= 30):
            flash("请填写学期，例如：2026 秋季。", "error")
        else:
            db = get_db()
            code = None
            for _attempt in range(30):
                candidate = make_invite_code()
                if not db.execute(
                    "SELECT 1 FROM classes WHERE invite_code = ?", (candidate,)
                ).fetchone():
                    code = candidate
                    break
            if code is None:
                flash("邀请码生成失败，请重试。", "error")
            else:
                try:
                    cursor = db.execute(
                        """
                        INSERT INTO classes
                            (name, semester, invite_code, admin_id, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (name, semester, code, g.user["id"], now_text()),
                    )
                    db.execute(
                        """
                        INSERT INTO memberships (user_id, class_id, role, joined_at)
                        VALUES (?, ?, 'admin', ?)
                        """,
                        (g.user["id"], cursor.lastrowid, now_text()),
                    )
                    db.commit()
                except sqlite3.IntegrityError:
                    db.rollback()
                    flash("班级创建失败，邀请码冲突，请重试。", "error")
                else:
                    flash(
                        "班级创建成功，邀请码为 {}，把它发给同学即可入班。".format(code),
                        "success",
                    )
                    return redirect(url_for("class_detail", class_id=cursor.lastrowid))

    return render_template("class_form.html", form=form)


@app.route("/classes/join", methods=["GET", "POST"])
@login_required
def join_class():
    form = request.form
    if request.method == "POST":
        invite_code = form.get("invite_code", "").strip().upper()
        student_id = form.get("student_id", "").strip()
        name = form.get("name", "").strip()
        error = None

        if not invite_code:
            error = "请输入班级邀请码。"
        elif student_id != g.user["student_id"]:
            error = "学号与当前登录账号不一致，请使用本人账号入班。"
        elif not (1 <= len(name) <= 30):
            error = "请填写姓名（30 个字符以内）。"

        if error is None:
            db = get_db()
            klass = db.execute(
                "SELECT * FROM classes WHERE UPPER(invite_code) = ?", (invite_code,)
            ).fetchone()
            if klass is None:
                error = "邀请码无效，请向班委确认。"
            else:
                existing = db.execute(
                    "SELECT 1 FROM memberships WHERE user_id = ? AND class_id = ?",
                    (g.user["id"], klass["id"]),
                ).fetchone()
                if existing is not None:
                    flash("你已在该班级中，无需重复加入。", "info")
                    return redirect(url_for("class_detail", class_id=klass["id"]))

                try:
                    db.execute(
                        """
                        INSERT INTO memberships (user_id, class_id, role, joined_at)
                        VALUES (?, ?, 'member', ?)
                        """,
                        (g.user["id"], klass["id"], now_text()),
                    )
                    if name != g.user["name"]:
                        db.execute(
                            "UPDATE users SET name = ? WHERE id = ?",
                            (name, g.user["id"]),
                        )
                    now_str = now_text()
                    db.execute(
                        """
                        INSERT OR IGNORE INTO todos
                            (notice_id, user_id, status, due_at, created_at, updated_at)
                        SELECT id, ?, 'todo', deadline, ?, ?
                        FROM notices
                        WHERE class_id = ? AND deadline IS NOT NULL
                          AND COALESCE(target_scope, 'all') != 'selected'
                        """,
                        (g.user["id"], now_str, now_str, klass["id"]),
                    )
                    db.commit()
                except sqlite3.IntegrityError:
                    db.rollback()
                    error = "加入失败，请刷新后重试。"
                else:
                    flash("已加入「{}」。".format(klass["name"]), "success")
                    return redirect(url_for("class_detail", class_id=klass["id"]))

        flash(error, "error")

    return render_template("join_class.html", form=form)


@app.route("/classes/<int:class_id>")
@login_required
def class_detail(class_id):
    klass = require_membership(class_id)
    db = get_db()
    is_admin = klass["role"] == "admin"
    if is_admin:
        notice_rows = db.execute(
            """
            SELECT n.id, n.title, n.content, n.deadline, n.created_at, n.tag,
                   n.require_submission, n.submission_types, n.submission_hint,
                   n.action_guide, n.external_form_url, n.external_form_title, n.form_fields,
                   n.target_scope,
                   u.name AS creator_name, t.status AS my_todo_status
            FROM notices n
            JOIN users u ON u.id = n.created_by
            LEFT JOIN todos t ON t.notice_id = n.id AND t.user_id = ?
            WHERE n.class_id = ?
            ORDER BY CASE WHEN n.deadline IS NULL THEN 1 ELSE 0 END,
                     n.deadline ASC, n.id DESC
            """,
            (g.user["id"], class_id),
        ).fetchall()
    else:
        notice_rows = db.execute(
            """
            SELECT n.id, n.title, n.content, n.deadline, n.created_at, n.tag,
                   n.require_submission, n.submission_types, n.submission_hint,
                   n.action_guide, n.external_form_url, n.external_form_title, n.form_fields,
                   n.target_scope,
                   u.name AS creator_name, t.status AS my_todo_status
            FROM notices n
            JOIN users u ON u.id = n.created_by
            LEFT JOIN todos t ON t.notice_id = n.id AND t.user_id = ?
            WHERE n.class_id = ?
              AND (
                  COALESCE(n.target_scope, 'all') != 'selected'
                  OR EXISTS (
                      SELECT 1 FROM notice_targets nt
                      WHERE nt.notice_id = n.id AND nt.user_id = ?
                  )
              )
            ORDER BY CASE WHEN n.deadline IS NULL THEN 1 ELSE 0 END,
                     n.deadline ASC, n.id DESC
            """,
            (g.user["id"], class_id, g.user["id"]),
        ).fetchall()
    notices = []
    for row in notice_rows:
        item = dict(row)
        item["deadline_display"] = format_due(item.get("deadline"))
        item["deadline_state"], item["deadline_label"] = deadline_state(
            item.get("deadline")
        )
        item["todo_status_name"] = STATUS_NAMES.get(item.get("my_todo_status"))

        # 班委视角：为带截止时间的通知统计全班完成进度与未完成名单
        if is_admin and item.get("deadline"):
            stats_row = db.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS done_cnt,
                    SUM(CASE WHEN status = 'doing' THEN 1 ELSE 0 END) AS doing_cnt,
                    SUM(CASE WHEN status = 'todo' THEN 1 ELSE 0 END) AS todo_cnt
                FROM todos
                WHERE notice_id = ?
                """,
                (item["id"],),
            ).fetchone()
            total = stats_row["total"] or 0
            done = stats_row["done_cnt"] or 0
            percent = int(round((done / total) * 100)) if total > 0 else 0
            item["completion_stats"] = {
                "total": total,
                "done": done,
                "doing": stats_row["doing_cnt"] or 0,
                "todo": stats_row["todo_cnt"] or 0,
                "percent": percent,
            }
            uncompleted = db.execute(
                """
                SELECT u.student_id, u.name, t.status
                FROM todos t
                JOIN users u ON u.id = t.user_id
                WHERE t.notice_id = ? AND t.status != 'done'
                ORDER BY u.student_id ASC
                """,
                (item["id"],),
            ).fetchall()
            item["uncompleted_members"] = [dict(m) for m in uncompleted]
            if item["uncompleted_members"]:
                if item.get("require_submission"):
                    target_url = url_for(
                        "class_admin.submit_notice",
                        class_id=class_id,
                        notice_id=item["id"],
                        _external=True,
                    )
                else:
                    target_url = url_for(
                        "class_detail",
                        class_id=class_id,
                        _external=True,
                    )
                item["reminder_text"] = submissions.build_todo_reminder_text(
                    klass,
                    item,
                    item["uncompleted_members"],
                    item["completion_stats"],
                    target_url,
                )

        notices.append(item)

    member_count = db.execute(
        "SELECT COUNT(*) FROM memberships WHERE class_id = ?", (class_id,)
    ).fetchone()[0]

    # 智能拆条清单 & 通知附件 & 产物提交与审核汇总 & 标签筛选
    notice_ids = [n["id"] for n in notices]
    checklists = features.load_checklist(db, notice_ids, g.user["id"])
    attachments_map = submissions.load_notice_attachments(db, notice_ids)
    targets_map = submissions.load_notice_targets_map(db, notice_ids)
    my_subs, sub_counts = submissions.load_notice_submission_summary(
        db, notice_ids, g.user["id"]
    )
    tag_counts = {}
    for item in notices:
        rows = checklists.get(item["id"], [])
        item["checklist"] = rows
        item["checklist_done"] = len([r for r in rows if r["done"]])
        item["attachments"] = attachments_map.get(item["id"], [])
        item["tag"] = submissions.normalize_tag(item.get("tag"))
        item["tag_label"] = submissions.tag_label(item["tag"])
        tag_counts[item["tag"]] = tag_counts.get(item["tag"], 0) + 1
        item["require_submission"] = bool(item.get("require_submission"))
        item["submission_type_labels"] = (
            submissions.type_labels(
                submissions.parse_allowed_types(item.get("submission_types"))
            )
            if item["require_submission"]
            else []
        )
        item["my_submission"] = my_subs.get(item["id"])
        sc = sub_counts.get(item["id"]) or {"total": 0, "approved": 0, "rejected": 0, "pending": 0}
        item["submitted_count"] = sc["total"]
        item["submission_stats"] = sc
        item["action_guide_steps"] = submissions.parse_action_guide_steps(
            item.get("action_guide")
        )
        ext_url = (item.get("external_form_url") or "").strip()
        ext_title = (item.get("external_form_title") or "").strip()
        item["has_external_form"] = bool(ext_url)
        item["external_form_platform"] = (
            submissions.detect_online_form_platform(ext_url, ext_title) if ext_url else ("", "")
        )
        item["form_fields"] = submissions.load_form_fields(item.get("form_fields"))
        item["has_inapp_form"] = bool(item["form_fields"])
        item["is_targeted"] = (item.get("target_scope") or "all") == "selected"
        tlist = targets_map.get(item["id"], []) if item["is_targeted"] else []
        item["target_members"] = tlist
        item["target_count"] = len(tlist)
        item["is_targeted_to_me"] = item["is_targeted"] and any(
            t["user_id"] == g.user["id"] for t in tlist
        )
        item["expected_count"] = item["target_count"] if item["is_targeted"] else member_count

    active_tag = (request.args.get("tag") or "all").strip()
    if active_tag in submissions.NOTICE_TAG_MAP:
        visible_notices = [n for n in notices if n["tag"] == active_tag]
    else:
        active_tag = "all"
        visible_notices = notices

    return render_template(
        "class_detail.html",
        klass=klass,
        notices=visible_notices,
        total_notices=len(notices),
        member_count=member_count,
        notice_tags=submissions.NOTICE_TAGS,
        tag_counts=tag_counts,
        active_tag=active_tag,
    )


# ---------------------------------------------------------------------------
# 通知与看板
# ---------------------------------------------------------------------------


@app.route("/classes/<int:class_id>/notices/new", methods=["GET", "POST"])
@login_required
def create_notice(class_id):
    klass = require_membership(class_id)
    if klass["role"] != "admin":
        abort(403)

    form = request.form
    db = get_db()
    class_members = submissions.load_class_members_brief(db, class_id)
    selected_target_ids = set()
    if request.method == "POST":
        title = form.get("title", "").strip()
        content = form.get("content", "").strip()
        raw_deadline = form.get("deadline", "").strip()
        tag = submissions.normalize_tag(form.get("tag"))
        require_sub, sub_types, sub_hint = submissions.parse_submission_form(form)
        exp_zip, exp_file, exp_layout, exp_meta = submissions.parse_export_form(form)
        action_guide, ext_url, ext_title, form_fields_json, gf_err = (
            submissions.parse_guide_and_form_config(form)
        )
        target_scope, target_ids, tgt_err = submissions.parse_target_form(db, class_id, form)
        selected_target_ids = set(target_ids)
        if form_fields_json and not require_sub:
            require_sub = 1
            sub_types = "text"
        validated_atts, att_err = submissions.validate_notice_attachments(
            request.files.getlist("attachments")
        )
        error = None
        deadline = None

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
                deadline = normalize_deadline(raw_deadline)
            except ValueError:
                error = "截止时间格式不正确，请重新选择。"

        if error is None:
            saved_paths = []
            try:
                cursor = db.execute(
                    """
                    INSERT INTO notices
                        (class_id, title, content, deadline, tag,
                         require_submission, submission_types, submission_hint,
                         export_zip_tpl, export_file_tpl, export_layout, export_include_meta,
                         action_guide, external_form_url, external_form_title, form_fields,
                         target_scope, created_by, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        class_id,
                        title,
                        content,
                        deadline,
                        tag,
                        require_sub,
                        sub_types,
                        sub_hint,
                        exp_zip,
                        exp_file,
                        exp_layout,
                        exp_meta,
                        action_guide,
                        ext_url,
                        ext_title,
                        form_fields_json,
                        target_scope,
                        g.user["id"],
                        now_text(),
                    ),
                )
                new_nid = cursor.lastrowid
                submissions.save_notice_targets(db, new_nid, target_scope, target_ids)
                saved_paths = submissions.save_notice_attachments(
                    db, class_id, new_nid, validated_atts
                )
                if deadline is not None:
                    create_todos_for_notice(
                        db, new_nid, class_id, deadline,
                        target_scope=target_scope, target_ids=target_ids,
                    )
                # 智能拆条：把正文里的「- 」「1. 」「①」清单行变成可勾选子任务
                item_count = features.save_checklist(db, new_nid, content)
                db.commit()
            except Exception:
                db.rollback()
                for p in saved_paths:
                    submissions._remove_file_quietly(p)
                error = "通知发布失败，请刷新后重试。"
            else:
                notes = ["通知已发布"]
                if target_scope == "selected":
                    notes.append("已定向发送给 {} 位成员".format(len(target_ids)))
                if deadline is not None:
                    notes.append(
                        "已为名单内成员生成待办" if target_scope == "selected" else "已为每位成员生成待办"
                    )
                if validated_atts:
                    notes.append("附带 {} 个通知附件".format(len(validated_atts)))
                if require_sub:
                    notes.append("已开启产物收集")
                if item_count:
                    notes.append("自动拆出 {} 条清单".format(item_count))
                flash("，".join(notes) + "。", "success")
                return redirect(
                    url_for("class_detail", class_id=class_id) + "#notices"
                )

        flash(error, "error")

    selected_types = (
        form.getlist("submission_types")
        if request.method == "POST"
        else list(submissions.ALL_SUBMISSION_TYPES)
    )
    selected_tag = submissions.normalize_tag(form.get("tag")) if request.method == "POST" else "homework"
    return render_template(
        "notice_new.html",
        klass=klass,
        form=form,
        notice_tags=submissions.NOTICE_TAGS,
        selected_tag=selected_tag,
        submission_type_options=submissions.SUBMISSION_TYPES,
        selected_types=selected_types,
        export_file_presets=submissions.EXPORT_FILE_PRESETS,
        export_zip_presets=submissions.EXPORT_ZIP_PRESETS,
        form_field_presets=submissions.FORM_FIELD_PRESETS,
        class_members=class_members,
        selected_target_ids=selected_target_ids,
        max_attachments=submissions.MAX_ATTACHMENTS_PER_NOTICE,
    )


@app.route("/classes/<int:class_id>/board")
@login_required
def board(class_id):
    klass = require_membership(class_id)
    db = get_db()
    rows = db.execute(
        """
        SELECT t.id, t.status, t.due_at, t.created_at, t.updated_at,
               n.id AS notice_id, n.title, n.content, n.deadline, n.tag,
               n.require_submission, n.submission_types,
               n.action_guide, n.external_form_url, n.external_form_title, n.form_fields,
               n.target_scope,
               u.name AS creator_name
        FROM todos t
        JOIN notices n ON n.id = t.notice_id
        JOIN users u ON u.id = n.created_by
        WHERE t.user_id = ? AND n.class_id = ?
        ORDER BY CASE WHEN t.due_at IS NULL THEN 1 ELSE 0 END,
                 t.due_at ASC, t.id DESC
        """,
        (g.user["id"], class_id),
    ).fetchall()
    todos = [decorate_todo(row) for row in rows]
    my_subs, _ = submissions.load_notice_submission_summary(
        db, [item["notice_id"] for item in todos], g.user["id"]
    )
    for item in todos:
        item["tag"] = submissions.normalize_tag(item.get("tag"))
        item["tag_label"] = submissions.tag_label(item["tag"])
        item["require_submission"] = bool(item.get("require_submission"))
        item["my_submission"] = my_subs.get(item["notice_id"])
        item["action_guide_steps"] = submissions.parse_action_guide_steps(
            item.get("action_guide")
        )
        ext_url = (item.get("external_form_url") or "").strip()
        ext_title = (item.get("external_form_title") or "").strip()
        item["has_external_form"] = bool(ext_url)
        item["external_form_platform"] = (
            submissions.detect_online_form_platform(ext_url, ext_title) if ext_url else ("", "")
        )
        item["form_fields"] = submissions.load_form_fields(item.get("form_fields"))
        item["has_inapp_form"] = bool(item["form_fields"])
        item["is_targeted"] = (item.get("target_scope") or "all") == "selected"
    columns = [
        ("todo", "待办", "todo"),
        ("doing", "进行中", "doing"),
        ("done", "已完成", "done"),
    ]
    grouped = {
        "todo": [item for item in todos if item["status"] == "todo"],
        "doing": [item for item in todos if item["status"] == "doing"],
        "done": [item for item in todos if item["status"] == "done"],
    }
    return render_template(
        "board.html",
        klass=klass,
        columns=columns,
        grouped=grouped,
        total=len(todos),
        notice_tags=submissions.NOTICE_TAGS,
    )


@app.route("/api/todos/<int:todo_id>/status", methods=["POST"])
@login_required
def update_todo_status(todo_id):
    db = get_db()
    todo = db.execute(
        "SELECT id, status FROM todos WHERE id = ? AND user_id = ?",
        (todo_id, g.user["id"]),
    ).fetchone()
    if todo is None:
        return jsonify(ok=False, error="待办不存在或不属于当前账号。"), 404

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        payload = request.form
    status = (payload.get("status") or "").strip()
    if status not in STATUS_NAMES:
        return jsonify(ok=False, error="状态值只能是 todo、doing 或 done。"), 400

    db.execute(
        "UPDATE todos SET status = ?, updated_at = ? WHERE id = ? AND user_id = ?",
        (status, now_text(), todo_id, g.user["id"]),
    )
    db.commit()
    return jsonify(ok=True, todo_id=todo_id, status=status, status_name=STATUS_NAMES[status])


def get_watch_files():
    """收集额外的模板和静态文件路径供 reloader 监听"""
    watch_dirs = ["templates", "static"]
    watch_files = [os.path.join(BASE_DIR, "schema.sql")]
    for d in watch_dirs:
        dir_path = os.path.join(BASE_DIR, d)
        if os.path.exists(dir_path):
            for root, _, files in os.walk(dir_path):
                for f in files:
                    watch_files.append(os.path.join(root, f))
    return watch_files


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    # 默认开启 debug 模式与热重载 (可通过 FLASK_DEBUG=0 关闭)
    is_debug = os.environ.get("FLASK_DEBUG", "1") not in ("0", "false", "False")
    app.run(
        host="127.0.0.1",
        port=port,
        debug=is_debug,
        use_reloader=is_debug,
        extra_files=get_watch_files() if is_debug else None,
    )
