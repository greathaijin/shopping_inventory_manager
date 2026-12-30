import json
import sqlite3
import uuid
from typing import Any

from mcp.server.mcpserver import MCPServer

from .db import DB_PATH
from .classification import estimate_category


mcp = MCPServer(
    name="shopping-inventory-manager",
    instructions=(
        "買い物リストの確認・複数リストの作成・追加・購入完了更新、および備品・家電マスタの管理を行います。"
        "購入状態を変更するときは、一覧に表示されたリストIDを使ってください。"
    ),
)


def _query_db(query: str, params: tuple = (), *, fetchone: bool = False, commit: bool = False):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        cursor = conn.execute(query, params)
        if commit:
            conn.commit()
        if fetchone:
            row = cursor.fetchone()
            return dict(row) if row else None
        return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


@mcp.tool(
    name="get_shopping_list",
    description="指定した買い物リストを取得します。デフォルトは未購入分で、売場動線順に並びます。",
)
def get_shopping_list(status: str = "pending", list_id: str = "list_default") -> str:
    """status は pending, purchased, skipped。list_id は買い物リストID。"""
    if status not in {"pending", "purchased", "skipped"}:
        return "status は pending, purchased, skipped のいずれかを指定してください。"
    shopping_list = _query_db("SELECT id, name FROM shopping_lists WHERE id = ?", (list_id,), fetchone=True)
    if not shopping_list:
        return f"買い物リストID「{list_id}」が見つかりません。"
    items = _query_db(
        """
        SELECT p.id, COALESCE(i.name, p.custom_name) AS item_name, p.quantity,
               c.name AS category_name, p.target_store, p.memo, p.status,
               p.category_estimation_source
        FROM purchase_items AS p
        LEFT JOIN items AS i ON p.item_id = i.id
        LEFT JOIN categories AS c ON c.id = COALESCE(i.category_id, p.estimated_category_id)
        WHERE p.list_id = ? AND p.status = ?
        ORDER BY COALESCE(c.sort_order, 999), item_name COLLATE NOCASE
        """,
        (list_id, status),
    )
    if not items:
        return f"買い物リスト「{shopping_list['name']}」（{status}）は空です。"
    lines = [f"買い物リスト「{shopping_list['name']}」（{status}）:"]
    for index, item in enumerate(items, 1):
        category = f"[{item['category_name']}] " if item["category_name"] else "[分類なし] "
        estimate = " (推定)" if item["category_estimation_source"] else ""
        store = f" / 購入先: {item['target_store']}" if item["target_store"] else ""
        memo = f" / メモ: {item['memo']}" if item["memo"] else ""
        lines.append(f"{index}. {category}{item['item_name']}{estimate} ×{item['quantity']}{store}{memo} (ID: {item['id']})")
    return "\n".join(lines)


@mcp.tool(
    name="list_shopping_lists",
    description="登録済みの買い物リストとIDを表示します。",
)
def list_shopping_lists() -> str:
    lists = _query_db("SELECT id, name FROM shopping_lists ORDER BY created_at, name")
    return "買い物リスト:\n" + "\n".join(f"- {row['name']} (ID: {row['id']})" for row in lists)


@mcp.tool(
    name="create_shopping_list",
    description="名前を付けた買い物リストを作成します。",
)
def create_shopping_list(name: str) -> str:
    name = name.strip()
    if not name:
        return "リスト名を空にはできません。"
    list_id = f"list_{uuid.uuid4().hex[:12]}"
    _query_db("INSERT INTO shopping_lists (id, name) VALUES (?, ?)", (list_id, name), commit=True)
    return f"買い物リスト「{name}」を作成しました（ID: {list_id}）。"


