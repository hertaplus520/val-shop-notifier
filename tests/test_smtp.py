from contextlib import redirect_stderr, redirect_stdout
from email import policy
from email.parser import BytesParser
from io import StringIO
import base64
import json
import os
from pathlib import Path
import secrets
import smtplib
import tempfile
import unittest
from unittest.mock import patch

from nacl.public import PrivateKey, SealedBox
from valshop import mail, run_daily
from valshop.github_api import GitHubError, Setup


class OptionalMailTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.config = dict(SMTP_HOST="smtp.example.invalid", SMTP_PORT="465",
                           SMTP_USER="sender@example.invalid", SMTP_PASS=secrets.token_urlsafe(),
                           MAIL_TO="recipient@example.invalid")
        self.issue = {"title": "【心愿单命中】【每日商店】2099-01-01", "body": "daily", "day": "2099-01-01"}
        self.goods = {"goods_name": "<商品> & X", "rmb_price": "1",
                      "goods_pic": "https://game.gtimg.cn/images/val/unit.png"}
        self.sample = {"data": [{"key": "dailystore", "list": [self.goods]}]}
        self.write_file("issue.json", self.issue)
        self.write_file("shop.json", self.sample)

    def write_file(self, name, obj):
        (self.directory / name).write_text(json.dumps(obj), encoding="utf8")

    def test_each_missing_or_blank_field_skips_all_network_io(self):
        with patch.object(smtplib, "SMTP_SSL") as tls, patch.object(smtplib, "SMTP") as plain:
            for field in mail.SMTP_KEYS:
                for missing in (None, "", "   "):
                    with self.subTest(field=field, missing=missing):
                        config = self.config.copy()
                        if missing is None:
                            del config[field]
                        else:
                            config[field] = missing
                        mail.deliver(self.directory, config)
            tls.assert_not_called()
            plain.assert_not_called()

    def test_simple_plain_text_and_starttls_before_auth(self):
        self.config.update(MODE="simple", SMTP_PORT="587")
        with patch.object(smtplib, "SMTP") as smtp, patch.object(smtplib, "SMTP_SSL") as implicit:
            mail.deliver(self.directory, self.config)
        implicit.assert_not_called()
        smtp.assert_called_once_with(self.config["SMTP_HOST"], 587, timeout=20)
        client = smtp.return_value.__enter__.return_value
        self.assertEqual([c[0] for c in client.method_calls], ["starttls", "login", "send_message"])
        client.login.assert_called_once_with(self.config["SMTP_USER"], self.config["SMTP_PASS"])
        msg = client.send_message.call_args.args[0]
        self.assertFalse(msg.is_multipart())
        self.assertEqual(msg.get_content_type(), "text/plain")
        self.assertIn("<商品> & X：1 点券", msg.get_content())
        self.assertNotIn("https://", msg.get_content())

    def test_full_default_sends_escaped_html_images_and_plain_alternative(self):
        self.sample["data"].append({"key": "unknown", "list": []})
        self.write_file("shop.json", self.sample)
        with patch.object(smtplib, "SMTP_SSL") as smtp, patch.object(smtplib, "SMTP") as plain:
            mail.deliver(self.directory, self.config)
        plain.assert_not_called()
        self.assertEqual(smtp.call_args.args, (self.config["SMTP_HOST"], 465))
        self.assertTrue(smtp.call_args.kwargs["context"].check_hostname)
        client = smtp.return_value.__enter__.return_value
        client.starttls.assert_not_called()
        message = client.send_message.call_args.args[0]
        msg = BytesParser(policy=policy.default).parsebytes(message.as_bytes())
        self.assertEqual(str(msg["Subject"]), self.issue["title"])
        self.assertEqual(str(msg["To"]), self.config["MAIL_TO"])
        self.assertEqual(str(msg["From"]), self.config["SMTP_USER"])
        self.assertIsNotNone(msg.get_body(("plain",)))
        body = msg.get_body(("html",)).get_content()
        for text in ("&lt;商品&gt; &amp; X", "1 点券", self.goods["goods_pic"], "疑似夜市"):
            self.assertIn(text, body)
        self.assertNotIn("<商品>", body)

    def test_starttls_failure_does_not_try_plaintext_auth(self):
        with patch.object(smtplib, "SMTP") as smtp:
            client = smtp.return_value.__enter__.return_value
            client.starttls.side_effect = smtplib.SMTPNotSupportedError("STARTTLS")
            with redirect_stdout(StringIO()):
                mail.deliver(self.directory, dict(self.config, SMTP_PORT="587"))
            client.login.assert_not_called()
            client.send_message.assert_not_called()

    def test_publish_survives_mail_failure_and_redacts_server_response(self):
        output = self.directory / "outputs"
        with patch.dict(os.environ, GITHUB_OUTPUT=str(output)), patch.object(run_daily, "api") as api:
            api.side_effect = [[], [{"name": "daily-shop"}], {"number": 1, "html_url": "https://example.invalid/issue"}]
            run_daily.publish(self.directory)
            self.assertEqual(api.call_args.args[:2], ("POST", "issues"))
        self.assertEqual(output.read_text(encoding="utf8").strip(), "created=true")
        log = StringIO()
        with patch.object(smtplib, "SMTP_SSL") as smtp, redirect_stdout(log), redirect_stderr(log):
            client = smtp.return_value.__enter__.return_value
            client.login.side_effect = smtplib.SMTPAuthenticationError(535, self.config["SMTP_PASS"].encode())
            mail.deliver(self.directory, self.config)
            client.send_message.assert_not_called()
        self.assertIn("::warning::", log.getvalue())
        self.assertNotIn(self.config["SMTP_PASS"], log.getvalue())

    def test_existing_issue_does_not_enable_smtp_step(self):
        existing = dict(self.issue, user={"login": "github-actions[bot]"}, number=1, state="closed",
                        labels=[{"name": "daily-shop"}])
        output = self.directory / "outputs"
        with patch.dict(os.environ, GITHUB_OUTPUT=str(output)), patch.object(run_daily, "api", return_value=[existing]) as api:
            run_daily.publish(self.directory)
        self.assertEqual(api.call_count, 1)
        self.assertFalse(output.exists())

    def test_invalid_port_or_address_and_exact_password(self):
        for key, invalid in (("SMTP_PORT", "0"), ("SMTP_PORT", "abc"), ("SMTP_PORT", "65536"),
                             ("SMTP_HOST", "https://example.invalid"), ("MAIL_TO", "a\nBcc: b@example.invalid")):
            with self.subTest(key=key, value=invalid), self.assertRaises(ValueError):
                mail.smtp_settings(dict(self.config, **{key: invalid}))
        pwd = " " + self.config["SMTP_PASS"] + " "
        self.assertEqual(mail.smtp_settings(dict(self.config, SMTP_PASS=pwd))["SMTP_PASS"], pwd)

    def secret_writes(self, smtp):
        private = PrivateKey.generate()
        operations = []
        def api(method, path, payload=None):
            name = path.rsplit("/", 1)[1]
            if method == "GET":
                return {"key": base64.b64encode(bytes(private.public_key)).decode(), "key_id": "k"}
            if method == "DELETE":
                operations.append((method, name, None))
                raise GitHubError(404)
            self.assertEqual(set(payload), {"key_id", "encrypted_value"})
            value = SealedBox(private).decrypt(base64.b64decode(payload["encrypted_value"])).decode()
            operations.append((method, name, value))
        setup = Setup(None)
        with patch.object(setup, "api", side_effect=api):
            setup.write_secrets("/repos/owner/sample", {}, smtp)
        return operations

    def test_helper_skips_existing_mail_secrets_when_unselected(self):
        self.assertEqual(self.secret_writes(None), [("PUT", "SHOP_LOGIN", "{}")])

    def test_helper_seals_all_five_fields_and_sets_password_last(self):
        operations = self.secret_writes(self.config)
        self.assertEqual(operations[1], ("DELETE", "SMTP_PASS", None))
        self.assertEqual(operations[-1], ("PUT", "SMTP_PASS", self.config["SMTP_PASS"]))
        values = {k: v for op, k, v in operations if op == "PUT" and k != "SHOP_LOGIN"}
        self.assertEqual(values, self.config)
