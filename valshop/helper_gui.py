"""Desktop setup assistant. Run with python -m valshop.helper_gui."""
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk
import webbrowser

import valshop
from valshop.github_api import Setup, authorize
from valshop.mail import smtp_settings
from valshop.zhangwa import local_login


def client_id():
    value = os.environ.get("VALSHOP_CLIENT_ID", "").strip()
    # PyInstaller places the entry script at the bundle root, and data in valshop/.
    config = Path(valshop.__file__).with_name("client_id.txt")
    return value or (config.read_text(encoding="ascii").strip() if config.is_file() else "")


def main():
    root = tk.Tk()
    root.title("无畏契约商店 · 配置助手")
    panel = ttk.Frame(root, padding=18)
    panel.pack(fill="both", expand=True)
    provider = tk.StringVar(value="wechat")
    mode = tk.StringVar(value="full")
    wishlist = tk.StringVar()
    wishlist_only = tk.BooleanVar(value=False)
    status = tk.StringVar(value="请先授权 GitHub，再选择微信或 QQ 扫码。")
    code = tk.StringVar()
    stop = threading.Event()
    events = queue.Queue()
    session = {}

    ttk.Label(panel, text="登录方式").grid(row=0, column=0, sticky="w")
    provider_row = ttk.Frame(panel)
    provider_row.grid(row=0, column=1, sticky="w")
    ttk.Radiobutton(provider_row, text="微信", value="wechat", variable=provider).pack(side="left", padx=(0, 12))
    ttk.Radiobutton(provider_row, text="QQ", value="qq", variable=provider).pack(side="left")

    ttk.Label(panel, text="推送模式").grid(row=1, column=0, sticky="w")
    ttk.Combobox(panel, values=("full", "simple"), textvariable=mode, state="readonly").grid(row=1, column=1)
    ttk.Label(panel, text="心愿单（中英文逗号均可）").grid(row=2, column=0, sticky="w")
    ttk.Entry(panel, textvariable=wishlist, width=38).grid(row=2, column=1)
    ttk.Label(panel, text="例如：侦察力量 幻影,离子 狂徒").grid(row=3, column=1, sticky="w")
    ttk.Checkbutton(panel, text="仅在刷到心愿单皮肤时推送（免打扰）",
                    variable=wishlist_only).grid(row=4, columnspan=2, sticky="w")
    smtp_enabled = tk.BooleanVar(value=False)
    smtp_panel = ttk.Frame(panel)
    smtp_panel.grid(row=6, columnspan=2, sticky="ew")
    smtp_panel.grid_remove()
    smtp_inputs = {}
    for row, (key, label) in enumerate((
            ("SMTP_HOST", "SMTP 服务器"), ("SMTP_PORT", "SMTP 端口"),
            ("SMTP_USER", "发件邮箱"), ("SMTP_PASS", "密码或邮箱授权码"), ("MAIL_TO", "收件邮箱"))):
        ttk.Label(smtp_panel, text=label).grid(row=row, column=0, sticky="w")
        field = ttk.Entry(smtp_panel, width=38, show="*" if key == "SMTP_PASS" else "")
        field.grid(row=row, column=1)
        smtp_inputs[key] = field
    ttk.Checkbutton(panel, text="填写或更新可选 SMTP 设置", variable=smtp_enabled,
                    command=lambda: smtp_panel.grid() if smtp_enabled.get() else smtp_panel.grid_remove()
                    ).grid(row=5, columnspan=2, sticky="w")

    def background(action, event):
        def run():
            try:
                events.put((event, action()))
            except Exception as exc:
                events.put(("error", str(exc) if isinstance(exc, RuntimeError) else
                            f"请求未完成（{type(exc).__name__}），请检查网络和仓库权限后重试。"))
        threading.Thread(target=run, daemon=True).start()

    def start():
        ident = client_id()
        if not ident:
            status.set("本构建尚未配置 OAuth App 的 Client ID。")
            return
        start_button.state(["disabled"])
        status.set("正在申请 GitHub 设备码…")
        background(lambda: authorize(ident, lambda c: events.put(("code", c)), stop), "authorized")

    def scan():
        smtp = None
        if smtp_enabled.get():
            try:
                smtp = smtp_settings({k: field.get() for k, field in smtp_inputs.items()})
                if smtp is None:
                    raise ValueError("请填全五项 SMTP 设置，或取消勾选后继续。")
            except ValueError as exc:
                status.set(str(exc))
                return
        scan_button.state(["disabled"])
        try:
            account = local_login(root, provider=provider.get())
        except Exception as exc:
            status.set(str(exc) if isinstance(exc, RuntimeError) else "扫码登录未完成。")
            scan_button.state(["!disabled"])
            return
        mode_value, wishes, quiet = mode.get(), wishlist.get(), wishlist_only.get()
        status.set("正在验证商店、配置个人私有仓库并触发首次查询…")
        smtp_inputs["SMTP_PASS"].delete(0, tk.END)
        background(lambda: session["setup"].configure(account, mode_value, wishes, smtp, wishlist_only=quiet), "done")

    start_button = ttk.Button(panel, text="授权 GitHub", command=start)
    start_button.grid(row=7, column=0, pady=10)
    scan_button = ttk.Button(panel, text="扫码并配置", command=scan, state="disabled")
    scan_button.grid(row=7, column=1)
    ttk.Label(panel, textvariable=status, wraplength=420).grid(row=8, columnspan=2, sticky="w")
    ttk.Entry(panel, textvariable=code, state="readonly").grid(row=9, column=0, sticky="w")
    link = ttk.Button(panel, text="打开 GitHub 授权页",
                      command=lambda: webbrowser.open("https://github.com/login/device"))
    link.grid(row=9, column=1, pady=8)

    punctual = ttk.Frame(panel)
    copy_button = ttk.Button(punctual, text="一键复制准点触发 URL")
    copy_button.grid(row=0, column=0, sticky="w")
    ttk.Label(punctual, text="将 URL 粘贴到 cron-job.org 的任务设置，安排每天 08:05 触发。",
              wraplength=240).grid(row=0, column=1, padx=(8, 0), sticky="w")

    def copy_dispatch_url(url):
        root.clipboard_clear()
        root.clipboard_append(url)
        status.set("已复制准点触发 URL。")

    def update():
        while not events.empty():
            kind, value = events.get()
            if kind == "code":
                code.set(value)
                status.set("请在 GitHub 授权页输入下方设备码。")
                webbrowser.open("https://github.com/login/device")
            elif kind == "authorized":
                session["setup"] = Setup(value)
                code.set("")
                link.state(["disabled"])
                status.set("GitHub 授权成功。请选择微信或 QQ，然后点击「扫码并配置」。")
                scan_button.state(["!disabled"])
            elif kind == "done":
                actions_url, dispatch_url = value
                session.clear()
                status.set("配置完成。已触发首次查询，可打开 Actions 查看运行结果。")
                link.configure(text="查看首次查询", command=lambda url=actions_url: webbrowser.open(url))
                link.state(["!disabled"])
                copy_button.configure(command=lambda url=dispatch_url: copy_dispatch_url(url))
                punctual.grid(row=10, columnspan=2, pady=(4, 0), sticky="w")
            elif kind == "error":
                code.set("")
                status.set(value)
                session.clear()
                link.state(["!disabled"])
                start_button.state(["!disabled"])
        root.after(150, update)

    root.after(0, update)
    try:
        root.mainloop()
    finally:
        stop.set()
        session.clear()


if __name__ == "__main__":
    main()
