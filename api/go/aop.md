# 切面与代码生成

[API 索引](README.md) · [开发手册](../../README.md)

编译期 AOP：[`aop`](#aop) · [`aop/aoptest`](#aopaoptest) · [`aop/runtime`](#aopruntime)

代码生成式切面：[`aspect`](#aspect) · [`weaving`](#weaving)

## aop

`github.com/hyperf/hf/aop` · [源码](https://github.com/hyperf/hf/tree/main/aop)

在目标所在包的顶层 `var _ = ...` 声明中用 `Weave` 绑定切面或注解，或用 `OnAnnotation[A]` 注册注解监听器。需要无侵入织入第三方模块时，将绑定放在应用根目录的 `.hf/aop/<import-path>/bind.go`。通过 `hf test`、`hf go run`、`hf go build` 或 `hf build` 完成编译期织入。关键切面用 `Require` 包装，未织入时会在包初始化阶段 panic（原生 Go 忽略 `.hf/aop/`，外部 `Require` 仅在走 HF 工具链或 `hf aop check` 时生效）。

- 唯一切面契约：`Aspect` 接口只含 `Process(ctx context.Context, p Point) error`，普通函数用 `Func` 适配。结构体内嵌入 `RequireContext` 或 `RequireError` 可在类型级声明签名约束，也可在 `Weave` / `OnAnnotation` 中使用 `WithRequireContext()` / `WithRequireError()`。
- 选择器与优先级：`Weave` 接受函数、方法表达式（如 `(*Reader).Read`）、精确泛型实例（如 `Load[int]`、`(*Store[int]).At[string]`）或 `Match(...).Exclude(...)`。`WithPriority` 接受编译期 `int` 常量（默认 `0`，数值大者在外层；同优先级按声明与文件序稳定排序）。
- 结构体注解与监听：`WithAnnotation` 接受具名非切面结构体值或动态提供者（`func() A`、`func(Meta) A`），目标声明上方也可用 `//hyperf:annotation` 附着常量字段注解。`OnAnnotation[A]` 将注解与切面解耦，支持跨包监听。
- `Point` 访问器：切面体内直接用法、局部别名、立即闭包、未织入的同包静态辅助函数和 Aspect 自身未织入的方法留在**零分配快路径**并接受编译期强校验；同步跨包函数、接口、回调、非常量参数名/下标自动仅对该层降档为全量槽位（动态注解按需惰性求值）。捕获 `Point` 的回调必须能证明同步执行。请[核对辅助函数的织入范围](../../core/aop.md#132-完整限制清单)，尤其是泛型实例、跨包延迟调用和缓存加载函数。禁止 `go` 异步使用、`defer` 写入或委托，以及切面返回后复用。

| 目的 | 操作与语义 |
| --- | --- |
| 元信息与接收者 | `p.Meta()` 返回目标包、接收者、方法名与 `HasContext`/`HasError`；`Receiver[T](p)` 取精确接收者或它实现的接口 |
| 读写参数 | `Arg[T](p, name)` 读取具名参数（变参为切片 `[]T`）；`SetArg(p, name, value)` 修改本层参数，对后续各轮 `Proceed` 生效 |
| 委托与上下文 | `p.Proceed()` 用本层默认参数与上下文执行下一层，可在同步循环中串行重试；`p.ProceedContext(ctx)` 仅覆盖本轮上下文（`nil` 时当轮用 `context.Background()`） |
| 读写业务结果 | `Result[T](p, index...)` 默认读第 0 项，返回 `(value, written)` 区分未写与显式零值；`SetValue(p, value)` 写第 0 项，`SetResult(p, index, value)` 写指定项。两个写入函数均无返回值，末尾 `error` 不占下标 |
| 读取注解 | `Annotation[A](p)` 返回 `(value, present)`，未绑定时返回 `(zero, false)` |

完整设计与实战示例见[编译期 AOP 手册（`aop`）](../../core/aop.md)。

### 声明绑定与注解监听

~~~text
func Match(patterns ...string) Matcher
func OnAnnotation[A any](aspect Aspect, opts ...weaveOption) annotationRule
func Require(rules ...rule) rule
func Weave[T any](target T, opts ...weaveOption) rule
func WithAnnotation(annotations ...any) weaveOption
func WithAspect(aspects ...Aspect) weaveOption
func WithPriority(priority int) weaveOption
func WithRequireContext() weaveOption
func WithRequireError() weaveOption

type Aspect interface{Process(ctx context.Context, p Point) error}

type Func func(ctx context.Context, p Point) error
    func (Func).Process(ctx context.Context, p Point) error

type Matcher struct
    func (Matcher).Exclude(patterns ...string) Matcher

type Meta = aop/runtime.Meta

type Point = aop/runtime.Point

type RequireContext struct

type RequireError struct

type UnhandledError = aop/runtime.UnhandledError
~~~

### 访问调用参数、结果与注解

~~~text
func Annotation[A any](p Point) (A, bool)
func Arg[T any](p Point, name string) T
func Receiver[T any](p Point) T
func Result[T any](p Point, index ...int) (T, bool)
func SetArg[T any](p Point, name string, value T)
func SetResult[T any](p Point, index int, value T)
func SetValue[T any](p Point, value T)
~~~

## aop/aoptest

`github.com/hyperf/hf/aop/aoptest` · [源码](https://github.com/hyperf/hf/tree/main/aop/aoptest)

用于在不经过编译期织入的普通 `go test` 中独立单测切面逻辑。`Run` 构造真实运行时帧执行 `aspect.Process(ctx, p)`，并在返回后自动关闭帧，适合快速覆盖分支、重试、短路和错误传播。但单测不会执行编译期静态检查（如 `defer aop.SetResult` 或参数签名不匹配），真实织入行为仍需通过 `hf test` 验证。

`WithArg("ctx", &arg)` 绑定的参数与传给 `Run` 的上下文相互独立。模拟时，`ProceedContext(c)` 只对本次调用生效，下一次 `Proceed()` 仍传入 `Run` 的上下文。若切面用 `SetArg` 改写了目标的上下文首参，请用真实织入测试确认下游收到的值。

~~~text
func Run(ctx context.Context, aspect aop.Aspect, opts ...Option) error
func WithAnnotation[A any](value A) Option
func WithArg[T any](name string, ptr *T) Option
func WithMeta(m aop.Meta) Option
func WithProceed(fn func(context.Context) error) Option
func WithReceiver(recv any) Option
func WithResult[T any](index int, ptr *T) Option

type Option func(*config)
~~~

## aop/runtime

`github.com/hyperf/hf/aop/runtime` · [源码](https://github.com/hyperf/hf/tree/main/aop/runtime)

连接 HF 生成的织入包装与业务切面。应用源码应导入 `github.com/hyperf/hf/aop`，无需直接依赖此包。`Start`、`StartFull` 与 `StartContext` 返回按值传递的 `Frame`，调用方须在同帧内 `defer f.Close()`，保证快路径将状态留在栈上。`Close()` 会清空底层引用并立即作废 `Point`，切面返回后继续访问或重入委托会明确 panic。

~~~text
func Ann[A any](value A) Slot
func Annotation[A any](p Point) (A, bool)
func Arg[T any](p Point, name string) T
func Background() GeneratedContext
func Input[T any](name string, ptr *T) Slot
func Output[T any](index int, ptr *T) Slot
func Receiver[T any](p Point) T
func Result[T any](p Point, index []int) (T, bool)
func SetArg[T any](p Point, name string, value T)
func SetResult[T any](p Point, value T, index []int)
func Start(meta *Meta, written []bool, call func() error, slots ...Slot) Frame
func StartContext(meta *Meta, recv any, written []bool, ctx *context.Context, call func(context.Context) error, slots ...Slot) Frame
func StartFull(meta *Meta, recv any, written []bool, call func() error, ctx context.Context, callCtx func(context.Context) error, slots ...Slot) Frame

type Frame struct
    func (Frame).Close()
    func (Frame).Point() Point

type GeneratedContext = context.Context

type Meta struct
    field Meta.HasContext bool
    field Meta.HasError bool
    field Meta.Method string
    field Meta.Package string
    field Meta.Receiver string

type Point struct
    func (Point).Meta() Meta
    func (Point).Proceed() error
    func (Point).ProceedContext(ctx context.Context) error

type Slot struct

type UnhandledError struct
    field UnhandledError.Err error
    field UnhandledError.Meta Meta
    func (UnhandledError).Error() string
    func (UnhandledError).Unwrap() error
~~~

---

## aspect

`github.com/hyperf/hf/aspect` · [源码](https://github.com/hyperf/hf/tree/main/aspect)

给显式的 `Method` 入口加环绕逻辑时，多个参数或结果可合并为结构体。调用方必须使用返回的入口，直接调用原函数会绕过切面。[显式调用链示例](../../core/aspect.md#显式声明一条调用链)展示了如何把入口绑定到接收者。

| 调用 | 执行方式 |
| --- | --- |
| `Bind` | 绑定时组装一次，声明在前的切面位于外层。可重复委托给 `next`，请求状态应放在每次调用内部。 |
| `InvokeOnce` | 每次新建调用链。每层可短路或委托一次，重复委托返回零值和 `ErrNextCalled`。 |
| `BindRules` | 绑定时按区分大小写的完整方法名匹配，`Read*` 可选中 `ReadOne`。同一规则命中多次只选一次。高优先级在外，同优先级按声明顺序。命中后每次调用沿用 `InvokeOnce` 的委托限制。 |

空方法体、空切面和切面返回空函数都会报错。`BindRules` 要求合法的方法标识符，每条规则至少含一个合法模式，未命中任何规则时直接返回方法体。

~~~text
var ErrNextCalled error

func BindRules[In, Out any](name string, body Method[In, Out], rules ...Rule[In, Out]) (Method[In, Out], error)
func Bind[In, Out any](name string, body Method[In, Out], advice ...Around[In, Out]) (Method[In, Out], error)
func InvokeOnce[In, Out any](ctx context.Context, name string, input In, body Method[In, Out], advice ...Around[In, Out]) (Out, error)

type Around[In any, Out any] func(name string, next Method[In, Out]) Method[In, Out]

type Method[In any, Out any] func(context.Context, In) (Out, error)

type Rule[In any, Out any] struct
    field Rule.Advice Around[In, Out]
    field Rule.Methods []string
    field Rule.Priority int
~~~

## weaving

`github.com/hyperf/hf/weaving` · [源码](https://github.com/hyperf/hf/tree/main/weaving)

`//hyperf:weave` 为私有方法生成带切面的公开包装方法。`Generate(dir, true)` 只检查本地包，包装文件缺失或过期时返回错误。`Generate(dir, false)` 在类型检查通过后更新 `zz_hyperf_weave.gen.go`。没有可包装的目标时会报错，不会自动删除遗留文件。生成器会拒绝覆盖无法识别的文件。升级时请先[核对并备份原件](../../core/aspect.md#升级后重新生成包装文件)。

`Inspect` 需要同一构建环境下 `go list` 给出的当前包 `GoFiles` 文件名列表。它在内存中核对拟生成的包装，`Bindings` 按执行顺序记录目标、切面、优先级和私有方法的位置。`State` 为 `none` 表示没有声明或产物，`current` 表示一致，`missing` 表示缺失，`stale` 表示内容过期或文件未参与本次构建，`orphan` 表示只剩产物。

`CheckComponent` 在宿主模块 `root` 解析依赖，核对组件目录 `dir` 的包装与传入的活动文件。它不会写入依赖目录，缺失或过期时应回组件仓库重新生成。另见[检查包装文件](../../core/aspect.md#检查包装文件)。

~~~text
func CheckComponent(root string, dir string, files []string) error
func Generate(dir string, check bool) error
func Inspect(dir string, files []string) (Inspection, error)

type Binding struct
    field Binding.Advice string
    field Binding.File string
    field Binding.Line int
    field Binding.Priority int64
    field Binding.Target string

type Inspection struct
    field Inspection.Bindings []Binding
    field Inspection.State string
~~~
