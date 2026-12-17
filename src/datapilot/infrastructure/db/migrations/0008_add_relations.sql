CREATE TABLE dataset_relations (
    id               TEXT PRIMARY KEY,
    left_dataset_id  TEXT NOT NULL REFERENCES datasets(id),
    left_field_id    TEXT NOT NULL REFERENCES dataset_fields(id),
    right_dataset_id TEXT NOT NULL REFERENCES datasets(id),
    right_field_id   TEXT NOT NULL REFERENCES dataset_fields(id),
    join_type        TEXT NOT NULL CHECK (join_type IN ('LEFT', 'INNER')),
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    UNIQUE (left_field_id, right_field_id),
    CHECK (left_dataset_id <> right_dataset_id)
);

CREATE INDEX idx_dataset_relations_left ON dataset_relations(left_dataset_id);
CREATE INDEX idx_dataset_relations_right ON dataset_relations(right_dataset_id);

CREATE TABLE session_dataset_scope (
    session_id  TEXT NOT NULL REFERENCES analysis_sessions(id),
    dataset_id  TEXT NOT NULL REFERENCES datasets(id),
    role        TEXT NOT NULL CHECK (role IN ('primary', 'joined')),
    relation_id TEXT REFERENCES dataset_relations(id) ON DELETE SET NULL,
    PRIMARY KEY (session_id, dataset_id)
);

CREATE TABLE run_dataset_scope (
    run_id      TEXT NOT NULL REFERENCES runs(id),
    dataset_id  TEXT NOT NULL REFERENCES datasets(id),
    role        TEXT NOT NULL CHECK (role IN ('primary', 'joined')),
    relation_id TEXT REFERENCES dataset_relations(id) ON DELETE SET NULL,
    PRIMARY KEY (run_id, dataset_id)
);
