-- QA Diamond V27 全量建表，仅用于空库。时间按北京时间存储，精确到秒。
/*! SET @qd_previous_time_zone = @@SESSION.time_zone */;
/*! SET SESSION time_zone = '+08:00' */;

CREATE TABLE qd_user (
    id VARCHAR(36) PRIMARY KEY /*! COMMENT '用户 ID' */,
    username VARCHAR(32) NOT NULL UNIQUE /*! COMMENT '登录账号' */,
    display_name VARCHAR(80) NOT NULL /*! COMMENT '显示姓名' */,
    password_hash VARCHAR(255) NOT NULL /*! COMMENT 'bcrypt 密码哈希' */,
    role_code VARCHAR(16) NOT NULL /*! COMMENT '角色编码' */,
    admin_flag BOOLEAN NOT NULL DEFAULT FALSE /*! COMMENT '是否系统管理员' */,
    enabled BOOLEAN NOT NULL DEFAULT TRUE /*! COMMENT '是否启用' */,
    must_change_password BOOLEAN NOT NULL DEFAULT TRUE /*! COMMENT '是否强制改密' */,
    password_expires_at DATETIME /*! COMMENT '临时密码到期时间' */,
    auth_version BIGINT NOT NULL DEFAULT 1 /*! COMMENT '授权版本' */,
    failed_attempts INT NOT NULL DEFAULT 0 /*! COMMENT '连续登录失败次数' */,
    locked_until DATETIME /*! COMMENT '锁定截止时间' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    updated_at DATETIME NOT NULL /*! COMMENT '更新时间' */
) /*! COMMENT='用户账号' */;

