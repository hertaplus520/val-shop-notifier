"""Execute a single daily issue delivery in a private GitHub repository."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

from valshop.zhangwa import LoginExpired, check_shop, fetch_shop
from valshop.render import render, sanitize
from valshop.icons import load_lookup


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
    previous = daily_issue(issues, day - timedelta(days=1))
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
    day = datetime.now(timezone(timedelta(hours=8))).date()
    issues = list_issues(DAILY_LABEL)
    if daily_issue(issues, day):
        close_previous(issues, day)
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
    title, body = render(sample, day, owner, mode, os.getenv("WISHLIST", ""),
                         icon_lookup=load_lookup() if mode == "full" else None)
    (directory / "issue.json").write_text(json.dumps(dict(title=title, body=body, day=str(day))), encoding="utf8")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
        print("publish=true", file=out)


def publish(directory):
    from datetime import date
    issue = json.loads((directory / "issue.json").read_text(encoding="utf8"))
    day = date.fromisoformat(issue.pop("day"))
    issues = list_issues(DAILY_LABEL)
    if not daily_issue(issues, day):
        ensure_label(DAILY_LABEL, "1d76db")
        issue["labels"] = [DAILY_LABEL]
        created = api("POST", "issues", issue)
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
