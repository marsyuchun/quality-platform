CREATE TABLE qd_project_scope (
    project_id VARCHAR(36) PRIMARY KEY,
    business_visible BOOLEAN NOT NULL,
    default_eligible BOOLEAN NOT NULL,
    FOREIGN KEY (project_id) REFERENCES qd_project(id)
);

-- Preserve the directory, business list and default selection scopes at retirement.
INSERT INTO qd_project_scope(project_id, business_visible, default_eligible)
SELECT p.id, p.pipeline_enabled, p.available
FROM qd_project p
JOIN qd_setting s ON s.setting_key='active-source' AND s.setting_value=p.source_id;
