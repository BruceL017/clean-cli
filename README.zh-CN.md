# CleanApp CLI

CleanApp 是一款运行于 macOS 终端的交互式软件卸载工具。它可以扫描桌面应用和常见开发工具，识别软件的安装来源与运行状态，在删除前捕获应用、包和可执行文件身份并展示完整预览，再清理应用本体和与目标身份精确关联的残留。

CleanApp 的重点不是“尽可能快地删除”，而是让卸载过程安全、透明、可确认、可扩展。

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

## 主要功能

- 扫描 `/Applications` 和 `~/Applications` 中的 macOS 应用。
- 扫描 Homebrew formula 与 cask。
- 扫描 npm、pnpm 全局包。
- 扫描 pipx、uv tool、Cargo 和 Go 安装的软件。
- 聚合多个安装来源，并对同一软件进行去重。
- 识别相关进程是否正在运行。
- 使用数字编号进行交互选择。
- 删除前显示软件名称、安装来源、运行状态、文件数、目录数和预计释放空间。
- 默认展示前 10 个待删除路径，可输入 `all` 查看完整列表。
- 主要卸载只有在明确输入 `Y` 或 `y` 后才会执行。
- 支持 `--dry-run`，完成分析和一次当前状态残留扫描，但不修改系统，也不声称完成了移除后的验证。
- 按安装来源调用 Homebrew、npm、pnpm、pipx、uv 或 Cargo 卸载命令。
- 清理应用、配置、缓存、日志、LaunchAgent、LaunchDaemon 和 Helper Tool。
- 单项删除失败不会中断后续步骤，失败原因会出现在报告和日志中。
- 主要卸载后执行受限的残留扫描，将结果分为“可确认删除”“仅供复核”和“无法验证”。
- 只有在第二次输入 `y/Y` 后才删除“可确认删除”项；人工复核项不会随之删除。
- 无论第二次是否确认，都重新扫描并分别报告残留路径、无法访问的位置、进程和失败。
- 通过 YAML 规则扩展软件支持。

## 环境要求

- macOS
- Python 3.11 或更高版本
- 可选的包管理工具：Homebrew、npm、pnpm、pipx、uv、Cargo、Go

没有安装某个包管理器时，对应 Provider 会被自动跳过，不会影响其他来源的扫描。

CleanApp 的完整流程仅在 macOS 上执行。Windows 或 Linux 用户可以阅读源码、运行与平台无关的测试或查看规则，但 `scan`、`list`、交互模式和 `remove` 会明确拒绝运行，避免产生跨平台误操作。

## 安装

从 GitHub 克隆项目并创建虚拟环境：

```bash
git clone https://github.com/clawdbot502/clean-cli.git
cd clean-cli
python3 --version
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e '.[dev]'
```

`python3 --version` 必须显示 3.11 或更高版本。首次安装需要联网下载项目声明的公开 Python 依赖，不需要任何私有文件、密码或 API Key。

确认 CLI 可以运行：

```bash
.venv/bin/cleanapp --help
.venv/bin/cleanapp --version
.venv/bin/cleanapp doctor
```

如果只需要运行程序、不需要执行测试，也可以安装基础依赖：

```bash
.venv/bin/python -m pip install -e .
```

不要跳过 Python 版本检查和 pip 升级。若旧版 pip 报错 `setup.py or setup.cfg not found`，说明它尚不支持本项目基于 `pyproject.toml` 和 Hatchling 的 editable install；确认 Python 为 3.11+ 后，重新执行：

```bash
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e .
```

## 快速开始

### 查看本机软件

```bash
.venv/bin/cleanapp list
```

也可以使用含义相同的 `scan` 命令：

```bash
.venv/bin/cleanapp scan
```

输出示例：

```text
┏━━━━┳━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━┓
┃  # ┃ Software           ┃ Source                     ┃ Running ┃
┡━━━━╇━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━┩
│  1 │ ChatGPT            │ Application                │ Yes     │
│  2 │ iTerm2             │ Application, Homebrew cask │ No      │
│  3 │ Visual Studio Code │ Application                │ Yes     │
└────┴────────────────────┴────────────────────────────┴─────────┘
```

