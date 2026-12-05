# 国服无畏契约每日商店

从模板生成自己的私有仓库后，每日任务会在北京时间 08:05 尝试查询、08:25 补跑，通过 GitHub Issue 提及仓库主人。到达时间取决于 GitHub 调度及个人通知设置。

仓库 Secret `SHOP_LOGIN` 保存扫码登录态。日常任务只读取凭证。仓库变量 `MODE` 可设为 `full` 或 `simple`；`WISHLIST` 用英文逗号分隔。图片与点券价格取自掌瓦。查询产生的脱敏样本作为私有 Actions artifact 保留 30 天，疑似夜市数据只作提示。

本工具使用非官方接口，可能失效或触发账号风控，使用者自行承担风险。

### 配置助手

首次配置时授权 GitHub，然后用微信扫码确认。助手创建或复用当前账号下由本模板生成的私有仓库 `val-shop-personal`，加密写入 `SHOP_LOGIN` 和推送设置，再触发首次查询。GitHub 授权令牌仅在本次运行内存中使用。

维护者在 GitHub OAuth Apps 注册项目应用并启用 Device Flow，将公开的 Client ID 写入模板仓库变量 `VALSHOP_CLIENT_ID`，再手动运行「构建配置助手」。Windows 与 macOS 产物在该次运行的 Artifacts 中。缺少 Client ID 的开发构建只能检查界面与打包。源码运行使用 Python 3.11+、Tk、`pip install -r requirements-helper.txt` 和 `python -m valshop.helper_gui`，Client ID 可通过同名环境变量提供。
