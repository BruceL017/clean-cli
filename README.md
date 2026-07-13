# CleanApp CLI

CleanApp 是一个面向 macOS 的安全、透明、规则驱动卸载工具。它扫描桌面应用及常见开发工具，展示将要清理的内容，并且只在用户明确确认后执行。

## 安装与运行

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/cleanapp --help
.venv/bin/cleanapp list
.venv/bin/cleanapp                  # 交互模式
.venv/bin/cleanapp remove cursor --dry-run
```

`remove` 默认仍要求二次确认；只有输入 `Y`/`y` 才会执行。`--dry-run` 会完整分析和报告，但不停止进程、不调用包管理器，也不删除文件。

## 命令

- `cleanapp`：扫描、编号选择、预览并确认清理。
- `cleanapp scan` / `cleanapp list`：显示扫描结果。
- `cleanapp remove NAME`：按名称清理软件，可用 `--dry-run`。
- `cleanapp doctor`：检查平台、依赖和各 Provider 的可用性。
- `cleanapp rules`：列出内置规则。

日志保存在 `~/Library/Logs/CleanApp/cleanapp.log`。规则是 `cleanapp/rules/*.yaml`；新增软件通常只需添加规则，无需修改核心代码。

> CleanApp 拒绝删除系统关键路径。由于卸载可能不可逆，建议先执行 dry-run 并仔细检查路径。