### 交互模式

直接运行 `cleanapp`：

```bash
.venv/bin/cleanapp
```

程序会依次执行：

1. 扫描所有可用来源。
2. 展示带数字编号的软件列表。
3. 要求输入软件编号。
4. 在删除前捕获目标身份，并分析应用、配置、缓存、日志和相关进程。
5. 展示主要卸载预览并要求确认。
6. 执行主要卸载，再展示残留扫描 #2 的分类结果和可选的第二次确认。
7. 执行新的验证扫描 #3 并输出报告。

### 安全预演

建议第一次操作任何软件时先使用 dry-run：

```bash
.venv/bin/cleanapp remove chatgpt --dry-run
```

dry-run 会执行真实的扫描和分析，但不会：

- 停止任何进程；
- 调用包管理器卸载命令；
- 删除文件或目录；
- 修改系统状态。

它还会执行一次当前状态残留扫描，排除已在主要卸载计划中的重复路径，并展示目前可检测到的额外候选项。因为 dry-run 没有执行主要卸载或任何删除，所以不会执行移除后的验证扫描 #3，也不能据此宣称卸载后已无残留。

### 实际卸载

检查 dry-run 结果无误后，可以执行：

```bash
.venv/bin/cleanapp remove chatgpt
```

程序会展示预览并询问：

```text
Confirm deletion? (Y/N)
```

只有输入 `Y` 或 `y` 才会继续主要卸载。输入其他内容或直接按回车都会取消操作，不会执行残留扫描。

主要卸载尝试完成后，程序会展示残留扫描 #2。只有存在“可确认删除”项时，才会询问 `Delete ... confirmed residual paths? (y/N)`；第二次输入 `y` 或 `Y` 只删除该组，其他输入会保留全部残留。无论第二次是否确认、是否存在可确认候选项或局部删除是否失败，程序都会执行新的扫描 #3 并输出验证结果。

## 命令说明

### `cleanapp`

启动完整的交互式扫描、选择、预览和卸载流程。

```bash
.venv/bin/cleanapp
.venv/bin/cleanapp --dry-run
```

### `cleanapp scan`

扫描所有可用来源并显示结果，不执行删除。

```bash
.venv/bin/cleanapp scan
```

### `cleanapp list`

`scan` 的别名，用于显示已检测的软件。

```bash
.venv/bin/cleanapp list
```

### `cleanapp remove NAME`

按软件名称、别名或包标识符分析并卸载单个软件。

```bash
.venv/bin/cleanapp remove cursor --dry-run
.venv/bin/cleanapp remove cursor
```

### `cleanapp rules`

显示当前内置的清理规则。

```bash
.venv/bin/cleanapp rules
```

### `cleanapp doctor`

检查运行平台、规则数量以及各包管理器是否可用。

```bash
.venv/bin/cleanapp doctor
```

### 全局选项

```text
--help       显示帮助
--version    显示版本
--dry-run    仅预览，不做任何修改
```

## 删除流程

实际卸载会按照以下顺序进行：

1. 在删除前捕获应用、包和可执行文件身份。
2. 展示并确认主要卸载计划。
3. 停止相关进程、调用已检测到的包管理器并删除主要路径。
4. 扫描受支持位置中的残留并分为“可确认删除”“仅供复核”“无法验证”。
5. 仅在第二次输入 `y/Y` 后删除“可确认删除”项。
6. 无论第二次是否确认，都执行一次新的验证扫描。
7. 分别报告确认残留、人工复核项、无法访问的位置、原计划残留路径、进程和失败。

每一步都单独进行错误处理。某个文件没有权限或某个卸载命令失败时，程序会记录原因并继续处理后续项目。

### “完整清理”的准确边界

