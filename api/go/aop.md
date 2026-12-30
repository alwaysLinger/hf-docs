# 切面与代码生成

[API 索引](README.md) · [开发手册](../../README.md)

[`aspect`](#aspect) · [`aop`](#aop) · [`weaving`](#weaving)

## aspect

`github.com/hyperf/hf/aspect` · [源码](https://github.com/hyperf/hf/tree/main/aspect)

给显式的 `Method` 入口加环绕逻辑时，多个参数或结果可合并为结构体。调用方必须使用返回的入口，直接调用原函数会绕过切面。[显式调用链示例](../../core/aop.md#显式声明一条调用链)展示了如何把入口绑定到接收者。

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

## aop

`github.com/hyperf/hf/aop` · [源码](https://github.com/hyperf/hf/tree/main/aop)

在包级声明中用 `Bind` 把当前包的函数或方法表达式与切面关联。通过 `hf go test`、`hf go build` 或 `hf build` 验证实际织入。关键权限检查可用 `Require` 包住绑定，未织入时会在包初始化阶段触发 panic。`BindWithContext` 额外要求所有目标的首个参数为 `context.Context`。

- `Match("Reader.Read*").Exclude("Reader.ReadPublic")` 批量选取方法并排除例外。每个匹配模式都要命中目标，`Exclude` 只作用于紧邻的 `Match`。
- `Before` 在下一层之前运行，返回错误可阻止进入业务。`Around` 通过强类型的 `next` 或通用的 `Point` 决定是否继续。优先级默认 0，数值越大越先进入。同优先级按编译输入的声明顺序执行。
- `Hook.With` 传入具名常量，`WithFunc` 传入无参函数，`WithMetaFunc` 传入接收 `Meta` 的函数。普通值参数在进入切面时求值，`Lazy[T]` 可在切面中按需读取。`LazyOf` 包装的函数每次 `Get` 都会重新执行，`LazyValue` 则返回给定值。
- `Annotate[A]` 将注解类型与切面关联。`AnnotationSpec.With` 绑定静态注解值，`WithFunc` 和 `WithMetaFunc` 在调用时提供值。`Tag` 只附加元数据。切面中用 `Annotation[A]` 查询值和存在标记。

`Point` 只在当前切面内同步使用，复制后仍共享一次委托机会。以缓存命中为例，先用 `Arg` 读取商品 ID，命中时用 `return aop.Return(p, item, nil)` 提前返回，未命中才调用 `p.Proceed()`。多结果目标短路时必须写齐全部业务值。

| 目的 | 操作与错误 |
| --- | --- |
| 查看目标和入参 | `Meta` 给出原始包、接收者和方法名，`Receiver[T]` 取接收者。`Arg[T]` 按参数名和类型取值，`SetArg` 只能在委托之前调用，否则返回 `ErrStarted`。 |
| 继续调用 | `Proceed` 沿用当前上下文，`ProceedContext` 替换它。无上下文的目标不能使用后者，底层对应 `ErrNoContext`。二次委托返回 `ErrNextCalled`。 |
| 查看或修改返回值 | `Result` 和 `SetResult` 按从 0 开始的序号访问业务结果，末尾的错误不占序号。单值可用 `Value` 和 `SetValue`。写入时槽位缺失或类型不符会返回 `ErrBinding`。 |
| 处理错误 | `Error` 读取下游或显式设置的错误，`SetError` 覆盖，`ClearError` 清除。切面显式返回的非空错误优先。成功返回前缺少业务结果会触发 `ErrMissingResult`。 |

生成代码通过 `Input`、`Output` 和 `Ann` 构造 `Slot`。根据目标是否带上下文、切面是否返回错误，选择 `Invoke`、`InvokeContext`、`InvokeVoid` 或 `InvokeContextVoid`。`Gate.Enter` 至多成功一次，`Close` 禁止后续委托。`PointFrame` 只能用一次，不要池化复用。切面结束后继续委托或写入会返回 `ErrExpired`。完整代码见[编译期 AOP 示例](../../core/aop-examples.md)。

### 声明切面与注解

~~~text
func Ann[A any](value A) Slot
func Annotate[A any](hooks ...Hook) AnnotationSpec[A]
func Annotation[A any](p Point) (A, bool)
func Around[F any](fn F, priority ...int) Hook
func Before[F any](fn F, priority ...int) Hook
func BindWithContext[T any](target T, hooks ...Hook) Binding
func Bind[T any](target T, hooks ...Hook) Binding
func LazyOf[T any](fn func() T) Lazy[T]
func LazyValue[T any](v T) Lazy[T]
func Match(patterns ...string) Binding
func Require(binding Binding) Binding
func Tag[A any](value A) Hook

type Advice func(context.Context, Point) error

type AnnotationSpec[A any] struct
    func (AnnotationSpec[A]).With(value A) Hook
    func (AnnotationSpec[A]).WithFunc(fn func() A) Hook
    func (AnnotationSpec[A]).WithMetaFunc(fn func(Meta) A) Hook

type Binding struct
    func (Binding).Exclude(patterns ...string) Binding

type Hook struct
    func (Hook).With(name string, value any) Hook
    func (Hook).WithFunc(name string, fn any) Hook
    func (Hook).WithMetaFunc(name string, fn any) Hook

type Lazy[T any] struct
    func (Lazy[T]).Get() T

type Meta struct
    field Meta.Method string
    field Meta.Package string
    field Meta.Receiver string

type Next func(context.Context) error
~~~

### 访问调用参数与返回值

~~~text
var ErrBinding error
var ErrExpired error
var ErrMissingResult error
var ErrNextCalled error
var ErrNoContext error
var ErrStarted error

func Arg[T any](p Point, name string) (T, bool)
func ClearError(p Point) error
func Error(p Point) error
func Receiver[T any](p Point) (T, bool)
func Result[T any](p Point, index int) (T, bool)
func Return[T any](p Point, value T, err error) error
func SetArg[T any](p Point, name string, value T) error
func SetError(p Point, err error) error
func SetResult[T any](p Point, index int, value T) error

type Point struct
    func (Point).Meta() Meta
    func (Point).Proceed() error
    func (Point).ProceedContext(ctx context.Context) error
~~~

### 生成代码使用的接口

~~~text
func Input[T any](name string, ptr *T) Slot
func Invoke(meta Meta, recv any, written []bool, advice func(Point) error, next func() error, slots ...Slot) error
func InvokeContext(ctx context.Context, meta Meta, recv any, written []bool, advice Advice, next Next, slots ...Slot) error
func InvokeContextVoid(ctx context.Context, meta Meta, recv any, written []bool, advice func(context.Context, Point), next Next, slots ...Slot) error
func InvokeVoid(meta Meta, recv any, written []bool, advice func(Point), next func() error, slots ...Slot) error
func Output[T any](index int, ptr *T) Slot
func SetValue[T any](p Point, value T) error
func Value[T any](p Point) (T, bool)

type Gate struct
    func (*Gate).Close()
    func (*Gate).Enter() bool

type PointFrame struct
    func (*PointFrame).Invoke(meta *Meta, recv any, written []bool, advice func(Point) error, next func() error, slots ...Slot) error
    func (*PointFrame).InvokeContext(ctx context.Context, meta *Meta, recv any, written []bool, advice Advice, next Next, slots ...Slot) error
    func (*PointFrame).InvokeContextVoid(ctx context.Context, meta *Meta, recv any, written []bool, advice func(context.Context, Point), next Next, slots ...Slot) error
    func (*PointFrame).InvokeVoid(meta *Meta, recv any, written []bool, advice func(Point), next func() error, slots ...Slot) error

type Slot struct
~~~

## weaving

`github.com/hyperf/hf/weaving` · [源码](https://github.com/hyperf/hf/tree/main/weaving)

`//hyperf:weave` 为私有方法生成带切面的公开包装方法。`Generate(dir, true)` 只检查本地包，包装文件缺失或过期时返回错误。`Generate(dir, false)` 在类型检查通过后更新 `zz_hyperf_weave.gen.go`。没有可包装的目标时会报错，不会自动删除遗留文件。

`Inspect` 需要同一构建环境下 `go list` 给出的当前包 `GoFiles` 文件名列表。它在内存中核对拟生成的包装，`Bindings` 按执行顺序记录目标、切面、优先级和私有方法的位置。`State` 为 `none` 表示没有声明或产物，`current` 表示一致，`missing` 表示缺失，`stale` 表示内容过期或文件未参与本次构建，`orphan` 表示只剩产物。

`CheckComponent` 在宿主模块 `root` 解析依赖，核对组件目录 `dir` 的包装与传入的活动文件。它不会写入依赖目录，缺失或过期时应回组件仓库重新生成。另见[检查切面与包装文件](../../core/aop.md#检查切面与包装文件)。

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
