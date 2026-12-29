# 本番デプロイ（Docker + GHCR + self-hosted runner）

Shopping & Inventory Manager は `Falietta_agent` / `Tweet_bookmark_manager` と同様に staging なし、本番環境のみで運用します。`vX.Y.Z` タグを push すると GitHub Actions が `linux/arm64` イメージを GHCR に作り、`shopping-prod` self-hosted runner が本番へ反映します。

## ブランチ運用

```
トピックブランチ (feat/*, fix/*)
  └─ release/vX.Y.Z 宛てに PR

release/vX.Y.Z -> main の PR
  └─ release-draft.yml が Draft Release を作成・更新

Draft Release を Publish（または vX.Y.Z タグを push）
  └─ release.yml が build -> GHCR push -> prod deploy
```

- GHCR 取得には Actions の短命 `GITHUB_TOKEN` を使います。
- `v1.2.3-rc1` のようなプレリリースタグはビルドのみで、本番デプロイしません。

## ホスト配置

```
/srv/shopping-inventory-manager/
  compose.yaml
  .env                  # SHOPPING_MANAGER_TAG 等。deployが更新
  app.env               # MCP_AUTH_TOKEN 等。秘密値を置く。Git管理しない
  data/                 # SQLite app.db
  bin/shopping-inventory-manager-deploy
```

## 初期配置

```bash
sudo install -d -m 0775 -o root -g github-runner /srv/shopping-inventory-manager
sudo install -d -m 0755 -o root -g github-runner /srv/shopping-inventory-manager/bin
sudo install -d -m 0775 -o root -g github-runner /srv/shopping-inventory-manager/data
sudo install -m 0644 deploy/compose.yaml /srv/shopping-inventory-manager/compose.yaml
sudo install -m 0664 -o github-runner -g github-runner deploy/env.example /srv/shopping-inventory-manager/.env
sudo install -m 0640 -o root -g github-runner deploy/app.env.example /srv/shopping-inventory-manager/app.env
sudo install -m 0755 -o github-runner -g github-runner deploy/shopping-inventory-manager-deploy /srv/shopping-inventory-manager/bin/shopping-inventory-manager-deploy
sudo ln -sf /srv/shopping-inventory-manager/bin/shopping-inventory-manager-deploy /usr/local/bin/shopping-inventory-manager-deploy
```

## MCP endpoint の有効化

MCP は変更系ツールを含むため Bearer 認証が必須です。`MCP_AUTH_TOKEN` が空または未設定なら endpoint は `503` で閉じたままです。

1. 秘密管理ツール等で十分長いランダム値を生成します（例: `openssl rand -hex 32`）。この値をチャットや Git に貼らないでください。
2. `/srv/shopping-inventory-manager/app.env` に `MCP_AUTH_TOKEN=<生成した秘密値>` を設定します。必要なら `MCP_ALLOWED_HOSTS` を、接続に使う hostname/IP のみのカンマ区切りで設定します。
3. イメージをデプロイしてから、ホストで `cd /srv/shopping-inventory-manager && docker compose up -d --force-recreate app` を実行し環境変数を読み直します。
4. PAW の MCP server 設定で Streamable HTTP を選び、URL `http://100.127.253.104:8000/mcp/` と `Authorization: Bearer <secret>` を登録します。PAW 側も同じ secret を安全な secret storage に設定します。

この環境の初期 Host allowlist には localhost、Tailscale IP `100.127.253.104`、MagicDNS 名 `eplekake-med-kanel` を含みます。IP/名前を変えた場合は `MCP_ALLOWED_HOSTS` を合わせてください。MCP 以外の REST API はこの Bearer middleware の対象外なので、外部公開範囲は LAN/Tailscale/firewall 側で制限してください。

## 初回デプロイ後の確認

```bash
curl http://100.127.253.104:8000/health
curl http://100.127.253.104:8000/categories
```

MCP の疎通は PAW 側の接続テストから行い、secret を URL やログへ含めないでください。
