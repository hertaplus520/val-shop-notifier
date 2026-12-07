"""Rolling 30-day luck statistics persisted to state/luck_stats.json."""
import base64
from datetime import date, timedelta
import json
import os

from valshop.github_api import GitHubError, send
from valshop.render import price

HIGH_TIERS = frozenset({"尊享", "传奇", "终极"})
TOP_TIERS = frozenset({"传奇", "终极"})


def rate_today(prices, tiers):
    if not prices:
        return "平平无奇", 0, 0, 0
    avg = round(sum(prices) / len(prices))
    high_count = sum(1 for t in tiers if t in HIGH_TIERS)
    top_count = sum(1 for t in tiers if t in TOP_TIERS)
    if top_count >= 2 or avg >= 1500:
        badge = "欧皇附体"
    elif high_count >= 2 or avg >= 1250:
        badge = "小欧一把"
    elif high_count >= 1 or avg >= 1000:
        badge = "平平无奇"
    else:
        badge = "非酋保底"
    return badge, avg, high_count, top_count


def advance(previous, day, items, tiers, *, window_days=30):
    today = day.isoformat()
    cutoff = day - timedelta(days=window_days - 1)
    raw_days = dict((previous or {}).get("days") or {})
    today_prices = [int(price(item.get("rmb_price"))) for item in items]
    today_tiers = [tiers[i] if i < len(tiers) else "" for i in range(len(items))]
    raw_days[today] = {"prices": today_prices, "tiers": today_tiers}
    days = {}
    for key in sorted(raw_days):
        try:
            parsed = date.fromisoformat(key)
        except ValueError:
            continue
        if cutoff <= parsed <= day:
            entry = raw_days[key]
            if isinstance(entry, dict) and isinstance(entry.get("prices"), list):
                days[key] = entry
    updated = {"days": days}

    badge, today_avg, today_high, today_top = rate_today(today_prices, today_tiers)
    all_prices = [p for entry in days.values() for p in entry.get("prices", [])]
    all_tiers = [t for entry in days.values() for t in entry.get("tiers", [])]
    total_days = len(days)
    total_skins = len(all_prices)
    overall_avg = round(sum(all_prices) / total_skins) if total_skins else 0
    known_tiers = [t for t in all_tiers if t]
    high_total = sum(1 for t in known_tiers if t in HIGH_TIERS)
    top_total = sum(1 for t in known_tiers if t in TOP_TIERS)
    high_pct = round(high_total * 100 / len(known_tiers)) if known_tiers else 0

    today_detail = f"今日评级：{badge}（均价 {today_avg} 点券"
    if any(today_tiers):
        today_detail += f"，尊享及以上 {today_high} 把"
        if today_top:
            today_detail += f"，含传奇/终极 {today_top} 把"
    today_detail += "）"

    history_detail = f"近 {window_days} 天统计（已记录 {total_days} 天，共 {total_skins} 把皮肤）：均价 {overall_avg} 点券"
    if known_tiers:
        history_detail += f"，尊享及以上占比 {high_pct}%（传奇/终极 {top_total} 把）"

    summary = {
        "badge": badge,
        "today_avg": today_avg,
        "today_high": today_high,
        "today_top": today_top,
        "total_days": total_days,
        "total_skins": total_skins,
        "overall_avg": overall_avg,
        "high_pct": high_pct,
        "top_total": top_total,
        "lines": ["欧气统计", today_detail, history_detail],
    }
    return updated, summary


def record(day, items, tiers):
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GH_TOKEN", "")
    if not repo or not token:
        _, summary = advance({}, day, items, tiers)
        return summary
    url = f"https://api.github.com/repos/{repo}/contents/state/luck_stats.json"
    for attempt in range(3):
        try:
            file = send(url, "GET", token=token)
            previous = json.loads(base64.b64decode(file["content"]))
            if not isinstance(previous, dict) or not isinstance(previous.get("days", {}), dict):
                raise ValueError("luck_stats.json 格式异常")
            sha = file["sha"]
        except GitHubError as exc:
            if exc.status != 404:
                raise
            previous, sha = {}, None
        updated, summary = advance(previous, day, items, tiers)
        if previous == updated:
            return summary
        content = json.dumps(updated, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        payload = dict(message=f"更新欧气统计 {day}",
                       content=base64.b64encode(content.encode()).decode("ascii"))
        if sha:
            payload["sha"] = sha
        try:
            send(url, "PUT", token=token, payload=payload)
            return summary
        except GitHubError as exc:
            if exc.status not in (409, 422) or attempt == 2:
                raise
