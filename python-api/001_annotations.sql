CREATE TABLE IF NOT EXISTS run_annotations (
 owner INTEGER NOT NULL, run TEXT NOT NULL, project TEXT NOT NULL, note TEXT NOT NULL,
 PRIMARY KEY(owner,run)
);
CREATE INDEX IF NOT EXISTS by_project ON run_annotations(owner,project);
CREATE TABLE IF NOT EXISTS review_rooms (
 run TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, expires REAL NOT NULL,
 snapshot TEXT NOT NULL, comments TEXT NOT NULL
);
