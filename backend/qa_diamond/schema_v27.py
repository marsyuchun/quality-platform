"""V27 keeps the V26 portal and replaces evaluation scope with direct department ownership."""

from . import schema_v25 as original, schema_v26 as previous


RETIRED = {"qd_eval_project", "qd_eval_member"}
V27_COLUMNS = {
    table: fields for table, fields in original.V25_COLUMNS.items() if table not in RETIRED
}
V27_COLUMNS.update({
    "qd_eval_agent": "id agent_key name owner_id enabled revision created_at updated_at department_id",
    "qd_eval_revision": ("id agent_id kind asset_key version_no title stage source_group usage_code "
                         "schema_version body_json content_hash valid_until revision created_by "
                         "created_at updated_at department_id"),
    "qd_eval_action": ("id agent_id actor_id action target_kind target_id parent_id dedup_key "
                       "request_hash state detail_json created_at finished_at department_id"),
})
V27_UNIQUE_KEYS = {
    (table, fields) for table, fields in original.V25_UNIQUE_KEYS
    if table not in RETIRED and "project_id" not in fields.split()
} | {
    ("qd_eval_agent", "department_id agent_key"),
    ("qd_eval_revision", "department_id kind asset_key version_no"),
}
V27_INDEXES = {
    key: fields for key, fields in original.V25_INDEXES.items()
    if key[0] not in RETIRED and "project_id" not in fields.split()
}
V27_INDEXES.update({
    ("qd_eval_revision", "idx_eval_revision_department"): "department_id source_group usage_code",
    ("qd_eval_action", "idx_eval_action_department"): "department_id action created_at",
})
V27_REFERENCES = {
    column: table for column, table in original.V25_REFERENCES.items()
    if any(column in fields.split() for fields in V27_COLUMNS.values())
}
V27_REFERENCES["department_id"] = "qd_department"


def valid_column(column):
    if column["tbl"] in V27_COLUMNS and column["col"] == "department_id":
        return (column["field_type"].upper() == "VARCHAR(36)" and not column["nullable"]
                and column["default_value"] is None and not column["auto_id"])
    return previous.valid_column(column)
