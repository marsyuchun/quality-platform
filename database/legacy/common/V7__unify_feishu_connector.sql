-- 优先沿用已有需求表结构的多维表格，同级沿用原默认读取配置。
INSERT INTO qd_connector (connector_key, app_id, table_type, document_token, table_id, credential_cipher, version, verified_at)
SELECT 'feishu', legacy.app_id, legacy.table_type, legacy.document_token, legacy.table_id,
       legacy.credential_cipher, legacy.version, legacy.verified_at
FROM qd_connector legacy
LEFT JOIN qd_feishu_requirement_mapping saved ON saved.connector_key = legacy.connector_key
    AND saved.app_id = legacy.app_id AND saved.document_token = legacy.document_token AND saved.table_id = legacy.table_id
WHERE legacy.connector_key IN ('feishu-read', 'feishu-write')
  AND NOT EXISTS (SELECT 1 FROM qd_connector WHERE connector_key = 'feishu')
ORDER BY CASE
    WHEN legacy.credential_cipher IS NULL OR legacy.credential_cipher = '' THEN 3
    WHEN legacy.table_type <> 'BITABLE' THEN 2
    WHEN saved.connector_key IS NULL THEN 1
    ELSE 0
END, legacy.connector_key
LIMIT 1;

-- 复制统一配置对应的结构和映射，并保留旧记录。
INSERT INTO qd_feishu_requirement_mapping
    (connector_key, connector_revision, app_id, document_token, table_id, schema_json, schema_hash, mapping_json, revision, fetched_at)
SELECT 'feishu', saved.connector_revision, saved.app_id, saved.document_token, saved.table_id,
       saved.schema_json, saved.schema_hash, saved.mapping_json, saved.revision, saved.fetched_at
FROM qd_feishu_requirement_mapping saved
JOIN qd_connector legacy ON legacy.connector_key = saved.connector_key
    AND legacy.app_id = saved.app_id AND legacy.document_token = saved.document_token AND legacy.table_id = saved.table_id
JOIN qd_connector active ON active.connector_key = 'feishu' AND active.table_type = 'BITABLE'
    AND active.app_id = legacy.app_id AND active.document_token = legacy.document_token AND active.table_id = legacy.table_id
    AND active.credential_cipher = legacy.credential_cipher AND active.version = legacy.version
WHERE saved.connector_key IN ('feishu-read', 'feishu-write')
  AND NOT EXISTS (SELECT 1 FROM qd_feishu_requirement_mapping WHERE connector_key = 'feishu')
ORDER BY saved.connector_key
LIMIT 1;
