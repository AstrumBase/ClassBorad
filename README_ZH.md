<div align="center">

<img src="./static/logo.png" alt="ClassBoard Logo" width="76" height="76">

# ClassBoard · 高校班级智能事务协作与个人学习工作台

**AstrumBase** 开源项目 · 面向高校班级的轻量化通知流转、材料收集、规范打包与个人学习工作台。

[English](./README.md) · **简体中文**

![Python](https://img.shields.io/badge/Python-3.6%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-2.0.3-000000?logo=flask&logoColor=white)
![SQLite](https://img.shields.io/badge/Database-SQLite-003B57?logo=sqlite&logoColor=white)
![Frontend](https://img.shields.io/badge/Frontend-Vanilla%20HTML%2FCSS%2FJS-155EEF)
![Zero Build Step](https://img.shields.io/badge/Build%20Step-Zero-047857)

</div>

---

技术栈：**Python 3.6+ / Flask 2.0.3 / SQLite / Jinja2 / 原生 HTML+CSS+JS**（零多余第三方依赖，免前端编译，单台低配服务器即可部署，完整适配电脑端与手机端）。

## 核心特性

### 1. 班级事务全闭环
- **AI 群消息一键解析**：支持接入 DeepSeek / OpenAI 兼容接口（内置本地规则双兜底），直接粘贴 QQ / 微信群通知即可提取标题、标签、截止时段终点、2~5 步操作提示、外部在线表格链接与命名规则。
- **表格名单 AI 识别与定向通知**：纯 Python 标准库零依赖解析 `.xlsx` / `.docx` / `.csv` 名单表，AI 自动匹配本班成员并定向发布；非名单同学完全不可见，杜绝限名单活动误报。
- **空白模板下发 & 在线表格闭环**：支持随通知上传空白登记表供同学下载；兼容腾讯文档 / 金山文档外链一键确认填表，亦支持站内自定义表单与文档/图片/视频材料提交。
- **班委待审聚合、一键通过与全局驳回强提醒**：班委首页汇总待审核队列并支持「一键通过全部待审」；被驳回任务在学生端全站红条、首页置顶与看板卡片同步强提醒。
- **软编码规范 ZIP 打包 & 三语气一键催交**：支持 `{班级}`、`{学号}`、`{姓名}`、`{说明}`、`{人数}人` 与固定前缀（如 `2026150{姓名}`）自定义打包命名，支持平铺/分目录导出；一键生成温和提醒 / 临期加急 / 简洁名单三套群内催交文案。
- **班委密码重置 & 成员自助改密**：支持班委为忘密同学生成 8 位随机临时密码，以及账号内自助修改密码。

### 2. 清爽空间工作台与个人效率
- **iOS 27 液态玻璃跨端界面（60fps 移动端优化）**：桌面端采用顶部悬浮液态玻璃导航岛与宽屏画布，手机端配备 5 栏悬浮药丸底栏 Dock，浅色 / 深色 / 跟随系统三态平滑切换且满足 WCAG AA 对比度。
- **清爽四大一级栏目**：
  - **概览（`/`）**：聚焦「近期截止（含一键 25 分钟番茄专注）」与「我的班级」，支持「定制工作台」（4 套主题强调色、舒适/紧凑密度、模块排序与宽度跨端同步）。
  - **我的班级（`/classes/...`）**：通知流（含本页即时筛选）、三列拖拽式个人看板与班级管理。
  - **私密待办（`/personal`）**：仅本人可见的独立私人待办空间，支持「待办 → 进行中 → 已完成」一键循环切换与严格后端越权隔离。
  - **学习周报（`/report`）**：本周复盘、一键复制文字版/打印 PDF，并整合「学习节奏」（近 7 天柱状图、近 4 周人类日历、近 12 周趋势与可调每日目标圆环）。
- **轻量实时提醒**：页面可见时低频拉取脉冲状态，有新通知（严格遵守定向权限）、审核结果更新或班委新待审提交时自动弹出悬浮玻璃提醒条。

---

## 目录结构

```text
classboard/
├── app.py                  # Flask 主应用：账号、班级、通知、看板、私密待办与周报路由
├── submissions.py          # AI 解析、表格名单定向、附件模板、提交审核、软编码 ZIP 导出与催交文案
├── features.py             # 个人私密待办、工作台偏好、轻量实时脉冲、学习周报、搜索、天气与每日一言
├── db.py                   # SQLite 连接管理与初始化入口
├── schema.sql              # 完整业务表与索引定义
├── requirements.txt        # Python 依赖（兼容 Python 3.6 + Flask 2.0.3）
├── templates/              # Jinja2 页面模板
└── static/                 # 样式、液态玻璃视觉与交互脚本、品牌图标
```

---

## 快速启动

```bash
# 1. 安装依赖
python3 -m pip install -r requirements.txt

# 2. 初始化 SQLite 数据库（幂等，不会覆盖已有数据）
python3 db.py

# 3. 启动服务
python3 app.py
```

默认访问地址：`http://127.0.0.1:5000`

### 可选：配置大模型 AI 解析（DeepSeek / OpenAI 兼容接口）

未配置密钥时系统自动使用内置本地规则引擎，配置后自动启用 AI 增强解析与名单识别。支持以下任一方式：

1. **环境变量（推荐）**：
   ```bash
   export AI_API_KEY="your-api-key"
   export AI_BASE_URL="https://api.deepseek.com/v1"
   export AI_MODEL="deepseek-chat"
   ```
2. **本地配置文件**（已加入 `.gitignore`，不会被提交）：
   创建 `data/ai_config.json`：
   ```json
   {
     "AI_API_KEY": "your-api-key",
     "AI_BASE_URL": "https://api.deepseek.com/v1",
     "AI_MODEL": "deepseek-chat"
   }
   ```

### 常用环境变量

```bash
export CLASSBOARD_SECRET_KEY="replace-with-a-long-random-secret"
export CLASSBOARD_DB="/path/to/classboard.db"
export PORT=5000
```

---

<div align="center">
© 2026 · AstrumBase所属
</div>
