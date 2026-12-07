BEGIN;

CREATE TABLE users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email text NOT NULL UNIQUE CHECK (email = lower(btrim(email))),
    full_name text NOT NULL,
    role text NOT NULL DEFAULT 'buyer' CHECK (role IN ('buyer', 'seller', 'admin')),
    password_hash text
);

CREATE TABLE auth_identities (
    provider text NOT NULL,
    provider_subject text NOT NULL,
    user_id bigint NOT NULL REFERENCES users (id),
    PRIMARY KEY (provider, provider_subject),
    UNIQUE (user_id, provider)
);

CREATE TABLE sessions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users (id),
    token_hash text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz
);

CREATE INDEX sessions_user_id_idx ON sessions (user_id);

CREATE TABLE shops (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    slug text NOT NULL UNIQUE,
    name text NOT NULL,
    province_code text NOT NULL
);

CREATE TABLE shop_members (
    shop_id bigint NOT NULL REFERENCES shops (id),
    user_id bigint NOT NULL REFERENCES users (id),
    PRIMARY KEY (shop_id, user_id)
);

CREATE INDEX shop_members_user_id_idx ON shop_members (user_id);

CREATE TABLE categories (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    parent_id bigint REFERENCES categories (id),
    slug text NOT NULL UNIQUE,
    name text NOT NULL,
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    CONSTRAINT categories_no_self_parent CHECK (parent_id <> id)
);

CREATE INDEX categories_parent_id_idx ON categories (parent_id);

CREATE TABLE products (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id bigint NOT NULL REFERENCES shops (id),
    category_id bigint NOT NULL REFERENCES categories (id),
    name text NOT NULL,
    brand text,
    description text NOT NULL,
    unit_price bigint NOT NULL CHECK (unit_price > 0),
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'withdrawn')),
    source text,
    source_product_id text,
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    UNIQUE (shop_id, source, source_product_id),
    CONSTRAINT products_source_fields_pair CHECK ((source IS NULL) = (source_product_id IS NULL))
);

CREATE INDEX products_category_id_idx ON products (category_id);

CREATE TABLE inventories (
    product_id bigint PRIMARY KEY REFERENCES products (id),
    quantity integer NOT NULL DEFAULT 0 CHECK (quantity >= 0)
);

CREATE TABLE product_images (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id bigint NOT NULL REFERENCES products (id),
    url text NOT NULL CHECK (btrim(url) <> ''),
    position smallint NOT NULL CHECK (position >= 0),
    UNIQUE (product_id, position)
);

COMMIT;
