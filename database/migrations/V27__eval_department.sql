-- V27 · 智能体及评测资产直接归属部门，移除旧评测项目及成员。
-- 仅用于已停写并核对备份的完整 V26。MySQL 8 同连接顺序执行，遇错停止，禁止重放。
CREATE TEMPORARY TABLE qd_v27_check (
    ready TINYINT NOT NULL,
    CONSTRAINT require_v26_before_v27 CHECK (ready = 1)
);
INSERT INTO qd_v27_check
SELECT EXISTS (SELECT 1 FROM qd_setting WHERE setting_key='schema-version' AND setting_value='26')
   AND COUNT(DISTINCT table_name)=51 AND COUNT(*)=480
   AND SUM(data_type='datetime' AND datetime_precision=0)=76 AND SUM(data_type='json')=15
   AND SUM(table_name IN ('qd_eval_member','qd_eval_project'))=19
   AND SUM(table_name='qd_department' AND column_name='id' AND column_type='varchar(36)'
           AND collation_name=@@collation_database)=1
   AND SUM(table_name IN ('qd_eval_agent','qd_eval_revision','qd_eval_action')
           AND column_name='business_line_id' AND is_nullable='NO')=3
   AND SUM(table_name IN ('qd_eval_agent','qd_eval_revision','qd_eval_action')
           AND column_name='project_id' AND is_nullable='YES')=3
   AND SUM(LEFT(table_name,8)='qd_eval_' AND column_name='department_id')=0
FROM information_schema.columns
WHERE table_schema=DATABASE() AND LEFT(table_name,3)='qd_';

-- 非预期的外部引用必须在改动前发现。
INSERT INTO qd_v27_check
SELECT COUNT(*)=10
   AND SUM(referenced_table_name='qd_eval_project' AND column_name='project_id'
           AND table_name IN ('qd_eval_agent','qd_eval_revision','qd_eval_action','qd_eval_member'))=4
   AND SUM(referenced_table_name='qd_business_line' AND column_name='business_line_id'
           AND table_name IN ('qd_eval_agent','qd_eval_revision','qd_eval_action','qd_eval_project'))=4
   AND SUM(referenced_table_name='qd_eval_project' AND constraint_name IN
           ('qd_eval_agent_ibfk_1','qd_eval_revision_ibfk_1','qd_eval_action_ibfk_1'))=3
   AND SUM(referenced_table_name='qd_business_line' AND constraint_name IN
           ('fk_eval_agent_line','fk_eval_revision_line','fk_eval_action_line'))=3
FROM information_schema.key_column_usage
WHERE referenced_table_schema=DATABASE()
  AND (referenced_table_name IN ('qd_eval_project','qd_eval_member')
       OR (referenced_table_name='qd_business_line' AND LEFT(table_name,8)='qd_eval_')
       OR (table_schema=DATABASE() AND table_name='qd_eval_project'
           AND referenced_table_name IN ('qd_project','qd_user')));

-- 仅批准清理一个未关联门户项目的旧档案及空成员表。检查跨线引用和合并冲突。
INSERT INTO qd_v27_check
SELECT NOT EXISTS (SELECT 1 FROM qd_eval_member)
   AND (SELECT COUNT(*) FROM qd_eval_project)<=1
   AND NOT EXISTS (SELECT 1 FROM qd_eval_project WHERE source_project_id IS NOT NULL)
   AND NOT EXISTS (
       SELECT 1 FROM (
           SELECT project_id,business_line_id FROM qd_eval_agent
           UNION ALL SELECT project_id,business_line_id FROM qd_eval_revision
           UNION ALL SELECT project_id,business_line_id FROM qd_eval_action
       ) x LEFT JOIN qd_business_line l ON l.id=x.business_line_id
       LEFT JOIN qd_department d ON d.id=l.department_id
       LEFT JOIN qd_eval_project p ON p.id=x.project_id
       WHERE d.id IS NULL OR (x.project_id IS NOT NULL AND (p.id IS NULL OR p.business_line_id<>l.id)))
   AND NOT EXISTS (
       SELECT 1 FROM qd_eval_revision r LEFT JOIN qd_eval_agent a ON a.id=r.agent_id
       WHERE (r.agent_id IS NOT NULL AND (a.id IS NULL OR a.business_line_id<>r.business_line_id))
          OR (r.agent_id IS NULL AND r.kind NOT IN ('rule','scorecard'))
          OR (r.agent_id IS NOT NULL AND r.kind IN ('rule','scorecard')))
   AND NOT EXISTS (
       SELECT 1 FROM qd_eval_action x LEFT JOIN qd_eval_agent a ON a.id=x.agent_id
       WHERE x.agent_id IS NOT NULL AND (a.id IS NULL OR a.business_line_id<>x.business_line_id))
   AND NOT EXISTS (
       SELECT 1 FROM qd_eval_link k JOIN qd_eval_revision r ON r.id=k.from_revision_id
       JOIN qd_eval_revision v ON v.id=k.to_revision_id
       WHERE r.business_line_id<>v.business_line_id OR (v.agent_id IS NOT NULL
           AND (r.agent_id IS NULL OR r.agent_id<>v.agent_id)))
   AND NOT EXISTS (
       SELECT 1 FROM qd_eval_agent a JOIN qd_business_line l ON l.id=a.business_line_id
       GROUP BY l.department_id,a.agent_key HAVING COUNT(*)>1)
   AND NOT EXISTS (
       SELECT 1 FROM qd_eval_revision r JOIN qd_business_line l ON l.id=r.business_line_id
       GROUP BY l.department_id,r.kind,r.asset_key,r.version_no HAVING COUNT(*)>1)
   AND NOT EXISTS (
       SELECT 1 FROM qd_eval_revision r JOIN qd_business_line l ON l.id=r.business_line_id
       WHERE r.agent_id IS NULL GROUP BY l.department_id HAVING COUNT(DISTINCT r.business_line_id)>1);

