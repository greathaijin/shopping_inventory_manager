from contextlib import asynccontextmanager
import os
import secrets
import uuid
import json
from datetime import datetime
from typing import Any, List, Optional
import sqlite3
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.responses import JSONResponse
from mcp.server.transport_security import TransportSecuritySettings

from .db import get_db, init_db
from .models import (
    CategoryResponse, CategoryCreate,
    LocationResponse, LocationCreate, LocationTreeNode,
    ItemResponse, ItemCreate,
    PurchaseItemResponse, PurchaseItemCreate, PurchaseDetails,
    ShoppingListCreate, ShoppingListResponse
)
from .classification import estimate_category
from .mcp_server import mcp

allowed_mcp_hosts = [
    entry.strip()
    for entry in os.getenv(
        "MCP_ALLOWED_HOSTS",
        "localhost,localhost:*,127.0.0.1,127.0.0.1:*,testserver,testserver:*,100.127.253.104:*,eplekake-med-kanel:*,eplekake-med-kanel.tail93643d.ts.net:*",
    ).split(",")
    if entry.strip()
]
mcp_http = mcp.streamable_http_app(
    streamable_http_path="/",
    json_response=True,
    stateless_http=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed_mcp_hosts,
        allowed_origins=[],
    ),
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db(seed=True)
    async with mcp_http.router.lifespan_context(mcp_http):
        yield

app = FastAPI(
    title="Shopping & Inventory Manager API",
    description="買い物リストと備品管理（階層型保管場所・動線ソート対応）",
    version="0.3.1",
    lifespan=lifespan
)

app.mount("/mcp", mcp_http)

# Static files (PWA Frontend)
app.mount("/static", StaticFiles(directory=str(Path(__file__).resolve().parent / "static")), name="static")

@app.get("/")
def root():
    return FileResponse(str(Path(__file__).resolve().parent / "static" / "index.html"))

@app.get("/sw.js", include_in_schema=False)
def service_worker():
    return FileResponse(Path(__file__).resolve().parent / "static" / "sw.js", media_type="text/javascript")

@app.middleware("http")
async def protect_mcp(request: Request, call_next):
    if request.url.path == "/mcp" or request.url.path.startswith("/mcp/"):
        expected = os.getenv("MCP_AUTH_TOKEN", "").strip()
        if not expected:
            return JSONResponse({"detail": "MCP endpoint is not configured"}, status_code=503)
        supplied = request.headers.get("authorization", "")
        scheme, _, token = supplied.partition(" ")
        if scheme.lower() != "bearer" or not secrets.compare_digest(token, expected):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
    return await call_next(request)

@app.get("/health")
def health():
    return {"status": "ok"}

# --- Categories ---
@app.get("/categories", response_model=List[CategoryResponse])
def list_categories(conn: sqlite3.Connection = Depends(get_db)):
    rows = conn.execute("SELECT * FROM categories ORDER BY sort_order ASC, name ASC").fetchall()
    return [dict(r) for r in rows]

@app.post("/categories", response_model=CategoryResponse)
def create_category(cat: CategoryCreate, conn: sqlite3.Connection = Depends(get_db)):
    cid = cat.id or f"cat_{uuid.uuid4().hex[:8]}"
    conn.execute(
        "INSERT INTO categories (id, name, sort_order) VALUES (?, ?, ?)",
        (cid, cat.name, cat.sort_order)
    )
    conn.commit()
    row = conn.execute("SELECT * FROM categories WHERE id = ?", (cid,)).fetchone()
    return dict(row)

# --- Locations ---
@app.get("/locations", response_model=List[LocationResponse])
def list_locations(conn: sqlite3.Connection = Depends(get_db)):
    rows = conn.execute("SELECT * FROM locations ORDER BY name ASC").fetchall()
    return [dict(r) for r in rows]

@app.get("/locations/tree")
def get_location_tree(conn: sqlite3.Connection = Depends(get_db)):
    rows = conn.execute("SELECT * FROM locations").fetchall()
    nodes = {r["id"]: {"id": r["id"], "name": r["name"], "parent_id": r["parent_id"], "description": r["description"], "children": []} for r in rows}
    tree = []
    for loc_id, node in nodes.items():
        parent_id = node["parent_id"]
        if parent_id and parent_id in nodes:
            nodes[parent_id]["children"].append(node)
        else:
            tree.append(node)
    return tree

