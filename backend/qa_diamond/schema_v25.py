"""V25 schema contract used by startup validation for both supported SQL dialects."""

V25_COLUMNS = {
    "qd_dict_item": "id type code label sort_order enabled revision updated_by created_at updated_at",
    "qd_eval_project": ("id business_line_id source_project_id name name_key enabled revision created_by "
                        "created_at updated_at"),
    "qd_eval_member": "id project_id user_id roles_json grants_json enabled revision updated_by updated_at",
    "qd_eval_agent": "id project_id agent_key name owner_id enabled revision created_at updated_at",
    "qd_eval_revision": ("id project_id agent_id kind asset_key version_no title stage source_group "
                         "usage_code schema_version body_json content_hash valid_until revision created_by "
                         "created_at updated_at"),
    "qd_eval_link": "id from_revision_id relation to_revision_id created_at",
    "qd_eval_batch": ("id plan_revision_id agent_id build_revision_id env_revision_id mode manifest_json "
                      "manifest_hash state revision created_by created_at started_at ended_at"),
    "qd_eval_trial": ("id batch_id case_revision_id task_key trial_no required parent_trial_id state "
                      "evidence_state review_state lease_owner lease_until elapsed_ms revision created_at "
                      "started_at ended_at"),
    "qd_eval_attempt": ("id trial_id step_key attempt_no dispatch_key state conversation_id run_id "
                        "request_id parent_request_id resume_hash mapping_json created_at sent_at ended_at"),
    "qd_eval_evidence": ("id trial_id attempt_id channel origin source_key object_key content_hash "
                         "access_level metadata_json captured_at expires_at created_at"),
    "qd_eval_judgement": ("id trial_id judgement_no previous_id scheme_revision_id evidence_hash "
                          "result_json score verdict created_by created_at"),
    "qd_eval_action": ("id project_id agent_id actor_id action target_kind target_id parent_id dedup_key "
                       "request_hash state detail_json created_at finished_at"),
}
V25_INDEXES = {
    ("qd_dict_item", "idx_dict_item_type"): "type enabled sort_order code",
    ("qd_dict_item", "idx_dict_item_updated_by"): "updated_by",
    ("qd_eval_project", "idx_eval_project_source_project"): "source_project_id",
    ("qd_eval_project", "idx_eval_project_created_by"): "created_by",
    ("qd_eval_member", "idx_eval_member_user"): "user_id enabled",
    ("qd_eval_member", "idx_eval_member_updated_by"): "updated_by",
    ("qd_eval_agent", "idx_eval_agent_owner"): "owner_id",
    ("qd_eval_revision", "idx_eval_revision_agent"): "agent_id kind stage",
    ("qd_eval_revision", "idx_eval_revision_project"): "project_id source_group usage_code",
    ("qd_eval_revision", "idx_eval_revision_created_by"): "created_by",
    ("qd_eval_link", "idx_eval_link_to_revision"): "to_revision_id relation",
    ("qd_eval_batch", "idx_eval_batch_agent"): "agent_id created_at",
    ("qd_eval_batch", "idx_eval_batch_state"): "state created_at",
    ("qd_eval_batch", "idx_eval_batch_build_revision"): "build_revision_id",
    ("qd_eval_batch", "idx_eval_batch_env_revision"): "env_revision_id",
    ("qd_eval_batch", "idx_eval_batch_created_by"): "created_by",
    ("qd_eval_trial", "idx_eval_trial_state"): "state lease_until",
    ("qd_eval_trial", "idx_eval_trial_case_revision"): "case_revision_id created_at",
    ("qd_eval_trial", "idx_eval_trial_parent_trial"): "parent_trial_id",
    ("qd_eval_attempt", "idx_eval_attempt_conversation"): "conversation_id run_id",
    ("qd_eval_attempt", "idx_eval_attempt_request"): "request_id",
    ("qd_eval_evidence", "idx_eval_evidence_attempt"): "attempt_id channel",
    ("qd_eval_evidence", "idx_eval_evidence_expires_at"): "expires_at",
    ("qd_eval_judgement", "idx_eval_judgement_scheme_revision"): "scheme_revision_id verdict",
    ("qd_eval_judgement", "idx_eval_judgement_previous"): "previous_id",
    ("qd_eval_judgement", "idx_eval_judgement_created_by"): "created_by",
    ("qd_eval_action", "idx_eval_action_project"): "project_id action created_at",
    ("qd_eval_action", "idx_eval_action_agent"): "agent_id created_at",
    ("qd_eval_action", "idx_eval_action_target_kind"): "target_kind target_id created_at",
    ("qd_eval_action", "idx_eval_action_parent"): "parent_id",
    ("qd_eval_action", "idx_eval_action_actor"): "actor_id",
}
V25_UNIQUE_KEYS = {
    ("qd_dict_item", "type code"),
    ("qd_dict_item", "type label"),
    ("qd_eval_action", "dedup_key"),
    ("qd_eval_agent", "project_id agent_key"),
    ("qd_eval_attempt", "dispatch_key"),
    ("qd_eval_attempt", "resume_hash"),
    ("qd_eval_attempt", "trial_id step_key attempt_no"),
    ("qd_eval_batch", "plan_revision_id agent_id manifest_hash"),
    ("qd_eval_evidence", "trial_id channel source_key"),
    ("qd_eval_judgement", "trial_id judgement_no"),
    ("qd_eval_link", "from_revision_id relation to_revision_id"),
    ("qd_eval_member", "project_id user_id"),
    ("qd_eval_project", "business_line_id name_key"),
    ("qd_eval_revision", "project_id kind asset_key version_no"),
    ("qd_eval_trial", "batch_id task_key trial_no"),
}
V25_NULLABLE = {
    ("qd_dict_item", "updated_by"),
    ("qd_eval_action", "actor_id"),
    ("qd_eval_action", "agent_id"),
    ("qd_eval_action", "finished_at"),
    ("qd_eval_action", "parent_id"),
    ("qd_eval_attempt", "conversation_id"),
    ("qd_eval_attempt", "ended_at"),
    ("qd_eval_attempt", "parent_request_id"),
    ("qd_eval_attempt", "request_id"),
    ("qd_eval_attempt", "resume_hash"),
    ("qd_eval_attempt", "run_id"),
    ("qd_eval_attempt", "sent_at"),
    ("qd_eval_batch", "build_revision_id"),
    ("qd_eval_batch", "ended_at"),
    ("qd_eval_batch", "env_revision_id"),
    ("qd_eval_batch", "started_at"),
    ("qd_eval_evidence", "attempt_id"),
    ("qd_eval_evidence", "expires_at"),
    ("qd_eval_judgement", "created_by"),
    ("qd_eval_judgement", "previous_id"),
    ("qd_eval_judgement", "score"),
    ("qd_eval_project", "source_project_id"),
    ("qd_eval_revision", "agent_id"),
    ("qd_eval_revision", "source_group"),
    ("qd_eval_revision", "usage_code"),
    ("qd_eval_revision", "valid_until"),
    ("qd_eval_trial", "elapsed_ms"),
    ("qd_eval_trial", "ended_at"),
    ("qd_eval_trial", "lease_owner"),
    ("qd_eval_trial", "lease_until"),
    ("qd_eval_trial", "parent_trial_id"),
    ("qd_eval_trial", "started_at"),
}
V25_REFERENCES = {
    "created_by": "qd_user",
    "updated_by": "qd_user",
    "user_id": "qd_user",
    "owner_id": "qd_user",
    "actor_id": "qd_user",
    "from_revision_id": "qd_eval_revision",
    "to_revision_id": "qd_eval_revision",
    "plan_revision_id": "qd_eval_revision",
    "build_revision_id": "qd_eval_revision",
    "env_revision_id": "qd_eval_revision",
    "case_revision_id": "qd_eval_revision",
    "scheme_revision_id": "qd_eval_revision",
    "business_line_id": "qd_business_line",
    "source_project_id": "qd_project",
    "project_id": "qd_eval_project",
    "agent_id": "qd_eval_agent",
    "batch_id": "qd_eval_batch",
    "trial_id": "qd_eval_trial",
    "attempt_id": "qd_eval_attempt",
    "parent_trial_id": "qd_eval_trial",
    "previous_id": "qd_eval_judgement",
    "parent_id": "qd_eval_action",
}

