CREATE TABLE qd_feishu_requirement_snapshot (
    dataset_key VARCHAR(32) PRIMARY KEY,
    snapshot_id VARCHAR(36) NOT NULL,
    connector_revision BIGINT NOT NULL,
    app_id VARCHAR(128) NOT NULL,
    document_token VARCHAR(128) NOT NULL,
    table_id VARCHAR(128) NOT NULL,
    fields_json LONGTEXT NOT NULL,
    record_count BIGINT NOT NULL,
    synced_at BIGINT NOT NULL
);

CREATE TABLE qd_feishu_requirement (
    snapshot_id VARCHAR(36) NOT NULL,
    record_id VARCHAR(128) NOT NULL,
    record_index BIGINT NOT NULL,
    data_json LONGTEXT NOT NULL,
    PRIMARY KEY (snapshot_id, record_id)
);

CREATE INDEX idx_feishu_requirement_page ON qd_feishu_requirement(snapshot_id, record_index);
