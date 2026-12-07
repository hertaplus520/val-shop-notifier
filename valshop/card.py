"""Render a shareable dark Valorant-themed daily shop card PNG."""
import base64
import io
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from valshop.github_api import GitHubError, send
from valshop.icons import TIER_COLORS
from valshop.render import price
from valshop.zhangwa import StopRedirect

ALLOWED_IMAGE_HOSTS = frozenset({"media.valorant-api.com", "game.gtimg.cn"})
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGE_PIXELS = 4096 * 4096

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
)

BADGE_COLORS = {
    "欧皇附体": ("#f59e0b", "#0f1923"),
    "小欧一把": ("#ff4655", "#ffffff"),
    "平平无奇": ("#334155", "#e2e8f0"),
    "非酋保底": ("#475569", "#cbd5e1"),
}


def _load_font(size):
    from PIL import ImageFont
    for candidate in FONT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _fetch_image(url):
    if not isinstance(url, str):
        return None
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc.lower() not in ALLOWED_IMAGE_HOSTS:
        return None
    if parsed.netloc.lower() == "game.gtimg.cn" and not re.fullmatch(r"/images/val/[A-Za-z0-9_./%-]+", parsed.path):
        return None
    try:
        req = Request(url, headers={"User-Agent": "val-shop-notifier"})
        # Reject 3xx redirects so allowlisted CDN hosts cannot redirect to non-allowlisted origins.
        with build_opener(StopRedirect()).open(req, timeout=10) as resp:
            data = resp.read(MAX_IMAGE_BYTES + 1)
        if len(data) > MAX_IMAGE_BYTES:
            return None
        from PIL import Image
        with Image.open(io.BytesIO(data)) as img:
            if img.width <= 0 or img.height <= 0 or img.width * img.height > MAX_IMAGE_PIXELS:
                return None
            return img.convert("RGBA")
    except Exception:
        return None


def _truncate(draw, text, font, max_width):
    if draw.textlength(text, font=font) <= max_width:
        return text
    out = text
    while len(out) > 1 and draw.textlength(out + "…", font=font) > max_width:
        out = out[:-1]
    return out + "…"


