-- schema.sql
PRAGMA foreign_keys = ON;

-- 1. カテゴリマスタ (categories)
-- スーパーの動線順ソートに対応
CREATE TABLE IF NOT EXISTS categories (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 2. 保管場所マスタ (locations)
-- 自己参照構造（Adjacency List）で大・中・小の階層ツリーを柔軟に表現
CREATE TABLE IF NOT EXISTS locations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    parent_id TEXT REFERENCES locations(id) ON DELETE RESTRICT,
    description TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 3. 品目マスタ（items）
-- モノ自体の定義（消耗品、備品・家電、ほしいもの）
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category_id TEXT REFERENCES categories(id) ON DELETE SET NULL,
    location_id TEXT REFERENCES locations(id) ON DELETE SET NULL,
    item_type TEXT NOT NULL CHECK (item_type IN ('consumable', 'equipment', 'wishlist')),
    default_url TEXT,
    spec JSON,
    notes TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 4. 買い物リスト（purchase_items）
-- 「今、買うべきもの」のトランザクション
-- 単発品（アドホック）にも対応できるよう item_id は NULL 許容とし、custom_name を備える
CREATE TABLE IF NOT EXISTS shopping_lists (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Each purchase belongs to one independently selectable shopping list.
CREATE TABLE IF NOT EXISTS purchase_items (
    id TEXT PRIMARY KEY,
    item_id TEXT REFERENCES items(id) ON DELETE CASCADE,
    custom_name TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'purchased', 'skipped')),
    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
    target_store TEXT,
    custom_url TEXT,
    memo TEXT,
    list_id TEXT NOT NULL DEFAULT 'list_default' REFERENCES shopping_lists(id) ON DELETE CASCADE,
    estimated_category_id TEXT REFERENCES categories(id) ON DELETE SET NULL,
    category_estimation_source TEXT,
    category_estimation_confidence REAL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    purchased_at TIMESTAMP
);

-- インデックス
CREATE INDEX IF NOT EXISTS idx_categories_sort_order ON categories(sort_order);
CREATE INDEX IF NOT EXISTS idx_locations_parent_id ON locations(parent_id);
CREATE INDEX IF NOT EXISTS idx_items_category_id ON items(category_id);
CREATE INDEX IF NOT EXISTS idx_items_location_id ON items(location_id);
CREATE INDEX IF NOT EXISTS idx_purchase_items_status ON purchase_items(status);
