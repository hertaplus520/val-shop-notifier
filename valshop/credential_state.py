"""Authenticated storage for the daily workflow's rotating shop credentials."""
import base64
import binascii
import json
from time import sleep

from valshop.render import daily_group
from valshop.zhangwa import LoginExpired, check_shop, refresh_tickets


STATE_PATH = "contents/state/credential.enc"


class GitHubRequestError(RuntimeError):
    def __init__(self, method, path, status=None):
        super().__init__(f"GitHub {method} {path.split('?')[0]} 请求失败")
        self.status = status


class CredentialState:
    def __init__(self, key, api):
        from nacl.secret import SecretBox

        try:
            self.box = SecretBox(base64.b64decode(key, validate=True))
        except (ValueError, binascii.Error):
            raise RuntimeError("SHOP_STATE_KEY 格式无效") from None
        self.api = api

    def read(self):
        from nacl.exceptions import CryptoError

        try:
            file = self.api("GET", STATE_PATH)
        except GitHubRequestError as exc:
            if exc.status == 404:
                return {}, None
            raise
        try:
            contents = base64.b64decode(file["content"])
            state = json.loads(self.box.decrypt(base64.b64decode(contents.strip(), validate=True)))
            if not isinstance(state, dict):
                raise ValueError()
        except (ValueError, KeyError, TypeError, binascii.Error, CryptoError):
            raise RuntimeError("续期记录无法解密或格式异常") from None
        return state, file["sha"]

    def save(self, state, sha):
        contents = base64.b64encode(self.box.encrypt(json.dumps(state).encode("utf-8"))) + b"\n"
        payload = {"message": "保存加密商店续期状态",
                   "content": base64.b64encode(contents).decode("ascii")}
        if sha:
            payload["sha"] = sha
        for attempt in range(3):
            try:
                self.api("PUT", STATE_PATH, payload)
                return
            except GitHubRequestError as exc:
                if exc.status not in (None, 409, 422, 429, 500, 502, 503, 504) or attempt == 2:
                    raise
                sleep(2 ** attempt)
                latest, latest_sha = self.read()
                if latest == state:
                    return
                if latest_sha != sha:
                    raise RuntimeError("加密续期记录已变化，保留较新的仓库版本") from None


def query_with_renewal(seed, day, state_store, fetch, *, already_published=False):
    """Renew once per shop date, retaining the previous login if candidate validation fails."""
    stored, sha = state_store.read()
    enrolled = stored.get("enrollment") == seed["enrollment"]
    current = stored["login"] if enrolled else seed
    if enrolled and stored["shop_date"] >= day.isoformat():
        return (None if already_published else fetch(current)), current

    try:
        candidate = refresh_tickets(current)
        if not candidate.get("ct") or not candidate.get("wt") or candidate["wt"] == current["wt"]:
            raise RuntimeError("续期未返回可验证的新票据")
        raw = fetch(candidate)
        check_shop(raw)
        if raw.get("result") != 0 or not daily_group(raw).get("list"):
            raise RuntimeError("新票据商店验活结果不明确")
    except (RuntimeError, ValueError) as renewal_error:
        print(f"::warning::自动续期未完成（{type(renewal_error).__name__}），将验证原票据。", flush=True)
        try:
            raw = fetch(current)
            check_shop(raw)
        except LoginExpired:
            if not isinstance(renewal_error, LoginExpired):
                raise RuntimeError("续期未确认，原票据已失效") from None
            raise
        return raw, current

    # Publish the current shop even if GitHub has a temporary write failure.
    try:
        state_store.save({"enrollment": seed["enrollment"], "shop_date": day.isoformat(),
                          "login": candidate}, sha)
    except RuntimeError:
        print("::warning::新票据能查店，但未确认加密状态写入。", flush=True)
    else:
        print("自动续期已验证，新票据已加密保存。", flush=True)
    return raw, candidate