# Fields with a shared name usually have the same SQL type across all evaluation tables.
_TYPES = {
    "BIGINT": "elapsed_ms",
    "BOOLEAN": "enabled required",
    "CHAR(64)": ("content_hash manifest_hash task_key dispatch_key resume_hash source_key evidence_hash "
                 "dedup_key request_hash"),
    "DATETIME": ("created_at updated_at valid_until started_at ended_at lease_until sent_at captured_at "
                 "expires_at finished_at"),
    "DECIMAL(7,4)": "score",
    "INT": "sort_order revision version_no trial_no attempt_no judgement_no",
    "JSON": ("roles_json grants_json body_json manifest_json mapping_json metadata_json result_json "
             "detail_json"),
    "VARCHAR(128)": "source_group conversation_id run_id request_id parent_request_id",
    "VARCHAR(16)": "code schema_version mode evidence_state review_state access_level",
    "VARCHAR(160)": "asset_key",
    "VARCHAR(200)": "title",
    "VARCHAR(24)": "kind stage usage_code channel origin verdict target_kind",
    "VARCHAR(240)": "name_key",
    "VARCHAR(32)": "relation",
    "VARCHAR(36)": ("id updated_by business_line_id source_project_id created_by project_id user_id "
                    "owner_id agent_id from_revision_id to_revision_id plan_revision_id build_revision_id "
                    "env_revision_id batch_id case_revision_id parent_trial_id trial_id attempt_id "
                    "previous_id scheme_revision_id actor_id target_id parent_id"),
    "VARCHAR(40)": "type label action",
    "VARCHAR(500)": "object_key",
    "VARCHAR(80)": "agent_key lease_owner step_key",
}
_FIELD_TYPES = {col: kind for kind, cols in _TYPES.items() for col in cols.split()}
_TYPE_OVERRIDES = {
    ("qd_eval_project", "name"): "VARCHAR(80)",
    ("qd_eval_agent", "name"): "VARCHAR(120)",
    ("qd_eval_batch", "state"): "VARCHAR(24)",
    ("qd_eval_trial", "state"): "VARCHAR(24)",
    ("qd_eval_attempt", "state"): "VARCHAR(24)",
    ("qd_eval_action", "state"): "VARCHAR(20)",
}
_DEFAULTS = {"enabled": "1", "revision": "1", "sort_order": "0"}
DICTIONARY_CODES = {
    "执行方式": {"online", "replay", "offline"},
    "测试身份": {"sales", "company_l2", "company_l1", "hq"},
    "评测维度": {f"D{i}" for i in range(1, 9)},
}


def valid_column(column):
    table, name = column["tbl"], column["col"]
    expected_type = _TYPE_OVERRIDES.get((table, name)) or _FIELD_TYPES[name]
    actual_type = column["field_type"].upper()
    if actual_type == "TINYINT(1)":
        actual_type = "BOOLEAN"
    return (actual_type == expected_type
            and bool(column["nullable"]) == ((table, name) in V25_NULLABLE)
            and column["default_value"] == _DEFAULTS.get(name)
            and not column["auto_id"])