@app.post("/locations", response_model=LocationResponse)
def create_location(loc: LocationCreate, conn: sqlite3.Connection = Depends(get_db)):
    lid = loc.id or f"loc_{uuid.uuid4().hex[:8]}"
    try:
        conn.execute(
            "INSERT INTO locations (id, name, parent_id, description) VALUES (?, ?, ?, ?)",
            (lid, loc.name, loc.parent_id, loc.description)
        )
        conn.commit()
    except sqlite3.IntegrityError as e:
        raise HTTPException(status_code=400, detail=str(e))
    row = conn.execute("SELECT * FROM locations WHERE id = ?", (lid,)).fetchone()
    return dict(row)

# --- Items ---
@app.get("/items", response_model=List[ItemResponse])
def list_items(item_type: Optional[str] = None, conn: sqlite3.Connection = Depends(get_db)):
    query = "SELECT * FROM items"
    params = []
    if item_type:
        query += " WHERE item_type = ?"
        params.append(item_type)
    query += " ORDER BY created_at DESC"
    rows = conn.execute(query, params).fetchall()
    res = []
    for r in rows:
        d = dict(r)
        if d.get("spec"):
            try:
                d["spec"] = json.loads(d["spec"])
            except Exception:
                pass
        res.append(d)
    return res

@app.post("/items", response_model=ItemResponse)
def create_item(item: ItemCreate, conn: sqlite3.Connection = Depends(get_db)):
    iid = item.id or f"item_{uuid.uuid4().hex[:8]}"
    spec_json = json.dumps(item.spec) if item.spec else None
    try:
        conn.execute(
            "INSERT INTO items (id, name, category_id, location_id, item_type, default_url, spec, notes) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (iid, item.name, item.category_id, item.location_id, item.item_type, item.default_url, spec_json, item.notes)
        )
        conn.commit()
    except sqlite3.IntegrityError as e:
        raise HTTPException(status_code=400, detail=str(e))
    row = conn.execute("SELECT * FROM items WHERE id = ?", (iid,)).fetchone()
    d = dict(row)
    if d.get("spec"):
        d["spec"] = json.loads(d["spec"])
    return d

# --- Shopping Lists ---
@app.get("/shopping-lists", response_model=List[ShoppingListResponse])
def list_shopping_lists(conn: sqlite3.Connection = Depends(get_db)):
    rows = conn.execute("SELECT * FROM shopping_lists ORDER BY created_at, name").fetchall()
    return [dict(row) for row in rows]

@app.post("/shopping-lists", response_model=ShoppingListResponse, status_code=201)
def create_shopping_list(data: ShoppingListCreate, conn: sqlite3.Connection = Depends(get_db)):
    name = data.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="List name cannot be blank")
    list_id = data.id or f"list_{uuid.uuid4().hex[:12]}"
    try:
        conn.execute("INSERT INTO shopping_lists (id, name) VALUES (?, ?)", (list_id, name))
        conn.commit()
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Shopping list ID already exists") from exc
    return dict(conn.execute("SELECT * FROM shopping_lists WHERE id = ?", (list_id,)).fetchone())

@app.delete("/shopping-lists/{list_id}", status_code=204)
def delete_shopping_list(list_id: str, conn: sqlite3.Connection = Depends(get_db)):
    if list_id == "list_default":
        raise HTTPException(status_code=400, detail="The default shopping list cannot be deleted")
    conn.execute("DELETE FROM purchase_items WHERE list_id = ?", (list_id,))
    cursor = conn.execute("DELETE FROM shopping_lists WHERE id = ?", (list_id,))
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Shopping list not found")
    conn.commit()
    return None

# --- Purchase Items (複数リスト・売場動線順) ---
_PURCHASE_SELECT = (
    "SELECT p.*, COALESCE(i.name, p.custom_name) AS item_name, i.default_url, "
    "c.name AS category_name, COALESCE(c.sort_order, 999) AS category_sort_order "
    "FROM purchase_items p "
    "LEFT JOIN items i ON p.item_id = i.id "
    "LEFT JOIN categories c ON c.id = COALESCE(i.category_id, p.estimated_category_id) "
)

@app.get("/shopping-checklist", response_model=List[PurchaseItemResponse])
def shopping_checklist(conn: sqlite3.Connection = Depends(get_db)):
    """Pending items by aisle across lists, followed by purchases, newest first."""
    rows = conn.execute(
        _PURCHASE_SELECT
        + " WHERE p.status IN ('pending', 'purchased')"
        " ORDER BY p.status, CASE WHEN p.status = 'purchased' THEN p.purchased_at END DESC,"
        " category_sort_order, item_name COLLATE NOCASE, p.id"
    ).fetchall()
    return [dict(row) for row in rows]

