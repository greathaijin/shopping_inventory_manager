import json
import os
import re
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

# Give each test run an isolated SQLite database and an explicit MCP secret.
_test_db_dir = tempfile.TemporaryDirectory(prefix="shopping-manager-test-")
os.environ["APP_DB_PATH"] = str(Path(_test_db_dir.name) / "test.db")
os.environ.setdefault("MCP_AUTH_TOKEN", "integration-test-token")
os.environ.pop("TYPESAFE_API_KEY", None)

from fastapi.testclient import TestClient
from shopping_inventory_manager.main import app
from shopping_inventory_manager.db import init_db
from shopping_inventory_manager.classification import estimate_category

MCP_URL = "/mcp/"
MCP_HEADERS = {
    "Authorization": f"Bearer {os.environ['MCP_AUTH_TOKEN']}",
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


def mcp_request(client: TestClient, request_id: int, method: str, params: dict | None = None) -> dict:
    response = client.post(
        MCP_URL,
        headers=MCP_HEADERS,
        json={"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "error" not in payload, payload
    return payload["result"]


def call_tool(client: TestClient, request_id: int, name: str, arguments: dict) -> str:
    result = mcp_request(client, request_id, "tools/call", {"name": name, "arguments": arguments})
    assert result.get("isError") is not True, result
    return result["content"][0]["text"]


def check_shopping_ui(client: TestClient):
    # Page startup runs independent reads concurrently.
    paths = ["/shopping-lists", "/shopping-checklist", "/locations/tree", "/categories", "/items"]
    with ThreadPoolExecutor(max_workers=len(paths)) as pool:
        for response in pool.map(client.get, paths * 3):
            assert response.status_code == 200, response.text
    assert client.get("/sw.js").status_code == 200
    assert client.get("/static/app.js").status_code == 200

    first = client.post("/shopping-lists", json={"name": "買い出し"}).json()["id"]
    second = client.post("/shopping-lists", json={"name": "補充"}).json()["id"]

    def add(name, list_id):
        response = client.post("/purchase-items", json={"custom_name": name, "list_id": list_id})
        assert response.status_code == 201, response.text
        return response.json()["id"]

    def checklist():
        return [row for row in client.get("/shopping-checklist").json() if row["list_id"] in (first, second)]

    pasta = add("パスタ", first)
    veg = add("なす", second)
    soap = add("ボディソープ", first)
    add("冷凍かぼちゃ", second)
    add("牛乳", second)
    add("鮭", first)
    add("鶏肉", first)
    assert [row["category_name"] for row in checklist()] == [
        "野菜", "魚", "肉", "卵・乳製品", "その他食品", "冷凍食品", "日用品",
    ]
    assert client.patch(f"/purchase-items/{pasta}/status?status=purchased").is_success
    assert client.patch(f"/purchase-items/{soap}/status?status=skipped").is_success
    rows = checklist()
    assert rows[-1]["id"] == pasta and rows[-1]["status"] == "purchased"
    assert len(rows) == 6 and all(row["id"] != soap for row in rows)
    assert rows[0]["id"] == veg

    path = f"/purchase-items/{pasta}/details"
    details = {"custom_name": "かぼちゃ", "quantity": 2, "list_id": second,
               "target_store": "青果店", "custom_url": "https://example.com", "memo": "国産"}
    edited = client.put(path, json=details).json()
    assert all(edited[k] == value for k, value in details.items())
    assert edited["purchased_at"] == rows[-1]["purchased_at"] and edited["category_name"] == "野菜"
    assert client.put(path, json={**details, "list_id": "missing"}).status_code == 404
    assert client.put(path, json={**details, "custom_name": "  "}).status_code == 422
    assert client.patch(f"/purchase-items/{pasta}/status?status=pending").is_success
    assert checklist()[0]["id"] == pasta and checklist()[0]["purchased_at"] is None

    # An inventory-backed purchase always keeps its master name and link.
    item = client.post("/items", json={"name": "石けん", "item_type": "consumable",
                                      "default_url": "https://example.com/soap"}).json()
    entry = client.post("/purchase-items", json={"item_id": item["id"], "list_id": second}).json()
    linked = client.put(f"/purchase-items/{entry['id']}/details", json=details).json()
    assert linked["item_name"] == "石けん" and linked["default_url"] == item["default_url"]
    assert linked["custom_name"] is None and linked["quantity"] == 2
    for list_id in (first, second):
        assert client.delete(f"/shopping-lists/{list_id}").status_code == 204


def test_flow():
    # Start from the old purchase_items schema to exercise an in-place upgrade.
    legacy_conn = sqlite3.connect(os.environ["APP_DB_PATH"])
    legacy_conn.execute(
        "CREATE TABLE purchase_items (id TEXT PRIMARY KEY, item_id TEXT, custom_name TEXT, "
        "status TEXT NOT NULL DEFAULT 'pending', quantity INTEGER NOT NULL DEFAULT 1, "
        "target_store TEXT, custom_url TEXT, memo TEXT, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "purchased_at TIMESTAMP)"
    )
    legacy_conn.execute(
        "INSERT INTO purchase_items (id, custom_name) VALUES ('pur_legacy', '旧データ')"
    )
    legacy_conn.commit()
    legacy_conn.close()

    init_db(seed=True)
    with TestClient(app) as client:
        # REST endpoints remain healthy.
        assert client.get("/health").json() == {"status": "ok"}
        categories = client.get("/categories")
        assert categories.status_code == 200 and len(categories.json()) >= 6
        locations = client.get("/locations/tree")
        assert locations.status_code == 200
        assert locations.json()[2]["children"][0]["children"][0]["name"] == "カゴ①"

        # Legacy rows migrate into the default list, while new lists are isolated.
        shopping_lists = client.get("/shopping-lists")
        assert shopping_lists.status_code == 200
        assert shopping_lists.json()[0]["id"] == "list_default"
        legacy_items = client.get("/purchase-items?status=pending&list_id=list_default").json()
        assert any(item["id"] == "pur_legacy" for item in legacy_items)
        second_list = client.post("/shopping-lists", json={"name": "週末の買い物"})
        assert second_list.status_code == 201, second_list.text
        second_list_id = second_list.json()["id"]
        milk = client.post("/purchase-items", json={"custom_name": "牛乳", "list_id": "list_default"})
        tomato = client.post("/purchase-items", json={"custom_name": "トマト", "list_id": "list_default"})
        meat = client.post("/purchase-items", json={"custom_name": "鶏肉", "list_id": second_list_id})
        assert milk.status_code == tomato.status_code == meat.status_code == 201
        assert milk.json()["category_name"] == "卵・乳製品"
        assert milk.json()["category_estimation_source"] == "heuristic"
        assert tomato.json()["category_name"] == "野菜"
        assert meat.json()["category_name"] == "肉"
        ordered = client.get("/purchase-items?status=pending&list_id=list_default").json()
        assert [item["category_name"] for item in ordered[:2]] == ["野菜", "卵・乳製品"]
        assert all(item["id"] != meat.json()["id"] for item in ordered)
        isolated = client.get(f"/purchase-items?status=pending&list_id={second_list_id}").json()
        assert [item["item_name"] for item in isolated] == ["鶏肉"]
        assert client.delete("/shopping-lists/list_default").status_code == 400
        assert client.delete(f"/shopping-lists/{second_list_id}").status_code == 204
        assert client.get(f"/purchase-items?status=pending&list_id={second_list_id}").json() == []
        invalid_list = client.post("/purchase-items", json={"custom_name": "不明リスト", "list_id": "missing"})
        assert invalid_list.status_code == 404
        check_shopping_ui(client)

        # Jev Choice classification is used when configured; no external request is made here.
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"answers": {"aisle": {"choice": "cat_veg", "confidence": 0.83}}}
        categories_data = client.get("/categories").json()
        with patch.dict(os.environ, {"TYPESAFE_API_KEY": "test-key"}), patch(
            "shopping_inventory_manager.classification.httpx.post", return_value=response
        ) as jev_post:
            jev_result = estimate_category("未知の青果", categories_data)
        assert jev_result == {"category_id": "cat_veg", "source": "jev", "confidence": 0.83}
        assert jev_post.call_args.kwargs["json"]["questions"]["aisle"]["type"] == "choice"

        # MCP stays closed if no server-side secret is configured.
        configured_token = os.environ.pop("MCP_AUTH_TOKEN", None)
        unconfigured = client.post(MCP_URL, json={"jsonrpc": "2.0", "id": 89, "method": "tools/list"})
        if configured_token is not None:
            os.environ["MCP_AUTH_TOKEN"] = configured_token
        assert unconfigured.status_code == 503

        # MCP is closed without bearer auth and accepts the valid secret.
        unauth = client.post(MCP_URL, json={"jsonrpc": "2.0", "id": 90, "method": "tools/list"})
        assert unauth.status_code == 401

        initialized = mcp_request(
            client,
            1,
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "integration-test", "version": "1"},
            },
        )
        assert initialized["serverInfo"]["name"] == "shopping-inventory-manager"

        tool_names = {tool["name"] for tool in mcp_request(client, 2, "tools/list")["tools"]}
        assert {
            "get_shopping_list",
            "list_shopping_lists",
            "create_shopping_list",
            "add_to_shopping_list",
            "update_purchase_status",
            "list_inventory",
            "list_categories_and_locations",
            "register_item",
        } <= tool_names

        # Register an equipment item with category/location and JSON specs.
        created = call_tool(
            client,
            3,
            "register_item",
            {
                "name": "テスト冷蔵庫",
                "item_type": "equipment",
                "category_name": "家電・備品",
                "location_name": "カゴ①",
                "spec": {"model": "TEST-001", "maker": "テストメーカー"},
            },
        )
        assert "テスト冷蔵庫" in created
        inventory = call_tool(client, 4, "list_inventory", {"item_type": "equipment"})
        assert "テスト冷蔵庫" in inventory and "TEST-001" in inventory

        # Add an unknown name as an ad-hoc purchase, then read and mark it bought.
        added = call_tool(
            client,
            5,
            "add_to_shopping_list",
            {"name": "MCP単発テスト品", "quantity": 2, "memo": "integration"},
        )
        assert "MCP単発テスト品" in added
        listed = call_tool(client, 6, "get_shopping_list", {"status": "pending"})
        assert "MCP単発テスト品 ×2" in listed
        match = re.search(r"MCP単発テスト品 ×2.*\(ID: (pur_[A-Za-z0-9]+)\)", listed)
        assert match, listed
        purchase_id = match.group(1)

        updated = call_tool(
            client,
            7,
            "update_purchase_status",
            {"purchase_item_id": purchase_id, "status": "purchased"},
        )
        assert "purchased" in updated
        remaining = call_tool(client, 8, "get_shopping_list", {"status": "pending"})
        assert "MCP単発テスト品" not in remaining
        purchased = call_tool(client, 9, "get_shopping_list", {"status": "purchased"})
        assert "MCP単発テスト品 ×2" in purchased

        options = call_tool(client, 10, "list_categories_and_locations", {})
        assert "野菜" in options and "キッチン → 食料品ワゴン → カゴ①" in options
        created_list = call_tool(client, 11, "create_shopping_list", {"name": "MCP専用リスト"})
        list_match = re.search(r"ID: (list_[A-Za-z0-9]+)", created_list)
        assert list_match, created_list
        mcp_list_id = list_match.group(1)
        call_tool(client, 12, "add_to_shopping_list", {"name": "鮭", "list_id": mcp_list_id})
        selected_list = call_tool(client, 13, "get_shopping_list", {"list_id": mcp_list_id})
        assert "MCP専用リスト" in selected_list and "[魚] 鮭 (推定)" in selected_list

    print("All REST + MCP Streamable HTTP integration tests passed.")


if __name__ == "__main__":
    test_flow()
