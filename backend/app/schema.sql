PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    role TEXT NOT NULL CHECK(role IN ('patient','clinician','admin')),
    display_name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS residents (
    id TEXT PRIMARY KEY REFERENCES users(id),
    clinician_id TEXT NOT NULL REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS measurements (
    id INTEGER PRIMARY KEY,
    resident_id TEXT NOT NULL REFERENCES residents(id),
    entered_by TEXT NOT NULL REFERENCES users(id),
    measured_date TEXT NOT NULL,
    measured_time TEXT,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    kind TEXT NOT NULL CHECK(kind IN ('bp','glucose')),
    value REAL NOT NULL,
    diastolic REAL,
    unit TEXT NOT NULL,
    condition TEXT,
    confirmation_id TEXT NOT NULL UNIQUE,
    CHECK ((kind='bp' AND diastolic IS NOT NULL AND unit='mmHg')
        OR (kind='glucose' AND diastolic IS NULL AND unit='mmol/L' AND condition IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS history ON measurements(resident_id, measured_date);
CREATE TABLE IF NOT EXISTS slots (
    id TEXT PRIMARY KEY,
    clinician_id TEXT NOT NULL REFERENCES users(id),
    starts_at TEXT NOT NULL,
    UNIQUE(clinician_id, starts_at)
);
CREATE TABLE IF NOT EXISTS followups (
    id INTEGER PRIMARY KEY,
    resident_id TEXT NOT NULL REFERENCES residents(id),
    slot_id TEXT NOT NULL REFERENCES slots(id),
    status TEXT NOT NULL CHECK(status IN ('pending','confirmed','cancelled')),
    confirmation_id TEXT NOT NULL UNIQUE,
    shared_summary TEXT,
    reply TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS occupied ON followups(slot_id) WHERE status!='cancelled';
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY,
    resident_id TEXT NOT NULL REFERENCES residents(id),
    label TEXT NOT NULL,
    due_at TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS reminder_events (
    reminder_id INTEGER REFERENCES reminders(id),
    scheduled_at TEXT NOT NULL,
    PRIMARY KEY(reminder_id, scheduled_at)
);
