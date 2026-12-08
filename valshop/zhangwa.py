import base64
import gzip
import hashlib
from http.cookiejar import CookieJar
from http.cookies import SimpleCookie
import io
import json
import queue
import random
import re
import secrets
import ssl
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener


MVAL = "https://app.mval.qq.com"


APP_ID = "wxcbb49f1f39656c2a"


BASE = dict(clienttype=9, config_params=dict(client_dev_name="22041216C", lang_type=0),
            mappid=10200, mcode="69028af6dca2c107f4f58290100011b1a303",
            source_game_zone="agame", game_zone="agame")


UA = ("mval/2.10062 Channel/3 Manufacturer/Redmi  Mozilla/5.0 "
      "(Linux; Android 12; 22041216C Build/V417IR; wv) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Version/4.0 Chrome/110.0.5481.154 Mobile Safari/537.36")


QQ_XLOGIN_URL = (
    "https://xui.ptlogin2.qq.com/cgi-bin/xlogin?pt_enable_pwd=1&appid=716027609"
    "&pt_3rd_aid=102061775&daid=381&pt_skey_valid=0&style=35&force_qr=1"
    "&autorefresh=1&s_url=http%3A%2F%2Fconnect.qq.com&refer_cgi=m_authorize"
    "&ucheck=1&fall_to_wv=1&status_os=12&redirect_uri=auth%3A%2F%2Ftauth.qq.com%2F"
    "&client_id=102061775&pf=openmobile_android&response_type=token&scope=all"
    "&sdkp=a&sdkv=3.5.17.lite&sign=a6479455d3e49b597350f13f776a6288"
    "&status_machine=MjMxMTdSSzY2Qw%3D%3D&switch=1&time=1763280194"
    "&show_download_ui=true&h5sig=trobryxo8IPM0GaSQH12mowKG-CY65brFzkK7_-9EW4&loginty=6"
)
PTQR_SHOW_URL = "https://xui.ptlogin2.qq.com/ssl/ptqrshow"
PTQR_LOGIN_URL = "https://xui.ptlogin2.qq.com/ssl/ptqrlogin"
OPENMOBILE_REDIRECT_URL = "https://openmobile.qq.com/oauth2.0/m_get_redirect_url"
QQ_LOGIN_BY_QQ_URL = MVAL + "/go/auth/login_by_qq?source_game_zone=agame&game_zone=agame"
QQ_CALLBACK_URL = "http://connect.qq.com"
QQ_CHECK_SIG_HOSTS = frozenset({"ptlogin2.qq.com", "ssl.ptlogin2.qq.com", "xui.ptlogin2.qq.com"})

QQ_XLOGIN_UA = (
    "Mozilla/5.0 (Linux; Android 12; 23117RK66C Build/V417IR; wv) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 "
    "Chrome/101.0.4951.61 Mobile Safari/537.36"
)
QQ_EMULATOR_UA = QQ_XLOGIN_UA + " tencent_game_emulator"
QQ_MVAL_UA = "mval/2.4.0.10053 Channel/10068 Manufacturer/Redmi  " + QQ_XLOGIN_UA


class StopRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class LoginTimeout(RuntimeError):
    pass


class LoginExpired(RuntimeError):
    pass


def _decode_body(raw, headers):
    if "gzip" in str(headers.get("Content-Encoding", "")).lower() and raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return raw


