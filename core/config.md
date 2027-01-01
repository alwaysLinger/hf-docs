# 配置

[开发手册](../README.md) · [依赖注入](di.md) · [生命周期](lifecycle.md)

把组件的默认值写在 `ConfigProvider`，各环境的差异留给 JSON 文件和环境变量。字段固定时，建议把配置解码成结构体，在启动时检查类型和取值范围。需要按路径动态取值时，可注入 `*config.Repository`。

## 给组件声明默认值

邮件组件默认最多重试 3 次，间隔 250 毫秒。用 `hf new --preset minimal demo example.org/demo` 创建应用，在 `demo/modules/mailer/entry.go` 中写入以下代码。

`path=components.mailer` 把返回的整个对象放到指定路径。`//hyperf:options` 从同一路径读取配置并注入 `*Options`。

~~~go
package mailer

import (
	"context"
	"errors"
	"fmt"
	"time"
)

//hyperf:config 100 path=components.mailer
func ConfigProvider(ctx context.Context) (map[string]any, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return map[string]any{
		"limit": 3,
		"retry": map[string]any{"delay": "250ms"},
	}, nil
}

//hyperf:options components.mailer
type Options struct {
	Limit uint8 `config:"limit"`
	Retry Retry `config:"retry"`
}

type Retry struct {
	Delay time.Duration `config:"delay"`
}

var ErrRetryPolicy = errors.New("invalid mail retry policy")

func (o *Options) Validate() error {
	if o.Limit == 0 || o.Retry.Delay <= 0 {
		return ErrRetryPolicy
	}
	return nil
}

//hyperf:command mailer info
func Info(_ context.Context, _ []string, o *Options) (string, error) {
	return fmt.Sprintf("limit=%d retry=%s", o.Limit, o.Retry.Delay), nil
}
~~~

在应用根目录 `demo/` 运行。最小应用已经在 `modules/app/base.go` 启用 `profile`。

~~~sh
hf generate .
hf check .
hf explain 'options components.mailer'
go run . mailer info
HF_CFG__COMPONENTS__MAILER__LIMIT=5 go run . mailer info
~~~

在同一条命令前换用不同的环境变量，观察应用能否启动。

| `HF_CFG__COMPONENTS__MAILER__LIMIT` | 结果 |
| --- | --- |
| 未设置 | `limit=3 retry=250ms` |
| `5` | `limit=5 retry=250ms` |
| `256` | 超出 `uint8` 的范围，解码失败 |
| `0` | 类型正确，但不符合 `Validate` 中的重试规则，启动失败 |

## 选择配置提供器

顶层导出函数 `ConfigProvider` 可以自动发现。使用其他函数名时，在函数前加 `//hyperf:config`。根据配置来源选择签名。

| 签名 | 用法 |
| --- | --- |
| `func() map[string]any` | 返回静态默认值 |
| `func() (map[string]any, error)` | 加载失败时终止启动 |
| `func(context.Context) (map[string]any, error)` | 调用外部配置源时传播启动期限和取消信号 |

`path=` 可以放在任一签名的配置声明中。省略时将返回对象合并到根。路径最多 32 段，各段使用小写 `snake_case`，以英文字母开头。顶层的 `dependencies`、`commands`、`aspects`、`listeners`、`annotations` 和 `publish` 属于保留键。服务、命令和监听器请用对应的 Go 声明注册。

优先级默认为 `0`，数值越大越早执行。优先级相同时依次按包导入路径、文件名和文件内的声明顺序执行。

多个提供器返回相同的键时，对象递归合并，列表依次追加，重复标量收集成列表。例如两个提供器先后给出 `limit=3` 和 `limit=5`，结果是 `[3,5]`，无法直接解码为整数。要把重试次数改成 5，请使用环境配置覆盖默认值。

当前生成器在运行时支持 `kernel.BuildContext` 时提供 `wired.BuildContext(ctx)`。应用可以传入有期限的启动上下文，`wired.Build()` 仍可直接使用。加载器按顺序执行，遇到错误即终止。提供器应主动响应取消并释放临时资源。返回错误的诊断隐藏原错误文本，调用方仍可用 `errors.Is` 或 `errors.As` 识别原因。启动上下文的有效期见[生命周期](lifecycle.md)。

### 单独验证配置挂载

