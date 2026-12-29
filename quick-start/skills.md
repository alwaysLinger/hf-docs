# 为 AI 编程助手安装 HF 技能

[开发手册](../README.md) · [安装 hf](install.md) · [命令行](cli.md)

在已有 HF 应用内运行以下命令。默认安装的技能写入项目的 `.agents/skills/`，可供 Codex 等识别这个目录的客户端使用。安装过程不运行应用，也不需要模型账户、数据库或 Redis。

~~~sh
hf skills install --dry-run
hf skills install
hf skills
~~~

新版 `hf new` 在项目根目录创建 `AGENTS.md`，用于记录本项目的开发约定。Skills 单独安装和更新，不会改写这份文件。

启动新的助手会话，或按客户端要求重新加载技能。可以尝试让助手“给订单加一个带校验的查询接口，在当前模块里补成功和失败测试，并核对路由”。检查它选择的技能、改动和测试输出。客户端能发现技能，不保证每次都自动选中。也可在支持显式选择的客户端直接指定 `hf-http` 或 `hf-validation`。

## 选择范围

| 想安装到 | 命令 | 位置 |
| --- | --- | --- |
| 当前项目 | `hf skills install` | `.agents/skills/` |
| 当前用户 | `hf skills install -g` | `~/.agents/skills/` |
| 当前项目的 Claude Code 目录 | `hf skills install --agent claude` | `.claude/skills/` |
| 当前用户的 Claude Code 目录 | `hf skills install --agent claude --global` | `~/.claude/skills/` |

`--global` 与 `-g` 等价，只作用于当前用户。默认 `--agent codex`。查询、更新、回滚和卸载时使用与安装相同的参数。工具从当前目录向上找到最近的 `go.mod`，要求该模块为 HF 主模块或直接声明 HF 依赖。随附本地运行时和固定版本的应用均适用。无关的嵌套模块会停止查找。在项目外请显式选择全局操作。

`hf skills` 只读检查本地清单和文件。两种范围均有安装时，按客户端规则确认同名技能的优先级。建议团队选择项目安装，个人跨项目使用时选择全局安装。每份技能有独立的 `SKILL.md` 和按需读取的 `references/checks.md`。文件只提供说明与示例。审核外部技能内容后再让助手使用，尤其是涉及数据库写入、发布或外部服务的指令。

## 只更新技能

~~~sh
hf skills update --check --json
hf skills update --dry-run
hf skills update
hf skills
~~~

- 第一次普通安装使用当前工具附带的技能。默认更新沿用 [Go 模块渠道](install.md)，把 HF 主线解析到精确模块版本，核对模块 ZIP 的校验和，只读取技能包版本和内容。需要 Go 和模块访问权限，受本机代理与校验策略影响。模块下载使用临时目录。默认渠道信任本机的 Go 模块代理与校验策略，建议保留校验数据库。它没有下文独立索引的签名、过期和序号保护。技能包与 CLI 分别编号，同一技能版本不能换内容。
- `hf skills update` 不替换 `hf`，不改应用的 `go.mod`、随附运行时和生成物。`hf update` 只更新工具。评估应用依赖升级请执行 `hf upgrade --plan`。常规构建和启动不会后台更新技能。
- 指定 `--version X.Y.Z` 可选择当前来源具有的精确技能包版本并固定它，版本号不带 v。默认内置包和 Go 模块各只提供自己的一个版本。使用多版本签名索引时可以选择其中的兼容版本。固定后仍可检查更新，普通更新保持原版。显式指定另一个兼容版本可更换固定版本。
- 交换当前版本和最近一份本地备份可用 `hf skills update --rollback`，不需要联网。没有可用备份、文件被手改或备份损坏时停止。卸载会删除该作用域的受管备份。
- 仅使用本地内容请加 `--offline`。已配置签名公钥时先查对应的已验缓存，重新检查签名及有效期。没有可用缓存时使用内置包。在线访问失败不会静默切换来源，旧版本也不会自动覆盖新版本。

## 团队共享与卸载

将技能目录中的受管文件与 `.hf-skills.json` 一起提交即可让团队共享当前内容。也可以只保留清单，在没有任何受管技能目录时运行 `hf skills install`，要求安装源恰好提供清单中的版本和内容。不要提交本地备份、锁或未完成事务记录。保留自定义技能时请另起目录名。工具不写 AGENTS.md、CLAUDE.md 或 .gitignore。

~~~sh
hf skills uninstall --dry-run
hf skills uninstall
~~~

安装、更新和卸载先核对清单、目录、链接和文件摘要。发生冲突时先把自己的改动保存到独立目录，再恢复原受管文件。未受管的同名目录必须由你决定如何处理。写入使用同一作用域的锁和恢复记录。若中途退出，下次写操作会先尝试恢复。清单或恢复记录异常时保留原文件和诊断，不要直接删除整个 skills 目录。

## 使用团队签名索引

团队也可以在受信任的 HTTPS 地址提供独立版本，无需改变应用依赖。通过受信任渠道向管理员核对 Ed25519 公钥后，在用户环境设置 `HF_SKILLS_INDEX` 为索引完整 URL、`HF_SKILLS_PUBLIC_KEY` 为标准 Base64 公钥。仅在受信任源需要认证时设置 `HF_SKILLS_TOKEN`。不要把令牌写入 URL、项目文件或终端示例。设置后安装与更新使用签名索引，配置不完整会报错。

索引决定技能版本、安装器兼容范围、有效期、摘要和体积上限。相同公钥下的旧序号或与已接受序号内容不符的索引会被拒绝。索引与 ZIP 应置于同目录。签名包的本地缓存按公钥隔离，文件每次使用都重新校验。离线取得管理员提供的完整签名包后，指定公钥并用 `hf skills install --from FILE` 或 `hf skills update --from FILE` 读取，无需在线索引。来源或版本有问题时先查 `hf skills`，不要关闭校验。

## 在脚本中使用

`--json` 可用于查询和三个子命令。标准输出包含 `scope`、`agent`、`root`、`installed_version`、`target_version`、`pinned`、`update_available`、`changes` 和 `conflicts` 等字段。错误诊断写入标准错误。成功、幂等和检测到可用更新均返回 0，参数、冲突、权限或来源错误返回非零。预览不改安装目录和技能缓存。

`hf help skills` 查看完整语法。客户端选择取决于任务，例如编译期切面用 `hf-aop`，原有切面迁移用 `hf-weaving`，提交结果未知用 `hf-data-recovery`，队列重复投递用 `hf-queue-recovery`，定位部署包与工具版本不一致用 `hf-debug`。
