# 国服无畏契约每日商店

从模板生成自己的私有仓库后，每日任务会在北京时间 08:05 尝试查询、08:25 补跑，通过 GitHub Issue 提及仓库主人。到达时间取决于 GitHub 调度及个人通知设置。

仓库 Secret `SHOP_LOGIN` 保存扫码登录态。日常任务只读取凭证。仓库变量 `MODE` 可设为 `full` 或 `simple`；`WISHLIST` 用英文逗号分隔。名称与点券价格取自掌瓦。图文 Issue 优先按 UUID 或唯一中文全名匹配 Valorant-API 的全球 CDN 图片，以便 GitHub 图片代理加载；目录不可用或未匹配时回退到掌瓦原图。纯文本模式无需请求图片目录。查询产生的脱敏样本作为私有 Actions artifact 保留 30 天，疑似夜市数据只作提示。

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

每日 Issue 使用 `daily-shop` 标签。任务通过仓库 Issues 列表接口按标签和全部状态分页查询，并核对机器人作者和北京时间日期。手动关闭当天的通知后，补跑仍会识别它。升级旧版时，先给已有的机器人每日商店 Issue 补上该标签。

正式文档以本仓库为准。阶段 2 端到端验收期间模板保持私有。对外发布前须重新扫描当时的文件、完整 Git 历史和构建产物，核对凭证及测试数据，并由维护者确认公开。