def render_shop_card(output_path, day, items, images, tiers, *, wishes=None, luck=None, diary=(), fetcher=None):
    """Render the daily shop summary card to output_path (PNG). Returns Path or None."""
    from PIL import Image, ImageDraw

    fetcher = fetcher or _fetch_image
    wishes = wishes or {}
    hit_names = {skin for _, skin in wishes.values() if skin}
    luck_lines = [line for line in (luck or {}).get("lines", ()) if line != "欧气统计"]
    diary_lines = [line for line in diary if line != "蹲皮日记"]
    badge = (luck or {}).get("badge", "")

    width = 920
    pad = 40
    header_h = 132
    row_h = 152
    row_gap = 18
    rows_total = len(items) * row_h + max(0, len(items) - 1) * row_gap
    extra_lines = luck_lines + diary_lines
    footer_panel_h = (36 + len(extra_lines) * 34) if extra_lines else 0
    bottom_gap = 22 if footer_panel_h else 0
    height = pad + header_h + 24 + rows_total + bottom_gap + footer_panel_h + 56

    canvas = Image.new("RGBA", (width, height), "#0f1923")
    draw = ImageDraw.Draw(canvas)

    f_tag = _load_font(20)
    f_title = _load_font(36)
    f_sub = _load_font(22)
    f_name = _load_font(28)
    f_price = _load_font(30)
    f_pill = _load_font(18)
    f_body = _load_font(21)
    f_foot = _load_font(17)

    # Header card
    hx1, hy1, hx2, hy2 = pad, pad, width - pad, pad + header_h
    draw.rounded_rectangle((hx1, hy1, hx2, hy2), radius=18, fill="#162230", outline="#243447", width=2)
    draw.rounded_rectangle((hx1, hy1, hx1 + 10, hy2), radius=5, fill="#ff4655")
    draw.text((hx1 + 32, hy1 + 22), "VALORANT CN · DAILY SHOP", fill="#ff6b77", font=f_tag)
    draw.text((hx1 + 32, hy1 + 54), f"每日商店  {day}", fill="#ffffff", font=f_title)

    if badge:
        bg, fg = BADGE_COLORS.get(badge, ("#334155", "#ffffff"))
        bw = int(draw.textlength(badge, font=f_sub)) + 36
        bx2 = hx2 - 28
        bx1 = bx2 - bw
        by1 = hy1 + 42
        draw.rounded_rectangle((bx1, by1, bx2, by1 + 46), radius=23, fill=bg)
        draw.text((bx1 + 18, by1 + 9), badge, fill=fg, font=f_sub)

    # Skin rows
    y = hy2 + 24
    for index, item in enumerate(items):
        name = str(item.get("goods_name") or "")
        cost = price(item.get("rmb_price")) or "?"
        tier = tiers[index] if index < len(tiers) else ""
        accent = TIER_COLORS.get(tier, "#64748b")
        is_hit = name in hit_names

        rx1, ry1, rx2, ry2 = pad, y, width - pad, y + row_h
        border = "#ff4655" if is_hit else "#243447"
        fill = "#1f1c28" if is_hit else "#162230"
        draw.rounded_rectangle((rx1, ry1, rx2, ry2), radius=16, fill=fill, outline=border, width=2)
        draw.rounded_rectangle((rx1, ry1, rx1 + 8, ry2), radius=4, fill=accent)

        # Skin preview image box
        img_box_x, img_box_y, img_box_w, img_box_h = rx1 + 24, ry1 + 18, 300, row_h - 36
        draw.rounded_rectangle(
            (img_box_x, img_box_y, img_box_x + img_box_w, img_box_y + img_box_h),
            radius=12, fill="#0d151e",
        )
        skin_img = fetcher(images[index]) if index < len(images) and images[index] else None
        if skin_img is not None:
            sw, sh = skin_img.size
            if sw > 0 and sh > 0:
                scale = min((img_box_w - 20) / sw, (img_box_h - 16) / sh)
                nw, nh = max(1, int(sw * scale)), max(1, int(sh * scale))
                resized = skin_img.resize((nw, nh), Image.LANCZOS)
                ox = img_box_x + (img_box_w - nw) // 2
                oy = img_box_y + (img_box_h - nh) // 2
                canvas.alpha_composite(resized, (ox, oy))

        # Right text block
        tx = img_box_x + img_box_w + 26
        max_name_w = rx2 - tx - 24
        draw.text((tx, ry1 + 26), _truncate(draw, name, f_name, max_name_w), fill="#f8fafc", font=f_name)

        px = tx
        py = ry1 + 70
        if tier:
            tw = int(draw.textlength(tier, font=f_pill)) + 24
            draw.rounded_rectangle((px, py, px + tw, py + 30), radius=8, fill=accent)
            draw.text((px + 12, py + 4), tier, fill="#0f1923", font=f_pill)
            px += tw + 10
        if is_hit:
            wish_label = "心愿单命中"
            ww = int(draw.textlength(wish_label, font=f_pill)) + 24
            draw.rounded_rectangle((px, py, px + ww, py + 30), radius=8, fill="#ff4655")
            draw.text((px + 12, py + 4), wish_label, fill="#ffffff", font=f_pill)

        draw.text((tx, ry1 + 108), f"{cost} 点券", fill="#fbbf24", font=f_price)
        y = ry2 + row_gap

    # Footer stats & wishlist diary
    if extra_lines:
        fy1 = y - row_gap + bottom_gap
        fy2 = fy1 + footer_panel_h
        draw.rounded_rectangle((pad, fy1, width - pad, fy2), radius=14, fill="#162230", outline="#243447", width=2)
        ly = fy1 + 18
        max_line_w = width - 2 * pad - 44
        for line in extra_lines:
            draw.text((pad + 22, ly), _truncate(draw, line, f_body, max_line_w), fill="#cbd5e1", font=f_body)
            ly += 34
        foot_y = fy2 + 16
    else:
        foot_y = y + 6

    draw.text((pad, foot_y), "无畏契约国服每日商店 · 不含账号凭证，分享前请确认心愿单内容", fill="#64748b", font=f_foot)

    out = Path(output_path)
    canvas.convert("RGB").save(out, format="PNG", optimize=True)
    return out


def upload_latest_card(card_path, day):
    """Optionally commit state/latest_shop.png and return an immutable commit blob URL."""
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GH_TOKEN", "")
    if not repo or not token:
        return None
    url = f"https://api.github.com/repos/{repo}/contents/state/latest_shop.png"
    b64 = base64.b64encode(Path(card_path).read_bytes()).decode("ascii")
    for attempt in range(3):
        sha = None
        try:
            existing = send(url, "GET", token=token)
            sha = existing.get("sha")
        except GitHubError as exc:
            if exc.status != 404:
                raise
        payload = {"message": f"更新商店卡片长图 {day}", "content": b64}
        if sha:
            payload["sha"] = sha
        try:
            reply = send(url, "PUT", token=token, payload=payload)
            commit_sha = ((reply or {}).get("commit") or {}).get("sha")
            if commit_sha:
                return f"https://github.com/{repo}/blob/{commit_sha}/state/latest_shop.png"
            return None
        except GitHubError as exc:
            if exc.status not in (409, 422) or attempt == 2:
                raise
    return None