def request(url, *, body=None, cookie=None, script=False, shop_headers=False, refresh_cookies=None):
    headers = {"Content-Type": "application/json", "User-Agent": UA}
    if refresh_cookies is not None:
        headers.update({"User-Agent": "okhttp/4.10.0; okhttp3; okhttp4 com.tencent.apps.valorant/2.7.1",
                        "X-Client-Version": "2.7.1.10064", "Accept-Language": "zh-CN,zh;q=0.9"})
    if shop_headers:
        headers.update({"GH-HEADER": "1-2-105-160-0", "Accept-Language": "zh-CN,zh;q=0.9",
                        "User-Agent": "mval/2.3.0.10050 Channel/5 Manufacturer/Xiaomi  "
                        "Mozilla/5.0 (Linux; Android 14; 23078RKD5C Build/UP1A.230905.011; wv) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 "
                        "Chrome/140.0.7339.207 Mobile Safari/537.36"})
    if cookie:
        headers["Cookie"] = cookie
    data = json.dumps(body).encode() if body is not None else None
    req = Request(url, data=data, headers=headers)
    where = urlsplit(url).path
    try:
        with build_opener(StopRedirect()).open(req, timeout=45) as response:
            raw = _decode_body(response.read(), response.headers).decode("utf-8")
            if refresh_cookies is not None:
                for line in response.headers.get_all("Set-Cookie", []):
                    jar = SimpleCookie()
                    jar.load(line)
                    refresh_cookies.update({k: jar[k].value for k in ("tid", "ctt", "sk") if k in jar})
    except HTTPError as exc:
        if shop_headers and exc.code == 401:
            raise LoginExpired("掌瓦商店返回 HTTP 401") from None
        if script and exc.code == 408:
            return {"wx_errcode": 408}
        raise RuntimeError(f"{where} HTTP {exc.code}") from None
    except (OSError, URLError) as exc:
        if script and isinstance(getattr(exc, "reason", exc), (ssl.SSLEOFError, ConnectionResetError)):
            return {"wx_errcode": 408}
        if isinstance(getattr(exc, "reason", exc), TimeoutError):
            if script:
                return {"wx_errcode": 408}
            raise LoginTimeout(f"{where} 请求超时") from None
        raise RuntimeError(f"{where} 连接失败（{type(getattr(exc, 'reason', exc)).__name__}）") from None
    if re.search(r'captcha|滑块|验证码|人机验证', raw, re.I):
        raise RuntimeError(f"{where} 响应涉及人机验证，已停止")
    try:
        return json.loads(raw)
    except ValueError:
        if script and (m := re.search(r"window\.wx_errcode\s*=\s*(\d+)", raw)):
            code = re.search(r"""window\.wx_code\s*=\s*['"]([\w-]+)['"]""", raw)
            return {"wx_errcode": int(m[1]), "wx_code": code[1] if code else ""}
        raise RuntimeError(f"{where} 未返回预期的 JSON") from None


def make_qr():
    ticket = request(MVAL + "/go/auth/get_sdk_ticket", body=dict(BASE, sdk_appid=APP_ID))
    value = (ticket.get("data") or {}).get("ticket")
    if not value:
        raise RuntimeError("掌瓦未签发 SDK 票据")
    nonce, stamp = secrets.token_hex(3), str(int(time.time()))
    material = f"appid={APP_ID}&noncestr={nonce}&sdk_ticket={value}&timestamp={stamp}"
    params = dict(f="json", appid=APP_ID, noncestr=nonce, timestamp=stamp,
                  scope="snsapi_userinfo", signature=hashlib.sha1(material.encode()).hexdigest())
    reply = request("https://open.weixin.qq.com/connect/sdk/qrconnect?" + urlencode(params))
    if reply.get("errcode") != 0 or not reply.get("uuid"):
        raise RuntimeError("微信未签发二维码")
    qr = base64.b64decode(reply["qrcode"]["qrcodebase64"].split(",")[-1], validate=True)
    return reply["uuid"], qr


def wait_for_code(uuid, stop):
    params = {"f": "json", "uuid": uuid}
    deadline = time.monotonic() + 120
    while not stop.is_set() and time.monotonic() < deadline:
        status = request("https://long.open.weixin.qq.com/connect/l/qrconnect?" +
                         urlencode(params), script=True)
        state = str(status.get("wx_errcode"))
        if state in ("0", "405") and status.get("wx_code"):
            return status["wx_code"]
        if state == "402":
            return None
        if state not in ("404", "408"):
            raise RuntimeError("微信登录已取消或返回异常状态")
        if state == "404":
            params["last"] = state
        stop.wait(1)
    return None


def exchange(code):
    login = dict(appid=APP_ID, code=code, check_third_type=1, wx_info_type=1)
    reply = request(MVAL + "/go/auth/login_by_wechat", body=dict(BASE, login_info=login),
                    cookie="clientType=9; openid=null; access_token=null;")
    info = (reply.get("data") or {}).get("login_info") or {}
    if info.get("result") != 0 or not info.get("wt") or not info.get("user_id"):
        raise RuntimeError("掌瓦未返回有效登录态")
    return info


def ptqrtoken(qrsig):
    token = 0
    for ch in qrsig:
        token += (token << 5) + ord(ch)
    return token & 2147483647


def _cookie_value(jar, name):
    for item in jar:
        if item.name == name and item.value:
            return item.value
    return ""


