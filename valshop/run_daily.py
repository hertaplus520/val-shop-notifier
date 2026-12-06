"""Execute a single daily issue delivery in a private GitHub repository."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from valshop.zhangwa import LoginExpired, check_shop, fetch_shop
from valshop.render import daily_items, render, sanitize, shop_images, suspect
from valshop.icons import load_lookup
from valshop.wishlist import match_wishes, record


def api(method, path, payload=None, *, pages=False):
    args = ["gh", "api", "--method", method, f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}"]
    if pages:
        args += ["--paginate", "--slurp"]
    if payload is not None:
        args += ["--input", "-"]
    result = subprocess.run(args, input=json.dumps(payload).encode() if payload is not None else None,
                            capture_output=True)
    if result.returncode:
        raise RuntimeError(f"GitHub {method} {path.split('?')[0]} 请求失败")
    data = json.loads(result.stdout) if result.stdout.strip() else None
    return [item for page in data for item in page] if pages else data


DAILY_LABEL = "daily-shop"


def list_issues(label):
    return [i for i in api("GET", f"issues?labels={label}&state=all&per_page=100", pages=True)
            if "pull_request" not in i and i["user"]["login"] == "github-actions[bot]"]


def daily_issue(issues, day):
    titles = {f"【每日商店】{day}", f"【心愿单命中】【每日商店】{day}"}
    return next((i for i in issues if i["title"] in titles), None)


def close_previous(issues, day):
    dated = []
    for issue in issues:
        match = re.fullmatch(r"(?:【心愿单命中】)?【每日商店】(\d{4}-\d{2}-\d{2})", issue["title"])
        if match and match[1] < day.isoformat():
            dated.append((match[1], issue))
    previous = max(dated, key=lambda entry: entry[0])[1] if dated else None
    if previous and previous["state"] == "open":
        api("PATCH", f"issues/{previous['number']}", {"state": "closed"})


def ensure_label(name, color):
    labels = api("GET", "labels?per_page=100", pages=True)
    if not any(label["name"] == name for label in labels):
        api("POST", "labels", {"name": name, "color": color})


def expired(issues, owner):
    if any(i["state"] == "open" and any(l["name"] == "login-expired" for l in i["labels"])
           for i in issues):
        return
    ensure_label("login-expired", "b60205")
    api("POST", "issues", {"title": "掌瓦登录已过期", "labels": ["login-expired"],
                           "body": f"@{owner}\n\n请在本机重新扫码登录掌瓦。"})


def prepare(directory, owner):
    # The shop rolls over at 08:00 Beijing time, which is midnight UTC.
    shop_date = datetime.now(timezone.utc).date()
    issues = list_issues(DAILY_LABEL)
    if daily_issue(issues, shop_date):
        close_previous(issues, shop_date)
        print("当天 Issue 已存在")
        return
    info = json.loads(os.environ.pop("SHOP_LOGIN"))
    if not info.get("user_id") or not info.get("wt"):
        raise ValueError("商店 Secret 缺少凭证")
    for value in info.values():
        if value:
            escaped = str(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            print(f"::add-mask::{escaped}", flush=True)
    try:
        raw = fetch_shop(info)
        sample = sanitize(raw, info)
        (directory / "shop.json").write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf8")
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
            print("sample=true", file=out)
        check_shop(raw)
    except LoginExpired:
        expired(list_issues("login-expired"), owner)
        return
    mode = os.getenv("MODE") or "full"
    items = daily_items(sample)
    wishes = match_wishes(os.getenv("WISHLIST", ""), items)
    diary = record(wishes, shop_date)
    quiet = os.getenv("WISHLIST_ONLY", "").strip().lower() == "true"
    if quiet and wishes and not any(skin for _, skin in wishes.values()) and not suspect(sample):
        print("免打扰：今日未命中心愿单，已记录蹲皮进度，跳过每日 Issue 和 SMTP。")
        return
    images = shop_images(items, load_lookup()) if mode == "full" else []
    title, body = render(sample, shop_date, owner, mode, wishes, images=images, diary=diary)
    issue = dict(title=title, body=body, day=shop_date.isoformat(), images=images, diary=diary)
    (directory / "issue.json").write_text(json.dumps(issue), encoding="utf8")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
        print("publish=true", file=out)


def publish(directory):
    from datetime import date
    issue = json.loads((directory / "issue.json").read_text(encoding="utf8"))
    day = date.fromisoformat(issue.pop("day"))
    issues = list_issues(DAILY_LABEL)
    if not daily_issue(issues, day):
        ensure_label(DAILY_LABEL, "1d76db")
        created = api("POST", "issues", dict(title=issue["title"], body=issue["body"], labels=[DAILY_LABEL]))
        print("已创建", created["html_url"])
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
            print("created=true", file=out)
    close_previous(issues, day)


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
