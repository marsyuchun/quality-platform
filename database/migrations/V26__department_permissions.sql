-- V26 · 部门下的测试项目、工作项可见范围和按业务线划分的智能体评测。
-- 仅供完整 V25 的 MySQL 8.0.16+。停写、核对授权并备份后，在同一连接中按顺序执行。
-- DDL 隐式提交。出现错误立即停止，保留中间版本并核对已执行步骤，禁止强制重放。
CREATE TEMPORARY TABLE qd_v26_check (
    ready TINYINT NOT NULL,
    CONSTRAINT require_v25_before_v26 CHECK (ready = 1)
);
INSERT INTO qd_v26_check
SELECT EXISTS (SELECT 1 FROM qd_setting WHERE setting_key='schema-version' AND setting_value='25')
   AND COUNT(DISTINCT table_name)=51 AND COUNT(*)=470
   AND SUM(data_type='datetime' AND datetime_precision=0)=75
   AND SUM(data_type='json')=14
   AND SUM(table_name IN ('qd_department','qd_business_line') AND column_name='id'
           AND column_type='varchar(36)' AND collation_name=@@collation_database)=2
   AND SUM(table_name='qd_role' AND column_name='code' AND column_key='PRI')=1
   AND SUM(table_name IN ('qd_eval_agent','qd_eval_revision','qd_eval_action')
           AND column_name='project_id' AND is_nullable='NO')=3
   AND SUM((table_name IN ('qd_project','qd_workitem') AND column_name='department_id')
           OR (table_name='qd_role' AND column_name='eval_permissions')
           OR (table_name IN ('qd_eval_agent','qd_eval_revision','qd_eval_action')
               AND column_name='business_line_id'))=0
FROM information_schema.columns
WHERE table_schema=DATABASE() AND LEFT(table_name,3)='qd_';

-- 不存在指定项目的 V25 空库无需回填。发现任一对应项目，必须同时核对两个项目和目标部门。
INSERT INTO qd_v26_check
SELECT COUNT(*)=0 OR (
    COUNT(*)=2
    AND SUM(CAST(id AS BINARY)='0ff5bf35-2170-4474-a175-3f57d13e16a8'
            AND CAST(code AS BINARY)='GTMS' AND CAST(name AS BINARY)='商业化SCRM')=1
    AND SUM(CAST(id AS BINARY)='7bb6c0fa-a638-43f3-b7e1-ab94044f0b3f'
            AND CAST(code AS BINARY)='ELCU' AND CAST(name AS BINARY)='CRM项目')=1
    AND EXISTS (SELECT 1 FROM qd_department
                WHERE CAST(id AS BINARY)='platform' AND CAST(name AS BINARY)='通用中台事业群')
)
FROM qd_project
WHERE id IN ('0ff5bf35-2170-4474-a175-3f57d13e16a8','7bb6c0fa-a638-43f3-b7e1-ab94044f0b3f');

-- 先阻止部门迁移中的重号、跨项目混用和未经确认的成员授权扩大。
INSERT INTO qd_v26_check
SELECT NOT EXISTS (SELECT 1 FROM qd_project GROUP BY UPPER(TRIM(code)) HAVING COUNT(*)>1)
   AND NOT EXISTS (SELECT 1 FROM qd_eval_member WHERE enabled=1)
   AND NOT EXISTS (
        SELECT 1 FROM qd_eval_agent a JOIN qd_eval_project p ON p.id=a.project_id
        GROUP BY p.business_line_id, a.agent_key HAVING COUNT(*)>1)
   AND NOT EXISTS (
        SELECT 1 FROM qd_eval_revision r JOIN qd_eval_project p ON p.id=r.project_id
        GROUP BY p.business_line_id, r.kind, r.asset_key HAVING COUNT(DISTINCT r.project_id)>1)
   AND NOT EXISTS (
        SELECT 1 FROM qd_eval_revision r JOIN qd_eval_agent a ON a.id=r.agent_id
        WHERE a.project_id<>r.project_id)
   AND NOT EXISTS (
        SELECT 1 FROM qd_eval_action x JOIN qd_eval_agent a ON a.id=x.agent_id
        WHERE a.project_id<>x.project_id)
   AND NOT EXISTS (
        SELECT 1 FROM qd_eval_agent a LEFT JOIN qd_eval_project p ON p.id=a.project_id
        WHERE p.id IS NULL OR p.enabled=0)
   AND NOT EXISTS (
        SELECT 1 FROM qd_eval_revision r LEFT JOIN qd_eval_project p ON p.id=r.project_id
        WHERE p.id IS NULL OR p.enabled=0)
   AND NOT EXISTS (
        SELECT 1 FROM qd_eval_action x LEFT JOIN qd_eval_project p ON p.id=x.project_id
        WHERE p.id IS NULL);

