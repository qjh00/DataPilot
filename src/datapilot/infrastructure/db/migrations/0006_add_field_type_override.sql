-- DP-029 / FR-004：字段类型手动修正的元数据扩展。
-- effective_type  = 当前生效类型（未手动修正时 = inferred_type）；
-- inferred_type   = 最初推断类型，永不改写（审计口径）；
-- type_source     = 'inferred'（程序推断）/ 'manual'（手动修正）；
-- original_inferred_type / type_updated_at = 修正审计信息。
ALTER TABLE dataset_fields ADD COLUMN effective_type TEXT;
ALTER TABLE dataset_fields ADD COLUMN type_source TEXT NOT NULL DEFAULT 'inferred';
ALTER TABLE dataset_fields ADD COLUMN original_inferred_type TEXT;
ALTER TABLE dataset_fields ADD COLUMN type_updated_at TEXT;
UPDATE dataset_fields SET effective_type = inferred_type WHERE effective_type IS NULL;
UPDATE dataset_fields SET type_source = 'inferred' WHERE type_source IS NULL;