仓库包含扫描器、分析器、删除器、命令入口、依赖声明和全部内置规则。Applications、Homebrew formula/cask、npm、pnpm、pipx、uv tool、Cargo、Go 和 YAML 规则来源都会进入同一套流程。不过，“完整”只指受支持且成功扫描的位置，并不等于对整块磁盘或任意第三方软件做无法验证的 100% 残留保证：

- 内置规则继续提供已知应用路径、包标识符和进程信息；通用残留扫描会补充规则覆盖，而不是只清理 YAML 明确列出的路径。
- 扫描器只枚举受支持的用户 Library、XDG、`~/.local/bin`、用户主目录的直接隐藏子项，以及选定 `/Library` 根目录的直接子项。它不会递归搜索整个用户目录、Documents、项目目录或其他任意位置。
- Chrome、Safari、Firefox、Edge、VS Code 等其他应用的数据目录是隔离边界。例如扫描 `~/Library/Application Support` 时只检查其直接子项，不会进入不匹配的 `Google/Chrome/...`，因此不会把网站数据当作目标应用残留。
- 精确身份关联的普通候选项列为“可确认删除”；短名称、弱匹配和平台管理位置列为“仅供复核”，第二次输入 `Y` 也不会删除；无法读取的根目录列为“无法验证”。
- 系统级候选项会标为需要管理员范围，但 CleanApp 只使用当前进程已有权限，绝不会自动调用 `sudo`。macOS ACL、隐私控制或目录权限导致的失败会保留到最终报告。
- 只有确认残留、人工复核项、无法访问的位置、原计划残留路径、相关进程和清理失败都为空时，程序才会报告：在受支持且成功扫描的位置中没有确认残留。

## 安全设计

CleanApp 在真正删除文件前会执行多层检查：

- 主要卸载前必须确认；只有残留扫描 #2 存在“可确认删除”项时，才会出现默认值为 `N` 的第二次确认。
- 支持完整 dry-run。
- 拒绝删除 `/`、`/System`、`/usr`、`/Applications`、`/Library`、用户主目录等关键路径本身。
- 拒绝删除 `~/.config`、`~/.cache` 等范围过大的公共目录本身。
- 删除前规范化路径，避免通过 `..` 绕过检查。
- 删除边界拒绝未经分析器展开的通配符。
- 符号链接只删除链接本身，不会把链接替换为真实目标后再删除。
- 指向系统保护目录的符号链接会被拒绝。
- 进程匹配会排除 CleanApp 自身及其父进程。
- 短进程名称采用精确匹配，减少误判。
- 所有失败都会进入最终报告和日志。
- 不会自动调用 `sudo` 或静默提升权限。

即使有这些保护，卸载仍然属于可能不可逆的操作。执行实际删除前，应认真查看 dry-run 输出并备份重要数据。

## 软件规则

规则文件位于：

```text
cleanapp/rules/*.yaml
```

当前内置规则包括：

- ChatGPT
- Claude Desktop / Claude Code
- Cursor
- Discord
- Docker Desktop
- iTerm2
- Notion
- Postman
- Slack
- Visual Studio Code
- Zoom

规则示例：

```yaml
name: Example App
aliases:
  - example
  - example-cli
kill:
  - Example App
remove:
  - /Applications/Example App.app
  - ~/.config/example
cache:
  - ~/Library/Caches/com.example.app
logs:
  - ~/Library/Logs/Example App
launch:
  - ~/Library/LaunchAgents/com.example.*.plist
helpers:
  - /Library/PrivilegedHelperTools/com.example.*
packages:
  cask:
    - example-app
  npm:
    - "@example/example-cli"
```

常用字段：

| 字段 | 含义 |
| --- | --- |
| `name` | 展示名称 |
| `aliases` | 软件别名和匹配名称 |
| `kill` | 需要停止的进程身份 |
| `remove` | 应用和配置路径 |
| `cache` | 缓存路径 |
| `logs` | 日志路径 |
| `launch` | LaunchAgent 或 LaunchDaemon 路径 |
| `helpers` | Helper Tool 路径 |
| `packages` | 各包管理器中的包标识符 |

