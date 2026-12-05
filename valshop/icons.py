"""Resolve public skin images for GitHub's image proxy."""
import json
from http.client import HTTPException
import re
import unicodedata
from urllib.request import urlopen
from uuid import UUID


CATALOG = "https://valorant-api.com/v1/weapons/skins?language=zh-CN"


def normalize_name(value):
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def uuid_key(value):
    try:
        return str(UUID(str(value)))
    except ValueError:
        return None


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


def load_lookup():
    try:
        with urlopen(CATALOG, timeout=12) as response:
            catalog = json.load(response)
        if catalog["status"] == 200 and isinstance(catalog["data"], list):
            return build_lookup(catalog["data"])
    except (OSError, HTTPException, LookupError, TypeError, ValueError, AttributeError):
        pass
    print("皮肤目录不可用，本次 Issue 使用掌瓦原图")
    return None
