# 安装

[开发手册](../README.md) · [创建第一个服务](overview.md)

## 环境要求

- Git 和 Go。建议使用 Go 1.26.12 或 1.27.0。主模块最低要求仍为 Go 1.26.0，完整工作区要求 Go 1.26.12。CI 另测 Go 1.28 RC1 的兼容性。下文使用 Linux 或 macOS 的命令行。
- 首次构建 `hf` 需要下载 Go 模块，或者预先准备好本地模块缓存。
- 最小应用不需要 PHP、Swoole、数据库或容器。示例请求使用支持 `--json` 的 curl，也可使用任意 HTTP 客户端。

## 快速安装

~~~sh
go install github.com/hyperf/hf/cmd/hf@main
hf version
~~~

`@main` 安装主线提交，适合试用新模块。需要可复现的构建时请[按提交安装](#按提交安装)。如果在 Linux 或 macOS 上找不到命令，可在当前终端执行以下命令。

~~~sh
hf_bin=$(go env GOBIN)
export PATH="${hf_bin:-$(go env GOPATH)/bin}:$PATH"
hf version
~~~

## 更新已安装的命令

如果项目的 HF 包路径包含 `/src/`，先按[旧布局迁移步骤](#从-src-布局迁移)准备工具和依赖。

运行 `hf update --check` 核对当前版本、目标版本和安装路径，确认后运行 `hf update`。旧版 `hf help` 中没有 `update` 时，先重新执行[快速安装](#快速安装)，再用 `command -v hf` 核对终端实际调用的文件。包管理器安装的工具请通过原渠道更新。目标版本相同时可用 `hf update --force`（简写 `hf update -f`）重新安装。更多选项见[更新 hf](cli.md#更新-hf)。

## 按提交升级工具并离线回退

先在测试应用根目录演练。使用不含密钥的独立应用，确保临时目录位于应用外且可执行程序。用 `type -a hf` 确认当前命令指向自己安装的普通文件，再用 `go version -m "$(command -v hf)"` 确认入口为 `github.com/hyperf/hf/cmd/hf`。把 `REVISION` 设为已核对的目标提交全号。以下命令只更新临时副本。请在同一个终端分步运行，遇错就停止。

~~~sh
installed=$(command -v hf)
trial=$(mktemp -d)
cp "$installed" "${trial:?}/hf"
cp -R . "$trial/before"
target=$(cd "$trial" && GOWORK=off go list -m -f '{{.Version}}' "github.com/hyperf/hf@${REVISION:?}")
"$trial/hf" update --check --version "${target:?}" --json
~~~

确认 `path` 指向临时工具、`target` 对应目标提交且 `update_available` 为 `true`。显式指定版本也允许降级，请核对方向。检查和安装使用同一个精确版本，即使主线有新提交也不会改变目标。

~~~sh
"$trial/hf" update --version "${target:?}"
go version -m "$trial/hf"
cmp "$installed" "$trial/.hf.previous"
diff -qr "$trial/before" .
~~~

构建信息中的 `mod` 应为 `github.com/hyperf/hf` 和目标版本。`cmp` 和 `diff` 成功时没有输出，表示备份与原工具逐字节一致，应用文件（包括运行时、模块、生成物、`dist/` 和已安装的 Skills）没有变化。现在可以断网回退。

~~~sh
"$trial/hf" update --rollback
cmp "$installed" "$trial/hf"
"$trial/hf" version
diff -qr "$trial/before" .
~~~

版本应恢复到升级前，两次比较仍应通过。回退只交换当前工具与同目录的 `.hf.previous`，无需 Go 或网络。可分别在升级前、升级后和回退后执行 `GOWORK=off go test -count=1 -mod=readonly ./...` 及同一条应用验收命令。离线测试需提前缓存依赖。测试若会写文件，请在另一份应用副本中运行。

正式更新时，先确认安装目录中已有的备份是否需要另存。每次成功替换（包括用 `-f` 重装）都会刷新唯一的备份。旧入口的备份请[核对后另存](cli.md#另存旧入口的备份)，不明文件保留原样并停止操作。确认后用 `hf update --version "$target"` 更新实际工具，需回退时用 `hf update --rollback`。应用的[依赖升级](#评估应用升级)和 [Skills 更新](skills.md#只更新技能)各自独立。

## 模块下载范围

通过 Go 模块代理安装或更新时，主线的 HF 模块压缩包仅包含主模块文件。嵌套模块的文件不随主模块下载。已缓存的旧版本大小保持不变。

直连 Git 时，Go 会先获取源码再筛选主模块文件。此时实际传输量可能高于 `hf update` 显示的模块压缩包大小。需要完整仓库时请[从源码安装](#从源码安装命令行工具)。

## 直接从 GitHub 安装

默认代理尚未同步主线或返回不完整的模块信息时，先确认网络策略允许 Git 访问 HF 仓库。以下设置只影响这一条安装命令。`go env GONOPROXY` 读取当前生效的规则，包括从 `GOPRIVATE` 继承的默认值，其他依赖继续按原有规则下载。

~~~sh
GONOPROXY="github.com/hyperf/hf,$(go env GONOPROXY)" go install github.com/hyperf/hf/cmd/hf@main
hf version
~~~

若刚安装的 `hf` 检查更新时提示 `refusing to downgrade`，先对比 `hf version` 和提示中的目标版本。代理可能缓存了较早的提交，可用 [`hf update --check --channel main --direct`](cli.md#直连复核主线版本) 复核。旧版 `hf help update` 未列出 `--direct` 时，可用以下一次性设置。

~~~sh
GONOPROXY="github.com/hyperf/hf,$(go env GONOPROXY)" hf update --check --channel main
~~~

## 从源码安装命令行工具

选择一个工作目录，在同一个终端执行以下命令。这里把 `hf` 放到当前用户的 `~/.local/bin`，应用项目与框架源码分别存放。

~~~sh
go version
git clone https://github.com/hyperf/hf.git
mkdir -p "$HOME/.local/bin"
(cd hf && GOWORK=off go build -o "$HOME/.local/bin/hf" ./cmd/hf)
export PATH="$HOME/.local/bin:$PATH"
hf version
~~~

版本输出包含构建版本、工具链和平台。源码构建可能显示伪版本，缺少版本信息时显示 `devel`。如需在新终端继续使用，可把上面的 `export PATH` 写进 shell 启动文件。运行 `command -v hf` 确认当前命令来自刚才的目录。

## 按提交安装

主线的 Go 模块为 `github.com/hyperf/hf`。使用与目标版本相同的 CLI 创建项目。在仓库外的空目录把当前主线解析为精确版本，再将版本固定到消费项目中。以下命令先核对远端提交。若希望复现先前的安装，可把 `REVISION` 设置为已核对的提交号。请确认该提交包含 `cmd/hf`，早期提交请使用[旧安装入口](#从-src-布局迁移)。

~~~sh
export GOWORK=off
module=github.com/hyperf/hf
REVISION=${REVISION:-$(git ls-remote https://github.com/hyperf/hf.git refs/heads/main | cut -f1)}
test -n "$REVISION"
version=$(go list -m -f '{{.Version}}' "$module@$REVISION")
export GOBIN="$PWD/bin"
go install -trimpath "$module/cmd/hf@$version"
"$GOBIN/hf" version
"$GOBIN/hf" new --require "$version" shop example.org/shop
"$GOBIN/hf" doctor shop
(cd shop && go list -m -json github.com/hyperf/hf && go test -mod=readonly ./...)
~~~

检查 CLI 和框架均为上面解析出的版本，且没有指向本地目录的 `Replace`。在访问受限的镜像上，需要预先配置 Git 凭据和该模块的 `GOPRIVATE` 规则。不要把令牌放进仓库 URL 或项目文件。

## 固定模块版本

先在[发行页](https://github.com/hyperf/hf/releases)核对标签、该提交的 `go.mod` 和 CLI 目录。以下示例复用上一节解析出的版本，要求模块声明为 `module github.com/hyperf/hf` 且 CLI 位于 `cmd/hf`。迁移前的 `v0.1.0-beta.1` 候选声明了旧模块路径，不能将该版本号直接套用到新路径。

~~~sh
export GOWORK=off
export GOBIN="$HOME/.local/bin"
go install -trimpath "github.com/hyperf/hf/cmd/hf@${version:?set version}"
"$GOBIN/hf" version
"$GOBIN/hf" new --require "$version" pinned example.org/pinned
"$GOBIN/hf" doctor pinned
(cd pinned && go test -mod=readonly ./...)
~~~

输出应包含 `framework github.com/hyperf/hf` 和目标版本。固定模块工程没有随附的 `framework/`，首次构建需要能下载依赖。

## 隔离验证安装和回滚

在 Linux 或 macOS 上使用已核对的干净 HF 源码仓库、Python 3.9 以上版本和本机 Go 工具链。临时目录需位于仓库外。请在框架仓库根目录执行下面的命令。[安装验证脚本](https://github.com/hyperf/hf/blob/main/.github/checks/cli/cli6_distribution.py)会下载缺少的依赖，并为安装创建独立的 `GOBIN`、模块缓存和编译缓存。它只更新临时工具，退出时清理临时项目和程序。报告建议保存在仓库外。

~~~sh
out=$(mktemp -d)
python3 -B .github/checks/cli/cli6_distribution.py > "$out/local.json"
python3 -B .github/checks/cli/cli6_distribution.py --remote "$(git rev-parse HEAD)" > "$out/remote.json"
~~~

本地演练把同一份源码放到文件代理的两个临时版本中。它会从空缓存安装，再移除代理上的目标 ZIP、保留 Go 查询弃用信息所需的版本列表，验证二次安装命中缓存。随后检查同版本强制重装、指定版本更新和离线回滚。为检查恢复流程，第三个测试程序仅在替换后的自检中故意失败。脚本核对当前程序与备份均已恢复，并比对随附运行时项目和固定模块项目的文件摘要，包括后者的 `dist/`。

远端演练要求当前提交已在 GitHub 公开可读。脚本直连 GitHub 解析完整提交号，保留 Go 公共校验和验证，安装解析出的固定版本并执行 `hf update --check`。新提交的校验和可能尚未同步。重试耗尽后请保留失败信息，稍后在同一提交重试。

要比较两个真实提交，在已推送的干净主线检出中追加以下演练。目标提交应晚于起点，两个提交都要使用 `github.com/hyperf/hf/cmd/hf` 入口。回退时会隔离网络，Linux 需允许 `unshare` 创建用户和网络命名空间，或允许 `strace` 拦截套接字调用。macOS 需提供 `sandbox-exec`。

~~~sh
python3 -B .github/checks/cli/cli6_distribution.py --remote "$(git rev-parse HEAD)" \
  --upgrade-from 8e199fe653f93293547ee88cd4cc241590958e45 > "$out/upgrade.json"
~~~

脚本解析两个提交对应的精确模块版本，在随附运行时和固定模块两类应用中验证工具升级与离线回退。核对报告中的版本、工具及备份摘要、应用逐文件摘要，确认已安装的 Skills 和部署文件也保持原样。报告的 `isolation` 字段标明断网方式。另一个副本使用模拟的旧代理响应，再通过 `--direct` 查询实时主线，查询结果不会用于安装。

各份 JSON 分别记录宿主平台、工具链、版本、耗时、文件大小和 SHA-256。主模块 ZIP 需排除嵌套模块和 Git 工作树的 `.git` 指针文件，压缩后最多 8 MiB，展开后最多 16 MiB。`local-prebuilt` 使用本次生成的临时归档，`cross-build` 只检查目标文件的构建信息，`executed` 为 `false`。这些步骤不会上传程序或创建发行版。

## 校验发行包

旧路径 Beta 候选的单服务验证环境为 Linux/amd64，Go 1.26.12 或 1.27.0。该候选的 Linux/arm64、macOS/amd64 和 macOS/arm64 只有交叉构建检查。在可信的 GitHub Pre-release 中核对提交和工具链，下载四个压缩包和 `SHA256SUMS` 到独立目录。下例以旧路径的 Beta 候选为例，在包含四个压缩包和 `SHA256SUMS` 的目录中执行，使用 GNU 工具验证 Linux/amd64 包。

~~~sh
sha256sum -c SHA256SUMS
mkdir -p unpacked
tar -xzf hf-v0.1.0-beta.1-linux-amd64.tar.gz -C unpacked
cat unpacked/BUILD.txt
./unpacked/hf version
~~~

核对 `BUILD.txt` 中的提交与预期一致。校验清单能检查文件完整性，来源仍需独立确认。发行包的版本应为 `hf v0.1.0-beta.1`。文件名包含 `-preview-` 的包是单独的预览构建。私有模块需要 Git 读取权限。

## 评估应用升级

在消费项目根目录、业务子目录或指定目录执行下列命令。工具查找最近的 `go.mod`，不跨越无关模块。可以在没有 Go 模块代理的环境中执行。

~~~sh
hf upgrade --plan
hf upgrade --plan --json .
~~~

计划只读应用源码。它以当前 `hf` 为比较参照，无需查询远端，也不会替换应用、工具或依赖。JSON 的 `data.target` 表示工具构建版本，本地开发构建可能显示 `devel`。在 `data.framework` 中读取模块路径、声明的版本和来源。

| `kind` | 下一步 |
| --- | --- |
| `bundled` | 应用替换到随附的 `./framework`。对照当前工具的运行时源文件和许可文件。`missing` 表示缺少最小运行时的必备文件，`local-only` 表示仅本地存在，`differs` 表示内容不同。差异可能来自历史版本或本地修改。可选组件只比较已有文件，无法推断原始版本和预设 |
| `pinned` | 核对 `require` 与拟采用的精确版本，另查实际解析的模块图 |
| `local-replacement` | 本地目录覆盖了版本声明，先单独备份并核实来源及未提交修改 |
| `module-replacement` | 复核 `replacement` 中的替代模块及版本 |

`legacy: true` 表示 `require`、生效的模块替换目标或随附的 `framework/go.mod` 仍声明旧路径，请先按[模块迁移说明](#从旧模块迁移)核对。新旧模块同时出现在 `require` 中或相同来源的 `replace` 指向不同目标时会报告冲突。精确版本的替换优先于通配替换。计划只分析单模块声明，忽略外部工作区。请在副本中验证目标依赖、重新生成装配并对照升级前后的命令清单和应用测试。

## 升级和回退

升级前保存可运行的旧 CLI、应用源码、`go.mod`、`go.sum`（如有）、`framework/`（离线工程）和生成清单。若已有冒号分隔的命令，请在副本里[更新命令名和启动参数](cli.md#多词命令与旧项目升级)。在工程副本使用目标 CLI 执行 `hf generate .`、`hf check .` 和 `GOWORK=off go test -mod=readonly ./...`，再运行应用自身的验收命令。使用固定模块时，额外核对 `go list -m -json github.com/hyperf/hf` 的版本和替换路径，避免仍使用旧的本地运行时。

若应用已使用新模块路径，且目标版本已可下载，可在工程副本里从默认离线工程切换到固定模块。以下命令保留旧运行时目录供回退，解除本模块的本地替换。先检查 `go.mod`，若有按版本设置的其他替换项，先逐项核对。

~~~sh
export GOWORK=off
module=github.com/hyperf/hf
go mod edit -dropreplace="$module" -require="$module@${version:?set version}"
go mod download "$module"
go list -mod=readonly -m -json "$module"
hf generate .
hf check .
go test -mod=readonly ./...
~~~

确认 `Version` 为目标版本且没有 `Replace`。默认订单应用可额外执行 `go run -mod=readonly . notify 42`，预期得到 `handled notify:42`。

回退时还原完整应用和原 CLI，重新生成并比对 `wired/manifest.json`，再执行测试与同一条验收命令。应用回退不会撤销数据库迁移、Redis 消息或已经提交的外部操作，这些数据变更需单独安排兼容与恢复。

## 从 src 布局迁移

主模块名仍为 `github.com/hyperf/hf`，CLI 和 Go 包已移到仓库根目录。原先导入 `github.com/hyperf/hf/src` 的代码改为导入 `github.com/hyperf/hf`，默认包名从 `bundle` 改为 `hf`，例如 `hf.Create`。以 HTTP 为例，旧版的 `github.com/hyperf/hf/src/web` 改为 `github.com/hyperf/hf/web`。Go 按导入路径区分类型。业务代码、生成代码和第三方组件混用两套路径时，依赖解析或类型检查可能失败。只查看 `go.mod` 或 `hf upgrade --plan` 的 `legacy` 字段无法确认包路径是否已迁移。

仍在维护旧项目时，请优先保留原来的 CLI 与依赖版本。要复现[旧布局基线](https://github.com/hyperf/hf/tree/605c4902d67394b73957589905a822fc78899ff1)，可以在应用和框架仓库外安装独立工具。

~~~sh
old_bin=$(mktemp -d)
GOBIN="$old_bin" GOWORK=off go install github.com/hyperf/hf/src/cmd/hf@605c4902d67394b73957589905a822fc78899ff1
"$old_bin/hf" version
~~~

1. 在独立副本中备份应用源码、生成清单、模块文件、随附运行时和原 CLI。用[按提交安装](#按提交安装)中的新入口安装目标版本的工具。在部署脚本和 CI 中同步更改 CLI 路径。
2. 只在应用自有源码、测试和组件配置中把 HF 包前缀 `github.com/hyperf/hf/src/` 改为 `github.com/hyperf/hf/`。检查第三方组件是否已支持相同版本。保留应用自己的目录和其他依赖的导入路径。
3. 固定模块项目在副本中将 `require` 更新为匹配的精确版本，并检查 `replace`。随附运行时项目用目标 CLI 按原预设和组件选项新建对照应用，核对本地改动后整体更新 `framework/`。不要将两代运行时合并到同一目录。
4. 在应用副本中设置 `GOWORK=off`。使用旧式切面包装时，先逐包运行 `hf weave`。运行 `hf generate .` 和 `hf check .`，核对生成物与模块变动，再运行 `go test -mod=readonly ./...`。使用编译期切面时改用 `hf go test ./...`。对照原应用的命令、路由和业务测试。

如果复用原安装目录，`go install` 会保留原来的 `.hf.previous`。更新时遇到旧入口提示，请先[核对并另存旧备份](cli.md#另存旧入口的备份)。

需要回退时，恢复配套的 CLI、应用代码、生成物、依赖文件及随附运行时，再用原工具复测。`hf update --rollback` 仅回退有兼容备份的 CLI。上面的独立安装不会创建该备份。

## 从旧模块迁移

旧模块 `github.com/hyperf/hyperf-go` 与新模块 `github.com/hyperf/hf` 在 Go 中具有不同的包标识。命令仍为 `hf`。在应用副本中完成以下操作，确认通过后再替换原应用。

1. 备份旧 CLI、应用源码、生成清单和模块文件。框架源码仓库可用 `git remote set-url origin https://github.com/hyperf/hf.git` 更新远端。
2. 同步更新自有代码、组件和测试的 import，以及 `go.mod` 的 require 和 replace。离线工程用新版 CLI 按原预设和原 `--with` 选项创建临时项目，核对并更新随附的 `framework/` 和它的 `go.mod`。固定模块工程使用上面解析的新版本。
3. 在应用根目录设置 `export GOWORK=off`。如果已有切面包装文件，先用新版 CLI 逐包运行 `hf weave`，例如 `hf weave ./modules/orders`。这能在装配前更新包装文件中的旧导入路径。
4. 依次执行 `hf generate .`、`hf check .` 和 `go test ./...`。检查 `go list -m all` 中是否仍有依赖引入旧模块。若存在，先同步升级该依赖再传递跨包类型。

## 检查环境

~~~sh
hf new --preset minimal checkapp example.org/checkapp
hf doctor checkapp
(cd checkapp && go test ./...)
~~~

出现 `assembly OK` 说明本地工具链可以读取应用、解析声明并比对生成结果。`doctor` 不会启动服务或连接数据库。业务配置是否有效，还要通过实际启动或应用测试验证。

## 常见问题

**提示目标目录已存在。** `hf new` 需要一个尚不存在的目录。先在原目录运行 `hf doctor .` 检查已有工程，或者给新应用换一个名称。

**Go 提示当前目录不属于工作区。** 在框架仓库外创建应用。若应用位于另一个已有 `go.work` 下，可以用 `GOWORK=off go test ./...` 单独测试应用模块。

**执行 `hf update --force` 后版本没变。** `--force` 会重新安装解析到的版本。若怀疑代理缓存滞后，按[直连复核主线版本](cli.md#直连复核主线版本)比较两次检查的 `target`。确认网络策略允许直连且要跟随主线时，运行下列命令。

~~~sh
hf update --channel main --direct
hf version
hf list
~~~

**运行 `./dist/app --help` 提示 `unknown command "--help"`。** 用 `type -a hf` 和 `hf version` 核对终端实际使用的工具。确认使用新版后，可在应用根目录运行 [`hf build --force .`](cli.md#覆盖构建)。如需保留旧产物或旧目录不符合覆盖条件，把 `dist/` 移到安全位置，再运行 `hf build .`。检查命令成功后再运行 `./dist/app --help`。直接执行 `go build` 不会加入这套[内置帮助、版本和路由查询](cli.md#查看应用帮助)。

**升级了 hf，应用仍找不到新的 API。** 默认应用的 `go.mod` 通过 `replace` 指向本地 `framework/`。更新命令行工具不会改动已经生成的应用。先在相邻目录用新版工具生成相同预设，核对运行时和依赖差异，更新应用的运行时后重新生成并执行测试。
