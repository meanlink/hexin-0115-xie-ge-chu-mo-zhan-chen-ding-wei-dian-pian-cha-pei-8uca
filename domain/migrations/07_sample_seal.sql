-- 留样封存：晚到的封存记录登记后，原签单立即转为待复检。
CREATE TABLE sample_seals (
    seal TEXT PRIMARY KEY,
    measurement TEXT NOT NULL REFERENCES measurements(measurement),
    reason TEXT NOT NULL,
    sealed_revision INTEGER NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE measurements_new (
    measurement TEXT PRIMARY KEY,
    pad TEXT NOT NULL REFERENCES pads(pad),
    measured_width REAL NOT NULL,
    measured_depth REAL NOT NULL,
    press_force REAL NOT NULL CHECK(press_force>0),
    operator TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'calibrated' CHECK(status IN ('calibrated','discarded','sealed'))
);
INSERT INTO measurements_new
SELECT measurement, pad, measured_width, measured_depth, press_force, operator, version, status
FROM measurements;
DROP TABLE measurements;
ALTER TABLE measurements_new RENAME TO measurements;
CREATE INDEX IF NOT EXISTS idx_measurements_pad ON measurements(pad);
CREATE INDEX IF NOT EXISTS idx_measurements_candidate
    ON measurements(status, press_force, measured_width, measured_depth);
