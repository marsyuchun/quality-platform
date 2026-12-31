CREATE TABLE qd_feishu_requirement_mapping (
    connector_key VARCHAR(32) PRIMARY KEY,
    connector_revision BIGINT NOT NULL,
    app_id VARCHAR(128) NOT NULL,
    document_token VARCHAR(128) NOT NULL,
    table_id VARCHAR(128) NOT NULL,
    schema_json LONGTEXT NOT NULL,
    schema_hash VARCHAR(64) NOT NULL,
    mapping_json LONGTEXT NOT NULL,
    revision BIGINT NOT NULL,
    fetched_at BIGINT NOT NULL
);