UPDATE qd_setting SET setting_value='25-to-26' WHERE setting_key='schema-version' AND setting_value='25';

ALTER TABLE qd_role
    ADD COLUMN eval_permissions JSON COMMENT '评测操作权限集合，空表示无附加权限',
    ADD COLUMN revision INT NOT NULL DEFAULT 1 COMMENT '角色修订号';

ALTER TABLE qd_project
    MODIFY COLUMN source_id VARCHAR(36) COMMENT '数据源 ID，手工项目为空',
    MODIFY COLUMN external_id VARCHAR(128) COMMENT '外部项目 ID，手工项目为空',
    MODIFY COLUMN synced_at DATETIME COMMENT '最近同步时间，手工项目为空',
    ADD COLUMN department_id VARCHAR(36) COMMENT '所属部门 ID，未归属的旧项目为空',
    ADD COLUMN revision INT NOT NULL DEFAULT 1 COMMENT '项目修订号',
    ADD COLUMN updated_at DATETIME COMMENT '项目最近维护时间',
    ADD CONSTRAINT uk_project_code UNIQUE (code),
    ADD CONSTRAINT uk_project_department_name UNIQUE (department_id, name),
    ADD CONSTRAINT fk_project_department FOREIGN KEY (department_id) REFERENCES qd_department(id),
    COMMENT='测试项目';

ALTER TABLE qd_workitem
    ADD COLUMN department_id VARCHAR(36) COMMENT '独立所属部门 ID，空表示所有登录用户可见',
    ADD COLUMN department_revision INT NOT NULL DEFAULT 1 COMMENT '工作项归属修订号',
    ADD INDEX idx_workitem_department (department_id, category, source_modified, id),
    ADD CONSTRAINT fk_workitem_department FOREIGN KEY (department_id) REFERENCES qd_department(id);

-- 此处为一次性历史归属，后续项目与工作项独立维护。其余来源保持 NULL。
UPDATE qd_project SET department_id='platform'
WHERE (id='0ff5bf35-2170-4474-a175-3f57d13e16a8' AND code='GTMS' AND name='商业化SCRM')
   OR (id='7bb6c0fa-a638-43f3-b7e1-ab94044f0b3f' AND code='ELCU' AND name='CRM项目');

UPDATE qd_workitem SET department_id='platform'
WHERE project_id IN (
    SELECT id FROM qd_project WHERE department_id='platform'
      AND id IN ('0ff5bf35-2170-4474-a175-3f57d13e16a8','7bb6c0fa-a638-43f3-b7e1-ab94044f0b3f')
);

-- 历史项目 ID 只读保留。应用层新写仅指定业务线。
ALTER TABLE qd_eval_agent
    MODIFY COLUMN project_id VARCHAR(36) COMMENT '历史评测项目 ID，仅供追溯',
    MODIFY COLUMN agent_key VARCHAR(80) NOT NULL COMMENT '业务线内智能体标识',
    ADD COLUMN business_line_id VARCHAR(36) COMMENT '所属业务线 ID';
ALTER TABLE qd_eval_revision
    MODIFY COLUMN project_id VARCHAR(36) COMMENT '历史评测项目 ID，仅供追溯',
    ADD COLUMN business_line_id VARCHAR(36) COMMENT '所属业务线 ID';
ALTER TABLE qd_eval_action
    MODIFY COLUMN project_id VARCHAR(36) COMMENT '历史评测项目 ID，仅供追溯',
    ADD COLUMN business_line_id VARCHAR(36) COMMENT '所属业务线 ID';

