# Shopping & Inventory Manager (`shopping_inventory_manager`)

買い物リストと備品管理を行うバックエンドサービスです。FastAPI の REST API に加え、PAW などの MCP クライアントから使える Streamable HTTP MCP endpoint を提供します。

## 主な機能
- 食品カテゴリの動線順ソート（野菜 → 魚 → 肉 → 卵・乳製品 → その他 → 冷凍食品）。
- `parent_id` による可変階層の保管場所ツリー。
- 品目マスタと買い物エントリを分離。マスタにない単発品も買い物リストへ追加可能。
- 家電などの仕様は JSON `spec` で保持。
- MCP は Bearer 認証必須。`MCP_AUTH_TOKEN` 未設定時は endpoint を閉じます。

## テーブル
- `categories`: カテゴリと表示順
- `locations`: 保管場所の自己参照ツリー
- `items`: 消耗品・備品/家電・ほしいもの
- `purchase_items`: 買い物リストと購入状態

## 起動
```bash
cd /workspace/shared/shopping_inventory_manager
uv sync
MCP_AUTH_TOKEN="$(openssl rand -hex 32)" uv run uvicorn shopping_inventory_manager.main:app --host 0.0.0.0 --port 8000
```

## REST API
- `GET /health`
- `GET /categories`
- `GET /locations/tree`
- `GET, POST /items`
- `GET, POST /purchase-items`
- `PATCH /purchase-items/{id}/status`

REST API の認証は既存実装どおり別途ネットワーク制限が必要です。MCP の Bearer 認証が REST API にも適用されるわけではありません。

## MCP
- **Transport**: Streamable HTTP（JSON response / stateless）
- **Endpoint**: `http://<host>:8000/mcp/`（末尾 `/` を含める）
- **Auth**: `Authorization: Bearer <MCP_AUTH_TOKEN>`
- `MCP_AUTH_TOKEN` はランダムな長い値を使い、Git に入れずサーバーの `app.env` に保存してください。
- `MCP_ALLOWED_HOSTS` は必要なら Host allowlist をカンマ区切りで指定します。初期値にはローカル接続とこの環境の Tailscale hostname/IP を含みます。

提供ツール:
- `get_shopping_list(status?)`: 動線順の買い物リスト（status の既定値 `pending`）
- `add_to_shopping_list(name, quantity?, target_store?, memo?)`: 品目マスタに一致すれば紐付け、なければ単発品として追加
- `update_purchase_status(purchase_item_id, status)`: リストIDを指定して状態更新。名前の曖昧一致はしません
- `list_inventory(item_type?)`: 品目マスタの参照
- `list_categories_and_locations()`: 登録可能なカテゴリと階層パスの確認
- `register_item(name, item_type?, category_name?, location_name?, spec?, notes?)`: 品目マスタ登録

PAW の MCP 設定例:
```json
{
  "mcpServers": {
    "shopping-inventory-manager": {
      "type": "streamable-http",
      "url": "http://100.127.253.104:8000/mcp/",
      "headers": {
        "Authorization": "Bearer <MCP_AUTH_TOKEN>"
      }
    }
  }
}
```
実際に登録する際は `MCP_AUTH_TOKEN` を秘匿値管理へ置き、設定やログへ平文で残さないでください。認証値を共有チャットへ貼らないこと。

## 検証
```bash
uv run python tests/test_flow.py
```
