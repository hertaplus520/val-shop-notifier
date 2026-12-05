# 首次打开配置助手

测试者请从维护者指定的本仓库 Actions 构建页下载对应系统的 artifact，解压后核对应用名。以下为系统提示的示例截图，图中的示例应用名与 ValShop 不同。

发布前由维护者分别在 macOS 和 Windows 上启动待发布的 ValShop 构建，用实际显示 ValShop 应用名的系统截图替换下方示例。

## macOS

1. 解压 `ValShop-macOS.zip`，在访达中双击 `ValShop.app`。如果提示无法验证开发者或无法检查恶意软件，点「完成」关闭提示。
2. 打开苹果菜单 →「系统设置」→「隐私与安全性」。在「安全性」区域找到刚刚被阻止的 **ValShop**，点「仍要打开」（Open Anyway）。
3. 在再次出现的确认框中点「打开」，按系统要求验证身份。以后可以直接从访达双击启动。

![macOS 首次启动未公证应用时的系统提示](https://cdsassets.apple.com/live/7WUAS350/images/macos/sequoia/macos-sequoia-app-not-opened-could-not-verify-free-from-malware.png)

![macOS 隐私与安全性中的 Open Anyway 按钮](https://cdsassets.apple.com/live/7WUAS350/images/macos/sequoia/macos-sequoia-system-settings-privacy-and-security-open-app-anyway.png)

截图来自 Apple 支持，以 macOS Sequoia 为例。如果系统明确报告应用已损坏或包含恶意软件，请停止并向维护者核对构建。[Apple 官方说明](https://support.apple.com/en-gb/102445)

## Windows

1. 解压 Windows artifact，双击 `ValShop-Windows.exe`。如果出现「Windows 已保护你的电脑」，点「更多信息」（More info）。
2. 展开后核对应用名 **ValShop-Windows.exe** 和下载来源，再点「仍要运行」（Run anyway）。如果受组织策略管理且没有这个按钮，请联系设备管理员。

![SmartScreen 初始提示中的 More info](https://noteanchor.app/assets/smartscreen/smartscreen-1-more-info.jpg)

![展开 SmartScreen 后的 Run anyway](https://noteanchor.app/assets/smartscreen/smartscreen-3-run-anyway.jpg)

Windows 截图引用 NoteAnchor 的英文系统对话框，用来定位两个按钮。[原图与说明](https://noteanchor.app/smartscreen)
