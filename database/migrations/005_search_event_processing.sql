BEGIN;

ALTER TABLE search_documents ADD COLUMN active boolean NOT NULL DEFAULT true;

CREATE TABLE processed_events (
    consumer text NOT NULL,
    event_id uuid NOT NULL,
    processed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (consumer, event_id)
);

CREATE TABLE daily_search_phrase_counts (
    phrase_id bigint NOT NULL REFERENCES search_phrases (id),
    utc_day date NOT NULL,
    submissions integer NOT NULL CHECK (submissions > 0),
    PRIMARY KEY (phrase_id, utc_day)
);

ALTER TABLE outbox_events
    ADD COLUMN publish_attempts integer NOT NULL DEFAULT 0,
    ADD COLUMN next_publish_at timestamptz NOT NULL DEFAULT now();

CREATE INDEX outbox_events_pending_idx ON outbox_events (next_publish_at, occurred_at, event_id)
    WHERE published_at IS NULL;

COMMIT;
