# CleanApp CLI 开发需求文档

## 项目目标

开发一个可在 macOS 终端运行的交互式 CLI
工具（暂定名：`cleanapp`），用于扫描、选择并在规则与权限覆盖范围内尽可能完整地卸载桌面应用和终端工具。

## 功能需求

### 1. 扫描软件

启动后自动扫描并聚合以下来源： - `/Applications` - `~/Applications` -
Homebrew（formula/cask） - npm 全局包 - pnpm 全局包 - pipx - uv tool -
Cargo - Go 安装目录

要求： - 去重，同一软件仅显示一次。 - 识别安装来源。 -
识别是否正在运行。

### 2. 软件列表

按数字编号展示，例如：

``` text
1. Claude Desktop
2. Claude Code
3. Cursor
4. ChatGPT
```

支持输入编号选择。

### 3. 二次确认

选择软件后：

-   展示软件名称
-   展示安装来源
-   展示预计删除内容统计（文件数、目录数、预计释放空间）
-   展示待删除路径

默认只展示前 10 条，例如：

``` text
1. /Applications/Claude.app
2. ~/.claude
...
10. ~/Library/Caches/...

... 还有 68 项未显示
```

终端无需真正折叠，只需默认显示前 10 条，并提示可输入 `all`
查看完整列表。

随后提示：

``` text
确认删除？ (Y/N)
```

只有输入 `Y` 或 `y` 才执行删除。

### 4. 删除流程

执行顺序：

1.  停止运行中的相关进程。
2.  删除桌面应用。
3.  删除 CLI 包（根据安装来源，如 brew、npm、pnpm 等）。
4.  删除配置目录。
5.  删除缓存。
6.  删除日志。
7.  删除 LaunchAgent / LaunchDaemon（如存在）。
8.  删除 Helper Tool（如存在）。

要求： - 每一步失败不影响后续步骤。 - 输出简洁进度。

### 5. 清理报告

结束后输出：

``` text
================================
Claude Code removed successfully

Deleted:
✓ 78 files
✓ 6 folders
✓ 214 MB released

Remaining:
No running process

Duration:
0.8 sec
================================
```

## 非功能需求

### 安全性

-   默认启用二次确认。
-   支持 `--dry-run` 模拟删除，不执行实际删除。
-   删除失败需记录原因。
-   不允许删除系统关键目录。

### 扩展性

采用规则驱动。

建议目录：

``` text
rules/
  claude.yaml
  cursor.yaml
  chatgpt.yaml
  docker.yaml
```

示例：

``` yaml
kill:
  - Claude

remove:
  - /Applications/Claude.app
  - ~/.claude
  - ~/.config/claude
  - ~/.cache/claude
```

新增软件应尽量只新增规则文件，不修改核心代码。

### 推荐项目结构

``` text
cleanapp/
├── cleanapp.py
├── scanner.py
├── detector.py
├── remover.py
├── report.py
├── providers/
└── rules/
```

## 推荐技术栈

-   Python 3.11+
-   Typer（CLI）
-   Rich（终端 UI）
-   psutil（进程）
-   PyYAML（规则）
-   pathlib

## 后续可扩展

-   `cleanapp list`
-   `cleanapp remove <name>`
-   `cleanapp scan`
-   `cleanapp report`
-   `cleanapp doctor`
-   TUI 模式（Textual）