生成器用 [`config/provider`](../api/go/configuration.md#configprovider) 合并默认值。包名仍是 `provider`。同一文件也要使用 [`di.Provider`](../api/go/configuration.md#di) 注册服务时，可以给配置包取别名 `configprovider`。组装服务和加载配置各有自己的入口。

要单独检查一个提供器的挂载位置，把以下测试保存为应用根目录的 `config_mount_test.go`。测试直接调用装配函数，不需要启动服务。

~~~go
package main

import (
	"context"
	"testing"

	"github.com/hyperf/hf/config"
	configprovider "github.com/hyperf/hf/config/provider"
)

func TestConfigMount(t *testing.T) {
	values, err := configprovider.AssembleContext(t.Context(), configprovider.Component{
		Name: "mailer",
		Path: "shop.mailer",
		Load: func(context.Context) (map[string]any, error) {
			return map[string]any{"limit": 3}, nil
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	if got := config.New(values).Get("shop.mailer.limit", 0); got != 3 {
		t.Fatalf("limit = %v, want 3", got)
	}
}
~~~

运行 `GOWORK=off go test -count=1 config_mount_test.go`，应看到 `ok`。`Name` 用于标识提供器，`Path` 决定值的挂载位置。若遇到缺少配置装配包的错误，先[核对 CLI 与运行时](../quick-start/install.md#匹配工具与运行时)，保留 `//hyperf:component` 声明及相应的空白导入。

## 按环境覆盖配置

在一个本地配置提供器上写 `//hyperf:config profile`，即可启用环境配置。可以同时指定优先级和挂载路径。每个应用只允许一处声明 `profile`，外部组件不能代为启用。未启用时，装配器只加载 Go 提供器的默认值，内核仍读取专用运行参数。

使用自定义目录时，先[核对配置与密钥目录](../quick-start/cli.md#核对应用使用的配置目录)，再运行诊断和构建。

配置按下表从上到下加载。默认目录为 `config/`，默认环境为 `local`，可用 `HF_CONFIG_DIR` 和 `HF_ENV` 分别指定。

| 来源 | 生效规则 |
| --- | --- |
| Go 配置提供器 | 按优先级合并默认值 |
| `app.json` | 提供整个应用的通用配置。文件必需，无额外设置可写 `{}` |
| `components/<挂载路径>.json` | 按当前装配清单读取已发布的[组件配置](components.md)，文件可省略 |
| `<环境名>.json` | 覆盖当前环境的设置。文件必需，无额外设置可写 `{}` |
| `HF_CFG__` 环境变量 | 覆盖已有标量。路径各段转为大写，用双下划线连接 |
| `hf_deployment.secret_files` | 从 `HF_SECRETS_DIR` 指定的绝对路径读取挂载密钥，每个键只允许一个来源 |
| 内核运行参数 | 优先使用 `HF_HTTP_ADDR`、`HF_HTTP_MAX_JSON_BYTES`、`HF_SHUTDOWN_GRACE`。`serve HOST:PORT` 只改变本次监听地址 |

例如在 `config/local.json` 的根对象中加入以下 `components` 配置，保留原有其他键。

~~~json
{
  "components": {
    "mailer": {"retry": {"delay": "1s"}}
  }
}
~~~

重新运行 `go run . mailer info`，会看到 `limit=3 retry=1s`。这里只改了间隔，重试次数保留原值。JSON 文件之间递归合并对象，其他值整体替换。显式的 `null` 会保留键并把值设为 `nil`。修改文件后重启应用才能生效。

配置文件必须是 UTF-8 常规文件，每个不超过 1 MiB。根值为对象，各层键名使用小写 `snake_case`，不得重复。环境名以小写字母开头，只能包含小写字母、数字、下划线和连字符，最长 64 个字符，且不能使用 `app`。

`HF_CFG__` 变量按原值的类型解析。布尔值只接受 `true` 或 `false`，整数使用规范十进制。加载器忽略未知变量，不会覆盖数组及其元素、对象或 `null`，也不会自动读取 `.env`。

挂载密钥时，先把对应的配置值设为空字符串。例如，配置路径 `mailer.token` 对应文件 `$HF_SECRETS_DIR/mailer.token`。每个路径只能登记一次，也不能同时设置 `HF_CFG__MAILER__TOKEN`，即使环境变量的值为空也会报错。启用 `hf_deployment` 时还要配置 `drain_delay` 和 `termination_grace`，参见[关闭时间预算](lifecycle.md#关闭时间预算)。请勿把凭据写进源码、配置仓库或日志。

## 读取和校验配置

`//hyperf:options` 将配置解码成容器共享的只读快照。结构体须显式声明导出字段，每个字段都需要唯一的 `config` 标签。嵌套对象对应嵌套结构体，字段全部必填。缺少字段、未知键、`null`、匿名嵌入和未导出字段都会导致解码失败。

支持字符串、布尔值、整数、有限浮点数和 `time.Duration`。整数检查目标位宽，不会自动把数字字符串或浮点数转成整数。时长使用 `time.Duration` 或能被 `time.ParseDuration` 解析的字符串。指针、接口、切片、数组和映射字段需要自行读取和转换。

解码完成后会调用顶层指针的 `Validate() error`。可用 `errors.Is(err, config.ErrInvalidOptions)` 识别配置错误，用 `errors.As` 读取 `*config.OptionsError` 的 `Path` 和 `Reason`。自定义错误标记也可以用 `errors.Is(err, ErrRetryPolicy)` 检查。

需要按路径取值时，在构造函数或入口注入 `repo *config.Repository`。例如，`repo.Get("components.mailer.limit", 3)` 只在路径缺失时返回 `3`。键存在且值为 `nil` 时，返回的仍是 `nil`。可用 `repo.Has("components.mailer.limit")` 检查路径是否存在。

`repo.Set` 更新的是当前仓库，已经注入的结构体保留原值。要取得新的快照，请调用 `config.Decode[Options](repo, "components.mailer")`。

`hf generate` 和 `hf check` 只检查装配。`hf doctor` 可预检部署文件和运行参数，不会执行提供器、构造器或自定义校验。部署前应使用目标环境的实际配置启动应用。

## 动态更新业务配置

如果缓存策略需要在运行中调整，让应用独占一个配置根，例如 `policy`。在首次拉取前用 `config.CheckMounts` 检查它与其他组件的挂载路径，确认 `repo.Has("policy")` 为假。只有这个配置源可以写入该根，其他根沿用启动时的配置。

在 `configcenter.NewWithHistory` 的回调里先用 `config.ParseProfile` 解析候选，再做业务校验。这个解析器只接受 1 MiB 以内的 JSON 对象，拒绝重复键、尾随内容和带点的键。若所有字段都必填，可在临时仓库中调用 `config.Decode[T]`。不要先改运行中的仓库再验证。

以下[缓存策略示例](https://github.com/hyperf/hf/blob/main/configcenter/repository_test.go)允许用空对象清空策略。非空对象必须包含正整数 `ttl`，可选的 `flag` 接受布尔值或 `null`。校验通过后调用一次 `repo.Set("policy", next)`。每个请求只读一次整棵子树。

~~~go
policy := repo.Get("policy", nil).(map[string]any)
enabled := policy["flag"] == true
~~~

| 依次收到的内容 | 业务读到的结果 |
| --- | --- |
| `{"ttl":10,"flag":true}` | 有效期为 10，开启缓存 |
| `{"ttl":-1}` | 拒绝，保留上一份有效策略 |
| `{"ttl":20}` | 有效期为 20，旧的 `flag` 消失，关闭缓存 |
| `{"ttl":30,"flag":null}` | `repo.Has("policy.flag")` 为真，值为 `nil` |
| `{}` | `policy` 仍存在，内部没有字段 |

如果只更新 `policy.ttl`，旧的 `flag` 会保留。多次调用 `Get` 可能跨越两个版本，仓库与 `center.Current()` 也可能在不同时间更新。整棵替换不会重建已注入的选项或连接池。

启动时先调用 `Refresh(ctx)`，失败就停止启动。成功后再由应用启动 `Run`，它会立即刷新一次。退出时取消上下文并等待循环结束。回调一旦完成替换，即使此时收到取消信号，也应返回成功，让中心记录已生效的版本。取源失败或拒绝候选时保留旧值，只记录错误类别，不输出配置原文。

在 HF 主线源码根目录执行以下命令，无需外部服务。

~~~sh
GOWORK=off GOTOOLCHAIN=local go test -race -count=1 -v ./configcenter -run '^(Example|TestCenterRepository)$'
~~~

确认 `Example` 和五个子测试通过。示例校验输出为 `cache enabled true`，测试还会检查启动失败、并发读取、取消和[本地回退与恢复](../api/go/configuration.md#configcenter)。

## 一起应用多份 JSON 配置

需要让两份配置一起生效时，用 `configcenter.GroupJSON` 给每份配置指定别名，把返回的源交给同一个 `Center`。例如，新旧两套规则都有 `timeout`，应用分别读取 `application.timeout` 和 `previous.timeout`，不用决定哪个同名字段覆盖另一个。

以下示例使用当前主线的 HF 应用。在应用内新建空目录，进入该目录并将代码保存为 `main.go`。先用两个本地文件验证读取和挂载。

~~~go
package main

import (
	"context"
	"fmt"

	"github.com/hyperf/hf/config"
	"github.com/hyperf/hf/configcenter"
)

func main() {
	group, err := configcenter.GroupJSON(
		configcenter.JSONPart{Name: "application", Source: configcenter.File{Path: "current.json"}},
		configcenter.JSONPart{Name: "previous", Source: configcenter.File{Path: "previous.json"}},
	)
	if err != nil {
		panic(err)
	}
	repo := config.New(nil)
	center, err := configcenter.NewWithHistory(group, func(_ context.Context, s configcenter.Snapshot) error {
		values, err := config.ParseProfile(s.Data)
		if err != nil {
			return err
		}
		repo.Set("rules", values)
		return nil
	}, 4)
	if err != nil {
		panic(err)
	}
	if _, err := center.Refresh(context.Background()); err != nil {
		panic("cannot load rules")
	}
	rules := repo.Get("rules", nil).(map[string]any)
	fmt.Println(len(rules), "partitions")
}
~~~

~~~sh
printf '%s\n' '{"timeout":"100"}' > current.json
printf '%s\n' '{"timeout":"50"}' > previous.json
go run .
~~~

预期输出为 `2 partitions`。此时 `rules` 下两个分区的 `timeout` 分别是字符串 `"100"` 和 `"50"`。示例只校验配置档格式，业务有字段或范围约束时，按[单根更新](#动态更新业务配置)在写入前增加校验。

接入 Nacos 时，把两个 `File` 分别换成指定各自 `DataID`、`Group` 和可选 `Tenant` 的 `configcenter.Nacos`。接入 Apollo 时，为两个 `configcenter.Apollo` 分别指定 `AppID`、`Cluster` 和 `Namespace`。别名独立于远端名称。给远端刷新设置覆盖整轮请求的超时。

在同一个运行中的中心再次刷新时，任一项缺失、超时、返回非对象或整组校验失败，仓库和历史都保留上次成功的结果。发布空对象 `{}` 会清空相应分区并保留分区名。删除源文件会导致读取失败。重启示例会创建新中心，不能恢复上次进程的历史。

一次发布只能保证应用按整组替换。各源按别名依次读取，远端可能在两次请求之间变化。需要同一批次时，在每份配置中写入同一批次号，回调核对一致后再替换。详见[组合源的版本和大小限制](../api/go/configuration.md#组合多份-json-对象)。

## 等待 Apollo 配置变更

订单服务只订阅一个 Apollo 命名空间时，可用当前主线的 `RunApollo` 等待变更。先在应用目录运行 `go doc github.com/hyperf/hf/configcenter.Center.RunApollo`，确认实际依赖提供这个方法。多命名空间的组合源继续用 `Run` 定时读取。

下面的函数接收配置源、校验并替换订单策略的 `apply` 和运行服务的 `serve`。用 `context`、`errors`、`log`、`time` 和 `github.com/hyperf/hf/configcenter`。服务需要有效配置才能接单，所以先同步刷新一次，失败就返回。Apollo 的数字配置常以字符串返回，应在 `apply` 内按业务规则解析。

~~~go
func serveOrders(ctx context.Context, src configcenter.Apollo,
	apply func(context.Context, configcenter.Snapshot) error,
	serve func(context.Context, *configcenter.Center) error,
) error {
	center, err := configcenter.NewWithHistory(src, apply, 4)
	if err != nil {
		return err
	}
	if _, err := center.Refresh(ctx); err != nil {
		return err
	}

	poll, cancel := context.WithCancel(ctx)
	done := make(chan error, 1)
	go func() {
		done <- center.RunApollo(poll, time.Second, func(err error) {
			log.Printf("Apollo 刷新失败 (%T)", err)
		})
	}()
	err = serve(ctx, center)
	cancel()
	if pollErr := <-done; !errors.Is(pollErr, context.Canceled) {
		return errors.Join(err, pollErr)
	}
	return err
}
~~~

`RunApollo` 会先用已接受的版本再确认一次，版本和内容都没变就不会重复应用。随后等待通知。这里的一秒是失败、没有新通知或固定版本时的重试间隔。一次长轮询最长可等 65 秒，较短的客户端超时会提前中断等待。退出时先取消并等循环返回，再释放客户端。

若服务从 `v2` 回退到 `v1`，调用 `center.Rollback(ctx, "v2", "v1")`。此时即使等待中的请求收到通知，也不能覆盖固定的策略。排除故障后调用 `center.Resume(ctx, "v1")`，检查返回错误。恢复失败仍固定在 `v1`，成功后从原通知游标继续。详见[通知与版本的确认规则](../api/go/configuration.md#apollo-长轮询)。

在 HF 主线源码根目录验证通知重试、回退和退出，无需连接 Apollo。

~~~sh
GOWORK=off GOTOOLCHAIN=local go test -race -count=1 -v ./configcenter -run '^Test(ApolloPoll|RunApolloLifecycle)$'
~~~

确认 `rollback`、`manual`、`wait` 和 `backoff` 等子测试均通过。用真实服务联调时，可在回调中统计成功应用次数，连续发布一份不符合业务规则的配置和一份有效配置，确认只有后者增加计数。

## 从 etcd 前缀更新业务配置

商店在 `/shop/limit` 保存必需的下单上限，在 `/shop/banner` 保存可选的促销文案。应用每次刷新只调一次 [`Etcd.Prefix`](../api/go/configuration.md#etcd-前缀读取)，从同一份结果里按完整键取值。删除文案后，下一次刷新成功时，应用应同步清除旧文案。

| 远端操作 | 刷新后读到的 `shop` | 累计生效次数 |
| --- | --- | --- |
| 先写 `banner`，再写 `limit`，随后首次刷新 | `{"limit":10,"offer":"sale"}` | 1 |
| 写入未选中的键，或用相同内容重写 `limit` | `{"limit":10,"offer":"sale"}` | 1 |
| 删除 `banner` | `{"limit":10}` | 2 |
| 恢复 `banner` | `{"limit":10,"offer":"sale"}` | 3 |
| 删除必需的 `limit` | 刷新返回 `ErrNotFound`，保留上一份配置 | 3 |

删除较早写入的文案不会改变 `limit` 的修订号，取剩余键中最大的 `mod_revision` 会漏掉这次删除。用集群的全局修订号又会把无关写入算成变更。下面的[商店示例](https://github.com/hyperf/hf/blob/main/configcenter/etcd_mapping_test.go)用 `SourceFunc` 先挑选并验证字段，再对即将提交的 JSON 字节计算版本。

~~~go
type shopField struct {
	key, name string
	required  bool
}

func shopSource(e configcenter.Etcd, prefix string, fields ...shopField) (configcenter.Source, error) {
	if prefix == "" || len(fields) == 0 {
		return nil, configcenter.ErrInvalid
	}
	fields = slices.Clone(fields)
	names := make([]string, len(fields))
	for i, f := range fields {
		if !strings.HasPrefix(f.key, prefix) || strings.Contains(f.name, ".") {
			return nil, configcenter.ErrInvalid
		}
		names[i] = "shop." + f.name
	}
	if config.CheckMounts(names...) != nil {
		return nil, configcenter.ErrInvalid
	}

	return configcenter.SourceFunc(func(ctx context.Context) (configcenter.Snapshot, error) {
		rows, err := e.Prefix(ctx, prefix)
		if err != nil {
			return configcenter.Snapshot{}, err
		}
		next := make(map[string]json.RawMessage)
		for _, f := range fields {
			row, ok := rows[f.key]
			if !ok {
				if f.required {
					return configcenter.Snapshot{}, configcenter.ErrNotFound
				}
				continue
			}
			if !utf8.Valid(row.Data) || !json.Valid(row.Data) {
				return configcenter.Snapshot{}, configcenter.ErrInvalid
			}
			next[f.name] = row.Data
		}
		// Marshal sorts map keys. Only the selected content identifies a release.
		data, err := json.Marshal(next)
		if err != nil || len(data) > 1<<20 {
			return configcenter.Snapshot{}, configcenter.ErrInvalid
		}
		if err := ctx.Err(); err != nil {
			return configcenter.Snapshot{}, err
		}
		return configcenter.Snapshot{Version: fmt.Sprintf("%x", sha256.Sum256(data)), Data: data}, nil
	}), nil
}
~~~

`shopField` 和 `shopSource` 都由应用定义。指定完整键、单层别名和必需标记，别名遵循配置仓库的小写蛇形命名规则，不允许重名或带点。初始化时可这样声明映射。

~~~go
src, err := shopSource(configcenter.Etcd{URL: endpoint}, "/shop/",
	shopField{"/shop/banner", "offer", false},
	shopField{"/shop/limit", "limit", true},
)
if err != nil {
	return err
}
~~~

把 `src` 交给 `configcenter.NewWithHistory`。回调先用 `config.ParseProfile` 解析整份快照，确认 `limit` 是正整数且存在的 `offer` 是字符串，再一次调用 `repo.Set("shop", next)` 替换整个根。逐个写入新字段会留下已删除的文案。每个请求只取一次 `repo.Get("shop", nil)`，避免跨版本读取。首次刷新失败时停止启动。

只有完整范围才能参与映射。全部字段都可选时，空范围可以生成 `{}`。示例限制输出为 1 MiB。外层别名按顺序编码，返回行的顺序不影响版本。`json.RawMessage` 保留数值表示，若改用嵌套 JSON，内部对象的键顺序变化也可能改变版本。

### 在独立应用中运行

在 HF 主线源码根目录运行以下命令。它会在临时目录创建应用，并用本地 HTTP 服务检查每轮只有一次范围请求。

~~~sh
work=$(mktemp -d)
GOWORK=off GOTOOLCHAIN=local go build -o "$work/hf" ./cmd/hf
"$work/hf" new "$work/shop" example.org/shop
mkdir "$work/shop/policy"
cp configcenter/etcd_mapping_test.go "$work/shop/policy/"
(cd "$work/shop" && GOWORK=off GOTOOLCHAIN=local go test -race -count=1 -v ./policy)
~~~

确认 `TestEtcdMapping` 的 `refresh`、`invalid`、`empty` 和 `cancel` 均通过。在 Linux amd64 上还可从框架根目录运行 `bash .github/checks/services/registry-config.sh`，用独立的 etcd 3.5.21 实例验证。检查 `TestLiveEtcdMapping` 通过，删除前后的最大修订号相同。加上本地回退和恢复，回调成功生效五次。

## 设置受管 HTTP 时限

`kernel.RunContext` 启动的 HTTP 服务会在 Boot 后确定以下网络时限。配置文件用 Go 时长字符串，Go 提供器也可用 `time.Duration`。负值和缺少单位的非零数字会使启动失败。设为 `"0s"` 可单独关闭一项。请求头另有 5 秒上限。

| 配置键 | 默认值 | 计时范围 |
| --- | --- | --- |
| `http.read_timeout` | `30s` | 读取请求头和正文的总时间 |
| `http.write_timeout` | `60s` | 从读完请求头到写出响应，包含等待正文与处理业务的时间 |
| `http.idle_timeout` | `90s` | 保活连接等待下一个请求的时间。关闭后不会沿用读取时限 |

允许上传持续两分钟并预留一分钟处理和响应时间时，可在启用配置文件的应用中，将以下键合并进 `config/local.json`。保留已有 `http` 字段。

~~~json
{
  "http": {
    "read_timeout": "2m",
    "write_timeout": "3m",
    "idle_timeout": "90s"
  }
}
~~~

执行 `hf check .`，重启应用后用正常 JSON 请求和预期时长的上传分别验证。若文件中已有上述字符串键，可用 `HF_CFG__HTTP__READ_TIMEOUT=150s` 覆盖读取时限。单独增加字节上限无法延长读写时间。

这些时限作用于监听器上的所有路由。流式响应宜放在独立的监听器上，显式关闭写入时限，并为每个流管理取消和空闲期限。网络超时无法强行停止仍在计算的处理器，也无法判断写操作是否已提交。

受管服务由 `kernel` 将上述配置传给 [`httpserver.ServeWithTimeouts`](../api/go/application.md#httpserver)。自建服务使用同一函数时，需显式传入 `httpserver.HTTPTimeouts`，各字段为零表示关闭对应时限。直接使用 `httpserver.Serve` 只设置 5 秒请求头时限。
