# 用 hf-assistant 开发 HF 业务应用

[开发手册](../README.md) · [安装 hf](install.md) · [命令行](cli.md)

`hf-assistant` 引导编程助手先了解项目的目录、依赖版本和编码约定，再协助开发、调试和测试。它适用于使用 `github.com/hyperf/hf` 的 Go 项目，或明确要用 HF 创建的新项目。其他 Go 项目和纯 PHP Hyperf 项目无需启用。

如果已经装有 `hf-framework`，请先看[旧版升级与回退](#升级与回退)。从 1.2.0 起，HF Skills 只提供 `hf-assistant`，不再保留旧名。原先用 npx 安装的项目，见 [npx 迁移步骤](#使用-npx-安装)。同一目录只用一种工具管理。

第一次安装，先[装好 hf](install.md)，在应用根目录执行以下命令。还没有应用时，运行 `hf new --preset minimal demo example.org/demo`，然后进入 `demo`。默认使用工具自带的技能包，可以离线安装，无需模型账户或 Node.js。

~~~sh
hf skills install --dry-run
hf skills install
hf skills
~~~

第一条命令预览文件变化，第二条安装到项目的 `.agents/skills/`，第三条只读检查本地清单和文件。确认版本至少为 1.2.0，且只有一个 HF 入口 `hf-assistant`。安装或更新不会改写 `hf new` 创建的项目指南 `AGENTS.md`。

启动新会话，或按客户端要求重新加载。即使客户端找到了技能，也可能不会自动选用。在 Codex 中可以直接指定它。

~~~text
$hf-assistant 参考现有订单模块，实现退款接口并补充事务回滚测试
$hf-assistant 检查支付回调的幂等处理，覆盖重复通知和并发请求
~~~

## 按任务查阅离线示例

从安装目录下的 [`hf-assistant/SKILL.md`](https://github.com/hyperf/hf/blob/main/skills/hf-assistant/SKILL.md) 查找任务。1.2.0 保留了 `references/` 下的 48 个主题和 5 份示例，文件名不变。下表链接指向主线，离线阅读或固定版本时以本地文件为准。

先准备好 Go、`hf` 和所需模块缓存。用第一个示例创建独立应用 `shop`，再从 `shop/` 运行其余示例。

| 任务 | 主题 | `references/` 下的示例 | 预期与限制 |
| --- | --- | --- | --- |
| [创建应用](overview.md#创建应用) | `hf-project` | [example-project.md](https://github.com/hyperf/hf/blob/main/skills/hf-assistant/references/example-project.md) | 创建最小项目，检查装配、运行测试和 `hf run app info` |
| [给已有服务添加接口](../web/routing.md#注册第一个接口)并[校验输入](../core/validation.md) | `hf-http`、`hf-validation` | [example-http.md](https://github.com/hyperf/hf/blob/main/skills/hf-assistant/references/example-http.md) | 验证 `POST /preview` 的字段校验及 `PATCH /preview` 的省略和零值 |
| [处理事务](../data/database.md#显式事务) | `hf-database`、`hf-data-recovery` | [example-database.md](https://github.com/hyperf/hf/blob/main/skills/hf-assistant/references/example-database.md) | 用本地模拟驱动检查回滚、提交和提交后回调，无需数据库服务 |
| [队列失败后重试](../services/queue.md#重试和死信重放) | `hf-queue`、`hf-queue-recovery` | [example-queue.md](https://github.com/hyperf/hf/blob/main/skills/hf-assistant/references/example-queue.md) | 在进程内让同一条消息先失败再重试，无需消息代理 |
| [定位测试失败](testing.md) | `hf-testing`、`hf-debug` | [example-testing.md](https://github.com/hyperf/hf/blob/main/skills/hf-assistant/references/example-testing.md) | 将 `HF_HTTP_MAX_JSON_BYTES` 设为非法值，复现失败，改为正整数后复测 |

例如，给已有服务添加带校验的接口时，可查阅 `hf-http` 和 `hf-validation` 两个主题。按 `example-http.md` 添加处理器和测试后执行以下命令。

~~~sh
hf generate .
hf check .
hf describe routes --method POST --path /preview --json
hf describe routes --method PATCH --path /preview --json
go test -count=1 -v -run '^TestPreview$' .
~~~

路由表应列出 `POST /preview` 和 `PATCH /preview`。测试验证正常标题返回 200、空白标题返回 422，并检查部分更新时省略的字段不出现，显式传入的 `false` 仍被保留。结果不符时，先查路由是否参与装配，再查[请求类型、大小限制](../web/request.md)和[授权与校验规则](../core/validation.md#处理错误和授权)。

## 选择范围

| 想安装到 | 命令 | 位置 |
| --- | --- | --- |
| 当前项目 | `hf skills install` | `.agents/skills/` |
| 当前用户 | `hf skills install -g` | `~/.agents/skills/` |
| 当前项目的 Claude Code 目录 | `hf skills install --agent claude` | `.claude/skills/` |
| 当前用户的 Claude Code 目录 | `hf skills install --agent claude --global` | `~/.claude/skills/` |

默认客户端是 Codex（`--agent codex`）。希望在多个项目中使用时，在项目外也可以运行 `hf skills install -g`。`--global` 与 `-g` 等价，只作用于当前用户。查询、更新、回退和卸载时使用与安装相同的参数。例如，用 `hf skills -g --agent claude` 检查当前用户的 Claude Code 安装。项目和全局均安装时，按客户端规则确认同名技能的优先级。

项目安装只看最近的 `go.mod`。HF 框架源码声明 `module github.com/hyperf/hf`，应用则通过 `require` 引入它，可能还有指向随附 `framework/` 的 `replace`。工具不会越过无关的嵌套模块继续向上查找。全局安装不要求当前目录有 `go.mod`，技能的启用条件不变。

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

在线更新默认通过 [Go 模块渠道](install.md)把 HF 主线解析为精确版本，在临时目录下载模块、校验 ZIP，只读取技能版本和内容。需要 Go 和模块访问权限。工具沿用本机代理及校验策略，建议保留校验数据库。团队若还要校验签名、有效期和序号，可以使用[签名索引](#使用团队签名索引)。

安装或更新时，用 `--version X.Y.Z` 固定技能版本，版本号不带 `v`。固定后仍可查更新，普通更新保留原版本。要切换版本，需再次指定 `--version`。内置包和每个 Go 模块版本都只提供一版技能，多版本签名索引可以提供多个兼容版本。同一版本的内容必须一致。

离线操作要显式加 `--offline`。若配置了签名公钥，工具会先查对应的本地缓存，重新验证签名和有效期。没有匹配缓存时才使用内置包。在线访问失败不会自动切换来源，工具也不会自行降级。

## 升级与回退

用 `hf skills` 管理的旧版可以直接升级，无需卸载或手动改名。旧 CLI 可能仍从 `internal/skills/catalog/` 读取技能，无法在线读取主线的 `skills/` 目录。先更新 CLI，再查看技能清单。若通过包管理器安装，请用原渠道代替下面两条更新命令。

~~~sh
hf update --check --channel main
hf update --channel main
hf version
hf skills --json
~~~

若工具未更新，按[安装与诊断说明](install.md)检查实际调用的 `hf` 和模块代理。核对 `hf skills --json` 的 `root`、`installed_version` 和 `pinned`，后续命令沿用安装时的范围和客户端。

| 原技能版本 | `hf skills update` 按 `.hf-skills.json` 替换的内容 | 回退后恢复的入口 |
| --- | --- | --- |
| 1.1.x（含 1.1.9） | `hf-framework/` 下的受管文件 | `hf-framework` |
| 1.0.5 | 48 份 `SKILL.md` 和 48 份 `references/checks.md` | `hf-http` 等 48 个入口 |

未固定版本时可按[在线更新步骤](#只更新技能)升级。如果已固定旧版，必须显式指定目标版本。下面用默认来源离线升级并固定到 1.2.0，仅适用于内置包恰好为 1.2.0 的 CLI。其他版本请将两处版本号一起换成实际可用的目标版本。先预览，确认没有[文件冲突](#团队共享与卸载)再更新。

~~~sh
hf skills update --offline --version 1.2.0 --dry-run --json
hf skills update --offline --version 1.2.0
hf skills --json
~~~

按原样执行时，`installed_version` 应为 `1.2.0`、`pinned` 为 `true`，`skills` 仅含 `hf-assistant`。如需回退，先核对 `previous_version`，再离线恢复上一版及其固定状态。

~~~sh
hf skills update --rollback --dry-run
hf skills update --rollback
hf skills
~~~

回退交换当前安装与唯一的本地备份，不会回退 CLI。首次安装没有备份。若团队提供可信的[签名包](#使用团队签名索引)，也可用 `hf skills update --from FILE --version 1.0.5` 恢复并固定该版。升级或回退后请同步调整[团队脚本](#在脚本中使用)和客户端配置，重新加载技能。

## 团队共享与卸载

将技能目录中的受管文件与 `.hf-skills.json` 一起提交即可让团队共享当前内容。也可以只保留清单，在没有任何受管技能目录时运行 `hf skills install`，要求安装源恰好提供清单中的版本和内容。不要提交本地备份、锁或未完成事务记录。自定义技能请另起目录名。工具不写 `AGENTS.md`、`CLAUDE.md` 或 `.gitignore`。

升级前后都可以卸载。卸载会删除当前受管文件、清单和回退备份，保留第三方技能和用户另存的文件。先预览并确认范围。

~~~sh
hf skills uninstall --dry-run
hf skills uninstall
~~~

出现冲突时操作会停止。加上 `--json` 查看 `conflicts` 中的路径，处理后再用 `--dry-run` 检查。

| 冲突 | 如何处理 |
| --- | --- |
| 受管文件有本地改动 | 备份到技能目录外，从可信的同版本副本恢复原文件，不要修改清单绕过校验 |
| 同一目录存在未受管的 `hf-framework/SKILL.md` | 新版 CLI 会停止安装。核对来源后，用[原安装工具](#使用-npx-安装)备份并移除旧入口 |
| 升级时 `hf-assistant/` 已被占用，或回退时 `hf-framework/` 还有自留文件 | 核对来源和链接，备份后移开未受管的目录，其他工具的安装由原工具处理 |
| 清单、备份或恢复记录异常 | 保留原文件和诊断，不要删除整个技能目录。写入意外中断后，下次写操作会先尝试恢复 |

## 使用团队签名索引

团队可以通过可信的 HTTPS 地址分发独立的技能版本，应用依赖保持不变。先通过可信渠道向管理员核对 Ed25519 公钥，再在用户环境中配置以下变量。

| 变量 | 值 |
| --- | --- |
| `HF_SKILLS_INDEX` | 索引的完整 HTTPS URL |
| `HF_SKILLS_PUBLIC_KEY` | 使用标准 Base64 编码的公钥 |
| `HF_SKILLS_TOKEN` | 仅在可信来源要求认证时设置，不要写进 URL、项目文件或终端示例 |

配置后，安装和更新都使用签名索引。配置不完整时工具会报错。索引决定技能版本、安装器兼容范围、有效期、摘要和体积上限。相同公钥下的旧序号或与已接受序号内容不符的索引会被拒绝。索引与 ZIP 应置于同目录。签名包的本地缓存按公钥隔离，文件每次使用都重新校验。

离线取得管理员提供的完整签名包后，设置 `HF_SKILLS_PUBLIC_KEY`，将 `FILE` 换为签名包路径，执行 `hf skills install --from FILE` 或 `hf skills update --from FILE`。签名包内含索引和归档，单独的 ZIP 无法使用。更换已固定的版本还需指定 `--version`。来源或版本有问题时先查 `hf skills`，不要关闭校验。

## 在脚本中使用

以下改名仅适用于 HF Skills 1.2.0 及以后。仍固定在旧版或已回退的项目请沿用对应名称。

- 检查项目里的 `AGENTS.md`、团队脚本和客户端配置。将 Codex 的 `$hf-framework` 和 1.0.5 的 `$hf-http` 等旧调用改为 `$hf-assistant`。在任务中说明要查阅的主题，如 `hf-http`。
- npx 安装脚本改用 `--skill hf-assistant`，入口改读 `hf-assistant/SKILL.md`。将 `hf-framework/references/hf-http.md` 或 1.0.5 的 `hf-http/references/checks.md` 改为 `hf-assistant/references/hf-http.md`。

`hf skills` 的查询和三个子命令都支持 `--json`。标准输出包含 `scope`、`agent`、`root`、`installed_version`、`target_version`、`pinned`、`update_available`、`changes` 和 `conflicts` 等字段。错误诊断写入标准错误。成功、幂等和检测到可用更新均返回 0，参数、冲突、权限或来源错误返回非零。预览不改安装目录和技能缓存。

用 `hf help skills` 查看完整语法。`update --check` 只检查在线来源，不能与 `--offline`、`--from`、`--dry-run` 或 `--rollback` 合用。离线核对文件差异可用 `hf skills update --offline --dry-run --json`。若当前安装已固定版本，请同时指定目标 `--version`。

## 使用 npx 安装

使用 [Vercel Skills CLI](https://github.com/vercel-labs/skills/blob/v1.13.0/docs/commands.md) 需要 Node.js 22.20.0 或更高版本、`npx`、Git 和仓库访问权限。`skills@1.13.0` 固定安装工具版本，`hyperf/hf` 的技能内容随仓库默认分支变化。

在项目根目录分别预览仓库入口和本地安装。确认仓库只列出 `hf-assistant`，项目的 `.agents/skills/hf-assistant/` 未被占用。若原安装由 `hf skills` 管理，请按[升级与回退](#升级与回退)操作，不要交叉使用两套工具。

~~~sh
npx skills@1.13.0 add hyperf/hf --list
npx skills@1.13.0 list --project
~~~

首次通过 npx 安装时，跳过下一组移除命令，直接安装新入口。

迁移旧版时，先检查 `skills-lock.json`、旧目录 `.agents/skills/hf-framework/` 和其他客户端的链接。把旧目录的实际内容、锁文件和自定义改动备份到技能目录外，确认可恢复。若列表显示 `modified` 或 `untracked`，或仍有其他客户端依赖旧版，先停止并核对。

在编程助手中执行移除可能跳过交互确认。仅在确认旧版由 npx 安装到本项目的 Codex 目录后执行下列命令。

~~~sh
npx skills@1.13.0 remove hf-framework --project --agent codex
npx skills@1.13.0 list --project
~~~

确认旧入口已移除，再安装并核对新入口。

~~~sh
npx skills@1.13.0 add hyperf/hf --skill hf-assistant --project --agent codex
npx skills@1.13.0 list --project
~~~

项目中应只发现一个 HF 入口 `hf-assistant`。检查 `skills-lock.json`，逐项核对并另存需要保留的自定义内容，更新[团队脚本](#在脚本中使用)。卸载新版前同样先核对并备份，再执行 `npx skills@1.13.0 remove hf-assistant --project --agent codex`。

全局安装将 `--project` 换成 `--global`，检查 `~/.agents/skills/` 和全局锁文件。Claude Code 使用 `--agent claude-code`。默认链接模式可能让多个客户端共享同一份文件。
