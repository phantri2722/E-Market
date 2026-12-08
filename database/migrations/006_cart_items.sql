BEGIN;

CREATE TABLE cart_items (
    buyer_id bigint NOT NULL REFERENCES users (id),
    product_id bigint NOT NULL REFERENCES products (id),
    quantity integer NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (buyer_id, product_id)
);

CREATE INDEX cart_items_product_id_idx ON cart_items (product_id);

COMMIT;
