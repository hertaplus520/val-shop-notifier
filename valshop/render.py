"""Sanitize shop samples and render the daily weapon group."""
import html
import re
from urllib.parse import urlsplit

from valshop.icons import tier_from_quality
from valshop.wishlist import match_wishes


def discount_field(key):
    return any(word in key.lower() for word in (
        "discount", "sale_price", "original_price", "origin_price", "off_rate", "折扣",
    ))


def price(value):
    return str(value) if re.fullmatch(r"[0-9]{1,9}", str(value)) else None


def picture(value):
    if not isinstance(value, str):
        return None
    url = urlsplit(value)
    if (url.scheme != "https" or url.netloc.lower() != "game.gtimg.cn"
            or not re.fullmatch(r"/images/val/[A-Za-z0-9_./%-]+", url.path)):
        return None
    return "https://game.gtimg.cn" + url.path


def md_escape(text):
    """Escape GitHub Markdown syntax and neutralize @mentions in untrusted text."""
    escaped = html.escape(str(text)).replace("\r", " ").replace("\n", " ")
    for ch in ("\\", "`", "[", "]", "(", ")", "|", "*", "_", "~"):
        escaped = escaped.replace(ch, "\\" + ch)
    return escaped.replace("@", "@\u200b")


def sanitize(raw, info):
    """Retain containers and shop fields. Unknown scalar values are redacted."""
    private = {str(info[k]) for k in ("user_id", "wt", "ct", "access_token", "openid", "ctt", "sk")
               if info.get(k)}
    raw_uin = info.get("uin")
    if raw_uin is not None:
        uin_str = str(raw_uin).strip().lstrip("oO")
        if uin_str and uin_str != "0":
            private.add(uin_str)
            private.add("o" + uin_str)

    def clean(value, key=""):
        if isinstance(value, dict):
            out = {}
            for field, child in value.items():
                normalized = field.lower().replace("_", "")
                if (not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,48}", field)
                        or any(v in field for v in private)
                        or any(s in normalized for s in (
                            "token", "cookie", "account", "user", "openid", "auth", "ticket",
                            "session", "phone", "email", "role", "uin", "credential", "guid",
                            "profile", "identity", "nickname", "personal", "address", "mobile",
                        )) or normalized in {"ct", "wt", "sk", "tid", "ctt", "reqid"}):
                    continue
                out[field] = clean(child, field)
            return out
        if isinstance(value, list):
            return [clean(child, key) for child in value]
        if key == "goods_name" and isinstance(value, str):
            if not (0 < len(value) <= 120 and value.isprintable()):
                return None
            return "名称已隐藏" if any(v in value for v in private) else value
        if any(v in str(value) for v in private):
            return None
        if key in {"goods_pic", "bg_image"}:
            return picture(value)
        if key in {"title", "key", "quality"} and isinstance(value, str):
            return value if re.fullmatch(r"[\w\s./：·！!（）()｜|+\-]{1,95}", value) else None
        if key == "goods_id" and re.fullmatch(r"[a-fA-F0-9-]{36}", str(value)):
            return value
        if key in {"rmb_price", "quality", "result", "end_ts", "cur_ts", "time"} or discount_field(key):
            if isinstance(value, (int, float)) or re.fullmatch(r"[0-9.]{1,15}%?", str(value)):
                return value
        return None
    return clean(raw)


def groups(sample):
    sections = sample.get("data")
    sections = sections if isinstance(sections, list) else [sections]
    if not sections or not all(isinstance(group, dict) for group in sections):
        raise ValueError("商店分组结构异常")
    return sections


def daily_group(sample):
    sections = groups(sample)
    daily = [s for s in sections if s.get("key") == "dailystore"]
    if len(daily) == 1:
        return daily[0]
    if not daily and not sections[0].get("key"):
        return sections[0]
    raise ValueError("未能唯一识别每日商店分组")


def suspect(sample):
    def has_discount(value):
        if isinstance(value, dict):
            return any(discount_field(k) or has_discount(v) for k, v in value.items())
        return isinstance(value, list) and any(has_discount(v) for v in value)
    if has_discount(sample):
        return True
    daily = daily_group(sample)
    for group in groups(sample):
        if group is daily or group.get("key") == "kingdomstore":
            continue
        if group.get("key"):
            return True
        items = group.get("list") or []
        if (not items or not all(isinstance(item, dict) and
                (str(item.get("bg_image") or "").endswith("/accessory.png") or
                 re.search(r"/(PlayerCards|Charms|Sprays|PlayerTitles)/", str(item.get("goods_pic"))))
                for item in items)):
            return True
    return False


def daily_items(sample):
    items = daily_group(sample).get("list")
    if not isinstance(items, list) or not items:
        raise ValueError("每日商品为空")
    if any(not isinstance(item, dict) or not item.get("goods_name")
           or price(item.get("rmb_price")) is None for item in items):
        raise ValueError("每日商品缺少名称或点券价格")
    return items


def shop_images(items, lookup):
    return [(lookup(item) if lookup else None) or picture(item.get("goods_pic")) for item in items]


def shop_tiers(items, lookup=None):
    return [(lookup(item) if lookup else "") or tier_from_quality(item.get("quality")) for item in items]


def render(sample, day, owner, mode, wishlist, *, icon_lookup=None, images=None,
           diary=(), tiers=None, luck=(), card_url=None):
    if mode not in {"simple", "full"}:
        raise ValueError("MODE 必须是 simple 或 full")
    items = daily_items(sample)
    wishes = match_wishes(wishlist, items) if isinstance(wishlist, str) else wishlist
    tier_list = list(tiers) if tiers is not None else []
    show_tiers = any(tier_list)
    rows = [f"@{owner}", "", f"今日商店（{day}）", ""]
    if mode == "full":
        if images is None:
            images = shop_images(items, icon_lookup)
        if show_tiers:
            rows.extend(["| 图片 | 皮肤 | 品质 | 价格 |", "|---|---|---|---:|"])
        else:
            rows.extend(["| 图片 | 皮肤 | 价格 |", "|---|---|---:|"])
    for index, item in enumerate(items):
        cost = price(item.get("rmb_price"))
        name = md_escape(item.get("goods_name"))
        tier = md_escape(tier_list[index]) if index < len(tier_list) and tier_list[index] else ""
        if mode == "simple":
            suffix = f"（{tier}）" if tier else ""
            rows.append(f"- {name}{suffix}：{cost} 点券")
        else:
            url = images[index]
            image = f"![{name}]({url})" if url else ""
            if show_tiers:
                rows.append(f"| {image} | {name} | {tier or '-'} | {cost} 点券 |")
            else:
                rows.append(f"| {image} | {name} | {cost} 点券 |")
    if card_url:
        rows.extend(["", f"[查看/下载今日商店卡片长图]({card_url})"])
    if suspect(sample):
        rows.extend(["", "检测到疑似夜市数据，已保存样本"])
    if luck:
        rows.extend(["", "  \n".join(md_escape(line) for line in luck)])
    if diary:
        rows.extend(["", "  \n".join(md_escape(line) for line in diary)])
    hit = any(skin for _, skin in wishes.values())
    title = ("【心愿单命中】" if hit else "") + f"【每日商店】{day}"
    return title, "\n".join(rows)
