# 本番デプロイ（Docker + GHCR + self-hosted runner）

Shopping & Inventory Manager は `Falietta_agent` や `Tweet_bookmark_manager` と同様の構成（staging なし、prod のみ）で、Docker イメージとしてビルド・デプロイします。
`vX.Y.Z` のタグを push すると、GitHub Actions（`.github/workflows/release.yml`）が `linux/arm64` イメージをビルドして GHCR に置き、続けてサーバー上の self-hosted runner がそのイメージへ入れ替えます。

## ブランチ運用ルール

```
トピックブランチ (feat/*, fix/*)
  └─ release/vX.Y.Z 宛てに PR を作成・マージ

release/vX.Y.Z -> main の PR を作成 / 更新
  └─ GitHub Actions (release-draft.yml)
       Draft Release vX.Y.Z を自動作成・自動更新（PR の head コミットをターゲット）

PR マージ後に Draft Release を Publish（または git tag vX.Y.Z && git push origin vX.Y.Z）
  └─ GitHub Actions (release.yml)
       build  : GitHub のランナー → linux/arm64 イメージ → ghcr.io/greathaijin/shopping_inventory_manager:vX.Y.Z
       deploy : サーバーの self-hosted runner（ラベル shopping-prod）
                  └─ shopping-inventory-manager-deploy vX.Y.Z
                       .env のタグを更新 → docker compose pull → up -d → /health 確認
                       healthy にならなければ前のタグに戻し、ジョブは失敗で終わる
```

- GHCR からの取得にはデプロイジョブの `GITHUB_TOKEN`（`packages: read`、ジョブ中のみ有効）を使います。サーバーに長期トークンは置きません。
- `v1.0.0-rc1` のようにハイフンを含むタグはビルドだけ行い、本番環境へのデプロイは行われません。

## サーバーのディレクトリ構成

```
/srv/shopping-inventory-manager/
  compose.yaml                         # deploy/compose.yaml
  .env                                 # deploy/env.example（デプロイごとに SHOPPING_MANAGER_TAG が書き換わる）
  app.env                              # deploy/app.env.example
  data/                                # SQLite DB等の永続ストレージ (app.db)
  bin/shopping-inventory-manager-deploy # deploy/shopping-inventory-manager-deploy
```

## サーバーの初期準備手順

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
