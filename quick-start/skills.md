# 为 AI 编程助手安装 HF 技能

[开发手册](../README.md) · [安装 hf](install.md) · [命令行](cli.md)

默认使用 `hf skills` 管理技能。先[安装 hf](install.md)，再在 HF 应用根目录运行以下命令，预览后安装到项目的 `.agents/skills/`，最后检查安装结果。使用随工具附带的技能即可离线完成这三步，无需模型账户、Node.js 或其他技能管理器。已有旧版安装请先看[升级与回退](#升级与回退)。团队若已使用 Vercel 的 Skills CLI，也可以[使用 npx 安装](#使用-npx-安装)。同一份技能只交给一个工具管理。

~~~sh
hf skills install --dry-run
hf skills install
hf skills
~~~

还没有项目时，可先执行 `hf new --preset minimal demo example.org/demo`，进入 `demo` 后再安装。也可以在项目外先用 `hf skills install -g` 安装到当前用户。新版 `hf new` 会创建项目指引 `AGENTS.md`。安装和更新 Skills 不会改写这份文件。

运行 `hf skills` 只读核对本地清单和文件。安装 HF Skills 1.1.1 后，列表中应只出现 `hf-framework`。启动新会话或按客户端要求重新加载。客户端能发现技能，不保证每次都自动选中。

## 按任务查阅离线示例

从安装目录的 `hf-framework/SKILL.md` 打开主题索引，按需查看同目录的 `references/`。1.1.1 包含 1 份入口、48 份主题参考和 5 份示例，共 54 个 Markdown 文件。示例可离线阅读。运行前请准备本地 Go 工具链、`hf` 和所需模块缓存。先按第一个示例创建独立应用 `shop`，再从 `shop/` 运行其他示例。下表链接指向主线，已固定版本时以本地文件为准。

| 任务 | 主题 | `references/` 下的示例 | 预期与限制 |
| --- | --- | --- | --- |
| [创建应用](overview.md#创建应用) | `hf-project` | [example-project.md](https://github.com/hyperf/hf/blob/main/skills/hf-framework/references/example-project.md) | 创建最小项目，检查装配、运行测试和 `hf run app info` |
| [给已有服务添加接口](../web/routing.md#注册第一个接口)并[校验输入](../core/validation.md) | `hf-http`、`hf-validation` | [example-http.md](https://github.com/hyperf/hf/blob/main/skills/hf-framework/references/example-http.md) | 用 `httptest` 验证 `POST /preview` 的成功与校验失败响应 |
| [处理事务](../data/database.md#显式事务) | `hf-database`、`hf-data-recovery` | [example-database.md](https://github.com/hyperf/hf/blob/main/skills/hf-framework/references/example-database.md) | 用本地模拟驱动检查回滚、提交和提交后回调，无需数据库服务 |
| [队列失败后重试](../services/queue.md#重试和死信重放) | `hf-queue`、`hf-queue-recovery` | [example-queue.md](https://github.com/hyperf/hf/blob/main/skills/hf-framework/references/example-queue.md) | 在进程内让同一条消息先失败再重试，无需消息代理 |
| [定位测试失败](testing.md) | `hf-testing`、`hf-debug` | [example-testing.md](https://github.com/hyperf/hf/blob/main/skills/hf-framework/references/example-testing.md) | 将 `HF_HTTP_MAX_JSON_BYTES` 设为非法值，复现失败，改为正整数后复测 |

例如，可以提出“用 hf-framework 给已有服务添加一个带校验的接口，补成功和失败测试”。在索引中找到 `hf-http` 和 `hf-validation`，只需打开对应的 `hf-http.md`、`hf-validation.md` 和 `example-http.md`。按示例添加处理器和测试后执行以下命令。

~~~sh
hf generate .
hf check .
hf describe routes --method POST --path /preview --json
go test -count=1 -v -run '^TestPreview$' .
~~~

路由表应列出 `POST /preview`。测试分别验证正常标题返回 200 和空白标题返回 422。结果不符时，先查路由是否参与装配，再查[请求类型、大小限制](../web/request.md)和[授权与校验规则](../core/validation.md#处理错误和授权)。

## 选择范围

| 想安装到 | 命令 | 位置 |
| --- | --- | --- |
| 当前项目 | `hf skills install` | `.agents/skills/` |
| 当前用户 | `hf skills install -g` | `~/.agents/skills/` |
| 当前项目的 Claude Code 目录 | `hf skills install --agent claude` | `.claude/skills/` |
| 当前用户的 Claude Code 目录 | `hf skills install --agent claude --global` | `~/.claude/skills/` |

`--global` 与 `-g` 等价，只作用于当前用户。默认 `--agent codex`。查询、更新、回退和卸载时使用与安装相同的参数。例如，用 `hf skills -g --agent claude` 检查当前用户的 Claude Code 安装。项目和全局均安装时，按客户端规则确认同名技能的优先级。

项目安装只看最近的 `go.mod`。HF 框架源码声明 `module github.com/hyperf/hf`，应用则通过 `require` 引入它，可能还有指向随附 `framework/` 的 `replace`。工具不会越过无关的嵌套模块继续向上查找。全局安装也只在明确创建 HF 项目或处理 HF 代码时使用，普通 Go、HTTP 或 PHP 任务无须套用 HF 约定。

审核外部技能内容后再让助手使用，尤其是涉及数据库写入、发布或外部服务的操作。

## 只更新技能

`hf skills update` 只更新指定范围内的技能，保留 CLI 二进制、应用的 `go.mod`、随附运行时和生成物。更新工具用 [`hf update`](cli.md#更新-hf)，评估应用依赖升级用 [`hf upgrade --plan`](install.md#评估应用升级)。常规构建和启动不会后台更新技能。

使用旧版 CLI 时，先按[升级与回退](#升级与回退)更新工具。已有安装且可以联网时，先核对可用版本，再预览文件变化。

~~~sh
hf skills update --check --json
hf skills update --dry-run
hf skills update
hf skills
~~~

- **来源**　默认首次安装使用内置包。在线更新通过 [Go 模块渠道](install.md)将 HF 主线解析到精确版本，在临时目录下载模块并校验 ZIP，只读取技能版本和内容。需要 Go 和模块访问权限。此渠道使用本机代理及校验策略，建议保留校验数据库。需要签名、有效期与序号保护时，可配置[团队签名索引](#使用团队签名索引)。
- **固定版本**　安装或更新时用 `--version X.Y.Z` 指定技能版本，不带 `v`。每个内置包和 Go 模块各自只提供一个版本，多版本签名索引可提供多个兼容版本。固定后仍可检查更新，普通更新保持原版。切换版本时再次指定 `--version`。同一版本的内容必须一致。
- **离线**　安装或更新时加 `--offline`。已配置签名公钥时先查对应的本地缓存，重新验证签名和有效期。没有匹配缓存时使用内置包。在线访问失败不会静默切换来源，旧版本也不会自动覆盖新版本。

## 升级与回退

**先更新旧版 CLI，再升级技能。** 主线的 Go 模块 ZIP 已将技能目录移至 [`skills/hf-framework/`](https://github.com/hyperf/hf/blob/main/skills/hf-framework/SKILL.md)，移除了旧的 `internal/skills/catalog/` 路径。旧 CLI 无法从新布局在线更新技能。已有项目中由 `hf skills` 安装的 1.0.5 和 1.1.0 可保留，无需卸载。

~~~sh
hf update --check --channel main
hf update --channel main
hf version
hf skills --json
~~~

若工具由包管理器安装，请通过原渠道升级。若主线版本没有更新，按[安装与诊断说明](install.md)核对实际调用的 `hf` 和模块代理。Skills 1.1.1 补充了 [`hf update -f` 重装工具](cli.md#更新-hf)的用法。旧 CLI 的帮助若只列出 `--force`，请先使用长参数。

从 1.0.5 升到 1.1.1 时，`hf skills update` 按 `.hf-skills.json` 替换旧版受管的 48 份 `SKILL.md` 和 48 份 `references/checks.md`。1.1.0 已使用单一入口，升级后安装位置保持不变。第三方技能和用户另存的文件保持原样。若有手改文件或未受管的同名 `hf-framework` 目录，先保存自己的改动，按[冲突处理说明](#团队共享与卸载)处理后再升级。

新版只注册 `hf-framework`。每个旧名称都能在 `hf-framework/SKILL.md` 的 8 组主题中查到，对应 `references/<旧名称>.md`，每份包含步骤和两个场景。原先显式选择 `hf-http` 的客户端配置需改为选择 `hf-framework`，在任务中说明查阅 `hf-http` 主题。原先打开 `hf-http/references/checks.md` 的脚本需改读 `hf-framework/references/hf-http.md`。

若更新后的 CLI 自带 1.1.1 且使用默认来源，可离线升级并固定该版。

~~~sh
hf skills update --offline --version 1.1.1 --dry-run --json
hf skills update --offline --version 1.1.1
hf skills --json
~~~

核对 `installed_version` 为 `1.1.1`、`pinned` 为 `true`，`skills` 仅含 `hf-framework`。以下命令可离线恢复 `previous_version` 指定的上一版及其固定状态。回退到 1.0.5 会恢复原来的 48 个入口，回退到 1.1.0 则保留单一入口。两者都不会回退 CLI。

~~~sh
hf skills update --rollback --dry-run
hf skills update --rollback
hf skills
~~~

回退会交换当前安装与最近一次更新留下的本地备份。不保留多级历史。首次安装没有旧版备份，卸载会删除对应备份。受管文件被改动或备份损坏时回退会停止。没有备份时，若团队提供可信的[签名包](#使用团队签名索引)，可用 `hf skills update --from FILE --version 1.0.5` 恢复并固定旧版。升级或回退后，请同步调整客户端中显式选择的名称，重新加载技能。

## 团队共享与卸载

将技能目录中的受管文件与 `.hf-skills.json` 一起提交即可让团队共享当前内容。也可以只保留清单，在没有任何受管技能目录时运行 `hf skills install`，要求安装源恰好提供清单中的版本和内容。不要提交本地备份、锁或未完成事务记录。自定义技能请另起目录名。工具不写 `AGENTS.md`、`CLAUDE.md` 或 `.gitignore`。

~~~sh
hf skills uninstall --dry-run
hf skills uninstall
~~~

安装、更新和卸载先核对清单、目录、链接和文件摘要。发生冲突时先把自己的改动保存到独立目录，再恢复原受管文件。未受管的同名目录必须由你决定如何处理。写入使用同一作用域的锁和恢复记录。若中途退出，下次写操作会先尝试恢复。清单或恢复记录异常时保留原文件和诊断，不要直接删除整个 skills 目录。

## 使用团队签名索引

团队也可以在受信任的 HTTPS 地址提供独立版本，无需改变应用依赖。通过受信任渠道向管理员核对 Ed25519 公钥后，在用户环境设置 `HF_SKILLS_INDEX` 为索引完整 URL、`HF_SKILLS_PUBLIC_KEY` 为标准 Base64 公钥。仅在受信任源需要认证时设置 `HF_SKILLS_TOKEN`。不要把令牌写入 URL、项目文件或终端示例。设置后安装与更新使用签名索引，配置不完整会报错。

索引决定技能版本、安装器兼容范围、有效期、摘要和体积上限。相同公钥下的旧序号或与已接受序号内容不符的索引会被拒绝。索引与 ZIP 应置于同目录。签名包的本地缓存按公钥隔离，文件每次使用都重新校验。

离线取得管理员提供的完整签名包后，设置 `HF_SKILLS_PUBLIC_KEY`，将 `FILE` 换为签名包路径，执行 `hf skills install --from FILE` 或 `hf skills update --from FILE`。签名包内含索引和归档，单独的 ZIP 无法使用。更换已固定的版本还需指定 `--version`。来源或版本有问题时先查 `hf skills`，不要关闭校验。

## 在脚本中使用

`--json` 可用于查询和三个子命令。标准输出包含 `scope`、`agent`、`root`、`installed_version`、`target_version`、`pinned`、`update_available`、`changes` 和 `conflicts` 等字段。错误诊断写入标准错误。成功、幂等和检测到可用更新均返回 0，参数、冲突、权限或来源错误返回非零。预览不改安装目录和技能缓存。

用 `hf help skills` 查看完整语法。`update --check` 只检查在线来源，不能与 `--offline`、`--from`、`--dry-run` 或 `--rollback` 合用。离线核对文件差异可用 `hf skills update --offline --dry-run --json`。若当前安装已固定版本，请同时指定目标 `--version`。

## 使用 npx 安装

已使用 [Vercel Skills CLI](https://github.com/vercel-labs/skills/blob/v1.13.0/docs/commands.md) 的团队可直接从 `hyperf/hf` 安装 `hf-framework`。此方式需要 Node.js 22.20.0 或更高版本、`npx`、Git 和仓库访问权限。`skills@1.13.0` 固定的是安装工具版本。以下命令读取 HF 仓库默认分支的技能，内容可能随主线变化。

**先确认安装目录归谁管理。** 本例选择项目级 Codex 目录 `.agents/skills/hf-framework/`，这也是 `hf skills` 的默认目标。若已有 `hf skills` 受管安装，请沿用原工具。两种工具各自维护清单，交叉安装或卸载可能覆盖文件、破坏清单。全局的 `~/.agents/skills/` 和 Claude Code 目录同样需要检查。

在项目根目录预览。列表应包含 `hf-framework`。根目录的 `skills/` 属于标准查找位置，无需 `--full-depth`。

~~~sh
npx skills@1.13.0 add hyperf/hf --list
~~~

核对来源、技能和目标目录后再安装。

~~~sh
npx skills@1.13.0 add hyperf/hf --skill hf-framework --project --agent codex
~~~

项目安装默认记录在 `skills-lock.json` 中，后续使用同一工具管理。要卸载本例的安装，先保存自定义内容，确认这份技能由 Vercel Skills CLI 安装，再运行以下命令。

~~~sh
npx skills@1.13.0 remove hf-framework --project --agent codex
~~~

如需全局安装，将安装和卸载命令中的 `--project` 换成 `--global`。使用 Claude Code 时，两条命令都改用 `--agent claude-code`。默认链接模式可能让多个客户端共享 `.agents/skills/` 下的同一份文件。需要 HF 的版本固定、签名包或本地回退时，请从一开始就使用 `hf skills`。