def _qq_open(opener, url, *, headers, data=None, allow_redirect_status=False):
    req = Request(url, data=data, headers=headers)
    where = urlsplit(url).path
    try:
        with opener.open(req, timeout=30) as response:
            raw = _decode_body(response.read(), response.headers)
            return response.status, response.headers, raw
    except HTTPError as exc:
        if allow_redirect_status and 300 <= exc.code < 400:
            raw = _decode_body(exc.read(), exc.headers)
            return exc.code, exc.headers, raw
        raise RuntimeError(f"{where} HTTP {exc.code}") from None
    except (OSError, URLError) as exc:
        if isinstance(getattr(exc, "reason", exc), TimeoutError):
            raise LoginTimeout(f"{where} 请求超时") from None
        raise RuntimeError(f"{where} 连接失败（{type(getattr(exc, 'reason', exc)).__name__}）") from None


def parse_ptui_cb(text):
    match = re.search(r"ptuiCB\((.*)\)", text, re.S)
    if not match:
        return None
    parts = [m[1] if m[1] is not None else m[2]
             for m in re.finditer(r"'([^']*)'|\"([^\"]*)\"", match[1])]
    if len(parts) < 5:
        return None
    return parts[0], parts[2], parts[4]


def extract_qq_tokens(text):
    if not text:
        return "", ""
    normalized = text.replace(r"\/", "/")
    queue_urls = [m[0] for m in re.finditer(r"""(?:auth|https?)://[^'"\s\\}]+""", normalized)]
    if not queue_urls:
        queue_urls.append(normalized)
    seen = set()
    openid = ""
    access_token = ""
    nested_keys = ("u1", "url", "jump_url", "redirect_uri", "redirect_url",
                   "target_url", "s_url", "f_url", "qtarget", "jump", "ru")
    while queue_urls:
        current = queue_urls.pop(0)
        if not current or current in seen:
            continue
        seen.add(current)
        decoded = unquote(current)
        if decoded != current:
            queue_urls.append(decoded)
        parsed = urlsplit(current)
        for chunk in (parsed.query, parsed.fragment):
            if not chunk:
                continue
            params = parse_qs(chunk, keep_blank_values=False)
            if not openid and params.get("openid"):
                openid = params["openid"][0]
            if not access_token and params.get("access_token"):
                access_token = params["access_token"][0]
            for key in nested_keys:
                for val in params.get(key, ()):
                    if val not in seen:
                        queue_urls.append(val)
        if not openid and (m := re.search(r"(?:^|[?&#])openid=([^&#'\"\s]+)", current)):
            openid = unquote(m[1])
        if not access_token and (m := re.search(r"(?:^|[?&#])access_token=([^&#'\"\s]+)", current)):
            access_token = unquote(m[1])
        if openid and access_token:
            return openid, access_token
    return openid, access_token


def _collect_keystrs(urls, jar):
    keys = []
    param_names = ("redirect_uri_key", "keystr", "key", "uikey", "superkey", "supertoken")
    for url in urls:
        if not url:
            continue
        for candidate in (url, unquote(url)):
            parsed = urlsplit(candidate)
            for chunk in (parsed.query, parsed.fragment):
                params = parse_qs(chunk, keep_blank_values=False)
                for name in param_names:
                    for val in params.get(name, ()):
                        if val and val not in keys:
                            keys.append(val)
    for item in jar:
        if item.name in param_names and item.value and item.value not in keys:
            keys.append(item.value)
    return keys


def _extract_jsver(html):
    for pattern in (
        r"/monorepo/([0-9A-Za-z]+)/ptlogin/js/login_10\.js",
        r"/monorepo/([0-9A-Za-z]+)/ptlogin/js/",
        r"https://qq-web\.cdn-go\.cn/monorepo/([0-9A-Za-z]+)",
    ):
        if m := re.search(pattern, html or ""):
            return m[1]
    return "28d22679"


def _build_pt_openlogin_data(login_url, jar):
    query_map = parse_qs(urlsplit(login_url).query, keep_blank_values=True)

    def q(name, default=""):
        values = query_map.get(name, [])
        return values[0] if values else default

    tid = _cookie_value(jar, "idt") or str(int(time.time()))
    auth_time = str(int(time.time() * 1000))
    items = [
        ("which", ""),
        ("refer_cgi", q("refer_cgi", "m_authorize")),
        ("response_type", q("response_type", "token")),
        ("client_id", q("client_id", "102061775")),
        ("state", ""),
        ("display", ""),
        ("openapi", "1011"),
        ("switch", q("switch", "1")),
        ("src", "1"),
        ("sdkv", q("sdkv", "3.5.17.lite")),
        ("sdkp", q("sdkp", "a")),
        ("tid", tid),
        ("pf", q("pf", "openmobile_android")),
        ("need_pay", "0"),
        ("browser", "0"),
        ("browser_error", ""),
        ("serial", ""),
        ("token_key", ""),
        ("redirect_uri", q("redirect_uri", "auth://tauth.qq.com/")),
        ("sign", q("sign", "")),
        ("time", q("time", "")),
        ("status_version", ""),
        ("status_os", q("status_os", "12")),
        ("status_machine", q("status_machine", "")),
        ("page_type", "1"),
        ("has_auth", "1"),
        ("update_auth", "1"),
        ("auth_time", auth_time),
        ("loginfrom", ""),
        ("h5sig", q("h5sig", "")),
        ("loginty", q("loginty", "6")),
    ]
    return urlencode(items)


