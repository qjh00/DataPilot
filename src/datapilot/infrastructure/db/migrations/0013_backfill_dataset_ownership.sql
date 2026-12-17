-- DP-113（V2.0 权限与协作，DEC-20261210-100）：存量归属/共享态回填（幂等）。
-- 口径：仅回填"两列都未标记"的存量行（owner_user_id IS NULL 且 visibility IS NULL），
-- 任意重复执行结果不变；应用层漏写 visibility 的新建行（owner 已设）不会被翻成共享（防泄露）。
-- 无管理员时只标共享态，归属留 NULL；由 backfill_legacy_ownership 在首个管理员建立后收敛（Q-C4）。
-- 存量默认团队共享（Q-S3），归属取 created_at 最早的管理员（确定性，同刻以 id 排序）。

UPDATE datasets SET visibility = 'team'
WHERE visibility IS NULL AND owner_user_id IS NULL;

UPDATE datasets SET owner_user_id = (
    SELECT id FROM users WHERE role = 'admin' ORDER BY created_at, id LIMIT 1
) WHERE owner_user_id IS NULL
  AND EXISTS (SELECT 1 FROM users WHERE role = 'admin');
