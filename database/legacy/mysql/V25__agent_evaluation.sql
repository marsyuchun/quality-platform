-- V25 · 评测资产、执行、判分、复核与门户字典。仅适用于完整 V24。
-- MySQL 8.0.16+。停写并备份后在同一连接中执行，遇错停止，不得强制重放。
CREATE TEMPORARY TABLE qd_v25_check (
    ready TINYINT NOT NULL,
    CONSTRAINT require_v24_before_v25 CHECK (ready = 1)
);
INSERT INTO qd_v25_check
SELECT EXISTS (SELECT 1 FROM qd_setting WHERE setting_key='schema-version' AND setting_value='24')
   AND COUNT(DISTINCT table_name)=39 AND COUNT(*)=325
   AND SUM(data_type='datetime' AND datetime_precision=0)=48
   AND SUM(data_type='json')=6
   AND SUM(table_name='qd_api_environment' AND column_name='service_configs_json')=1
   AND SUM(table_name IN ('qd_business_line','qd_user','qd_project') AND column_name='id'
           AND column_type='varchar(36)' AND collation_name=@@collation_database)=3
   AND SUM(table_name IN ('qd_dict_item','qd_eval_project','qd_eval_member','qd_eval_agent',
                          'qd_eval_revision','qd_eval_link','qd_eval_batch','qd_eval_trial',
                          'qd_eval_attempt','qd_eval_evidence','qd_eval_judgement','qd_eval_action'))=0
FROM information_schema.columns
WHERE table_schema=DATABASE() AND LEFT(table_name,3)='qd_';
DROP TEMPORARY TABLE qd_v25_check;

-- DDL 隐式提交，中断时保留中间版本，禁止启动及重复执行。
UPDATE qd_setting SET setting_value='24-to-25' WHERE setting_key='schema-version' AND setting_value='24';
/*! SET @qd_previous_time_zone = @@SESSION.time_zone */;
/*! SET SESSION time_zone = '+08:00' */;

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

CREATE TABLE qd_eval_project (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '评测项目 ID' */,
    business_line_id VARCHAR(36) NOT NULL /*! COMMENT '所属业务线 ID' */,
    source_project_id VARCHAR(36) /*! COMMENT '关联的门户项目 ID' */,
    name VARCHAR(80) NOT NULL /*! COMMENT '名称' */,
    name_key VARCHAR(240) NOT NULL /*! COMMENT '名称去重键' */,
    enabled BOOLEAN NOT NULL DEFAULT 1 /*! COMMENT '是否启用' */,
    revision INT NOT NULL DEFAULT 1 /*! COMMENT '并发修订号' */,
    created_by VARCHAR(36) NOT NULL /*! COMMENT '创建人 ID' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    updated_at DATETIME NOT NULL /*! COMMENT '更新时间' */,
    UNIQUE (business_line_id, name_key),
    FOREIGN KEY (business_line_id) REFERENCES qd_business_line(id),
    FOREIGN KEY (source_project_id) REFERENCES qd_project(id),
    FOREIGN KEY (created_by) REFERENCES qd_user(id)
) /*! ENGINE=InnoDB COMMENT='评测项目' */;

CREATE INDEX idx_eval_project_source_project ON qd_eval_project(source_project_id);
CREATE INDEX idx_eval_project_created_by ON qd_eval_project(created_by);

CREATE TABLE qd_eval_member (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '项目敏感操作授权 ID' */,
    project_id VARCHAR(36) NOT NULL /*! COMMENT '评测项目 ID' */,
    user_id VARCHAR(36) NOT NULL /*! COMMENT '成员用户 ID' */,
    roles_json JSON NOT NULL /*! COMMENT '项目敏感角色' */,
    grants_json JSON NOT NULL /*! COMMENT '额外操作授权' */,
    enabled BOOLEAN NOT NULL DEFAULT 1 /*! COMMENT '是否启用' */,
    revision INT NOT NULL DEFAULT 1 /*! COMMENT '并发修订号' */,
    updated_by VARCHAR(36) NOT NULL /*! COMMENT '维护人 ID' */,
    updated_at DATETIME NOT NULL /*! COMMENT '更新时间' */,
    UNIQUE (project_id, user_id),
    FOREIGN KEY (project_id) REFERENCES qd_eval_project(id),
    FOREIGN KEY (user_id) REFERENCES qd_user(id),
    FOREIGN KEY (updated_by) REFERENCES qd_user(id)
) /*! ENGINE=InnoDB COMMENT='项目敏感操作授权' */;

