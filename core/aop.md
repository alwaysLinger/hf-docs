# 编译期 AOP（`aop`）

[开发手册](../README.md) · [Go API 参考](../api/go/aop.md#aop) · [迁移指南](aop-migration.md) · [代码生成式切面（`aspect`）](aspect.md)

HF 的编译期 AOP（`github.com/hyperf/hf/aop`）通过 Go `-toolexec` 与临时 overlay 在编译阶段为任意函数、方法、泛型实例或第三方依赖织入切面，不改写原始源码、不依赖容器或接口代理，基准中覆盖的常用静态调用路径可达到 **0 B/op、0 allocs/op**。

> 如需在纯原生 `go build` 环境下为私有实现生成公开包装方法，请改看[代码生成式切面（`aspect` / `weave`）](aspect.md)。

## 目录

1. [设计理念与性能取舍](#1-设计理念与性能取舍)
2. [与 PHP Hyperf 的 Aspect / Annotation 对照](#2-与-php-hyperf-的-aspect--annotation-对照)
3. [全部公开 API 直白速查](#3-全部公开-api-直白速查)
4. [快速上手：函数切面、结构体切面与绑定入口](#4-快速上手函数切面结构体切面与绑定入口)
5. [Point 完整用法：元信息、接收者、参数、结果与上下文](#5-point-完整用法元信息接收者参数结果与上下文)
6. [串行重试、短路返回与 panic/defer/recover 隔离](#6-串行重试短路返回与-panicdeferrecover-隔离)
7. [结构体注解、动态提供者与跨包监听](#7-结构体注解动态提供者与跨包监听)
8. [批量匹配、优先级、泛型与 Go 1.27 泛型方法](#8-批量匹配优先级泛型与-go-127-泛型方法)
9. [`p` 的各种传递写法与快慢双轨降档](#9-p-的各种传递写法与快慢双轨降档)
10. [跨包复用、无侵入织入第三方库与 15 个真实库实战](#10-跨包复用无侵入织入第三方库与-15-个真实库实战)
11. [切面单测（`aop/aoptest`）与端到端测试](#11-切面单测aopaoptest与端到端测试)
12. [如何写出 0 分配最高性能切面](#12-如何写出-0-分配最高性能切面)
13. [已知使用限制与上线检查清单](#13-已知使用限制与上线检查清单)
14. [CLI 命令、检查与报错排查](#14-cli-命令检查与报错排查)

---

## 1. 设计理念与性能取舍

- **只有一种切面写法**：不分 `Before` / `After` / `Around`，所有切面都实现同一个方法 `Process(ctx context.Context, p aop.Point) error`（普通函数用 `aop.Func` 包一下）。在 `p.Proceed()` 前改参数就是前置，直接 `return err` 不调下游就是拦截，在 `p.Proceed()` 后或 `defer` 里读结果就是后置，放循环里多调几次就是重试。
- **编译期按需织入，默认 0 分配**：Go 没有运行时类代理，靠反射拦方法每次调用都会装箱分配，拼错参数名也要到线上才报错。HF 在编译阶段通过 `-toolexec` 和临时 overlay 生成包装代码：切面里用到了哪个参数、哪个返回值、哪个注解，就只把对应的局部变量取地址留在栈上，没用到的不打包，并在编译期直接检查名字和类型。
- **性能与灵活度的取舍（快慢双轨）**：
  - 平时在切面里直接用 `p`，或者拆成未织入的同包辅助函数、Aspect 自己未织入的其他方法、局部别名、立即闭包，全部走**快路径**：**0 分配 + 编译期查错**。
  - 同步传递 `p` 给跨包工具函数、接口、函数变量，或用变量指定参数名和下标时，仅当前层会改用全量槽位。用 `hf aop explain` 核对哪些层发生了降档。捕获 `p` 的闭包还需要通过同步性检查。

---

## 2. 与 PHP Hyperf 的 Aspect / Annotation 对照

如果你熟悉 PHP Hyperf 的 `hyperf/di` AOP 和注解，可以直接按下面对照上手：

| PHP Hyperf（Aspect / Annotation） | Go HF（`github.com/hyperf/hf/aop`） |
| --- | --- |
| `#[Aspect]` + `AbstractAspect::process(ProceedingJoinPoint $p)` | 实现 `aop.Aspect` 接口的 `Process(ctx context.Context, p aop.Point) error`，无状态函数可用 `aop.Func(fn)` |
| `$classes = [Service::class . '::load', '*Service::read*']` | `aop.Weave((*Service).Load, aop.WithAspect(...))` 或 `aop.Match("*Service.Read*").Exclude(...)` |
| `public ?int $priority = 100`（越大越靠外） | `aop.WithPriority(100)`（编译期 `int` 常量，越大越靠外，默认 `0`） |
| `$p->process()` 执行原方法 / 重试 | `p.Proceed()` / `p.ProceedContext(ctx)`（支持在同步循环里串行重试） |
| `$p->className`、`$p->methodName` | `p.Meta().Package`、`p.Meta().Receiver`、`p.Meta().Method` |
| `$p->getInstance()` 获取目标对象 | `aop.Receiver[*Service](p)` 或 `aop.Receiver[SomeInterface](p)` |
| `$p->getArguments()` / 修改 `$p->arguments['keys']['key']` | `aop.Arg[T](p, "key")` / `aop.SetArg(p, "key", v)` |
| `$res = $p->process(); return $newRes;` 修改返回值 | `v, ok := aop.Result[T](p, index...)` / `aop.SetValue(p, v)` 或 `aop.SetResult(p, index, v)`（末尾 `error` 由 `p.Proceed()` 返回） |
| `#[Attribute]` + `AbstractAnnotation` 定义注解 | 任意具名非切面 Go 结构体（如 `type Limit struct { Max int }`） |
| 方法上贴 `#[RateLimit(max: 60)]` | `//hyperf:annotation ratelimit.Limit Max=60`（常量字段）或 `aop.Weave(target, aop.WithAnnotation(...))` |
| 注解传回调，如 `#[RateLimit(key: [Key::class, 'build'])]` | `aop.WithAnnotation(func() A { ... })`、`func(aop.Meta) A { ... }`，或在注解结构体字段里直接带函数 |
| `$annotations = [RateLimit::class]` 切面监听注解 | `aop.OnAnnotation[Limit](aspect, opts...)`（支持跨包监听） |
| `$p->getAnnotationMetadata()->method[RateLimit::class]` | `cfg, ok := aop.Annotation[Limit](p)` |
| 给 `vendor/` 第三方包加切面（生成代理类） | 直接在模块任意 Go 源码写 `aop.Weave((*pkg.Type).Method, ...)` 或 `aop.Match("...").In(pkgPath)`（不改 `go.mod` 与本地模块缓存） |
| 启动时扫描生成代理类，依赖 `runtime/container/proxy` | 编译期通过 `hf test` / `hf go` / `hf build` 织入；关键绑定用 `aop.Require(...)` 防止原生 `go build` 静默跳过 |

---

## 3. 全部公开 API 直白速查

`aop` 包只暴露极简的业务接口（8 个类型、14 个函数）；`aop/aoptest` 用于脱离织入的独立单测；编译器生成代码所用的内部运行时帧与槽位已收归 `aop/internal/runtime`，不对外暴露，业务源码只需导入 `github.com/hyperf/hf/aop`。

### 3.1 `aop` 绑定、匹配与切面契约

| API | 一句话说明 |
| --- | --- |
| `type Aspect interface { Process(ctx context.Context, p Point) error }` | 唯一切面接口。带状态或配置的结构体直接实现它 |
| `type Func func(ctx context.Context, p Point) error` | 函数适配器，把无状态普通函数或泛型函数实例包装为 `Aspect` |
| `type RequireContext struct{}` | 嵌入结构体切面，要求每个命中的目标首参（接收者后）为 `context.Context` |
| `type RequireError struct{}` | 嵌入结构体切面，要求每个命中的目标末尾返回 `error` |
| `aop.Weave(target, opts...)` | 唯一绑定入口，写在包级 `var _ = ...` 中；`target` 可为函数、方法表达式、精确泛型实例或 `aop.Match(...)` |
| `aop.Require(rules...)` | 包住一个或多个 `aop.Weave(...)`；若程序被原生 `go build` 跳过织入，包初始化时直接 panic |
| `aop.WithAspect(aspects...)` | 为目标附加一个或多个切面（同规则内按参数顺序从外到内执行） |
| `aop.WithAnnotation(annotations...)` | 为目标附加一个或多个结构体注解（静态值、`func() A` 或 `func(aop.Meta) A`） |
| `aop.WithPriority(priority)` | 设置本条声明直接指定的切面优先级（编译期 `int` 常量，默认 `0`，数值越大越靠外） |
| `aop.WithRequireContext()` | 选项版签名约束，要求命中的每个目标首个非接收者参数为 `context.Context` |
| `aop.WithRequireError()` | 选项版签名约束，要求命中的每个目标末尾返回 `error` |
| `aop.Match(patterns...).In(pkgPath).Exclude(patterns...)` | 按通配符 `*`（不跨 `.`）批量选择函数或方法；省略 `In` 时匹配当前包，加上 `In(pkgPath)` 可跨包或匹配第三方包（含未导出类型/私有方法）；`In` 与 `Exclude` 可按任意顺序链式调用 |
| `aop.OnAnnotation[A](aspect, opts...)` | 注册注解监听器；任何附着了结构体注解 `A` 的目标自动触发 `aspect`（支持跨包） |
| `type UnhandledError` | 无 `error` 返回值的目标若有错误逃逸出最外层切面，将以此类型 panic（支持 `errors.Unwrap`） |

### 3.2 `Point` 方法与访问器

| API | 一句话说明 |
| --- | --- |
| `p.Meta() aop.Meta` | 返回目标元信息：`Package`、`Receiver`、`Method`、`HasContext`、`HasError` |
| `p.Proceed() error` | 用本层当前参数与默认上下文执行下一层（可跳过，也可在同步循环中串行多次调用） |
| `p.ProceedContext(ctx) error` | 仅对本轮下游覆盖上下文，不修改本层默认参数（传 `nil` 时当轮使用 `context.Background()`） |
| `aop.Receiver[T](p) T` | 读取方法接收者；`T` 可为精确接收者类型或它实现的接口（普通函数不可调用） |
| `aop.Arg[T](p, name) T` | 按声明参数名读取入参（类型必须与目标完全一致；变参 `...E` 用 `[]E` 读取） |
| `aop.SetArg(p, name, value)` | 改写本层参数值，对后续每次 `p.Proceed()` 生效；不会泄漏到外层切面 |
| `aop.Result[T](p, index...) (T, bool)` | 读取业务返回值（省略 `index` 默认第 0 项，不含末尾 `error`）；`ok` 区分“未写”与“显式写了零值” |
| `aop.SetValue(p, value)` / `aop.SetResult(p, index, value)` | 分别写入第 0 项和指定项，均无返回值。即使写入零值或 typed nil，读取时 `ok` 也为 `true` |
| `aop.Annotation[A](p) (A, bool)` | 读取目标上附着的具名结构体注解 `A`；未附着时返回 `(zero, false)` |

### 3.3 `aop/aoptest` 独立单测工具

| API | 一句话说明 |
| --- | --- |
| `aoptest.Run(ctx, aspect, opts...) error` | 在普通 `go test` 中直接运行切面的 `Process(ctx, p)`，返回后自动关闭帧 |
| `aoptest.WithMeta(m)` | 设置 `p.Meta()` 返回的目标元信息 |
| `aoptest.WithReceiver(recv)` | 设置 `aop.Receiver[T](p)` 读取的模拟接收者 |
| `aoptest.WithArg(name, &val)` | 绑定可读写入参指针，单测结束后可直接断言 `val` 是否被 `SetArg` 改写 |
| `aoptest.WithResult(index, &val)` | 绑定可读写业务结果指针（从 `0` 开始），可断言 `SetResult` 写回的值 |
| `aoptest.WithAnnotation(val)` | 绑定目标注解值，供切面内 `aop.Annotation[A](p)` 读取 |
| `aoptest.WithProceed(fn)` | 模拟下游调用。默认使用传给 `Run` 的上下文，`ProceedContext` 可单次覆盖 |

`aoptest.WithArg("ctx", &arg)` 与 `Run` 的上下文相互独立。假设初始上下文是 A，切面用 `SetArg` 把目标的 `ctx` 首参改为 B，随后依次调用 `ProceedContext(C)` 和 `Proceed()`。真实织入的目标收到 C、B，单测回调收到 C、A。涉及上下文改写和重试时，用 `hf test` 验证真实调用。

---

## 4. 快速上手：函数切面、结构体切面与绑定入口

下面的完整包展示了函数切面（`aop.Func`）、结构体切面（嵌入 `aop.RequireContext` / `aop.RequireError`）、优先级顺序与 `aop.Require` 防漏保护。

~~~go
package orders

import (
	"context"
	"errors"
	"log/slog"
	"strings"

	"github.com/hyperf/hf/aop"
)

var ErrBlocked = errors.New("blocked key")

// 写法 1：无状态函数切面（用 aop.Func 适配）
func trimKey(_ context.Context, p aop.Point) error {
	aop.SetArg(p, "key", strings.TrimSpace(aop.Arg[string](p, "key")))
	return p.Proceed()
}

// 写法 2：带配置与签名约束的结构体切面（直接实现 aop.Aspect）
type Guard struct {
	aop.RequireContext
	aop.RequireError
	Blocked string
}

func (g Guard) Process(ctx context.Context, p aop.Point) error {
	key := aop.Arg[string](p, "key")
	if key == "" || key == g.Blocked {
		slog.WarnContext(ctx, "blocked", "method", p.Meta().Method)
		return ErrBlocked
	}
	return p.Proceed()
}

type Service struct{}

func (*Service) Load(ctx context.Context, key string) (string, error) {
	return "order:" + key, nil
}

// 绑定到目标方法：可在一个 aop.Require 里合并多条 Weave；数值越大越在外层，先 trimKey(100) 再 Guard(50)
var _ = aop.Require(
	aop.Weave((*Service).Load, aop.WithAspect(aop.Func(trimKey)), aop.WithPriority(100)),
	aop.Weave((*Service).Load, aop.WithAspect(Guard{Blocked: "private"}), aop.WithPriority(50)),
)
~~~

要点说明：
- `aop.Weave` 写在目标所在包的顶层 `var _ = ...` 声明中；方法写成方法表达式 `(*Service).Load`（值接收者写 `Box.Read`，不要传已绑定实例的 `svc.Load`），包级函数直接传函数名（导出和未导出函数均支持）。
- 同一目标的切面按优先级**从大到小进入、逆序退出**（默认 `0`，同优先级按参数和声明顺序稳定排序）。上例中 `trimKey(100)` 先把 `" private "` 清理为 `"private"`，内层 `Guard(50)` 收到清理后的值并直接返回 `ErrBlocked`，不调用 `p.Proceed()`，业务方法不会执行。
- `aop.Require(rules...)` 支持一次包住一个或多个 `aop.Weave(...)`，只要程序被原生 `go test` / `go build` 跳过织入，包初始化时会立刻 panic（`required weaving was not applied`）；本地、CI 与发布统一改用 `hf test`、`hf go run`、`hf build`。

~~~sh
hf aop explain ./orders Service.Load
hf test -race -count=1 ./orders
~~~

### 4.1 全部绑定与切面写法组合

下面汇总 `aop.Weave`、`aop.Require`、`aop.WithAspect`、`aop.Match` 和各类切面形态的完整组合，按需直接套用：

~~~go
package combos

import (
	"context"
	"sync/atomic"

	"github.com/hyperf/hf/aop"
)

// 1. 普通无状态函数切面 & 泛型函数切面
func audit(_ context.Context, p aop.Point) error      { return p.Proceed() }
func traceVal[T any](_ context.Context, p aop.Point) error { return p.Proceed() }

// 2. 结构体值切面（无状态配置）
type tagAspect struct{ Name string }

func (tagAspect) Process(_ context.Context, p aop.Point) error { return p.Proceed() }

// 3. 结构体指针切面（带共享状态，同条 Match 规则命中多个目标时共享同一实例，注意并发安全）
type counterAspect struct{ Hits atomic.Int64 }

func (c *counterAspect) Process(_ context.Context, p aop.Point) error {
	c.Hits.Add(1)
	return p.Proceed()
}

// 4. 泛型结构体切面
type observe[T any] struct{}

func (*observe[T]) Process(_ context.Context, p aop.Point) error { return p.Proceed() }

// 5. 通过构造函数初始化切面（包初始化期求值一次，返回 nil 时自动 panic 提示位置）
func newCounter() *counterAspect { return &counterAspect{} }

type metaNote struct{ Owner string }

type Service struct{}

func (*Service) ReadUser(ctx context.Context, id int) (string, error)   { return "u", nil }
func (*Service) ReadOrder(ctx context.Context, id int) (string, error)  { return "o", nil }
func (*Service) ReadHealth(ctx context.Context, id int) (string, error) { return "ok", nil }

type Box struct{ Base int }

func (b Box) Value(n int) int { return b.Base + n }

func helperAdd(a, b int) int { return a + b }

// 组合 A：WithAspect 一次传多个切面（或同条 Weave 写多个 WithAspect）+ Match/Exclude + 注解 + 签名约束
// 同一条 Weave 内的多个切面共享同一优先级，按参数从左到右由外向内执行
var _ = aop.Require(
	aop.Weave(
		aop.Match("*Service.Read*").Exclude("*Service.ReadHealth"),
		aop.WithAspect(
			aop.Func(audit),         // 最外层
			tagAspect{Name: "read"}, // 中间层
			newCounter(),            // 最内层（ReadUser 与 ReadOrder 共享同一个 counterAspect）
		),
		aop.WithAnnotation(metaNote{Owner: "core"}),
		aop.WithPriority(80),
		aop.WithRequireContext(),
		aop.WithRequireError(),
	),
	// 组合 B：同一 aop.Require 内合并多个不同目标（含值接收者方法、未导出包级函数、泛型切面）
	aop.Weave(
		Box.Value,
		aop.WithAspect(&observe[int]{}, aop.Func(traceVal[int])),
	),
	aop.Weave(
		helperAdd,
		aop.WithAspect(tagAspect{Name: "fn"}),
	),
)
~~~

| 组合维度 | 支持写法 | 关键规则 |
| --- | --- | --- |
| 切面形态 | `aop.Func(fn)`、`aop.Func(fn[int])`、`Val{}`、`&Ptr{}`、`&Gen[int]{}`、`ctor()`、跨包切面 | 必须是编译期具体的非接口类型；`ctor()` 返回 `nil` 时初始化阶段立即报错 |
| 单规则多切面 | `WithAspect(a, b, c)` 或同条 `Weave` 写多个 `WithAspect` | 共享本条 `Weave` 的 `WithPriority`，按参数从左到右由外向内执行；不支持 `slice...` 展开 |
| 不同优先级 | 拆成多条 `Weave` 各自配 `WithPriority(n)` | 可统一包进同一个 `aop.Require(w1, w2, ...)`；每条 `Weave` 最多一个 `WithPriority` |
| 签名约束 | 切面结构体内嵌入 `aop.RequireContext`/`aop.RequireError`，或声明处写 `WithRequireContext()`/`WithRequireError()` | 嵌入约束跟随切面类型复用，选项约束跟随单条 `Weave`/`OnAnnotation` |
| 目标形态 | 包级函数（含未导出）、`(*T).M`、`T.M`、泛型实例、`Match(...).Exclude(...)` | `Match("*")` 匹配包内全部包级函数，`Match("*.*")` 匹配包内全部方法；不可切切面自身的 `Process` |
| `Require` 组合 | `Require(w1)`、`Require(w1, w2, ...)`、`Require(Weave(t, WithAnnotation(A{})))` | 每条被包住的 `Weave` 必须至少激活一个切面（来自 `WithAspect` 或可见的 `OnAnnotation`） |

---

## 5. `Point` 完整用法：元信息、接收者、参数、结果与上下文

### 5.1 接收者、变参、多结果与无参/无返回值目标

- `aop.Receiver[T]` 既可以取指针接收者 `*Store`、值接收者 `ValBox`，也可以取它们实现的接口（便于跨包复用）；普通包级函数不可调用 `Receiver`。
- 变参 `keys ...string` 按切片 `[]string` 读写；多结果按从 `0` 开始的下标访问，末尾 `error` 由 `p.Proceed()` 返回、不占下标。
- 目标函数完全没有参数、没有返回值、没有 `context.Context` 或没有 `error` 时，切面依然使用同一套 `Process(ctx, p)` 签名：无 `context.Context` 首参时 `ctx` 为 `context.Background()`，无业务返回值时不能调用 `Result`/`SetResult`。

~~~go
package store

import (
	"context"
	"slices"
	"strings"

	"github.com/hyperf/hf/aop"
)

type PrefixProvider interface{ Prefix() string }

type Store struct{ prefix string }

func (s *Store) Prefix() string { return s.prefix }

func (s *Store) BatchRead(ctx context.Context, keys ...string) (int, string, error) {
	return len(keys), s.prefix + strings.Join(keys, ","), nil
}

func normalizeAndTag(_ context.Context, p aop.Point) error {
	// 1. 读接收者接口（也可写 aop.Receiver[*Store](p)）
	prefix := aop.Receiver[PrefixProvider](p).Prefix()

	// 2. 变参按切片读写：主动 Clone 避免修改调用方底层数组
	keys := slices.Clone(aop.Arg[[]string](p, "keys"))
	for i, k := range keys {
		keys[i] = strings.TrimSpace(k)
	}
	aop.SetArg(p, "keys", keys)

	if err := p.Proceed(); err != nil {
		return err
	}

	// 3. 多结果读取与写回：默认第 0 项，第 1 项显式传下标 1
	count, ok0 := aop.Result[int](p)
	joined, ok1 := aop.Result[string](p, 1)
	if ok0 && ok1 && count > 0 {
		aop.SetValue(p, count+1)               // 写第 0 项
		aop.SetResult(p, 1, joined+"@"+prefix) // 写第 1 项
	}
	return nil
}

var _ = aop.Require(aop.Weave((*Store).BatchRead, aop.WithAspect(aop.Func(normalizeAndTag))))
~~~

### 5.2 上下文传递规则：`ctx`、`SetArg` 与 `ProceedContext`

假设目标为 `Read(reqCtx context.Context, key string) (string, error)`，调用方传入 `A`：

| 操作方式 | 本层局部变量 `ctx` | 本次下游收到 | 下一次普通 `p.Proceed()` 收到 |
| --- | --- | --- | --- |
| 直接 `p.Proceed()` | `A` | `A` | `A` |
| `aop.SetArg(p, "reqCtx", B)` 后 `p.Proceed()` | `A` | `B` | `B`（已更新本层默认） |
| `p.ProceedContext(C)` | `A` | `C` | `A`（仅当轮生效） |
| 先 `SetArg("reqCtx", B)`，再 `ProceedContext(C)` | `A` | `C` | `B` |
| `p.ProceedContext(nil)` | `A` | `context.Background()` | 保持本层默认（`A` 或 `B`） |

若目标函数本身没有 `context.Context` 首参，切面收到的 `ctx` 为 `context.Background()`，且外层依然可以通过 `p.ProceedContext(child)` 将派生上下文传递给更内层的切面。

~~~go
func withTimeout(ctx context.Context, p aop.Point) error {
	child, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	return p.ProceedContext(child)
}
~~~

---

## 6. 串行重试、短路返回与 `panic`/`defer`/`recover` 隔离

HF 为每一层切面维护独立的参数副本与结果槽位，并在每次进入下游前清空上一轮的业务结果和 `written` 标记。只有下游**正常返回**时，结果才会发布到当前层。

这带来三个核心语义保证：

1. **短路返回零值也能被外层分辨**：内层不调 `p.Proceed()`、直接 `aop.SetValue(p, 0)` 时，外层读 `v, ok := aop.Result[int](p)` 得到 `(0, true)`；如果内层什么都没写直接 `return nil`，外层得到 `(0, false)`，业务调用方收到零值。
2. **重试不会残留脏结果或脏上下文**：第 1 轮失败或内层写完结果后发生 `panic`，外层 `recover` 后立刻读 `aop.Result`，结果已被清零且 `ok == false`；内层对参数的改写也不会泄漏回外层。
3. **业务自身的 `defer` 正常生效**：原函数修改命名返回值的 `defer` 会在回到切面之前执行完毕，切面里的 `defer` 可以读到最终结果。

~~~go
package retry

import (
	"context"
	"errors"
	"time"

	"github.com/hyperf/hf/aop"
)

var ErrTransient = errors.New("transient")

func retryWithBackoff(ctx context.Context, p aop.Point) error {
	var err error
	for attempt := 1; attempt <= 3; attempt++ {
		child, cancel := context.WithTimeout(ctx, 500*time.Millisecond)
		err = p.ProceedContext(child)
		cancel()
		if !errors.Is(err, ErrTransient) {
			return err
		}
		// 下一轮重试前可以改写参数
		aop.SetArg(p, "attempt", attempt+1)
	}
	return err
}

// 2. 缓存短路返回显式零值：外层 Result 得到 (0, true)，与未写 (0, false) 区分开
func shortCircuitZero(_ context.Context, p aop.Point) error {
	if aop.Arg[string](p, "key") == "zero" {
		aop.SetValue(p, 0)
		return nil
	}
	return p.Proceed()
}

// 3. 切面内 recover 下游 panic 并重试或写入兜底结果
// （注意：目标函数体不能直接调 recover()，但切面内部可以正常 recover 下游 panic）
func recoverAndFallback(_ context.Context, p aop.Point) (err error) {
	defer func() {
		if r := recover(); r != nil {
			// defer 中不能 SetResult；如需写入兜底结果，在独立函数里 recover 后再回到切面体写 SetResult
			err = errors.New("downstream panicked")
		}
	}()
	return p.Proceed()
}

// 4. 目标无 error 返回值时：内层返回的错误可以被外层切面吞掉；
// 若错误直达最外层切面仍未被处理，将 panic(aop.UnhandledError{Meta, Err})。
func recoverNoError(_ context.Context, p aop.Point) error {
	if err := p.Proceed(); err != nil {
		aop.SetValue(p, "fallback")
		return nil // 吞掉错误并写入兜底结果，不会触发 UnhandledError
	}
	return nil
}
~~~

---

## 7. 结构体注解、动态提供者与跨包监听

用普通 Go 具名结构体作为注解，配合 `aop.OnAnnotation[A]` 把“策略实现”与“业务标注”解耦。注解结构体不能实现 `aop.Aspect` 接口，防止把切面误当注解。

### 7.1 定义注解与跨包监听（策略包 `ratelimit`）

~~~go
package ratelimit

import (
	"context"
	"errors"

	"github.com/hyperf/hf/aop"
)

// Limit 是具名结构体注解；可携带静态字段，也可携带运行时回调函数
type Limit struct {
	Max     int
	Burst   int
	KeyFunc func(ctx context.Context, key string) string
}

var ErrLimited = errors.New("rate limited")

type limiter struct{}

func (limiter) Process(ctx context.Context, p aop.Point) error {
	cfg, ok := aop.Annotation[Limit](p)
	if !ok || cfg.Max <= 0 {
		return p.Proceed()
	}
	key := aop.Arg[string](p, "key")
	if cfg.KeyFunc != nil {
		key = cfg.KeyFunc(ctx, key)
	}
	if key == "hot" {
		return ErrLimited
	}
	return p.Proceed()
}

type metrics struct{}

func (metrics) Process(_ context.Context, p aop.Point) error { return p.Proceed() }

// 注册全局注解监听：任何导入 ratelimit（含空白导入 _ "example.org/app/ratelimit"）的包只要附着 Limit 即生效。
// 每个注解类型最多注册一条 OnAnnotation[A]；需要串联多个切面时，在同条声明中追加 aop.WithAspect(...) 按从外到内执行。
var _ = aop.OnAnnotation[Limit](
	metrics{},
	aop.WithAspect(limiter{}),
	aop.WithPriority(90),
	aop.WithRequireError(),
)
~~~

### 7.2 在业务包附着注解：注释指令、静态值与动态提供者

~~~go
package catalog

import (
	"context"

	"example.org/app/ratelimit"
	"github.com/hyperf/hf/aop"
)

// 纯元数据注解（未注册 OnAnnotation，不会额外增加切面，可供其他切面查询）
type Public struct{}
type Scope struct{ Team string }

// 方式 1：//hyperf:annotation 注释指令（支持零字段标记、多字段常量，以及在同一目标上叠写多行）
//hyperf:annotation Public
//hyperf:annotation Scope Team="catalog"
//hyperf:annotation ratelimit.Limit Max=60 Burst=10
func GetItem(ctx context.Context, key string) (string, error) {
	return "item:" + key, nil
}

func Search(ctx context.Context, key string) (string, error) {
	return "search:" + key, nil
}

func List(ctx context.Context, key string) (string, error) {
	return "list:" + key, nil
}

// 方式 2a：无参动态提供者 func() A
func defaultLimit() ratelimit.Limit {
	return ratelimit.Limit{Max: 30, Burst: 5}
}

// 方式 2b：带元信息的动态提供者 func(aop.Meta) A
func dynamicLimit(m aop.Meta) ratelimit.Limit {
	return ratelimit.Limit{
		Max: 10,
		KeyFunc: func(_ context.Context, key string) string {
			return m.Method + ":" + key
		},
	}
}

func localLog(_ context.Context, p aop.Point) error { return p.Proceed() }

// 批量默认注解 + 精确目标覆盖 + 与 WithAspect 混用
// - 同一注解类型覆盖优先级：精确泛型实例 > 精确目标 > Match 批量默认
// - Weave 的 WithPriority 只作用于本条 WithAspect，不会覆盖 OnAnnotation 自己的优先级
var _ = aop.Weave(
	aop.Match("Get*", "Search", "List"),
	aop.WithAnnotation(ratelimit.Limit{Max: 100}),
)

var _ = aop.Require(
	aop.Weave(Search, aop.WithAnnotation(dynamicLimit, Public{})),
	aop.Weave(List, aop.WithAspect(aop.Func(localLog)), aop.WithPriority(50), aop.WithAnnotation(defaultLimit)),
)
~~~

关于注解与监听的几个关键细节：
- **空白导入生效**：业务包即使没有直接引用 `ratelimit` 中的其他符号，只要有 `import _ "example.org/app/ratelimit"`（或者已经引入注解类型 `ratelimit.Limit`），监听就会自动生效。
- **快路径求值时机**：在进入读取该注解的切面层时调用一次提供者；不读取该注解的切面不会触发求值。
- **动态降档路径求值时机**：延迟到运行时真正首次调用 `aop.Annotation[A](p)` 时才执行提供者，并在本次调用内按次缓存（同一轮多次读取不重复求值，未读取的动态注解提供者执行 **0 次**）。

---

## 8. 批量匹配、优先级、泛型与 Go 1.27 泛型方法

### 8.1 `Match` 与 `Exclude`

- `aop.Match("Read*")` 仅匹配当前包的包级函数；`aop.Match("*Service.Read*")` 仅匹配方法（`*` 不跨越 `.`）。
- 每个正向模式和每个 `Exclude` 模式都必须至少命中一个目标，且排除后至少保留一个目标，防止因重构改名留下静默失效的死规则。
- 优先级数值越大越先进入、越晚退出；同优先级按声明实参顺序、文件序与位置稳定排序。`WithPriority` 只作用于同一声明中直接指定的切面。

### 8.2 泛型函数、精确类型实例与 Go 1.27 泛型方法

~~~go
package repo

import (
	"context"

	"github.com/hyperf/hf/aop"
)

func trace(_ context.Context, p aop.Point) error    { return p.Proceed() }
func traceInt(_ context.Context, p aop.Point) error { return p.Proceed() }

// 1. 泛型函数可按整条声明或精确实例织入。同一目标可以绑定同一泛型切面的不同实例。
// 重复绑定同一实例会报错。类型别名与原类型视为同一类型。
func Load[T any](id int) T { var zero T; return zero }

var _ = aop.Weave(aop.Match("Load"), aop.WithAspect(aop.Func(trace)))
var _ = aop.Weave(Load[int], aop.WithAspect(aop.Func(traceInt)), aop.WithPriority(10))

// 2. 泛型接收者方法：整条声明批量匹配 vs 精确选择 Repository[string]
type Repository[T any] struct{}

func (*Repository[T]) Find(key string) T { var zero T; return zero }

var _ = aop.Weave(aop.Match("Repository.*"), aop.WithAspect(aop.Func(trace)))
var _ = aop.Weave((*Repository[string]).Find, aop.WithAspect(aop.Func(traceInt)), aop.WithPriority(10))

// 3. Go 1.27 泛型方法：同时支持接收者类型参数 K 与方法类型参数 V
type Store[K comparable] struct{}

func (*Store[K]) At[V any](values []V, index int) V { return values[index] }

// 整条声明批量匹配 + 精确规则（Store[int].At[string]，调用方省略可推导类型实参时同样命中）
var _ = aop.Weave(aop.Match("Store.At"), aop.WithAspect(aop.Func(trace)))
var _ = aop.Weave((*Store[int]).At[string], aop.WithAspect(aop.Func(traceInt)), aop.WithPriority(10))
~~~

在命令行查询含方括号的泛型目标时，用单引号包裹参数，避免 shell 展开：

~~~sh
hf aop explain ./repo 'Store[int].At[string]'
~~~

---

## 9. `p` 的各种传递写法与快慢双轨降档

复杂切面可以自然拆成多个函数或方法，无需把全部代码堆在 `Process` 里。编译器会**按层独立判断**走快路径还是自动降档：

### 9.1 快路径传法大全（0 分配 + 编译期强校验）

下面这些写法全部留在**零分配快路径**，编译器会递归跟踪 `p` 校验每个参数名、类型、结果下标和 `defer` 只读规则：

- 切面体内直接用 `p`；
- 局部别名：`q := p`、`var r aop.Point; r = q`；
- 立即调用的匿名闭包：`func(pt aop.Point) { ... }(p)`；
- 未织入的同包静态辅助函数，如 `recordHelper(p)`、多层调用 `step1(p) -> step2(p)`、泛型辅助函数 `readArg[string](p)`、递归/互递归函数；
- 未织入的 Aspect 自身方法或其他同包具体类型的方法，如 `a.checkKey(p)`、`defer a.logResult(p)`（跨包切面调用**自己包里**的私有辅助方法同样走快路径）；
- 方法表达式：`(aop.Point).Proceed(p)`。

~~~go
package passfast

import (
	"context"

	"github.com/hyperf/hf/aop"
)

type AuditAspect struct{}

func (a *AuditAspect) Process(ctx context.Context, p aop.Point) error {
	// 1. 局部别名（短声明 & 显式赋值）
	q := p
	var r aop.Point
	r = q

	// 2. 立即调用的匿名闭包 + Aspect 自身方法
	func(pt aop.Point) { a.checkKey(pt) }(r)

	// 3. 同包静态辅助函数 & 同包泛型辅助函数
	if readArg[string](r) == "retry" {
		return retryRec(r, 2) // 4. 同包递归辅助函数
	}

	// 5. defer 中只读辅助方法（编译器递归确认 logResult 无写/委托操作）
	defer a.logResult(r)

	// 6. 方法表达式同样支持
	return (aop.Point).Proceed(r)
}

func readArg[T any](p aop.Point) T { return aop.Arg[T](p, "key") }

func retryRec(p aop.Point, left int) error {
	err := p.Proceed()
	if err == nil || left <= 1 {
		return err
	}
	return retryRec(p, left-1)
}

func (*AuditAspect) checkKey(p aop.Point) {
	if aop.Arg[string](p, "key") == "" {
		panic("empty key")
	}
}

func (*AuditAspect) logResult(p aop.Point) {
	_, _ = aop.Result[string](p)
	_ = p.Meta()
}

func Fetch(ctx context.Context, key string) (string, error) { return "ok:" + key, nil }

var _ = aop.Require(aop.Weave(Fetch, aop.WithAspect(&AuditAspect{})))
~~~

### 9.2 自动降档传法大全（同步可用，仅触发的那一层降档）

以下同步用法只使当前层改用全量槽位，其他快路径切面仍可保持零分配。降档层的动态注解仅在实际读取时求值。

1. 传给**跨包工具函数**：`exthelper.Inspect(p)`、`defer exthelper.Log(p)`；
2. 传给**接口方法**：`h.Handle(p)`；
3. 传给**函数变量 / 回调**：`cb(p)`；
4. 传给**变参辅助函数**：`visitAll(p)`（形如 `func(ps ...aop.Point)`）；
5. 传入**非常量参数名或非常量下标**：`aop.Arg[string](p, field)`、`aop.Result[string](p, idx)`。

`cb(p)` 仍使用动态槽位。对于初始化后未改写、未取址的局部函数变量，HF 可以跟踪直接赋给它的同包函数或函数字面量，检查是否在 `defer` 中写入或继续委托。经由接口、可变函数变量等无法确定目标的调用，调用者仍须保证同步执行、用完即弃。避免在这些回调里延迟修改参数或结果。

捕获 `p` 的闭包可以立即调用，也可以交给未织入且能确认直接同步调用它的同包函数。HF 会拒绝 `context.AfterFunc` 等无法确认同步执行的回调。若只需记录日志，先读出 `method := p.Meta().Method`，再让闭包使用 `method`。

`(*cache.Store).Remember` 在缓存未命中时会把加载函数交给内部的 `fill`。默认情况下，加载函数可以捕获 `p`。如果给 `Remember` 或 `fill` 织入了切面，切面就有机会保存加载函数。此时 HF 会拒绝捕获 `p` 的写法。给 `Get` 单独织入切面不影响这条规则。

先定义一个跨包工具包 `exthelper`。

~~~go
package exthelper

import "github.com/hyperf/hf/aop"

func TrimAndInspect(p aop.Point) {
	if v := aop.Arg[string](p, "key"); v == "alias" {
		aop.SetArg(p, "key", "real")
	}
}

func LogMeta(p aop.Point) {
	_ = p.Meta().Method
}
~~~

在业务包中，把上述 5 种写法全部放进同一个目标上验证（快路径外层 + 降档中间层 + 快路径内层互不干扰）：

~~~go
package passdyn

import (
	"context"

	"example.org/app/exthelper"
	"github.com/hyperf/hf/aop"
)

type pointHandler interface{ Handle(aop.Point) }

type keyHandler struct{}

func (keyHandler) Handle(p aop.Point) { _ = aop.Arg[string](p, "key") }

func visitAll(ps ...aop.Point) {
	for _, pt := range ps {
		_ = pt.Meta().Method
	}
}

func fastOuter(_ context.Context, p aop.Point) error { return p.Proceed() }

func dynMiddle(_ context.Context, p aop.Point) error {
	// 1. 传给跨包工具函数（含 defer 只读跨包函数）
	exthelper.TrimAndInspect(p)
	defer exthelper.LogMeta(p)

	// 2. 传给接口方法
	var h pointHandler = keyHandler{}
	h.Handle(p)

	// 3. 传给函数变量 / 回调
	cb := func(pt aop.Point) { _ = pt.Meta().Package }
	cb(p)

	// 4. 传给变参辅助函数
	visitAll(p)

	// 5. 非常量参数名 & 非常量结果下标
	argName := "key"
	_ = aop.Arg[string](p, argName)
	if err := p.Proceed(); err != nil {
		return err
	}
	resIdx := 0
	_, _ = aop.Result[string](p, resIdx)
	return nil
}

func fastInner(_ context.Context, p aop.Point) error { return p.Proceed() }

func Query(ctx context.Context, key string) (string, error) { return "v:" + key, nil }

var _ = aop.Require(aop.Weave(
	Query,
	aop.WithAspect(aop.Func(fastOuter), aop.Func(dynMiddle), aop.Func(fastInner)),
))
~~~

运行 `hf aop explain` 时，`ACCESS` 列会直接标出哪一层触发了降档以及原因，而 `fastOuter` / `fastInner` 依然留在 0 分配快路径：

~~~text
PRIORITY  SOURCE   ASPECT     DEFINED            WOVEN              ACCESS
0         default  fastOuter  service.go:22      service.go:53
0         default  dynMiddle  service.go:24      service.go:53      dynamic (exthelper.TrimAndInspect)
0         default  fastInner  service.go:49      service.go:53
~~~

> 降档层内如果拼错参数名、类型不匹配或结果下标越界，编译期无法提前捕获，会在运行时触发清晰 panic；未读取的动态注解提供者依然严格执行 **0 次**。

### 9.3 禁止的 `p` 传递写法（编译期拒绝）与替代方案

| 禁止写法 | 报错原因 | 正确替代写法 |
| --- | --- | --- |
| `go func() { _ = p.Proceed() }()` | 切面返回后帧已关闭，异步并发读写栈槽位不安全 | 先取出普通值再开协程；超时改用 `p.ProceedContext(childCtx)` |
| `saved = p` / `ch <- p` / `s.pt = p` | 逃逸到全局变量、结构体字段、channel、切片或 map | 只在本次同步调用链中传递局部变量 |
| `defer aop.SetResult(p, 0, v)` / `defer p.Proceed()` | `defer` 中只允许读取 `Point`，禁止写参数/写结果/委托 | 把 `SetArg` / `SetResult` / `Proceed` 写在普通控制流里 |
| `any(p)` / `append(nil, p)` / `panic(p)` | 类型转换与 builtin 绕过生命周期检查 | 保持 `aop.Point` 静态类型直接传参 |

---

## 10. 跨包复用、无侵入织入第三方库与 15 个真实库实战

### 10.1 跨包复用切面（策略包 → 业务包）

把通用的审计、鉴权、脱敏切面单独放在策略包里，业务包直接导入并传给 `aop.WithAspect(...)`。因为策略包里的 `Audit` 结构体及其私有 helper 都属于同一个策略包，**跨包绑定到业务方法时依然走 0 分配快路径，且享受完整编译期参数校验**：

策略包 `sharedaudit`：

~~~go
package sharedaudit

import (
	"context"
	"log/slog"
	"strings"

	"github.com/hyperf/hf/aop"
)

type Audit struct {
	aop.RequireContext
	Event string
}

func (a Audit) Process(ctx context.Context, p aop.Point) error {
	key := a.readKey(p) // 调用本策略包私有方法：跨包织入时仍走 0 分配快路径
	err := p.Proceed()
	slog.InfoContext(ctx, a.Event, "method", p.Meta().Method, "key", key, "err", err)
	return err
}

func (Audit) readKey(p aop.Point) string { return aop.Arg[string](p, "key") }

// 也可直接导出函数切面供其他包用 aop.Func(sharedaudit.TrimKey) 复用
func TrimKey(_ context.Context, p aop.Point) error {
	aop.SetArg(p, "key", strings.TrimSpace(aop.Arg[string](p, "key")))
	return p.Proceed()
}
~~~

业务包 `billing` 直接复用跨包切面：

~~~go
package billing

import (
	"context"

	"example.org/app/sharedaudit"
	"github.com/hyperf/hf/aop"
)

type Service struct{}

func (*Service) Charge(ctx context.Context, key string) (string, error) {
	return "charged:" + key, nil
}

var _ = aop.Require(aop.Weave(
	(*Service).Charge,
	aop.WithAspect(
		sharedaudit.Audit{Event: "billing.charge"},
		aop.Func(sharedaudit.TrimKey),
	),
))
~~~

### 10.2 确定切面的目标模块

把 `aop.Weave` 写在应用入口或由它直接、间接导入的应用包里。入口没有导入规则所在的包时，这条规则不会生效。当前包、兄弟包、生成代码（如 `gorm/gen`）和 `GOMODCACHE` 中的依赖使用同一套语法。

- **直接传跨包符号**：`aop.Weave((*grpc.ClientConn).Invoke, ...)`、`aop.Weave(zap.Stringers[time.Duration], ...)`。适合目标类型与方法均已导出的场景，享完整 IDE 跳转和编译期类型检查。
- **使用 `Match(...).In(pkgPath)`**：`aop.Weave(aop.Match("cmdable.Get").In("github.com/redis/go-redis/v9"), ...)`。适合批量匹配，或直接切入目标包里的**未导出类型、未导出方法与私有函数**（如 `go-redis` 的 `cmdable.Get`、`echo/v4` 的 `context.JSON`、`zerolog` 的 `Event.msg`、`gorm/gen` 生成的 `itemDo.First`）。`In` 与 `Exclude` 可按任意顺序链式调用，每个规则链最多包含一个 `In`，参数须为编译期字符串常量。

编译期间，HF 在临时 overlay 中将跨包规则合成为目标包的虚拟绑定文件，原始源码、`go.mod` 与 `GOMODCACHE` 全程保持只读不变。跨包规则需要满足以下边界：

| 规则维度 | 行为与限制 |
| --- | --- |
| 目标范围 | 支持当前构建依赖图内的任意模块包（本模块兄弟包、工作区其他模块、第三方依赖）；**不支持 Go 标准库与非模块包** |
| 符号与常量引用 | 跨包 `Weave` 不能引用声明包的包级变量、包级函数或包级自定义类型；支持包级常量（含 `time.Duration`、枚举等导出具名基础类型常量）、本地/重导出类型别名（含嵌套别名）以及外部包导出切面与注解 |
| 精确泛型实例 | `type User = store.Item` 不会让 `struct{User}` 与 `struct{store.Item}` 成为同一类型，两个嵌入字段的名称不同。HF 只在能保留字段名和类型身份时迁移绑定。无法表示时将类型放进双方都能使用的独立包，或在目标包内声明绑定 |
| 初始化顺序 | 跨包构造函数在目标包的变量初始化阶段执行，早于该包的 `init()`。如果目标包有 `init()`，请避免在构造参数或静态注解里读取它的包级变量或调用它的函数。使用常量或独立配置包，调用时才能确定的值可放进动态注解提供者 |
| 导入环检查 | 目标包织入时会引入切面或注解所在的包；若该包反过来依赖目标包形成导入环，HF 会在编译前直接报错并打印完整环路路径。把切面抽到不依赖目标包的独立包即可解除 |
| `aop.Require` 防漏 | 因为跨包规则就写在应用自己的 Go 源码中，用 `aop.Require(...)` 包住后，哪怕目标在第三方依赖里，原生 `go test` / `go build` 也会在包初始化阶段立即 panic |
| 外部测试绑定 | 在 `package foo_test` 中对被测包 `foo` 写的跨包 `Weave` 会自动仅作用于 `foo` 的测试变体，可引用 `export_test.go` 导出的符号 |
| 独立组件与子模块归属 | 应用不会自动织入外部独立组件模块内部声明的绑定（组件内 `Require` 会报错，可选绑定报 `dependency_binding` 警告，`--strict` 拒绝）；应用需要增强组件或依赖时，直接在应用模块源码里写跨包 `aop.Weave` 即可。用 `hf go run main.go` 指定显式文件时，HF 按源文件所在目录最近的 `go.mod` 判断归属 |
| 多个构建或测试入口 | 一条命令只编译一次共享依赖。若不同入口对同一共享包的跨包规则不同，HF 会提示 `run separately`。请分开构建或测试，或把相同规则移到两个入口都导入的包里 |
| 带版本号的第三方库 | 织入 `GOMODCACHE` 中的包时，命令行和 `GOFLAGS` 均不能设置 `-modfile`。目标包须能合法导入切面包，第三方库无法导入应用的 `internal` 包 |
| 历史 `.hf/aop/` 目录 | 已彻底移除；项目或工作区根目录若仍存在 `.hf/aop/` 下的 `.go` 文件，构建与检查会直接报错提示迁移（详见[迁移指南](aop-migration.md#从旧版编译期-aop-升级)） |

例如，`store.init()` 会设置 `store.Label`。在 `aop.WithAspect(policy.New(store.Label))` 中读取这个变量可能得到空值。若要在每次调用时读取已加载的配置，可以把读取放到注解提供者里。下面假设 `policy.Trace` 会通过 `aop.Annotation[policy.Note](p)` 读取该注解。

~~~go
var _ = aop.Require(aop.Weave(
	store.Run,
	aop.WithAspect(aop.Func(policy.Trace)),
	aop.WithAnnotation(func() policy.Note {
		return policy.Note{Label: store.Label}
	}),
))
~~~

### 10.3 真实第三方库与生成代码实战（15 个 CI 实测案例）

下面 15 个真实案例直接摘自 HF 仓库的 [`aop/testdata/clients/`](https://github.com/hyperf/hf/tree/main/aop/testdata/clients) 集成测试套件，全部在 CI 中同时跑通 `go test`（原生无织入）与 `hf test -race`（编译期织入）双模式验证，不改动 `go.mod` 和模块缓存。

#### 共享探针包（`probe`）

按无环原则，把通用切面放在不依赖任何客户端库的独立 `probe` 包中（测试里用包级变量做串行记录，生产环境请改为按请求隔离的日志/指标）。先看最核心的 `probe/probe.go`（与仓库 `aop/testdata/clients/probe/probe.go` 完全一致）：

~~~go
// Package probe is imported by the client bindings and cannot import the clients.
package probe

import (
	"context"

	"github.com/hyperf/hf/aop"
)

// The tests call the selected methods synchronously and run in sequence.
var (
	Calls        []string
	LastGetValue string
)

func Trace(_ context.Context, p aop.Point) error {
	Calls = append(Calls, p.Meta().Method)
	return p.Proceed()
}

type stringValuer interface {
	comparable
	Val() string
}

func RewriteGet[R stringValuer](_ context.Context, p aop.Point) error {
	if aop.Arg[string](p, "key") == "alias" {
		aop.SetArg(p, "key", "key")
	}
	if err := p.Proceed(); err != nil {
		return err
	}
	var zero R
	if cmd, ok := aop.Result[R](p); ok && cmd != zero {
		LastGetValue = cmd.Val()
	}
	return nil
}
~~~

同包其余场景切面（对应 `probe/web_db.go`、`probe/logging.go`、`probe/messaging.go`）：

~~~go
// Web / DB 切面（改写 Gin/Echo 状态码、改写 Resty URL、强类型改写 gorm/gen 结果）
func BumpStatus(_ context.Context, p aop.Point) error {
	Calls = append(Calls, p.Meta().Method)
	if aop.Arg[int](p, "code") == 200 {
		aop.SetArg(p, "code", 201)
	}
	return p.Proceed()
}

func RewriteURL(_ context.Context, p aop.Point) error {
	Calls = append(Calls, p.Meta().Method)
	aop.SetArg(p, "url", aop.Arg[string](p, "url")+"?woven=1")
	return p.Proceed()
}

func RewriteItem(_ context.Context, p aop.Point) error {
	Calls = append(Calls, p.Meta().Method)
	if err := p.Proceed(); err != nil {
		return err
	}
	if item, ok := aop.Result[*model.Item](p); ok && item != nil {
		item.Name = "woven:" + item.Name
	}
	return nil
}

// 日志注解监听与字段切面（Zap / Zerolog）
type Prefix struct{ Text string }

var _ = aop.OnAnnotation[Prefix](aop.Func(prefixMessage), aop.WithPriority(10))

func prefixMessage(_ context.Context, p aop.Point) error {
	prefix, ok := aop.Annotation[Prefix](p)
	if !ok {
		panic("missing log prefix")
	}
	Calls = append(Calls, "prefix")
	aop.SetArg(p, "msg", prefix.Text+aop.Arg[string](p, "msg"))
	return p.Proceed()
}

func TraceField(_ context.Context, p aop.Point) error {
	Calls = append(Calls, p.Meta().Method+"/"+aop.Arg[string](p, "key"))
	return p.Proceed()
}

func RecordFields[F any](_ context.Context, p aop.Point) error {
	Calls = append(Calls, p.Meta().Method)
	if fields := aop.Arg[[]F](p, "fields"); len(fields) > 1 {
		aop.SetArg(p, "fields", fields[:1])
	}
	return p.Proceed()
}

// 消息中间件切面（Franz-Go 改参、NATS 0-alloc 短路/改结果、AMQP 泛型结构体短路拦截）
func ReplaceValue(_ context.Context, p aop.Point) error {
	if aop.Arg[string](p, "value") == "draft" {
		aop.SetArg(p, "value", "published")
	}
	return p.Proceed()
}

func ReadHeader(_ context.Context, p aop.Point) error {
	if aop.Arg[string](p, "key") == "private" {
		aop.SetValue(p, "redacted")
		return nil
	}
	if err := p.Proceed(); err != nil {
		return err
	}
	if value, ok := aop.Result[string](p); ok && value == "draft" {
		aop.SetResult(p, 0, "published")
	}
	return nil
}

var ErrBlocked = errors.New("blocked table")

type CheckTable[T ~map[string]any] struct{ aop.RequireError }

func (CheckTable[T]) Process(_ context.Context, p aop.Point) error {
	Calls = append(Calls, p.Meta().Method)
	if aop.Receiver[T](p)["blocked"] == true {
		return ErrBlocked
	}
	return p.Proceed()
}
~~~

#### ① Web 框架与 HTTP 客户端：Gin、Echo、Resty、Gorilla WebSocket

- **Gin**：直接切 `(*gin.RouterGroup).GET`、`(*gin.Engine).ServeHTTP` 与 `(*gin.Context).JSON`（实时改写状态码）。
- **Echo**：`echo.Context` 是接口，底层实现 `*context` 未导出；用 `Match("context.JSON").In("github.com/labstack/echo/v4")` 直接切入其未导出实现。
- **Resty**：拦截 `(*resty.Request).Execute` 动态改写请求 URL。
- **Gorilla WebSocket**：同时切顶层函数 `websocket.NewPreparedMessage` 与指针方法 `(*websocket.Conn).WriteMessage`。

~~~go
// Gin
var (
	_ = aop.Weave((*gin.RouterGroup).GET, aop.WithAspect(aop.Func(probe.Trace)))
	_ = aop.Weave((*gin.Engine).ServeHTTP, aop.WithAspect(aop.Func(probe.Trace)))
	_ = aop.Weave((*gin.Context).JSON, aop.WithAspect(aop.Func(probe.BumpStatus)))
)

// Echo（切导出 ServeHTTP + 未导出 *context.JSON）
var (
	_ = aop.Weave((*echo.Echo).ServeHTTP, aop.WithAspect(aop.Func(probe.Trace)))
	_ = aop.Weave(
		aop.Match("context.JSON").In("github.com/labstack/echo/v4"),
		aop.WithAspect(aop.Func(probe.BumpStatus)),
	)
)

// Resty
var (
	_ = aop.Weave((*resty.Client).R, aop.WithAspect(aop.Func(probe.Trace)))
	_ = aop.Weave((*resty.Request).Execute, aop.WithRequireError(), aop.WithAspect(aop.Func(probe.RewriteURL)))
)

// Gorilla WebSocket
var (
	_ = aop.Weave(websocket.NewPreparedMessage, aop.WithAspect(aop.Func(probe.Trace)))
	_ = aop.Weave((*websocket.Conn).WriteMessage, aop.WithAspect(aop.Func(probe.Trace)))
)
~~~

#### ② 数据库与缓存：GORM、GORM Gen（真实生成代码）、sqlx、go-redis/v9

- **GORM**：`Match("DB.Where", "DB.Find", "DB.Exec", "DB.Transaction").In("gorm.io/gorm")` 覆盖查询与事务回滚。
- **GORM Gen**：`gorm/gen` 生成的强类型 DAO（如 `genquery.Use(db).WithContext(ctx).Item.First()`）中，`item` 与 `itemDo` 都是未导出结构体；可以直接三层齐切——导出 `(*genquery.Query).WithContext`、未导出强类型 `itemDo.Create/First/Find`（切面用 `aop.Result[*model.Item](p)` 零反射强类型改写结果）以及 `gorm.io/gen` 自身的 `(*gen.DO).Count`。
- **sqlx**：带 `WithRequireContext()` / `WithRequireError()` 切入 `NamedExecContext` / `GetContext` / `SelectContext`。
- **go-redis/v9**：`(*redis.Client).Pipelined` 声明在 `*Client` 上，直接写方法表达式；`Get`/`MGet` 声明在未导出的嵌入类型 `cmdable` 上，用 `Match("cmdable.MGet", "cmdable.Get").In(...)` 织入一次即可同时覆盖 `Client`、`ClusterClient`、`Ring`、`Pipeline`。

~~~go
// GORM
var _ = aop.Weave(
	aop.Match("DB.Where", "DB.Find", "DB.Exec", "DB.Transaction").In("gorm.io/gorm"),
	aop.WithAspect(aop.Func(probe.Trace)),
)

// GORM Gen（真实生成的 genquery 包 + gorm.io/gen 自身）
var (
	_ = aop.Weave((*genquery.Query).WithContext, aop.WithRequireContext(), aop.WithAspect(aop.Func(probe.Trace)))
	_ = aop.Weave(
		aop.Match("itemDo.Create", "itemDo.Find").In("example.org/aopclients/genquery"),
		aop.WithAspect(aop.Func(probe.Trace)),
	)
	_ = aop.Weave(
		aop.Match("itemDo.First").In("example.org/aopclients/genquery"),
		aop.WithAspect(aop.Func(probe.RewriteItem)),
	)
	_ = aop.Weave((*gen.DO).Count, aop.WithRequireError(), aop.WithAspect(aop.Func(probe.Trace)))
)

// sqlx
var (
	_ = aop.Weave((*sqlx.DB).NamedExecContext, aop.WithRequireContext(), aop.WithRequireError(), aop.WithAspect(aop.Func(probe.Trace)))
	_ = aop.Weave((*sqlx.DB).GetContext, aop.WithRequireContext(), aop.WithRequireError(), aop.WithAspect(aop.Func(probe.Trace)))
	_ = aop.Weave((*sqlx.DB).SelectContext, aop.WithRequireContext(), aop.WithRequireError(), aop.WithAspect(aop.Func(probe.Trace)))
)
~~~

完整的 `go-redis/v9` 绑定文件（与仓库 `aop/testdata/clients/redis.go` 完全一致，无需 `.hf/aop`，直接放在业务包中）：

~~~go
package clients

import (
	"example.org/aopclients/probe"
	"github.com/hyperf/hf/aop"
	"github.com/redis/go-redis/v9"
)

var (
	_ = aop.Weave(
		(*redis.Client).Pipelined,
		aop.WithRequireContext(), aop.WithRequireError(),
		aop.WithAspect(aop.Func(probe.Trace)),
	)
	_ = aop.Weave(
		aop.Match("cmdable.MGet", "cmdable.Get").In("github.com/redis/go-redis/v9"),
		aop.WithAspect(aop.Func(probe.Trace)),
	)
	_ = aop.Weave(
		aop.Match("cmdable.Get").In("github.com/redis/go-redis/v9"),
		aop.WithAspect(aop.Func(probe.RewriteGet[*redis.StringCmd])),
	)
)
~~~

#### ③ RPC 与消息队列：gRPC、NATS、Franz-Go、RabbitMQ (`amqp091-go`)

- **gRPC**：切入 `(*grpc.ClientConn).Invoke` 与 `NewStream`（覆盖 Unary 与流式取消）。
- **NATS**：演示常量拼接带 `.go` 后缀包路径、`Match.In.Exclude` 组合、显式泛型实例化 `Weave`、**真实第三方库 `0 allocs/op` 短路与改写**，以及 `aop.Require` 防漏守卫。
- **Franz-Go**：演示单条 `Weave` 串联多切面与本地类型别名 `type record = kgo.Record`。
- **RabbitMQ (`amqp091-go`)**：演示泛型结构体切面 `probe.CheckTable[amqp.Table]{}` 短路返回错误，以及切入第三方包私有函数 `validateField`。

~~~go
// gRPC
var (
	_ = aop.Weave((*grpc.ClientConn).Invoke, aop.WithRequireContext(), aop.WithRequireError(), aop.WithAspect(aop.Func(probe.Trace)))
	_ = aop.Weave((*grpc.ClientConn).NewStream, aop.WithRequireContext(), aop.WithRequireError(), aop.WithAspect(aop.Func(probe.Trace)))
)

// NATS（Header.Get 实测 0 allocs/op）
const natsPath = "github.com/nats-io/" + "nats.go"

var (
	_ = aop.Weave(
		aop.Match("Header.*").In(natsPath).Exclude("Header.Get", "Header.Values", "Header.Del"),
		aop.WithAspect(aop.Func(probe.Trace)),
	)
	_ = aop.Require(aop.Weave[func(nats.Header, string) string](nats.Header.Get, aop.WithAspect(aop.Func(probe.ReadHeader))))
)

// Franz-Go（多切面 + 本地类型别名）
type record = kgo.Record

var (
	_ = aop.Weave(kgo.KeyStringRecord, aop.WithAspect(aop.Func(probe.Trace), aop.Func(probe.ReplaceValue)))
	_ = aop.Weave((*record).AppendFormat, aop.WithRequireError(), aop.WithAspect(aop.Func(probe.Trace)))
)

// RabbitMQ amqp091-go（泛型结构体切面 + 第三方私有函数）
var (
	_ = aop.Weave(amqp.Table.Validate, aop.WithAspect(probe.CheckTable[amqp.Table]{}))
	_ = aop.Weave(aop.Match("validateField").In("github.com/rabbitmq/amqp091-go"), aop.WithAspect(aop.Func(probe.Trace)))
)
~~~

#### ④ 日志与定时任务：Zap、Zerolog、Cron

- **Zap**：在 `(*zap.Logger).Info` 上同时绑泛型函数切面与静态注解（自动触发 `probe` 中注册的 `OnAnnotation[Prefix]`），并精确织入泛型函数实例 `zap.Stringers[time.Duration]`（`zap.Stringers[time.Time]` 不受影响）。
- **Zerolog**：切入未导出方法 `Event.msg`，并附着动态注解提供者 `func(m aop.Meta) probe.Prefix`。
- **Cron**：演示 `Exclude` 写在 `In` 之前的链式写法，同时覆盖导出函数、通配符方法与私有函数 `parseDescriptor`。

~~~go
// Zap（泛型切面 + 跨包注解监听 + 精确泛型函数实例）
var (
	_ = aop.Weave((*zap.Logger).Info,
		aop.WithAspect(aop.Func(probe.RecordFields[zap.Field])),
		aop.WithAnnotation(probe.Prefix{Text: "audit/"}),
	)
	_ = aop.Weave(zap.Stringers[time.Duration], aop.WithAspect(aop.Func(probe.TraceField)))
)

// Zerolog（切第三方私有方法 + 动态注解提供者）
var _ = aop.Weave(
	aop.Match("Event.msg").In("github.com/rs/zerolog"),
	aop.WithAnnotation(func(m aop.Meta) probe.Prefix { return probe.Prefix{Text: m.Method + "/"} }),
)

// Cron（Exclude 在 In 前面 + 导出/私有函数混切）
var _ = aop.Weave(
	aop.Match("ParseStandard", "Parser.*", "parseDescriptor").Exclude("Parser.Parse").In("github.com/robfig/cron/v3"),
	aop.WithAspect(aop.Func(probe.Trace)),
)
~~~

#### ⑤ 遇到方法提升（Promoted Method）怎么改？

Go 结构体嵌入另一类型时，嵌入类型的方法会提升到外层结构体上。为了防止静默扩大织入范围（例如切 `(*redis.Client).Get` 意外连带切到 `Pipeline`、`ClusterClient`）或导致 `aop.Receiver` 类型货不对板，HF 拒绝直接织入提升方法。诊断会指出声明该方法的接收者。若它来自标准库，请在业务包中封装调用，再织入包装函数。

| 误写的提升方法 | 编译器直接给出的修正提示 |
| --- | --- |
| `(*redis.Client).Get` | `promoted method Get: select its declaring receiver via aop.Match("cmdable.Get").In("github.com/redis/go-redis/v9")` |
| `(*gin.Engine).GET` | `promoted method GET: select its declaring receiver (*gin.RouterGroup).GET` |
| `(*gorm.DB).Apply` | `promoted method Apply: select its declaring receiver (*gorm.Config).Apply` |
| `(*sqlx.DB).ExecContext` | `promoted method ExecContext: (*sql.DB).ExecContext belongs to the Go standard library and cannot be woven` |
| `(*genquery.QueryTx).WithContext` | `promoted method WithContext: select its declaring receiver (*genquery.Query).WithContext` |

#### ⑥ 验证跨包与第三方织入

在 HF 仓库根目录运行 `make test-aop-clients`，脚本会将客户端示例复制到临时模块并设置本地依赖。下面是进入已配置模块后可以单独执行的检查。根包和 `guard` 对 NATS 使用不同的规则，需要分别运行。

~~~sh
go mod verify
hf aop explain -from ./guard github.com/nats-io/nats.go Header.Get
hf aop check --strict ./guard
go test -race -count=1 . -args -mode=native
hf test -race -count=1 . -args -mode=woven
hf test -race -count=1 ./guard
go mod verify
~~~

`-from ./guard` 用于限定发现跨包绑定的来源包范围（默认扫描 `./...`）。若在跨包规则上加了 `aop.Require(...)`，直接运行原生 `go test ./guard` 会在包初始化阶段立即报 `panic: aop: required weaving was not applied`，而 `hf test ./guard` 正常织入通过。使用 HF 装配的应用还可运行 `hf build .` 并核对 `dist` 中的产物。

---

## 11. 切面单测（`aop/aoptest`）与端到端测试

### 11.1 用 `aop/aoptest` 快速单测切面逻辑

普通 `go test` 无需织入即可直接测试切面本身的分流、改参、重试与错误传播：

~~~go
package orders

import (
	"context"
	"errors"
	"testing"

	"github.com/hyperf/hf/aop"
	"github.com/hyperf/hf/aop/aoptest"
)

func TestGuardAspect(t *testing.T) {
	type routeTag struct{ Scope string }

	key := "private"
	out := ""
	called := false

	err := aoptest.Run(
		t.Context(),
		Guard{Blocked: "private"},
		aoptest.WithMeta(aop.Meta{Package: "orders", Receiver: "*Service", Method: "Load", HasContext: true, HasError: true}),
		aoptest.WithReceiver(&Service{}),
		aoptest.WithArg("key", &key),
		aoptest.WithResult(0, &out),
		aoptest.WithAnnotation(routeTag{Scope: "orders"}),
		aoptest.WithProceed(func(ctx context.Context) error {
			called = true
			out = "order:" + key
			return nil
		}),
	)
	if !errors.Is(err, ErrBlocked) || called || out != "" {
		t.Fatalf("got err=%v called=%t out=%q", err, called, out)
	}
}
~~~

### 11.2 分清 `aoptest.Run` 与 `hf test` 各自保证什么

`aoptest.Run` 验证切面的**运行时逻辑**，但不经过编译期静态分析。例如下面这段在 `defer` 中写结果的切面：

~~~go
func badDefer(_ context.Context, p aop.Point) error {
	defer aop.SetResult(p, 0, "late")
	return p.Proceed()
}
~~~

- 在 `go test` 中直接调用 `aoptest.Run(..., aop.Func(badDefer), ...)` 不会报编译错；
- 在真实应用里用 `hf test` 编译织入时，编译器会直接拒绝并报错：`cannot defer SetResult; only Point reads are allowed in deferred code`。

因此最佳实践是：**切面复杂分支用 `aoptest.Run` 跑快单测，真实绑定、签名匹配和多层顺序一律用 `hf test -race -count=1 ./...` 兜底验收。**

---

## 12. 如何写出 0 分配最高性能切面

HF 对核心场景设置了严格的自动化分配门禁（跨 Go 1.26 / 1.27 / 1.28rc1 全部 0 分配）。了解哪些写法 0 分配、哪些写法会分配，可以让你只在真正需要时才付出成本。

| 场景 / 写法 | 预期分配 | 说明与建议 |
| --- | --- | --- |
| 直接用 `p`（`Proceed`、`Retry`、`Arg`/`SetArg`、`Result`/`SetResult`、`ProceedContext`、`Annotation`、`Receiver[*Svc]`、多层切面） | **0 B/op, 0 allocs/op** | 默认快路径，全部留在栈上 |
| 同包辅助函数 `record(p)` 与 Aspect 自身方法 `a.check(p)` | **0 B/op, 0 allocs/op** | 只要 `p` 不逃逸到外部，逃逸分析仍可保持 0 分配（如 `AOP/SamePackageHelper`） |
| 泛型切面保留泛型业务类型，**显式声明 `p aop.Point`** | **0 B/op, 0 allocs/op** | 如 `func Trace[T ~int](ctx context.Context, p aop.Point) error` |
| 把 `Point` 本身抽象成类型参数 `Trace[P interface{ Proceed() error }](ctx, p P)` | 非 0 alloc（约 192 B / 6 allocs） | 热路径请显式写 `p aop.Point`，不要把 `Point` 泛型化 |
| 多字值接收者经 `aop.Receiver[SomeInterface](p)` 读接口 | 24 B/op, 1 alloc/op | Go 原生值转接口装箱成本（与非内联原生调用一致）；读精确值接收者 `Receiver[ValBox]` 或指针接收者接口均为 **0 alloc** |
| 临时变参字面量 `fn(1, 2)` 经 `SetArg` 原地重切写回 | 16 B/op, 1 alloc/op | 只读变参或调用方复用已有切片 `fn(vals...)` 均为 **0 alloc** |
| 跨包 helper `ext.Log(p)`、接口/回调、动态变量名/下标 | 非 0 alloc（仅影响当前层） | 触发自动降档，全量打包槽位；热路径建议先取出值再传普通参数，或拆成独立跨包 `Aspect` |

### 五条性能最佳实践

1. **热路径用 `hf aop explain` 巡检**：确认高频入口没有意外出现 `dynamic (...)` 标记。
2. **跨包复用优先写独立 `Aspect`**：把通用审计/限流写成跨包结构体切面并通过 `aop.WithAspect` 叠上去，比把 `p` 传给跨包工具函数少全量槽位分配，还能享编译期查错。
3. **泛型切面始终显式写 `p aop.Point`**：只把业务类型放进类型参数 `[T any]`。
4. **高频方法优先指针接收者或读精确接收者类型**：避免对多字值接收者反复做接口装箱。
5. **用基准实测守住回归**：对核心入口跑 `hf test -run '^$' -bench . -benchmem ./...` 核对 `0 B/op, 0 allocs/op`。

---

## 13. 已知使用限制与上线检查清单

### 13.1 为什么不能 `go func(p)`？（附正确替代写法）

`Point` 指向的是当前这次函数调用的栈上参数和返回值槽位，切面一旦 `return`，外层 `defer frame.Close()` 会立刻作废句柄。若把 `p` 交给 goroutine，后台协程会在主协程释放帧或返回业务结果的同时读写同一块内存，引发竞态或语义错误。

- **异步日志/上报**：先同步取出普通值，再丢进 `go func`：
  ~~~go
  key := aop.Arg[string](p, "key")
  method := p.Meta().Method
  go func() { asyncAudit(method, key) }()
  return p.Proceed()
  ~~~
- **超时控制**：不要用 `go func() { done <- p.Proceed() }()` 配合 `select`，直接通过 `p.ProceedContext(childCtx)` 把 deadline 传给下游响应取消。

### 13.2 完整限制清单

- **同步生命周期**：禁止 `go` 使用 `p`，禁止把 `p` 存进全局变量、结构体字段、切片/map、channel 或延迟返回的闭包，禁止类型转换（`any(p)` / `aop.Point(p)`）及 `append`/`new`/`panic` 等 builtin 传递 `p`。
- **参数和返回值**　不要把 `p` 或其别名赋给闭包的具名返回值，也不要用 `SetArg`、`SetValue`、`SetResult` 把它写入业务数据。直接写入 `Point` 时，即使业务类型为 `any`，编译期检查也会拒绝。通过函数变量间接调用这些写入函数时，传入 `Point` 或 `*Point` 会在修改槽位前触发 panic。要保留方法名，先读出 `p.Meta().Method`。
- **辅助函数的织入范围**　不要把 `p` 传给已织入的同包辅助函数。即使原函数只读取方法名，包装它的切面也能接触到 `p`。可以先取出方法名再传入，或把辅助函数从匹配范围中排除。HF 按实际命中的泛型实例和监听器判断。只织入 `read[string]` 时，仍可延迟调用只读的 `read[int](p)`。只有元数据且没有匹配监听器的注解也不影响只读检查。
- **延迟调用只读**　`defer` 中可以读取 `Meta`、`Arg`、`Result`、`Receiver`、`Annotation`。例如，`defer audit.LogTag[Tag](p)` 可以调用跨包泛型函数，HF 会用实际的 `Tag` 类型检查函数体。如果它又把 `p` 交给已织入的函数，HF 无法确认整个调用只读，会拒绝这条 `defer`。禁止延迟调用 `SetArg`、`SetValue`、`SetResult`、`Proceed`、`ProceedContext`，也不能把 `Point` 延迟传给无法确认只读的辅助函数。局部函数变量只有在编译器可以追踪到确定的只读实现时才能用于 `defer`。
- **目标与参数边界**：不支持织入 `init` 函数和函数体直接调用 `recover()` 的目标（切面内部可以正常 `recover()` 下游 panic）；匿名参数（`func Foo(int)`）与空白参数（`_ int`）不能通过 `Arg` 按名访问。
- **构建入口与可复现构建**：必须通过 `hf go` / `hf test` / `hf build` 构建；织入带版本号的第三方依赖时，HF 会在用户缓存目录（`hf/aop/v1`）生成只读替换副本，同一缓存根目录下重复构建字节一致，跨机器要实现字节级可复现构建需统一缓存根目录（`HOME` / `XDG_CACHE_HOME` / `LocalAppData`）。

### 13.3 上线前检查清单

1. 鉴权、风控、缓存一致性等不可静默跳过的切面（含跨包和第三方库规则）一律包上 `aop.Require(...)`。
2. CI 统一跑 `hf aop check --strict`、`hf test -race -count=1 ./...` 和 `hf build .`（保持与开发一致的 `GOFLAGS`、平台与 `CGO_ENABLED`）。
3. 确保发布产物始终来自 `hf build` / `hf go build`（原生 `go build` 不会执行织入）。

---

## 14. CLI 命令、检查与报错排查

### 14.1 常用 CLI 命令

~~~sh
hf test -race -count=1 ./...                                         # 等价于 hf go test
hf go run .                                                          # 运行包（含跨包与第三方织入）
hf go run main.go                                                    # 显式文件模式（同样支持跨包织入）
hf build .                                                           # 生产构建
hf aop check [--strict] [--json] [PACKAGE]                           # 核对编译期绑定（及 weave 状态）
hf aop explain [-from PATTERN] [PACKAGE] <Type.method|function>      # 查看顺序、槽位与是否 dynamic 降档
hf aop usages [-from PATTERN] [PACKAGE] <aspect|annotation>          # 反查切面或注解命中的目标
hf aop preview [-from PATTERN] [PACKAGE] <Type.method|function>      # 预览织入后的入口代码
hf aop gen [--style struct|func] [--name NAME] [--dry-run] [PKG] TGT # 生成切面模板（aop_<NAME>_aspect.go）
hf aop sync [--check] [PACKAGE]                                      # 同步或校验源码注释快照
hf aop clean [PACKAGE]                                               # 清理源码注释快照
~~~

同一个应用包可以同时有本包绑定和来自其他包的跨包绑定。修改任意一处后，先用 `hf aop explain` 核对顺序，再运行 `hf aop sync --check`。快照过期时，运行 `hf aop sync` 更新注释，或用 `hf aop clean` 清除快照。同步和清理只改本模块的真实源文件，外部依赖保持原样。`hf aop gen --dry-run` 也可以为本地包里的目标预览切面模板。

对于含 `import "C"` 的本地文件，`hf aop sync` 把编译位置映射回实际源文件。先运行 `hf aop sync --check` 确认快照是否过期，更新后再检查一次。无法定位真实源文件时应先核对构建条件，避免手改 Go 缓存中的文件。

### 14.2 `hf aop check` 静态检查与 JSON 输出

要确认某个程序实际会用到哪些规则，显式指定它的 `main` 包。例如，`hf aop check --strict --json ./cmd/api` 只检查该入口的依赖图。另一个入口 `./cmd/worker` 独有的声明不会计入 API 程序，即使两个程序调用同一个目标。可以用 `hf aop explain -from ./cmd/api ./store Read` 交叉核对。查询库包会反查其他包对它的绑定，`./...` 用于检查整个模块。

外部独立组件在自己的包内声明的规则，包括指向其他包的规则，无法由应用自动织入。`aop.Require` 保护的规则会阻止生成和构建。可选规则在 `hf aop check` 中产生 `dependency_binding` 警告，严格模式会拒绝。请将绑定移到应用入口可达的应用包。

Go 包解析使用 `GOWORK=off`，不联网下载依赖，也不启动应用。仅靠 `go.work` 才能解析的依赖可能导致离线检查失败。加上 `--strict` 会将未用 `aop.Require` 保护的 `optional_binding` 警告升级为错误：

| JSON 字段 | 如何判断 |
| --- | --- |
| `compile_checked` | 为 `false` 时说明编译期分析未完成，应先修复报错再重查，不要把空数组当作没有绑定 |
| `compile` | 按目标列出编译期切面，`file` 和 `line` 指向声明绑定位置，`required` 表示是否由 `aop.Require` 保护 |
| `diagnostics` | 包含 `level`、`code` 和 `message`。默认模式允许警告通过，有错误时 `ok` 为 `false` 并以非零状态退出 |

### 14.3 常见编译期报错速查

| 报错关键词 | 原因与处理 |
| --- | --- |
| `missing parameter "x"` | 目标没有名为 `x` 的非空白参数；核对原函数参数名（区分大小写） |
| `parameter "x" has type A, got B; use aop.Arg[A]` | 泛型类型实参须与目标精确一致（具名类型与底层类型不同）；按建议修改 |
| `result N has type A, got B; use aop.Result[A]` | 结果类型不匹配；按当前文件作用域给出的建议修改 |
| `business result N is out of range` / `requires a business result` | 下标越界或目标只有末尾 `error`（`error` 由 `Proceed()` 返回，不占下标） |
| `promoted method M: select its declaring receiver ...` | 目标是嵌入类型提升的方法；直接按报错给出的声明接收者或 `aop.Match("...").In("...")` 修改 |
| `cannot preserve embedded field` | 改写会改变泛型实例的嵌入字段名。保留同名且类型相同的别名，或将绑定迁回目标包 |
| `before init` | 构造切面或静态注解时读取了目标包的状态。改用独立配置包或动态注解提供者 |
| `different cross-package AOP bindings` | 分开运行各入口的构建或测试命令 |
| `cross-package Weave on ... introduces an import cycle` | 切面或注解所在的包反过来依赖了目标包；把切面抽到不依赖目标包的独立包 |
| `cross-package Weave cannot reference package-local ...` | 跨包规则引用了声明包的包级变量、函数或自定义类型；改用导出包符号或常量 |
| `.hf/aop bindings are no longer supported` | 项目或工作区仍残留旧 `.hf/aop/` 目录；按[迁移指南](aop-migration.md#从旧版编译期-aop-升级)迁回 Go 源码后删除 |
| `legacy aop.Bind` 等旧版声明错误 | 核对 CLI、应用随附的 HF 源码和模块版本，按[迁移指南](aop-migration.md#从旧版编译期-aop-升级)成套更新 |
| `cannot defer SetResult` / `cannot defer Proceed` | `defer`（含其调用的同包 helper）只能读 `Point`，不能写或委托 |
| `Point access must be synchronous` / `cannot store Point` | 存在 `go` 异步使用或向非局部变量存储；先同步取出值再传普通变量 |
| `nil aspect <name>` / `nil annotation provider <name>` | 包初始化阶段传入了 `nil` 切面指针或 `nil` 动态注解函数；检查初始化顺序 |
| `required weaving was not applied` | 使用了原生 `go test`/`go build` 运行含 `aop.Require` 的包；改用 `hf test`/`hf go`/`hf build` |

从 `//hyperf:weave` 或旧版编译期 `aop`（`Bind`/`Before`/`Around`）升级的项目，请直接参阅[迁移指南](aop-migration.md)。
