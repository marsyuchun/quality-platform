ALTER TABLE qd_project ADD COLUMN requirement_fields_version BIGINT NOT NULL DEFAULT 0;
ALTER TABLE qd_checkpoint ADD COLUMN requirement_fields_version BIGINT NOT NULL DEFAULT 0;
ALTER TABLE qd_workitem ADD COLUMN workitem_type_id VARCHAR(128);
ALTER TABLE qd_workitem ADD COLUMN extra_fields_json LONGTEXT;

CREATE TABLE qd_requirement_field_config (
    project_id VARCHAR(36) NOT NULL,
    workitem_type_id VARCHAR(128) NOT NULL,
    fields_json LONGTEXT NOT NULL,
    revision BIGINT NOT NULL,
    PRIMARY KEY (project_id, workitem_type_id),
    FOREIGN KEY (project_id) REFERENCES qd_project(id)
);
