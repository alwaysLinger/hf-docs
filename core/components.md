# 组件开发

[开发手册](../README.md) · [配置](config.md) · [依赖注入](di.md) · [切面](aop.md)

组件把默认配置、服务和调用入口组织在一起。根据项目现状选择接入方式。

| 场景 | 从哪里开始 |
| --- | --- |
| 新应用需要数据库、队列或监控 | 用 [`hf new --with`](#使用内置组件) 选择内置组件 |
| 业务代码只在当前应用使用 | [生成本地组件](#生成本地组件)，直接维护 `modules/` 下的源码 |
| 已有应用需要第三方包 | 先[预览变更](#预览组件变更)，再[安装指定版本](#安装带版本的第三方组件)。已能导入的包可以[直接注册](#注册已可导入的-go-包) |
| 多个应用要共用一个组件 | [编写独立组件](#编写可安装的独立组件)，声明兼容版本和[组件依赖](#声明组件依赖) |

## 使用内置组件

用当前源码版本的 `hf` 创建结算服务。这里选择 MySQL 连接池、队列、Sentry 和 Prometheus。

~~~sh
hf new --with sentry,database,queue,metrics checkout example.org/checkout
cd checkout
hf component list
hf explain 'options queue'
hf check .
go test -mod=readonly ./...
~~~

`hf component list` 按包路径列出 `database`、`queue`、`redis`、`sentry`。列表中多出的 `redis` 是 `queue` 的依赖。`metrics` 由应用模板提供，因此不出现在外部包清单里。

应用启动和基础测试都不需要连接外部服务。要让 `/readyz` 检查通过，还需要可用的 MySQL 和 Redis。

| 选择项 | 可注入对象 | 配置路径和默认值 |
| --- | --- | --- |
| `database` | `*sql.DB`、[`*database.Router`](../data/database.md#配置读写池和建连回退) | `database.dsn`、`max_open=16`、`max_idle=4`、`lifetime=3m`、`idle_timeout=0s` |
| `redis` | `*redis.Client` | `redis.addr`、`password`、`prefix`、`db=0`、`dial_timeout=2s` |
| `queue-redis` 或 `queue` | `*queue.Registry`、`*redisstream.Driver` | `queue.group=registry`、`queue.idle=30s`，使用共享 Redis 客户端 |
| `sentry` | `*sentry.Integration` | `sentry.enabled=false`、`dsn`、`environment`、`release`、`capacity=256`、`logs=false`、`metrics=false`、`profile_labels=false` |

`database` 只提供 MySQL 连接能力。需要商品表和示例路由时，请选 `orm`。

`redis` 可以单独使用。修改 `queue.group` 只影响 `jobs publish` 和 `jobs work` 使用的普通注册任务流。持久化重试队列与示例 worker 各用自己的流。

只用注册表时选 `queue-core`，注册表由应用提供。选 `queue-redis` 时，`components/queue` 同时提供注册表和驱动，并引入 `components/redis`。若再选 `cache-store`，缓存和队列共享同一个客户端。可在 `wired/manifest.json` 的 `construction` 中核对 `components/redis.OpenClient` 只出现一次。用[骨架选项表](../quick-start/cli.md#单独选择缓存队列和调度)区分模板入口和外部组件。

### 修改配置

要把 MySQL 最大连接数调到 24，可设置 `HF_CFG__DATABASE__MAX_OPEN=24`。同理，`HF_CFG__REDIS__DIAL_TIMEOUT=750ms` 调整 Redis 连接超时，`HF_CFG__QUEUE__GROUP=checkout` 更改消费组。环境变量会覆盖文件里的同名设置，完整顺序见[按环境覆盖配置](config.md#按环境覆盖配置)。

字段名或类型有误都会导致启动失败。请把业务配置放在单独的命名空间，生产环境的数据库和 Redis 凭据通过挂载文件提供。

Redis 还支持 [ACL、命令重试和连接池](../data/cache.md#控制重试与连接池)。集群请使用[独立入口](../data/cache.md#使用-redis-cluster)。

Sentry 默认关闭，此时 `Integration.Client` 为空。要启用它，设置 `HF_CFG__SENTRY__ENABLED=true` 和项目公开 DSN，并指定部署环境和版本。日志与指标可以分别开启。若同时选择了 `metrics`，两者共用一个录制器。关闭远程上报后仍可访问 `/metrics`。详见 [Sentry](../services/sentry.md)。

## 生成本地组件

另用 `hf new --preset minimal demo example.org/demo` 创建应用，进入 `demo/` 后执行以下命令。

~~~sh
hf make component welcome
hf explain 'component welcome'
go run . component welcome 42
~~~

命令返回 `welcome:42`。再运行 `go run . serve 127.0.0.1:9501`，从另一个终端访问 `http://127.0.0.1:9501/components/welcome/42`。两个入口调用同一个服务，因此响应正文也是 `welcome:42`。

打开 `modules/component_welcome/entry.go`，按对象的生命周期看这两个入口如何共用代码。

| 时机 | 执行过程 |
| --- | --- |
| 应用启动 | `ConfigProvider` 给出长度上限，`NewPolicy` 检查配置，`Register` 注册启停钩子。`NewService` 将实现绑定到 `Renderer` 接口 |
| 每次请求或命令开始 | `NewInvocation` 创建独立的输入对象，共享服务不保留调用者数据 |
| 处理输入 | `Show` 和 `Run` 都调用 `Render`。生成的包装方法先执行 `guard`，通过后再调用 `render` |

输入超过默认上限（64 个 Unicode 码点）时，HTTP 入口返回 422，命令返回错误。修改业务逻辑请编辑 `entry.go`。变更绑定、配置声明或切面后，运行 `hf generate .` 和 `hf check .`。

## 预览组件变更

先在应用中运行 `hf check .` 确认装配有效。按组件的注册状态选择一条命令，并换成实际的包路径和版本。

~~~sh
# 组件尚未注册，预览安装
hf component install --dry-run example.org/addons/audit@v1.2.3

# 组件已由工具注册，预览移除并输出 JSON
hf component remove --dry-run --json example.org/addons/audit
~~~

预览从当前目录或命令末尾指定的 `DIR` 向上查找最近的 Go 模块。工具把应用复制到私有临时目录，在副本中完成安装或移除并复查装配。原项目和部署产物保持不变。预览不会启动服务、执行应用命令或输出配置值。

| 输出项 | 核对内容 |
| --- | --- |
| `file` | 内容有变化的文件，相对于项目根目录列出 |
| `module` | `go.mod` 中的版本变化，包括新增的间接依赖 |
| `component` | 注册变化和保留项。`via` 标识最先发现该依赖的上级组件。若还有其他引用，移除一个入口后组件仍会保留 |
| `command` | 新增或移除的应用命令，以及帮助信息的改动 |
| `entry` | HTTP、命令、RPC 或任务入口的处理函数、依赖来源与生命周期变化。按[入口依赖](di.md#核对入口依赖)检查改动前后的符号和模块 |
| `config` | 保留的 `config/components/*.json`。与发布模板的字节不一致就标记 `differs`，只改格式也会触发 |

带版本的替换会显示实际模块路径和版本。`unknown` 表示工具无法核实版本。预览不会锁定依赖。正式安装或移除前，复核版本及本地修改，并在项目根目录运行命令或显式指定根目录。

脚本中先检查退出状态。成功时从 `--json` 结果读取 `data.framework`、`data.target`、`data.changes` 和 `data.notes`。退出状态非零时，查看 `error.code` 和 `error.hint`。`component_version_conflict` 可能表示版本不可用、存在替换、框架版本会变动或超出组件声明的范围。`modified_registration` 表示移除会影响本地改动。

<details>
<summary>预览会复制哪些文件，如何清理临时目录</summary>

预览用单模块模式执行 Go 命令，可能访问模块代理并更新外部缓存。临时目录和 Go 缓存应放在项目外。相对 `replace` 若指向项目外，复制后可能解析到错误位置，预览会拒绝这种布局。可在独立副本中调整路径后再验证。

临时副本排除根目录的 `.git/`、`dist/`、`config/`、`secrets/`，以及项目内由 `HF_CONFIG_DIR`、`HF_SECRETS_DIR` 指定的目录和各层的 `.env`、`.env.*`。已发布的组件配置只在原目录读取、比对。为了支持 `go:embed`，其他普通文件会一起复制。请将私密文件放进排除目录，不要嵌入运行时配置。副本不接受符号链接和特殊文件。

按 Ctrl+C 后，工具会等待当前子命令退出并清理副本。若收到 `preview_cleanup` 或进程被强制终止，请检查系统临时目录中本次留下的 `hf-preview-*`。

</details>

## 安装带版本的第三方组件

应用已经通过 Go 模块固定框架版本时，在应用根目录执行下列命令。请把示例路径和版本换成你信任且能通过 Go 模块代理下载的组件。

~~~sh
hf component install example.org/addons/audit@v1.2.3
hf component check
hf component publish example.org/addons/audit
hf doctor .
go test ./...
~~~

`install` 接受精确包路径和规范版本号，可以安装模块下的子包。它在单模块模式下解析依赖，拒绝目标包被替换、版本漂移或框架版本意外变化。安装会更新 `go.mod`、`go.sum`、组件注册文件和装配结果。提交前核对这些改动。本地 `replace` 引入的包请改用 [`add`](#注册已可导入的-go-包)。

`check` 校验装配及直接、间接组件的框架版本范围。看到 `range=undeclared`，说明作者未声明兼容区间，工具只检查装配能否成立。如果框架本身通过本地路径替换，工具无法核实其版本，也就无法验证组件的版本上下界。

需要修改组件的静态配置时再运行 `publish`。应用须启用 `profile` 并注册该组件。命令从编译期常量导出 JSON，不启动应用，也不执行配置提供器。它只在当前项目创建 `config/components/<挂载路径>.json`，遇到已有文件会停止。部署时若使用 `HF_CONFIG_DIR`，记得把这些文件一起部署。

例如，在本章开头创建的 `checkout/` 中发布 Sentry 模板。

~~~sh
hf component publish github.com/hyperf/hf/components/sentry
hf doctor .
~~~

可在 `config/components/sentry.json` 中修改容量或日志开关。该文件优先于组件默认值和 `app.json`，环境文件和环境变量仍可覆盖它。模板不含凭据，DSN 在部署时另行传入。生产密钥仍按原有规则挂载。

## 编写可安装的独立组件

假设模块名为 `example.org/addons`，在 `audit/audit.go` 中定义组件，应用就能通过 `example.org/addons/audit` 导入它。在模块中声明实际依赖，导出配置提供器和需要共享的服务构造函数。

这个审计组件把配置挂到 `components.audit`。应用安装后，先运行 `go run . audit limit` 查看默认值，再发布模板并重新运行，比较两次结果。

~~~go
package audit

import (
    "context"
    "strconv"
)

const HFMinVersion = "v0.1.0-beta.1"
const HFBeforeVersion = "v0.2.0"
const HFConfigTemplate = `{"limit":10}`

//hyperf:config path=components.audit
func ConfigProvider() map[string]any {
    return map[string]any{"limit": 5}
}

//hyperf:options components.audit
type Options struct {
    Limit int `config:"limit"`
}

//hyperf:command audit limit
func Limit(_ context.Context, _ []string, opts *Options) (string, error) {
    return strconv.Itoa(opts.Limit), nil
}
~~~

没有其他覆盖时，命令第一次输出 `5`。发布模板后，应用从 `config/components/components.audit.json` 读取 `{"limit":10}`，第二次输出 `10`。文件名保留挂载路径中的点，文件内只写该路径下的对象。

三个常量都可省略。兼容范围包含 `HFMinVersion`，不含 `HFBeforeVersion`。示例要求 `v0.1.0-beta.1 ≤ HF < v0.2.0`。版本按 Go 语义化版本比较，请填写实际验证过的范围。

声明 `HFConfigTemplate` 时，`ConfigProvider` 必须指定非空挂载路径，运行时必须支持加载组件配置。不同组件的模板路径不能相同或互相包含。模板和部署文件都拒绝重复键。请将令牌、DSN、密码和环境专属值留在模板之外。

## 注册已可导入的 Go 包

先通过 Go 模块依赖使应用能够导入组件包。组件位于同一代码库的其他模块时，也可以在开发环境通过指向本地目录的 `replace` 引入。下面以 `example.org/acme/audit` 代指实际可导入的包路径。

~~~sh
hf component add example.org/acme/audit
hf component list
hf inspect .
go test ./...
~~~

`add` 写入一个带标记的空白导入并重新装配。`list` 列出显式引入的外部组件及其声明的依赖。应用 `modules/` 下的本地业务包会自动进入装配，无需重复导入。

移除时先检查还有哪些入口依赖该包，调整相关注入和调用，再执行 `hf component remove example.org/acme/audit`。工具只移除自己生成且未经修改的导入文件，保留配置与 Go 模块记录。没有其他组件引用时，应用会忽略该配置。确认不再使用后，可手动清理配置、运行 `go mod tidy` 并重跑测试。

使用编译期切面时，分别核对组件入口是否已装配、目标符号是否属于应用模块。参阅[确定切面的目标模块](aop.md#102-确定切面的目标模块)。请实际运行消费应用的构建产物，确认业务输出符合预期。

## 声明组件依赖

在组件包的独立空白导入上方标记依赖。下面的声明让依赖 Redis 客户端的构造函数可以直接接收 `*redis.Client`。

~~~go
//hyperf:component
import _ "github.com/hyperf/hf/components/redis"
~~~

生成器从应用 `modules/` 里标记了 `//hyperf:component` 的导入开始，沿同类标记递归查找依赖。它只检查本次 Go 构建选用的包版本和文件，普通导入不会触发发现。每个组件都要导出 `ConfigProvider`，只有应用可以启用 `profile`。

两个组件都依赖 Redis 时，生成器只装配一次 Redis。移除其中一个组件，清单中仍会保留 Redis。应用自己重复标记同一个包则会报错。手写和应用模板中的导入标记由应用维护，`hf component remove` 只删除工具生成的直接引用。调整标记后运行 `hf generate .` 和 `hf check .`。

通过 `hf component add` 注册时，应用要能导入所选包。工具只装配包内声明的服务，应用模板专有的路由和命令要自行接入。例如，为 Sentry 启用 HTTP 入口，需要把 `i.Middleware(false)` 放入现有中间件链。

随附框架只包含创建应用时选中的内置包。固定旧版本时，原有选项沿用原构造方式。选用新增组件前，先确认该版本已包含对应的包。
