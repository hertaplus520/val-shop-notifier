# 国服无畏契约每日商店

从模板生成自己的私有仓库后，可以用 cron-job.org 在北京时间 08:05 触发每日任务。GitHub Actions 在北京时间 09:17 保留一次兜底调度，同一期商店只发布一次每日 Issue。[准点触发设置教程](docs/punctual-cron.md)

仓库 Secret `SHOP_LOGIN` 保存扫码登录态，Secret `SHOP_STATE_KEY` 保存 32 字节对称密钥。扫码登记含 `ct` 票据时，每日任务会在每个商店日自动调用掌瓦续期接口轮换 `ct`/`wt`，用新票据查店验活后再以 PyNaCl `SecretBox` 加密写回个人私有仓库的 `state/credential.enc`；续期未完成时自动回退验证原票据，原票据也失效时发一次 `login-expired` Issue 提醒重新扫码，并在后续查店恢复后自动关闭历史过期提醒。未配置 `SHOP_STATE_KEY` 的旧仓库仍按原模式兼容运行。

仓库变量 `MODE` 可设为 `full` 或 `simple`。名称与点券价格取自掌瓦。图文 Issue 和 HTML 邮件共用每张皮肤已选定的图片 URL，优先按 UUID 或唯一中文全名匹配全球 CDN，未匹配时使用掌瓦原图。纯文本模式跳过图片与长图渲染。脱敏样本作为私有 Actions artifact 保留 30 天。

### 皮肤品质、卡片长图与欧气统计

- **皮肤品质**：优先按 `valorant-api.com` 官方品质（精选 / 豪华 / 尊享 / 传奇 / 终极）显示，目录不可用时按掌瓦 `quality` 字段回退。
- **卡片长图**（`full` 模式）：每日自动合成一张暗黑瓦风商店长图（含 4 把枪皮、品质色条、心愿单标记、欧气统计与蹲皮日记，不含账号凭证，分享前请确认心愿单内容），默认保存为当次运行的私有 Actions artifact（保留 30 天，Issue 提供当次运行直达链接，避免长期推送导致 Git 体积膨胀）；若需把图片固定提交到私有仓库，可将仓库变量 `SAVE_CARD_TO_REPO` 设为 `true`（返回当次提交的不可变链接）。配置了可选 SMTP 时，长图直接以 CID 内嵌形式显示在邮件正文。
- **欧气统计**：个人仓库的 `state/luck_stats.json` 按自然商店日滚动记录最近 30 天（`[当天-29天, 当天]`）的价格与品质（不含账号信息），自动计算今日评级（欧皇附体 / 小欧一把 / 平平无奇 / 非酋保底）和 30 天窗口内的均价、尊享及以上占比。统计读写异常会自动降级，不阻断每日推送。

### 心愿单和蹲皮日记

在助手或仓库变量 `WISHLIST` 填写具体枪皮名，例如 `侦察力量 幻影,离子 狂徒`。中英文逗号均可。匹配时忽略所有空白和大小写，按完整名称判断。「离子狂徒」可命中「离子 狂徒」，「离子 战神」属于另一项。

勾选「仅在刷到心愿单皮肤时推送（免打扰）」会把 `WISHLIST_ONLY` 设为 `true`，默认值为 `false`。启用后，未命中日只记录蹲皮进度与欧气统计。命中时发布 Issue、清理仍开放的历史每日 Issue，并按配置发送 SMTP。登录过期照常通过 Issue 提醒，疑似夜市照常发布当日通知。心愿单为空时恢复每日推送。

每日 Issue 和 SMTP 邮件末尾的「蹲皮日记」按商店日期更新。每个成功查询且未命中的商店日期计一次，命中时显示本轮起始日至当天的天数，并将未命中天数归零。下一次查询开始新一轮。个人仓库的 `state/wishlist_tracker.json` 只保存规范化的枪皮名、日期和计数。心愿单为空时跳过统计和日记；调整非空名单时，仅保留当前项目。

本工具使用非官方接口，可能失效或触发账号风控，使用者自行承担风险。

### 配置助手

下载最新构建请前往 [Releases](https://github.com/hertaplus520/val-shop-notifier/releases/latest)，首次打开请参阅[首次打开配置助手（macOS / Windows 截图）](docs/first-launch.md)。

首次配置时授权 GitHub，再选择 **微信** 或 **QQ** 扫码确认。助手创建或复用当前账号下由本模板生成的私有仓库 `val-shop-personal`，加密写入 `SHOP_LOGIN` 和推送设置，再触发首次查询。GitHub 授权令牌仅在本次运行内存中使用。

GitHub Device Flow 已接入。构建读取仓库变量 `VALSHOP_CLIENT_ID`，并校验 Windows、macOS 产物内的公开 Client ID 及加密依赖 `_cffi_backend`。使用者直接下载已配置的构建即可。源码运行使用 Python 3.11+、Tk、`pip install -r requirements-helper.txt` 和 `python -m valshop.helper_gui`，Client ID 可通过同名环境变量提供。

### 可选 SMTP 邮件

默认使用 GitHub Issue。需要额外的邮件时，展开助手的「填写或更新可选 SMTP 设置」，填入 SMTP 主机、端口、发件邮箱、密码或邮箱授权码，以及收件邮箱。助手将五项分别加密写入个人私有仓库的 Actions Secrets。重新配置时保持折叠，会保留仓库原有的邮件设置。

也可以在仓库中设置 `SMTP_HOST`、`SMTP_PORT`、`SMTP_USER`、`SMTP_PASS` 和 `MAIL_TO`。五项齐全时，新建每日 Issue 后才发邮件；删除其中一项即可停用。465 端口使用隐式 TLS，其他端口要求服务器支持 STARTTLS。发件邮箱同时作为 SMTP 登录名。

`simple` 发送纯文本名称、品质和点券价格；`full` 发送含内嵌卡片长图与表格图片的 HTML 邮件，并附纯文本版本。发送失败会在 Actions 中留下不含密码的警告，已创建的 Issue 会保留。当天补跑识别到已有 Issue 时会跳过邮件。

### 去重、发布与旧库升级

每日 Issue 使用 `daily-shop` 标签。任务通过仓库 Issues 列表接口按标签和全部状态分页查询，并核对机器人作者和商店日期。商店日期以北京时间 08:00 为界，等同于 UTC 日期。北京时间 00:00–07:59 的手动查询仍归上一期商店。手动关闭当期的通知后，补跑仍会识别它。

**已有旧版私有仓库（`val-shop-personal`）如何升级**：重跑新版配置助手只会更新 `SHOP_LOGIN`、变量并触发原有工作流，不会覆盖仓库内代码。要获取新版长图与欧气统计，请将本模板仓库的 `valshop/` 与 `.github/workflows/daily.yml` 同步覆盖到你自己的 `val-shop-personal`（保留 `state/` 目录、Secrets 和 Variables 不动）。若在同一私库更换为另一个游戏账号，建议清空 `state/` 目录以避免历史统计合并；若旧号当天已发过 Issue，日期去重仍生效，新号将从下一商店日开始推送。
