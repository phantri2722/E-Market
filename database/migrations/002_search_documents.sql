BEGIN;

CREATE TABLE search_documents (
    product_id bigint PRIMARY KEY REFERENCES products (id),
    title text NOT NULL,
    category_name text NOT NULL,
    brand text,
    description text NOT NULL,
    product_version bigint NOT NULL,
    category_version bigint NOT NULL
);

CREATE TABLE search_index_state (
    id smallint PRIMARY KEY CHECK (id = 1),
    generation bigint NOT NULL CHECK (generation > 0)
);

COMMIT;
