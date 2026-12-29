import sys
from fastapi.testclient import TestClient
from shopping_inventory_manager.main import app
from shopping_inventory_manager.db import init_db

def test_flow():
    # 明示的初期化
    init_db(seed=True)

    with TestClient(app) as client:
        # 1. Health
        r = client.get("/health")
        assert r.status_code == 200, r.text

        # 2. Categories
        r = client.get("/categories")
        assert r.status_code == 200
        cats = r.json()
        assert len(cats) >= 6

        # 3. Location Tree
        r = client.get("/locations/tree")
        assert r.status_code == 200
        tree = r.json()
        assert len(tree) >= 1

        # 4. Create Item (白物家電)
        r = client.post("/items", json={
            "name": "冷蔵庫",
            "category_id": "cat_appliance",
            "location_id": "loc_kitchen",
            "item_type": "equipment",
            "spec": {"model": "NR-F509PX", "maker": "Panasonic", "year": 2024},
            "notes": "キッチン主冷蔵庫"
        })
        assert r.status_code == 200

        # 5. Create Consumables
        r_meat = client.post("/items", json={
            "name": "豚バラ肉",
            "category_id": "cat_meat",
            "location_id": "loc_basket_1",
            "item_type": "consumable"
        })
        meat = r_meat.json()

        r_egg = client.post("/items", json={
            "name": "たまご 10個入",
            "category_id": "cat_dairy",
            "item_type": "consumable"
        })
        egg = r_egg.json()

        # 6. Add Purchase Items (マスタ品 & アドホック単発品)
        client.post("/purchase-items", json={"item_id": egg["id"], "quantity": 1})
        client.post("/purchase-items", json={"item_id": meat["id"], "quantity": 2})
        client.post("/purchase-items", json={"custom_name": "お惣菜コロッケ", "quantity": 3, "memo": "特売"})

        # 7. Check Sort Order (肉: 30 -> 卵: 40 -> 単発: 999)
        r = client.get("/purchase-items?status=pending")
        assert r.status_code == 200
        p_items = r.json()
        assert len(p_items) >= 3
        assert p_items[0]["item_name"] == "豚バラ肉"
        assert p_items[1]["item_name"] == "たまご 10個入"
        assert p_items[2]["item_name"] == "お惣菜コロッケ"

        # 8. Status update
        first_id = p_items[0]["id"]
        r = client.patch(f"/purchase-items/{first_id}/status?status=purchased")
        assert r.status_code == 200
        assert r.json()["status"] == "purchased"

if __name__ == "__main__":
    test_flow()
    print("All integration tests passed successfully.")