def make_qq_qr():
    jar = CookieJar()
    opener = build_opener(HTTPCookieProcessor(jar), StopRedirect())
    xlogin_headers = {
        "User-Agent": QQ_XLOGIN_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": "https://openmobile.qq.com/",
        "X-Requested-With": "com.tencent.apps.valorant",
        "Cookie": "accountType=5; clientType=9",
    }
    _, _, raw_html = _qq_open(opener, QQ_XLOGIN_URL, headers=xlogin_headers)
    html = raw_html.decode("utf-8", errors="ignore")
    sig_match = re.search(r"""g_login_sig\s*=\s*(?:encodeURIComponent\()?['"]([^'"]+)['"]""", html)
    login_sig = sig_match[1] if sig_match else _cookie_value(jar, "pt_login_sig")
    jsver = _extract_jsver(html)
    aegis_uid = _cookie_value(jar, "__aegis_uid")
    if not aegis_uid:
        sip, cip = _cookie_value(jar, "pt_serverip"), _cookie_value(jar, "pt_clientip")
        if sip and cip:
            aegis_uid = f"{sip}-{cip}-4458"
    openlogin = _build_pt_openlogin_data(QQ_XLOGIN_URL, jar)
    qr_params = {
        "s": "8",
        "e": "0",
        "appid": "716027609",
        "type": "0",
        "t": str(random.random()),
        "u1": QQ_CALLBACK_URL,
        "daid": "381",
        "pt_3rd_aid": "102061775",
    }
    qr_headers = {
        "User-Agent": QQ_XLOGIN_UA,
        "Referer": QQ_XLOGIN_URL,
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "X-Requested-With": "com.tencent.apps.valorant",
    }
    _, _, qr_bytes = _qq_open(opener, PTQR_SHOW_URL + "?" + urlencode(qr_params), headers=qr_headers)
    qrsig = _cookie_value(jar, "qrsig")
    if not qr_bytes or not qrsig:
        raise RuntimeError("QQ 未签发二维码或缺少 qrsig")
    session = {
        "opener": opener,
        "jar": jar,
        "qrsig": qrsig,
        "login_sig": login_sig,
        "jsver": jsver,
        "aegis_uid": aegis_uid,
        "openlogin": openlogin,
    }
    return session, qr_bytes


def is_allowed_check_sig_url(url):
    if not isinstance(url, str):
        return False
    parsed = urlsplit(url)
    return (parsed.scheme == "https"
            and parsed.netloc.lower() in QQ_CHECK_SIG_HOSTS
            and parsed.path == "/check_sig")


