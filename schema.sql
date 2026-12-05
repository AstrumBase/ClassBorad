PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id    TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS classes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    semester    TEXT NOT NULL,
    invite_code TEXT NOT NULL UNIQUE,
    admin_id    INTEGER NOT NULL,
    created_at  TEXT NOT NULL,
    FOREIGN KEY (admin_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS memberships (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id   INTEGER NOT NULL,
    class_id  INTEGER NOT NULL,
    role      TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'member')),
    joined_at TEXT NOT NULL,
    UNIQUE (user_id, class_id),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (class_id) REFERENCES classes (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS notices (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    class_id            INTEGER NOT NULL,
    title               TEXT NOT NULL,
    content             TEXT NOT NULL,
    deadline            TEXT,
    tag                 TEXT NOT NULL DEFAULT 'general',
    require_submission  INTEGER NOT NULL DEFAULT 0,
    submission_types    TEXT NOT NULL DEFAULT '',
    submission_hint     TEXT NOT NULL DEFAULT '',
    export_zip_tpl      TEXT NOT NULL DEFAULT '',
    export_file_tpl     TEXT NOT NULL DEFAULT '',
    export_layout       TEXT NOT NULL DEFAULT 'folder',
    export_include_meta INTEGER NOT NULL DEFAULT 1,
    action_guide        TEXT NOT NULL DEFAULT '',
    external_form_url   TEXT NOT NULL DEFAULT '',
    external_form_title TEXT NOT NULL DEFAULT '',
    form_fields         TEXT NOT NULL DEFAULT '',
    target_scope        TEXT NOT NULL DEFAULT 'all',
    created_by          INTEGER NOT NULL,
    created_at          TEXT NOT NULL,
    FOREIGN KEY (class_id) REFERENCES classes (id) ON DELETE CASCADE,
    FOREIGN KEY (created_by) REFERENCES users (id) ON DELETE CASCADE
);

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

CREATE TABLE IF NOT EXISTS todos (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_id  INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    status     TEXT NOT NULL DEFAULT 'todo' CHECK (status IN ('todo', 'doing', 'done')),
    due_at     TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (notice_id, user_id),
    FOREIGN KEY (notice_id) REFERENCES notices (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS submissions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_id     INTEGER NOT NULL,
    user_id       INTEGER NOT NULL,
    content_text  TEXT NOT NULL DEFAULT '',
    form_answers  TEXT NOT NULL DEFAULT '',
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

CREATE INDEX IF NOT EXISTS idx_memberships_class ON memberships (class_id);
CREATE INDEX IF NOT EXISTS idx_notices_class_created ON notices (class_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_todos_user_status ON todos (user_id, status);
CREATE INDEX IF NOT EXISTS idx_todos_user_due ON todos (user_id, due_at);
CREATE INDEX IF NOT EXISTS idx_submissions_notice ON submissions (notice_id);
CREATE INDEX IF NOT EXISTS idx_submission_files_notice ON submission_files (notice_id, user_id);
CREATE INDEX IF NOT EXISTS idx_notice_attachments_notice ON notice_attachments (notice_id);
CREATE INDEX IF NOT EXISTS idx_notice_targets_user ON notice_targets (user_id, notice_id);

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
