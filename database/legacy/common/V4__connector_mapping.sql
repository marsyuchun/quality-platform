CREATE TABLE qd_connector_mapping (
    id VARCHAR(36) PRIMARY KEY,
    provider VARCHAR(16) NOT NULL,
    name VARCHAR(128) NOT NULL,
    source_object VARCHAR(128) NOT NULL,
    target_object VARCHAR(128) NOT NULL,
    fields_json TEXT NOT NULL,
    revision BIGINT NOT NULL DEFAULT 0,
    updated_at BIGINT NOT NULL
);

CREATE INDEX idx_connector_mapping_provider ON qd_connector_mapping(provider, updated_at);
