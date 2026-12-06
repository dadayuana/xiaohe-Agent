# macOS 桌面壳

本目录是从源码运行的 Tauri 2 桌面壳，不需要单独启动浏览器，也不是独立的 `.dmg` 安装包。它使用项目根目录 `.venv` 中的 Python 依赖启动并管理一份本地运行时。

1. 安装 Apple Command Line Tools（`xcode-select --install`）、Rust stable 工具链和 Python 3.12。
2. 在仓库根目录创建 `.venv`，安装 `requirements.txt` 中的依赖：
   ```sh
   python3.12 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   ```
3. 运行 `sh desktop/launch.sh`。首次运行需下载 Rust 依赖并编译，之后可复用构建缓存。关闭应用会停止该窗口自己启动的运行时。

WebView 只允许导航到本次运行的本机地址和端口，不暴露 Tauri 命令或终端执行，不开启外部弹窗。每次窗口启动使用新的会话令牌。使用 macOS 的 GitHub Actions 作编译和边界测试；窗口视觉、独立安装、升级迁移、Apple 签名与公证需要在相应交付阶段单独验证。