UPDATE qd_setting SET setting_value='26-to-27' WHERE setting_key='schema-version' AND setting_value='26';

ALTER TABLE qd_eval_agent ADD COLUMN department_id VARCHAR(36) COMMENT '所属部门 ID';
ALTER TABLE qd_eval_revision ADD COLUMN department_id VARCHAR(36) COMMENT '所属部门 ID';
ALTER TABLE qd_eval_action ADD COLUMN department_id VARCHAR(36) COMMENT '所属部门 ID';

-- 按各行自己的原始归属回填，涵盖无智能体的历史操作。
UPDATE qd_eval_agent SET department_id=(
    SELECT l.department_id FROM qd_business_line l WHERE l.id=qd_eval_agent.business_line_id);
UPDATE qd_eval_revision SET department_id=(
    SELECT l.department_id FROM qd_business_line l WHERE l.id=qd_eval_revision.business_line_id);
UPDATE qd_eval_action SET department_id=(
    SELECT l.department_id FROM qd_business_line l WHERE l.id=qd_eval_action.business_line_id);

INSERT INTO qd_v27_check
SELECT NOT EXISTS (
    SELECT 1 FROM (
        SELECT business_line_id,department_id FROM qd_eval_agent
        UNION ALL SELECT business_line_id,department_id FROM qd_eval_revision
        UNION ALL SELECT business_line_id,department_id FROM qd_eval_action
    ) x LEFT JOIN qd_business_line l ON l.id=x.business_line_id
    WHERE x.department_id IS NULL OR l.id IS NULL OR x.department_id<>l.department_id);

ALTER TABLE qd_eval_agent
    MODIFY COLUMN agent_key VARCHAR(80) NOT NULL COMMENT '部门内智能体标识',
    MODIFY COLUMN department_id VARCHAR(36) NOT NULL COMMENT '所属部门 ID',
    ADD CONSTRAINT uk_eval_agent_department UNIQUE (department_id, agent_key),
    ADD CONSTRAINT fk_eval_agent_department FOREIGN KEY (department_id) REFERENCES qd_department(id);
ALTER TABLE qd_eval_revision
    MODIFY COLUMN department_id VARCHAR(36) NOT NULL COMMENT '所属部门 ID',
    ADD CONSTRAINT uk_eval_revision_department UNIQUE (department_id, kind, asset_key, version_no),
    ADD INDEX idx_eval_revision_department (department_id, source_group, usage_code),
    ADD CONSTRAINT fk_eval_revision_department FOREIGN KEY (department_id) REFERENCES qd_department(id);
ALTER TABLE qd_eval_action
    MODIFY COLUMN department_id VARCHAR(36) NOT NULL COMMENT '所属部门 ID',
    ADD INDEX idx_eval_action_department (department_id, action, created_at),
    ADD CONSTRAINT fk_eval_action_department FOREIGN KEY (department_id) REFERENCES qd_department(id);

-- 完成校验和新约束后解除旧关系。保留自动化使用的业务线和全部评测操作。
ALTER TABLE qd_eval_agent
    DROP FOREIGN KEY qd_eval_agent_ibfk_1, DROP FOREIGN KEY fk_eval_agent_line;
ALTER TABLE qd_eval_revision
    DROP FOREIGN KEY qd_eval_revision_ibfk_1, DROP FOREIGN KEY fk_eval_revision_line;
ALTER TABLE qd_eval_action
    DROP FOREIGN KEY qd_eval_action_ibfk_1, DROP FOREIGN KEY fk_eval_action_line;
ALTER TABLE qd_eval_agent
    DROP INDEX project_id, DROP INDEX uk_eval_agent_line,
    DROP COLUMN project_id, DROP COLUMN business_line_id;
ALTER TABLE qd_eval_revision
    DROP INDEX project_id, DROP INDEX uk_eval_revision_line,
    DROP INDEX idx_eval_revision_project, DROP INDEX idx_eval_revision_line,
    DROP COLUMN project_id, DROP COLUMN business_line_id;
ALTER TABLE qd_eval_action
    DROP INDEX idx_eval_action_project, DROP INDEX idx_eval_action_line,
    DROP COLUMN project_id, DROP COLUMN business_line_id;
DROP TABLE qd_eval_member;
DROP TABLE qd_eval_project;

INSERT INTO qd_v27_check
SELECT COUNT(DISTINCT table_name)=49 AND COUNT(*)=458
   AND SUM(data_type='datetime' AND datetime_precision=0)=73 AND SUM(data_type='json')=13
   AND SUM(LEFT(table_name,8)='qd_eval_' AND column_name IN ('project_id','business_line_id'))=0
   AND SUM(LEFT(table_name,8)='qd_eval_' AND column_name='department_id' AND is_nullable='NO')=3
   AND (SELECT COUNT(*) FROM information_schema.key_column_usage WHERE table_schema=DATABASE()
        AND referenced_table_name='qd_business_line')=5
   AND (SELECT COUNT(*) FROM information_schema.key_column_usage WHERE table_schema=DATABASE()
        AND LEFT(table_name,8)='qd_eval_' AND referenced_table_name='qd_department')=3
FROM information_schema.columns
WHERE table_schema=DATABASE() AND LEFT(table_name,3)='qd_';
DROP TEMPORARY TABLE qd_v27_check;
UPDATE qd_setting SET setting_value='27' WHERE setting_key='schema-version' AND setting_value='26-to-27';
