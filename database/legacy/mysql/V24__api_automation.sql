-- V24 · 部门业务线、环境、服务、用例版本、场景与单环境执行记录。仅适用于 V23 业务库。
-- MySQL 8.0.16+。审核、停写并备份后在同一连接执行。遇错停止，禁止强制重放。
CREATE TEMPORARY TABLE qd_v24_check (
    ready TINYINT NOT NULL,
    CONSTRAINT require_v23_before_v24 CHECK (ready = 1)
);
INSERT INTO qd_v24_check
SELECT EXISTS (SELECT 1 FROM qd_setting WHERE setting_key='schema-version' AND setting_value='23')
   AND COUNT(DISTINCT table_name)=32 AND COUNT(*)=261
   AND SUM(data_type='datetime' AND datetime_precision=0)=39
   AND SUM(table_name='qd_department' AND column_name='parent_id')=1
   AND SUM(table_name IN ('qd_business_line','qd_api_environment','qd_business_service',
                          'qd_api_case','qd_api_case_version','qd_api_scene','qd_api_report'))=0
FROM information_schema.columns
WHERE table_schema=DATABASE() AND LEFT(table_name,3)='qd_';
DROP TEMPORARY TABLE qd_v24_check;

-- DDL 隐式提交。若升级中断，保留中间版本供启动校验和排查。
UPDATE qd_setting SET setting_value='23-to-24' WHERE setting_key='schema-version' AND setting_value='23';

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

UPDATE qd_setting SET setting_value='24' WHERE setting_key='schema-version' AND setting_value='23-to-24';