新增软件通常只需要新增 YAML 文件，不需要修改扫描器或删除器代码。

## 日志

运行日志默认保存在：

```text
~/Library/Logs/CleanApp/cleanapp.log
```

日志包括：

- 各 Provider 的扫描数量；
- 去重后的软件数量；
- 清理是否为 dry-run；
- 分析到的路径和进程数量；
- 删除结果；
- 失败原因；
- 残留路径和进程数量；
- 执行耗时。

## 开发与测试

安装开发依赖：

```bash
.venv/bin/python -m pip install -e '.[dev]'
```

运行测试：

```bash
.venv/bin/pytest
```

运行测试并查看覆盖率：

```bash
.venv/bin/pytest --cov=cleanapp --cov-report=term-missing
```

执行语法编译检查：

```bash
.venv/bin/python -m compileall -q cleanapp tests
```

检查依赖完整性：

```bash
.venv/bin/python -m pip check
```

测试数量会随功能迭代变化，以当前 `pytest` 输出的零失败结果为准。

测试使用临时隔离目录验证实际删除逻辑，不会删除用户的真实应用和配置。

## 构建发行包

构建 wheel：

```bash
.venv/bin/python -m pip wheel . --no-deps -w dist
```

构建结果位于：

```text
dist/cleanapp_cli-0.1.0-py3-none-any.whl
```

可以在其他 Python 3.11+ 环境中安装：

```bash
python3 -m pip install dist/cleanapp_cli-0.1.0-py3-none-any.whl
cleanapp --version
cleanapp doctor
```

## 项目结构

```text
clean-cli/
├── cleanapp/
│   ├── cli.py              # Typer CLI 与交互流程
│   ├── scanner.py          # 多来源扫描、聚合和去重
│   ├── providers.py        # Applications 与包管理器 Provider
│   ├── rule_engine.py      # YAML 规则加载和匹配
│   ├── analyzer.py         # 路径、空间和进程分析
│   ├── residual_scanner.py # 删除前身份捕获与受限残留扫描
│   ├── safety.py           # 删除路径安全检查
│   ├── remover.py          # 进程、包和文件清理
│   ├── reporter.py         # Rich 预览与清理报告
│   ├── logging_config.py   # 持久化日志配置
│   ├── models.py           # 核心数据模型
│   └── rules/              # 内置软件规则
├── tests/                  # 隔离单元测试
├── pyproject.toml          # 依赖、打包和命令入口
├── README.md               # 简明项目说明
└── README.zh-CN.md         # 完整中文说明
```

## 已知限制

- 当前版本面向 macOS，不支持 Windows 或 Linux 桌面应用卸载。
- 某些系统级 Helper Tool 或 LaunchDaemon 需要额外权限；权限不足时会记录失败并继续。
- 通用扫描不会递归搜索整个用户目录；不在受支持根目录直接子项中的第三方数据，需要通过明确规则或人工复核处理。
- Go 没有统一的全局卸载命令，因此主要通过扫描到的安装目录清理二进制文件。
- 当前版本一次处理一个软件，尚未提供批量删除和完整 TUI。

## 持续集成

GitHub Actions 会在 macOS 上使用 Python 3.11、3.12、3.13 和 3.14 自动执行：

- 依赖完整性检查；
- Python 源码编译检查；
- 全部自动化测试；
- wheel 构建；
- 在干净虚拟环境中安装 wheel；
- `--version`、`rules` 和 `doctor` 启动验证。

这能验证公开仓库本身包含运行所需的代码和规则，但真实应用卸载仍受测试机器上安装的软件与 macOS 权限环境影响。

## 许可证

本项目使用 MIT License。任何人都可以在许可证条款下使用、复制、修改和分发本项目；详见 `LICENSE`。

## 后续方向

- Textual TUI 模式
- JSON 输出
- 批量删除
- 自动更新规则
- 插件市场
- Time Machine 快照集成
