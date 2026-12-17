-- 展示列属于飞书目标表，独立于云效来源映射。保留旧 mapping_json 供历史配置核对。
ALTER TABLE qd_feishu_table_mapping ADD COLUMN display_fields_json LONGTEXT;
UPDATE qd_feishu_table_mapping SET display_fields_json = '[]';

CREATE TABLE qd_yunxiao_feishu_mapping (
    project_id VARCHAR(36) NOT NULL,
    workitem_type_id VARBINARY(128) NOT NULL,
    document_token VARBINARY(128) NOT NULL,
    table_id VARBINARY(128) NOT NULL,
    source_revision BIGINT NOT NULL,
    source_schema_json LONGTEXT NOT NULL,
    source_schema_hash VARCHAR(64) NOT NULL,
    mapping_json LONGTEXT NOT NULL,
    revision BIGINT NOT NULL,
    fetched_at BIGINT NOT NULL,
    PRIMARY KEY (project_id, workitem_type_id, document_token, table_id),
    FOREIGN KEY (project_id) REFERENCES qd_project(id)
);
