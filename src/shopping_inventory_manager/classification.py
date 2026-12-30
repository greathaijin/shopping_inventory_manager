"""Aisle/category estimation for ad-hoc shopping entries.

When TYPESAFE_API_KEY is configured, use Jev's typed Choice classification.
Otherwise use a small local Japanese keyword classifier so the feature remains
available offline and does not make implicit paid API calls.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

JEV_ENDPOINT = os.getenv("TYPESAFE_API_URL", "https://api.typesafe.ai/v1/systemone")
JEV_MODEL = os.getenv("TYPESAFE_MODEL", "jev-latest")

# Keywords are intentionally conservative and map to the seeded aisle taxonomy.
KEYWORDS: dict[str, tuple[str, ...]] = {
    "冷凍食品": ("冷凍", "アイス", "氷"),
    "野菜": ("野菜", "なす", "ナス", "茄子", "かぼちゃ", "カボチャ", "南瓜", "キャベツ", "レタス", "白菜", "ねぎ", "ネギ", "玉ねぎ", "たまねぎ", "人参", "にんじん", "大根", "じゃがいも", "きゅうり", "トマト", "ピーマン", "きのこ", "しいたけ", "果物", "りんご", "バナナ", "いちご"),
    "魚": ("魚", "鮭", "さけ", "サーモン", "まぐろ", "マグロ", "刺身", "さしみ", "鯖", "さば", "あじ", "鯵", "えび", "エビ", "いか", "イカ", "たこ", "タコ", "魚介"),
    "肉": ("肉", "牛肉", "豚肉", "鶏肉", "鶏", "ひき肉", "挽肉", "ベーコン", "ソーセージ", "ウインナー"),
    "卵・乳製品": ("卵", "たまご", "玉子", "牛乳", "ミルク", "ヨーグルト", "チーズ", "バター", "生クリーム"),
    "日用品": ("洗剤", "シャンプー", "リンス", "歯ブラシ", "歯磨き", "ティッシュ", "トイレットペーパー", "ラップ", "電池", "ゴミ袋", "ごみ袋", "スポンジ", "石けん", "せっけん", "ボディソープ"),
    "その他食品": ("パン", "米", "ごはん", "醤油", "しょうゆ", "味噌", "みそ", "塩", "砂糖", "油", "豆腐", "納豆", "惣菜", "お惣菜", "コロッケ", "カレー", "麺", "うどん", "そば", "パスタ", "お菓子", "飲料", "水", "お茶", "コーヒー", "ジュース"),
}


def _local_choice(name: str, categories: list[dict[str, Any]]) -> dict[str, Any] | None:
    normalized = name.casefold()
    for category_name, terms in KEYWORDS.items():
        if any(term.casefold() in normalized for term in terms):
            category = next((c for c in categories if c["name"] == category_name), None)
            if category:
                return {"category_id": category["id"], "source": "heuristic", "confidence": 0.55}
    return None


def estimate_category(name: str, categories: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return a category estimate with provenance; never fail purchase creation."""
    if not name or not categories:
        return None

    api_key = os.getenv("TYPESAFE_API_KEY", "").strip()
    if api_key:
        try:
            criteria = {
                category["id"]: f"商品名が主にこの売場・カテゴリに該当: {category['name']}"
                for category in categories
            }
            response = httpx.post(
                os.getenv("TYPESAFE_API_URL", JEV_ENDPOINT),
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": os.getenv("TYPESAFE_MODEL", JEV_MODEL),
                    "state": name,
                    "questions": {
                        "aisle": {
                            "type": "choice",
                            "instructions": "この商品を購入するスーパーの主な売場カテゴリを選んでください。分からない場合はその他食品を選んでください。",
                            "criteria": criteria,
                        }
                    },
                },
                timeout=5.0,
            )
            response.raise_for_status()
            answer = response.json().get("answers", {}).get("aisle", {})
            category_id = answer.get("choice")
            if category_id not in {category["id"] for category in categories}:
                category_name = answer.get("choice")
                category_id = next((c["id"] for c in categories if c["name"] == category_name), None)
            if category_id:
                confidence = answer.get("confidence")
                if confidence is None:
                    confidence = (answer.get("probabilities") or {}).get(category_id, 0.0)
                try:
                    confidence = float(confidence)
                except (TypeError, ValueError):
                    confidence = 0.0
                return {"category_id": category_id, "source": "jev", "confidence": confidence}
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            # A model/network issue must not block adding an item; use offline rules.
            pass

    return _local_choice(name, categories)
