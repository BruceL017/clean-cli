# CleanApp PRD + Technical Design

## 1. 产品定位

CleanApp 是一款 macOS 交互式 CLI
卸载工具，目标是让用户通过终端安全、透明、可扩展地扫描、预览，并在规则与权限覆盖范围内尽可能完整地卸载桌面应用和开发工具。

### 设计原则

-   安全优先：任何删除都必须确认。
-   可预览：默认支持 Dry Run。
-   可解释：展示删除来源、路径、大小。
-   可扩展：规则驱动，无需修改核心代码即可新增软件支持。
-   幂等：重复执行不会导致异常。

## 2. 用户流程

1.  启动 cleanapp
2.  扫描软件
3.  展示编号列表
4.  输入编号
5.  分析安装来源、进程、配置、缓存
6.  展示删除预览（前10项，可输入 all 查看全部）
7.  Y/y 二次确认
8.  执行删除
9.  输出简洁报告
10. 保存日志

## 3. CLI 原型

``` text
$ cleanapp

Scanning...

1. Claude Desktop
2. Claude Code
3. Cursor
4. ChatGPT

Select: 2

Software: Claude Code
Source: npm
Running: Yes

Will delete:
1. ~/.claude
...
10. ~/Library/Caches/...

...68 more (type 'all')

Continue? (Y/N)
```

## 4. 功能模块

-   Scanner：扫描安装来源
-   Detector：识别软件实体并去重
-   Analyzer：分析残留
-   Preview：生成删除预览
-   Remover：执行删除
-   Reporter：输出报告
-   Logger：记录日志
-   Rule Engine：加载 YAML

## 5. Provider

-   Applications
-   Homebrew
-   npm
-   pnpm
-   pipx
-   uv
-   Cargo
-   Go

统一返回 Software 对象。

## 6. Rule Engine

每个软件对应一个 YAML：

``` yaml
name: Claude Code
kill:
  - Claude
remove:
  - ~/.claude
  - ~/.config/claude
cache:
  - ~/.cache/claude
logs:
  - ~/Library/Logs/Claude
brew:
  - claude
npm:
  - "@anthropic-ai/claude-code"
```

## 7. 删除顺序

1.  Dry Run 检查
2.  停止进程
3.  卸载包管理器包
4.  删除 App
5.  删除配置
6.  删除缓存
7.  删除日志
8.  删除 LaunchAgent/Daemon
9.  删除 Helper
10. 校验残留

失败继续执行并记录。

## 8. 安全策略

-   二次确认
-   黑名单保护：/System /usr 等
-   不允许通配符删除根目录
-   删除前路径规范化
-   Dry Run 默认可用

## 9. 项目结构

``` text
cleanapp/
  cli.py
  scanner.py
  detector.py
  analyzer.py
  remover.py
  reporter.py
  logger.py
  providers/
  rules/
  tests/
```

## 10. 开发阶段

### Phase1

CLI、扫描、列表

### Phase2

规则引擎、分析器

### Phase3

删除器、报告

### Phase4

Dry Run、日志、安全

### Phase5

测试、发布

## 11. Definition of Done

-   支持至少10种常见软件
-   覆盖 brew/npm/pnpm/App
-   Dry Run 正常
-   单元测试覆盖核心模块
-   删除后无运行进程
-   报告准确

## 12. 后续路线图

-   TUI(Textual)
-   JSON 输出
-   批量删除
-   插件市场
-   自动更新规则
-   Time Machine 快照集成（可选）
