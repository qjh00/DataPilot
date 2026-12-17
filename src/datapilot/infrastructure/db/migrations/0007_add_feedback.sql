CREATE TABLE feedback (
    id          TEXT PRIMARY KEY,
    run_id      TEXT NOT NULL UNIQUE REFERENCES runs(id),
    rating      TEXT NOT NULL CHECK (rating IN ('useful', 'useless')),
    reason      TEXT CHECK (reason IN
        ('metric_error', 'data_error', 'irrelevant', 'other', 'unclassified')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX idx_feedback_run_id ON feedback(run_id);
