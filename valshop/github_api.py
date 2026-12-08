"""GitHub device authorization and private template setup."""
import base64
import json
import secrets
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from valshop.zhangwa import StopRedirect

TEMPLATE = "hertaplus520/val-shop-notifier"
DESTINATION = "val-shop-personal"
GITHUB_API = "https://api.github.com"

LOGIN_FIELDS = ("wt", "user_id", "access_token", "openid", "third_type", "uin", "ctt", "sk", "ct")


class GitHubError(RuntimeError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"GitHub 请求失败（HTTP {status}）")


def send(url, method, *, token=None, payload=None, form=False):
    headers = {"Accept": "application/json", "User-Agent": "val-shop-notifier"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = None
    if payload is not None:
        if form:
            body = urlencode(payload).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
    for attempt in range(3):
        try:
            with build_opener(StopRedirect()).open(Request(url, data=body, method=method, headers=headers),
                                                    timeout=30) as response:
                data = response.read()
            break
        except HTTPError as exc:
            raise GitHubError(exc.code) from None
        except (URLError, OSError) as exc:
            if attempt < 2:
                time.sleep(2)
                continue
            reason = getattr(exc, "reason", exc)
            raise RuntimeError(f"GitHub 连接失败（{type(reason).__name__}）") from None
    return json.loads(data) if data else {}


def authorize(client_id, show_code, stop):
    device = send("https://github.com/login/device/code", "POST", form=True,
                  payload={"client_id": client_id, "scope": "repo workflow"})
    if not device.get("device_code") or not device.get("user_code"):
        raise RuntimeError("GitHub 未签发设备码，请检查 Client ID 和 Device Flow 设置")
    show_code(device["user_code"])
    interval = max(1, int(device.get("interval", 5)))
    deadline = time.monotonic() + int(device["expires_in"])
    while time.monotonic() < deadline and not stop.wait(interval):
        response = send("https://github.com/login/oauth/access_token", "POST", form=True, payload={
            "client_id": client_id, "device_code": device["device_code"],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        if response.get("access_token"):
            return response["access_token"]
        error = response.get("error")
        if error == "slow_down":
            interval = max(interval + 5, int(response.get("interval", 0)))
        elif error != "authorization_pending":
            raise RuntimeError("GitHub 设备授权已取消、过期或未启用")
    raise RuntimeError("GitHub 设备授权已结束")


class Setup:
    def __init__(self, token):
        self.token = token

    def api(self, method, path, payload=None):
        return send(GITHUB_API + path, method, token=self.token, payload=payload)

    def repository(self):
        owner = self.api("GET", "/user")["login"]
        path = f"/repos/{owner}/{DESTINATION}"
        try:
            repo = self.api("GET", path)
        except GitHubError as exc:
            if exc.status != 404:
                raise
            self.api("POST", f"/repos/{TEMPLATE}/generate",
                     {"owner": owner, "name": DESTINATION, "private": True, "include_all_branches": False})
            for attempt in range(12):
                try:
                    repo = self.api("GET", path)
                    if repo.get("template_repository"):
                        break
                except GitHubError as retry:
                    if retry.status != 404:
                        raise
                time.sleep(2)
            else:
                raise RuntimeError("新仓库仍在准备，请稍后重新运行助手")
        if (repo.get("private") is not True or repo["owner"]["login"].lower() != owner.lower() or
                (repo.get("template_repository") or {}).get("full_name", "").lower() != TEMPLATE.lower()):
            raise RuntimeError("同名仓库的所有者、可见性或模板来源不符合要求")
        if not repo["has_issues"]:
            self.api("PATCH", path, {"has_issues": True})
        return path, repo["default_branch"]

    def _public_key(self, path):
        for attempt in range(6):
            try:
                return self.api("GET", path + "/actions/secrets/public-key")
            except GitHubError as exc:
                if exc.status != 404 or attempt == 5:
                    raise
                time.sleep(2)

    def _put_secret(self, path, name, value, key=None):
        from nacl.public import PublicKey, SealedBox
        key = key or self._public_key(path)
        box = SealedBox(PublicKey(base64.b64decode(key["key"])))
        encrypted = base64.b64encode(box.encrypt(value.encode())).decode("ascii")
        self.api("PUT", f"{path}/actions/secrets/{name}",
                 {"encrypted_value": encrypted, "key_id": key["key_id"]})
        return key

    def ensure_state_key(self, path):
        try:
            self.api("GET", path + "/actions/secrets/SHOP_STATE_KEY")
            return False
        except GitHubError as exc:
            if exc.status != 404:
                raise
        key_b64 = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
        self._put_secret(path, "SHOP_STATE_KEY", key_b64)
        return True

    def write_secrets(self, path, login, smtp):
        key = self._public_key(path)
        route = path + "/actions/secrets/"
        self._put_secret(path, "SHOP_LOGIN", json.dumps(login), key=key)
        if smtp is None:
            return
        # Keep delivery disabled during a multi-secret update. Write the password last.
        try:
            self.api("DELETE", route + "SMTP_PASS")
        except GitHubError as exc:
            if exc.status != 404:
                raise
        for name, value in smtp.items():
            if name != "SMTP_PASS":
                self._put_secret(path, name, value, key=key)
        self._put_secret(path, "SMTP_PASS", smtp["SMTP_PASS"], key=key)

    def configure(self, info, mode, wishlist, smtp=None, *, wishlist_only=False):
        from valshop.zhangwa import fetch_shop, check_shop
        from valshop.render import daily_group
        from valshop.mail import smtp_settings
        if smtp is not None:
            smtp = smtp_settings(smtp)
            if smtp is None:
                raise ValueError("请填全五项 SMTP 设置")
        shop = fetch_shop(info)
        check_shop(shop)
        if not daily_group(shop).get("list"):
            raise RuntimeError("账号未返回每日商店商品")
        path, branch = self.repository()
        login = {k: info[k] for k in LOGIN_FIELDS if info.get(k)}
        if login.get("ct"):
            self.ensure_state_key(path)
            login["enrollment"] = secrets.token_hex(16)
        self.write_secrets(path, login, smtp)
        for name, value in (("MODE", mode), ("WISHLIST", wishlist.strip()),
                            ("WISHLIST_ONLY", "true" if wishlist_only else "false")):
            route = path + "/actions/variables"
            try:
                self.api("GET", route + "/" + name)
            except GitHubError as exc:
                if exc.status != 404:
                    raise
                if value:
                    self.api("POST", route, {"name": name, "value": value})
            else:
                if value:
                    self.api("PATCH", route + "/" + name, {"name": name, "value": value})
                else:
                    self.api("DELETE", route + "/" + name)
        workflow = path + "/actions/workflows/daily.yml"
        for attempt in range(12):
            try:
                wf = self.api("GET", workflow)
                break
            except GitHubError as exc:
                if exc.status != 404 or attempt == 11:
                    raise
                time.sleep(2)
        if wf["state"] != "active":
            self.api("PUT", workflow + "/enable")
        dispatch = workflow + "/dispatches"
        self.api("POST", dispatch, {"ref": branch})
        actions_url = "https://github.com/" + workflow.removeprefix("/repos/")
        return actions_url, GITHUB_API + dispatch