@mcp.tool(
    name="add_to_shopping_list",
    description="品目を買い物リストに追加します。マスタに一致すれば紐付け、なければ単発品として登録します。",
)
def add_to_shopping_list(
    name: str,
    quantity: int = 1,
    target_store: str | None = None,
    memo: str | None = None,
    list_id: str = "list_default",
) -> str:
    """商品名、数量、購入先、メモ、追加先の買い物リストID。"""
    name = name.strip()
    if not name:
        return "品名を空にはできません。"
    if quantity < 1:
        return "数量は1以上にしてください。"
    if not _query_db("SELECT id FROM shopping_lists WHERE id = ?", (list_id,), fetchone=True):
        return f"買い物リストID「{list_id}」が見つかりません。"

    matches = _query_db(
        "SELECT id, name, category_id FROM items WHERE name = ? COLLATE NOCASE ORDER BY id LIMIT 2",
        (name,),
    )
    if len(matches) > 1:
        return f"「{name}」に一致する品目マスタが複数あります。品目を整理してから追加してください。"
    item_id = matches[0]["id"] if matches else None
    custom_name = None if item_id else name
    estimate = None
    if not item_id or not matches[0]["category_id"]:
        categories = _query_db("SELECT id, name, sort_order FROM categories ORDER BY sort_order, name")
        estimate = estimate_category(name, categories)
    purchase_id = f"pur_{uuid.uuid4().hex[:12]}"
    _query_db(
        """
        INSERT INTO purchase_items
            (id, item_id, custom_name, status, quantity, target_store, memo, list_id,
             estimated_category_id, category_estimation_source, category_estimation_confidence)
        VALUES (?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?)
        """,
        (purchase_id, item_id, custom_name, quantity, target_store, memo, list_id,
         estimate["category_id"] if estimate else None,
         estimate["source"] if estimate else None,
         estimate["confidence"] if estimate else None),
        commit=True,
    )
    origin = "品目マスタ" if item_id else "単発品"
    estimate_note = "（売場推定あり）" if estimate else ""
    return f"{origin}「{name}」を買い物リストに追加しました{estimate_note}（数量: {quantity}, リストID: {list_id}, 項目ID: {purchase_id}）。"


@mcp.tool(
    name="update_purchase_status",
    description="買い物リストの状態を変更します。対象は一覧に表示されたリストIDで指定してください。",
)
def update_purchase_status(purchase_item_id: str, status: str = "purchased") -> str:
    """status は pending, purchased, skipped のいずれか。購入済みにすると購入時刻を記録します。"""
    if status not in {"pending", "purchased", "skipped"}:
        return "status は pending, purchased, skipped のいずれかを指定してください。"
    row = _query_db(
        "SELECT id FROM purchase_items WHERE id = ?",
        (purchase_item_id,),
        fetchone=True,
    )
    if not row:
        return f"買い物リストID「{purchase_item_id}」が見つかりません。先に一覧を取得してください。"

    _query_db(
        "UPDATE purchase_items SET status = ?, "
        "purchased_at = CASE WHEN ? = 'purchased' THEN strftime('%Y-%m-%dT%H:%M:%fZ','now') ELSE NULL END "
        "WHERE id = ?",
        (status, status, purchase_item_id),
        commit=True,
    )
    return f"買い物リスト項目 {purchase_item_id} の状態を {status} に更新しました。"


@mcp.tool(
    name="list_inventory",
    description="品目マスタに登録されている消耗品、備品・家電、ほしいものを一覧表示します。",
)
def list_inventory(item_type: str | None = None) -> str:
    """item_type は consumable, equipment, wishlist のいずれか。省略時は全件。"""
    if item_type is not None and item_type not in {"consumable", "equipment", "wishlist"}:
        return "item_type は consumable, equipment, wishlist のいずれかです。"
    query = """
        SELECT i.id, i.name, i.item_type, c.name AS category_name,
               l.name AS location_name, i.spec, i.notes
        FROM items AS i
        LEFT JOIN categories AS c ON i.category_id = c.id
        LEFT JOIN locations AS l ON i.location_id = l.id
    """
    params: tuple = ()
    if item_type:
        query += " WHERE i.item_type = ?"
        params = (item_type,)
    query += " ORDER BY COALESCE(c.sort_order, 999), i.name"
    items = _query_db(query, params)
    if not items:
        return "品目マスタは空です。"

    lines = ["品目マスタ:"]
    for item in items:
        category = item["category_name"] or "分類なし"
        location = f" / 保管場所: {item['location_name']}" if item["location_name"] else ""
        spec = f" / スペック: {item['spec']}" if item["spec"] else ""
        notes = f" / メモ: {item['notes']}" if item["notes"] else ""
        lines.append(f"- [{item['item_type']}] {item['name']} ({category}){location}{spec}{notes} (ID: {item['id']})")
    return "\n".join(lines)


