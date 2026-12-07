from contextlib import redirect_stdout
from datetime import date, datetime, timedelta, timezone
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

from valshop import run_daily as daily


class ShopDateTests(unittest.TestCase):
    def test_midnight_and_refresh_use_separate_deduplication_windows(self):
        beijing = timezone(timedelta(hours=8))
        sample = {"result": 0, "data": [
            {"key": "dailystore", "list": [{"goods_name": "示例 幻影", "rmb_price": 1}]}
        ]}
        issues = []

        def api(method, path, payload):
            if (method, path) == ("POST", "issues"):
                issue = dict(payload, number=len(issues) + 1, state="open", html_url="https://example.invalid")
                issues.append(issue)
                return issue
            self.assertEqual(method, "PATCH")
            issues[int(path.split("/")[-1]) - 1].update(payload)

        cases = [
            (0, 0, 0, "2099-01-01", True),
            (7, 59, 59, "2099-01-01", False),
            (8, 0, 0, "2099-01-02", True),
            (8, 13, 0, "2099-01-02", False),
            (8, 37, 0, "2099-01-02", False),
            (9, 17, 0, "2099-01-02", False),
        ]
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(StringIO()), \
             patch.object(daily, "list_issues", side_effect=lambda label: issues.copy()), \
             patch.object(daily, "ensure_label"), patch.object(daily, "api", side_effect=api), \
             patch.object(daily, "fetch_shop", return_value=sample) as fetch, patch.object(daily, "datetime") as clock:
            tracker = self.enterContext(patch.object(daily, "record", return_value=[]))
            for step, (hour, minute, second, shop_date, expected) in enumerate(cases):
                with self.subTest(hour=hour, minute=minute, second=second):
                    directory = Path(temp) / str(step)
                    directory.mkdir()
                    output = directory / "output"
                    now = datetime(2099, 1, 2, hour, minute, second, tzinfo=beijing)
                    clock.now.side_effect = lambda tz: now.astimezone(tz)
                    with patch.dict(os.environ, MODE="simple", WISHLIST="", WISHLIST_ONLY="false",
                                    SHOP_LOGIN='{"user_id":"mock-user","wt":"mock-ticket"}',
                                    GITHUB_OUTPUT=str(output)):
                        daily.prepare(directory, "owner")
                        payload = directory / "issue.json"
                        self.assertEqual(payload.exists(), expected)
                        if expected:
                            self.assertEqual(json.loads(payload.read_text(encoding="utf8"))["day"], shop_date)
                            daily.publish(directory)
                            daily.publish(directory)
                        self.assertEqual(issues[-1]["title"], f"【每日商店】{shop_date}")
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual([call.args[1] for call in tracker.call_args_list],
                             [date(2099, 1, 1), date(2099, 1, 2)])
        self.assertEqual([issue["state"] for issue in issues], ["closed", "open"])

    def test_publish_closes_every_older_open_daily_issue(self):
        def history(number, title, state="open", author="github-actions[bot]", label="daily-shop"):
            return dict(number=number, title=title, state=state,
                        user={"login": author}, labels=[{"name": label}])

        issues = [
            history(1, "【每日商店】2098-12-20"),
            history(2, "【心愿单命中】【每日商店】2098-12-28"),
            history(3, "【每日商店】2098-12-30", state="closed"),
            history(4, "【每日商店】2098-12-30", author="owner"),
            history(5, "掌瓦登录已过期", label="login-expired"),
            dict(history(6, "【每日商店】2098-12-30"), pull_request={}),
            history(8, "【每日商店】2099-01-02"),
        ]
        prepared = dict(title="【每日商店】2099-01-01", body="每日商店", day="2099-01-01")
        created = dict(number=7, html_url="https://example.invalid/issue")
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(StringIO()):
            directory = Path(temp)
            (directory / "issue.json").write_text(json.dumps(prepared), encoding="utf8")
            with patch.dict(os.environ, GITHUB_OUTPUT=str(directory / "output")), \
                 patch.object(daily, "ensure_label"), patch.object(daily, "api") as api:
                api.side_effect = [issues, created, None, None]
                daily.publish(directory)

        self.assertEqual(api.call_args_list, [
            call("GET", "issues?labels=daily-shop&state=all&per_page=100", pages=True),
            call("POST", "issues", dict(title=prepared["title"], body=prepared["body"], labels=["daily-shop"])),
            call("PATCH", "issues/1", {"state": "closed"}),
            call("PATCH", "issues/2", {"state": "closed"}),
        ])
