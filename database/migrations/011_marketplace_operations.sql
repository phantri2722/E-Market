-- Seller fulfillment and catalog management, admin moderation, verified reviews, and audit trail.
BEGIN;

-- An admin withdrawal through moderation blocks the seller from republishing the listing.
ALTER TABLE products ADD COLUMN moderated_at timestamptz;
CREATE INDEX products_shop_id_idx ON products (shop_id, id);
CREATE INDEX shop_orders_shop_status_idx ON shop_orders (shop_id, status, id DESC);

-- Append-only record of privileged writes for security review and incident analysis.
CREATE TABLE audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id bigint NOT NULL REFERENCES users (id),
    action text NOT NULL CHECK (btrim(action) <> ''),
    target_type text NOT NULL CHECK (btrim(target_type) <> ''),
    target_id bigint NOT NULL,
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    occurred_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_events_target_idx ON audit_events (target_type, target_id, id);
CREATE INDEX audit_events_actor_idx ON audit_events (actor_id, id);

-- One verified review per purchased order item. Removal keeps the row so the item
-- cannot be reviewed again.
CREATE TABLE reviews (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_item_id bigint NOT NULL UNIQUE REFERENCES order_items (id),
    product_id bigint NOT NULL REFERENCES products (id),
    buyer_id bigint NOT NULL REFERENCES users (id),
    rating smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
    body text NOT NULL DEFAULT '' CHECK (char_length(body) <= 2000),
    status text NOT NULL DEFAULT 'published'
        CHECK (status IN ('published', 'removed_by_author', 'removed_by_admin')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0)
);
CREATE INDEX reviews_product_published_idx ON reviews (product_id, id DESC) WHERE status = 'published';
CREATE INDEX reviews_buyer_idx ON reviews (buyer_id, id DESC);

CREATE TABLE review_reports (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    review_id bigint NOT NULL REFERENCES reviews (id),
    reporter_id bigint NOT NULL REFERENCES users (id),
    reason text NOT NULL CHECK (reason IN ('spam', 'offensive', 'off_topic', 'other')),
    details text NOT NULL DEFAULT '' CHECK (char_length(details) <= 500),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'retained', 'removed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    resolved_by bigint REFERENCES users (id),
    UNIQUE (review_id, reporter_id),
    CONSTRAINT review_reports_resolution CHECK ((status = 'open') = (resolved_at IS NULL))
);
CREATE INDEX review_reports_status_idx ON review_reports (status, id);

CREATE TABLE product_reports (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id bigint NOT NULL REFERENCES products (id),
    reporter_id bigint NOT NULL REFERENCES users (id),
    reason text NOT NULL CHECK (reason IN ('counterfeit', 'prohibited', 'misleading', 'other')),
    details text NOT NULL DEFAULT '' CHECK (char_length(details) <= 500),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'retained', 'withdrawn')),
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    resolved_by bigint REFERENCES users (id),
    UNIQUE (product_id, reporter_id),
    CONSTRAINT product_reports_resolution CHECK ((status = 'open') = (resolved_at IS NULL))
);
CREATE INDEX product_reports_status_idx ON product_reports (status, id);

COMMIT;
