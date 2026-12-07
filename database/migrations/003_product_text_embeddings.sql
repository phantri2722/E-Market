BEGIN;

CREATE TABLE product_text_embeddings (
    product_id bigint NOT NULL REFERENCES products (id),
    model_version text NOT NULL,
    input_hash text NOT NULL CHECK (length(input_hash) = 64),
    embedding real[] NOT NULL CHECK (
        array_ndims(embedding) = 1
        AND cardinality(embedding) = 384
        AND array_position(embedding, NULL) IS NULL
    ),
    PRIMARY KEY (product_id, model_version)
);

COMMIT;
