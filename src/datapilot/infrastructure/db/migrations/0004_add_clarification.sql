-- DP-013：给 runs 表加澄清相关字段
-- clarification_round: 该 run 触发的澄清轮次（0=未澄清，1/2=1/2 轮后仍在澄清，3+=超过 MAX_CLARIFICATION_ROUNDS）
-- clarification_json: ClarificationRequest 的 JSON 快照（给前端直接渲染）
ALTER TABLE runs ADD COLUMN clarification_round INTEGER NOT NULL DEFAULT 0 CHECK (clarification_round >= 0);
ALTER TABLE runs ADD COLUMN clarification_json TEXT;