def _unique_id_by_name(table: str, name: str, label: str) -> tuple[str | None, str | None]:
    # Table is selected only from fixed literals below, never from user input.
    rows = _query_db(f"SELECT id, name FROM {table} WHERE name = ? COLLATE NOCASE ORDER BY id LIMIT 2", (name,))
    if not rows:
        return None, f"{label}「{name}」が見つかりません。先に登録するか、名称を確認してください。"
    if len(rows) > 1:
        return None, f"{label}「{name}」が複数あります。より一意な名称を指定してください。"
    return rows[0]["id"], None


@mcp.tool(
    name="list_categories_and_locations",
    description="品目登録で指定できるカテゴリと保管場所の一覧を取得します。",
)
def list_categories_and_locations() -> str:
    """カテゴリ名と、階層パス付きの保管場所を一覧表示します。"""
    categories = _query_db("SELECT name FROM categories ORDER BY sort_order, name")
    locations = _query_db("SELECT id, name, parent_id FROM locations ORDER BY name")
    by_id = {loc["id"]: loc for loc in locations}

    def location_path(location_id: str) -> str:
        parts: list[str] = []
        seen: set[str] = set()
        current_id: str | None = location_id
        while current_id and current_id in by_id and current_id not in seen:
            seen.add(current_id)
            current = by_id[current_id]
            parts.append(current["name"])
            current_id = current["parent_id"]
        return " → ".join(reversed(parts))

    category_lines = [f"- {row['name']}" for row in categories] or ["- (なし)"]
    location_lines = [f"- {location_path(row['id'])}" for row in locations] or ["- (なし)"]
    return "カテゴリ:\n" + "\n".join(category_lines) + "\n保管場所:\n" + "\n".join(location_lines)


@mcp.tool(
    name="register_item",
    description="品目マスタに消耗品、備品・家電、ほしいものを登録します。カテゴリ・保管場所は任意です。",
)
def register_item(
    name: str,
    item_type: str = "consumable",
    category_name: str | None = None,
    location_name: str | None = None,
    spec: dict[str, Any] | None = None,
    notes: str | None = None,
) -> str:
    """item_type: consumable（消耗品）, equipment（備品・家電）, wishlist（ほしいもの）。"""
    name = name.strip()
    if not name:
        return "品名を空にはできません。"
    if item_type not in {"consumable", "equipment", "wishlist"}:
        return "item_type は consumable, equipment, wishlist のいずれかです。"

    category_id = None
    if category_name:
        category_id, error = _unique_id_by_name("categories", category_name.strip(), "カテゴリ")
        if error:
            return error
    location_id = None
    if location_name:
        location_id, error = _unique_id_by_name("locations", location_name.strip(), "保管場所")
        if error:
            return error

    item_id = f"item_{uuid.uuid4().hex[:12]}"
    spec_json = json.dumps(spec, ensure_ascii=False) if spec is not None else None
    _query_db(
        """
        INSERT INTO items (id, name, category_id, location_id, item_type, spec, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (item_id, name, category_id, location_id, item_type, spec_json, notes),
        commit=True,
    )
    return f"品目「{name}」を {item_type} として登録しました（ID: {item_id}）。"
