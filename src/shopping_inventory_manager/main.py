from contextlib import asynccontextmanager
import os
import secrets
import uuid
import json
from datetime import datetime
from typing import List, Optional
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
    PurchaseItemResponse, PurchaseItemCreate
)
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
    version="0.1.0",
    lifespan=lifespan
)

app.mount("/mcp", mcp_http)

# Static files (PWA Frontend)
app.mount("/static", StaticFiles(directory=str(Path(__file__).resolve().parent / "static")), name="static")

@app.get("/")
def root():
    return FileResponse(str(Path(__file__).resolve().parent / "static" / "index.html"))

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

# --- Purchase Items (買い物リスト: 動線ソート) ---
@app.get("/purchase-items", response_model=List[PurchaseItemResponse])
def list_purchase_items(status: Optional[str] = "pending", conn: sqlite3.Connection = Depends(get_db)):
    query = (
        "SELECT p.*, "
        "COALESCE(i.name, p.custom_name) AS item_name, "
        "c.name AS category_name, "
        "COALESCE(c.sort_order, 999) AS category_sort_order "
        "FROM purchase_items p "
        "LEFT JOIN items i ON p.item_id = i.id "
        "LEFT JOIN categories c ON i.category_id = c.id "
    )
    params = []
    if status:
        query += " WHERE p.status = ?"
        params.append(status)
    # 動線ソート (category_sort_order ASC, item_name ASC)
    query += " ORDER BY category_sort_order ASC, item_name ASC"
    rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]

@app.post("/purchase-items", response_model=PurchaseItemResponse)
def add_purchase_item(p: PurchaseItemCreate, conn: sqlite3.Connection = Depends(get_db)):
    if not p.item_id and not p.custom_name:
        raise HTTPException(status_code=400, detail="Either item_id or custom_name must be provided")
    pid = p.id or f"pur_{uuid.uuid4().hex[:8]}"
    try:
        conn.execute(
            "INSERT INTO purchase_items (id, item_id, custom_name, status, quantity, target_store, custom_url, memo) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (pid, p.item_id, p.custom_name, p.status, p.quantity, p.target_store, p.custom_url, p.memo)
        )
        conn.commit()
    except sqlite3.IntegrityError as e:
        raise HTTPException(status_code=400, detail=str(e))
    
    row = conn.execute(
        "SELECT p.*, "
        "COALESCE(i.name, p.custom_name) AS item_name, "
        "c.name AS category_name, "
        "COALESCE(c.sort_order, 999) AS category_sort_order "
        "FROM purchase_items p "
        "LEFT JOIN items i ON p.item_id = i.id "
        "LEFT JOIN categories c ON i.category_id = c.id "
        "WHERE p.id = ?",
        (pid,)
    ).fetchone()
    return dict(row)

@app.patch("/purchase-items/{pid}/status", response_model=PurchaseItemResponse)
def update_purchase_status(pid: str, status: str = Query(..., pattern="^(pending|purchased|skipped)$"), conn: sqlite3.Connection = Depends(get_db)):
    purchased_at = datetime.utcnow().isoformat() if status == "purchased" else None
    conn.execute(
        "UPDATE purchase_items SET status = ?, purchased_at = ? WHERE id = ?",
        (status, purchased_at, pid)
    )
    conn.commit()
    row = conn.execute(
        "SELECT p.*, "
        "COALESCE(i.name, p.custom_name) AS item_name, "
        "c.name AS category_name, "
        "COALESCE(c.sort_order, 999) AS category_sort_order "
        "FROM purchase_items p "
        "LEFT JOIN items i ON p.item_id = i.id "
        "LEFT JOIN categories c ON i.category_id = c.id "
        "WHERE p.id = ?",
        (pid,)
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    return dict(row)
