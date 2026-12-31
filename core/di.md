# 依赖注入

[开发手册](../README.md) · [配置](config.md) · [调用上下文](context.md) · [生命周期](lifecycle.md)

依赖关系写在构造函数、字段和入口参数中。`hf generate` 检查 Go 类型，按依赖顺序生成容器注册代码。先确定哪些对象可以共享，再选[对象的有效期](#选择对象的有效期)。例如，连接池可供多个请求共用，用户身份和事务应留在[本次调用](context.md)内。

## 用构造函数注入依赖

如果服务同时依赖 `Store` 接口和它的实现 `*Local`，容器会创建几个对象？用 `hf new --preset minimal demo example.org/demo` 创建应用，在 `demo/modules/storage/entry.go` 中加入以下命令，直接比较两个字段。

~~~go
package storage

import (
	"context"
	"strconv"
)

type Defaults struct{ Initial string }

func NewDefaults() *Defaults { return &Defaults{Initial: "empty"} }

type Store interface{ Read() string }
type Local struct{ Value string }

func (s *Local) Read() string { return s.Value }

//hyperf:bind Store
func NewLocal(d *Defaults) *Local { return &Local{Value: d.Initial} }

//hyperf:inject
type Reader struct {
	Service  Store  `hf:"inject"`
	Concrete *Local `hf:"inject"`
	Label    string
}

//hyperf:command store shared
func Shared(_ context.Context, _ []string, r *Reader) (string, error) {
	return strconv.FormatBool(r.Service == r.Concrete), nil
}
~~~

在应用根目录 `demo/` 执行。

~~~sh
hf generate .
hf check .
hf explain 'store shared'
go run . store shared
~~~

命令返回 `true`，两个字段指向同一个 `*Local`。`NewDefaults` 提供 `*Defaults`，`NewLocal` 用它构造 `*Local`。装配器把这个实例同时填入 `Reader.Service` 和 `Reader.Concrete`，未标记的 `Label` 保留空字符串。调用命令时，框架传入已组装好的 `*Reader`。

## 注册工厂和资源

`modules/` 下的包及通过 `//hyperf:component` 显式引入的组件参与装配。导出的 `NewT` 返回同名类型的指针时可以省略声明。其他名称的工厂可以在函数前写 `//hyperf:provide`，例如 `//hyperf:provide 20` 还指定了优先级。工厂可以接收多个依赖，支持以下返回形式。

| 返回形式 | 适用场景 | 资源归属 |
| --- | --- | --- |
| `*T` | 组合现有服务 | 由已有依赖管理各自的资源 |
| `(*T, error)` | 读取并校验配置 | 失败时由工厂处理尚未移交的资源 |
| `(*T, func() error, error)` | 连接、文件、客户端 | 凡返回非空释放函数，容器负责调用，包括本次获取失败的情况 |

在 `modules/storage/file.go` 中注册一个延迟打开文件的工厂。示例读取 `config/app.json`，可替换为应用实际使用的路径。

~~~go
package storage

import (
	"context"
	"os"
	"strconv"

	"github.com/hyperf/hf/di"
)

//hyperf:provide lazy
func OpenCatalog() (*os.File, func() error, error) {
	f, err := os.Open("config/app.json")
	if err != nil {
		return nil, nil, err
	}
	return f, f.Close, nil
}

//hyperf:command store size
func Size(_ context.Context, _ []string, files *di.Lazy[*os.File]) (string, error) {
	f, err := files.Get()
	if err != nil {
		return "", err
	}
	info, err := f.Stat()
	if err != nil {
		return "", err
	}
	return strconv.FormatInt(info.Size(), 10), nil
}
~~~

重新运行 `hf generate .`，再执行 `go run . store size` 查看文件字节数。`files.Get()` 会缓存第一次调用的结果，包括构造错误。

不要直接关闭共享文件。应用结束后，容器按资源获取的逆序清理。即使某个释放函数返回错误或发生 `panic(error)`，容器仍会继续清理其余资源。调用方可用 `errors.Is` 查找原始错误。

## 绑定接口和选择实现

把 `//hyperf:bind Store` 写在返回具体实现的工厂上。装配器检查具体类型是否实现 `Store`。接口须由当前包导出、非泛型且至少有一个方法，也可使用指向这类接口的公开别名。

| 绑定方式 | 启动时调用 `NewLocal` 的次数 | 示例的输出 |
| --- | --- | --- |
| `//hyperf:bind Store` | 一次，接口和具体类型共享实例 | `true` |
| `//hyperf:bind Store separate` | 两次，分别缓存接口和具体类型的实例 | `false` |

修改声明后，重新生成装配并运行 `go run . store shared` 即可验证。`separate` 下，两个实例仍共享 `*Defaults`。如果工厂主动返回同一指针，两个缓存也会指向同一个对象。连接池等需要共享的资源建议保留默认绑定。

只有类型精确匹配 `Store` 这个独立接口键的参数和字段才会取得独立实例。另一个具名接口即使方法集完全相同，也不会因此共用这个键。

显式绑定优先。接口没有显式绑定时，装配器从可赋值的候选对象中选择优先级最高的一项，默认优先级为 `0`。最高优先级相同时会报歧义，可显式绑定接口或调整 `provide` 优先级。同一具体类型存在多个工厂时会报重复绑定。

## 声明字段注入

若服务只组合已有依赖，将 `//hyperf:inject` 放在导出的非泛型结构体声明上，并给需要注入的字段加上 `hf:"inject"`。装配器生成带字段名的结构体字面量，为容器提供共享的 `*T`。

至少要标记一个字段。被标记的字段必须有明确名称且已导出，类型为指针或非空接口。给嵌入字段、私有字段、标量或空接口打上注入标记，或重复写 `hf` 标签，都会导致生成失败。

只写字段标签不会注册服务。已经使用 `//hyperf:inject` 的类型如果再声明 `NewT() *T`，就会重复注册。需要构造校验、可选依赖或自定义初始化时，请用显式工厂。

## 选择对象的有效期

| 要求 | 声明或调用 | 获取和释放 |
| --- | --- | --- |
| 整个应用共用 | 普通构造函数或 `//hyperf:provide` | 启动时构造，容器关闭时释放 |
| 首次访问才创建 | `//hyperf:provide lazy` | 注入 `*di.Lazy[T]`，调用 `Get()` |
| 同一请求或任务内共用 | `//hyperf:provide scoped` | 工厂首参为 `context.Context`。注入 `*di.Scoped[T]`，调用 `Get(ctx)`，调用结束时释放 |
| 每次构造新的根对象 | `di.Make[T](app.Container)` | 启动后使用，已有依赖仍共享。若工厂返回受管释放函数，框架立即释放并报告 `di.ErrResourceScope` |

表中的 `T` 是工厂的实际返回类型，例如 `*Request`。HTTP、命令、RPC 和任务处理函数可以直接接收该次调用的 `*Request`。共享服务只能持有其作用域工厂，使用时传入当前调用的上下文。参见[在并行任务中隔离实例](context.md)。

## 区分共享与按次实例

假设命令直接接收 `*Request`，只有一个 `//hyperf:provide scoped` 工厂返回这个类型。同一次命令中，直接注入的指针和 `*di.Scoped[*Request]` 的 `Get(ctx)` 返回同一对象。下次调用会重新执行工厂。HTTP、RPC 和任务处理函数也遵守这个规则。工厂应为每次调用分配独立的可变状态。

如果再增加一个返回 `*Request` 的共享工厂，直接注入就有两种解释。`hf generate .` 会报 `ambiguous lifetime`，列出入口和两个工厂的位置。提高优先级无法消除这种歧义。请按使用意图修改入口。

- 需要本次调用的实例时，将形参改为 `requests *di.Scoped[*Request]`，在处理函数内调用 `req, err := requests.Get(ctx)` 并处理错误。HTTP 使用 `r.Context()`。
- 需要共享默认值时，给默认值定义独立的具名类型，例如 `type Defaults struct{ Region string }`，再注入 `*Defaults`。Go 类型别名仍指向原类型，不能用来区分两份注册。

已有共享构造函数可以继续接收共享实例。修改后重新执行 `hf generate .` 和 `hf check .`，在同一 App 上连续调用两次，再并发调用，确认后一位用户读不到前一位用户的状态。

自行托管应用时，可以在 `app, err := wired.Build()` 成功后用 `reader, err := di.Get[*storage.Reader](app.Container)` 取已注册的实例。手动获取要求类型键精确匹配。只通过方法集隐式匹配到的接口可以出现在注入参数中，但要直接按接口从容器获取，需要显式注册该接口键。处理完所有调用后由宿主关闭应用。

## 核对入口依赖

在 HF 框架仓库的商店示例中，可分别执行 `hf explain 'GET /products/{id}' .` 和 `hf explain 'POST /orders' .`，再核对 `wired/manifest.json`。商品和订单共用 `modules/shopresources` 的数据库和 Redis 工厂。单独装配任一业务模块时都要保留共享模块。业务代码借用连接池，应用退出时由容器统一关闭。只看 `go list -deps` 无法确认这些运行时对象由谁提供。

在同一应用目录、同一组构建标签、工作区和配置来源下，运行 `hf generate .` 和 `hf check .`。以应用的实际名称查询，例如 `hf explain 'job greeting'`、`hf explain 'service greeting'` 或 `hf explain 'POST /services/greeting'`。

1. 先看处理函数属于应用模块、组件模块还是随附的运行时服务。相同包名不表示同一个模块，请核对完整导入路径。
2. 再看每个参数选中的工厂。共享实例标为 `shared`，本次调用的值标为 `scoped value`，单独缓存的绑定标为 `separate binding`。接收句柄的入口应检查句柄类型和实际取值位置。RPC 服务和任务注册表是入口依赖，和每次调用时取出的业务对象分开核对。
3. 用 `hf build .` 生成产物，连续执行两次请求或任务。核对业务对象的标识和清理记录。生成代码中只出现一次工厂声明，仍可能在每次调用时创建新实例。

Go 类型别名沿用原类型的身份。例如 `type Word = string` 可以用于命令参数 `[]Word`。用 `type Word string` 定义的新类型有独立身份。RPC 和任务的业务值仍须是受支持的导出结构体。别名不会解除作用域冲突，也不会让当前构建未选中的文件参与装配。若旧清单曾记录包内私有别名，升级后先运行一次 `hf generate .`，检查输入是否改为可引用的类型名，再执行 `hf check .`。

如果目标队列已为追踪保留 `hf.trace.v1.`，普通任务名不能使用这个前缀。生成器会定位冲突的声明。旧运行时没有这项限制时，可以先改名并处理积压，再升级运行时。

## 排查装配问题

先用 `hf explain 'store shared'` 查看实际选中的工厂、字段名、绑定来源和源码位置。还可以用完整包路径加符号名或接口名查询。`wired/manifest.json` 的 `construction` 按依赖在前的顺序列出声明。独立绑定的工厂只出现一次，缓存方式看 `separate` 标志。

缺少依赖时，检查工厂是否导出、是否参与当前构建、返回类型是否匹配。出现依赖环时，沿报错路径找出互相依赖的职责再拆分。生成失败会保留上一次有效装配。修正声明后重新运行 `hf generate .` 和 `hf check .`。
