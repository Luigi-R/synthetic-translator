-- Example schema for synthgen MVP demo.
-- Covers: single-col PK, composite FK, VARCHAR/DECIMAL/DATE/TIMESTAMP,
-- CHECK IN (...), UNIQUE, NOT NULL, DEFAULT, semantic column names.

CREATE TABLE customers (
    customer_id     BIGINT PRIMARY KEY,
    first_name      VARCHAR(64)  NOT NULL,
    last_name       VARCHAR(64)  NOT NULL,
    email           VARCHAR(255) NOT NULL UNIQUE,
    phone           VARCHAR(32),
    street_address  VARCHAR(200),
    city            VARCHAR(80),
    state           VARCHAR(40),
    postal_code     VARCHAR(20),
    country         VARCHAR(64)  DEFAULT 'USA',
    created_at      TIMESTAMP    NOT NULL
);

CREATE TABLE products (
    product_id    BIGINT PRIMARY KEY,
    sku           VARCHAR(32)  NOT NULL UNIQUE,
    name          VARCHAR(200) NOT NULL,
    price         DECIMAL(10, 2) NOT NULL,
    currency      VARCHAR(3)  DEFAULT 'USD',
    in_stock      BOOLEAN     NOT NULL,
    category      VARCHAR(40) CHECK (category IN ('electronics','apparel','home','books','other')),
    created_at    TIMESTAMP   NOT NULL
);

CREATE TABLE orders (
    order_id      BIGINT PRIMARY KEY,
    customer_id   BIGINT NOT NULL REFERENCES customers(customer_id),
    order_date    DATE   NOT NULL,
    status        VARCHAR(20) CHECK (status IN ('pending','paid','shipped','cancelled')),
    total         DECIMAL(10, 2) NOT NULL,
    created_at    TIMESTAMP NOT NULL
);

CREATE TABLE order_items (
    order_id   BIGINT NOT NULL,
    product_id BIGINT NOT NULL,
    quantity   INTEGER NOT NULL,
    unit_price DECIMAL(10, 2) NOT NULL,
    PRIMARY KEY (order_id, product_id),
    FOREIGN KEY (order_id)   REFERENCES orders(order_id),
    FOREIGN KEY (product_id) REFERENCES products(product_id)
);
