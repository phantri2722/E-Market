BEGIN;

CREATE TABLE product_activity (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id uuid NOT NULL UNIQUE,
    product_id bigint NOT NULL REFERENCES products (id),
    shopper_id bigint REFERENCES users (id),
    guest_session_id uuid,
    action text NOT NULL CHECK (action IN ('view', 'cart_add')),
    occurred_at timestamptz NOT NULL,
    CHECK ((shopper_id IS NOT NULL) <> (guest_session_id IS NOT NULL)),
    CHECK (action <> 'cart_add' OR shopper_id IS NOT NULL)
);
CREATE INDEX product_activity_product_id_idx ON product_activity (product_id);
CREATE INDEX product_activity_shopper_id_idx ON product_activity (shopper_id, occurred_at);

CREATE TABLE daily_product_activity_actors (
    product_id bigint NOT NULL REFERENCES products (id),
    utc_day date NOT NULL,
    action text NOT NULL CHECK (action IN ('view', 'cart_add')),
    actor_kind text NOT NULL CHECK (actor_kind IN ('buyer', 'guest')),
    actor_key text NOT NULL,
    PRIMARY KEY (product_id, utc_day, action, actor_kind, actor_key),
    CHECK (action <> 'cart_add' OR actor_kind = 'buyer')
);

CREATE TABLE daily_product_popularity (
    product_id bigint NOT NULL REFERENCES products (id),
    utc_day date NOT NULL,
    unique_viewers integer NOT NULL DEFAULT 0 CHECK (unique_viewers >= 0),
    unique_cart_adders integer NOT NULL DEFAULT 0 CHECK (unique_cart_adders >= 0),
    valid_paid_orders integer NOT NULL DEFAULT 0 CHECK (valid_paid_orders >= 0),
    PRIMARY KEY (product_id, utc_day)
);
CREATE INDEX daily_product_popularity_utc_day_idx ON daily_product_popularity (utc_day);

CREATE TABLE order_product_contributions (
    shop_order_id bigint NOT NULL REFERENCES shop_orders (id),
    product_id bigint NOT NULL REFERENCES products (id),
    paid_utc_day date NOT NULL,
    PRIMARY KEY (shop_order_id, product_id)
);
CREATE INDEX order_product_contributions_product_id_idx ON order_product_contributions (product_id);

CREATE TABLE product_popularity_rankings (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scheduled_for timestamptz NOT NULL UNIQUE,
    CHECK (EXTRACT(EPOCH FROM scheduled_for) % 300 = 0)
);

CREATE TABLE product_popularity_ranks (
    ranking_id bigint NOT NULL REFERENCES product_popularity_rankings (id) ON DELETE CASCADE,
    product_id bigint NOT NULL REFERENCES products (id),
    position integer NOT NULL CHECK (position > 0),
    score numeric(32, 12) NOT NULL CHECK (score > 0),
    PRIMARY KEY (ranking_id, product_id),
    UNIQUE (ranking_id, position)
);
CREATE INDEX product_popularity_ranks_product_id_idx ON product_popularity_ranks (product_id);

COMMIT;
