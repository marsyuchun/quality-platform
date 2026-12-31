-- 仅适用于已部署上一版 Python 且 qd_department 尚无 parent_id 的库，执行一次。
-- 已有部门保留 ID、名称和用户授权。原来平级的部门统一挂在总部下，可再逐个调整。
-- SQLite 使用列内外键，MySQL 8 使用显式外键。
ALTER TABLE qd_department ADD COLUMN parent_id VARCHAR(36)
    /*! COMMENT '上级部门 ID，关联本表 id，总部为空' */ REFERENCES qd_department(id);
CREATE INDEX idx_department_parent ON qd_department(parent_id);
/*! ALTER TABLE qd_department
    ADD CONSTRAINT fk_department_parent FOREIGN KEY (parent_id) REFERENCES qd_department(id),
    COMMENT='组织部门树，用于用户部门授权与切换，授权不自动向下继承' */;

-- 原部门表为空时提供与新库相同的可编辑组织。已有数据的库不会混入示例部门。
INSERT INTO qd_department(id, name, name_key, parent_id, created_at)
SELECT seed.id, seed.name, seed.name, seed.parent_id, seed.position_id
FROM (
    SELECT 'hq' AS id, '总部' AS name, NULL AS parent_id, 1 AS position_id
    UNION ALL SELECT 'platform', '通用中台事业群', 'hq', 2
    UNION ALL SELECT 'industry', '行业应用事业群', 'hq', 3
    UNION ALL SELECT 'engineering', '研发效能部', 'platform', 4
) AS seed
JOIN (SELECT COUNT(*) AS total FROM qd_department) AS org ON org.total=0
ORDER BY seed.position_id;

-- 已有总部则直接沿用它的 ID。
INSERT INTO qd_department(id, name, name_key, parent_id, created_at)
SELECT 'hq', '总部', '总部', NULL, 1
FROM (SELECT COUNT(*) AS total FROM qd_department WHERE name_key='总部') AS roots
WHERE roots.total=0;

UPDATE qd_department SET parent_id=(
    SELECT id FROM (SELECT id FROM qd_department WHERE name_key='总部' LIMIT 1) AS root_dept
) WHERE name_key<>'总部' AND parent_id IS NULL;
