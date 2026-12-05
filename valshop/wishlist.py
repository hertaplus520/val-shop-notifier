"""Exact wishlist matching and per-skin observation history."""
import base64
from datetime import date
import json
import os
import re

from valshop.github_api import GitHubError, send


def key(name):
    return "".join(name.split()).casefold()


def match_wishes(setting, items):
    """Map each normalized full name to its display spelling and today's matching skin."""
    offered = {key(item["goods_name"]): item["goods_name"] for item in items}
    wishes = {}
    for word in re.split("[,，]", setting):
        normalized = key(word)
        if normalized:
            wishes.setdefault(normalized, (word.strip(), offered.get(normalized)))
    return wishes


def advance(previous, wishes, day):
    today = day.isoformat()
    updated = {}
    hits, waiting = [], []
    for name, (display, hit) in wishes.items():
        old = previous.get(name)
        if old and old["last_checked_date"] > today:
            raise ValueError("蹲皮记录日期晚于查询日期")
        same_day = old and old["last_checked_date"] == today
        new_streak = not old or (not same_day and old["last_hit_date"] == old["last_checked_date"])
        start = today if new_streak else old["start_date"]
        misses = 0 if new_streak else old["miss_days"]
        last_hit = old["last_hit_date"] if old else None
        if hit:
            elapsed = (day - date.fromisoformat(start)).days + 1
            hits.append(f"蹲了 {elapsed} 天，终于刷出【{hit}】！")
            last_hit, misses = today, 0
        elif last_hit != today:
            if not same_day:
                misses += 1
            waiting.append(f"{display}（第 {misses} 天）")
        updated[name] = dict(start_date=start, miss_days=misses, last_checked_date=today,
                             last_hit_date=last_hit)
    lines = hits + (["蹲皮进度：" + "、".join(waiting)] if waiting else [])
    return updated, (["蹲皮日记", *lines] if lines else [])


def record(wishes, day):
    if not wishes:
        return []
    url = ("https://api.github.com/repos/" + os.environ["GITHUB_REPOSITORY"]
           + "/contents/state/wishlist_tracker.json")
    token = os.environ["GH_TOKEN"]
    for attempt in range(3):
        try:
            file = send(url, "GET", token=token)
            previous = json.loads(base64.b64decode(file["content"]))
            sha = file["sha"]
        except GitHubError as exc:
            if exc.status != 404:
                raise
            previous, sha = {}, None
        updated, diary = advance(previous, wishes, day)
        if previous == updated:
            return diary
        content = json.dumps(updated, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        payload = dict(message=f"更新蹲皮日记 {day}",
                       content=base64.b64encode(content.encode()).decode("ascii"))
        if sha:
            payload["sha"] = sha
        try:
            send(url, "PUT", token=token, payload=payload)
            return diary
        except GitHubError as exc:
            if exc.status not in (409, 422) or attempt == 2:
                raise
