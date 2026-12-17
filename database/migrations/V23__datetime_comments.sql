-- V23 · 北京时间（UTC+08:00），精确到秒，补齐并精简表和字段注释。
-- MySQL 8.0.16+。停写并完成备份后在同一连接执行，遇错立即停止，不要强制续跑。
-- DDL 隐式提交。中断后请根据备份恢复，不能从头重放已完成的转换。
-- 先校验 V22 的 39 个毫秒列和部门树。早期 Python 库可能尚无版本标记。
CREATE TEMPORARY TABLE qd_v23_check (
    ready TINYINT NOT NULL,
    CONSTRAINT require_v22_before_v23 CHECK (ready = 1)
);
INSERT INTO qd_v23_check
SELECT COALESCE((SELECT setting_value FROM qd_setting WHERE setting_key='schema-version'), '22')='22'
   AND EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema=DATABASE()
               AND table_name='qd_department' AND column_name='parent_id')
   AND 39 = (
       SELECT COUNT(*) FROM information_schema.columns
       WHERE table_schema=DATABASE() AND data_type='bigint' AND (
           (TABLE_NAME='qd_user' AND COLUMN_NAME IN ('password_expires_at', 'locked_until', 'created_at', 'updated_at')) OR
           (TABLE_NAME='qd_source' AND COLUMN_NAME IN ('verified_at', 'created_at')) OR
           (TABLE_NAME='qd_project' AND COLUMN_NAME IN ('source_modified', 'onboarded_at', 'synced_at')) OR
           (TABLE_NAME='qd_workitem' AND COLUMN_NAME IN ('source_modified', 'synced_at', 'relations_synced_at', 'first_synced_at', 'updated_at')) OR
           (TABLE_NAME='qd_relation' AND COLUMN_NAME IN ('synced_at')) OR
           (TABLE_NAME='qd_job' AND COLUMN_NAME IN ('updated_at')) OR
           (TABLE_NAME='qd_checkpoint' AND COLUMN_NAME IN ('watermark')) OR
           (TABLE_NAME='qd_run' AND COLUMN_NAME IN ('started_at', 'ended_at')) OR
           (TABLE_NAME='qd_run_project' AND COLUMN_NAME IN ('watermark_before', 'watermark_after', 'window_start', 'window_end')) OR
           (TABLE_NAME='qd_run_log' AND COLUMN_NAME IN ('logged_at')) OR
           (TABLE_NAME='qd_execution_lock' AND COLUMN_NAME IN ('expires_at')) OR
           (TABLE_NAME='qd_audit' AND COLUMN_NAME IN ('created_at')) OR
           (TABLE_NAME='qd_connector' AND COLUMN_NAME IN ('verified_at')) OR
           (TABLE_NAME='qd_connector_mapping' AND COLUMN_NAME IN ('updated_at')) OR
           (TABLE_NAME='qd_feishu_requirement_snapshot' AND COLUMN_NAME IN ('synced_at')) OR
           (TABLE_NAME='qd_feishu_requirement_mapping' AND COLUMN_NAME IN ('fetched_at')) OR
           (TABLE_NAME='qd_feishu_table_mapping' AND COLUMN_NAME IN ('fetched_at')) OR
           (TABLE_NAME='qd_yunxiao_feishu_mapping' AND COLUMN_NAME IN ('fetched_at')) OR
           (TABLE_NAME='qd_unavailable_relation' AND COLUMN_NAME IN ('synced_at')) OR
           (TABLE_NAME='qd_feishu_requirement_export' AND COLUMN_NAME IN ('created_at', 'started_at', 'finished_at')) OR
           (TABLE_NAME='qd_role' AND COLUMN_NAME IN ('created_at')) OR
           (TABLE_NAME='qd_department' AND COLUMN_NAME IN ('created_at')) OR
           (TABLE_NAME='qd_session' AND COLUMN_NAME IN ('expires_at'))
       )
   );
DROP TEMPORARY TABLE qd_v23_check;

INSERT INTO qd_setting (setting_key, setting_value) VALUES ('schema-version', '22-to-23')
ON DUPLICATE KEY UPDATE setting_value='22-to-23';

-- 保存同秒内的先后顺序，避免取最新任务或分页时按随机 ID 错排。

ALTER TABLE qd_run ADD COLUMN start_order INT NOT NULL DEFAULT 0 COMMENT '同秒启动顺序';
UPDATE qd_run AS target
JOIN (
    SELECT id, ROW_NUMBER() OVER (PARTITION BY job_id, started_at DIV 1000 ORDER BY started_at, id) - 1 AS position_in_second
    FROM qd_run
) AS ordered ON target.id=ordered.id
SET target.start_order=ordered.position_in_second;

ALTER TABLE qd_run_log ADD COLUMN log_order INT NOT NULL DEFAULT 0 COMMENT '同秒日志顺序';
UPDATE qd_run_log AS target
JOIN (
    SELECT id, ROW_NUMBER() OVER (PARTITION BY run_id, logged_at DIV 1000 ORDER BY logged_at, id) - 1 AS position_in_second
    FROM qd_run_log
) AS ordered ON target.id=ordered.id
SET target.log_order=ordered.position_in_second;

ALTER TABLE qd_feishu_requirement_export ADD COLUMN submit_order INT NOT NULL DEFAULT 0 COMMENT '同秒提交顺序';
UPDATE qd_feishu_requirement_export AS target
JOIN (
    SELECT id, ROW_NUMBER() OVER (PARTITION BY actor_id, created_at DIV 1000 ORDER BY created_at, id) - 1 AS position_in_second
    FROM qd_feishu_requirement_export
) AS ordered ON target.id=ordered.id
SET target.submit_order=ordered.position_in_second;

