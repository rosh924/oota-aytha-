-- SQLite schema: the single source of truth. Qdrant and BM25 are derived from `documents`.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS campuses (
    id    TEXT PRIMARY KEY,
    name  TEXT NOT NULL,
    lat   REAL NOT NULL,
    lon   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS places (
    id                  INTEGER PRIMARY KEY,
    module              TEXT    NOT NULL DEFAULT 'food',
    dedup_key           TEXT    NOT NULL UNIQUE,      -- normalised name|area
    name                TEXT    NOT NULL,
    type                TEXT    NOT NULL CHECK (type IN ('restaurant','mess','tiffin','canteen','cafe')),
    area                TEXT    NOT NULL,
    address             TEXT    NOT NULL DEFAULT '',
    lat                 REAL,
    lon                 REAL,
    nearest_campus      TEXT REFERENCES campuses(id),
    distance_km         REAL,                         -- haversine to nearest_campus
    price_per_meal_min  REAL,
    price_per_meal_max  REAL,
    diet_tags           TEXT    NOT NULL DEFAULT '[]', -- JSON array of DietTag
    contact_whatsapp    TEXT,
    menu_photo_url      TEXT,
    synthetic           INTEGER NOT NULL DEFAULT 0,
    source              TEXT    NOT NULL DEFAULT 'manual',
    created_at          TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_places_type ON places(type);
CREATE INDEX IF NOT EXISTS idx_places_campus ON places(nearest_campus, distance_km);

CREATE TABLE IF NOT EXISTS opening_hours (
    id        INTEGER PRIMARY KEY,
    place_id  INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    weekday   INTEGER CHECK (weekday BETWEEN 0 AND 6),  -- NULL = every day
    opens     TEXT NOT NULL,                             -- HH:MM
    closes    TEXT NOT NULL,                             -- HH:MM, < opens => past midnight
    meal      TEXT NOT NULL DEFAULT 'all'
);
CREATE INDEX IF NOT EXISTS idx_hours_place ON opening_hours(place_id);

CREATE TABLE IF NOT EXISTS menu_items (
    id        INTEGER PRIMARY KEY,
    place_id  INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    name      TEXT NOT NULL,
    price     REAL NOT NULL,
    diet      TEXT NOT NULL,
    meal      TEXT NOT NULL DEFAULT 'all'
);
CREATE INDEX IF NOT EXISTS idx_menu_place ON menu_items(place_id);

CREATE TABLE IF NOT EXISTS meal_plans (
    id             INTEGER PRIMARY KEY,
    place_id       INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    name           TEXT NOT NULL,
    meals_per_day  INTEGER NOT NULL,
    monthly_price  REAL NOT NULL,
    diet           TEXT NOT NULL DEFAULT 'veg',
    notes          TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS documents (
    id           INTEGER PRIMARY KEY,
    cite_id      TEXT UNIQUE,                 -- R12 / T7 / M4, assigned after insert
    place_id     INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    doc_type     TEXT NOT NULL CHECK (doc_type IN ('review','tip','menu_text')),
    text         TEXT NOT NULL,
    rating       REAL,
    aspects      TEXT NOT NULL DEFAULT '[]',  -- JSON array of Aspect
    sentiment    TEXT,
    author_kind  TEXT NOT NULL DEFAULT 'student',
    synthetic    INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_docs_place ON documents(place_id);

CREATE TABLE IF NOT EXISTS user_profiles (
    user_id     TEXT PRIMARY KEY,
    json        TEXT NOT NULL DEFAULT '{}',
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sessions (
    id          TEXT PRIMARY KEY,
    user_id     TEXT REFERENCES user_profiles(user_id),
    trace_path  TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