def wait_for_qq_tokens(session, stop):
    opener, jar = session["opener"], session["jar"]
    token = ptqrtoken(session["qrsig"])
    poll_headers = {
        "User-Agent": QQ_EMULATOR_UA,
        "Referer": QQ_XLOGIN_URL,
        "Accept": "*/*",
        "X-Requested-With": "com.tencent.apps.valorant",
    }
    deadline = time.monotonic() + 120
    stop.wait(1.5)
    while not stop.is_set() and time.monotonic() < deadline:
        params = {
            "u1": QQ_CALLBACK_URL,
            "from_ui": "1",
            "type": "1",
            "ptlang": "2052",
            "ptqrtoken": str(token),
            "daid": "381",
            "aid": "716027609",
            "pt_3rd_aid": "102061775",
            "pt_openlogin_data": session["openlogin"],
            "device": "2",
            "ptopt": "1",
            "pt_uistyle": "35",
            "jsver": session["jsver"],
            "r": str(random.random()),
        }
        if session.get("login_sig"):
            params["login_sig"] = session["login_sig"]
        if session.get("aegis_uid"):
            params["aegis_uid"] = session["aegis_uid"]
        try:
            _, _, raw = _qq_open(opener, PTQR_LOGIN_URL + "?" + urlencode(params), headers=poll_headers)
        except LoginTimeout:
            stop.wait(2)
            continue
        text = raw.decode("utf-8", errors="ignore")
        parsed = parse_ptui_cb(text)
        if not parsed:
            raise RuntimeError("QQ 登录返回异常响应")
        code, redirect_url, msg = parsed
        if re.search(r"滑块|人机验证|captcha", msg, re.I):
            raise RuntimeError("QQ 登录状态校验涉及人机验证，已停止")
        if code in ("66", "67"):
            stop.wait(2)
            continue
        if code == "65":
            return None
        if code == "68":
            raise RuntimeError("QQ 扫码已取消")
        if code != "0":
            safe_code = code if code.isdigit() else "unknown"
            raise RuntimeError(f"QQ 登录返回异常状态（code={safe_code}）")
        openid, access_token = extract_qq_tokens(redirect_url)
        if openid and access_token:
            return openid, access_token
        extra_urls = [redirect_url]
        if is_allowed_check_sig_url(redirect_url):
            _, hdrs, sig_raw = _qq_open(
                opener, redirect_url, headers={"User-Agent": QQ_EMULATOR_UA}, allow_redirect_status=True
            )
            loc = hdrs.get("Location") or ""
            sig_body = sig_raw.decode("utf-8", errors="ignore")
            for candidate in (loc, sig_body):
                extra_urls.append(candidate)
                openid, access_token = extract_qq_tokens(candidate)
                if openid and access_token:
                    return openid, access_token
        for keystr in _collect_keystrs(extra_urls, jar):
            cb_url = OPENMOBILE_REDIRECT_URL + "?" + urlencode({"keystr": keystr})
            cb_headers = {"User-Agent": QQ_EMULATOR_UA, "Referer": "https://imgcache.qq.com/"}
            _, _, cb_raw = _qq_open(opener, cb_url, headers=cb_headers)
            cb_text = cb_raw.decode("utf-8", errors="ignore")
            openid, access_token = extract_qq_tokens(cb_text)
            if openid and access_token:
                return openid, access_token
        raise RuntimeError("QQ 扫码已确认，但未获取到授权令牌")
    return None


def exchange_qq(openid, access_token):
    body = {
        "clienttype": 9,
        "config_params": {"client_dev_name": "23117RK66C", "lang_type": 0},
        "login_info": {
            "appid": 102061775,
            "openid": openid,
            "qq_info_type": 5,
            "sig": access_token,
            "uin": 0,
        },
        "mappid": 10200,
        "mcode": "132f0a77d34402abc8463d60100011d19b0e",
        "source_game_zone": "agame",
        "game_zone": "agame",
    }
    headers = {
        "Cookie": "clientType=9; openid=null; access_token=null;",
        "User-Agent": QQ_MVAL_UA,
        "Content-Type": "application/json",
        "Accept-Encoding": "gzip",
    }
    opener = build_opener(StopRedirect())
    _, _, raw = _qq_open(opener, QQ_LOGIN_BY_QQ_URL, headers=headers, data=json.dumps(body).encode())
    text = raw.decode("utf-8", errors="ignore")
    if re.search(r"captcha|滑块|验证码|人机验证", text, re.I):
        raise RuntimeError("掌瓦 QQ 登录涉及人机验证，已停止")
    try:
        reply = json.loads(text)
    except ValueError:
        raise RuntimeError("掌瓦 QQ 登录未返回预期的 JSON") from None
    info = (reply.get("data") or {}).get("login_info") or {}
    if (reply.get("result") not in (None, 0) or info.get("result") not in (None, 0)
            or not info.get("wt") or not info.get("user_id")):
        raise RuntimeError("掌瓦未返回有效 QQ 登录态")
    info.setdefault("openid", openid)
    info.setdefault("access_token", access_token)
    info["third_type"] = info.get("third_type") or "qc"
    return info


def login_cookie(info):
    uin = info.get("uin") or 0
    fields = dict(clientType=9, uin=f"o{uin}", appid=102061775, acctype=info.get("third_type") or "wx",
                  openid=info.get("openid") or "null", access_token=info.get("access_token") or "null",
                  userId=info["user_id"], accountType=5, tid=info["wt"])
    fields.update({k: info[k] for k in ("ctt", "sk") if info.get(k)})
    return "; ".join(f"{k}={v}" for k, v in fields.items())


