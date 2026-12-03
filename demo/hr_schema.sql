-- HR schema with sensitive-shaped columns — the kind of thing every
-- enterprise has sitting in production. Perfect for the demo: viewers
-- see their own schema and immediately understand why synthetic data
-- matters.

CREATE TABLE departments (
    dept_id      BIGINT PRIMARY KEY,
    name         VARCHAR(80) NOT NULL,
    cost_center  VARCHAR(20) NOT NULL
);

CREATE TABLE employees (
    employee_id      BIGINT PRIMARY KEY,
    first_name       VARCHAR(64)  NOT NULL,
    last_name        VARCHAR(64)  NOT NULL,
    email            VARCHAR(255) NOT NULL UNIQUE,
    phone            VARCHAR(32),
    employee_number  VARCHAR(16),
    salary           DECIMAL(10, 2) NOT NULL,
    dept_id          BIGINT NOT NULL REFERENCES departments(dept_id),
    hired_at         DATE NOT NULL,
    status           VARCHAR(20) CHECK (status IN ('active','leave','terminated'))
);

CREATE TABLE payroll_events (
    event_id      BIGINT PRIMARY KEY,
    employee_id   BIGINT NOT NULL REFERENCES employees(employee_id),
    event_type    VARCHAR(20) CHECK (event_type IN ('payment','bonus','adjustment')),
    amount        DECIMAL(10, 2) NOT NULL,
    posted_at     TIMESTAMP NOT NULL
);