-- 旧全量同步的窗口起点为 0。保留显式指定起点的配置。
UPDATE qd_run_project AS p JOIN qd_run AS r ON r.id=p.run_id
SET p.window_start=NULL
WHERE p.window_start=0 AND p.strategy<>'REMOTE_MODIFIED_WINDOW'
  AND CASE WHEN JSON_VALID(r.config_snapshot) THEN
      COALESCE(JSON_TYPE(JSON_EXTRACT(r.config_snapshot, '$.updatedAfter')), 'NULL')='NULL'
      ELSE FALSE END;

-- 通过 VARCHAR(19) 中转，避免 MySQL 将毫秒整数直接当日历数字转换，保留原列、外键和索引。
-- 以北京时间的 Unix 起点加整秒，截去毫秒，不依赖服务器时区。0 表示未知修改时间或已释放的锁。
SET @qd_epoch = CAST('1970-01-01 08:00:00' AS DATETIME);
SET @qd_seed_time = UTC_TIMESTAMP() + INTERVAL 8 HOUR;

-- 用户账号
ALTER TABLE qd_user
    MODIFY COLUMN password_expires_at VARCHAR(19),
    MODIFY COLUMN locked_until VARCHAR(19),
    MODIFY COLUMN created_at VARCHAR(19),
    MODIFY COLUMN updated_at VARCHAR(19);
