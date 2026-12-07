"""Optional SMTP delivery for a newly published shop issue."""
from email.headerregistry import Address
from email.errors import HeaderParseError
from email.message import EmailMessage
import html
import json
import os
from pathlib import Path
import smtplib
import ssl

from valshop.render import daily_group, picture, price, suspect


SMTP_KEYS = ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS", "MAIL_TO")


def smtp_settings(values):
    """Return a complete configuration, or None when SMTP is not configured."""
    if any(not values.get(key, "").strip() for key in SMTP_KEYS):
        return None
    config = {key: values[key].strip() for key in SMTP_KEYS}
    config["SMTP_PASS"] = values["SMTP_PASS"]
    if any(c.isspace() or c in "/@" for c in config["SMTP_HOST"]):
        raise ValueError("请填写 SMTP 服务器主机名")
    port = config["SMTP_PORT"]
    if not (port.isascii() and port.isdigit() and len(port) <= 5 and 1 <= int(port) <= 65535):
        raise ValueError("SMTP 端口须为 1 至 65535 的整数")
    for key in ("SMTP_USER", "MAIL_TO"):
        try:
            address = Address(addr_spec=config[key])
            if not address.username or not address.domain:
                raise ValueError()
        except (ValueError, IndexError, HeaderParseError) as exc:
            raise ValueError("发件邮箱和收件邮箱须各填写一个完整地址") from exc
    return config


def shop_message(sample, title, mode, sender, recipient, *, images=None, diary=(),
                 tiers=None, luck=(), card_bytes=None):
    if mode not in ("simple", "full"):
        raise ValueError("未知邮件模式")
    tier_list = list(tiers) if tiers is not None else []
    show_tiers = any(tier_list)
    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = title
    lines = [title, ""]
    rows = []
    for index, item in enumerate(daily_group(sample)["list"]):
        name = item["goods_name"]
        cost = price(item["rmb_price"])
        if not name or cost is None:
            raise ValueError("缺少商品名称或价格")
        tier = tier_list[index] if index < len(tier_list) and tier_list[index] else ""
        suffix = f"（{tier}）" if tier else ""
        lines.append(f"{name}{suffix}：{cost} 点券")
        if mode == "full":
            url = images[index] if images is not None else picture(item.get("goods_pic"))
            image = f'<img src="{html.escape(url, quote=True)}" width="120" alt="">' if url else ""
            if show_tiers:
                rows.append(
                    f"<tr><td>{image}</td><td>{html.escape(name)}</td>"
                    f"<td>{html.escape(tier or '-')}</td><td>{cost} 点券</td></tr>"
                )
            else:
                rows.append(f"<tr><td>{image}</td><td>{html.escape(name)}</td><td>{cost} 点券</td></tr>")
    notice = "检测到疑似夜市数据，已保存样本" if suspect(sample) else ""
    if notice:
        lines.extend(["", notice])
    if luck:
        lines.extend(["", *luck])
    if diary:
        lines.extend(["", *diary])
    message.set_content("\n".join(lines))
    if mode == "full":
        header_cols = "<th>图片</th><th>皮肤</th><th>品质</th><th>价格</th>" if show_tiers else "<th>图片</th><th>皮肤</th><th>价格</th>"
        card_html = (
            '<p><img src="cid:shop-card" style="max-width:100%;height:auto;border-radius:10px;" alt="今日商店卡片"></p>'
            if card_bytes else ""
        )
        body = (f"<h2>{html.escape(title)}</h2>{card_html}"
                f"<table><thead><tr>{header_cols}</tr></thead><tbody>" + "".join(rows) + "</tbody></table>")
        if notice:
            body += f"<p>{notice}</p>"
        if luck:
            body += "<p>" + "<br>".join(html.escape(line) for line in luck) + "</p>"
        if diary:
            body += "<p>" + "<br>".join(html.escape(line) for line in diary) + "</p>"
        message.add_alternative(body, subtype="html")
        if card_bytes:
            html_part = message.get_body(preferencelist=("html",))
            html_part.add_related(card_bytes, maintype="image", subtype="png",
                                  cid="<shop-card>", filename="shop-card.png", disposition="inline")
    return message


def deliver(directory, values):
    try:
        config = smtp_settings(values)
        if config is None:
            return
        issue = json.loads((directory / "issue.json").read_text(encoding="utf8"))
        sample = json.loads((directory / "shop.json").read_text(encoding="utf8"))
        card_file = directory / "shop-card.png"
        card_bytes = card_file.read_bytes() if card_file.is_file() else None
        message = shop_message(sample, issue["title"], values.get("MODE") or "full",
                               config["SMTP_USER"], config["MAIL_TO"],
                               images=issue.get("images"), diary=issue.get("diary", []),
                               tiers=issue.get("tiers"), luck=issue.get("luck", []),
                               card_bytes=card_bytes)
        host, port = config["SMTP_HOST"], int(config["SMTP_PORT"])
        context = ssl.create_default_context()
        if port == 465:
            connection = smtplib.SMTP_SSL(host, port, timeout=20, context=context)
        else:
            connection = smtplib.SMTP(host, port, timeout=20)
        with connection as client:
            if port != 465:
                client.starttls(context=context)
            client.login(config["SMTP_USER"], config["SMTP_PASS"])
            client.send_message(message)
        print("SMTP 邮件已提交")
    except Exception:
        # SMTP replies may echo credentials. Never include exceptions or debug transcripts.
        print("::warning::SMTP 邮件未确认送达，请核对邮箱设置。GitHub Issue 已创建。")


if __name__ == "__main__":
    deliver(Path(os.environ["RUNNER_TEMP"]) / "valshop-daily", os.environ)
