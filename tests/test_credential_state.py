import base64
from contextlib import redirect_stdout
from datetime import date
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from nacl.public import PrivateKey, SealedBox

from valshop import credential_state as renewal
from valshop import run_daily, zhangwa
from valshop.github_api import GitHubError, Setup


class DailyRenewalTests(unittest.TestCase):
    def setUp(self):
        self.day = date(2099, 1, 1)
        self.seed = {"enrollment": "unit", "wt": "old-unit-wt", "ct": "old-unit-ct", "user_id": "unit-user"}
        self.candidate = dict(self.seed, wt="new-unit-wt", ct="new-unit-ct")
        self.reply = {"result": 0, "data": [{"key": "dailystore", "list": [{"goods_name": "示例 幻影", "rmb_price": 1590}]}]}

    def test_encrypted_contents_round_trip_and_no_plaintext(self):
        api = Mock()
        state = {"enrollment": "unit", "shop_date": self.day.isoformat(), "login": self.candidate}
        key_b64 = base64.b64encode(bytes(range(32))).decode("ascii")
        store = renewal.CredentialState(key_b64, api)
        store.save(state, "old-hash")
        method, path, payload = api.call_args.args
        self.assertEqual((method, path), ("PUT", renewal.STATE_PATH))
        self.assertEqual(payload["sha"], "old-hash")
        self.assertNotIn(b"new-unit-wt", base64.b64decode(payload["content"]))
        self.assertNotIn(b"new-unit-ct", base64.b64decode(payload["content"]))
        api.return_value = {"content": payload["content"], "sha": "new-hash"}
        self.assertEqual(store.read(), (state, "new-hash"))

    def test_credential_state_handles_404_bad_key_and_tampered_ciphertext(self):
        api = Mock(side_effect=renewal.GitHubRequestError("GET", renewal.STATE_PATH, 404))
        key_b64 = base64.b64encode(bytes(range(32))).decode("ascii")
        store = renewal.CredentialState(key_b64, api)
        self.assertEqual(store.read(), ({}, None))

        with self.assertRaises(RuntimeError):
            renewal.CredentialState("not-valid-base64!!!", api)

        api.side_effect = None
        api.return_value = {"content": base64.b64encode(b"AAAA\n").decode("ascii"), "sha": "s1"}
        with self.assertRaises(RuntimeError):
            store.read()

    def test_saves_valid_candidate_and_does_not_repeat_same_day(self):
        store = Mock()
        store.read.return_value = ({}, None)
        fetch = Mock(return_value=self.reply)
        with patch.object(renewal, "refresh_tickets", return_value=self.candidate) as refresh, \
             redirect_stdout(StringIO()):
            result = renewal.query_with_renewal(self.seed, self.day, store, fetch, already_published=True)
            self.assertEqual(result, (self.reply, self.candidate))
            state, sha = store.save.call_args.args
            self.assertEqual(state["login"], self.candidate)
            self.assertIsNone(sha)
            store.read.return_value = (state, "current-sha")
            self.assertEqual(renewal.query_with_renewal(self.seed, self.day, store, fetch,
                                                       already_published=True), (None, self.candidate))
        refresh.assert_called_once_with(self.seed)
        fetch.assert_called_once_with(self.candidate)

    def test_new_enrollment_ignores_stale_stored_login(self):
        stale = {"enrollment": "old-enroll", "shop_date": self.day.isoformat(),
                 "login": dict(self.seed, wt="stale-wt", ct="stale-ct")}
        store = Mock()
        store.read.return_value = (stale, "stale-sha")
        fetch = Mock(return_value=self.reply)
        with patch.object(renewal, "refresh_tickets", return_value=self.candidate) as refresh, \
             redirect_stdout(StringIO()):
            raw, active = renewal.query_with_renewal(self.seed, self.day, store, fetch)
        self.assertEqual((raw, active), (self.reply, self.candidate))
        refresh.assert_called_once_with(self.seed)
        saved_state, saved_sha = store.save.call_args.args
        self.assertEqual(saved_state["enrollment"], "unit")
        self.assertEqual(saved_sha, "stale-sha")

    def test_failed_candidate_uses_previous_receipt_and_never_saves(self):
        store = Mock()
        store.read.return_value = ({}, None)
        fetch = Mock(side_effect=[{"result": 201}, self.reply])
        with patch.object(renewal, "refresh_tickets", return_value=self.candidate), redirect_stdout(StringIO()):
            self.assertEqual(renewal.query_with_renewal(self.seed, self.day, store, fetch),
                             (self.reply, self.seed))
        store.save.assert_not_called()

    def test_check_shop_and_refresh_tickets_handle_201_and_cookie_rotation(self):
        for code in (201, "201"):
            with self.assertRaises(zhangwa.LoginExpired):
                zhangwa.check_shop({"result": code})

        with patch.object(zhangwa, "auth_request",
                          return_value=({"ct_info": {"ct": "ct-new"}}, {"tid": "wt-new", "ctt": "ctt-new"})):
            rotated = zhangwa.refresh_tickets(self.seed)
        self.assertEqual(rotated["ct"], "ct-new")
        self.assertEqual(rotated["wt"], "wt-new")
        self.assertEqual(rotated["ctt"], "ctt-new")

    def test_run_daily_timeout_retry_and_clear_expired_issues(self):
        log = StringIO()
        with patch.object(run_daily, "fetch_shop", side_effect=[zhangwa.LoginTimeout("t"), self.reply]) as fetch, \
             patch.object(run_daily, "sleep") as nap, redirect_stdout(log):
            self.assertEqual(run_daily.fetch_with_retry(self.seed), self.reply)
        self.assertEqual(fetch.call_count, 2)
        nap.assert_called_once_with(5)

        open_expired = {"number": 9, "state": "open", "labels": [{"name": "login-expired"}]}
        open_daily = {"number": 10, "state": "open", "labels": [{"name": "daily-shop"}]}
        with patch.object(run_daily, "list_issues", return_value=[open_expired, open_daily]), \
             patch.object(run_daily, "api") as api:
            run_daily.clear_expired_issues()
        api.assert_called_once_with("PATCH", "issues/9", {"state": "closed"})

    def test_mask_login_skips_short_non_secret_fields(self):
        log = StringIO()
        with redirect_stdout(log):
            run_daily.mask_login({"user_id": "u1234", "wt": "wt-secret", "ct": "ct-secret",
                                  "third_type": "qc", "enrollment": "enroll-id", "uin": 0, "result": 1})
        out = log.getvalue()
        self.assertIn("::add-mask::wt-secret", out)
        self.assertIn("::add-mask::ct-secret", out)
        self.assertNotIn("::add-mask::1\n", out)
        self.assertNotIn("::add-mask::0\n", out)
        self.assertNotIn("enroll-id", out)

    def test_prepare_with_renewal_publishes_and_deduplicates_same_day(self):
        key_b64 = base64.b64encode(bytes(range(32))).decode("ascii")
        saved = {}

        def fake_api(method, path, payload=None, *, pages=False):
            if path == renewal.STATE_PATH and method == "GET":
                if not saved:
                    raise renewal.GitHubRequestError(method, path, 404)
                return {"content": saved["content"], "sha": saved["sha"]}
            if path == renewal.STATE_PATH and method == "PUT":
                saved["content"] = payload["content"]
                saved["sha"] = "sha-1"
                return {}
            return []

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            output = directory / "output"
            with patch.dict(
                os.environ,
                MODE="simple",
                WISHLIST="",
                WISHLIST_ONLY="false",
                SHOP_LOGIN=json.dumps(self.seed),
                SHOP_STATE_KEY=key_b64,
                GITHUB_OUTPUT=str(output),
            ), patch.object(run_daily, "api", side_effect=fake_api), \
               patch.object(run_daily, "list_issues", return_value=[]), \
               patch.object(run_daily, "fetch_shop", return_value=self.reply), \
               patch.object(renewal, "refresh_tickets", return_value=self.candidate), \
               redirect_stdout(StringIO()):
                run_daily.prepare(directory, "alice")

            self.assertIn("publish=true", output.read_text(encoding="utf8"))
            self.assertTrue((directory / "issue.json").is_file())
            self.assertIn("content", saved)

    def test_helper_enrolls_state_key_and_ct_without_overwriting_existing_key(self):
        private = PrivateKey.generate()
        pub_b64 = base64.b64encode(bytes(private.public_key)).decode("ascii")

        for has_existing_key in (False, True):
            with self.subTest(has_existing_key=has_existing_key):
                written = {}

                def fake_api(method, path, payload=None):
                    if method == "GET" and path.endswith("/actions/secrets/SHOP_STATE_KEY"):
                        if has_existing_key:
                            return {"name": "SHOP_STATE_KEY"}
                        raise GitHubError(404)
                    if method == "GET" and path.endswith("/actions/secrets/public-key"):
                        return {"key": pub_b64, "key_id": "k1"}
                    if method == "PUT" and "/actions/secrets/" in path:
                        name = path.rsplit("/", 1)[1]
                        written[name] = SealedBox(private).decrypt(
                            base64.b64decode(payload["encrypted_value"])
                        ).decode("utf-8")
                        return {}
                    if method == "GET" and "/actions/workflows/daily.yml" in path:
                        return {"state": "active"}
                    return {}

                setup = Setup("tok")
                info = {"user_id": "u1", "wt": "wt1", "ct": "ct1", "third_type": "qc", "uin": 123456}
                with patch.object(setup, "repository", return_value=("/repos/alice/val-shop-personal", "main")), \
                     patch("valshop.zhangwa.fetch_shop", return_value=self.reply), \
                     patch.object(setup, "api", side_effect=fake_api):
                    setup.configure(info, "simple", "")

                self.assertEqual("SHOP_STATE_KEY" in written, not has_existing_key)
                if not has_existing_key:
                    self.assertEqual(len(base64.b64decode(written["SHOP_STATE_KEY"], validate=True)), 32)
                saved_login = json.loads(written["SHOP_LOGIN"])
                self.assertEqual(saved_login["ct"], "ct1")
                self.assertEqual(saved_login["wt"], "wt1")
                self.assertEqual(saved_login["uin"], 123456)
                self.assertTrue(saved_login.get("enrollment"))


if __name__ == "__main__":
    unittest.main()
