# -*- coding: utf-8 -*-
"""端到端：发布一条带清单的通知 -> 检查 notice_items -> 勾选 -> 检查进度。"""
import os
import sys
import json

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
os.environ["CLASSBOARD_DB"] = os.path.join(BASE, "data", "classboard.db")
os.environ["FLASK_DEBUG"] = "0"

import app as appmod

app = appmod.app
app.config["TESTING"] = True
client = app.test_client()
client.post("/login", data={"student_id": "20260001", "password": "demo1234"})

content = u"""本次作业包含三个部分，请逐项完成：
- 阅读教材第三章并做笔记
- 完成课后习题 3-1 到 3-8
1. 在课堂上演示一遍
2. 提交实验报告 PDF
"""

res = client.post(
    "/classes/1/notices/new",
    data={"title": u"清单拆条自测", "content": content, "deadline": ""},
    follow_redirects=True,
)
html = res.get_data(as_text=True)
print("create status:", res.status_code)
print("flash has 拆出:", u"拆出" in html)

with app.app_context():
    from db import get_db
    db = get_db()
    nid = db.execute(
        "SELECT id FROM notices WHERE title = ?", (u"清单拆条自测",)
    ).fetchone()
    print("notice id:", nid["id"] if nid else None)
    rows = db.execute(
        "SELECT id, title FROM notice_items WHERE notice_id = ? ORDER BY sort_order",
        (nid["id"],),
    ).fetchall()
    print("items:", len(rows))
    for r in rows:
        print("   -", r["id"], r["title"])

detail = client.open("/classes/1").get_data(as_text=True)
print("detail has item-list:", "item-list" in detail)
print("detail has data-item-id:", "data-item-id" in detail)

if rows:
    item_id = rows[0]["id"]
    r1 = client.post("/api/items/%d/toggle" % item_id, json={"done": True})
    print("toggle on:", r1.status_code, r1.get_json())
    r2 = client.post("/api/items/%d/toggle" % item_id, json={"done": False})
    print("toggle off:", r2.status_code, r2.get_json())

    detail2 = client.open("/classes/1").get_data(as_text=True)
    print("detail2 has 清单进度:", u"清单进度" in detail2)

# 清理测试数据
with app.app_context():
    from db import get_db
    db = get_db()
    db.execute("DELETE FROM item_done WHERE item_id IN "
               "(SELECT id FROM notice_items WHERE notice_id = ?)", (nid["id"],))
    db.execute("DELETE FROM notice_items WHERE notice_id = ?", (nid["id"],))
    db.execute("DELETE FROM todos WHERE notice_id = ?", (nid["id"],))
    db.execute("DELETE FROM notices WHERE id = ?", (nid["id"],))
    db.commit()
    print("cleaned up")

print("DONE")
