from http.cookiejar import CookieJar
import json
import threading
import unittest
from unittest.mock import patch

from valshop import zhangwa


class QQLoginTests(unittest.TestCase):
    def test_ptqrtoken_matches_qq_hash(self):
        self.assertEqual(zhangwa.ptqrtoken("abc"), 108966)
        long_token = zhangwa.ptqrtoken("a" * 20)
        self.assertGreaterEqual(long_token, 0)
        self.assertLessEqual(long_token, 2147483647)

    def test_parse_ptui_cb(self):
        sample = "ptuiCB('0','0','https://connect.qq.com/?openid=OPEN1&access_token=TOK1','0','登录成功','nick')"
        self.assertEqual(
            zhangwa.parse_ptui_cb(sample),
            ("0", "https://connect.qq.com/?openid=OPEN1&access_token=TOK1", "登录成功"),
        )

    def test_extract_qq_tokens_nested_and_fragment(self):
        nested = "https://ptlogin2.qq.com/check_sig?u1=auth%3A%2F%2Ftauth.qq.com%2F%23openid%3DO123%26access_token%3DT456"
        self.assertEqual(zhangwa.extract_qq_tokens(nested), ("O123", "T456"))

    def test_wait_for_qq_tokens_polls_then_resolves_via_openmobile(self):
        responses = [
            (200, {}, "ptuiCB('66','0','','0','二维码未失效','')".encode()),
            (200, {}, "ptuiCB('67','0','','0','二维码认证中','')".encode()),
            (200, {}, "ptuiCB('0','0','https://ssl.ptlogin2.qq.com/check_sig?keystr=K999','0','登录成功','')".encode()),
            (302, {"Location": "https://connect.qq.com/?keystr=K999"}, b""),
            (200, {}, b'_Callback({"redirect_uri":"auth://tauth.qq.com/#openid=QQ_OPEN&access_token=QQ_TOK"})'),
        ]
        session = {
            "opener": object(),
            "jar": CookieJar(),
            "qrsig": "abc",
            "login_sig": "sig1",
            "jsver": "28d22679",
            "aegis_uid": "",
            "openlogin": "tid=1",
        }
        stop = threading.Event()
        with patch.object(zhangwa, "_qq_open", side_effect=responses), patch.object(stop, "wait", return_value=False):
            self.assertEqual(zhangwa.wait_for_qq_tokens(session, stop), ("QQ_OPEN", "QQ_TOK"))

    def test_build_pt_openlogin_data_includes_required_oauth_fields(self):
        data = zhangwa._build_pt_openlogin_data(zhangwa.QQ_XLOGIN_URL, CookieJar())
        self.assertIn("client_id=102061775", data)
        self.assertIn("refer_cgi=m_authorize", data)
        self.assertIn("sign=a6479455d3e49b597350f13f776a6288", data)
        self.assertIn("h5sig=", data)
        self.assertIn("redirect_uri=auth%3A%2F%2Ftauth.qq.com%2F", data)

    def test_wait_for_qq_tokens_expired_returns_none(self):
        session = {
            "opener": object(),
            "jar": CookieJar(),
            "qrsig": "abc",
            "login_sig": "",
            "jsver": "28d22679",
            "aegis_uid": "",
            "openlogin": "tid=1",
        }
        stop = threading.Event()
        with patch.object(
            zhangwa, "_qq_open", return_value=(200, {}, "ptuiCB('65','0','','0','二维码已失效','')".encode())
        ), patch.object(stop, "wait", return_value=False):
            self.assertIsNone(zhangwa.wait_for_qq_tokens(session, stop))

    def test_exchange_qq_and_cookie(self):
        reply = {
            "result": 0,
            "data": {
                "login_info": {
                    "result": 0,
                    "user_id": "u_qq_1",
                    "wt": "wt_qq_1",
                    "uin": 123456,
                }
            },
        }
        with patch.object(zhangwa, "_qq_open", return_value=(200, {}, json.dumps(reply).encode())):
            info = zhangwa.exchange_qq("QQ_OPEN", "QQ_TOK")
        self.assertEqual(info["third_type"], "qc")
        self.assertEqual(info["openid"], "QQ_OPEN")
        self.assertEqual(info["access_token"], "QQ_TOK")
        cookie = zhangwa.login_cookie(info)
        self.assertIn("acctype=qc", cookie)
        self.assertIn("uin=o123456", cookie)
        self.assertIn("userId=u_qq_1", cookie)
        self.assertIn("tid=wt_qq_1", cookie)

    def test_wechat_cookie_backward_compatible(self):
        cookie = zhangwa.login_cookie({"user_id": "u_wx", "wt": "wt_wx"})
        self.assertIn("acctype=wx", cookie)
        self.assertIn("uin=o0", cookie)


if __name__ == "__main__":
    unittest.main()
