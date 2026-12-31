CREATE TABLE qd_feishu_requirement_export (
    id VARCHAR(36) PRIMARY KEY,
    actor_id VARCHAR(36) NOT NULL,
    document_token VARCHAR(128) NOT NULL,
    table_id VARCHAR(128) NOT NULL,
    target_name VARCHAR(128) NOT NULL,
    project_id VARCHAR(36) NOT NULL,
    connector_revision BIGINT NOT NULL,
    status VARCHAR(16) NOT NULL,
    total INT NOT NULL DEFAULT 0,
    created_count INT NOT NULL DEFAULT 0,
    updated_count INT NOT NULL DEFAULT 0,
    added_fields_json LONGTEXT NOT NULL,
    error_message VARCHAR(1024) NOT NULL DEFAULT '',
    created_at BIGINT NOT NULL,
    started_at BIGINT,
    finished_at BIGINT
);
CREATE INDEX idx_feishu_export_actor_time ON qd_feishu_requirement_export(actor_id, created_at);
CREATE INDEX idx_feishu_export_status ON qd_feishu_requirement_export(status);