@app.get("/purchase-items", response_model=List[PurchaseItemResponse])
def list_purchase_items(
    status: Optional[str] = "pending",
    list_id: str = "list_default",
    conn: sqlite3.Connection = Depends(get_db),
):
    query = _PURCHASE_SELECT + " WHERE p.list_id = ?"
    params: list[Any] = [list_id]
    if status:
        query += " AND p.status = ?"
        params.append(status)
    query += " ORDER BY category_sort_order ASC, item_name COLLATE NOCASE ASC"
    rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]

@app.post("/purchase-items", response_model=PurchaseItemResponse, status_code=201)
def add_purchase_item(p: PurchaseItemCreate, conn: sqlite3.Connection = Depends(get_db)):
    if not p.item_id and not (p.custom_name and p.custom_name.strip()):
        raise HTTPException(status_code=400, detail="Either item_id or custom_name must be provided")
    if not conn.execute("SELECT 1 FROM shopping_lists WHERE id = ?", (p.list_id,)).fetchone():
        raise HTTPException(status_code=404, detail="Shopping list not found")
    if p.item_id:
        item = conn.execute("SELECT id, name, category_id FROM items WHERE id = ?", (p.item_id,)).fetchone()
        if not item:
            raise HTTPException(status_code=400, detail="Item not found")
        item_name = item["name"]
        estimate = None
        if not item["category_id"]:
            cats = [dict(row) for row in conn.execute("SELECT id, name, sort_order FROM categories ORDER BY sort_order, name")]
            estimate = estimate_category(item_name, cats)
    else:
        item_name = p.custom_name.strip()
        cats = [dict(row) for row in conn.execute("SELECT id, name, sort_order FROM categories ORDER BY sort_order, name")]
        estimate = estimate_category(item_name, cats)
    pid = p.id or f"pur_{uuid.uuid4().hex[:8]}"
    try:
        conn.execute(
            "INSERT INTO purchase_items "
            "(id, item_id, custom_name, status, quantity, target_store, custom_url, memo, list_id, "
            "estimated_category_id, category_estimation_source, category_estimation_confidence) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (pid, p.item_id, p.custom_name, p.status, p.quantity, p.target_store, p.custom_url, p.memo,
             p.list_id, estimate["category_id"] if estimate else None,
             estimate["source"] if estimate else None, estimate["confidence"] if estimate else None),
        )
        conn.commit()
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    row = conn.execute(_PURCHASE_SELECT + " WHERE p.id = ?", (pid,)).fetchone()
    return dict(row)

@app.put("/purchase-items/{pid}/details", response_model=PurchaseItemResponse)
def replace_purchase_details(pid: str, details: PurchaseDetails, conn: sqlite3.Connection = Depends(get_db)):
    """Replace shopping details without modifying purchase status or a linked inventory item."""
    row = conn.execute("SELECT item_id, custom_name FROM purchase_items WHERE id = ?", (pid,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Purchase item not found")
    if not conn.execute("SELECT 1 FROM shopping_lists WHERE id = ?", (details.list_id,)).fetchone():
        raise HTTPException(status_code=404, detail="Shopping list not found")

    name = row["custom_name"] if row["item_id"] else (details.custom_name or "").strip()
    if not row["item_id"] and not name:
        raise HTTPException(status_code=422, detail="Item name cannot be blank")
    if name != row["custom_name"]:
        categories = [dict(r) for r in conn.execute("SELECT * FROM categories ORDER BY sort_order, name")]
        estimate = estimate_category(name, categories) or {}
        conn.execute(
            "UPDATE purchase_items SET custom_name = ?, estimated_category_id = ?, "
            "category_estimation_source = ?, category_estimation_confidence = ? WHERE id = ?",
            (name, estimate.get("category_id"), estimate.get("source"), estimate.get("confidence"), pid),
        )
    conn.execute(
        "UPDATE purchase_items SET quantity = ?, target_store = ?, custom_url = ?, memo = ?, list_id = ? WHERE id = ?",
        (details.quantity, details.target_store, details.custom_url, details.memo, details.list_id, pid),
    )
    conn.commit()
    return dict(conn.execute(_PURCHASE_SELECT + " WHERE p.id = ?", (pid,)).fetchone())

@app.patch("/purchase-items/{pid}/status", response_model=PurchaseItemResponse)
def update_purchase_status(pid: str, status: str = Query(..., pattern="^(pending|purchased|skipped)$"), conn: sqlite3.Connection = Depends(get_db)):
    purchased_at = datetime.utcnow().isoformat() if status == "purchased" else None
    cursor = conn.execute(
        "UPDATE purchase_items SET status = ?, purchased_at = ? WHERE id = ?",
        (status, purchased_at, pid),
    )
    conn.commit()
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Not found")
    row = conn.execute(_PURCHASE_SELECT + " WHERE p.id = ?", (pid,)).fetchone()
    return dict(row)
