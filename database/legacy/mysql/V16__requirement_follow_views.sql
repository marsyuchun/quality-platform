-- Keep the user foreign key indexed throughout the primary-key replacement.
ALTER TABLE qd_requirement_list_preference
    ADD COLUMN view_key VARCHAR(8) NOT NULL DEFAULT 'all',
    DROP PRIMARY KEY,
    ADD PRIMARY KEY (user_id, project_scope, view_key);

CREATE TABLE qd_requirement_follow_query (
    user_id VARCHAR(36) NOT NULL,
    project_scope VARCHAR(36) NOT NULL,
    filters_json LONGTEXT NOT NULL,
    PRIMARY KEY (user_id, project_scope),
    FOREIGN KEY (user_id) REFERENCES qd_user(id) ON DELETE CASCADE
);
