-- DP-014：加解释存储列到 runs 表。
-- MVP 只存一个 explanation_json（一对一），不建 artifact 表。

ALTER TABLE runs ADD COLUMN explanation_json TEXT;
