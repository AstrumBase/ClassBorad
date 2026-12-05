<div align="center">

<img src="./static/logo.png" alt="ClassBoard Logo" width="76" height="76">

# ClassBoard

**Lightweight AI-assisted class notice board, submission hub & personal study workbench for university classes — built by AstrumBase.**

**English** · [简体中文](./README_ZH.md)

![Python](https://img.shields.io/badge/Python-3.6%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-2.0.3-000000?logo=flask&logoColor=white)
![SQLite](https://img.shields.io/badge/Database-SQLite-003B57?logo=sqlite&logoColor=white)
![Frontend](https://img.shields.io/badge/Frontend-Vanilla%20HTML%2FCSS%2FJS-155EEF)
![Zero Build Step](https://img.shields.io/badge/Build%20Step-Zero-047857)

</div>

---

## Overview

**ClassBoard** replaces chaotic university group chats (`QQ` / `WeChat`), broken form links, and tedious manual file renaming with a fast, browser-native web workspace.

Designed to run smoothly on low-spec student servers with **zero frontend build step** and **zero unnecessary third-party packages**, ClassBoard pairs a complete class-affairs workflow with a clean, customizable personal study hub across desktop and mobile browsers.

---

## Key Features

### 1. End-to-End Class Workflow
- **AI Group-Notice Parser**: Paste raw announcements from `QQ` / `WeChat` to automatically extract title, category tag, accurate deadline end-time, 2–5 actionable step-by-step guides, external form URLs, and naming rules via any OpenAI-compatible LLM API (e.g., DeepSeek) — with a deterministic local rule-engine fallback when offline.
- **Roster-Aware Targeted Notices**: Zero-dependency Python standard-library parser for `.xlsx`, `.docx`, and `.csv` rosters. Automatically matches eligible classmates via AI or manual selection so restricted-list activities are only visible to targeted members, preventing accidental sign-ups.
- **Templates, Online Forms & Submissions**: Attach downloadable blank form templates directly to notices; support external online spreadsheets (Tencent Docs, WPS KDocs, WJX) with 1-click completion confirmation, built-in custom forms (with CSV export), and document/image/video uploads.
- **Admin Review Queue & High-Visibility Rejection Alerts**: Aggregated pending-review alerts with **One-Click Approve All** for class admins; global crimson banners, dashboard highlights, and Kanban badges for students whenever a submission is rejected and needs revision.
- **Soft-Coded ZIP Packaging & Group Reminder Generator**: Auto-rename and export all submissions into ready-to-submit ZIP archives using customizable variables (`{班级}`, `{学号}`, `{姓名}`, `{说明}`, `{人数}人`, or fixed prefixes like `2026150{姓名}`) in flat or per-student folder layouts; generate ready-to-paste group chat reminder messages in three tones (gentle / urgent / compact).
- **Account Management**: Admin temporary password reset (8-character unambiguous random passwords) and self-service password change.

### 2. Spatial Liquid Glass UI & Personal Productivity
- **Cross-Device iOS 27 Liquid Glass Interface (60fps Mobile-Optimized)**: Floating top glass navigation bar on desktop, 5-tab floating pill dock on mobile, Light / Dark / System theme switching, and WCAG AA verified contrast across all themes and accent colors.
- **Clean Four-Section Navigation**:
  - **Overview (`/`)**: Focused on **Upcoming Deadlines** (with 1-click 25-minute Pomodoro timer) and **My Classes**, plus a **Workbench Customizer** (4 accent presets, Comfortable / Compact density, and cross-device synced layout controls).
  - **My Classes (`/classes/...`)**: Notice feed with live in-page filtering, drag-and-drop 3-column personal Kanban board, and class administration.
  - **Private Todos (`/personal`)**: Strictly private personal task list invisible to classmates and admins, featuring priority tags and 1-click status cycling (`Todo → Doing → Done`).
  - **Weekly Report (`/report`)**: Weekly completion analytics, text copy / PDF print export, and an interactive **Learning Rhythm** card (7-day bars, 4-week human calendar, 12-week trend, and adjustable daily goal ring).
- **Lightweight Real-Time Alerts**: Visibility-aware background pulse notifies users with non-blocking floating glass pills when new visible notices arrive, submissions are reviewed, or admins receive new files to review.

---

## Project Structure

```text
classboard/
├── app.py                  # Main Flask app: auth, classes, notices, Kanban, private todos & weekly report
├── submissions.py          # AI notice parser, roster matcher, attachments, review queue, ZIP exporter & reminders
├── features.py             # Private todos API, workbench prefs, live pulse, weekly report, search, weather & quotes
├── db.py                   # SQLite connection helper and idempotent DB initializer
├── schema.sql              # Complete SQLite schema and indexes
├── requirements.txt        # Python dependencies (Python 3.6 + Flask 2.0.3 compatible)
├── templates/              # Jinja2 HTML templates
└── static/                 # Stylesheets, Liquid Glass visual/interaction engine, and brand assets
```

---

## Quick Start

```bash
# 1. Install dependencies
python3 -m pip install -r requirements.txt

# 2. Initialize the SQLite database (idempotent — safe on existing databases)
python3 db.py

# 3. Start the server
python3 app.py
```

Open **`http://127.0.0.1:5000`** in your browser.

### Optional: Enable AI Parsing & Roster Matching

Without an API key, ClassBoard automatically uses its built-in local rule engine. To enable LLM-powered parsing (DeepSeek or any OpenAI-compatible endpoint), configure either:

1. **Environment variables (recommended)**:
   ```bash
   export AI_API_KEY="your-api-key"
   export AI_BASE_URL="https://api.deepseek.com/v1"
   export AI_MODEL="deepseek-chat"
   ```
2. **Local config file** (git-ignored at `data/ai_config.json`):
   ```json
   {
     "AI_API_KEY": "your-api-key",
     "AI_BASE_URL": "https://api.deepseek.com/v1",
     "AI_MODEL": "deepseek-chat"
   }
   ```

### Optional Server Environment Variables

```bash
export CLASSBOARD_SECRET_KEY="replace-with-a-long-random-secret"
export CLASSBOARD_DB="/absolute/path/to/classboard.db"
export PORT=5000
```

---

<div align="center">
© 2026 · AstrumBase
</div>
