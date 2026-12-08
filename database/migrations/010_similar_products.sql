BEGIN;

CREATE TABLE product_image_embeddings (
    image_id bigint NOT NULL REFERENCES product_images (id) ON DELETE CASCADE,
    model_version text NOT NULL,
    input_hash text NOT NULL CHECK (length(input_hash) = 64),
    embedding real[] NOT NULL CHECK (
        array_ndims(embedding) = 1
        AND cardinality(embedding) = 512
        AND array_position(embedding, NULL) IS NULL
    ),
    PRIMARY KEY (image_id, model_version)
);

CREATE TABLE product_image_embedding_jobs (
    product_id bigint NOT NULL REFERENCES products (id) ON DELETE CASCADE,
    model_version text NOT NULL,
    image_id bigint NOT NULL REFERENCES product_images (id) ON DELETE CASCADE,
    input_hash text NOT NULL CHECK (length(input_hash) = 64),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
    next_attempt_at timestamptz,
    lease_token uuid,
    lease_expires_at timestamptz,
    failure_reason text,
    PRIMARY KEY (product_id, model_version),
    CHECK ((lease_token IS NULL) = (lease_expires_at IS NULL))
);

CREATE INDEX product_image_embedding_jobs_due_idx
    ON product_image_embedding_jobs (model_version, next_attempt_at, product_id)
    WHERE next_attempt_at IS NOT NULL;

COMMIT;
