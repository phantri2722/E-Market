BEGIN;

CREATE TABLE checkouts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    buyer_id bigint NOT NULL REFERENCES users (id),
    confirmation_key uuid NOT NULL,
    confirmation_fingerprint text NOT NULL,
    confirmed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (buyer_id, confirmation_key)
);

CREATE TABLE shop_orders (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    checkout_id bigint NOT NULL REFERENCES checkouts (id),
    shop_id bigint NOT NULL REFERENCES shops (id),
    status text NOT NULL DEFAULT 'paid' CHECK (status IN ('paid', 'shipping', 'completed', 'cancelled')),
    dispatched_at timestamptz,
    delivered_at timestamptz,
    cancelled_at timestamptz,
    UNIQUE (checkout_id, shop_id),
    UNIQUE (id, checkout_id),
    CONSTRAINT shop_orders_dispatch_status CHECK ((dispatched_at IS NOT NULL) = (status IN ('shipping', 'completed'))),
    CONSTRAINT shop_orders_delivery_status CHECK ((delivered_at IS NOT NULL) = (status = 'completed')),
    CONSTRAINT shop_orders_cancellation_status CHECK ((cancelled_at IS NOT NULL) = (status = 'cancelled')),
    CONSTRAINT shop_orders_delivery_after_dispatch CHECK (delivered_at IS NULL OR delivered_at >= dispatched_at)
);
CREATE INDEX shop_orders_shop_id_idx ON shop_orders (shop_id);

CREATE TABLE order_items (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_order_id bigint NOT NULL REFERENCES shop_orders (id),
    product_id bigint NOT NULL REFERENCES products (id),
    purchased_name text NOT NULL,
    purchased_unit_price bigint NOT NULL CHECK (purchased_unit_price > 0),
    quantity integer NOT NULL CHECK (quantity > 0),
    UNIQUE (shop_order_id, product_id)
);
CREATE INDEX order_items_product_id_idx ON order_items (product_id);

CREATE TABLE payments (
    checkout_id bigint PRIMARY KEY REFERENCES checkouts (id),
    amount bigint NOT NULL CHECK (amount > 0),
    paid_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE payment_allocations (
    shop_order_id bigint PRIMARY KEY,
    checkout_id bigint NOT NULL REFERENCES payments (checkout_id),
    amount bigint NOT NULL CHECK (amount > 0),
    reversed_at timestamptz,
    FOREIGN KEY (shop_order_id, checkout_id) REFERENCES shop_orders (id, checkout_id)
);
CREATE INDEX payment_allocations_checkout_id_idx ON payment_allocations (checkout_id);

COMMIT;
