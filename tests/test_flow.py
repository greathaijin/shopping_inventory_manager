import json
import os
import re
import tempfile
from pathlib import Path

# Give each test run an isolated SQLite database and an explicit MCP secret.
_test_db_dir = tempfile.TemporaryDirectory(prefix="shopping-manager-test-")
os.environ["APP_DB_PATH"] = str(Path(_test_db_dir.name) / "test.db")
os.environ.setdefault("MCP_AUTH_TOKEN", "integration-test-token")

from fastapi.testclient import TestClient
from shopping_inventory_manager.main import app
from shopping_inventory_manager.db import init_db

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


def test_flow():
    init_db(seed=True)
    with TestClient(app) as client:
        # REST endpoints remain healthy.
        assert client.get("/health").json() == {"status": "ok"}
        categories = client.get("/categories")
        assert categories.status_code == 200 and len(categories.json()) >= 6
        locations = client.get("/locations/tree")
        assert locations.status_code == 200
        assert locations.json()[2]["children"][0]["children"][0]["name"] == "カゴ①"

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
        match = re.search(r"ID: (pur_[A-Za-z0-9]+)", listed)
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

    print("All REST + MCP Streamable HTTP integration tests passed.")


if __name__ == "__main__":
    test_flow()
