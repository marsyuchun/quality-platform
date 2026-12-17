CREATE TABLE qd_unavailable_relation (
    requirement_id VARCHAR(36) NOT NULL,
    target_external_id VARCHAR(128) NOT NULL,
    relation_type VARCHAR(32) NOT NULL,
    resource_type VARCHAR(16) NOT NULL,
    subject VARCHAR(1024),
    serial_number VARCHAR(128),
    error_code VARCHAR(80) NOT NULL,
    synced_at BIGINT NOT NULL,
    PRIMARY KEY (requirement_id, target_external_id, relation_type),
    FOREIGN KEY (requirement_id) REFERENCES qd_workitem(id)
);