def auth_request(endpoint, info, body):
    cookies = {}
    result = request(MVAL + "/go/auth/" + endpoint + "?source_game_zone=agame&game_zone=agame",
                     body=body, cookie=login_cookie(info), refresh_cookies=cookies)
    if any(str(result.get(key)) in {"201", "1001", "1003", "999999"} for key in ("result", "ret")):
        raise LoginExpired(f"{endpoint} 拒绝原登录凭证")
    if (not any(k in result for k in ("result", "ret")) or
            any(result[k] not in (0, "0") for k in ("result", "ret") if k in result)):
        raise RuntimeError(f"{endpoint} 未成功")
    return result.get("data") or {}, cookies


def refresh_tickets(old):
    candidate = old.copy()
    shared = dict(source_game_zone="agame", game_zone="agame")
    data, cookies = auth_request(
        "refresh_client_ticket", old,
        dict(shared, ct=old["ct"], config_params={"lang_type": 0},
             local_is_new_user=0, user_id=str(old["user_id"])),
    )
    tickets = data.get("ct_info") or data
    candidate.update(
        ct=tickets.get("ct") or data.get("ct"),
        wt=cookies.get("tid") or tickets.get("wt") or data.get("wt"),
    )
    for key in ("ctt", "sk"):
        if cookies.get(key):
            candidate[key] = cookies[key]
    return candidate


def fetch_shop(info):
    return request(MVAL + "/go/mlol_store/agame/user_store", body={"_t": int(time.time())},
                   cookie=login_cookie(info), shop_headers=True)


def check_shop(reply):
    message = str(reply.get("errMsg") or reply.get("err_msg") or reply.get("msg") or "").lower()
    if (str(reply.get("result")) in {"201", "1001", "1003", "999999"}
            or any(s in message for s in ("ticket expire", "auth web ticket fail", "登录失效"))):
        raise LoginExpired("掌瓦登录态失效")
    if type(reply.get("result")) is int and reply["result"] != 0:
        raise RuntimeError(f"掌瓦商店返回业务错误码 {reply['result']}")


def local_login(parent=None, provider="wechat"):
    import tkinter as tk
    from PIL import Image, ImageTk

    is_qq = provider == "qq"
    label = "QQ" if is_qq else "微信"
    stop = threading.Event()
    messages = queue.SimpleQueue()
    window = tk.Toplevel(parent) if parent is not None else tk.Tk()
    window.title(f"掌上无畏契约 · {label}扫码登录")
    caption = tk.Label(window, text=f"正在向{label}申请二维码…", padx=24, pady=12)
    caption.pack()
    picture = tk.Label(window)
    picture.pack()

    def worker():
        try:
            while not stop.is_set():
                try:
                    token_or_session, qr = make_qq_qr() if is_qq else make_qr()
                except LoginTimeout:
                    messages.put(("status", "申请二维码超时，稍后重试…"))
                    stop.wait(3)
                    continue
                messages.put(("qr", qr))
                result = (wait_for_qq_tokens(token_or_session, stop) if is_qq
                          else wait_for_code(token_or_session, stop))
                if stop.is_set():
                    return
                if result:
                    messages.put(("done", result))
                    return
                messages.put(("status", "二维码已过期，正在刷新…"))
        except Exception as exc:
            messages.put(("error", exc))

    outcome = {}

    def update():
        while not messages.empty():
            kind, value = messages.get()
            if kind in ("done", "error"):
                outcome[kind] = value
                window.destroy()
                return
            if kind == "qr":
                with Image.open(io.BytesIO(value)) as img:
                    if img.width < 240:
                        img = img.resize((280, 280), Image.NEAREST)
                    picture.image = ImageTk.PhotoImage(img, master=window)
                picture.configure(image=picture.image)
                caption.configure(text=f"请用绑定国服角色的{label}扫码，在手机上确认登录。")
                print("二维码已显示，正在等待手机确认。", flush=True)
            else:
                picture.configure(image="")
                caption.configure(text=value)
        window.after(150, update)

    window.protocol("WM_DELETE_WINDOW", window.destroy)
    threading.Thread(target=worker, daemon=True).start()
    window.after(0, update)
    try:
        window.wait_window()
    finally:
        stop.set()
    if "error" in outcome:
        raise outcome["error"]
    if "done" not in outcome:
        raise RuntimeError("已关闭扫码窗口")
    if is_qq:
        openid, access_token = outcome["done"]
        return exchange_qq(openid, access_token)
    return exchange(outcome["done"])
