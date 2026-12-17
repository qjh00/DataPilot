-- DP-113：0013 DOWN——撤销回填（owner/visibility 归 NULL），users/audit 数据保留（05 §20.3）。

UPDATE datasets SET owner_user_id = NULL, visibility = NULL;
