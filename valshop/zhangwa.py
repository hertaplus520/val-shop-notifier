import base64
import hashlib
import io
import json
import queue
import re
import secrets
import ssl
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


MVAL = "https://app.mval.qq.com"


APP_ID = "wxcbb49f1f39656c2a"


BASE = dict(clienttype=9, config_params=dict(client_dev_name="22041216C", lang_type=0),
            mappid=10200, mcode="69028af6dca2c107f4f58290100011b1a303",
            source_game_zone="agame", game_zone="agame")


UA = ("mval/2.10062 Channel/3 Manufacturer/Redmi  Mozilla/5.0 "
      "(Linux; Android 12; 22041216C Build/V417IR; wv) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Version/4.0 Chrome/110.0.5481.154 Mobile Safari/537.36")


class StopRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class LoginTimeout(RuntimeError):
    pass


class LoginExpired(RuntimeError):
    pass


def request(url, *, body=None, cookie=None, script=False, shop_headers=False):
    headers = {"Content-Type": "application/json", "User-Agent": UA}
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
            raw = response.read().decode("utf-8")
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


def login_cookie(info):
    fields = dict(clientType=9, uin="o0", appid=102061775, acctype=info.get("third_type") or "wx",
                  openid=info.get("openid") or "null", access_token=info.get("access_token") or "null",
                  userId=info["user_id"], accountType=5, tid=info["wt"])
    fields.update({k: info[k] for k in ("ctt", "sk") if info.get(k)})
    return "; ".join(f"{k}={v}" for k, v in fields.items())


def fetch_shop(info):
    return request(MVAL + "/go/mlol_store/agame/user_store", body={"_t": int(time.time())},
                   cookie=login_cookie(info), shop_headers=True)


def check_shop(reply):
    message = str(reply.get("errMsg") or reply.get("err_msg") or reply.get("msg") or "").lower()
    if (str(reply.get("result")) in {"1001", "1003", "999999"}
            or any(s in message for s in ("ticket expire", "auth web ticket fail", "登录失效"))):
        raise LoginExpired("掌瓦登录态失效")
    if type(reply.get("result")) is int and reply["result"] != 0:
        raise RuntimeError(f"掌瓦商店返回业务错误码 {reply['result']}")


def local_login(parent=None):
    import tkinter as tk
    from PIL import Image, ImageTk

    stop = threading.Event()
    messages = queue.SimpleQueue()
    window = tk.Toplevel(parent) if parent is not None else tk.Tk()
    window.title("掌上无畏契约 · 微信扫码登录")
    caption = tk.Label(window, text="正在向微信申请二维码…", padx=24, pady=12)
    caption.pack()
    picture = tk.Label(window)
    picture.pack()

    def worker():
        try:
            while not stop.is_set():
                try:
                    uuid, qr = make_qr()
                except LoginTimeout:
                    messages.put(("status", "申请二维码超时，稍后重试…"))
                    stop.wait(3)
                    continue
                messages.put(("qr", qr))
                code = wait_for_code(uuid, stop)
                if stop.is_set():
                    return
                if code:
                    messages.put(("done", code))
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
                    picture.image = ImageTk.PhotoImage(img, master=window)
                picture.configure(image=picture.image)
                caption.configure(text="请用绑定国服角色的微信扫码，在手机上确认登录。")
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
    return exchange(outcome["done"])
