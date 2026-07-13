# CleanApp CLI

CleanApp 是一款面向 macOS 的安全、透明、规则驱动卸载工具。它扫描桌面应用与常见开发工具，在删除前展示将要停止的进程、调用的包管理器和清理的路径，并且只有在用户明确确认后才会执行。

## 一条命令运行（推荐）

已安装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 时，无需克隆仓库、创建虚拟环境或手动安装依赖：

```bash
uvx --from git+https://github.com/clawdbot502/clean-cli cleanapp doctor
```

将最后的 `doctor` 换成 `list`、`rules` 或其他子命令即可直接使用。例如，安全预演 Cursor 清理：

```bash
uvx --from git+https://github.com/clawdbot502/clean-cli cleanapp remove cursor --dry-run
```

`uvx` 会在隔离环境中运行 CleanApp，不会把它安装到全局 Python。没有安装 `uv` 时，请使用下方的手动安装流程。

## 能否克隆后直接使用？

可以，但运行环境必须满足以下条件：

| 条件 | 要求 |
| --- | --- |
| 操作系统 | macOS；Windows 和 Linux 不执行扫描或删除 |
| Python | 3.11 或更高版本 |
| 网络 | 首次安装 Python 依赖时需要 |
| 深度清理 | 内置规则支持 ChatGPT、Claude、Cursor、Discord、Docker、iTerm2、Notion、Postman、Slack、Visual Studio Code、Zoom |
| 包管理器 | Homebrew、npm、pnpm、pipx、uv、Cargo、Go 按本机实际安装情况自动检测 |
| 权限 | 普通用户可清理其有权访问的文件；部分系统级 Helper/Daemon 可能受 macOS 权限、ACL 或隐私控制限制 |

仓库包含运行源码、依赖声明、命令入口和全部内置 YAML 规则，不依赖作者电脑中的私有文件、密码或 API Key。这里的“完整流程”是指：扫描 → 选择 → 分析 → 预览 → 确认 → 停止相关进程 → 调用检测到的包管理器 → 清理规则覆盖的路径 → 检查残留 → 输出报告。它不承诺识别任意第三方应用未来新增的未知目录，也不会绕过 macOS 权限保护。

## 从 GitHub 安装

```bash
git clone https://github.com/clawdbot502/clean-cli.git
cd clean-cli
python3 --version                         # 必须是 3.11+
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e .
.venv/bin/cleanapp doctor
```

不要跳过 Python 版本检查和 pip 升级。若旧版 pip 报错 `setup.py or setup.cfg not found`，说明它尚不支持本项目基于 `pyproject.toml` 和 Hatchling 的 editable install；确认 Python 为 3.11+ 后，重新执行 pip 升级和安装命令。

开发者可安装测试依赖：

```bash
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m pytest
```

## 推荐使用流程

```bash
.venv/bin/cleanapp --version
.venv/bin/cleanapp rules
.venv/bin/cleanapp list
.venv/bin/cleanapp remove cursor --dry-run
.venv/bin/cleanapp remove cursor
```

也可以直接运行 `.venv/bin/cleanapp`，通过数字编号选择软件。真实删除前会展示预览并询问 `Confirm deletion? (Y/N)`；只有输入 `Y` 或 `y` 才会执行。建议任何软件第一次清理时都先使用 `--dry-run`。

## 支持的命令

- `cleanapp`：扫描、编号选择、预览并确认清理。
- `cleanapp scan` / `cleanapp list`：显示检测结果。
- `cleanapp remove NAME`：按名称、别名或包标识符清理单个软件。
- `cleanapp doctor`：检查 macOS、Python、日志目录、规则和可选包管理器。
- `cleanapp rules`：列出内置深度清理规则。
- `cleanapp --version`：显示版本。

## 安全与权限边界

- `--dry-run` 不停止进程、不调用包管理器、不删除文件。
- 系统关键目录、过宽目录、危险通配符和指向系统目录的符号链接会被拒绝。
- 预览会标记当前进程可能无权删除的路径。
- 单项失败不会中断后续清理；权限错误与残留会出现在最终报告和日志中。
- 不建议为了绕过提示而直接以 root 身份运行未经审查的清理。应先检查 dry-run 和具体残留，再为终端授予必要且最小的 macOS 权限。
- 对没有内置规则的软件，CleanApp 可以移除扫描到的 `.app`、包管理器包或工具二进制文件，但不会猜测未知的配置和缓存路径。

日志默认保存在 `~/Library/Logs/CleanApp/cleanapp.log`。完整设计、规则格式、构建方式和已知限制参见 [README.zh-CN.md](README.zh-CN.md)。

## 验证与发布质量

仓库 CI 在 macOS 上使用 Python 3.11、3.12、3.13 和 3.14 执行依赖检查、源码编译、测试、wheel 构建，以及从干净 wheel 安装后的 CLI 启动验证。

## License

[MIT](LICENSE)
