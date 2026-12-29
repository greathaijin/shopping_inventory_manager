# Shopping & Inventory Manager (`shopping_inventory_manager`)

買い物リストと備品管理を行うバックエンドサービスです。

## 主な特徴
- **動線順ソート**: 食料品はスーパーの売場動線（野菜 → 魚 → 肉 → 卵・乳製品 → 冷凍食品……）に合わせて `sort_order` で自動ソート。
- **階層型保管場所（Adjacency List）**: リビング → 食料品ワゴン → カゴ① のような大・中・小分類を自己参照ツリー構造で管理。ワゴンの配置替えなども親IDの変更だけで対応可能。
- **品目マスタと買い物リストの分離**: モノ自体の定義（消耗品、白物家電・備品、ほしいものリスト）と、アドホックな単発買い出しを含む買い物リストを分離。
- **単発品（アドホック）対応**: 出先での突発的な買い物も、マスタ先行登録不要で `custom_name` として登録可能。
- **白物家電・型番管理**: `spec` (JSON) フィールドに型番、メーカー、年式などを柔軟に保持可能。
- **Tasmelia / MCP 連携準備**: 残量管理は Tasmelia 側に委譲し、アプリ側は「買うか買わないか（pending/purchased/skipped）」のトランザクション管理に特化。

## テーブル構成
- `categories`: カテゴリマスタ（動線ソート順 `sort_order` を保持）
- `locations`: 保管場所マスタ（`parent_id` による自己参照ツリー）
- `items`: 品目マスタ（消耗品・備品・ほしいもの）
- `purchase_items`: 買い物リスト（`status`: pending / purchased / skipped）

## 起動方法
```bash
# 依存関係の解決と起動
cd /workspace/shared/shopping_inventory_manager
uv run uvicorn shopping_inventory_manager.main:app --host 0.0.0.0 --port 8000 --reload
```

## APIエンドポイント例
- `GET /health`: ヘルスチェック
- `GET /categories`: カテゴリ一覧（動線ソート順）
- `GET /locations/tree`: 保管場所の階層ツリー取得
- `POST /locations`: 保管場所の登録
- `GET /items`: 品目一覧
- `POST /items`: 品目登録（白物家電のspec JSON対応）
- `GET /purchase-items`: 買い物リスト一覧（動線ソート順）
- `POST /purchase-items`: 買い物リストへの追加（マスタ参照または単発品）
- `PATCH /purchase-items/{id}/status`: 購入状態の更新
