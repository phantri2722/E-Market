BEGIN;

CREATE INDEX search_submissions_shopper_occurred_idx
    ON search_submissions (shopper_id, occurred_at) WHERE shopper_id IS NOT NULL;

CREATE TABLE search_phrase_embeddings (
    phrase_id bigint NOT NULL REFERENCES search_phrases (id),
    model_version text NOT NULL,
    embedding real[] NOT NULL CHECK (array_ndims(embedding) = 1 AND cardinality(embedding) = 384),
    CONSTRAINT search_phrase_embedding_values CHECK (array_position(embedding, NULL::real) IS NULL),
    PRIMARY KEY (phrase_id, model_version)
);

CREATE TABLE shopper_profiles (
    shopper_id bigint PRIMARY KEY REFERENCES users (id),
    text_model_version text,
    interest_embedding real[],
    calculated_at timestamptz,
    valid_until timestamptz,
    source_embedding_generation bigint NOT NULL DEFAULT 0,
    requested_revision bigint NOT NULL DEFAULT 1,
    built_revision bigint NOT NULL DEFAULT 0,
    next_refresh_at timestamptz DEFAULT now(),
    needs_revalidation boolean NOT NULL DEFAULT false,
    CHECK (requested_revision >= built_revision AND built_revision >= 0),
    CONSTRAINT shopper_profile_vector_values CHECK (array_position(interest_embedding, NULL::real) IS NULL),
    CHECK (interest_embedding IS NULL OR (
        array_ndims(interest_embedding) = 1 AND cardinality(interest_embedding) = 384
        AND text_model_version IS NOT NULL AND calculated_at IS NOT NULL AND valid_until IS NOT NULL
    ))
);
CREATE INDEX shopper_profiles_refresh_idx ON shopper_profiles (next_refresh_at, shopper_id)
    WHERE next_refresh_at IS NOT NULL;

COMMIT;
