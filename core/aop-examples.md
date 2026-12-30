# 编译期 AOP 完整示例与 API 手册（`aop`）

[开发手册](../README.md) · [面向切面编程](aop.md) · [hf 命令行](../quick-start/cli.md)

给已有方法添加校验，可从[声明切面](#3-快速上手两种切面声明方式注释指令-vs-原生-go-aopbind)和[改写参数与拒绝调用](#4-强类型-before-与-guard前置改参--短路)入手。完整的开发、测试和发布流程见 [`Reader.Read` 示例](aop.md#为已有方法添加编译期切面)。已有 `weave` 项目请看[迁移指南](aop-migration.md)。

运行 `hf go` 或 `hf build` 时，编译代理把原函数体提取到临时文件中，再生成同名入口。默认保留业务源码。生成切面文件、同步或清理注释快照会修改工作区。

## 目录

| 开发任务 | 示例与参考 |
| --- | --- |
| 从 PHP Hyperf 迁移、查函数签名 | [1. 概念对照](#1-hyperfphp与-hfgo-aop概念速查) · [2. 公开 API](#2-aop-全部公开-api-清单) |
| 绑定切面、修改输入或提前拒绝调用 | [3. 两种声明方式](#3-快速上手两种切面声明方式注释指令-vs-原生-go-aopbind) · [检查是否织入](#33-要求指定绑定必须织入) · [4. Before 与守卫](#4-强类型-before-与-guard前置改参--短路) |
| 调用下游、替换上下文、处理返回值 | [5. 强类型 next](#5-强类型-aroundnext-环绕可选-contextcontext-与-error) · [6. 通用 Point](#6-通用-point-切面4-种签名矩阵参数结果接收者读写与缓存短路) · [单值和错误控制](#64-point-单值和错误控制) |
| 复用切面 | [7. 静态与动态参数](#7-静态参数-with-与动态延迟参数-withfunc--withmetafunc--aoplazyt) · [8. 批量匹配](#8-批量切入-aopmatch-与强制上下文约束-aopbindwithcontext) · [排除目标](#83-排除批量匹配的目标) · [9. 优先级与跨包调用](#9-优先级排序多层组合与跨包切面) · [类型注解](#93-用-go-类型声明注解) |
| 测试、生成和排查 | [10. 独立测试 Point](#10-底层桥接原语与错误哨兵gate--slot--invoke--err) · [11. 命令行](#11-全部-cli-命令参数与排查指南) · [生成切面](#115-从业务签名生成切面) · [同步快照](#116-同步可读的织入快照) · [12. 编译错误](#12-常见编译期校验报错速查) |

把每组 Go 示例放入应用内的独立目录，用 `hf go test ./...` 编译和测试。第 3 节的两种写法任选一种。第 4 至 7 节的织入结果来自 `hf aop preview`，只供对照。生成的入口和原函数体可能分属不同文件，依赖原文件中的导入和声明，生成的标识符也可能变化。

## 1. Hyperf（PHP）与 HF（Go `aop`）概念速查

| PHP Hyperf AOP 概念 | HF `aop` 对应概念 | 使用时要注意的差异 |
| --- | --- | --- |
| `AbstractAspect` 类 | 普通 Go 包级函数 | 无需继承基类或注册到 DI 容器 |
| `public array $classes = [UserService::class . '::get*']` | `var _ = aop.Bind(aop.Match("UserService.Get*"), ...)` | 遵守 Go 按包编译边界，匹配当前包内类型与函数 |
| 方法上贴注解触发切面 | `//hyperf:before` / `//hyperf:aspect` 或 `aop.Bind((*UserService).Get, ...)` | 无需反射或全局扫描。Go 声明支持 IDE 跳转与检查 |
| `public ?int $priority = 100` | `priority=100` 或 `aop.Around(fn, 100)` | 数值越大越靠外层（先进入、后退出），默认 `0` |
| `ProceedingJoinPoint $p` | `p aop.Point` | 编译期校验每个 `Arg`/`Result`/`Receiver` 的键名、索引和类型 |
| `$p->className` / `$p->methodName` | `p.Meta()`（`Package` / `Receiver` / `Method`） | 只读值结构体，编译期静态拼装 |
| `$p->getInstance()` | `aop.Receiver[T](p)` | 支持具体类型或接口，编译期校验接收者兼容性 |
| `$p->arguments['keys']['id']` | `aop.Arg[T](p, "id")` / `aop.SetArg(p, "id", val)` | 编译期校验参数名存在且类型精确一致 |
| `$res = $p->process()` | `err := p.Proceed()` / `p.ProceedContext(ctx)` + `aop.Result[T](p, 0)` | 业务结果按 `0, 1, ...` 编号，末尾 `error` 不占结果槽位 |
| 修改返回值再 `return $res` | `aop.SetResult(p, 0, val)` | 成功返回前若缺少业务结果，会得到 `aop.ErrMissingResult` |
| 向切面传入动态配置 | `.With(...)` / `.WithFunc(...)` / `.WithMetaFunc(...)` + `aop.Lazy[T]` | 编译期校验类型，可在进入切面时求值，也可按需计算 |
| `runtime/container/proxy/*.proxy.php` | 临时编译文件（用 `hf aop preview` 查看等价 Go 代码） | 默认不修改业务源码，普通 `go build` 不触发织入 |

## 2. `aop` 全部公开 API 清单

在业务包中使用 `import "github.com/hyperf/hf/aop"`。`aop` 只依赖 Go 标准库。编写切面时主要用到声明、参数和 `Point` 访问器。[桥接函数](#24-编译生成桥接原语与错误哨兵)主要供生成代码和独立单元测试使用。

### 2.1 编译期声明与匹配标记（无运行时状态）

| 符号 | 签名 | 说明 |
| --- | --- | --- |
| `Binding` | `type Binding struct{}` | `Bind` / `BindWithContext` / `Match` 的返回标记类型，仅用于包级 `var _ = ...` |
| `Hook` | `type Hook struct{}` | `Before` / `Around` 及 `.With*` 链式调用的返回标记类型 |
| `Bind[T]` | `func Bind[T any](target T, hooks ...Hook) Binding` | 绑定本包函数、方法表达式或 `Match(...)`。是否需要上下文和错误返回值取决于切面签名 |
| `BindWithContext[T]` | `func BindWithContext[T any](target T, hooks ...Hook) Binding` | 在 `Bind` 的基础上，要求所有目标的首参为 `context.Context` |
| `Match` | `func Match(patterns ...string) Binding` | 在当前包内按通配符 `*` 批量选择目标（如 `"*Service.Get*"`、`"Load*"`）。每个模式必须至少命中一个目标 |
| `Before[F]` | `func Before[F any](fn F, priority ...int) Hook` | 注册前置切面（无返回值）或前置守卫（返回 `error` 短路）。优先级默认 `0` |
| `Around[F]` | `func Around[F any](fn F, priority ...int) Hook` | 注册强类型 `Around`（带 `next`）或通用 `Point` 切面。优先级默认 `0` |
| `(Hook).With` | `func (Hook) With(name string, value any) Hook` | 绑定编译期常量参数到切面同名形参（标量或 `Lazy[T]`） |
| `(Hook).WithFunc` | `func (Hook) WithFunc(name string, fn any) Hook` | 绑定无参动态求值函数 `func() T`（可绑定到 `T`、`any`/接口、`Lazy[T]` 或 `func() T`） |
| `(Hook).WithMetaFunc` | `func (Hook) WithMetaFunc(name string, fn any) Hook` | 绑定带目标元信息的动态求值函数 `func(aop.Meta) T`（可绑定到 `T`、`any`/接口、`Lazy[T]`、`func() T` 或 `func(aop.Meta) T`） |
| `Require` | `func Require(binding Binding) Binding` | 未织入时阻止包初始化 |
| `(Binding).Exclude` | `func (Binding).Exclude(patterns ...string) Binding` | 在 Match 结果中排除指定模式 |
| `AnnotationSpec[A]` | `type AnnotationSpec[A any] struct` | 注解类型与切面集合的关联 |
| `Annotate[A]` | `func Annotate[A any](hooks ...Hook) AnnotationSpec[A]` | 为注解声明切面 |
| `(AnnotationSpec[A]).With` | `func (AnnotationSpec[A]).With(value A) Hook` | 绑定静态注解值 |
| `(AnnotationSpec[A]).WithFunc` | `func (AnnotationSpec[A]).WithFunc(fn func() A) Hook` | 按需提供注解值 |
| `(AnnotationSpec[A]).WithMetaFunc` | `func (AnnotationSpec[A]).WithMetaFunc(fn func(Meta) A) Hook` | 根据目标元数据提供注解值 |
| `Tag[A]` | `func Tag[A any](value A) Hook` | 只附加注解数据 |

### 2.2 延迟求值类型

| 符号 | 签名 | 说明 |
| --- | --- | --- |
| `Lazy[T]` | `type Lazy[T any] struct{ ... }` | 由切面决定是否求值以及何时求值 |
| `LazyOf[T]` | `func LazyOf[T any](fn func() T) Lazy[T]` | 将提供函数包装为 `Lazy[T]`（生成代码调用，也可在单测中手动构造） |
| `LazyValue[T]` | `func LazyValue[T any](v T) Lazy[T]` | 将常量值包装为 `Lazy[T]`，无闭包分配 |
| `(Lazy[T]).Get` | `func (l Lazy[T]) Get() T` | 若使用提供函数，每次调用都会重新求值，不缓存结果 |

### 2.3 运行时切面类型与 `Point` 访问器

| 符号 | 签名 | 说明 |
| --- | --- | --- |
| `Meta` | `type Meta struct { Package, Receiver, Method string }` | 目标原始声明的包路径、接收者名（如 `*UserService` 或 `""`）和方法名 |
| `Next` | `type Next func(context.Context) error` | 具名函数类型，目标带 `context.Context` 且仅返回 `error` 时的强类型 `next` |
| `Advice` | `type Advice func(context.Context, Point) error` | 具名函数类型，带上下文且返回 `error` 的标准 `Point` 切面函数类型 |
| `Point` | `type Point struct{ ... }` | 只在当前切面返回前有效。必须同步使用，不能保存后复用 |
| `(Point).Meta` | `func (p Point) Meta() Meta` | 读取当前目标元信息。`Point` 过期后返回零值 `Meta{}` |
| `(Point).Proceed` | `func (p Point) Proceed() error` | 委托下一层执行。若目标带 `context.Context`，沿用当前上下文 |
| `(Point).ProceedContext` | `func (p Point) ProceedContext(ctx context.Context) error` | 使用替换后的 `ctx` 委托下一层。编译期要求目标首参必须为 `context.Context` |
| `Receiver[T]` | `func Receiver[T any](p Point) (T, bool)` | 读取当前接收者。编译时检查 `T` 是否为接收者类型或它实现的接口 |
| `Arg[T]` | `func Arg[T any](p Point, name string) (T, bool)` | 按原始参数名读取入参。编译期校验常量名与精确类型 `T` |
| `SetArg[T]` | `func SetArg[T any](p Point, name string, value T) error` | 在 `Proceed` 之前改写指定入参。委托开始后调用返回 `ErrStarted` |
| `Result[T]` | `func Result[T any](p Point, index int) (T, bool)` | 读取第 `index` 个业务返回值（从 `0` 开始，末尾 `error` 不占序号） |
| `SetResult[T]` | `func SetResult[T any](p Point, index int, value T) error` | 写入或覆写第 `index` 个业务返回值（可用于缓存命中短路或改写下游结果） |
| `Meta.Package` | `field Meta.Package string` | 目标包路径 |
| `Meta.Receiver` | `field Meta.Receiver string` | 接收者名称，普通函数为空 |
| `Meta.Method` | `field Meta.Method string` | 函数或方法名 |
| `Annotation[A]` | `func Annotation[A any](p Point) (A, bool)` | 读取指定类型的注解和存在标志 |
| `Value[T]` | `func Value[T any](p Point) (T, bool)` | 读取唯一业务结果 |
| `SetValue[T]` | `func SetValue[T any](p Point, value T) error` | 写入唯一业务结果 |
| `Error` | `func Error(p Point) error` | 读取当前错误 |
| `SetError` | `func SetError(p Point, err error) error` | 覆盖当前错误 |
| `ClearError` | `func ClearError(p Point) error` | 清除错误，仍需写齐结果 |
| `Return[T]` | `func Return[T any](p Point, value T, err error) error` | 写入单值与错误，调用者负责返回 |

### 2.4 编译生成桥接原语与错误哨兵

| 符号 | 签名 | 说明 |
| --- | --- | --- |
| `Gate` | `type Gate struct{ ... }` | 通过原子操作限制每一层只能委托一次 |
| `(*Gate).Enter` | `func (g *Gate) Enter() bool` | 仅首次调用返回 `true`。即使下游报错或 panic 也不会重置 |
| `(*Gate).Close` | `func (g *Gate) Close()` | 在 `defer` 中调用，防止切面退出后继续执行 `next` |
| `Slot` | `type Slot struct{ ... }` | 绑定单个入参名或结果序号到底层栈变量指针 |
| `Input[T]` | `func Input[T any](name string, ptr *T) Slot` | 构造入参槽位（供生成代码及 `Point` 单元测试使用） |
| `Output[T]` | `func Output[T any](index int, ptr *T) Slot` | 构造结果槽位（供生成代码及 `Point` 单元测试使用） |
| `Invoke` | `func Invoke(meta Meta, recv any, written []bool, advice func(Point) error, next func() error, slots ...Slot) error` | 目标不带 `ctx`，切面返回 `error` |
| `InvokeVoid` | `func InvokeVoid(meta Meta, recv any, written []bool, advice func(Point), next func() error, slots ...Slot) error` | 目标不带 `ctx`，切面无返回值，默认保留下游错误 |
| `InvokeContext` | `func InvokeContext(ctx context.Context, meta Meta, recv any, written []bool, advice Advice, next Next, slots ...Slot) error` | 目标带 `ctx`，切面返回 `error` |
| `InvokeContextVoid` | `func InvokeContextVoid(ctx context.Context, meta Meta, recv any, written []bool, advice func(context.Context, Point), next Next, slots ...Slot) error` | 目标带 `ctx`，切面无返回值，默认保留下游错误 |
| `ErrNextCalled` | `var ErrNextCalled = errors.New(...)` | 重复委托时，`Proceed`、`ProceedContext` 和带末尾 `error` 的强类型 `next` 返回该错误。无末尾 `error` 的强类型 `next` 会 panic |
| `ErrBinding` | `var ErrBinding = errors.New(...)` | `SetArg` / `SetResult` 找不到槽位或类型不匹配时返回 |
| `ErrStarted` | `var ErrStarted = errors.New(...)` | 在 `Proceed` / `ProceedContext` 开始后尝试 `SetArg` 时返回 |
| `ErrMissingResult` | `var ErrMissingResult = errors.New(...)` | 切面成功短路（返回 `nil`）但未写全所有业务返回值槽位时返回 |
| `ErrExpired` | `var ErrExpired = errors.New(...)` | 切面返回后，继续委托或写入已过期的 `Point` 会得到此错误 |
| `ErrNoContext` | `var ErrNoContext = errors.New(...)` | 对不带 `context.Context` 的目标在运行时直接调用 `ProceedContext` 时返回（织入期也会提前报错） |
| `Ann[A]` | `func Ann[A any](value A) Slot` | 构造注解槽位 |
| `PointFrame` | `type PointFrame struct` | 生成入口的一次性调用帧 |
| `(*PointFrame).Invoke` | `func (*PointFrame).Invoke(meta *Meta, recv any, written []bool, advice func(Point) error, next func() error, slots ...Slot) error` | 调用返回错误的切面 |
| `(*PointFrame).InvokeVoid` | `func (*PointFrame).InvokeVoid(meta *Meta, recv any, written []bool, advice func(Point), next func() error, slots ...Slot) error` | 调用无返回值切面 |
| `(*PointFrame).InvokeContext` | `func (*PointFrame).InvokeContext(ctx context.Context, meta *Meta, recv any, written []bool, advice Advice, next Next, slots ...Slot) error` | 传递上下文并调用返回错误的切面 |
| `(*PointFrame).InvokeContextVoid` | `func (*PointFrame).InvokeContextVoid(ctx context.Context, meta *Meta, recv any, written []bool, advice func(context.Context, Point), next Next, slots ...Slot) error` | 传递上下文并调用无返回值切面 |

## 3. 快速上手：两种切面声明方式（注释指令 vs 原生 Go `aop.Bind`）

### 3.1 方式 A：注释指令 `//hyperf:before` 与 `//hyperf:aspect`

下面两种写法都会在 `Normalize` 执行前去掉姓名两端的空白。例如，传入 `" Ada "` 得到 `"Ada"`。只标注一个方法时，可以把指令直接写在方法上方，与 `//hyperf:provide`、`//hyperf:route`、`//hyperf:command` 或 `//hyperf:listen` 并用。

~~~go
package users

import "strings"

type Service struct{}

func Trim(name *string) {
	*name = strings.TrimSpace(*name)
}

//hyperf:before Trim priority=20
func (s *Service) Normalize(name string) string {
	return name
}
~~~

两种指令的参数格式相同。前置切面使用 `//hyperf:before`，环绕切面使用 `//hyperf:aspect`。

~~~text
//hyperf:before <函数名或包别名.导出函数> [priority=整数] [选项名=Go字面量 ...]
//hyperf:aspect <函数名或包别名.导出函数> [priority=整数] [选项名=Go字面量 ...]
~~~

选项值支持双引号或反引号字符串、布尔值（`true`、`false`）、带符号整数和浮点数。需要表达式或函数提供参数时，使用方式 B。

### 3.2 方式 B：原生 Go 声明 `var _ = aop.Bind(...)`

跨包复用、批量匹配（`Match`）或动态传参（`WithFunc`、`WithMetaFunc`）时，可以在包级声明绑定。这种写法也方便用 IDE 导航和重构。

~~~go
package users

import (
	"github.com/hyperf/hf/aop"
	"strings"
)

type Service struct{}

func Trim(name *string) {
	*name = strings.TrimSpace(*name)
}

func (s *Service) Normalize(name string) string {
	return name
}

var _ = aop.Bind((*Service).Normalize, aop.Before(Trim, 20))
~~~

目标可以是本包函数名（`LoadUser`）、方法表达式（`(*Service).Normalize` 或 `Service.Normalize`），也可以是批量选择器 `aop.Match(...)`。实例已绑定的方法值（如 `svc.Normalize`）、运行时变量和匿名切面函数都会引发编译错误。

### 3.3 要求指定绑定必须织入

转账授权等关键检查一旦漏掉就可能造成损失。用 `var _ = aop.Require(aop.Bind(Transfer, aop.Before(Authorize)))` 保护绑定。`Require` 也能包裹 `BindWithContext`。仅提供元数据的 `Tag` 要单独声明，受保护的批量注解不能被覆盖。

请使用 `hf go test`、`hf go run` 或 `hf build`。只有编译代理完成校验并生成包装代码后，才会从临时编译输入中移除保护。普通 `go build` 可能编译成功，但产物会在初始化该包时 panic，执行该包的普通测试也会失败。没有导入这个包的程序不会触发保护。

## 4. 强类型 `Before` 与 `Guard`（前置改参 / 短路）

### 4.1 Hyperf（PHP）对应写法

~~~php
// PHP Hyperf：在 process() 调用前改写参数，或提前返回错误短路
class TrimAndGuardAspect extends AbstractAspect {
    public array $classes = [UserService::class . '::Create'];
    public function process(ProceedingJoinPoint $jp) {
        $name = trim($jp->arguments['keys']['name']);
        $jp->arguments['keys']['name'] = $name;
        if ($name === '') {
            throw new InvalidArgumentException('empty name');
        }
        return $jp->process();
    }
}
~~~

### 4.2 HF Go 写法

切面按形参名匹配目标参数，顺序可以不同。声明为 `T` 时按值传入，声明为 `*T` 时可以直接改写目标参数。这里 `Trim` 先修改 `name`，随后 `RequireName` 检查清理后的值。

无返回值的 `Before` 执行后进入下一层。返回 `error` 的 `Before` 称为守卫，要求目标的最后一个返回值也是 `error`。守卫返回非空错误时，剩下的切面和业务方法都不会执行。

~~~go
package users

import (
	"errors"
	"strings"
)

// Before：无返回值，通过 *string 原地修改目标的 name 参数
func Trim(name *string) {
	*name = strings.TrimSpace(*name)
}

// Guard：返回 error，校验不通过时短路后续逻辑
func RequireName(name string) error {
	if name == "" {
		return errors.New("empty name")
	}
	return nil
}

type User struct{ Name string }
type Service struct{}

//hyperf:before Trim priority=20
//hyperf:before RequireName priority=10
func (s *Service) Create(name string) (User, error) {
	return User{Name: name}, nil
}
~~~

### 4.3 编译期织入后的等价 Go 代码

传入纯空白字符串时，`Trim` 把它改为空串。`RequireName` 返回 `empty name`，入口返回 `User` 的零值和该错误。只有名字通过检查，入口才会调用原函数体 `hf_body0`。

<details>
<summary>查看织入后的 Go 代码 · Create 的守卫和提前返回</summary>

~~~go
package users

func (hf_recv *Service) Create(hf_arg0 string) (User, error) {
	Trim(&hf_arg0)
	if hf_err := RequireName(hf_arg0); hf_err != nil {
		var hf_out0 User
		return hf_out0, hf_err
	}
	return hf_body0(hf_recv, hf_arg0)
}

// Extracted body
//hyperf:before Trim priority=20
//hyperf:before RequireName priority=10
func hf_body0(s *Service, name string) (User, error) {
	return User{Name: name}, nil
}
~~~

</details>

## 5. 强类型 `Around`（`next` 环绕、可选 `context.Context` 与 `error`）

强类型 `Around` 接收名为 `next` 的回调。`next` 的返回值列表必须与目标完全一致，业务参数已经绑定。每层最多调用一次 `next`。

| 如何调用下游 | 回调签名 | 对目标的要求 |
| --- | --- | --- |
| 沿用当前调用的参数 | `next func() (目标返回值列表)` | 不要求有 `context.Context` 或 `error` |
| 传递或替换上下文 | `next func(context.Context) (目标返回值列表)`，只返回 `error` 时可简写为 `aop.Next` | 首参必须为 `context.Context` |

### 5.1 无 `ctx`、无 `error` 的纯函数环绕

~~~go
package mathx

import (
	"fmt"
	"github.com/hyperf/hf/aop"
)

// 强类型 Around：自动绑定参数 a、b 与无参 next
func LogAdd(a, b int, next func() int) int {
	res := next()
	fmt.Printf("Add(%d, %d) = %d\n", a, b, res)
	return res
}

func Add(a, b int) int { return a + b }

var _ = aop.Bind(Add, aop.Around(LogAdd))
~~~

`Add` 没有错误返回值。生成的 `next` 在重复调用时会触发 `panic(ErrNextCalled)`。

<details>
<summary>查看织入后的 Go 代码 · Add 的单次委托检查</summary>

~~~go
package mathx

import hf_pkg0 "github.com/hyperf/hf/aop"

func Add(hf_arg0 int, hf_arg1 int) int {
	var hf_gate hf_pkg0.Gate
	defer hf_gate.Close()
	hf_next := func() int {
		if !hf_gate.Enter() {
			panic(hf_pkg0.ErrNextCalled)
		}
		return hf_body0(hf_arg0, hf_arg1)
	}
	return LogAdd(hf_arg0, hf_arg1, hf_next)
}

// Extracted body
func hf_body0(a, b int) int { return a + b }
~~~

</details>

### 5.2 带 `context.Context` 与 `error` 的环绕（支持替换 `ctx` 与 `aop.Next`）

~~~go
package orders

import (
	"context"
	"github.com/hyperf/hf/aop"
)

type traceKey struct{}

// 目标只返回 error 时，next 类型可直接写为 aop.Next（即 func(context.Context) error）
func WithRequestTag(ctx context.Context, next aop.Next) error {
	child := context.WithValue(ctx, traceKey{}, "order-flow")
	return next(child)
}

func Cancel(ctx context.Context, orderID string) error {
	return nil
}

var _ = aop.Bind(Cancel, aop.Around(WithRequestTag))
~~~

`Cancel` 只返回 `error`。生成的 `next` 收到派生上下文后继续调用业务方法，重复调用时返回 `ErrNextCalled`。

<details>
<summary>查看织入后的 Go 代码 · Cancel 的上下文传递</summary>

~~~go
package orders

import hf_pkg0 "context"
import hf_pkg1 "github.com/hyperf/hf/aop"

func Cancel(hf_arg0 hf_pkg0.Context, hf_arg1 string) error {
	var hf_gate hf_pkg1.Gate
	defer hf_gate.Close()
	hf_next := func(hf_arg0 hf_pkg0.Context) error {
		if !hf_gate.Enter() {
			return hf_pkg1.ErrNextCalled
		}
		return hf_body0(hf_arg0, hf_arg1)
	}
	return WithRequestTag(hf_arg0, hf_next)
}

// Extracted body
func hf_body0(ctx context.Context, orderID string) error {
	return nil
}
~~~

</details>

## 6. 通用 `Point` 切面（4 种签名矩阵、参数/结果/接收者读写与缓存短路）

多个方法的参数和返回值各不相同时，可用 `aop.Point` 复用同一个切面。它类似 Hyperf 的 `ProceedingJoinPoint`，能读取当前接收者、修改参数、调用下游和改写结果。编译器在织入阶段检查每一次访问。

### 6.1 `Point` 切面的 4 种合法签名矩阵

先看切面是否需要上下文，再决定是否由切面返回错误。表中的 `opts...` 表示可选的配置形参，实际声明时逐个写出名称和类型。带上下文的目标还可以用 `p.ProceedContext(child)` 替换下游上下文。

| 切面签名 | 目标必须具备 | 错误处理与用途 |
| --- | --- | --- |
| `func(p aop.Point, opts...)` | 无额外要求 | 用 `p.Proceed()` 观察错误，默认保留下游错误。适合日志、计时和审计 |
| `func(p aop.Point, opts...) error` | 末尾的 `error` | 可以拒绝调用、包装错误或在处理后返回 `nil` |
| `func(ctx context.Context, p aop.Point, opts...)` | 首参 `context.Context` | 默认保留下游错误，适合读取或派生上下文 |
| `func(ctx context.Context, p aop.Point, opts...) error` | 首参 `context.Context` 和末尾的 `error` | 适合需要控制错误的缓存、事务、分布式锁和限流逻辑 |

### 6.2 完整示例：缓存切面（`Meta` + `Receiver` + `Arg` + `SetArg` + `Result` + `SetResult` + `ProceedContext`）

以 `Find` 为例。命中缓存时直接写入结果并返回，未命中时才调用下游，成功后把用户写回缓存。先看 PHP Hyperf 中的处理顺序。

~~~php
class CacheAspect extends AbstractAspect {
    public array $classes = [UserService::class . '::Find'];
    public function process(ProceedingJoinPoint $jp) {
        $svc = $jp->getInstance();
        $id = $jp->arguments['keys']['id'];
        if (isset($svc->cache[$id])) {
            return $svc->cache[$id]; // 缓存命中短路
        }
        $user = $jp->process();
        $svc->cache[$id] = $user;
        return $user;
    }
}
~~~

在 Go 中用 `Receiver` 取得缓存，用 `Arg` 读取 `id`。若需调整查询参数，可在委托前调用 `SetArg`。本例使用普通映射，只适合单线程演示。并发访问时须同步读写。

~~~go
package users

import (
	"context"
	"log/slog"

	"github.com/hyperf/hf/aop"
)

type User struct {
	ID   int64
	Name string
}

// 接收者接口：只要目标接收者实现该接口即可复用本切面
type cacheHolder interface {
	Cache() map[int64]User
}

type Service struct {
	cache map[int64]User
}

// 单线程演示。并发使用时应对缓存读写加锁。
func NewService() *Service { return &Service{cache: make(map[int64]User)} }

func (s *Service) Cache() map[int64]User { return s.cache }

// Point 切面：编译器在织入时静态验证 Receiver、Arg、Result、SetResult 的类型与范围
func CacheRead(ctx context.Context, p aop.Point) error {
	meta := p.Meta() // {Package: ".../users", Receiver: "*Service", Method: "Find"}
	holder, ok := aop.Receiver[cacheHolder](p)
	id, hasID := aop.Arg[int64](p, "id")
	if !ok || !hasID {
		return aop.ErrBinding
	}
	if u, hit := holder.Cache()[id]; hit {
		slog.InfoContext(ctx, "cache hit", "method", meta.Method, "id", id)
		// 短路返回：写入第 0 个业务结果并直接返回 nil，不调用 p.Proceed()
		return aop.SetResult(p, 0, u)
	}
	// 可在 Proceed 前改写入参，例如：_ = aop.SetArg(p, "id", id)
	// 用派生 ctx 委托下一层（若无需替换 ctx 直接调用 p.Proceed()）
	if err := p.ProceedContext(ctx); err != nil {
		return err
	}
	if u, ok := aop.Result[User](p, 0); ok {
		holder.Cache()[id] = u
	}
	return nil
}

//hyperf:aspect CacheRead
func (s *Service) Find(ctx context.Context, id int64) (User, error) {
	return User{ID: id, Name: "db-user"}, nil
}
~~~

对照生成代码，命中分支通过 `SetResult` 写入结果，未命中分支在调用 `hf_body0` 后把 `written[0]` 设为 `true`。成功返回前，两条路径都需要提供用户数据。

<details>
<summary>查看织入后的 Go 代码 · Find 的缓存和结果写入</summary>

~~~go
package users

import hf_pkg0 "context"
import hf_pkg1 "github.com/hyperf/hf/aop"

var hf_body0Meta = hf_pkg1.Meta{Package: "example.org/demo/modules/cache", Receiver: "*Service", Method: "Find"}

func (hf_recv *Service) Find(hf_arg0 hf_pkg0.Context, hf_arg1 int64) (User, error) {
	var hf_result struct {
		point   hf_pkg1.PointFrame
		v0      User
		written [1]bool
	}
	hf_err := hf_result.point.InvokeContext(hf_arg0,
		&hf_body0Meta,
		hf_recv, hf_result.written[:],
		CacheRead,
		func(hf_arg0 hf_pkg0.Context) error {
			var hf_err error
			hf_result.v0, hf_err = hf_body0(hf_recv, hf_arg0, hf_arg1)
			hf_result.written[0] = true
			return hf_err
		},
		hf_pkg1.Input("id", &hf_arg1),
		hf_pkg1.Output(0, &hf_result.v0),
	)
	return hf_result.v0, hf_err
}

// Extracted body
//hyperf:aspect CacheRead
func hf_body0(s *Service, ctx context.Context, id int64) (User, error) {
	return User{ID: id, Name: "db-user"}, nil
}
~~~

</details>

### 6.3 最通用无 `ctx` / 无返回值 `Point` 切面示例

~~~go
package audit

import (
	"fmt"
	"github.com/hyperf/hf/aop"
)

// 可织入普通函数：不管目标有没有 context.Context 或 error 返回值
func TraceCall(p aop.Point) {
	err := p.Proceed()
	fmt.Printf("called %s.%s err=%v\n", p.Meta().Receiver, p.Meta().Method, err)
}

func Calc(x int) int { return x * 2 }

var _ = aop.Bind(Calc, aop.Around(TraceCall))
~~~

`Calc` 只返回整数，因此生成代码通过 `InvokeVoid` 调用切面。若切面成功返回却没有写入结果，生成的入口会抛出 panic。

<details>
<summary>查看织入后的 Go 代码 · Calc 的结果检查</summary>

~~~go
package audit

import hf_pkg0 "github.com/hyperf/hf/aop"

var hf_body0Meta = hf_pkg0.Meta{Package: "example.org/demo/modules/audit", Receiver: "", Method: "Calc"}

func Calc(hf_arg0 int) int {
	var hf_result struct {
		point   hf_pkg0.PointFrame
		v0      int
		written [1]bool
	}
	hf_err := hf_result.point.InvokeVoid(
		&hf_body0Meta,
		nil, hf_result.written[:],
		TraceCall,
		func() error {
			hf_result.v0 = hf_body0(hf_arg0)
			hf_result.written[0] = true
			return nil
		},
	)
	if hf_err != nil {
		panic(hf_err)
	}
	return hf_result.v0
}

// Extracted body
func hf_body0(x int) int { return x * 2 }
~~~

</details>

### 6.4 Point 单值和错误控制

当目标只返回一个业务值时，用 `aop.Value[T](p)` 读取，`aop.SetValue(p, v)` 写回。多个业务值按从 0 开始的下标使用 `aop.Result` 和 `aop.SetResult`。末尾的 `error` 单独处理。

以返回 `(T, error)` 的目标为例，缓存命中时可以写 `return aop.Return(p, v, nil)`。`aop.Return` 负责写入值和错误，结束切面靠的是 Go 的 `return`。无返回值的切面在调用后也要自行返回。

| 操作 | 对错误的影响 |
| --- | --- |
| 调用 `p.Proceed()` | 用本次下游的错误覆盖之前的设置。可用 `aop.Error(p)` 读取 |
| 无返回值的切面结束 | 默认保留下游错误 |
| 返回 `error` 的切面执行 `return p.Proceed()` | 直接把下游错误传给外层 |
| 委托后调用 `aop.SetError(p, err)` 或 `aop.ClearError(p)` | 覆盖或清除当前错误。切面显式返回的非空错误优先 |

返回 `error` 的切面也可以在处理下游错误后返回 `nil`。此时若没有显式设置其他错误，调用会按成功处理。成功必须写齐业务结果，否则会得到 `aop.ErrMissingResult`。清除错误也不会跳过这项检查。

## 7. 静态参数 `.With` 与动态延迟参数 `.WithFunc` / `.WithMetaFunc` / `aop.Lazy[T]`

同一切面可以给不同入口传入不同配置。按切面形参名绑定参数，用形参类型控制求值时机。例如，发起扣款时就需要记录请求时间，而只有扣款失败时才需要生成诊断标签。

### 7.1 三种传参方式对比

| 绑定方法 | 传入的值或函数 | 切面可用的形参类型 |
| --- | --- | --- |
| `.With("k", constVal)` | 字符串、布尔值、整数或浮点数等编译期常量 | 兼容的标量 `T` 或 `aop.Lazy[T]` |
| `.WithFunc("k", fn)` | 非空 `func() T`，可用包级函数、实例化的泛型函数或闭包 | `T`、兼容的接口（含 `any`）、`aop.Lazy[T]` 或 `func() T` |
| `.WithMetaFunc("k", fn)` | 非空 `func(aop.Meta) T`，可读取目标的包、接收者和方法名 | 除上行列出的类型外，还可直接接收 `func(aop.Meta) T` |

常量在编译期内联。形参为 `Lazy[T]` 时，生成代码用 `aop.LazyValue[T]` 包装常量，无需创建闭包。

动态参数的形参为 `T` 或兼容接口时，框架每次进入切面都会调用提供函数。形参为 `aop.Lazy[T]` 时，每次调用 `Get()` 才求值，不缓存结果。直接接收函数也可自行决定何时调用。`WithMetaFunc` 配合 `func() T` 时，生成代码会预先绑定当前目标的 `Meta`。

### 7.2 完整示例（静态 + 动态即时 + `Lazy[T]` 延迟 + `Meta` 动态）

~~~go
package billing

import (
	"context"
	"log/slog"
	"time"

	"github.com/hyperf/hf/aop"
)

// 同一切面同时接收：静态常量 level、即时动态值 reqTime、按需延迟值 label、函数透传 tagFn
func Audit(
	ctx context.Context,
	p aop.Point,
	level string,
	reqTime time.Time,
	label aop.Lazy[string],
	tagFn func() string,
) error {
	err := p.Proceed()
	if err != nil {
		// 仅在出错时才调用 label.Get() 与 tagFn()
		slog.ErrorContext(ctx, "failed",
			"level", level,
			"at", reqTime,
			"label", label.Get(),
			"tag", tagFn(),
			"err", err,
		)
	}
	return err
}

func now() time.Time               { return time.Now() }
func buildLabel(m aop.Meta) string { return m.Receiver + "." + m.Method }

type Service struct{}

func (s *Service) Charge(ctx context.Context, amount int64) error { return nil }

var _ = aop.Bind(
	(*Service).Charge,
	aop.Around(Audit).
		With("level", "high").
		WithFunc("reqTime", now).
		WithMetaFunc("label", buildLabel).
		WithMetaFunc("tagFn", func(m aop.Meta) string { return "svc:" + m.Method }),
)
~~~

### 7.3 编译期织入后的等价 Go 代码（含闭包源码保序提升）

本例中，`now()` 在进入 `Audit` 时执行。只有 `p.Proceed()` 返回错误，切面才调用 `label.Get()` 和 `tagFn()`。示例里的 `Charge` 直接返回 `nil`，所以不会打印错误日志。

向 `.WithFunc` 或 `.WithMetaFunc` 传入闭包等非函数符号表达式时，织入器会在原文件的临时副本里按源码顺序生成包级变量，例如 `var hf_fn0 = ...`。原有导入会保留。变量在包初始化时只初始化一次，`Match` 命中的多个目标共享该变量。

<details>
<summary>查看织入后的 Go 代码 · Charge 的参数求值</summary>

~~~go
package billing

import hf_pkg0 "context"
import hf_pkg1 "github.com/hyperf/hf/aop"

var hf_body0Meta = hf_pkg1.Meta{Package: "example.org/demo/modules/billing", Receiver: "*Service", Method: "Charge"}

func (hf_recv *Service) Charge(hf_arg0 hf_pkg0.Context, hf_arg1 int64) error {
	var hf_result struct {
		point   hf_pkg1.PointFrame
		written [0]bool
	}
	hf_err := hf_result.point.InvokeContext(hf_arg0,
		&hf_body0Meta,
		nil, hf_result.written[:],
		func(hf_ctx hf_pkg0.Context, hf_point hf_pkg1.Point) error {
			return Audit(hf_ctx, hf_point, "high", now(), hf_pkg1.LazyOf(func() string { return buildLabel(hf_body0Meta) }), func() string { return hf_fn0(hf_body0Meta) })
		},
		func(hf_arg0 hf_pkg0.Context) error {
			return hf_body0(hf_recv, hf_arg0, hf_arg1)
		},
	)
	return hf_err
}

// Extracted body
func hf_body0(s *Service, ctx context.Context, amount int64) error { return nil }

// Provider
var hf_fn0 = func(m aop.Meta) string { return "svc:" + m.Method }
~~~

</details>

## 8. 批量切入 `aop.Match` 与强制上下文约束 `aop.BindWithContext`

### 8.1 Hyperf（PHP）对应写法

~~~php
class AuditAspect extends AbstractAspect {
    public array $classes = [
        '*Service::Get*',
        'UserService::find',
    ];
    public function process(ProceedingJoinPoint $jp) {
        return $jp->process();
    }
}
~~~

### 8.2 HF Go 写法

~~~go
package catalog

import (
	"context"
	"github.com/hyperf/hf/aop"
)

type ProductService struct{}

func (s *ProductService) GetItem(ctx context.Context, id int64) error { return nil }
func (s *ProductService) GetList(ctx context.Context) error           { return nil }
func (s *ProductService) find(ctx context.Context, id int64) error    { return nil }
func LoadDefaults()                                                   {}

func Log(p aop.Point, scene string) {
	_ = p.Proceed()
}

// 1. BindWithContext：强制所有命中的方法首参必须是 context.Context（否则编译报错）
var _ = aop.BindWithContext(
	aop.Match("*Service.Get*", "ProductService.find"),
	aop.Around(Log, 50).With("scene", "query"),
)

// 2. 不含点的模式只匹配包级函数（不会匹配结构体方法）
var _ = aop.Bind(
	aop.Match("Load*"),
	aop.Around(Log).With("scene", "boot"),
)
~~~

`aop.Match` 只在当前包内查找目标。唯一的通配符 `*` 不能跨越 `.`。看上例中三个模式各自选中了什么。

| 模式 | 本例命中的目标 | 匹配范围 |
| --- | --- | --- |
| `*Service.Get*` | `ProductService.GetItem`、`ProductService.GetList` | 有点号的模式只匹配方法。值接收者和指针接收者都按类型名匹配，不跟随嵌入提升的方法 |
| `ProductService.find` | `ProductService.find` | 包内的私有方法也可以匹配 |
| `Load*` | `LoadDefaults` | 没有点号时只查包级函数，跳过 `_` 和 `init` |

每个模式至少要命中一个目标。一次 `Match` 中多个模式命中同一目标时只织入一次。若在独立声明中对同一目标重复绑定同一切面，编译会报错。

### 8.3 排除批量匹配的目标

例如，要让上面的 `GetList` 不再记录查询日志，把第一处选择器改为 `aop.Match("*Service.Get*", "ProductService.find").Exclude("ProductService.GetList")`，保留其余参数。`GetItem` 和 `find` 仍会执行 `Log`。

排除发生在校验切面签名之前。每个排除模式都要匹配原集合中的目标，最终至少保留一个目标。排除只对当前规则有效，其他独立绑定仍会执行。用 `hf aop explain` 或 `hf aop usages` 查看保留目标的排除列表和绑定位置。

## 9. 优先级排序、多层组合与跨包切面

### 9.1 执行顺序规则

切面按 `priority` 从大到小进入，返回时顺序相反。默认优先级为 `0`。优先级相同则按编译输入文件顺序和文件内的声明位置排序。

例如，下面先写了 `Inner`，但 `Outer` 的优先级更高。调用 `Process` 会依次打印 `outer`、`inner`、`body`。

~~~go
package chain

import "github.com/hyperf/hf/aop"

type Service struct{}

func (*Service) Process() { println("body") }
func Outer(p aop.Point)   { println("outer"); _ = p.Proceed() }
func Inner(p aop.Point)   { println("inner"); _ = p.Proceed() }

// 执行顺序：Outer(100) 进入 -> Inner(10) 进入 -> Body -> Inner(10) 退出 -> Outer(100) 退出
var _ = aop.Bind(
	(*Service).Process,
	aop.Around(Inner, 10),
	aop.Around(Outer, 100),
)
~~~

### 9.2 跨包切面（复用公共策略包）

要让多个包共用一套审计逻辑，可以把切面写成公共包中的导出函数，再在业务包里导入。支持导入别名。用注释指令标注限定名时，目标文件必须已经导入该包。若使用空白导入 `import _ "..."`，指令里写包声明名。

~~~go
// 文件：modules/policy/audit.go
package policy

import "github.com/hyperf/hf/aop"

func Audit(p aop.Point, event string) {
	_ = p.Proceed()
}
~~~

~~~go
// 文件：modules/orders/service.go
package orders

import (
	"example.org/demo/modules/policy"
	"github.com/hyperf/hf/aop"
)

type Service struct{}

func (s *Service) Submit(id string) {}

// 方式一：Go 原生声明
var _ = aop.Bind((*Service).Submit, aop.Around(policy.Audit, 20).With("event", "submit"))

// 方式二：注释指令（本文件已 import policy）
//
//hyperf:aspect policy.Audit priority=20 event="submit"
func (s *Service) Cancel(id string) {}
~~~

修改 `policy.Audit` 后，即使改动的代码会被编译器优化掉，调用方也会重新校验。编译代理会在导出 `Point` 切面的包里加入临时常量 `HF_AOP_Stamp_<sha256>`，让依赖方识别变化。使用本地 `replace` 的切面包也适用。

### 9.3 用 Go 类型声明注解

如果一组方法共用切面，但个别方法需要不同配置，可以用具名的非接口类型定义注解，在包级变量上关联切面。这里 `GetOne` 和 `GetList` 都匹配 `Get*`，再给 `GetOne` 单独加一条声明。

~~~go
package annotated

import "github.com/hyperf/hf/aop"

type Audit struct{ Name string }
type Public struct{}

func record(p aop.Point, cfg Audit) {
	if _, public := aop.Annotation[Public](p); !public {
		println(cfg.Name)
	}
	_ = p.Proceed()
}

var Policy = aop.Annotate[Audit](aop.Around(record))

func GetOne()  {}
func GetList() {}

var _ = aop.Bind(aop.Match("Get*"), Policy.With(Audit{Name: "default"}))
var _ = aop.Bind(GetOne, Policy.With(Audit{Name: "detail"}), aop.Tag(Public{}))
~~~

`GetList` 使用批量配置，打印 `default`。`GetOne` 的显式配置 `detail` 覆盖了同类型的默认值，但它还带有 `Public` 标签，因此 `record` 跳过打印。标签只提供元数据。同一级别重复绑定同类型注解会报错。

切面可直接接收 `Audit` 或 `aop.Lazy[Audit]`，形参名不能遮蔽业务参数。`With` 在包初始化时求值，`WithFunc` 和 `WithMetaFunc` 在读取时求值，多次读取可能重复调用提供函数。`aop.Annotation` 返回浅拷贝，未绑定或 `Point` 已过期时，第二个返回值为 `false`。

`Policy` 只用于静态绑定，不能重新赋值或取地址。需要跨包使用时，把导出的 `Policy`、注解类型及其切面函数放在同一主模块的组件包中。切面函数可以是私有的。用 `hf aop usages Audit` 查看实际命中的目标。

## 10. 底层桥接原语与错误哨兵（`Gate` / `Slot` / `Invoke*` / `Err*`）

要单独测试 `Point` 切面，可以直接调用桥接函数，无需先在业务方法上织入。将下面的代码保存为 `modules/policy/point_test.go`，在应用根目录运行 `go test -count=1 ./modules/policy`。

测试把 `id` 从 42 改为 43，并把结果 `"ok"` 改成 `"ok!"`。它还检查开始委托后修改参数、重复委托、向无上下文目标传递上下文时返回的错误。

~~~go
package policy_test

import (
	"context"
	"errors"
	"testing"

	"github.com/hyperf/hf/aop"
)

func TestPointAdviceDirectly(t *testing.T) {
	// 1. 直接测试带 ctx + error 的 Point 切面（InvokeContext / Input / Output）
	id := int64(42)
	var out string
	var written [1]bool

	myAdvice := func(ctx context.Context, p aop.Point) error {
		v, ok := aop.Arg[int64](p, "id")
		if !ok {
			return aop.ErrBinding
		}
		if err := aop.SetArg(p, "id", v+1); err != nil {
			return err
		}
		if err := p.ProceedContext(ctx); err != nil {
			return err
		}
		// 委托结束后再改参数返回 ErrStarted
		if err := aop.SetArg(p, "id", int64(99)); !errors.Is(err, aop.ErrStarted) {
			t.Fatalf("expected ErrStarted, got %v", err)
		}
		// 第二次委托返回 ErrNextCalled
		if err := p.Proceed(); !errors.Is(err, aop.ErrNextCalled) {
			t.Fatalf("expected ErrNextCalled, got %v", err)
		}
		got, _ := aop.Result[string](p, 0)
		return aop.SetResult(p, 0, got+"!")
	}

	err := aop.InvokeContext(
		t.Context(),
		aop.Meta{Package: "example.org/p", Receiver: "*Svc", Method: "Read"},
		nil,
		written[:],
		myAdvice,
		func(ctx context.Context) error {
			out, written[0] = "ok", true
			return nil
		},
		aop.Input("id", &id),
		aop.Output(0, &out),
	)
	if err != nil || id != 43 || out != "ok!" {
		t.Fatalf("err=%v id=%d out=%q", err, id, out)
	}

	// 2. 直接测试无 ctx 桥接（Invoke / InvokeVoid / InvokeContextVoid）与 ErrNoContext
	err = aop.Invoke(
		aop.Meta{Method: "Calc"},
		nil,
		nil,
		func(p aop.Point) error {
			if !errors.Is(p.ProceedContext(t.Context()), aop.ErrNoContext) {
				t.Fatal("expected ErrNoContext")
			}
			return p.Proceed()
		},
		func() error { return nil },
	)
	if err != nil {
		t.Fatal(err)
	}

	// 3. 测试 LazyOf / LazyValue / Lazy.Get
	lConst := aop.LazyValue("fixed")
	lDyn := aop.LazyOf(func() string { return "dynamic" })
	if lConst.Get() != "fixed" || lDyn.Get() != "dynamic" {
		t.Fatal("unexpected lazy values")
	}

	// 4. 测试 Gate.Enter / Gate.Close
	var g aop.Gate
	if !g.Enter() || g.Enter() {
		t.Fatal("Gate.Enter must succeed exactly once")
	}
	g.Close()
}
~~~

### 10.1 生成代码的调用帧

生成的最外层 `Point` 调用将一次性的 `aop.PointFrame` 和业务结果一起分配。包级元数据只供生成代码读取。切面调用 `Receiver` 时才需要传递接收者。手动测试仍可使用 `Invoke` 系列函数。请勿缓存或复用已结束的调用帧。

## 11. 全部 CLI 命令、参数与排查指南

### 11.1 `hf go <build|run|test> [ARG...]`（开发与测试入口）

`hf go` 自动通过 `-toolexec` 启用编译代理，参数沿用原生 `go` 命令的写法。以下是独立示例，请按项目实际情况替换包路径、命令名和文件名。

~~~sh
# 运行带 AOP 织入的应用或命令
hf go run . catalog read 42

# 运行带 AOP 织入的单元测试（支持 -race、-cover、-tags、-count、-run 等标准参数）
hf go test -race -count=1 ./...
hf go test -tags=integration ./modules/orders

# 使用 -C 指定目标模块目录（会保持 -C 位于最前）
hf go test -C ./services/billing -race ./...

# 使用自定义 modfile 或 go.work 多模块工作区
hf go build -modfile=go.custom.mod ./...

# 向目标程序传递字面参数（含 -- 或 -args 后的参数原样透传）
hf go test ./modules/catalog -args -test.v
hf go build -o ./bin/app .
~~~

原生 `go run`、`go test` 和 `go build` 不会触发编译期织入。带 `Require` 的包会在初始化时 panic。

如果 `hf go` 拒绝执行，请检查命令行和 `GOFLAGS`。已指定 `-toolexec` 时，框架不会覆盖现有代理。为保证跨包切面分析和编译读取同一份源码，`hf go` 也拒绝 `-overlay`。需要替换源码时，在独立工作目录中修改后再构建。

### 11.2 `hf build [DIR]`（生产发布构建）

~~~sh
hf build .
~~~

如果项目依赖 `github.com/hyperf/hf/aop`，或有 `//hyperf:before`、`//hyperf:aspect` 指令，构建前会先校验所有绑定。签名错误、动态键和异步使用 `Point` 都会中止发布。

通过校验后，构建命令启用 `-toolexec` 编译代理，生成已织入的 `dist/app` 和校验文件 `dist/SHA256SUMS`。`-trimpath` 会移除项目和临时织入目录的构建路径。未使用编译期 AOP 的项目沿用原有构建流程。

### 11.3 `hf check [DIR]` 与 `hf doctor [DIR]`（静态校验与环境诊断）

~~~sh
hf check .
hf doctor .
~~~

这两条命令先检查装配清单。若项目使用了 `aop` 或 `//hyperf:before`、`//hyperf:aspect`，还会对所有绑定做静态校验，无需生成二进制文件或修改项目源码。启用 AOP 且校验通过时，`hf doctor .` 输出 `aop OK`。

要同时核对生成包装和编译期绑定，可运行 [`hf aop check [--strict] [--json] [PACKAGE]`](aop.md#检查切面与包装文件)。默认只对未使用 `aop.Require` 的绑定发出警告，`--strict` 会将这些警告升级为错误。两种模式都拒绝无效绑定以及缺失、过期或失去目标的包装文件。

### 11.4 `hf aop explain|usages|preview`（静态查询与代码预览）

三条查询命令沿用实际编译时的绑定计划和代码生成器，不修改项目源码。

| 命令 | 用法 | 作用 |
| --- | --- | --- |
| `hf aop explain` | `hf aop explain [PACKAGE] <Type.method\|function>` | 查看目标的实际切面执行顺序（按优先级降序）、定义行、绑定行、命中模式和每个参数的绑定方式 |
| `hf aop usages` | `hf aop usages [PACKAGE] <advice-or-annotation>` | 反查某个切面命中了哪些包、类型、方法及配置值 |
| `hf aop preview` | `hf aop preview [PACKAGE] <Type.method\|function>` | 打印编译器实际生成的入口包装函数、抽出的原体以及提升的 `// Provider` 变量 |

`[PACKAGE]` 省略时默认扫描 `./...`。当短名称在多个包中存在歧义时，命令会返回非零状态并列出候选全限定名。

~~~sh
hf aop explain ./modules/catalog Reader.ReadOne
hf aop usages ./modules/catalog guard
hf aop preview ./modules/catalog Reader.ReadOne
~~~

以[迁移后的 Reader](aop-migration.md) 为例，先执行优先级 100 的 audit，再执行优先级 10 的 guard。反查注解时也可将 guard 换成注解类型名。

### 11.5 从业务签名生成切面

命令格式为 `hf aop gen [--kind before|guard|around|point] [--name NAME] [--dry-run] [PACKAGE] TARGET`。选项放在位置参数前。省略包名时使用当前包，默认生成 `point`。选择 `guard` 时，目标的末尾返回值必须是 `error`。

先加 `--dry-run` 查看结果，再生成文件。命令会校验绑定并创建独立的 `aop_<名称>_hook.go`，不会覆盖已有文件。

~~~sh
hf aop gen --dry-run --kind around --name Audit ./modules/catalog Reader.ReadOne
hf aop gen --kind around --name Audit ./modules/catalog Reader.ReadOne
hf go test ./modules/catalog
~~~

模板使用显式的 `Bind`。请选业务源码中的普通方法作为目标，避免直接编辑生成物。

### 11.6 同步可读的织入快照

快照是目标文件末尾的注释，供代码审阅时对照。即使快照已写入，原生 Go 构建也不会执行切面。

| 命令 | 作用 |
| --- | --- |
| `hf aop sync [PACKAGE]` | 生成或更新快照，内容不变时保留原文件和修改时间 |
| `hf aop sync --check [PACKAGE]` | 只检查快照是否过期 |
| `hf aop clean [PACKAGE]` | 移除快照 |

省略包名时默认选择当前目录下的 `./...`。命令只处理主模块中当前构建选中的非测试源码。不要手改标记块，也不要把 cgo 生成的临时文件作为回写目标。

若想在编译前同步 `./...` 的快照，可运行 `hf go test --aop-annotate ./...`。开关紧跟 `build`、`run` 或 `test`。省略时默认不回写。

## 12. 常见编译期校验报错速查

| 报错关键词 | 原因 | 解决方法 |
| --- | --- | --- |
| `import "github.com/hyperf/hf/aop" in the target package` | 目标包使用了 `//hyperf:aspect` 但未导入 `aop` | 在目标包添加 `import _ "github.com/hyperf/hf/aop"` |
| `BindWithContext requires first parameter to be context.Context` | `BindWithContext` 命中的目标首参不是 `context.Context` | 调整目标签名或改用 `aop.Bind` |
| `Point.ProceedContext requires first parameter to be context.Context` | 在无 `ctx` 目标上调用了 `p.ProceedContext` | 改用通用的 `p.Proceed()` |
| `last result must be error` | 返回 `error` 的 `Point` 切面或 `Guard` 切入了无 `error` 目标 | 将 `Point` 切面改为无返回值 `func(p aop.Point)`，或给目标补 `error` |
| `constant parameter name` / `constant result index` | `aop.Arg`/`SetArg`/`Result`/`SetResult` 传入了运行期变量 | 改为字符串/整数编译期常量 |
| `use Point directly` / `Point access must be synchronous` | 将 `p` 赋值别名、传给辅助函数或放入 `go func()` 异步使用 | 先用 `aop.Arg`/`Receiver` 取出强类型值再传给辅助函数或 goroutine |
| `option "x" would hide a business parameter` | `.With*` 配置名与目标业务参数重名 | 为切面配置形参换一个不冲突的名字 |
| `no targets for pattern "..."` | `aop.Match` 中的某个模式未命中任何目标 | 检查类型/方法名拼写或移除无效模式 |
| `direct recover in ... would change semantics after weaving` | 目标函数体直接调用了内置 `recover()` | 保留直接调用 recover 的恢复函数，改用其他业务函数作为织入目标 |
| `cannot use woven function as advice` | 把本身被织入的函数又当成切面绑定（防止调用环） | 切面必须是未被织入的普通包级函数 |
