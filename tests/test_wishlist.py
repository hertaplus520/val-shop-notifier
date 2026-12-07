import base64
from contextlib import redirect_stdout
from datetime import date, timedelta
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from valshop import mail, run_daily, wishlist
from valshop.github_api import GitHubError, Setup


DAY = date(2099, 1, 1)
ITEM = dict(goods_name="离子 狂徒", rmb_price=1, goods_pic="https://game.gtimg.cn/images/val/item.png")
SAMPLE = {"data": [{"key": "dailystore", "list": [ITEM]}]}


class TrackerTests(unittest.TestCase):
    def test_full_name_both_commas_unicode_spaces_case_and_duplicates(self):
        items = [ITEM, {"goods_name": "Ion Phantom"}]
        wishes = wishlist.match_wishes("离子狂徒， 离子　狂徒,ION\tphanTOM，离子 战神, 离子", items)
        self.assertEqual([hit for _, hit in wishes.values()], ["离子 狂徒", "Ion Phantom", None, None])
        self.assertEqual(wishlist.match_wishes(" ， ,  ", items), {})

    def test_cross_day_retries_reset_and_new_streak(self):
        missed = wishlist.match_wishes("离子 狂徒", [])
        hit = wishlist.match_wishes("离子狂徒", [ITEM])
        state = {}
        for offset in range(17):
            day = DAY + timedelta(days=offset)
            state, diary = wishlist.advance(state, missed, day)
            self.assertIn(f"离子 狂徒（第 {offset + 1} 天）", diary[-1])
            self.assertEqual(wishlist.advance(state, missed, day), (state, diary))
        day = DAY + timedelta(days=17)
        state, diary = wishlist.advance(state, hit, day)
        self.assertEqual(diary, ["蹲皮日记", "蹲了 18 天，终于刷出【离子 狂徒】！"])
        self.assertEqual(state["离子狂徒"], dict(start_date=str(DAY), miss_days=0,
                         last_checked_date=str(day), last_hit_date=str(day)))
        self.assertEqual(wishlist.advance(state, hit, day), (state, diary))
        tomorrow = day + timedelta(days=1)
        state, diary = wishlist.advance(state, missed, tomorrow)
        self.assertEqual(state["离子狂徒"], dict(start_date=str(tomorrow), miss_days=1,
                         last_checked_date=str(tomorrow), last_hit_date=str(day)))

    def test_empty_never_accesses_repository(self):
        with patch.object(wishlist, "send") as send:
            self.assertEqual(wishlist.record({}, DAY), [])
            send.assert_not_called()

    def test_create_only_changed_and_retry_concurrent_update(self):
        wishes = wishlist.match_wishes("离子 狂徒", [])
        with patch.dict(os.environ, GH_TOKEN="unit", GITHUB_REPOSITORY="owner/unit"), patch.object(wishlist, "send") as send:
            send.side_effect = [GitHubError(404), {}]
            diary = wishlist.record(wishes, DAY)
            put = send.call_args
            self.assertTrue(put.args[0].endswith("/contents/state/wishlist_tracker.json"))
            self.assertEqual(put.args[1], "PUT")
            data = put.kwargs["payload"]
            self.assertNotIn("sha", data)
            saved = {"sha": "version", "content": data["content"]}
            state = json.loads(base64.b64decode(saved["content"]))
            self.assertEqual(list(state), ["离子狂徒"])
            self.assertEqual(set(state["离子狂徒"]), {"start_date", "last_checked_date", "miss_days", "last_hit_date"})
            send.reset_mock()
            send.side_effect = [saved]
            self.assertEqual(wishlist.record(wishes, DAY), diary)
            self.assertEqual(send.call_count, 1)
            send.reset_mock()
            send.side_effect = [GitHubError(404), GitHubError(422), saved]
            self.assertEqual(wishlist.record(wishes, DAY), diary)
            self.assertEqual([c.args[1] for c in send.call_args_list], ["GET", "PUT", "GET"])
            send.side_effect = [saved, {}]
            wishlist.record(wishes, DAY + timedelta(days=1))
            self.assertEqual(send.call_args.kwargs["payload"]["sha"], "version")