CREATE INDEX idx_eval_member_user ON qd_eval_member(user_id, enabled);
CREATE INDEX idx_eval_member_updated_by ON qd_eval_member(updated_by);

CREATE TABLE qd_eval_agent (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '稳定 Agent 标识 ID' */,
    project_id VARCHAR(36) NOT NULL /*! COMMENT '评测项目 ID' */,
    agent_key VARCHAR(80) NOT NULL /*! COMMENT '项目内智能体标识' */,
    name VARCHAR(120) NOT NULL /*! COMMENT '名称' */,
    owner_id VARCHAR(36) NOT NULL /*! COMMENT '负责用户 ID' */,
    enabled BOOLEAN NOT NULL DEFAULT 1 /*! COMMENT '是否启用' */,
    revision INT NOT NULL DEFAULT 1 /*! COMMENT '并发修订号' */,
    created_at DATETIME NOT NULL /*! COMMENT '创建时间' */,
    updated_at DATETIME NOT NULL /*! COMMENT '更新时间' */,
    UNIQUE (project_id, agent_key),
    FOREIGN KEY (project_id) REFERENCES qd_eval_project(id),
    FOREIGN KEY (owner_id) REFERENCES qd_user(id)
) /*! ENGINE=InnoDB COMMENT='稳定 Agent 标识' */;

CREATE INDEX idx_eval_agent_owner ON qd_eval_agent(owner_id);

CREATE TABLE qd_eval_revision (
    id VARCHAR(36) NOT NULL PRIMARY KEY /*! COMMENT '版本资产 ID' */,
    project_id VARCHAR(36) NOT NULL /*! COMMENT '评测项目 ID' */,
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
    UNIQUE (project_id, kind, asset_key, version_no),
    FOREIGN KEY (project_id) REFERENCES qd_eval_project(id),
    FOREIGN KEY (agent_id) REFERENCES qd_eval_agent(id),
    FOREIGN KEY (created_by) REFERENCES qd_user(id)
) /*! ENGINE=InnoDB COMMENT='版本资产' */;

CREATE INDEX idx_eval_revision_agent ON qd_eval_revision(agent_id, kind, stage);
CREATE INDEX idx_eval_revision_project ON qd_eval_revision(project_id, source_group, usage_code);
CREATE INDEX idx_eval_revision_created_by ON qd_eval_revision(created_by);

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
    project_id VARCHAR(36) NOT NULL /*! COMMENT '评测项目 ID' */,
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
    UNIQUE (dedup_key),
    FOREIGN KEY (project_id) REFERENCES qd_eval_project(id),
    FOREIGN KEY (agent_id) REFERENCES qd_eval_agent(id),
    FOREIGN KEY (actor_id) REFERENCES qd_user(id),
    FOREIGN KEY (parent_id) REFERENCES qd_eval_action(id)
) /*! ENGINE=InnoDB COMMENT='幂等操作、审批与问题历史' */;

CREATE INDEX idx_eval_action_project ON qd_eval_action(project_id, action, created_at);
CREATE INDEX idx_eval_action_agent ON qd_eval_action(agent_id, created_at);
CREATE INDEX idx_eval_action_target_kind ON qd_eval_action(target_kind, target_id, created_at);
CREATE INDEX idx_eval_action_parent ON qd_eval_action(parent_id);
CREATE INDEX idx_eval_action_actor ON qd_eval_action(actor_id);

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

UPDATE qd_setting SET setting_value='25' WHERE setting_key='schema-version' AND setting_value='24-to-25';

/*! SET SESSION time_zone = @qd_previous_time_zone */;
