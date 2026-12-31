-- V22 · 角色、部门树、用户授权、会话。仅适用于已有 V21 的 MySQL 业务库。
-- 本版沿用旧库的毫秒字段，种子中的 1～4 为原排序值。请继续执行 V23 后再启动 Python。
-- 在同一连接执行，遇错停止。核对 V21 已存在的关键表及尚未创建的 V22 表。
CREATE TEMPORARY TABLE qd_v22_check (
    ready TINYINT NOT NULL,
    CONSTRAINT require_v21_before_v22 CHECK (ready = 1)
);
INSERT INTO qd_v22_check
SELECT NOT EXISTS (SELECT 1 FROM qd_setting WHERE setting_key='schema-version')
   AND COUNT(*)=3
   AND NOT EXISTS (
       SELECT 1 FROM information_schema.tables WHERE table_schema=DATABASE()
       AND table_name IN ('qd_role','qd_department','qd_user_department','qd_session')
   )
FROM information_schema.tables WHERE table_schema=DATABASE()
  AND table_name IN ('qd_user','qd_project_scope','qd_feishu_requirement_export');
DROP TEMPORARY TABLE qd_v22_check;

CREATE TABLE qd_role (
    code VARCHAR(16) PRIMARY KEY COMMENT '角色编码',
    name VARCHAR(40) NOT NULL COMMENT '角色名称',
    name_key VARCHAR(120) NOT NULL UNIQUE COMMENT '名称去重键',
    built_in BOOLEAN NOT NULL DEFAULT FALSE COMMENT '是否内置',
    created_at BIGINT NOT NULL COMMENT '创建时间（毫秒）'
) COMMENT='业务角色';

INSERT INTO qd_role(code, name, name_key, built_in, created_at) VALUES
    ('DEV', '研发', '研发', TRUE, 1),
    ('QA', '测试', '测试', TRUE, 2),
    ('PM', '产品', '产品', TRUE, 3);

CREATE TABLE qd_department (
    id VARCHAR(36) PRIMARY KEY COMMENT '部门 ID',
    name VARCHAR(40) NOT NULL COMMENT '部门名称',
    name_key VARCHAR(120) NOT NULL UNIQUE COMMENT '名称去重键',
    created_at BIGINT NOT NULL COMMENT '创建时间（毫秒）',
    parent_id VARCHAR(36) COMMENT '上级部门 ID（总部为空）',
    CONSTRAINT fk_department_parent FOREIGN KEY (parent_id) REFERENCES qd_department(id)
) COMMENT='部门组织树';

CREATE INDEX idx_department_parent ON qd_department(parent_id);

-- 初始组织沿用门户示例，可在系统管理中调整。层级由上级 ID 推导，不限制层数。
INSERT INTO qd_department(id, name, name_key, parent_id, created_at) VALUES
    ('hq', '总部', '总部', NULL, 1),
    ('platform', '通用中台事业群', '通用中台事业群', 'hq', 2),
    ('industry', '行业应用事业群', '行业应用事业群', 'hq', 3),
    ('engineering', '研发效能部', '研发效能部', 'platform', 4);

CREATE TABLE qd_user_department (
    user_id VARCHAR(36) NOT NULL COMMENT '用户 ID',
    department_id VARCHAR(36) NOT NULL COMMENT '部门 ID',
    PRIMARY KEY (user_id, department_id),
    FOREIGN KEY (user_id) REFERENCES qd_user(id),
    FOREIGN KEY (department_id) REFERENCES qd_department(id)
) COMMENT='用户部门授权';

CREATE TABLE qd_session (
    token_hash CHAR(64) PRIMARY KEY COMMENT '令牌 SHA-256 摘要',
    data_json TEXT NOT NULL COMMENT '会话数据',
    expires_at BIGINT NOT NULL COMMENT '会话到期时间（毫秒）'
) COMMENT='登录会话';

CREATE INDEX idx_session_expiration ON qd_session(expires_at);

INSERT INTO qd_setting (setting_key, setting_value) VALUES ('schema-version', '22');
