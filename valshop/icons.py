"""Resolve public skin images and content tiers from valorant-api.com."""
import json
from http.client import HTTPException
import re
import unicodedata
from urllib.request import urlopen
from uuid import UUID


CATALOG = "https://valorant-api.com/v1/weapons/skins?language=zh-CN"

CONTENT_TIERS = {
    "12683d76-48d7-84a3-4e09-6985794f0445": "精选",
    "0cebb8be-46d7-c12a-d306-e9907bfc5a25": "豪华",
    "60bca009-4182-7998-dee7-b8a2558dc369": "尊享",
    "e046854e-406c-37f4-6607-19a9ba8426fc": "传奇",
    "411e4a55-4e59-7757-41f0-86a53f101bb5": "终极",
}

TIER_COLORS = {
    "精选": "#5a9fe2",
    "豪华": "#00b59c",
    "尊享": "#e05697",
    "传奇": "#f5955b",
    "终极": "#facc15",
}

QUALITY_FALLBACK = {
    "blue": "精选",
    "green": "豪华",
    "pink": "尊享",
    "red": "尊享",
    "purple": "尊享",
    "orange": "传奇",
    "yellow": "终极",
    "gold": "终极",
}


def normalize_name(value):
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def uuid_key(value):
    try:
        return str(UUID(str(value)))
    except ValueError:
        return None


def tier_from_quality(value):
    if not isinstance(value, str):
        return ""
    return QUALITY_FALLBACK.get(value.strip().lower(), "")


def skin_icon(skin):
    candidates = [skin.get("displayIcon")]
    candidates.extend(level.get("displayIcon") for level in skin.get("levels", []))
    candidates.extend(chroma.get("fullRender") for chroma in skin.get("chromas", []))
    return next((u for u in candidates if isinstance(u, str) and re.fullmatch(
        r"https://media\.valorant-api\.com/(?:weaponskins|weaponskinlevels|weaponskinchromas)/"
        r"[0-9a-fA-F-]{36}/(?:displayicon|fullrender)\.png", u)), None)


def build_lookup(skins):
    by_id, by_name = {}, {}
    for skin in skins:
        url = skin_icon(skin)
        if not url:
            continue
        for variant in [skin, *skin.get("levels", []), *skin.get("chromas", [])]:
            key = uuid_key(variant.get("uuid"))
            if key:
                by_id[key] = url
        name = normalize_name(skin.get("displayName") or "")
        if name:
            by_name[name] = url if by_name.get(name, url) == url else None

    def lookup(item):
        filename = (item.get("goods_pic") or "").rsplit("/", 1)[-1].split(".")[0]
        return (by_id.get(uuid_key(item.get("goods_id"))) or by_id.get(uuid_key(filename))
                or by_name.get(normalize_name(item.get("goods_name") or "")))
    return lookup


def build_tier_lookup(skins):
    by_id, by_name = {}, {}
    for skin in skins:
        tier = CONTENT_TIERS.get(uuid_key(skin.get("contentTierUuid")) or "")
        if not tier:
            continue
        for variant in [skin, *skin.get("levels", []), *skin.get("chromas", [])]:
            key = uuid_key(variant.get("uuid"))
            if key:
                by_id[key] = tier
        name = normalize_name(skin.get("displayName") or "")
        if name:
            by_name[name] = tier if by_name.get(name, tier) == tier else None

    def lookup(item):
        filename = (item.get("goods_pic") or "").rsplit("/", 1)[-1].split(".")[0]
        return (by_id.get(uuid_key(item.get("goods_id")))
                or by_id.get(uuid_key(filename))
                or by_name.get(normalize_name(item.get("goods_name") or ""))
                or tier_from_quality(item.get("quality")))
    return lookup


def load_catalog():
    try:
        with urlopen(CATALOG, timeout=12) as response:
            catalog = json.load(response)
        if catalog["status"] == 200 and isinstance(catalog["data"], list):
            skins = catalog["data"]
            return build_lookup(skins), build_tier_lookup(skins)
    except (OSError, HTTPException, LookupError, TypeError, ValueError, AttributeError):
        pass
    print("皮肤目录不可用，本次使用掌瓦原图与回退品质")
    return None, None


def load_lookup():
    icon_lookup, tier_lookup = load_catalog()
    if icon_lookup is not None:
        icon_lookup.tier = tier_lookup
    return icon_lookup