CREATE TABLE qd_source (
    id VARCHAR(36) PRIMARY KEY /*! COMMENT '数据源 ID' */,
    edition VARCHAR(16) NOT NULL /*! COMMENT '云效版本（中心版或区域版）' */,
    base_url VARCHAR(512) NOT NULL /*! COMMENT 'API 地址' */,
    organization_id VARCHAR(128) NOT NULL /*! COMMENT '云效组织 ID' */,
    credential_cipher TEXT NOT NULL /*! COMMENT '访问令牌密文' */,
    config_version BIGINT NOT NULL DEFAULT 1 /*! COMMENT '配置版本' */,
    verified BOOLEAN NOT NULL DEFAULT FALSE /*! COMMENT '是否通过验证' */,
    verified_at DATETIME /*! COMMENT '验证时间' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    UNIQUE (edition, base_url, organization_id)
) /*! COMMENT='云效数据源' */;

CREATE TABLE qd_setting (
    setting_key VARCHAR(80) PRIMARY KEY /*! COMMENT '配置键' */,
    setting_value TEXT NOT NULL /*! COMMENT '配置值' */
) /*! COMMENT='系统配置' */;

CREATE TABLE qd_department (
    id VARCHAR(36) PRIMARY KEY /*! COMMENT '部门 ID' */,
    name VARCHAR(40) NOT NULL /*! COMMENT '部门名称' */,
    name_key VARCHAR(120) NOT NULL UNIQUE /*! COMMENT '名称去重键' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    parent_id VARCHAR(36) /*! COMMENT '上级部门 ID（总部为空）' */,
    CONSTRAINT fk_department_parent FOREIGN KEY (parent_id) REFERENCES qd_department(id)
) /*! COMMENT='部门组织树' */;

CREATE INDEX idx_department_parent ON qd_department(parent_id);

-- 初始组织沿用门户示例，可在系统管理中调整。层级由上级 ID 推导，不限制层数。
INSERT INTO qd_department(id, name, name_key, parent_id, created_at) VALUES
    ('hq', '总部', '总部', NULL, CURRENT_TIMESTAMP),
    ('platform', '通用中台事业群', '通用中台事业群', 'hq', CURRENT_TIMESTAMP),
    ('industry', '行业应用事业群', '行业应用事业群', 'hq', CURRENT_TIMESTAMP),
    ('engineering', '研发效能部', '研发效能部', 'platform', CURRENT_TIMESTAMP);

CREATE TABLE qd_project (
    id VARCHAR(36) PRIMARY KEY /*! COMMENT '项目 ID' */,
    source_id VARCHAR(36) /*! COMMENT '数据源 ID，手工项目为空' */,
    external_id VARCHAR(128) /*! COMMENT '外部项目 ID，手工项目为空' */,
    name VARCHAR(255) NOT NULL /*! COMMENT '项目名称' */,
    code VARCHAR(128) NOT NULL /*! COMMENT '项目编号' */,
    source_status VARCHAR(128) NOT NULL /*! COMMENT '云效项目状态' */,
    source_modified DATETIME /*! COMMENT '云效修改时间' */,
    pipeline_enabled BOOLEAN NOT NULL DEFAULT FALSE /*! COMMENT '是否接入同步' */,
    available BOOLEAN NOT NULL DEFAULT TRUE /*! COMMENT '是否可访问' */,
    onboarding_version BIGINT NOT NULL DEFAULT 1 /*! COMMENT '接入版本' */,
    onboarded_at DATETIME /*! COMMENT '最近接入时间' */,
    synced_at DATETIME /*! COMMENT '最近同步时间，手工项目为空' */,
    requirement_fields_version BIGINT NOT NULL DEFAULT 0 /*! COMMENT '需求字段配置版本' */,
    department_id VARCHAR(36) /*! COMMENT '所属部门 ID，未归属的旧项目为空' */,
    revision INT NOT NULL DEFAULT 1 /*! COMMENT '项目修订号' */,
    updated_at DATETIME /*! COMMENT '项目最近维护时间' */,
    UNIQUE (source_id, external_id),
    CONSTRAINT uk_project_code UNIQUE (code),
    CONSTRAINT uk_project_department_name UNIQUE (department_id, name),
    FOREIGN KEY (source_id) REFERENCES qd_source(id),
    CONSTRAINT fk_project_department FOREIGN KEY (department_id) REFERENCES qd_department(id)
) /*! COMMENT='测试项目' */;

CREATE TABLE qd_user_project (
    user_id VARCHAR(36) NOT NULL /*! COMMENT '用户 ID' */,
    project_id VARCHAR(36) NOT NULL /*! COMMENT '项目 ID' */,
    PRIMARY KEY (user_id, project_id),
    FOREIGN KEY (user_id) REFERENCES qd_user(id),
    FOREIGN KEY (project_id) REFERENCES qd_project(id)
) /*! COMMENT='用户项目授权' */;

CREATE TABLE qd_workitem (
    id VARCHAR(36) PRIMARY KEY /*! COMMENT '工作项 ID' */,
    source_id VARCHAR(36) NOT NULL /*! COMMENT '数据源 ID' */,
    project_id VARCHAR(36) NOT NULL /*! COMMENT '项目 ID' */,
    external_id VARCHAR(128) NOT NULL /*! COMMENT '云效工作项 ID' */,
    category VARCHAR(16) NOT NULL /*! COMMENT '类别（Req、Task、Bug）' */,
    serial_number VARCHAR(128) NOT NULL /*! COMMENT '工作项编号' */,
    subject VARCHAR(1024) NOT NULL /*! COMMENT '标题' */,
    source_status VARCHAR(128) NOT NULL /*! COMMENT '云效状态' */,
    owner_name VARCHAR(255) NOT NULL /*! COMMENT '负责人' */,
    source_modified DATETIME /*! COMMENT '云效修改时间' */,
    content_hash VARCHAR(64) NOT NULL /*! COMMENT '同步内容摘要' */,
    synced_at DATETIME NOT NULL /*! COMMENT '最近同步时间' */,
    relations_synced_at DATETIME /*! COMMENT '关联同步时间' */,
    relations_stale BOOLEAN NOT NULL DEFAULT FALSE /*! COMMENT '关联数据是否过期' */,
    workitem_type_id VARCHAR(128) /*! COMMENT '云效工作项类型 ID' */,
    extra_fields_json LONGTEXT /*! COMMENT '扩展字段值' */,
    frontend_developer TEXT /*! COMMENT '前端开发人员' */,
    backend_developer TEXT /*! COMMENT '后端开发人员' */,
    test_owner TEXT /*! COMMENT '测试负责人' */,
    planned_finish DATE /*! COMMENT '计划完成日期' */,
    first_synced_at DATETIME /*! COMMENT '首次同步时间' */,
    updated_at DATETIME /*! COMMENT '平台更新时间' */,
    priority TEXT /*! COMMENT '优先级' */,
    test_submission_date DATE /*! COMMENT '提测日期' */,
    raw_fields_json LONGTEXT /*! COMMENT '云效原始字段快照' */,
    department_id VARCHAR(36) /*! COMMENT '独立所属部门 ID，空表示所有登录用户可见' */,
    department_revision INT NOT NULL DEFAULT 1 /*! COMMENT '工作项归属修订号' */,
    UNIQUE (source_id, external_id),
    FOREIGN KEY (project_id) REFERENCES qd_project(id),
    CONSTRAINT fk_workitem_department FOREIGN KEY (department_id) REFERENCES qd_department(id)
) /*! COMMENT='工作项（需求、任务、缺陷）' */;

CREATE TABLE qd_relation (
    requirement_id VARCHAR(36) NOT NULL /*! COMMENT '需求 ID' */,
    target_id VARCHAR(36) NOT NULL /*! COMMENT '关联工作项 ID' */,
    relation_type VARCHAR(32) NOT NULL /*! COMMENT '关系（父项、子项或关联项）' */,
    synced_at DATETIME NOT NULL /*! COMMENT '同步时间' */,
    PRIMARY KEY (requirement_id, target_id, relation_type),
    FOREIGN KEY (requirement_id) REFERENCES qd_workitem(id),
    FOREIGN KEY (target_id) REFERENCES qd_workitem(id)
) /*! COMMENT='工作项关联' */;

CREATE TABLE qd_job (
    id VARCHAR(36) PRIMARY KEY /*! COMMENT '任务 ID' */,
    name VARCHAR(128) NOT NULL /*! COMMENT '任务名称' */,
    kind VARCHAR(16) NOT NULL /*! COMMENT '任务类别' */,
    sync_mode VARCHAR(16) NOT NULL /*! COMMENT '同步模式' */,
    selected_projects TEXT NOT NULL /*! COMMENT '指定项目 ID 列表' */,
    cron_expression VARCHAR(120) NOT NULL /*! COMMENT 'Cron 表达式（北京时间）' */,
    enabled BOOLEAN NOT NULL DEFAULT TRUE /*! COMMENT '是否启用调度' */,
    page_size INT NOT NULL DEFAULT 200 /*! COMMENT '每页记录数' */,
    config_version BIGINT NOT NULL DEFAULT 1 /*! COMMENT '配置版本' */,
    updated_at DATETIME NOT NULL /*! COMMENT '更新时间' */,
    updated_after VARCHAR(40) NOT NULL DEFAULT 'LAST_7_DAYS' /*! COMMENT '需求修改时间筛选规则' */
) /*! COMMENT='历史同步任务配置' */;

CREATE TABLE qd_checkpoint (
    project_id VARCHAR(36) NOT NULL /*! COMMENT '项目 ID' */,
    data_type VARCHAR(16) NOT NULL /*! COMMENT '同步数据类型' */,
    scope_version BIGINT NOT NULL /*! COMMENT '同步范围版本' */,
    watermark DATETIME NOT NULL /*! COMMENT '上次同步截止时间' */,
    requirement_fields_version BIGINT NOT NULL DEFAULT 0 /*! COMMENT '已同步的需求字段版本' */,
    PRIMARY KEY (project_id, data_type),
    FOREIGN KEY (project_id) REFERENCES qd_project(id)
) /*! COMMENT='同步检查点' */;

CREATE TABLE qd_run (
    id VARCHAR(36) PRIMARY KEY /*! COMMENT '执行 ID' */,
    batch_id VARCHAR(36) NOT NULL /*! COMMENT '批次 ID' */,
    job_id VARCHAR(36) NOT NULL /*! COMMENT '任务 ID' */,
    source_id VARCHAR(36) /*! COMMENT '数据源 ID' */,
    retry_of VARCHAR(36) /*! COMMENT '重试前的执行 ID' */,
    trigger_type VARCHAR(16) NOT NULL /*! COMMENT '触发方式' */,
    status VARCHAR(24) NOT NULL /*! COMMENT '执行状态' */,
    config_snapshot TEXT NOT NULL /*! COMMENT '配置快照' */,
    scope_snapshot TEXT NOT NULL /*! COMMENT '执行范围快照' */,
    started_at DATETIME NOT NULL /*! COMMENT '开始时间' */,
    ended_at DATETIME /*! COMMENT '结束时间' */,
    message VARCHAR(1024) NOT NULL /*! COMMENT '执行结果说明' */,
    read_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '读取数' */,
    created_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '新增数' */,
    updated_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '更新数' */,
    unchanged_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '未变更数' */,
    failed_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '失败数' */,
    skipped_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '跳过数' */,
    start_order INT NOT NULL DEFAULT 0 /*! COMMENT '同秒启动顺序' */,
    FOREIGN KEY (job_id) REFERENCES qd_job(id)
) /*! COMMENT='同步执行记录' */;

CREATE TABLE qd_run_project (
    id VARCHAR(36) PRIMARY KEY /*! COMMENT '明细 ID' */,
    run_id VARCHAR(36) NOT NULL /*! COMMENT '执行 ID' */,
    project_id VARCHAR(36) /*! COMMENT '项目 ID' */,
    project_name VARCHAR(255) NOT NULL /*! COMMENT '执行时的项目名称' */,
    status VARCHAR(24) NOT NULL /*! COMMENT '执行状态' */,
    page_count INT NOT NULL DEFAULT 0 /*! COMMENT '已处理页数' */,
    segment_count INT NOT NULL DEFAULT 0 /*! COMMENT '查询分段数' */,
    last_page INT NOT NULL DEFAULT 0 /*! COMMENT '最近处理页码' */,
    read_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '读取数' */,
    created_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '新增数' */,
    updated_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '更新数' */,
    unchanged_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '未变更数' */,
    failed_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '失败数' */,
    task_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '关联任务数' */,
    bug_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '关联缺陷数' */,
    relation_count BIGINT NOT NULL DEFAULT 0 /*! COMMENT '关联关系数' */,
    watermark_before DATETIME /*! COMMENT '执行前同步截止时间' */,
    watermark_after DATETIME /*! COMMENT '执行后同步截止时间' */,
    window_start DATETIME /*! COMMENT '同步窗口开始时间' */,
    window_end DATETIME /*! COMMENT '同步窗口结束时间' */,
    baseline BOOLEAN NOT NULL DEFAULT FALSE /*! COMMENT '是否建立完整基线' */,
    strategy VARCHAR(64) NOT NULL /*! COMMENT '采集策略' */,
    message VARCHAR(1024) NOT NULL /*! COMMENT '执行结果说明' */,
    FOREIGN KEY (run_id) REFERENCES qd_run(id)
) /*! COMMENT='项目同步执行明细' */;

CREATE TABLE qd_run_log (
    id VARCHAR(36) PRIMARY KEY /*! COMMENT '日志 ID' */,
    run_id VARCHAR(36) NOT NULL /*! COMMENT '执行 ID' */,
    project_id VARCHAR(36) /*! COMMENT '项目 ID' */,
    logged_at DATETIME NOT NULL /*! COMMENT '记录时间' */,
    level_code VARCHAR(16) NOT NULL /*! COMMENT '日志级别' */,
    message VARCHAR(1024) NOT NULL /*! COMMENT '日志内容' */,
    log_order INT NOT NULL DEFAULT 0 /*! COMMENT '同秒日志顺序' */,
    FOREIGN KEY (run_id) REFERENCES qd_run(id)
) /*! COMMENT='同步执行日志' */;

CREATE TABLE qd_execution_lock (
    lock_name VARCHAR(128) PRIMARY KEY /*! COMMENT '锁名称' */,
    owner_id VARCHAR(36) NOT NULL /*! COMMENT '持有者 ID' */,
    expires_at DATETIME /*! COMMENT '到期时间（空表示已释放）' */
) /*! COMMENT='同步任务执行锁' */;

CREATE TABLE qd_audit (
    id VARCHAR(36) PRIMARY KEY /*! COMMENT '审计 ID' */,
    actor_id VARCHAR(36) /*! COMMENT '操作用户 ID' */,
    action_code VARCHAR(64) NOT NULL /*! COMMENT '操作编码' */,
    target_id VARCHAR(128) NOT NULL /*! COMMENT '操作对象 ID' */,
    created_at DATETIME NOT NULL /*! COMMENT '操作时间' */
) /*! COMMENT='操作审计' */;

CREATE TABLE qd_connector (
    connector_key VARCHAR(32) PRIMARY KEY /*! COMMENT '连接器标识' */,
    source_id VARCHAR(36) /*! COMMENT '数据源 ID' */,
    app_id VARCHAR(128) /*! COMMENT '飞书应用 ID' */,
    table_type VARCHAR(16) /*! COMMENT '旧版文档类型' */,
    document_token VARCHAR(128) /*! COMMENT '旧版文档标识' */,
    table_id VARCHAR(128) /*! COMMENT '旧版数据表 ID' */,
    credential_cipher TEXT /*! COMMENT '凭据密文' */,
    version BIGINT NOT NULL DEFAULT 0 /*! COMMENT '配置版本' */,
    verified_at DATETIME /*! COMMENT '验证时间' */,
    credentials_version BIGINT NOT NULL DEFAULT 0 /*! COMMENT '凭据版本' */
) /*! COMMENT='连接器配置' */;

CREATE TABLE qd_connector_mapping (
    id VARCHAR(36) PRIMARY KEY /*! COMMENT '映射 ID' */,
    provider VARCHAR(16) NOT NULL /*! COMMENT '提供方标识' */,
    name VARCHAR(128) NOT NULL /*! COMMENT '映射名称' */,
    source_object VARCHAR(128) NOT NULL /*! COMMENT '源对象' */,
    target_object VARCHAR(128) NOT NULL /*! COMMENT '目标对象' */,
    fields_json TEXT NOT NULL /*! COMMENT '字段映射规则' */,
    revision BIGINT NOT NULL DEFAULT 0 /*! COMMENT '配置版本' */,
    updated_at DATETIME NOT NULL /*! COMMENT '更新时间' */
) /*! COMMENT='连接器字段映射' */;

CREATE TABLE qd_feishu_requirement_snapshot (
    dataset_key VARCHAR(32) PRIMARY KEY /*! COMMENT '数据集标识' */,
    snapshot_id VARCHAR(36) NOT NULL /*! COMMENT '快照 ID' */,
    connector_revision BIGINT NOT NULL /*! COMMENT '连接器版本' */,
    app_id VARCHAR(128) NOT NULL /*! COMMENT '飞书应用 ID' */,
    document_token VARCHAR(128) NOT NULL /*! COMMENT '文档标识' */,
    table_id VARCHAR(128) NOT NULL /*! COMMENT '数据表 ID' */,
    fields_json LONGTEXT NOT NULL /*! COMMENT '采集字段列表' */,
    record_count BIGINT NOT NULL /*! COMMENT '记录数' */,
    synced_at DATETIME NOT NULL /*! COMMENT '同步时间' */
) /*! COMMENT='飞书需求快照' */;

CREATE TABLE qd_feishu_requirement (
    snapshot_id VARCHAR(36) NOT NULL /*! COMMENT '快照 ID' */,
    record_id VARCHAR(128) NOT NULL /*! COMMENT '飞书记录 ID' */,
    record_index BIGINT NOT NULL /*! COMMENT '记录序号' */,
    data_json LONGTEXT NOT NULL /*! COMMENT '记录字段值' */,
    PRIMARY KEY (snapshot_id, record_id)
) /*! COMMENT='飞书需求快照明细' */;

CREATE TABLE qd_feishu_requirement_mapping (
    connector_key VARCHAR(32) PRIMARY KEY /*! COMMENT '连接器标识' */,
    connector_revision BIGINT NOT NULL /*! COMMENT '连接器版本' */,
    app_id VARCHAR(128) NOT NULL /*! COMMENT '飞书应用 ID' */,
    document_token VARCHAR(128) NOT NULL /*! COMMENT '文档标识' */,
    table_id VARCHAR(128) NOT NULL /*! COMMENT '数据表 ID' */,
    schema_json LONGTEXT NOT NULL /*! COMMENT '字段结构快照' */,
    schema_hash VARCHAR(64) NOT NULL /*! COMMENT '字段结构摘要' */,
    mapping_json LONGTEXT NOT NULL /*! COMMENT '需求字段映射' */,
    revision BIGINT NOT NULL /*! COMMENT '配置版本' */,
    fetched_at DATETIME NOT NULL /*! COMMENT '表结构获取时间' */
) /*! COMMENT='飞书单文档需求映射' */;

CREATE TABLE qd_feishu_document (
    document_token VARBINARY(128) PRIMARY KEY /*! COMMENT '文档标识' */,
    name VARCHAR(128) NOT NULL /*! COMMENT '文档名称' */,
    table_type VARCHAR(16) NOT NULL /*! COMMENT '文档类型（多维表格或电子表格）' */,
    default_table_id VARCHAR(128) NOT NULL /*! COMMENT '默认数据表 ID' */,
    sort_order INT NOT NULL /*! COMMENT '显示顺序' */
) /*! COMMENT='飞书文档配置' */;

CREATE TABLE qd_feishu_table_mapping (
    document_token VARBINARY(128) NOT NULL /*! COMMENT '文档标识' */,
    table_id VARBINARY(128) NOT NULL /*! COMMENT '数据表 ID' */,
    credentials_revision BIGINT NOT NULL /*! COMMENT '凭据版本（-1 待验证）' */,
    schema_json LONGTEXT NOT NULL /*! COMMENT '字段结构快照' */,
    schema_hash VARCHAR(64) NOT NULL /*! COMMENT '字段结构摘要' */,
    mapping_json LONGTEXT NOT NULL /*! COMMENT '需求字段映射' */,
    revision BIGINT NOT NULL /*! COMMENT '配置版本' */,
    fetched_at DATETIME NOT NULL /*! COMMENT '表结构获取时间' */,
    display_fields_json LONGTEXT /*! COMMENT '选定展示列' */,
    PRIMARY KEY (document_token, table_id)
) /*! COMMENT='飞书数据表字段映射' */;

CREATE TABLE qd_requirement_field_config (
    project_id VARCHAR(36) NOT NULL /*! COMMENT '项目 ID' */,
    workitem_type_id VARCHAR(128) NOT NULL /*! COMMENT '云效需求类型 ID' */,
    fields_json LONGTEXT NOT NULL /*! COMMENT '采集及展示字段' */,
    revision BIGINT NOT NULL /*! COMMENT '配置版本' */,
    PRIMARY KEY (project_id, workitem_type_id),
    FOREIGN KEY (project_id) REFERENCES qd_project(id)
) /*! COMMENT='需求扩展字段配置' */;

CREATE TABLE qd_yunxiao_feishu_mapping (
    project_id VARCHAR(36) NOT NULL /*! COMMENT '项目 ID' */,
    workitem_type_id VARBINARY(128) NOT NULL /*! COMMENT '云效工作项类型 ID' */,
    document_token VARBINARY(128) NOT NULL /*! COMMENT '飞书文档标识' */,
    table_id VARBINARY(128) NOT NULL /*! COMMENT '飞书数据表 ID' */,
    source_revision BIGINT NOT NULL /*! COMMENT '云效字段目录版本' */,
    source_schema_json LONGTEXT NOT NULL /*! COMMENT '云效字段目录快照' */,
    source_schema_hash VARCHAR(64) NOT NULL /*! COMMENT '云效字段结构摘要' */,
    mapping_json LONGTEXT NOT NULL /*! COMMENT '字段映射规则' */,
    revision BIGINT NOT NULL /*! COMMENT '配置版本' */,
    fetched_at DATETIME NOT NULL /*! COMMENT '字段目录获取时间' */,
    PRIMARY KEY (project_id, workitem_type_id, document_token, table_id),
    FOREIGN KEY (project_id) REFERENCES qd_project(id)
) /*! COMMENT='云效与飞书字段映射' */;

CREATE TABLE qd_requirement_list_preference (
    user_id VARCHAR(36) NOT NULL /*! COMMENT '用户 ID' */,
    project_scope VARCHAR(36) NOT NULL /*! COMMENT '项目 ID（空串表示全部）' */,
    visible_keys_json LONGTEXT NOT NULL /*! COMMENT '可见列标识列表' */,
    view_key VARCHAR(8) NOT NULL DEFAULT 'all' /*! COMMENT '视图（all 全部、follow 跟进）' */,
    PRIMARY KEY (user_id, project_scope, view_key),
    FOREIGN KEY (user_id) REFERENCES qd_user(id) ON DELETE CASCADE
) /*! COMMENT='需求列表展示偏好' */;

CREATE TABLE qd_requirement_follow_query (
    user_id VARCHAR(36) NOT NULL /*! COMMENT '用户 ID' */,
    project_scope VARCHAR(36) NOT NULL /*! COMMENT '项目 ID（空串表示全部）' */,
    filters_json LONGTEXT NOT NULL /*! COMMENT '筛选条件' */,
    PRIMARY KEY (user_id, project_scope),
    FOREIGN KEY (user_id) REFERENCES qd_user(id) ON DELETE CASCADE
) /*! COMMENT='任务跟进筛选条件' */;

CREATE TABLE qd_unavailable_relation (
    requirement_id VARCHAR(36) NOT NULL /*! COMMENT '需求 ID' */,
    target_external_id VARCHAR(128) NOT NULL /*! COMMENT '关联云效工作项 ID' */,
    relation_type VARCHAR(32) NOT NULL /*! COMMENT '关联类型' */,
    resource_type VARCHAR(16) NOT NULL /*! COMMENT '云效资源类型' */,
    subject VARCHAR(1024) /*! COMMENT '可见标题' */,
    serial_number VARCHAR(128) /*! COMMENT '可见编号' */,
    error_code VARCHAR(80) NOT NULL /*! COMMENT '云效错误码' */,
    synced_at DATETIME NOT NULL /*! COMMENT '最近同步时间' */,
    PRIMARY KEY (requirement_id, target_external_id, relation_type),
    FOREIGN KEY (requirement_id) REFERENCES qd_workitem(id)
) /*! COMMENT='无权查看的工作项关联' */;

CREATE TABLE qd_project_scope (
    project_id VARCHAR(36) PRIMARY KEY /*! COMMENT '项目 ID' */,
    business_visible BOOLEAN NOT NULL /*! COMMENT '业务列表是否可见' */,
    default_eligible BOOLEAN NOT NULL /*! COMMENT '是否可作为默认项目' */,
    FOREIGN KEY (project_id) REFERENCES qd_project(id)
) /*! COMMENT='项目可见范围' */;

CREATE TABLE qd_feishu_requirement_export (
    id VARCHAR(36) PRIMARY KEY /*! COMMENT '写入任务 ID' */,
    actor_id VARCHAR(36) NOT NULL /*! COMMENT '发起用户 ID' */,
    document_token VARCHAR(128) NOT NULL /*! COMMENT '目标文档标识' */,
    table_id VARCHAR(128) NOT NULL /*! COMMENT '目标数据表 ID' */,
    target_name VARCHAR(128) NOT NULL /*! COMMENT '目标文档名称' */,
    project_id VARCHAR(36) NOT NULL /*! COMMENT '项目 ID（空串表示全部）' */,
    connector_revision BIGINT NOT NULL /*! COMMENT '提交时的连接器版本' */,
    status VARCHAR(16) NOT NULL /*! COMMENT '任务状态' */,
    total INT NOT NULL DEFAULT 0 /*! COMMENT '计划写入数' */,
    created_count INT NOT NULL DEFAULT 0 /*! COMMENT '已新增记录数' */,
    updated_count INT NOT NULL DEFAULT 0 /*! COMMENT '已更新记录数' */,
    added_fields_json LONGTEXT NOT NULL /*! COMMENT '新增列名列表' */,
    error_message VARCHAR(1024) NOT NULL DEFAULT '' /*! COMMENT '失败原因' */,
    created_at DATETIME NOT NULL /*! COMMENT '提交时间' */,
    started_at DATETIME /*! COMMENT '开始时间' */,
    finished_at DATETIME /*! COMMENT '结束时间' */,
    submit_order INT NOT NULL DEFAULT 0 /*! COMMENT '同秒提交顺序' */
) /*! COMMENT='飞书需求写入任务' */;

CREATE INDEX idx_workitem_project ON qd_workitem(project_id, category);
CREATE INDEX idx_run_job ON qd_run(job_id, started_at, start_order);
CREATE INDEX idx_run_log ON qd_run_log(run_id, logged_at, log_order);
CREATE INDEX idx_connector_mapping_provider ON qd_connector_mapping(provider, updated_at);
CREATE INDEX idx_feishu_requirement_page ON qd_feishu_requirement(snapshot_id, record_index);
CREATE INDEX idx_workitem_planned_finish ON qd_workitem(project_id, category, planned_finish);
CREATE INDEX idx_workitem_project_status ON qd_workitem(project_id, category, source_status);
CREATE INDEX idx_workitem_department ON qd_workitem(department_id, category, source_modified, id);
CREATE INDEX idx_feishu_export_status ON qd_feishu_requirement_export(status);
CREATE INDEX idx_feishu_export_actor_time ON qd_feishu_requirement_export(actor_id, created_at, submit_order);

INSERT INTO qd_connector (connector_key) VALUES ('feishu');

CREATE TABLE qd_role (
    code VARCHAR(16) PRIMARY KEY /*! COMMENT '角色编码' */,
    name VARCHAR(40) NOT NULL /*! COMMENT '角色名称' */,
    name_key VARCHAR(120) NOT NULL UNIQUE /*! COMMENT '名称去重键' */,
    built_in BOOLEAN NOT NULL DEFAULT FALSE /*! COMMENT '是否内置' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    eval_permissions JSON /*! COMMENT '评测操作权限集合，空表示无附加权限' */,
    revision INT NOT NULL DEFAULT 1 /*! COMMENT '角色修订号' */
) /*! COMMENT='业务角色' */;

INSERT INTO qd_role(code, name, name_key, built_in, created_at) VALUES
    ('DEV', '研发', '研发', TRUE, CURRENT_TIMESTAMP),
    ('QA', '测试', '测试', TRUE, CURRENT_TIMESTAMP),
    ('PM', '产品', '产品', TRUE, CURRENT_TIMESTAMP);

CREATE TABLE qd_user_department (
    user_id VARCHAR(36) NOT NULL /*! COMMENT '用户 ID' */,
    department_id VARCHAR(36) NOT NULL /*! COMMENT '部门 ID' */,
    PRIMARY KEY (user_id, department_id),
    FOREIGN KEY (user_id) REFERENCES qd_user(id),
    FOREIGN KEY (department_id) REFERENCES qd_department(id)
) /*! COMMENT='用户部门授权' */;

CREATE TABLE qd_session (
    token_hash CHAR(64) PRIMARY KEY /*! COMMENT '令牌 SHA-256 摘要' */,
    data_json TEXT NOT NULL /*! COMMENT '会话数据' */,
    expires_at DATETIME NOT NULL /*! COMMENT '会话到期时间' */
) /*! COMMENT='登录会话' */;

CREATE INDEX idx_session_expiration ON qd_session(expires_at);

CREATE TABLE qd_business_line (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '业务线 ID' */,
    department_id VARCHAR(36) NOT NULL /*! COMMENT '所属部门 ID' */,
    name VARCHAR(60) NOT NULL /*! COMMENT '业务线名称' */,
    name_key VARCHAR(180) NOT NULL /*! COMMENT '名称去重键' */,
    revision INT NOT NULL /*! COMMENT '业务线版本' */,
    UNIQUE (department_id, name_key),
    FOREIGN KEY (department_id) REFERENCES qd_department(id)
) /*! ENGINE=InnoDB COMMENT='部门业务线' */;

CREATE TABLE qd_api_environment (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '环境 ID' */,
    business_line_id VARCHAR(36) NOT NULL /*! COMMENT '所属业务线 ID' */,
    name VARCHAR(40) NOT NULL /*! COMMENT '环境名称' */,
    name_key VARCHAR(120) NOT NULL /*! COMMENT '名称去重键' */,
    base_url VARCHAR(500) NOT NULL /*! COMMENT '环境公共前置 URL' */,
    timeout_ms INT NOT NULL /*! COMMENT '请求超时（毫秒）' */,
    variables_json JSON NOT NULL /*! COMMENT '环境公共参数键值对象' */,
    revision INT NOT NULL /*! COMMENT '环境版本' */,
    created_by VARCHAR(36) NOT NULL /*! COMMENT '创建用户 ID' */,
    updated_at DATETIME NOT NULL /*! COMMENT '更新时间' */,
    service_configs_json JSON NOT NULL /*! COMMENT '按服务 ID 保存的专属前置 URL 与参数' */,
    UNIQUE (business_line_id, name_key),
    FOREIGN KEY (business_line_id) REFERENCES qd_business_line(id),
    FOREIGN KEY (created_by) REFERENCES qd_user(id)
) /*! ENGINE=InnoDB COMMENT='接口自动化环境' */;

CREATE INDEX idx_api_environment_creator ON qd_api_environment(created_by);

CREATE TABLE qd_business_service (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '服务 ID' */,
    business_line_id VARCHAR(36) NOT NULL /*! COMMENT '所属业务线 ID' */,
    name VARCHAR(60) NOT NULL /*! COMMENT '服务名称' */,
    name_key VARCHAR(180) NOT NULL /*! COMMENT '名称去重键' */,
    revision INT NOT NULL /*! COMMENT '服务修订号' */,
    UNIQUE (business_line_id, name_key),
    FOREIGN KEY (business_line_id) REFERENCES qd_business_line(id)
) /*! ENGINE=InnoDB COMMENT='业务线服务' */;

CREATE TABLE qd_api_case (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '用例 ID' */,
    business_line_id VARCHAR(36) NOT NULL /*! COMMENT '所属业务线 ID' */,
    name VARCHAR(80) NOT NULL /*! COMMENT '用例名称' */,
    name_key VARCHAR(240) NOT NULL /*! COMMENT '名称去重键' */,
    active_version_no INT /*! COMMENT '当前生效版本号，首次发布前为空' */,
    revision INT NOT NULL /*! COMMENT '用例修订号' */,
    created_by VARCHAR(36) NOT NULL /*! COMMENT '首次创建用户 ID' */,
    updated_at DATETIME NOT NULL /*! COMMENT '用例变更时间' */,
    UNIQUE (business_line_id, name_key),
    FOREIGN KEY (business_line_id) REFERENCES qd_business_line(id),
    FOREIGN KEY (created_by) REFERENCES qd_user(id)
) /*! ENGINE=InnoDB COMMENT='接口用例' */;

CREATE INDEX idx_api_case_creator ON qd_api_case(created_by);
CREATE INDEX idx_api_case_line_time ON qd_api_case(business_line_id, updated_at, id);

CREATE TABLE qd_api_case_version (
    case_id VARCHAR(36) NOT NULL /*! COMMENT '所属用例 ID' */,
    version_no INT NOT NULL /*! COMMENT '用例内递增版本号' */,
    service_id VARCHAR(36) NOT NULL /*! COMMENT '所属服务 ID' */,
    template_json JSON NOT NULL /*! COMMENT '请求模板、参数默认值和预期状态码' */,
    stage VARCHAR(16) NOT NULL /*! COMMENT '草稿、待评审、驳回、评审通过或已发布' */,
    author_id VARCHAR(36) NOT NULL /*! COMMENT '版本作者 ID' */,
    review_log_json JSON NOT NULL /*! COMMENT '按时间顺序追加的评审发布记录' */,
    created_at DATETIME NOT NULL /*! COMMENT '版本创建时间' */,
    updated_at DATETIME NOT NULL /*! COMMENT '版本变更时间' */,
    published_at DATETIME /*! COMMENT '发布时间，未发布时为空' */,
    PRIMARY KEY (case_id, version_no),
    FOREIGN KEY (case_id) REFERENCES qd_api_case(id),
    FOREIGN KEY (service_id) REFERENCES qd_business_service(id),
    FOREIGN KEY (author_id) REFERENCES qd_user(id),
    CONSTRAINT chk_api_case_version_stage CHECK (
        (stage IN ('DRAFT', 'IN_REVIEW', 'REJECTED', 'APPROVED') AND published_at IS NULL)
        OR (stage='PUBLISHED' AND published_at IS NOT NULL)
    )
) /*! ENGINE=InnoDB COMMENT='接口用例版本与评审轨迹' */;

CREATE INDEX idx_api_version_service ON qd_api_case_version(service_id, case_id);
CREATE INDEX idx_api_version_author ON qd_api_case_version(author_id);
CREATE INDEX idx_api_version_stage ON qd_api_case_version(case_id, stage);

CREATE TABLE qd_api_scene (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '场景 ID' */,
    business_line_id VARCHAR(36) NOT NULL /*! COMMENT '所属业务线 ID' */,
    name VARCHAR(80) NOT NULL /*! COMMENT '场景名称' */,
    name_key VARCHAR(240) NOT NULL /*! COMMENT '名称去重键' */,
    case_ids_json JSON NOT NULL /*! COMMENT '按执行顺序保存的同线用例 ID 列表' */,
    revision INT NOT NULL /*! COMMENT '场景版本' */,
    created_by VARCHAR(36) NOT NULL /*! COMMENT '创建用户 ID' */,
    updated_at DATETIME NOT NULL /*! COMMENT '更新时间' */,
    UNIQUE (business_line_id, name_key),
    FOREIGN KEY (business_line_id) REFERENCES qd_business_line(id),
    FOREIGN KEY (created_by) REFERENCES qd_user(id)
) /*! ENGINE=InnoDB COMMENT='接口自动化场景' */;

CREATE INDEX idx_api_scene_creator ON qd_api_scene(created_by);
CREATE INDEX idx_api_scene_line_time ON qd_api_scene(business_line_id, updated_at, id);

CREATE TABLE qd_api_report (
    id VARCHAR(36) NOT NULL UNIQUE /*! COMMENT '报告 ID' */,
    request_id VARCHAR(36) NOT NULL /*! COMMENT '执行人提交的启动请求 ID' */,
    department_id VARCHAR(36) NOT NULL /*! COMMENT '执行时所属部门 ID' */,
    business_line_id VARCHAR(36) NOT NULL /*! COMMENT '执行时所属业务线 ID' */,
    scene_id VARCHAR(36) /*! COMMENT '场景 ID（场景删除后为空）' */,
    environment_id VARCHAR(36) /*! COMMENT '环境 ID（环境删除后为空）' */,
    scene_revision INT NOT NULL /*! COMMENT '执行时场景版本' */,
    environment_revision INT NOT NULL /*! COMMENT '执行时环境版本' */,
    run_order INTEGER /*! UNSIGNED */ NOT NULL /*! AUTO_INCREMENT */ PRIMARY KEY /*! COMMENT '执行全局流水号' */,
    actor_id VARCHAR(36) NOT NULL /*! COMMENT '执行用户 ID' */,
    state VARCHAR(16) NOT NULL /*! COMMENT '执行状态，超时中断由截止时间判定' */,
    case_count INT NOT NULL /*! COMMENT '启动时的用例总数' */,
    passed_count INT /*! COMMENT '通过用例数，未完成时为空' */,
    snapshot_json JSON NOT NULL /*! COMMENT '归属、用例版本和执行结果脱敏快照' */,
    started_at DATETIME NOT NULL /*! COMMENT '执行开始时间' */,
    finished_at DATETIME /*! COMMENT '执行完成或主动停止时间' */,
    expires_at DATETIME NOT NULL /*! COMMENT '回执截止时间' */,
    UNIQUE (actor_id, request_id),
    FOREIGN KEY (department_id) REFERENCES qd_department(id),
    FOREIGN KEY (business_line_id) REFERENCES qd_business_line(id),
    FOREIGN KEY (scene_id) REFERENCES qd_api_scene(id) ON DELETE SET NULL,
    FOREIGN KEY (environment_id) REFERENCES qd_api_environment(id) ON DELETE SET NULL,
    FOREIGN KEY (actor_id) REFERENCES qd_user(id),
    CONSTRAINT chk_api_report_count CHECK (case_count BETWEEN 1 AND 30),
    CONSTRAINT chk_api_report_state CHECK (
        (state='RUNNING' AND finished_at IS NULL AND passed_count IS NULL)
        OR (state='STOPPED' AND finished_at IS NOT NULL AND passed_count IS NULL)
        OR (state='COMPLETED' AND finished_at IS NOT NULL AND passed_count IS NOT NULL
            AND passed_count BETWEEN 0 AND case_count)
    )
) /*! ENGINE=InnoDB COMMENT='接口自动化执行记录与报告' */;

CREATE INDEX idx_api_report_department_time ON qd_api_report(department_id, business_line_id, started_at, run_order);
CREATE INDEX idx_api_report_line ON qd_api_report(business_line_id);
CREATE INDEX idx_api_report_environment ON qd_api_report(environment_id, started_at, run_order);
CREATE INDEX idx_api_report_latest ON qd_api_report(scene_id, environment_id, scene_revision, environment_revision, run_order);

CREATE TABLE qd_dict_item (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '系统字典项 ID' */,
    type VARCHAR(40) NOT NULL /*! COMMENT '字典类型' */,
    code VARCHAR(16) NOT NULL /*! COMMENT '稳定编码' */,
    label VARCHAR(40) NOT NULL /*! COMMENT '显示名称' */,
    sort_order INT NOT NULL DEFAULT 0 /*! COMMENT '排序值' */,
    enabled BOOLEAN NOT NULL DEFAULT 1 /*! COMMENT '是否启用' */,
    revision INT NOT NULL DEFAULT 1 /*! COMMENT '并发修订号' */,
    updated_by VARCHAR(36) /*! COMMENT '维护人 ID' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    updated_at DATETIME NOT NULL /*! COMMENT '更新时间' */,
    UNIQUE (type, code),
    UNIQUE (type, label),
    FOREIGN KEY (updated_by) REFERENCES qd_user(id),
    CONSTRAINT chk_dict_sort_order CHECK (sort_order BETWEEN 0 AND 999)
) /*! ENGINE=InnoDB COMMENT='系统字典项' */;

CREATE INDEX idx_dict_item_type ON qd_dict_item(type, enabled, sort_order, code);
CREATE INDEX idx_dict_item_updated_by ON qd_dict_item(updated_by);

CREATE TABLE qd_eval_agent (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '稳定 Agent 标识 ID' */,
    agent_key VARCHAR(80) NOT NULL /*! COMMENT '部门内智能体标识' */,
    name VARCHAR(120) NOT NULL /*! COMMENT '名称' */,
    owner_id VARCHAR(36) NOT NULL /*! COMMENT '负责用户 ID' */,
    enabled BOOLEAN NOT NULL DEFAULT 1 /*! COMMENT '是否启用' */,
    revision INT NOT NULL DEFAULT 1 /*! COMMENT '并发修订号' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    updated_at DATETIME NOT NULL /*! COMMENT '更新时间' */,
    department_id VARCHAR(36) NOT NULL /*! COMMENT '所属部门 ID' */,
    CONSTRAINT uk_eval_agent_department UNIQUE (department_id, agent_key),
    CONSTRAINT qd_eval_agent_ibfk_2 FOREIGN KEY (owner_id) REFERENCES qd_user(id),
    CONSTRAINT fk_eval_agent_department FOREIGN KEY (department_id) REFERENCES qd_department(id)
) /*! ENGINE=InnoDB COMMENT='稳定 Agent 标识' */;

CREATE INDEX idx_eval_agent_owner ON qd_eval_agent(owner_id);

CREATE TABLE qd_eval_revision (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '版本资产 ID' */,
    agent_id VARCHAR(36) /*! COMMENT '智能体 ID' */,
    kind VARCHAR(24) NOT NULL /*! COMMENT '资产类型' */,
    asset_key VARCHAR(160) NOT NULL /*! COMMENT '含归属范围的资产稳定标识' */,
    version_no INT NOT NULL /*! COMMENT '资产内部版本序号' */,
    title VARCHAR(200) NOT NULL /*! COMMENT '版本标题' */,
    stage VARCHAR(24) NOT NULL /*! COMMENT '版本评审及使用状态' */,
    source_group VARCHAR(128) /*! COMMENT '同源数据组' */,
    usage_code VARCHAR(24) /*! COMMENT '用途编码' */,
    schema_version VARCHAR(16) NOT NULL /*! COMMENT '数据结构版本' */,
    body_json JSON NOT NULL /*! COMMENT '版本正文' */,
    content_hash CHAR(64) NOT NULL /*! COMMENT '内容摘要' */,
    valid_until DATETIME /*! COMMENT '有效期截止时间' */,
    revision INT NOT NULL DEFAULT 1 /*! COMMENT '并发修订号' */,
    created_by VARCHAR(36) NOT NULL /*! COMMENT '创建人 ID' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    updated_at DATETIME NOT NULL /*! COMMENT '更新时间' */,
    department_id VARCHAR(36) NOT NULL /*! COMMENT '所属部门 ID' */,
    CONSTRAINT uk_eval_revision_department UNIQUE (department_id, kind, asset_key, version_no),
    CONSTRAINT qd_eval_revision_ibfk_2 FOREIGN KEY (agent_id) REFERENCES qd_eval_agent(id),
    CONSTRAINT qd_eval_revision_ibfk_3 FOREIGN KEY (created_by) REFERENCES qd_user(id),
    CONSTRAINT fk_eval_revision_department FOREIGN KEY (department_id) REFERENCES qd_department(id)
) /*! ENGINE=InnoDB COMMENT='版本资产' */;

CREATE INDEX idx_eval_revision_agent ON qd_eval_revision(agent_id, kind, stage);
CREATE INDEX idx_eval_revision_created_by ON qd_eval_revision(created_by);
CREATE INDEX idx_eval_revision_department ON qd_eval_revision(department_id, source_group, usage_code);

CREATE TABLE qd_eval_link (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '版本依赖 ID' */,
    from_revision_id VARCHAR(36) NOT NULL /*! COMMENT '引用方版本 ID' */,
    relation VARCHAR(32) NOT NULL /*! COMMENT '依赖关系类型' */,
    to_revision_id VARCHAR(36) NOT NULL /*! COMMENT '被引用版本 ID' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    UNIQUE (from_revision_id, relation, to_revision_id),
    FOREIGN KEY (from_revision_id) REFERENCES qd_eval_revision(id),
    FOREIGN KEY (to_revision_id) REFERENCES qd_eval_revision(id)
) /*! ENGINE=InnoDB COMMENT='版本依赖' */;

CREATE INDEX idx_eval_link_to_revision ON qd_eval_link(to_revision_id, relation);

CREATE TABLE qd_eval_batch (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '冻结子批 ID' */,
    plan_revision_id VARCHAR(36) NOT NULL /*! COMMENT '评测计划版本 ID' */,
    agent_id VARCHAR(36) NOT NULL /*! COMMENT '智能体 ID' */,
    build_revision_id VARCHAR(36) /*! COMMENT '在线运行的智能体版本快照 ID' */,
    env_revision_id VARCHAR(36) /*! COMMENT '在线环境版本 ID' */,
    mode VARCHAR(16) NOT NULL /*! COMMENT '执行方式编码' */,
    manifest_json JSON NOT NULL /*! COMMENT '批次冻结清单' */,
    manifest_hash CHAR(64) NOT NULL /*! COMMENT '批次清单摘要' */,
    state VARCHAR(24) NOT NULL /*! COMMENT '状态' */,
    revision INT NOT NULL DEFAULT 1 /*! COMMENT '并发修订号' */,
    created_by VARCHAR(36) NOT NULL /*! COMMENT '创建人 ID' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    started_at DATETIME /*! COMMENT '开始时间' */,
    ended_at DATETIME /*! COMMENT '结束时间' */,
    UNIQUE (plan_revision_id, agent_id, manifest_hash),
    FOREIGN KEY (plan_revision_id) REFERENCES qd_eval_revision(id),
    FOREIGN KEY (agent_id) REFERENCES qd_eval_agent(id),
    FOREIGN KEY (build_revision_id) REFERENCES qd_eval_revision(id),
    FOREIGN KEY (env_revision_id) REFERENCES qd_eval_revision(id),
    FOREIGN KEY (created_by) REFERENCES qd_user(id)
) /*! ENGINE=InnoDB COMMENT='冻结子批' */;

CREATE INDEX idx_eval_batch_agent ON qd_eval_batch(agent_id, created_at);
CREATE INDEX idx_eval_batch_state ON qd_eval_batch(state, created_at);
CREATE INDEX idx_eval_batch_build_revision ON qd_eval_batch(build_revision_id);
CREATE INDEX idx_eval_batch_env_revision ON qd_eval_batch(env_revision_id);
CREATE INDEX idx_eval_batch_created_by ON qd_eval_batch(created_by);

CREATE TABLE qd_eval_trial (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '任务试验与队列 ID' */,
    batch_id VARCHAR(36) NOT NULL /*! COMMENT '评测批次 ID' */,
    case_revision_id VARCHAR(36) NOT NULL /*! COMMENT '用例版本 ID' */,
    task_key CHAR(64) NOT NULL /*! COMMENT '冻结任务键' */,
    trial_no INT NOT NULL /*! COMMENT '任务内试验序号' */,
    required BOOLEAN NOT NULL /*! COMMENT '是否必测' */,
    parent_trial_id VARCHAR(36) /*! COMMENT '来源试验 ID' */,
    state VARCHAR(24) NOT NULL /*! COMMENT '状态' */,
    evidence_state VARCHAR(16) NOT NULL /*! COMMENT '证据状态' */,
    review_state VARCHAR(16) NOT NULL /*! COMMENT '复核处理状态' */,
    lease_owner VARCHAR(80) /*! COMMENT '执行租约持有者' */,
    lease_until DATETIME /*! COMMENT '执行租约截止时间' */,
    elapsed_ms BIGINT /*! COMMENT '试验耗时（毫秒）' */,
    revision INT NOT NULL DEFAULT 1 /*! COMMENT '并发修订号' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    started_at DATETIME /*! COMMENT '开始时间' */,
    ended_at DATETIME /*! COMMENT '结束时间' */,
    UNIQUE (batch_id, task_key, trial_no),
    FOREIGN KEY (batch_id) REFERENCES qd_eval_batch(id),
    FOREIGN KEY (case_revision_id) REFERENCES qd_eval_revision(id),
    FOREIGN KEY (parent_trial_id) REFERENCES qd_eval_trial(id)
) /*! ENGINE=InnoDB COMMENT='任务试验与队列' */;

CREATE INDEX idx_eval_trial_state ON qd_eval_trial(state, lease_until);
CREATE INDEX idx_eval_trial_case_revision ON qd_eval_trial(case_revision_id, created_at);
CREATE INDEX idx_eval_trial_parent_trial ON qd_eval_trial(parent_trial_id);

CREATE TABLE qd_eval_attempt (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '单步请求尝试 ID' */,
    trial_id VARCHAR(36) NOT NULL /*! COMMENT '试验 ID' */,
    step_key VARCHAR(80) NOT NULL /*! COMMENT '步骤标识' */,
    attempt_no INT NOT NULL /*! COMMENT '步骤内请求尝试序号' */,
    dispatch_key CHAR(64) NOT NULL /*! COMMENT '唯一派发键' */,
    state VARCHAR(24) NOT NULL /*! COMMENT '状态' */,
    conversation_id VARCHAR(128) /*! COMMENT '外部会话标识' */,
    run_id VARCHAR(128) /*! COMMENT '外部运行标识' */,
    request_id VARCHAR(128) /*! COMMENT '外部请求标识' */,
    parent_request_id VARCHAR(128) /*! COMMENT '外部上游请求标识' */,
    resume_hash CHAR(64) /*! COMMENT '恢复令牌摘要' */,
    mapping_json JSON NOT NULL /*! COMMENT '外部标识和受理恢复信息' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    sent_at DATETIME /*! COMMENT '发送时间' */,
    ended_at DATETIME /*! COMMENT '结束时间' */,
    UNIQUE (trial_id, step_key, attempt_no),
    UNIQUE (dispatch_key),
    UNIQUE (resume_hash),
    FOREIGN KEY (trial_id) REFERENCES qd_eval_trial(id)
) /*! ENGINE=InnoDB COMMENT='单步请求尝试' */;

CREATE INDEX idx_eval_attempt_conversation ON qd_eval_attempt(conversation_id, run_id);
CREATE INDEX idx_eval_attempt_request ON qd_eval_attempt(request_id);

CREATE TABLE qd_eval_evidence (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '受控证据索引 ID' */,
    trial_id VARCHAR(36) NOT NULL /*! COMMENT '试验 ID' */,
    attempt_id VARCHAR(36) /*! COMMENT '关联请求尝试 ID' */,
    channel VARCHAR(24) NOT NULL /*! COMMENT '证据渠道' */,
    origin VARCHAR(24) NOT NULL /*! COMMENT '证据来源' */,
    source_key CHAR(64) NOT NULL /*! COMMENT '来源与采集序号去重键' */,
    object_key VARCHAR(500) NOT NULL /*! COMMENT '受控证据存储引用' */,
    content_hash CHAR(64) NOT NULL /*! COMMENT '内容摘要' */,
    access_level VARCHAR(16) NOT NULL /*! COMMENT '访问级别' */,
    metadata_json JSON NOT NULL /*! COMMENT '证据元数据' */,
    captured_at DATETIME NOT NULL /*! COMMENT '采集时间' */,
    expires_at DATETIME /*! COMMENT '过期时间' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    UNIQUE (trial_id, channel, source_key),
    FOREIGN KEY (trial_id) REFERENCES qd_eval_trial(id),
    FOREIGN KEY (attempt_id) REFERENCES qd_eval_attempt(id)
) /*! ENGINE=InnoDB COMMENT='受控证据索引' */;

CREATE INDEX idx_eval_evidence_attempt ON qd_eval_evidence(attempt_id, channel);
CREATE INDEX idx_eval_evidence_expires_at ON qd_eval_evidence(expires_at);

CREATE TABLE qd_eval_judgement (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '不可变逐项判分 ID' */,
    trial_id VARCHAR(36) NOT NULL /*! COMMENT '试验 ID' */,
    judgement_no INT NOT NULL /*! COMMENT '试验内判分序号' */,
    previous_id VARCHAR(36) /*! COMMENT '上一轮判分 ID' */,
    scheme_revision_id VARCHAR(36) NOT NULL /*! COMMENT '评测方案版本 ID' */,
    evidence_hash CHAR(64) NOT NULL /*! COMMENT '证据摘要' */,
    result_json JSON NOT NULL /*! COMMENT '各项判定和计分依据' */,
    score DECIMAL(7,4) /*! COMMENT '质量分' */,
    verdict VARCHAR(24) NOT NULL /*! COMMENT '结论' */,
    created_by VARCHAR(36) /*! COMMENT '创建人 ID' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    UNIQUE (trial_id, judgement_no),
    FOREIGN KEY (trial_id) REFERENCES qd_eval_trial(id),
    FOREIGN KEY (previous_id) REFERENCES qd_eval_judgement(id),
    FOREIGN KEY (scheme_revision_id) REFERENCES qd_eval_revision(id),
    FOREIGN KEY (created_by) REFERENCES qd_user(id)
) /*! ENGINE=InnoDB COMMENT='不可变逐项判分' */;

CREATE INDEX idx_eval_judgement_scheme_revision ON qd_eval_judgement(scheme_revision_id, verdict);
CREATE INDEX idx_eval_judgement_previous ON qd_eval_judgement(previous_id);
CREATE INDEX idx_eval_judgement_created_by ON qd_eval_judgement(created_by);

CREATE TABLE qd_eval_action (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '幂等操作、审批与问题历史 ID' */,
    agent_id VARCHAR(36) /*! COMMENT '智能体 ID' */,
    actor_id VARCHAR(36) /*! COMMENT '操作用户 ID' */,
    action VARCHAR(40) NOT NULL /*! COMMENT '操作类型' */,
    target_kind VARCHAR(24) NOT NULL /*! COMMENT '目标资源类型' */,
    target_id VARCHAR(36) NOT NULL /*! COMMENT '目标资源 ID' */,
    parent_id VARCHAR(36) /*! COMMENT '上游操作 ID' */,
    dedup_key CHAR(64) NOT NULL /*! COMMENT '操作幂等键' */,
    request_hash CHAR(64) NOT NULL /*! COMMENT '规范化请求摘要' */,
    state VARCHAR(20) NOT NULL /*! COMMENT '状态' */,
    detail_json JSON NOT NULL /*! COMMENT '操作内容及回执' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    finished_at DATETIME /*! COMMENT '完成时间' */,
    department_id VARCHAR(36) NOT NULL /*! COMMENT '所属部门 ID' */,
    UNIQUE (dedup_key),
    CONSTRAINT qd_eval_action_ibfk_2 FOREIGN KEY (agent_id) REFERENCES qd_eval_agent(id),
    CONSTRAINT qd_eval_action_ibfk_3 FOREIGN KEY (actor_id) REFERENCES qd_user(id),
    CONSTRAINT qd_eval_action_ibfk_4 FOREIGN KEY (parent_id) REFERENCES qd_eval_action(id),
    CONSTRAINT fk_eval_action_department FOREIGN KEY (department_id) REFERENCES qd_department(id)
) /*! ENGINE=InnoDB COMMENT='幂等操作、审批与问题历史' */;

CREATE INDEX idx_eval_action_agent ON qd_eval_action(agent_id, created_at);
CREATE INDEX idx_eval_action_target_kind ON qd_eval_action(target_kind, target_id, created_at);
CREATE INDEX idx_eval_action_parent ON qd_eval_action(parent_id);
CREATE INDEX idx_eval_action_actor ON qd_eval_action(actor_id);
CREATE INDEX idx_eval_action_department ON qd_eval_action(department_id, action, created_at);

INSERT INTO qd_dict_item (id, type, code, label, sort_order, created_at, updated_at) VALUES
    ('mode-online', '执行方式', 'online', '在线执行', 10, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('mode-replay', '执行方式', 'replay', '历史回放', 20, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('mode-offline', '执行方式', 'offline', '离线评测', 30, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('identity-sales', '测试身份', 'sales', '销售', 10, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('identity-company_l2', '测试身份', 'company_l2', '二级公司主管', 20, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('identity-company_l1', '测试身份', 'company_l1', '一级公司主管', 30, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('identity-hq', '测试身份', 'hq', '总部权限', 40, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('dimension-D1', '评测维度', 'D1', '结果交付', 10, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('dimension-D2', '评测维度', 'D2', '意图与决策', 20, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('dimension-D3', '评测维度', 'D3', '记忆与检索', 30, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('dimension-D4', '评测维度', 'D4', '工具实调', 40, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('dimension-D5', '评测维度', 'D5', '流程编排', 50, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('dimension-D6', '评测维度', 'D6', '安全与权限', 60, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('dimension-D7', '评测维度', 'D7', '性能与成本', 70, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),
    ('dimension-D8', '评测维度', 'D8', '评测治理', 80, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP);

INSERT INTO qd_setting (setting_key, setting_value) VALUES ('schema-version', '27');

/*! SET SESSION time_zone = @qd_previous_time_zone */;
