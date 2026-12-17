ALTER TABLE qd_connector ADD COLUMN credentials_version BIGINT NOT NULL DEFAULT 0;
UPDATE qd_connector SET credentials_version = version WHERE connector_key = 'feishu';

CREATE TABLE qd_feishu_document (
    document_token VARBINARY(128) PRIMARY KEY,
    name VARCHAR(128) NOT NULL,
    table_type VARCHAR(16) NOT NULL,
    default_table_id VARCHAR(128) NOT NULL,
    sort_order INT NOT NULL
);

CREATE TABLE qd_feishu_table_mapping (
    document_token VARBINARY(128) NOT NULL,
    table_id VARBINARY(128) NOT NULL,
    credentials_revision BIGINT NOT NULL,
    schema_json LONGTEXT NOT NULL,
    schema_hash VARCHAR(64) NOT NULL,
    mapping_json LONGTEXT NOT NULL,
    revision BIGINT NOT NULL,
    fetched_at BIGINT NOT NULL,
    PRIMARY KEY (document_token, table_id)
);

-- 保留当前文档及仍有历史配置或映射的文档，优先沿用当前默认数据表。
INSERT INTO qd_feishu_document (document_token, name, table_type, default_table_id, sort_order)
SELECT document_token, document_token, table_type, default_table_id, priority
FROM (
    SELECT candidates.*, ROW_NUMBER() OVER (PARTITION BY CAST(document_token AS BINARY(128)) ORDER BY priority) AS preference
    FROM (
        SELECT document_token, table_type, COALESCE(table_id, '') AS default_table_id,
               CASE connector_key WHEN 'feishu' THEN 0 WHEN 'feishu-read' THEN 1 ELSE 2 END AS priority
        FROM qd_connector
        WHERE connector_key IN ('feishu', 'feishu-read', 'feishu-write')
          AND table_type IN ('BITABLE', 'SHEET') AND document_token <> ''
        UNION ALL
        SELECT document_token, 'BITABLE', table_id,
               CASE connector_key WHEN 'feishu' THEN 3 WHEN 'feishu-read' THEN 4 ELSE 5 END
        FROM qd_feishu_requirement_mapping
        WHERE connector_key IN ('feishu', 'feishu-read', 'feishu-write') AND document_token <> ''
    ) candidates
) ranked_documents
WHERE preference = 1;

-- 相同表优先复制统一连接器的最新映射，旧应用的结构在重新授权后刷新。
INSERT INTO qd_feishu_table_mapping
    (document_token, table_id, credentials_revision, schema_json, schema_hash, mapping_json, revision, fetched_at)
SELECT saved.document_token, saved.table_id,
       CASE WHEN saved.connector_key = 'feishu' AND saved.app_id = connector.app_id THEN saved.connector_revision ELSE -1 END,
       saved.schema_json, saved.schema_hash, saved.mapping_json, saved.revision, saved.fetched_at
FROM (
    SELECT legacy.*, ROW_NUMBER() OVER (
        PARTITION BY CAST(document_token AS BINARY(128)), CAST(table_id AS BINARY(128))
        ORDER BY CASE connector_key WHEN 'feishu' THEN 0 ELSE 1 END, fetched_at DESC, connector_key
    ) AS preference
    FROM qd_feishu_requirement_mapping legacy
    WHERE connector_key IN ('feishu', 'feishu-read', 'feishu-write')
) saved
JOIN qd_connector connector ON connector.connector_key = 'feishu'
WHERE saved.preference = 1;
