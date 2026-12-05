# 国服无畏契约每日商店

从模板生成自己的私有仓库后，每日任务会在北京时间 08:05 尝试查询、08:25 补跑，通过 GitHub Issue 提及仓库主人。到达时间取决于 GitHub 调度及个人通知设置。

仓库 Secret `SHOP_LOGIN` 保存扫码登录态。日常任务只读取凭证。仓库变量 `MODE` 可设为 `full` 或 `simple`；`WISHLIST` 用英文逗号分隔。图片与点券价格取自掌瓦。查询产生的脱敏样本作为私有 Actions artifact 保留 30 天，疑似夜市数据只作提示。

本工具使用非官方接口，可能失效或触发账号风控，使用者自行承担风险。

### 配置助手

下载构建后请参阅[首次打开配置助手（macOS / Windows 截图）](docs/first-launch.md)。

首次配置时授权 GitHub，然后用微信扫码确认。助手创建或复用当前账号下由本模板生成的私有仓库 `val-shop-personal`，加密写入 `SHOP_LOGIN` 和推送设置，再触发首次查询。GitHub 授权令牌仅在本次运行内存中使用。

GitHub Device Flow 已接入。构建读取仓库变量 `VALSHOP_CLIENT_ID`，并校验 Windows、macOS 产物内的公开 Client ID。使用者直接下载已配置的构建即可。源码运行使用 Python 3.11+、Tk、`pip install -r requirements-helper.txt` 和 `python -m valshop.helper_gui`，Client ID 可通过同名环境变量提供。

当前可验收微信扫码。指定 MIT 参考仓库确有掌瓦 QQ 扫码实现；它从原客户端的授权回调提取访问令牌。当前 ValShop 构建没有 QQ 登录入口，QQ 账号暂不参加本轮验收。[参考仓库 QQ 模块](https://github.com/luoye520ww/nonebot-plugin-varolant/blob/c090f4f8a778ecf9fbbc5083037e8807c9f311e8/nonebot_plugin_varolant/core/qq_login.py)

阶段 2 测试步骤与通过条件见[端到端验收](docs/e2e.md)。

### 去重与发布

每日 Issue 使用 `daily-shop` 标签。任务通过仓库 Issues 列表接口按标签和全部状态分页查询，并核对机器人作者和北京时间日期。手动关闭当天的通知后，补跑仍会识别它。升级旧版时，先给已有的机器人每日商店 Issue 补上该标签。

正式文档以本仓库为准。阶段 2 端到端验收期间模板保持私有。对外发布前须重新扫描当时的文件、完整 Git 历史和构建产物，核对凭证及测试数据，并由维护者确认公开。
