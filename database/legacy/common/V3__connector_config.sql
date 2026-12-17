CREATE TABLE qd_connector (
    connector_key VARCHAR(32) PRIMARY KEY,
    source_id VARCHAR(36),
    app_id VARCHAR(128),
    table_type VARCHAR(16),
    document_token VARCHAR(128),
    table_id VARCHAR(128),
    credential_cipher TEXT,
    version BIGINT NOT NULL DEFAULT 0,
    verified_at BIGINT
);

INSERT INTO qd_connector (connector_key) VALUES ('yunxiao-write'), ('feishu-read'), ('feishu-write');
