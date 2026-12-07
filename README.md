# 国服无畏契约每日商店

从模板生成自己的私有仓库后，可以用 cron-job.org 在北京时间 08:05 触发每日任务。GitHub Actions 在北京时间 09:17 保留一次兜底调度，同一期商店只发布一次每日 Issue。[准点触发设置教程](docs/punctual-cron.md)

仓库 Secret `SHOP_LOGIN` 保存扫码登录态。仓库变量 `MODE` 可设为 `full` 或 `simple`。名称与点券价格取自掌瓦。图文 Issue 和 HTML 邮件共用每张皮肤已选定的图片 URL，优先按 UUID 或唯一中文全名匹配全球 CDN，未匹配时使用掌瓦原图。纯文本模式跳过图片目录。脱敏样本作为私有 Actions artifact 保留 30 天。

### 心愿单和蹲皮日记

在助手或仓库变量 `WISHLIST` 填写具体枪皮名，例如 `侦察力量 幻影,离子 狂徒`。中英文逗号均可。匹配时忽略所有空白和大小写，按完整名称判断。「离子狂徒」可命中「离子 狂徒」，「离子 战神」属于另一项。

勾选「仅在刷到心愿单皮肤时推送（免打扰）」会把 `WISHLIST_ONLY` 设为 `true`，默认值为 `false`。启用后，未命中日只记录进度。命中时发布 Issue、清理仍开放的历史每日 Issue，并按配置发送 SMTP。登录过期照常通过 Issue 提醒，疑似夜市照常发布当日通知。心愿单为空时恢复每日推送。

每日 Issue 和 SMTP 邮件末尾的「蹲皮日记」按商店日期更新。每个成功查询且未命中的商店日期计一次，命中时显示本轮起始日至当天的天数，并将未命中天数归零。下一次查询开始新一轮。个人仓库的 `state/wishlist_tracker.json` 只保存规范化的枪皮名、日期和计数。心愿单为空时跳过统计和日记；调整非空名单时，仅保留当前项目。

本工具使用非官方接口，可能失效或触发账号风控，使用者自行承担风险。

### 配置助手

下载构建后请参阅[首次打开配置助手（macOS / Windows 截图）](docs/first-launch.md)。

首次配置时授权 GitHub，然后用微信扫码确认。助手创建或复用当前账号下由本模板生成的私有仓库 `val-shop-personal`，加密写入 `SHOP_LOGIN` 和推送设置，再触发首次查询。GitHub 授权令牌仅在本次运行内存中使用。

GitHub Device Flow 已接入。构建读取仓库变量 `VALSHOP_CLIENT_ID`，并校验 Windows、macOS 产物内的公开 Client ID。使用者直接下载已配置的构建即可。源码运行使用 Python 3.11+、Tk、`pip install -r requirements-helper.txt` 和 `python -m valshop.helper_gui`，Client ID 可通过同名环境变量提供。

当前可验收微信扫码。指定 MIT 参考仓库确有掌瓦 QQ 扫码实现；它从原客户端的授权回调提取访问令牌。当前 ValShop 构建没有 QQ 登录入口，QQ 账号暂不参加本轮验收。[参考仓库 QQ 模块](https://github.com/luoye520ww/nonebot-plugin-varolant/blob/c090f4f8a778ecf9fbbc5083037e8807c9f311e8/nonebot_plugin_varolant/core/qq_login.py)

阶段 2 测试步骤与通过条件见[端到端验收](docs/e2e.md)。

### 可选 SMTP 邮件

默认使用 GitHub Issue。需要额外的邮件时，展开助手的「填写或更新可选 SMTP 设置」，填入 SMTP 主机、端口、发件邮箱、密码或邮箱授权码，以及收件邮箱。助手将五项分别加密写入个人私有仓库的 Actions Secrets。重新配置时保持折叠，会保留仓库原有的邮件设置。

也可以在仓库中设置 `SMTP_HOST`、`SMTP_PORT`、`SMTP_USER`、`SMTP_PASS` 和 `MAIL_TO`。五项齐全时，新建每日 Issue 后才发邮件；删除其中一项即可停用。465 端口使用隐式 TLS，其他端口要求服务器支持 STARTTLS。发件邮箱同时作为 SMTP 登录名。

`simple` 发送纯文本名称和点券价格；`full` 发送含图片的 HTML 邮件，并附纯文本版本。发送失败会在 Actions 中留下不含密码的警告，已创建的 Issue 会保留。当天补跑识别到已有 Issue 时会跳过邮件。

### 去重与发布

每日 Issue 使用 `daily-shop` 标签。任务通过仓库 Issues 列表接口按标签和全部状态分页查询，并核对机器人作者和商店日期。商店日期以北京时间 08:00 为界，等同于 UTC 日期。北京时间 00:00–07:59 的手动查询仍归上一期商店。手动关闭当期的通知后，补跑仍会识别它。升级旧版时，先给已有的机器人每日商店 Issue 补上该标签。

正式文档以本仓库为准。阶段 2 端到端验收期间模板保持私有。对外发布前须重新扫描当时的文件、完整 Git 历史和构建产物，核对凭证及测试数据，并由维护者确认公开。
