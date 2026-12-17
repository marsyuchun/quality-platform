CREATE TABLE qd_role (
    code VARCHAR(16) PRIMARY KEY,
    name VARCHAR(40) NOT NULL,
    name_key VARCHAR(120) NOT NULL UNIQUE,
    built_in BOOLEAN NOT NULL DEFAULT FALSE,
    created_at BIGINT NOT NULL
);

INSERT INTO qd_role(code, name, name_key, built_in, created_at) VALUES
    ('DEV', '研发', '研发', TRUE, 1),
    ('QA', '测试', '测试', TRUE, 2),
    ('PM', '产品', '产品', TRUE, 3);

CREATE TABLE qd_department (
    id VARCHAR(36) PRIMARY KEY,
    name VARCHAR(40) NOT NULL,
    name_key VARCHAR(120) NOT NULL UNIQUE,
    created_at BIGINT NOT NULL
);

CREATE TABLE qd_user_department (
    user_id VARCHAR(36) NOT NULL,
    department_id VARCHAR(36) NOT NULL,
    PRIMARY KEY (user_id, department_id),
    FOREIGN KEY (user_id) REFERENCES qd_user(id),
    FOREIGN KEY (department_id) REFERENCES qd_department(id)
);
