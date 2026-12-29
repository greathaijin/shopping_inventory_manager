-- seed.sql
-- 初期カテゴリ（スーパーの動線ソート順）
INSERT OR IGNORE INTO categories (id, name, sort_order) VALUES
    ('cat_veg', '野菜', 10),
    ('cat_fish', '魚', 20),
    ('cat_meat', '肉', 30),
    ('cat_dairy', '卵・乳製品', 40),
    ('cat_food_other', 'その他食品', 50),
    ('cat_frozen', '冷凍食品', 60),
    ('cat_daily', '日用品', 100),
    ('cat_appliance', '家電・備品', 200);

-- 保管場所の初期サンプル（大分類・中分類・小分類のツリー構造）
INSERT OR IGNORE INTO locations (id, name, parent_id, description) VALUES
    ('loc_living', 'リビング', NULL, '大分類'),
    ('loc_bath', '浴室・洗面所', NULL, '大分類'),
    ('loc_kitchen', 'キッチン', NULL, '大分類'),
    ('loc_food_wagon', '食料品ワゴン', 'loc_kitchen', '中分類: キッチン内ワゴン'),
    ('loc_basket_1', 'カゴ①', 'loc_food_wagon', '小分類: ワゴン上段のカゴ');