class DailyWishlistTests(unittest.TestCase):
    def prepare(self, setting, sample=SAMPLE, *, mode="full", quiet="true"):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name)
        output = directory / "output"
        def record(wishes, day):
            return wishlist.advance({}, wishes, day)[1]
        icon = "https://media.valorant-api.com/weaponskins/12345678-1234-1234-1234-123456789012/displayicon.png"
        log = StringIO()
        with patch.dict(os.environ, WISHLIST=setting, MODE=mode, WISHLIST_ONLY=quiet,
                        SHOP_LOGIN=json.dumps(dict(user_id="mock-user", wt="mock-ticket")),
                        GITHUB_OUTPUT=str(output)), patch.object(run_daily, "list_issues", return_value=[]), \
             patch.object(run_daily, "fetch_shop", return_value=sample), patch.object(run_daily, "expired") as expired, \
             patch.object(run_daily, "load_lookup", return_value=lambda item: icon) as lookup, \
             patch.object(run_daily, "record", side_effect=record) as tracked, redirect_stdout(log):
            run_daily.prepare(directory, "owner")
        path = directory / "issue.json"
        issue = json.loads(path.read_text(encoding="utf8")) if path.exists() else None
        return issue, output.read_text(encoding="utf8"), tracked, lookup, expired, log.getvalue()

    def test_quiet_miss_only_records_and_saves_sample(self):
        issue, output, tracked, lookup, _, log = self.prepare("离子 战神")
        self.assertIsNone(issue)
        self.assertEqual(output.strip(), "sample=true")
        self.assertIn("跳过每日 Issue 和 SMTP", log)
        tracked.assert_called_once()
        lookup.assert_not_called()

    def test_hit_sends_diary_and_identical_images_in_both_channels(self):
        for mode in ("simple", "full"):
            with self.subTest(mode=mode):
                issue, output, _, lookup, _, _ = self.prepare("离子狂徒，侦察力量 幻影", mode=mode)
                self.assertIn("publish=true", output)
                self.assertTrue(issue["title"].startswith("【心愿单命中】"))
                msg = mail.shop_message(SAMPLE, issue["title"], mode, "a@example.invalid", "b@example.invalid",
                                        images=issue["images"], diary=issue["diary"])
                plain = msg.get_body(("plain",)).get_content()
                for line in ("蹲皮日记", "蹲了 1 天，终于刷出【离子 狂徒】！", "侦察力量 幻影（第 1 天）"):
                    self.assertIn(line, issue["body"])
                    self.assertIn(line, plain)
                if mode == "full":
                    body = msg.get_body(("html",)).get_content()
                    self.assertIn("蹲皮日记", body)
                    url, = issue["images"]
                    self.assertIn("media.valorant-api.com", url)
                    self.assertIn(url, issue["body"])
                    self.assertIn(url, body)
                    lookup.assert_called_once()
                else:
                    lookup.assert_not_called()

    def test_empty_falls_back_and_disabled_mode_sends_misses(self):
        issue, output, *_ = self.prepare(" , ，")
        self.assertIn("publish=true", output)
        self.assertNotIn("蹲皮日记", issue["body"])
        issue, output, *_ = self.prepare("离子 战神", quiet="false")
        self.assertIn("publish=true", output)
        self.assertIn("离子 战神（第 1 天）", issue["body"])

    def test_quiet_exceptions(self):
        market = {"data": [*SAMPLE["data"], {"key": "otherstore", "list": []}]}
        issue, output, *_ = self.prepare("离子 战神", market)
        self.assertIn("publish=true", output)
        self.assertIn("检测到疑似夜市数据", issue["body"])
        _, _, tracked, lookup, expired, _ = self.prepare("离子 战神", {"result": 1001})
        expired.assert_called_once_with([], "owner")
        tracked.assert_not_called()
        lookup.assert_not_called()

    def test_closes_previous_daily_across_quiet_days(self):
        issues = [dict(title="【每日商店】2098-12-20", state="open", number=1),
                  dict(title="【心愿单命中】【每日商店】2098-12-28", state="open", number=2),
                  dict(title="掌瓦登录已过期", state="open", number=3)]
        with patch.object(run_daily, "api") as api:
            run_daily.close_previous(issues, DAY)
            api.assert_called_once_with("PATCH", "issues/2", {"state": "closed"})

    def test_helper_writes_variable_before_dispatch(self):
        setup = Setup(None)
        for enabled in (False, True):
            with patch.object(setup, "repository", return_value=("/repos/owner/unit", "main")), \
                 patch.object(setup, "write_secrets"), patch("valshop.zhangwa.fetch_shop", return_value=SAMPLE), \
                 patch.object(setup, "api", return_value={"state": "active"}) as api:
                options = {"wishlist_only": True} if enabled else {}
                actions_url, dispatch_url = setup.configure({}, "simple", "离子 狂徒", **options)
                api.assert_any_call("PATCH", "/repos/owner/unit/actions/variables/WISHLIST_ONLY",
                                    {"name": "WISHLIST_ONLY", "value": str(enabled).lower()})
                api.assert_called_with("POST", "/repos/owner/unit/actions/workflows/daily.yml/dispatches",
                                       {"ref": "main"})
                self.assertEqual(actions_url, "https://github.com/owner/unit/actions/workflows/daily.yml")
                self.assertEqual(dispatch_url, "https://api.github.com" + api.call_args.args[1])