UPDATE qd_eval_agent a JOIN qd_eval_project p ON p.id=a.project_id
SET a.business_line_id=p.business_line_id;
UPDATE qd_eval_revision r JOIN qd_eval_project p ON p.id=r.project_id
SET r.business_line_id=p.business_line_id;
UPDATE qd_eval_action x JOIN qd_eval_project p ON p.id=x.project_id
SET x.business_line_id=p.business_line_id;

INSERT INTO qd_v26_check
SELECT NOT EXISTS (
    SELECT 1 FROM qd_eval_agent a LEFT JOIN qd_eval_project p ON p.id=a.project_id
    WHERE a.business_line_id IS NULL OR p.id IS NULL OR p.business_line_id<>a.business_line_id)
   AND NOT EXISTS (
    SELECT 1 FROM qd_eval_revision r LEFT JOIN qd_eval_project p ON p.id=r.project_id
    WHERE r.business_line_id IS NULL OR p.id IS NULL OR p.business_line_id<>r.business_line_id)
   AND NOT EXISTS (
    SELECT 1 FROM qd_eval_action x LEFT JOIN qd_eval_project p ON p.id=x.project_id
    WHERE x.business_line_id IS NULL OR p.id IS NULL OR p.business_line_id<>x.business_line_id)
   AND NOT EXISTS (
    SELECT 1 FROM qd_eval_agent GROUP BY business_line_id, agent_key HAVING COUNT(*)>1)
   AND NOT EXISTS (
    SELECT 1 FROM qd_eval_revision GROUP BY business_line_id, kind, asset_key, version_no HAVING COUNT(*)>1);

ALTER TABLE qd_eval_agent
    MODIFY COLUMN business_line_id VARCHAR(36) NOT NULL COMMENT '所属业务线 ID',
    ADD CONSTRAINT uk_eval_agent_line UNIQUE (business_line_id, agent_key),
    ADD CONSTRAINT fk_eval_agent_line FOREIGN KEY (business_line_id) REFERENCES qd_business_line(id);
ALTER TABLE qd_eval_revision
    MODIFY COLUMN business_line_id VARCHAR(36) NOT NULL COMMENT '所属业务线 ID',
    ADD CONSTRAINT uk_eval_revision_line UNIQUE (business_line_id, kind, asset_key, version_no),
    ADD INDEX idx_eval_revision_line (business_line_id, source_group, usage_code),
    ADD CONSTRAINT fk_eval_revision_line FOREIGN KEY (business_line_id) REFERENCES qd_business_line(id);
ALTER TABLE qd_eval_action
    MODIFY COLUMN business_line_id VARCHAR(36) NOT NULL COMMENT '所属业务线 ID',
    ADD INDEX idx_eval_action_line (business_line_id, action, created_at),
    ADD CONSTRAINT fk_eval_action_line FOREIGN KEY (business_line_id) REFERENCES qd_business_line(id);

-- 仅在新增列完整、两个目标项目和其全部工作项均正确归属后提交版本标记。
INSERT INTO qd_v26_check
SELECT COUNT(DISTINCT table_name)=51 AND COUNT(*)=480
   AND SUM(data_type='datetime' AND datetime_precision=0)=76 AND SUM(data_type='json')=15
   AND NOT EXISTS (
       SELECT 1 FROM qd_project p
       WHERE NOT (CAST(p.department_id AS BINARY) <=> IF(p.id IN (
              '0ff5bf35-2170-4474-a175-3f57d13e16a8','7bb6c0fa-a638-43f3-b7e1-ab94044f0b3f'),
              CAST('platform' AS BINARY), NULL)))
   AND NOT EXISTS (
       SELECT 1 FROM qd_workitem w JOIN qd_project p ON p.id=w.project_id
       WHERE NOT (w.department_id <=> p.department_id))
FROM information_schema.columns
WHERE table_schema=DATABASE() AND LEFT(table_name,3)='qd_';
DROP TEMPORARY TABLE qd_v26_check;
UPDATE qd_setting SET setting_value='26' WHERE setting_key='schema-version' AND setting_value='25-to-26';
