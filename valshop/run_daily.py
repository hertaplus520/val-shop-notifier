"""Execute a single daily issue delivery in a private GitHub repository."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import sleep

from valshop.card import render_shop_card, upload_latest_card
from valshop.credential_state import CredentialState, GitHubRequestError, query_with_renewal
from valshop.icons import load_lookup
from valshop.render import daily_items, render, sanitize, shop_images, shop_tiers, suspect
from valshop.stats import advance as advance_luck, record as record_luck
from valshop.wishlist import match_wishes, record
from valshop.zhangwa import LoginExpired, LoginTimeout, check_shop, fetch_shop


def api(method, path, payload=None, *, pages=False):
    args = ["gh", "api", "--method", method, f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}"]
    if pages:
        args += ["--paginate", "--slurp"]
    if payload is not None:
        args += ["--input", "-"]
    try:
        result = subprocess.run(args, input=json.dumps(payload).encode() if payload is not None else None,
                                capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise GitHubRequestError(method, path) from None
    if result.returncode:
        match = re.search(rb"\(HTTP ([0-9]{3})\)", result.stderr)
        raise GitHubRequestError(method, path, int(match[1]) if match else None)
    data = json.loads(result.stdout) if result.stdout.strip() else None
    return [item for page in data for item in page] if pages else data


DAILY_LABEL = "daily-shop"
MASK_FIELDS = ("user_id", "wt", "ct", "access_token", "openid", "ctt", "sk")


def list_issues(label):
    return [i for i in api("GET", f"issues?labels={label}&state=all&per_page=100", pages=True)
            if "pull_request" not in i and i["user"]["login"] == "github-actions[bot]"
            and any(entry["name"] == label for entry in i["labels"])]


def daily_issue(issues, day):
    titles = {f"【每日商店】{day}", f"【心愿单命中】【每日商店】{day}"}
    return next((i for i in issues if i["title"] in titles), None)


def close_older_open_issues(issues, current_number):
    for issue in issues:
        if issue["state"] == "open" and issue["number"] < current_number:
            api("PATCH", f"issues/{issue['number']}", {"state": "closed"})


def ensure_label(name, color):
    labels = api("GET", "labels?per_page=100", pages=True)
    if not any(label["name"] == name for label in labels):
        api("POST", "labels", {"name": name, "color": color})


def expired(issues, owner):
    if any(i["state"] == "open" and any((l.get("name") if isinstance(l, dict) else l) == "login-expired" for l in i.get("labels", [])) for i in issues):
        return
    ensure_label("login-expired", "b60205")
    api("POST", "issues", {"title": "掌瓦登录已过期", "labels": ["login-expired"],
                           "body": f"@{owner}\n\n请在本机重新运行配置助手扫码登录掌瓦，以重新登记自动续期凭证。"})


def clear_expired_issues():
    try:
        for issue in list_issues("login-expired"):
            if issue["state"] == "open" and any((l.get("name") if isinstance(l, dict) else l) == "login-expired" for l in issue.get("labels", [])):
                api("PATCH", f"issues/{issue['number']}", {"state": "closed"})
    except RuntimeError:
        print("::warning::关闭历史登录提醒失败，本次商店推送继续。")


def fetch_with_retry(info):
    try:
        return fetch_shop(info)
    except LoginTimeout:
        print("商店查询超时，5 秒后重试一次。", flush=True)
        sleep(5)
        return fetch_shop(info)


def mask_login(info):
    values = [str(info[k]) for k in MASK_FIELDS if info.get(k)]
    raw_uin = info.get("uin")
    if raw_uin is not None:
        uin_str = str(raw_uin).strip().lstrip("oO")
        if uin_str and uin_str != "0":
            values.extend((uin_str, "o" + uin_str))
    for value in values:
        escaped = value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::add-mask::{escaped}", flush=True)


def _safe_record_luck(shop_date, items, tiers):
    try:
        return record_luck(shop_date, items, tiers)
    except Exception as exc:
        print(f"::warning::欧气统计读写跳过（{type(exc).__name__}），本次仅展示今日评级，不影响每日推送。")
        _, fallback = advance_luck({}, shop_date, items, tiers)
        return {"badge": fallback["badge"], "lines": fallback["lines"][:2]}


def prepare(directory, owner):
    # The shop rolls over at 08:00 Beijing time, which is midnight UTC.
    shop_date = datetime.now(timezone.utc).date()
    issues = list_issues(DAILY_LABEL)
    current = daily_issue(issues, shop_date)
    key = os.environ.pop("SHOP_STATE_KEY", "")
    if current:
        close_older_open_issues(issues, current["number"])
        print("当天 Issue 已存在")
        if not key:
            return
    info = json.loads(os.environ.pop("SHOP_LOGIN", "") or "{}")
    if not info.get("user_id") or not info.get("wt"):
        raise ValueError("商店 Secret 缺少凭证")
    mask_login(info)
    try:
        if key and info.get("enrollment") and info.get("ct"):
            def query(login):
                mask_login(login)
                return fetch_with_retry(login)

            raw, info = query_with_renewal(info, shop_date, CredentialState(key, api), query,
                                           already_published=bool(current))
        elif current:
            return
        else:
            raw = fetch_with_retry(info)
        if current:
            return
        sample = sanitize(raw, info)
        (directory / "shop.json").write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf8")
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
            print("sample=true", file=out)
        check_shop(raw)
    except LoginExpired:
        expired(list_issues("login-expired"), owner)
        return
    clear_expired_issues()
    mode = os.getenv("MODE") or "full"
    items = daily_items(sample)
    wishes = match_wishes(os.getenv("WISHLIST", ""), items)
    diary = record(wishes, shop_date)
    quiet = os.getenv("WISHLIST_ONLY", "").strip().lower() == "true"
    if quiet and wishes and not any(skin for _, skin in wishes.values()) and not suspect(sample):
        _safe_record_luck(shop_date, items, shop_tiers(items, None))
        print("免打扰：今日未命中心愿单，已记录蹲皮进度与欧气统计，跳过每日 Issue 和 SMTP。")
        return
    lookup = load_lookup() if mode == "full" else None
    images = shop_images(items, lookup) if mode == "full" else []
    tiers = shop_tiers(items, getattr(lookup, "tier", None))
    luck = _safe_record_luck(shop_date, items, tiers)
    card_url = None
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if mode == "full" and (repo or os.environ.get("VALSHOP_RENDER_CARD")):
        card_path = directory / "shop-card.png"
        try:
            render_shop_card(card_path, shop_date, items, images, tiers,
                             wishes=wishes, luck=luck, diary=diary)
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
                print("card=true", file=out)
            if repo and run_id:
                card_url = f"https://github.com/{repo}/actions/runs/{run_id}#artifacts"
            if os.getenv("SAVE_CARD_TO_REPO", "").strip().lower() == "true":
                try:
                    uploaded_url = upload_latest_card(card_path, shop_date)
                    if uploaded_url:
                        card_url = uploaded_url
                except Exception as exc:
                    print(f"::warning::商店卡片提交到仓库失败（{type(exc).__name__}），改用当次运行产物链接。")
        except Exception as exc:
            print(f"::warning::商店卡片长图生成跳过（{type(exc).__name__}），不影响每日推送。")
    title, body = render(sample, shop_date, owner, mode, wishes, images=images,
                         diary=diary, tiers=tiers, luck=luck["lines"], card_url=card_url)
    issue = dict(title=title, body=body, day=shop_date.isoformat(), images=images,
                 diary=diary, tiers=tiers, luck=luck["lines"])
    (directory / "issue.json").write_text(json.dumps(issue), encoding="utf8")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
        print("publish=true", file=out)


def publish(directory):
    from datetime import date
    issue = json.loads((directory / "issue.json").read_text(encoding="utf8"))
    day = date.fromisoformat(issue.pop("day"))
    issues = list_issues(DAILY_LABEL)
    current = daily_issue(issues, day)
    if not current:
        ensure_label(DAILY_LABEL, "1d76db")
        current = api("POST", "issues", dict(title=issue["title"], body=issue["body"], labels=[DAILY_LABEL]))
        print("已创建", current["html_url"])
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
            print("created=true", file=out)
    close_older_open_issues(issues, current["number"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["prepare", "publish"])
    command = parser.parse_args().step
    directory = Path(os.environ["RUNNER_TEMP"]) / "valshop-daily"
    directory.mkdir(exist_ok=True)
    try:
        if command == "prepare":
            prepare(directory, os.environ["GITHUB_REPOSITORY_OWNER"])
        else:
            publish(directory)
    except (RuntimeError, ValueError, KeyError) as exc:
        sys.exit(str(exc) if isinstance(exc, RuntimeError) else "每日商店数据或配置异常")
