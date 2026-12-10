-- 支撑查配与推荐的在线检索：同读数留样多达千份时仍走覆盖索引。
CREATE INDEX IF NOT EXISTS idx_measurements_pad ON measurements(pad);
CREATE INDEX IF NOT EXISTS idx_fit_trials_measurement ON fit_trials(measurement);
CREATE INDEX IF NOT EXISTS idx_fit_trials_relief ON fit_trials(relief);
CREATE INDEX IF NOT EXISTS idx_measurements_candidate
    ON measurements(status, press_force, measured_width, measured_depth);
