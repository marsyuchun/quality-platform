CREATE TABLE qd_user (
 id VARCHAR(36) PRIMARY KEY, username VARCHAR(32) NOT NULL UNIQUE,
 display_name VARCHAR(80) NOT NULL, password_hash VARCHAR(255) NOT NULL,
 role_code VARCHAR(16) NOT NULL, admin_flag BOOLEAN NOT NULL DEFAULT FALSE,
 enabled BOOLEAN NOT NULL DEFAULT TRUE, must_change_password BOOLEAN NOT NULL DEFAULT TRUE,
 password_expires_at BIGINT, auth_version BIGINT NOT NULL DEFAULT 1,
 failed_attempts INT NOT NULL DEFAULT 0, locked_until BIGINT,
 created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL
);
CREATE TABLE qd_source (
 id VARCHAR(36) PRIMARY KEY, edition VARCHAR(16) NOT NULL,
 base_url VARCHAR(512) NOT NULL, organization_id VARCHAR(128) NOT NULL,
 credential_cipher TEXT NOT NULL, config_version BIGINT NOT NULL DEFAULT 1,
 verified BOOLEAN NOT NULL DEFAULT FALSE, verified_at BIGINT, created_at BIGINT NOT NULL,
 UNIQUE (edition, base_url, organization_id)
);
CREATE TABLE qd_setting (setting_key VARCHAR(80) PRIMARY KEY, setting_value TEXT NOT NULL);
CREATE TABLE qd_project (
 id VARCHAR(36) PRIMARY KEY, source_id VARCHAR(36) NOT NULL,
 external_id VARCHAR(128) NOT NULL, name VARCHAR(255) NOT NULL, code VARCHAR(128) NOT NULL,
 source_status VARCHAR(128) NOT NULL, source_modified BIGINT NOT NULL DEFAULT 0,
 pipeline_enabled BOOLEAN NOT NULL DEFAULT FALSE, available BOOLEAN NOT NULL DEFAULT TRUE,
 onboarding_version BIGINT NOT NULL DEFAULT 1, onboarded_at BIGINT,
 synced_at BIGINT NOT NULL, UNIQUE (source_id, external_id),
 FOREIGN KEY (source_id) REFERENCES qd_source(id)
);
CREATE TABLE qd_user_project (
 user_id VARCHAR(36) NOT NULL, project_id VARCHAR(36) NOT NULL,
 PRIMARY KEY(user_id, project_id),
 FOREIGN KEY (user_id) REFERENCES qd_user(id), FOREIGN KEY (project_id) REFERENCES qd_project(id)
);
CREATE TABLE qd_workitem (
 id VARCHAR(36) PRIMARY KEY, source_id VARCHAR(36) NOT NULL, project_id VARCHAR(36) NOT NULL,
 external_id VARCHAR(128) NOT NULL, category VARCHAR(16) NOT NULL, serial_number VARCHAR(128) NOT NULL,
 subject VARCHAR(1024) NOT NULL, source_status VARCHAR(128) NOT NULL,
 owner_name VARCHAR(255) NOT NULL, source_modified BIGINT NOT NULL DEFAULT 0,
 content_hash VARCHAR(64) NOT NULL, synced_at BIGINT NOT NULL, relations_synced_at BIGINT,
 relations_stale BOOLEAN NOT NULL DEFAULT FALSE,
 UNIQUE (source_id, external_id), FOREIGN KEY (project_id) REFERENCES qd_project(id)
);
CREATE INDEX idx_workitem_project ON qd_workitem(project_id, category);
CREATE TABLE qd_relation (
 requirement_id VARCHAR(36) NOT NULL, target_id VARCHAR(36) NOT NULL,
 relation_type VARCHAR(32) NOT NULL, synced_at BIGINT NOT NULL,
 PRIMARY KEY(requirement_id, target_id, relation_type),
 FOREIGN KEY (requirement_id) REFERENCES qd_workitem(id), FOREIGN KEY (target_id) REFERENCES qd_workitem(id)
);
CREATE TABLE qd_job (
 id VARCHAR(36) PRIMARY KEY, name VARCHAR(128) NOT NULL, kind VARCHAR(16) NOT NULL,
 sync_mode VARCHAR(16) NOT NULL, selected_projects TEXT NOT NULL,
 cron_expression VARCHAR(120) NOT NULL, enabled BOOLEAN NOT NULL DEFAULT TRUE,
 page_size INT NOT NULL DEFAULT 200, config_version BIGINT NOT NULL DEFAULT 1,
 updated_at BIGINT NOT NULL
);
CREATE TABLE qd_checkpoint (
 project_id VARCHAR(36) NOT NULL, data_type VARCHAR(16) NOT NULL,
 scope_version BIGINT NOT NULL, watermark BIGINT NOT NULL,
 PRIMARY KEY(project_id, data_type), FOREIGN KEY (project_id) REFERENCES qd_project(id)
);
CREATE TABLE qd_run (
 id VARCHAR(36) PRIMARY KEY, batch_id VARCHAR(36) NOT NULL, job_id VARCHAR(36) NOT NULL,
 source_id VARCHAR(36), retry_of VARCHAR(36), trigger_type VARCHAR(16) NOT NULL,
 status VARCHAR(24) NOT NULL, config_snapshot TEXT NOT NULL, scope_snapshot TEXT NOT NULL,
 started_at BIGINT NOT NULL, ended_at BIGINT, message VARCHAR(1024) NOT NULL,
 read_count BIGINT NOT NULL DEFAULT 0, created_count BIGINT NOT NULL DEFAULT 0,
 updated_count BIGINT NOT NULL DEFAULT 0, unchanged_count BIGINT NOT NULL DEFAULT 0,
 failed_count BIGINT NOT NULL DEFAULT 0, skipped_count BIGINT NOT NULL DEFAULT 0,
 FOREIGN KEY (job_id) REFERENCES qd_job(id)
);
CREATE INDEX idx_run_job ON qd_run(job_id, started_at);
CREATE TABLE qd_run_project (
 id VARCHAR(36) PRIMARY KEY, run_id VARCHAR(36) NOT NULL, project_id VARCHAR(36),
 project_name VARCHAR(255) NOT NULL, status VARCHAR(24) NOT NULL,
 page_count INT NOT NULL DEFAULT 0, segment_count INT NOT NULL DEFAULT 0,
 last_page INT NOT NULL DEFAULT 0, read_count BIGINT NOT NULL DEFAULT 0,
 created_count BIGINT NOT NULL DEFAULT 0, updated_count BIGINT NOT NULL DEFAULT 0,
 unchanged_count BIGINT NOT NULL DEFAULT 0, failed_count BIGINT NOT NULL DEFAULT 0,
 task_count BIGINT NOT NULL DEFAULT 0, bug_count BIGINT NOT NULL DEFAULT 0, relation_count BIGINT NOT NULL DEFAULT 0,
 watermark_before BIGINT, watermark_after BIGINT, window_start BIGINT, window_end BIGINT,
 baseline BOOLEAN NOT NULL DEFAULT FALSE, strategy VARCHAR(64) NOT NULL,
 message VARCHAR(1024) NOT NULL, FOREIGN KEY (run_id) REFERENCES qd_run(id)
);
CREATE TABLE qd_run_log (
 id VARCHAR(36) PRIMARY KEY, run_id VARCHAR(36) NOT NULL, project_id VARCHAR(36),
 logged_at BIGINT NOT NULL, level_code VARCHAR(16) NOT NULL, message VARCHAR(1024) NOT NULL,
 FOREIGN KEY (run_id) REFERENCES qd_run(id)
);
CREATE INDEX idx_run_log ON qd_run_log(run_id, logged_at);
CREATE TABLE qd_execution_lock (
 lock_name VARCHAR(128) PRIMARY KEY, owner_id VARCHAR(36) NOT NULL, expires_at BIGINT NOT NULL
);
CREATE TABLE qd_audit (
 id VARCHAR(36) PRIMARY KEY, actor_id VARCHAR(36), action_code VARCHAR(64) NOT NULL,
 target_id VARCHAR(128) NOT NULL, created_at BIGINT NOT NULL
);
