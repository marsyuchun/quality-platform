CREATE TABLE qd_requirement_list_preference (
    user_id VARCHAR(36) NOT NULL,
    project_scope VARCHAR(36) NOT NULL,
    visible_keys_json LONGTEXT NOT NULL,
    PRIMARY KEY (user_id, project_scope),
    FOREIGN KEY (user_id) REFERENCES qd_user(id) ON DELETE CASCADE
);

CREATE INDEX idx_workitem_project_status ON qd_workitem(project_id, category, source_status);