UPDATE qd_user
SET password_expires_at = TIMESTAMPADD(SECOND, password_expires_at DIV 1000, CAST(@qd_epoch AS DATETIME)),
    locked_until = TIMESTAMPADD(SECOND, locked_until DIV 1000, CAST(@qd_epoch AS DATETIME)),
    created_at = TIMESTAMPADD(SECOND, created_at DIV 1000, CAST(@qd_epoch AS DATETIME)),
    updated_at = TIMESTAMPADD(SECOND, updated_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_user
    MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '用户 ID',
    MODIFY COLUMN username VARCHAR(32) NOT NULL COMMENT '登录账号',
    MODIFY COLUMN display_name VARCHAR(80) NOT NULL COMMENT '显示姓名',
    MODIFY COLUMN password_hash VARCHAR(255) NOT NULL COMMENT 'bcrypt 密码哈希',
    MODIFY COLUMN role_code VARCHAR(16) NOT NULL COMMENT '角色编码',
    MODIFY COLUMN admin_flag BOOLEAN NOT NULL DEFAULT FALSE COMMENT '是否系统管理员',
    MODIFY COLUMN enabled BOOLEAN NOT NULL DEFAULT TRUE COMMENT '是否启用',
    MODIFY COLUMN must_change_password BOOLEAN NOT NULL DEFAULT TRUE COMMENT '是否强制改密',
    MODIFY COLUMN password_expires_at DATETIME COMMENT '临时密码到期时间',
    MODIFY COLUMN auth_version BIGINT NOT NULL DEFAULT 1 COMMENT '授权版本',
    MODIFY COLUMN failed_attempts INT NOT NULL DEFAULT 0 COMMENT '连续登录失败次数',
    MODIFY COLUMN locked_until DATETIME COMMENT '锁定截止时间',
    MODIFY COLUMN created_at DATETIME NOT NULL COMMENT '创建时间',
    MODIFY COLUMN updated_at DATETIME NOT NULL COMMENT '更新时间',
    COMMENT='用户账号';

-- 云效数据源
ALTER TABLE qd_source
    MODIFY COLUMN verified_at VARCHAR(19),
    MODIFY COLUMN created_at VARCHAR(19);
UPDATE qd_source
SET verified_at = TIMESTAMPADD(SECOND, verified_at DIV 1000, CAST(@qd_epoch AS DATETIME)),
    created_at = TIMESTAMPADD(SECOND, created_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_source
    MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '数据源 ID',
    MODIFY COLUMN edition VARCHAR(16) NOT NULL COMMENT '云效版本（中心版或区域版）',
    MODIFY COLUMN base_url VARCHAR(512) NOT NULL COMMENT 'API 地址',
    MODIFY COLUMN organization_id VARCHAR(128) NOT NULL COMMENT '云效组织 ID',
    MODIFY COLUMN credential_cipher TEXT NOT NULL COMMENT '访问令牌密文',
    MODIFY COLUMN config_version BIGINT NOT NULL DEFAULT 1 COMMENT '配置版本',
    MODIFY COLUMN verified BOOLEAN NOT NULL DEFAULT FALSE COMMENT '是否通过验证',
    MODIFY COLUMN verified_at DATETIME COMMENT '验证时间',
    MODIFY COLUMN created_at DATETIME NOT NULL COMMENT '创建时间',
    COMMENT='云效数据源';

-- 系统配置
ALTER TABLE qd_setting
    MODIFY COLUMN setting_key VARCHAR(80) NOT NULL COMMENT '配置键',
    MODIFY COLUMN setting_value TEXT NOT NULL COMMENT '配置值',
    COMMENT='系统配置';

-- 云效项目
ALTER TABLE qd_project
    MODIFY COLUMN source_modified VARCHAR(19),
    MODIFY COLUMN onboarded_at VARCHAR(19),
    MODIFY COLUMN synced_at VARCHAR(19);
UPDATE qd_project
SET source_modified = TIMESTAMPADD(SECOND, NULLIF(source_modified, '0') DIV 1000, CAST(@qd_epoch AS DATETIME)),
    onboarded_at = TIMESTAMPADD(SECOND, onboarded_at DIV 1000, CAST(@qd_epoch AS DATETIME)),
    synced_at = TIMESTAMPADD(SECOND, synced_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_project
    MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '项目 ID',
    MODIFY COLUMN source_id VARCHAR(36) NOT NULL COMMENT '数据源 ID',
    MODIFY COLUMN external_id VARCHAR(128) NOT NULL COMMENT '云效项目 ID',
    MODIFY COLUMN name VARCHAR(255) NOT NULL COMMENT '项目名称',
    MODIFY COLUMN code VARCHAR(128) NOT NULL COMMENT '项目编号',
    MODIFY COLUMN source_status VARCHAR(128) NOT NULL COMMENT '云效项目状态',
    MODIFY COLUMN source_modified DATETIME COMMENT '云效修改时间',
    MODIFY COLUMN pipeline_enabled BOOLEAN NOT NULL DEFAULT FALSE COMMENT '是否接入同步',
    MODIFY COLUMN available BOOLEAN NOT NULL DEFAULT TRUE COMMENT '是否可访问',
    MODIFY COLUMN onboarding_version BIGINT NOT NULL DEFAULT 1 COMMENT '接入版本',
    MODIFY COLUMN onboarded_at DATETIME COMMENT '最近接入时间',
    MODIFY COLUMN synced_at DATETIME NOT NULL COMMENT '最近同步时间',
    MODIFY COLUMN requirement_fields_version BIGINT NOT NULL DEFAULT 0 COMMENT '需求字段配置版本',
    COMMENT='云效项目';

-- 用户项目授权
ALTER TABLE qd_user_project
    MODIFY COLUMN user_id VARCHAR(36) NOT NULL COMMENT '用户 ID',
    MODIFY COLUMN project_id VARCHAR(36) NOT NULL COMMENT '项目 ID',
    COMMENT='用户项目授权';

-- 工作项（需求、任务、缺陷）
ALTER TABLE qd_workitem
    MODIFY COLUMN source_modified VARCHAR(19),
    MODIFY COLUMN synced_at VARCHAR(19),
    MODIFY COLUMN relations_synced_at VARCHAR(19),
    MODIFY COLUMN first_synced_at VARCHAR(19),
    MODIFY COLUMN updated_at VARCHAR(19);
UPDATE qd_workitem
SET source_modified = TIMESTAMPADD(SECOND, NULLIF(source_modified, '0') DIV 1000, CAST(@qd_epoch AS DATETIME)),
    synced_at = TIMESTAMPADD(SECOND, synced_at DIV 1000, CAST(@qd_epoch AS DATETIME)),
    relations_synced_at = TIMESTAMPADD(SECOND, relations_synced_at DIV 1000, CAST(@qd_epoch AS DATETIME)),
    first_synced_at = TIMESTAMPADD(SECOND, first_synced_at DIV 1000, CAST(@qd_epoch AS DATETIME)),
    updated_at = TIMESTAMPADD(SECOND, updated_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_workitem
    MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '工作项 ID',
    MODIFY COLUMN source_id VARCHAR(36) NOT NULL COMMENT '数据源 ID',
    MODIFY COLUMN project_id VARCHAR(36) NOT NULL COMMENT '项目 ID',
    MODIFY COLUMN external_id VARCHAR(128) NOT NULL COMMENT '云效工作项 ID',
    MODIFY COLUMN category VARCHAR(16) NOT NULL COMMENT '类别（Req、Task、Bug）',
    MODIFY COLUMN serial_number VARCHAR(128) NOT NULL COMMENT '工作项编号',
    MODIFY COLUMN subject VARCHAR(1024) NOT NULL COMMENT '标题',
    MODIFY COLUMN source_status VARCHAR(128) NOT NULL COMMENT '云效状态',
    MODIFY COLUMN owner_name VARCHAR(255) NOT NULL COMMENT '负责人',
    MODIFY COLUMN source_modified DATETIME COMMENT '云效修改时间',
    MODIFY COLUMN content_hash VARCHAR(64) NOT NULL COMMENT '同步内容摘要',
    MODIFY COLUMN synced_at DATETIME NOT NULL COMMENT '最近同步时间',
    MODIFY COLUMN relations_synced_at DATETIME COMMENT '关联同步时间',
    MODIFY COLUMN relations_stale BOOLEAN NOT NULL DEFAULT FALSE COMMENT '关联数据是否过期',
    MODIFY COLUMN workitem_type_id VARCHAR(128) COMMENT '云效工作项类型 ID',
    MODIFY COLUMN extra_fields_json LONGTEXT COMMENT '扩展字段值',
    MODIFY COLUMN frontend_developer TEXT COMMENT '前端开发人员',
    MODIFY COLUMN backend_developer TEXT COMMENT '后端开发人员',
    MODIFY COLUMN test_owner TEXT COMMENT '测试负责人',
    MODIFY COLUMN planned_finish DATE COMMENT '计划完成日期',
    MODIFY COLUMN first_synced_at DATETIME COMMENT '首次同步时间',
    MODIFY COLUMN updated_at DATETIME COMMENT '平台更新时间',
    MODIFY COLUMN priority TEXT COMMENT '优先级',
    MODIFY COLUMN test_submission_date DATE COMMENT '提测日期',
    MODIFY COLUMN raw_fields_json LONGTEXT COMMENT '云效原始字段快照',
    COMMENT='工作项（需求、任务、缺陷）';

-- 工作项关联
ALTER TABLE qd_relation
    MODIFY COLUMN synced_at VARCHAR(19);
UPDATE qd_relation
SET synced_at = TIMESTAMPADD(SECOND, synced_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_relation
    MODIFY COLUMN requirement_id VARCHAR(36) NOT NULL COMMENT '需求 ID',
    MODIFY COLUMN target_id VARCHAR(36) NOT NULL COMMENT '关联工作项 ID',
    MODIFY COLUMN relation_type VARCHAR(32) NOT NULL COMMENT '关系（父项、子项或关联项）',
    MODIFY COLUMN synced_at DATETIME NOT NULL COMMENT '同步时间',
    COMMENT='工作项关联';

-- 历史同步任务配置
ALTER TABLE qd_job
    MODIFY COLUMN updated_at VARCHAR(19);
UPDATE qd_job
SET updated_at = TIMESTAMPADD(SECOND, updated_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_job
    MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '任务 ID',
    MODIFY COLUMN name VARCHAR(128) NOT NULL COMMENT '任务名称',
    MODIFY COLUMN kind VARCHAR(16) NOT NULL COMMENT '任务类别',
    MODIFY COLUMN sync_mode VARCHAR(16) NOT NULL COMMENT '同步模式',
    MODIFY COLUMN selected_projects TEXT NOT NULL COMMENT '指定项目 ID 列表',
    MODIFY COLUMN cron_expression VARCHAR(120) NOT NULL COMMENT 'Cron 表达式（北京时间）',
    MODIFY COLUMN enabled BOOLEAN NOT NULL DEFAULT TRUE COMMENT '是否启用调度',
    MODIFY COLUMN page_size INT NOT NULL DEFAULT 200 COMMENT '每页记录数',
    MODIFY COLUMN config_version BIGINT NOT NULL DEFAULT 1 COMMENT '配置版本',
    MODIFY COLUMN updated_at DATETIME NOT NULL COMMENT '更新时间',
    MODIFY COLUMN updated_after VARCHAR(40) NOT NULL DEFAULT 'LAST_7_DAYS' COMMENT '需求修改时间筛选规则',
    COMMENT='历史同步任务配置';

-- 同步检查点
ALTER TABLE qd_checkpoint
    MODIFY COLUMN watermark VARCHAR(19);
UPDATE qd_checkpoint
SET watermark = TIMESTAMPADD(SECOND, watermark DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_checkpoint
    MODIFY COLUMN project_id VARCHAR(36) NOT NULL COMMENT '项目 ID',
    MODIFY COLUMN data_type VARCHAR(16) NOT NULL COMMENT '同步数据类型',
    MODIFY COLUMN scope_version BIGINT NOT NULL COMMENT '同步范围版本',
    MODIFY COLUMN watermark DATETIME NOT NULL COMMENT '上次同步截止时间',
    MODIFY COLUMN requirement_fields_version BIGINT NOT NULL DEFAULT 0 COMMENT '已同步的需求字段版本',
    COMMENT='同步检查点';

-- 同步执行记录
ALTER TABLE qd_run
    MODIFY COLUMN started_at VARCHAR(19),
    MODIFY COLUMN ended_at VARCHAR(19);
UPDATE qd_run
SET started_at = TIMESTAMPADD(SECOND, started_at DIV 1000, CAST(@qd_epoch AS DATETIME)),
    ended_at = TIMESTAMPADD(SECOND, ended_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_run
    MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '执行 ID',
    MODIFY COLUMN batch_id VARCHAR(36) NOT NULL COMMENT '批次 ID',
    MODIFY COLUMN job_id VARCHAR(36) NOT NULL COMMENT '任务 ID',
    MODIFY COLUMN source_id VARCHAR(36) COMMENT '数据源 ID',
    MODIFY COLUMN retry_of VARCHAR(36) COMMENT '重试前的执行 ID',
    MODIFY COLUMN trigger_type VARCHAR(16) NOT NULL COMMENT '触发方式',
    MODIFY COLUMN status VARCHAR(24) NOT NULL COMMENT '执行状态',
    MODIFY COLUMN config_snapshot TEXT NOT NULL COMMENT '配置快照',
    MODIFY COLUMN scope_snapshot TEXT NOT NULL COMMENT '执行范围快照',
    MODIFY COLUMN started_at DATETIME NOT NULL COMMENT '开始时间',
    MODIFY COLUMN ended_at DATETIME COMMENT '结束时间',
    MODIFY COLUMN message VARCHAR(1024) NOT NULL COMMENT '执行结果说明',
    MODIFY COLUMN read_count BIGINT NOT NULL DEFAULT 0 COMMENT '读取数',
    MODIFY COLUMN created_count BIGINT NOT NULL DEFAULT 0 COMMENT '新增数',
    MODIFY COLUMN updated_count BIGINT NOT NULL DEFAULT 0 COMMENT '更新数',
    MODIFY COLUMN unchanged_count BIGINT NOT NULL DEFAULT 0 COMMENT '未变更数',
    MODIFY COLUMN failed_count BIGINT NOT NULL DEFAULT 0 COMMENT '失败数',
    MODIFY COLUMN skipped_count BIGINT NOT NULL DEFAULT 0 COMMENT '跳过数',
    DROP INDEX idx_run_job,
    ADD INDEX idx_run_job(job_id, started_at, start_order),
    COMMENT='同步执行记录';

-- 项目同步执行明细
ALTER TABLE qd_run_project
    MODIFY COLUMN watermark_before VARCHAR(19),
    MODIFY COLUMN watermark_after VARCHAR(19),
    MODIFY COLUMN window_start VARCHAR(19),
    MODIFY COLUMN window_end VARCHAR(19);
UPDATE qd_run_project
SET watermark_before = TIMESTAMPADD(SECOND, watermark_before DIV 1000, CAST(@qd_epoch AS DATETIME)),
    watermark_after = TIMESTAMPADD(SECOND, watermark_after DIV 1000, CAST(@qd_epoch AS DATETIME)),
    window_start = TIMESTAMPADD(SECOND, window_start DIV 1000, CAST(@qd_epoch AS DATETIME)),
    window_end = TIMESTAMPADD(SECOND, window_end DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_run_project
    MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '明细 ID',
    MODIFY COLUMN run_id VARCHAR(36) NOT NULL COMMENT '执行 ID',
    MODIFY COLUMN project_id VARCHAR(36) COMMENT '项目 ID',
    MODIFY COLUMN project_name VARCHAR(255) NOT NULL COMMENT '执行时的项目名称',
    MODIFY COLUMN status VARCHAR(24) NOT NULL COMMENT '执行状态',
    MODIFY COLUMN page_count INT NOT NULL DEFAULT 0 COMMENT '已处理页数',
    MODIFY COLUMN segment_count INT NOT NULL DEFAULT 0 COMMENT '查询分段数',
    MODIFY COLUMN last_page INT NOT NULL DEFAULT 0 COMMENT '最近处理页码',
    MODIFY COLUMN read_count BIGINT NOT NULL DEFAULT 0 COMMENT '读取数',
    MODIFY COLUMN created_count BIGINT NOT NULL DEFAULT 0 COMMENT '新增数',
    MODIFY COLUMN updated_count BIGINT NOT NULL DEFAULT 0 COMMENT '更新数',
    MODIFY COLUMN unchanged_count BIGINT NOT NULL DEFAULT 0 COMMENT '未变更数',
    MODIFY COLUMN failed_count BIGINT NOT NULL DEFAULT 0 COMMENT '失败数',
    MODIFY COLUMN task_count BIGINT NOT NULL DEFAULT 0 COMMENT '关联任务数',
    MODIFY COLUMN bug_count BIGINT NOT NULL DEFAULT 0 COMMENT '关联缺陷数',
    MODIFY COLUMN relation_count BIGINT NOT NULL DEFAULT 0 COMMENT '关联关系数',
    MODIFY COLUMN watermark_before DATETIME COMMENT '执行前同步截止时间',
    MODIFY COLUMN watermark_after DATETIME COMMENT '执行后同步截止时间',
    MODIFY COLUMN window_start DATETIME COMMENT '同步窗口开始时间',
    MODIFY COLUMN window_end DATETIME COMMENT '同步窗口结束时间',
    MODIFY COLUMN baseline BOOLEAN NOT NULL DEFAULT FALSE COMMENT '是否建立完整基线',
    MODIFY COLUMN strategy VARCHAR(64) NOT NULL COMMENT '采集策略',
    MODIFY COLUMN message VARCHAR(1024) NOT NULL COMMENT '执行结果说明',
    COMMENT='项目同步执行明细';

-- 同步执行日志
ALTER TABLE qd_run_log
    MODIFY COLUMN logged_at VARCHAR(19);
UPDATE qd_run_log
SET logged_at = TIMESTAMPADD(SECOND, logged_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_run_log
    MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '日志 ID',
    MODIFY COLUMN run_id VARCHAR(36) NOT NULL COMMENT '执行 ID',
    MODIFY COLUMN project_id VARCHAR(36) COMMENT '项目 ID',
    MODIFY COLUMN logged_at DATETIME NOT NULL COMMENT '记录时间',
    MODIFY COLUMN level_code VARCHAR(16) NOT NULL COMMENT '日志级别',
    MODIFY COLUMN message VARCHAR(1024) NOT NULL COMMENT '日志内容',
    DROP INDEX idx_run_log,
    ADD INDEX idx_run_log(run_id, logged_at, log_order),
    COMMENT='同步执行日志';

-- 同步任务执行锁
ALTER TABLE qd_execution_lock
    MODIFY COLUMN expires_at VARCHAR(19);
UPDATE qd_execution_lock
SET expires_at = TIMESTAMPADD(SECOND, NULLIF(expires_at, '0') DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_execution_lock
    MODIFY COLUMN lock_name VARCHAR(128) NOT NULL COMMENT '锁名称',
    MODIFY COLUMN owner_id VARCHAR(36) NOT NULL COMMENT '持有者 ID',
    MODIFY COLUMN expires_at DATETIME COMMENT '到期时间（空表示已释放）',
    COMMENT='同步任务执行锁';

-- 操作审计
ALTER TABLE qd_audit
    MODIFY COLUMN created_at VARCHAR(19);
UPDATE qd_audit
SET created_at = TIMESTAMPADD(SECOND, created_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_audit
    MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '审计 ID',
    MODIFY COLUMN actor_id VARCHAR(36) COMMENT '操作用户 ID',
    MODIFY COLUMN action_code VARCHAR(64) NOT NULL COMMENT '操作编码',
    MODIFY COLUMN target_id VARCHAR(128) NOT NULL COMMENT '操作对象 ID',
    MODIFY COLUMN created_at DATETIME NOT NULL COMMENT '操作时间',
    COMMENT='操作审计';

-- 连接器配置
ALTER TABLE qd_connector
    MODIFY COLUMN verified_at VARCHAR(19);
UPDATE qd_connector
SET verified_at = TIMESTAMPADD(SECOND, verified_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_connector
    MODIFY COLUMN connector_key VARCHAR(32) NOT NULL COMMENT '连接器标识',
    MODIFY COLUMN source_id VARCHAR(36) COMMENT '数据源 ID',
    MODIFY COLUMN app_id VARCHAR(128) COMMENT '飞书应用 ID',
    MODIFY COLUMN table_type VARCHAR(16) COMMENT '旧版文档类型',
    MODIFY COLUMN document_token VARCHAR(128) COMMENT '旧版文档标识',
    MODIFY COLUMN table_id VARCHAR(128) COMMENT '旧版数据表 ID',
    MODIFY COLUMN credential_cipher TEXT COMMENT '凭据密文',
    MODIFY COLUMN version BIGINT NOT NULL DEFAULT 0 COMMENT '配置版本',
    MODIFY COLUMN verified_at DATETIME COMMENT '验证时间',
    MODIFY COLUMN credentials_version BIGINT NOT NULL DEFAULT 0 COMMENT '凭据版本',
    COMMENT='连接器配置';

-- 连接器字段映射
ALTER TABLE qd_connector_mapping
    MODIFY COLUMN updated_at VARCHAR(19);
UPDATE qd_connector_mapping
SET updated_at = TIMESTAMPADD(SECOND, updated_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_connector_mapping
    MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '映射 ID',
    MODIFY COLUMN provider VARCHAR(16) NOT NULL COMMENT '提供方标识',
    MODIFY COLUMN name VARCHAR(128) NOT NULL COMMENT '映射名称',
    MODIFY COLUMN source_object VARCHAR(128) NOT NULL COMMENT '源对象',
    MODIFY COLUMN target_object VARCHAR(128) NOT NULL COMMENT '目标对象',
    MODIFY COLUMN fields_json TEXT NOT NULL COMMENT '字段映射规则',
    MODIFY COLUMN revision BIGINT NOT NULL DEFAULT 0 COMMENT '配置版本',
    MODIFY COLUMN updated_at DATETIME NOT NULL COMMENT '更新时间',
    COMMENT='连接器字段映射';

-- 飞书需求快照
ALTER TABLE qd_feishu_requirement_snapshot
    MODIFY COLUMN synced_at VARCHAR(19);
UPDATE qd_feishu_requirement_snapshot
SET synced_at = TIMESTAMPADD(SECOND, synced_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_feishu_requirement_snapshot
    MODIFY COLUMN dataset_key VARCHAR(32) NOT NULL COMMENT '数据集标识',
    MODIFY COLUMN snapshot_id VARCHAR(36) NOT NULL COMMENT '快照 ID',
    MODIFY COLUMN connector_revision BIGINT NOT NULL COMMENT '连接器版本',
    MODIFY COLUMN app_id VARCHAR(128) NOT NULL COMMENT '飞书应用 ID',
    MODIFY COLUMN document_token VARCHAR(128) NOT NULL COMMENT '文档标识',
    MODIFY COLUMN table_id VARCHAR(128) NOT NULL COMMENT '数据表 ID',
    MODIFY COLUMN fields_json LONGTEXT NOT NULL COMMENT '采集字段列表',
    MODIFY COLUMN record_count BIGINT NOT NULL COMMENT '记录数',
    MODIFY COLUMN synced_at DATETIME NOT NULL COMMENT '同步时间',
    COMMENT='飞书需求快照';

-- 飞书需求快照明细
ALTER TABLE qd_feishu_requirement
    MODIFY COLUMN snapshot_id VARCHAR(36) NOT NULL COMMENT '快照 ID',
    MODIFY COLUMN record_id VARCHAR(128) NOT NULL COMMENT '飞书记录 ID',
    MODIFY COLUMN record_index BIGINT NOT NULL COMMENT '记录序号',
    MODIFY COLUMN data_json LONGTEXT NOT NULL COMMENT '记录字段值',
    COMMENT='飞书需求快照明细';

-- 飞书单文档需求映射
ALTER TABLE qd_feishu_requirement_mapping
    MODIFY COLUMN fetched_at VARCHAR(19);
UPDATE qd_feishu_requirement_mapping
SET fetched_at = TIMESTAMPADD(SECOND, fetched_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_feishu_requirement_mapping
    MODIFY COLUMN connector_key VARCHAR(32) NOT NULL COMMENT '连接器标识',
    MODIFY COLUMN connector_revision BIGINT NOT NULL COMMENT '连接器版本',
    MODIFY COLUMN app_id VARCHAR(128) NOT NULL COMMENT '飞书应用 ID',
    MODIFY COLUMN document_token VARCHAR(128) NOT NULL COMMENT '文档标识',
    MODIFY COLUMN table_id VARCHAR(128) NOT NULL COMMENT '数据表 ID',
    MODIFY COLUMN schema_json LONGTEXT NOT NULL COMMENT '字段结构快照',
    MODIFY COLUMN schema_hash VARCHAR(64) NOT NULL COMMENT '字段结构摘要',
    MODIFY COLUMN mapping_json LONGTEXT NOT NULL COMMENT '需求字段映射',
    MODIFY COLUMN revision BIGINT NOT NULL COMMENT '配置版本',
    MODIFY COLUMN fetched_at DATETIME NOT NULL COMMENT '表结构获取时间',
    COMMENT='飞书单文档需求映射';

-- 飞书文档配置
ALTER TABLE qd_feishu_document
    MODIFY COLUMN document_token VARBINARY(128) NOT NULL COMMENT '文档标识',
    MODIFY COLUMN name VARCHAR(128) NOT NULL COMMENT '文档名称',
    MODIFY COLUMN table_type VARCHAR(16) NOT NULL COMMENT '文档类型（多维表格或电子表格）',
    MODIFY COLUMN default_table_id VARCHAR(128) NOT NULL COMMENT '默认数据表 ID',
    MODIFY COLUMN sort_order INT NOT NULL COMMENT '显示顺序',
    COMMENT='飞书文档配置';

-- 飞书数据表字段映射
ALTER TABLE qd_feishu_table_mapping
    MODIFY COLUMN fetched_at VARCHAR(19);
UPDATE qd_feishu_table_mapping
SET fetched_at = TIMESTAMPADD(SECOND, fetched_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_feishu_table_mapping
    MODIFY COLUMN document_token VARBINARY(128) NOT NULL COMMENT '文档标识',
    MODIFY COLUMN table_id VARBINARY(128) NOT NULL COMMENT '数据表 ID',
    MODIFY COLUMN credentials_revision BIGINT NOT NULL COMMENT '凭据版本（-1 待验证）',
    MODIFY COLUMN schema_json LONGTEXT NOT NULL COMMENT '字段结构快照',
    MODIFY COLUMN schema_hash VARCHAR(64) NOT NULL COMMENT '字段结构摘要',
    MODIFY COLUMN mapping_json LONGTEXT NOT NULL COMMENT '需求字段映射',
    MODIFY COLUMN revision BIGINT NOT NULL COMMENT '配置版本',
    MODIFY COLUMN fetched_at DATETIME NOT NULL COMMENT '表结构获取时间',
    MODIFY COLUMN display_fields_json LONGTEXT COMMENT '选定展示列',
    COMMENT='飞书数据表字段映射';

-- 需求扩展字段配置
ALTER TABLE qd_requirement_field_config
    MODIFY COLUMN project_id VARCHAR(36) NOT NULL COMMENT '项目 ID',
    MODIFY COLUMN workitem_type_id VARCHAR(128) NOT NULL COMMENT '云效需求类型 ID',
    MODIFY COLUMN fields_json LONGTEXT NOT NULL COMMENT '采集及展示字段',
    MODIFY COLUMN revision BIGINT NOT NULL COMMENT '配置版本',
    COMMENT='需求扩展字段配置';

-- 云效与飞书字段映射
ALTER TABLE qd_yunxiao_feishu_mapping
    MODIFY COLUMN fetched_at VARCHAR(19);
UPDATE qd_yunxiao_feishu_mapping
SET fetched_at = TIMESTAMPADD(SECOND, fetched_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_yunxiao_feishu_mapping
    MODIFY COLUMN project_id VARCHAR(36) NOT NULL COMMENT '项目 ID',
    MODIFY COLUMN workitem_type_id VARBINARY(128) NOT NULL COMMENT '云效工作项类型 ID',
    MODIFY COLUMN document_token VARBINARY(128) NOT NULL COMMENT '飞书文档标识',
    MODIFY COLUMN table_id VARBINARY(128) NOT NULL COMMENT '飞书数据表 ID',
    MODIFY COLUMN source_revision BIGINT NOT NULL COMMENT '云效字段目录版本',
    MODIFY COLUMN source_schema_json LONGTEXT NOT NULL COMMENT '云效字段目录快照',
    MODIFY COLUMN source_schema_hash VARCHAR(64) NOT NULL COMMENT '云效字段结构摘要',
    MODIFY COLUMN mapping_json LONGTEXT NOT NULL COMMENT '字段映射规则',
    MODIFY COLUMN revision BIGINT NOT NULL COMMENT '配置版本',
    MODIFY COLUMN fetched_at DATETIME NOT NULL COMMENT '字段目录获取时间',
    COMMENT='云效与飞书字段映射';

-- 需求列表展示偏好
ALTER TABLE qd_requirement_list_preference
    MODIFY COLUMN user_id VARCHAR(36) NOT NULL COMMENT '用户 ID',
    MODIFY COLUMN project_scope VARCHAR(36) NOT NULL COMMENT '项目 ID（空串表示全部）',
    MODIFY COLUMN visible_keys_json LONGTEXT NOT NULL COMMENT '可见列标识列表',
    MODIFY COLUMN view_key VARCHAR(8) NOT NULL DEFAULT 'all' COMMENT '视图（all 全部、follow 跟进）',
    COMMENT='需求列表展示偏好';

-- 任务跟进筛选条件
ALTER TABLE qd_requirement_follow_query
    MODIFY COLUMN user_id VARCHAR(36) NOT NULL COMMENT '用户 ID',
    MODIFY COLUMN project_scope VARCHAR(36) NOT NULL COMMENT '项目 ID（空串表示全部）',
    MODIFY COLUMN filters_json LONGTEXT NOT NULL COMMENT '筛选条件',
    COMMENT='任务跟进筛选条件';

-- 无权查看的工作项关联
ALTER TABLE qd_unavailable_relation
    MODIFY COLUMN synced_at VARCHAR(19);
UPDATE qd_unavailable_relation
SET synced_at = TIMESTAMPADD(SECOND, synced_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_unavailable_relation
    MODIFY COLUMN requirement_id VARCHAR(36) NOT NULL COMMENT '需求 ID',
    MODIFY COLUMN target_external_id VARCHAR(128) NOT NULL COMMENT '关联云效工作项 ID',
    MODIFY COLUMN relation_type VARCHAR(32) NOT NULL COMMENT '关联类型',
    MODIFY COLUMN resource_type VARCHAR(16) NOT NULL COMMENT '云效资源类型',
    MODIFY COLUMN subject VARCHAR(1024) COMMENT '可见标题',
    MODIFY COLUMN serial_number VARCHAR(128) COMMENT '可见编号',
    MODIFY COLUMN error_code VARCHAR(80) NOT NULL COMMENT '云效错误码',
    MODIFY COLUMN synced_at DATETIME NOT NULL COMMENT '最近同步时间',
    COMMENT='无权查看的工作项关联';

-- 项目可见范围
ALTER TABLE qd_project_scope
    MODIFY COLUMN project_id VARCHAR(36) NOT NULL COMMENT '项目 ID',
    MODIFY COLUMN business_visible BOOLEAN NOT NULL COMMENT '业务列表是否可见',
    MODIFY COLUMN default_eligible BOOLEAN NOT NULL COMMENT '是否可作为默认项目',
    COMMENT='项目可见范围';

-- 飞书需求写入任务
ALTER TABLE qd_feishu_requirement_export
    MODIFY COLUMN created_at VARCHAR(19),
    MODIFY COLUMN started_at VARCHAR(19),
    MODIFY COLUMN finished_at VARCHAR(19);
UPDATE qd_feishu_requirement_export
SET created_at = TIMESTAMPADD(SECOND, created_at DIV 1000, CAST(@qd_epoch AS DATETIME)),
    started_at = TIMESTAMPADD(SECOND, started_at DIV 1000, CAST(@qd_epoch AS DATETIME)),
    finished_at = TIMESTAMPADD(SECOND, finished_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_feishu_requirement_export
    MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '写入任务 ID',
    MODIFY COLUMN actor_id VARCHAR(36) NOT NULL COMMENT '发起用户 ID',
    MODIFY COLUMN document_token VARCHAR(128) NOT NULL COMMENT '目标文档标识',
    MODIFY COLUMN table_id VARCHAR(128) NOT NULL COMMENT '目标数据表 ID',
    MODIFY COLUMN target_name VARCHAR(128) NOT NULL COMMENT '目标文档名称',
    MODIFY COLUMN project_id VARCHAR(36) NOT NULL COMMENT '项目 ID（空串表示全部）',
    MODIFY COLUMN connector_revision BIGINT NOT NULL COMMENT '提交时的连接器版本',
    MODIFY COLUMN status VARCHAR(16) NOT NULL COMMENT '任务状态',
    MODIFY COLUMN total INT NOT NULL DEFAULT 0 COMMENT '计划写入数',
    MODIFY COLUMN created_count INT NOT NULL DEFAULT 0 COMMENT '已新增记录数',
    MODIFY COLUMN updated_count INT NOT NULL DEFAULT 0 COMMENT '已更新记录数',
    MODIFY COLUMN added_fields_json LONGTEXT NOT NULL COMMENT '新增列名列表',
    MODIFY COLUMN error_message VARCHAR(1024) NOT NULL DEFAULT '' COMMENT '失败原因',
    MODIFY COLUMN created_at DATETIME NOT NULL COMMENT '提交时间',
    MODIFY COLUMN started_at DATETIME COMMENT '开始时间',
    MODIFY COLUMN finished_at DATETIME COMMENT '结束时间',
    DROP INDEX idx_feishu_export_actor_time,
    ADD INDEX idx_feishu_export_actor_time(actor_id, created_at, submit_order),
    COMMENT='飞书需求写入任务';

-- 业务角色
ALTER TABLE qd_role
    MODIFY COLUMN created_at VARCHAR(19);
UPDATE qd_role
SET created_at = CASE WHEN created_at IN ('1','2','3','4') THEN CAST(@qd_seed_time AS DATETIME) ELSE TIMESTAMPADD(SECOND, created_at DIV 1000, CAST(@qd_epoch AS DATETIME)) END;
ALTER TABLE qd_role
    MODIFY COLUMN code VARCHAR(16) NOT NULL COMMENT '角色编码',
    MODIFY COLUMN name VARCHAR(40) NOT NULL COMMENT '角色名称',
    MODIFY COLUMN name_key VARCHAR(120) NOT NULL COMMENT '名称去重键',
    MODIFY COLUMN built_in BOOLEAN NOT NULL DEFAULT FALSE COMMENT '是否内置',
    MODIFY COLUMN created_at DATETIME NOT NULL COMMENT '创建时间',
    COMMENT='业务角色';

-- 部门组织树
ALTER TABLE qd_department
    MODIFY COLUMN created_at VARCHAR(19);
UPDATE qd_department
SET created_at = CASE WHEN created_at IN ('1','2','3','4') THEN CAST(@qd_seed_time AS DATETIME) ELSE TIMESTAMPADD(SECOND, created_at DIV 1000, CAST(@qd_epoch AS DATETIME)) END;
ALTER TABLE qd_department
    MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '部门 ID',
    MODIFY COLUMN name VARCHAR(40) NOT NULL COMMENT '部门名称',
    MODIFY COLUMN name_key VARCHAR(120) NOT NULL COMMENT '名称去重键',
    MODIFY COLUMN created_at DATETIME NOT NULL COMMENT '创建时间',
    MODIFY COLUMN parent_id VARCHAR(36) COMMENT '上级部门 ID（总部为空）',
    COMMENT='部门组织树';

-- 用户部门授权
ALTER TABLE qd_user_department
    MODIFY COLUMN user_id VARCHAR(36) NOT NULL COMMENT '用户 ID',
    MODIFY COLUMN department_id VARCHAR(36) NOT NULL COMMENT '部门 ID',
    COMMENT='用户部门授权';

-- 登录会话
ALTER TABLE qd_session
    MODIFY COLUMN expires_at VARCHAR(19);
UPDATE qd_session
SET expires_at = TIMESTAMPADD(SECOND, expires_at DIV 1000, CAST(@qd_epoch AS DATETIME));
ALTER TABLE qd_session
    MODIFY COLUMN token_hash CHAR(64) NOT NULL COMMENT '令牌 SHA-256 摘要',
    MODIFY COLUMN data_json TEXT NOT NULL COMMENT '会话数据',
    MODIFY COLUMN expires_at DATETIME NOT NULL COMMENT '会话到期时间',
    COMMENT='登录会话';

-- 所有结构与数据转换成功后才推进版本。
UPDATE qd_setting SET setting_value='23' WHERE setting_key='schema-version' AND setting_value='22-to-23';
