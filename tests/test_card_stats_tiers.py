from contextlib import redirect_stdout
from datetime import date, timedelta
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from PIL import Image

from valshop import run_daily
from valshop.card import _fetch_image, render_shop_card, upload_latest_card
from valshop.github_api import GitHubError
from valshop.icons import build_lookup, build_tier_lookup, tier_from_quality
from valshop.mail import shop_message
from valshop.render import md_escape, render, sanitize, shop_tiers
from valshop.stats import advance, rate_today
from valshop.zhangwa import is_allowed_check_sig_url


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
        icon_lookup = build_lookup(skins)
        self.assertTrue(icon_lookup(items[0]).startswith("https://media.valorant-api.com/"))
        tier_lookup = build_tier_lookup(skins)
        tiers = shop_tiers(items, tier_lookup)
        self.assertEqual(tiers, ["尊享", "传奇", "豪华", "传奇"])
        self.assertEqual(tier_from_quality("blue"), "精选")
        self.assertEqual(tier_from_quality("unknown"), "")

    def test_luck_rating_and_true_30_day_calendar_window(self):
        self.assertEqual(rate_today([1590, 1590, 1290, 890], ["传奇", "传奇", "尊享", "豪华"])[0], "欧皇附体")
        self.assertEqual(rate_today([1290, 1290, 890, 890], ["尊享", "尊享", "豪华", "豪华"])[0], "小欧一把")
        self.assertEqual(rate_today([1290, 890, 690, 690], ["尊享", "豪华", "精选", "精选"])[0], "平平无奇")
        self.assertEqual(rate_today([890, 890, 690, 690], ["豪华", "豪华", "精选", "精选"])[0], "非酋保底")

        items = SAMPLE["data"][0]["list"]
        tiers = ["尊享", "传奇", "豪华", "传奇"]
        # Sept 1 must be excluded from [2026-11-08, 2026-12-07] window
        stale = {"days": {"2026-09-01": {"prices": [1, 1, 1, 1], "tiers": ["精选"] * 4}}}
        state, summary = advance(stale, date(2026, 12, 7), items, tiers)
        self.assertEqual(list(state["days"]), ["2026-12-07"])
        self.assertEqual(summary["total_days"], 1)
        self.assertIn("近 30 天统计（已记录 1 天", summary["lines"][2])

        # Rolling 32 consecutive days retains exact 30 calendar days
        start = date(2026, 11, 1)
        state = {"days": {}}
        for offset in range(32):
            state, summary = advance(state, start + timedelta(days=offset), items, tiers)
        self.assertEqual(len(state["days"]), 30)
        self.assertEqual(summary["total_days"], 30)
        self.assertEqual(summary["total_skins"], 120)
        state2, _ = advance(state, start + timedelta(days=31), items, tiers)
        self.assertEqual(state, state2)

    def test_sanitize_scrubs_nonzero_qq_uin_cross_field_and_keeps_zero(self):
        raw = {
            "result": 0,
            "data": [
                {
                    "key": "dailystore",
                    "list": [
                        {
                            "goods_name": "玩家123456789专属皮肤",
                            "goods_pic": "https://game.gtimg.cn/images/val/o123456789.png",
                            "rmb_price": 1590,
                        },
                        {
                            "goods_name": "正常皮肤 0",
                            "goods_pic": "https://game.gtimg.cn/images/val/normal0.png",
                            "rmb_price": 890,
                        },
                    ],
                }
            ],
        }
        cleaned = sanitize(raw, {"user_id": "u1", "wt": "t1", "uin": 123456789})
        items = cleaned["data"][0]["list"]
        self.assertIsNone(items[0]["goods_name"])
        self.assertIsNone(items[0]["goods_pic"])
        self.assertEqual(items[1]["goods_name"], "正常皮肤 0")
        self.assertEqual(items[1]["goods_pic"], "https://game.gtimg.cn/images/val/normal0.png")

        # Placeholder uin=0 must NOT scrub "0" in normal names/prices
        cleaned_zero = sanitize(raw, {"user_id": "u1", "wt": "t1", "uin": 0})
        self.assertEqual(cleaned_zero["data"][0]["list"][1]["goods_name"], "正常皮肤 0")
        self.assertEqual(cleaned_zero["data"][0]["list"][1]["rmb_price"], 890)

    def test_fetch_image_rejects_cross_domain_redirect_and_oversized_pixels(self):
        class FakeOpener:
            def open(self, req, timeout=10):
                raise HTTPError(req.full_url, 302, "Found", {"Location": "https://evil.invalid/x.png"}, None)

        with patch("valshop.card.build_opener", return_value=FakeOpener()):
            self.assertIsNone(_fetch_image("https://media.valorant-api.com/weaponskins/a/displayicon.png"))

        # Oversized pixel bomb check
        buf = BytesIO()
        Image.new("RGB", (20, 20), "red").save(buf, format="PNG")
        small_png = buf.getvalue()

        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, limit):
                return small_png

        class FakeSmallOpener:
            def open(self, req, timeout=10):
                return FakeResp()

        with patch("valshop.card.build_opener", return_value=FakeSmallOpener()), \
             patch("valshop.card.MAX_IMAGE_PIXELS", 100):
            self.assertIsNone(_fetch_image("https://media.valorant-api.com/weaponskins/a/displayicon.png"))

    def test_luck_stats_failures_do_not_block_daily_issue(self):
        for err in (GitHubError(403), ValueError("corrupted json")):
            with self.subTest(err=type(err).__name__), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                output = directory / "output"
                log = StringIO()
                with patch.dict(
                    os.environ,
                    MODE="simple",
                    WISHLIST="",
                    WISHLIST_ONLY="false",
                    SHOP_LOGIN=json.dumps({"user_id": "u1", "wt": "t1"}),
                    GITHUB_OUTPUT=str(output),
                    GITHUB_REPOSITORY="alice/val-shop-personal",
                    GH_TOKEN="tok",
                ), patch.object(run_daily, "list_issues", return_value=[]), \
                   patch.object(run_daily, "fetch_shop", return_value=SAMPLE), \
                   patch.object(run_daily, "record_luck", side_effect=err), \
                   redirect_stdout(log):
                    run_daily.prepare(directory, "alice")
                self.assertIn("publish=true", output.read_text(encoding="utf8"))
                self.assertTrue((directory / "issue.json").is_file())
                self.assertIn("::warning::", log.getvalue())

    def test_render_escapes_markdown_injection_and_links_card(self):
        injected = {
            "result": 0,
            "data": [{
                "key": "dailystore",
                "list": [{
                    "goods_name": "[点我](https://evil.invalid) @everyone `code`",
                    "rmb_price": 1290,
                    "quality": "pink",
                }],
            }],
        }
        title, body = render(
            injected, date(2026, 12, 7), "alice", "full", "",
            images=[""], tiers=["尊享"], luck=["欧气统计", "今日评级：小欧一把"],
            diary=["蹲皮日记", "蹲皮进度：@admin [x](https://evil.invalid)（第 1 天）"],
            card_url="https://github.com/alice/val-shop-personal/actions/runs/123#artifacts",
        )
        self.assertEqual(title, "【每日商店】2026-12-07")
        self.assertNotIn("[点我](https://evil.invalid)", body)
        self.assertNotIn("@everyone", body)
        self.assertNotIn("@admin", body)
        self.assertIn("@\u200beveryone", body)
        self.assertIn("查看/下载今日商店卡片长图", body)
        self.assertTrue(body.startswith("@alice\n"))
        self.assertEqual(md_escape("[a](b)"), r"\[a\]\(b\)")

    def test_mail_embeds_inline_card_and_tiers(self):
        png_stub = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        msg = shop_message(
            SAMPLE, "【每日商店】2026-12-07", "full", "a@example.com", "b@example.com",
            images=[""] * 4, tiers=["尊享", "传奇", "豪华", "传奇"],
            luck=["欧气统计", "今日评级：欧皇附体"], card_bytes=png_stub,
        )
        raw = msg.as_string()
        self.assertIn("Content-ID: <shop-card>", raw)
        self.assertIn("Content-Disposition: inline", raw)
        self.assertIn("shop-card.png", raw)
        html_part = msg.get_body(preferencelist=("html",))
        html_text = html_part.get_content()
        self.assertIn("cid:shop-card", html_text)
        self.assertIn("品质", html_text)
        self.assertIn("欧皇附体", html_text)

    def test_render_shop_card_and_immutable_commit_url(self):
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
            with patch.dict(os.environ, GITHUB_REPOSITORY="alice/val-shop-personal", GH_TOKEN="tok"), \
                 patch("valshop.card.send", side_effect=[GitHubError(404), {"commit": {"sha": "deadbeef"}}]):
                url = upload_latest_card(out, date(2026, 12, 7))
            self.assertEqual(url, "https://github.com/alice/val-shop-personal/blob/deadbeef/state/latest_shop.png")

    def test_check_sig_url_allowlist(self):
        self.assertTrue(is_allowed_check_sig_url("https://ssl.ptlogin2.qq.com/check_sig?keystr=1"))
        self.assertTrue(is_allowed_check_sig_url("https://ptlogin2.qq.com/check_sig?a=1"))
        self.assertFalse(is_allowed_check_sig_url("http://ssl.ptlogin2.qq.com/check_sig?a=1"))
        self.assertFalse(is_allowed_check_sig_url("https://evil.invalid/check_sig?a=1"))
        self.assertFalse(is_allowed_check_sig_url("https://ssl.ptlogin2.qq.com/other?check_sig=1"))


if __name__ == "__main__":
    unittest.main()
