"""V26 department access and evaluation scope checks. V25 keeps its original contract."""

from . import schema_v25 as previous


PORTAL_COLUMNS = {
    "qd_role": "code name name_key built_in created_at eval_permissions revision",
    "qd_project": ("id source_id external_id name code source_status source_modified pipeline_enabled available "
                   "onboarding_version onboarded_at synced_at requirement_fields_version department_id revision updated_at"),
    "qd_workitem": ("id source_id project_id external_id category serial_number subject source_status owner_name "
                    "source_modified content_hash synced_at relations_synced_at relations_stale workitem_type_id "
                    "extra_fields_json frontend_developer backend_developer test_owner planned_finish first_synced_at "
                    "updated_at priority test_submission_date raw_fields_json department_id department_revision"),
}

PORTAL_UNIQUE_KEYS = {
    ("qd_role", "name_key"),
    ("qd_project", "source_id external_id"),
    ("qd_project", "code"),
    ("qd_project", "department_id name"),
    ("qd_workitem", "source_id external_id"),
}
PORTAL_INDEXES = {
    ("qd_workitem", "idx_workitem_project"): "project_id category",
    ("qd_workitem", "idx_workitem_planned_finish"): "project_id category planned_finish",
    ("qd_workitem", "idx_workitem_project_status"): "project_id category source_status",
    ("qd_workitem", "idx_workitem_department"): "department_id category source_modified id",
}

LINE_TABLES = {"qd_eval_agent", "qd_eval_revision", "qd_eval_action"}
V26_COLUMNS = {
    table: fields + (" business_line_id" if table in LINE_TABLES else "")
    for table, fields in previous.V25_COLUMNS.items()
}
V26_INDEXES = {
    **previous.V25_INDEXES,
    ("qd_eval_revision", "idx_eval_revision_line"): "business_line_id source_group usage_code",
    ("qd_eval_action", "idx_eval_action_line"): "business_line_id action created_at",
}
V26_UNIQUE_KEYS = previous.V25_UNIQUE_KEYS | {
    ("qd_eval_agent", "business_line_id agent_key"),
    ("qd_eval_revision", "business_line_id kind asset_key version_no"),
}

# SQL type, nullable flag, default for each changed portal column.
PORTAL_FIELDS = {
    ("qd_role", "eval_permissions"): ("JSON", True, None),
    ("qd_role", "revision"): ("INT", False, "1"),
    ("qd_project", "source_id"): ("VARCHAR(36)", True, None),
    ("qd_project", "external_id"): ("VARCHAR(128)", True, None),
    ("qd_project", "synced_at"): ("DATETIME", True, None),
    ("qd_project", "department_id"): ("VARCHAR(36)", True, None),
    ("qd_project", "revision"): ("INT", False, "1"),
    ("qd_project", "updated_at"): ("DATETIME", True, None),
    ("qd_workitem", "department_id"): ("VARCHAR(36)", True, None),
    ("qd_workitem", "department_revision"): ("INT", False, "1"),
}


def valid_column(column):
    table, name = column["tbl"], column["col"]
    if table in PORTAL_COLUMNS:
        expected = PORTAL_FIELDS.get((table, name))
        if expected is None:
            return True
    elif table in LINE_TABLES and name == "project_id":
        expected = ("VARCHAR(36)", True, None)
    else:
        return previous.valid_column(column)
    actual = (column["field_type"].upper(), bool(column["nullable"]), column["default_value"])
    return actual == expected and not column["auto_id"]
