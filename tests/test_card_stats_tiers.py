from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest

from valshop.card import render_shop_card
from valshop.icons import build_lookup, build_tier_lookup, tier_from_quality
from valshop.mail import shop_message
from valshop.render import render, shop_tiers
from valshop.stats import advance, rate_today


SAMPLE = {
    "result": 0,
    "data": [
        {
            "key": "dailystore",
            "list": [
                {
                    "goods_id": "11111111-1111-1111-1111-111111111111",
                    "goods_name": "侦察力量 幻影",
                    "goods_pic": "https://game.gtimg.cn/images/val/a.png",
                    "rmb_price": 1290,
                    "quality": "pink",
                },
                {
                    "goods_id": "22222222-2222-2222-2222-222222222222",
                    "goods_name": "西部未来 幻影",
                    "goods_pic": "https://game.gtimg.cn/images/val/b.png",
                    "rmb_price": 1590,
                    "quality": "orange",
                },
                {
                    "goods_id": "33333333-3333-3333-3333-333333333333",
                    "goods_name": "浪漫雪国 标配",
                    "goods_pic": "https://game.gtimg.cn/images/val/c.png",
                    "rmb_price": 890,
                    "quality": "green",
                },
                {
                    "goods_id": "44444444-4444-4444-4444-444444444444",
                    "goods_name": "混沌序曲 獠犬",
                    "goods_pic": "https://game.gtimg.cn/images/val/d.png",
                    "rmb_price": 1590,
                    "quality": "orange",
                },
            ],
        }
    ],
}


class TierStatsCardTests(unittest.TestCase):
    def test_tier_lookup_catalog_priority_and_quality_fallback(self):
        skins = [
            {
                "uuid": "11111111-1111-1111-1111-111111111111",
                "displayName": "侦察力量 幻影",
                "contentTierUuid": "60bca009-4182-7998-dee7-b8a2558dc369",
                "displayIcon": "https://media.valorant-api.com/weaponskins/11111111-1111-1111-1111-111111111111/displayicon.png",
            },
            {
                "uuid": "33333333-3333-3333-3333-333333333333",
                "displayName": "浪漫雪国 标配",
                "contentTierUuid": "0cebb8be-46d7-c12a-d306-e9907bfc5a25",
                "displayIcon": "https://media.valorant-api.com/weaponskins/33333333-3333-3333-3333-333333333333/displayicon.png",
            },
        ]
        items = SAMPLE["data"][0]["list"]
        # Backward compat of build_lookup
        icon_lookup = build_lookup(skins)
        self.assertTrue(icon_lookup(items[0]).startswith("https://media.valorant-api.com/"))
        # Tier resolution: catalog UUID first, fallback to quality color
        tier_lookup = build_tier_lookup(skins)
        tiers = shop_tiers(items, tier_lookup)
        self.assertEqual(tiers, ["尊享", "传奇", "豪华", "传奇"])
        self.assertEqual(tier_from_quality("blue"), "精选")
        self.assertEqual(tier_from_quality("unknown"), "")

    def test_luck_rating_and_rolling_30_day_prune(self):
        self.assertEqual(rate_today([1590, 1590, 1290, 890], ["传奇", "传奇", "尊享", "豪华"])[0], "欧皇附体")
        self.assertEqual(rate_today([1290, 1290, 890, 890], ["尊享", "尊享", "豪华", "豪华"])[0], "小欧一把")
        self.assertEqual(rate_today([1290, 890, 690, 690], ["尊享", "豪华", "精选", "精选"])[0], "平平无奇")
        self.assertEqual(rate_today([890, 890, 690, 690], ["豪华", "豪华", "精选", "精选"])[0], "非酋保底")

        items = SAMPLE["data"][0]["list"]
        tiers = ["尊享", "传奇", "豪华", "传奇"]
        start = date(2026, 11, 1)
        state = {"days": {}}
        for offset in range(32):
            state, summary = advance(state, start + timedelta(days=offset), items, tiers)
        self.assertEqual(len(state["days"]), 30)
        self.assertEqual(summary["total_days"], 30)
        self.assertEqual(summary["total_skins"], 120)
        self.assertEqual(summary["badge"], "欧皇附体")
        self.assertIn("欧皇附体", summary["lines"][1])
        # Same-day re-run is idempotent
        state2, _ = advance(state, start + timedelta(days=31), items, tiers)
        self.assertEqual(state, state2)

    def test_render_with_tiers_luck_and_card_link(self):
        tiers = ["尊享", "传奇", "豪华", "传奇"]
        luck = ["欧气统计", "今日评级：欧皇附体（均价 1340 点券）"]
        title, body = render(
            SAMPLE, date(2026, 12, 7), "alice", "full", "侦察力量 幻影",
            images=[""] * 4, tiers=tiers, luck=luck,
            card_url="https://github.com/alice/val-shop-personal/blob/main/state/latest_shop.png",
        )
        self.assertEqual(title, "【心愿单命中】【每日商店】2026-12-07")
        self.assertIn("| 图片 | 皮肤 | 品质 | 价格 |", body)
        self.assertIn("| 尊享 |", body)
        self.assertIn("欧气统计", body)
        self.assertIn("查看/保存今日商店卡片长图", body)

        _, simple_body = render(SAMPLE, date(2026, 12, 7), "alice", "simple", "", tiers=tiers, luck=luck)
        self.assertIn("- 侦察力量 幻影（尊享）：1290 点券", simple_body)
        self.assertIn("欧气统计", simple_body)

    def test_mail_embeds_inline_card_and_tiers(self):
        png_stub = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        msg = shop_message(
            SAMPLE, "【每日商店】2026-12-07", "full", "a@example.com", "b@example.com",
            images=[""] * 4, tiers=["尊享", "传奇", "豪华", "传奇"],
            luck=["欧气统计", "今日评级：欧皇附体"], card_bytes=png_stub,
        )
        raw = msg.as_string()
        self.assertIn("Content-ID: <shop-card>", raw)
        self.assertIn("shop-card.png", raw)
        html_part = msg.get_body(preferencelist=("html",))
        html_text = html_part.get_content()
        self.assertIn("cid:shop-card", html_text)
        self.assertIn("品质", html_text)
        self.assertIn("欧皇附体", html_text)

    def test_render_shop_card_generates_valid_png(self):
        items = SAMPLE["data"][0]["list"]
        tiers = ["尊享", "传奇", "豪华", "传奇"]
        _, luck = advance({}, date(2026, 12, 7), items, tiers)
        wishes = {"侦察力量幻影": ("侦察力量 幻影", "侦察力量 幻影")}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "shop-card.png"
            result = render_shop_card(
                out, date(2026, 12, 7), items, [""] * 4, tiers,
                wishes=wishes, luck=luck, diary=["蹲皮日记", "蹲了 5 天，终于刷出【侦察力量 幻影】！"],
                fetcher=lambda _url: None,
            )
            self.assertEqual(result, out)
            data = out.read_bytes()
            self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertGreater(len(data), 1024)


if __name__ == "__main__":
    unittest.main()
