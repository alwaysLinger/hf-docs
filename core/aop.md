# 面向切面编程

[开发手册](../README.md) · [依赖注入](di.md) · [调用上下文](context.md)

多个方法都要记审计日志或清理输入时，可以把这段逻辑写成切面。切面决定是否继续调用下一层，也能在业务方法返回后处理结果。先看要增强的是新入口还是已有方法，再选织入方式。

| 适用场景 | 如何织入 | 测试与构建 |
| --- | --- | --- |
| 为私有实现[生成公开方法](#为一组方法添加审计)，或需要多次调用下游 | 使用 `aspect` 和 `//hyperf:weave`。运行 `hf generate .` 并提交生成的包装文件 | 继续用原生 Go 命令 |
| [增强已有函数或方法](#为已有方法添加编译期切面)，按签名改参数、读取注解或修改结果 | 用 `aop` 声明绑定，编译时织入。每层最多调用一次下游 | 用 `hf go test`、`hf go run` 和 `hf build` |

两个示例可以独立运行。排查已有项目时，先[检查切面与包装文件](#检查切面与包装文件)，再按需查阅[行为调整](#调整编译期切面的行为)和[生成与排查](#生成预览与排查)。

## 为一组方法添加审计

`Reader` 提供两个读取入口。`ReadThrough` 会调用同一实例的 `ReadOne`。两个入口都要记录审计日志，只有 `ReadOne` 需要检查访问权限。

用 `hf new --preset minimal demo example.org/demo` 创建应用，在 `demo/modules/catalog/reader.go` 中写入以下代码。

~~~go
package catalog

import (
	"context"
	"errors"
	"log/slog"

	"github.com/hyperf/hf/aspect"
)

type Reader struct{}
type read = aspect.Method[string, string]

func NewReader() *Reader { return &Reader{} }

//hyperf:weave rule 100 Read* ReadOne
func (r *Reader) audit(name string, next read) read {
	return func(ctx context.Context, key string) (string, error) {
		slog.InfoContext(ctx, "begin", "method", name)
		defer slog.InfoContext(ctx, "end", "method", name)
		return next(ctx, key)
	}
}

//hyperf:weave rule 10 ReadOne
func (r *Reader) guard(_ string, next read) read {
	return func(ctx context.Context, key string) (string, error) {
		if key == "private" {
			return "", errors.New("denied")
		}
		return next(ctx, key)
	}
}

//hyperf:weave ReadOne rules
func (r *Reader) readOne(_ context.Context, key string) (string, error) {
	return "item:" + key, nil
}

//hyperf:weave ReadThrough rules
func (r *Reader) readThrough(ctx context.Context, key string) (string, error) {
	return r.ReadOne(ctx, key)
}

//hyperf:command catalog read
func Read(ctx context.Context, args []string, reader *Reader) (string, error) {
	if len(args) != 1 {
		return "", errors.New("expected one key")
	}
	return reader.ReadThrough(ctx, args[0])
}
~~~

在应用根目录 `demo/` 运行。

~~~sh
hf generate .
hf check .
hf describe aspects
hf aop check ./modules/catalog
go run . catalog read 42
go run . catalog read private
~~~

`catalog read 42` 输出 `item:42`，审计日志记录了两次进入和两次退出。可以沿着调用链看每个切面在哪里执行。

~~~text
ReadThrough  开始审计
└─ ReadOne   开始审计
   ├─ guard  检查 key
   └─ readOne  仅在 guard 放行后读取
   ReadOne   结束审计
ReadThrough  结束审计
~~~

`catalog read private` 报错 `denied` 并以非零状态退出。这次 `guard` 没有调用 `next`，因此跳过了 `readOne`。两层审计的 `defer` 仍会执行。这里仅用字符串判断演示如何提前返回。

`hf describe aspects` 会列出 `ReadOne`、`ReadThrough` 以及两条规则的声明和源码位置。`hf aop check ./modules/catalog` 会核对生成的包装文件，并按方法列出匹配结果。`ReadOne` 先执行 `self.audit` 再执行 `self.guard`，`ReadThrough` 只执行 `self.audit`。只需单方法示例时，可用 [`hf make aspect note`](../quick-start/generators.md) 生成一个带输入规范化逻辑的服务。

## 选择方法

在私有切面方法上使用 `//hyperf:weave rule 优先级 模式 [更多模式]`，在私有业务方法上使用 `//hyperf:weave 公开方法名 rules`。

规则只匹配同一接收者上显式选择 `rules` 的公开方法名，区分大小写。`*` 匹配零个或多个字符。上例中 `Read*` 和 `ReadOne` 同时命中了 `ReadOne`，但它们属于同一条规则，所以只执行一次 `audit`。

优先级数值越大，切面越靠外，越早进入、越晚返回。同优先级先按包内文件名的字典序，再按文件内声明顺序进入。

`Reader` 和 `*Reader` 分别匹配。业务方法的接收者须为非泛型类型，签名为 `(context.Context, In) (Out, error)`。切面的 `aspect.Method[In, Out]` 必须和目标方法匹配。遇到多个参数或结果时，可把它们组合成结构体。

未标记的方法和其他接收者不受影响。若规则没有匹配任何入口，或选择了 `rules` 的入口却没有匹配到规则，生成器会报告相应的源码位置。

## 在内部调用时保留切面

生成器在 `modules/catalog/zz_hyperf_weave.gen.go` 里写入 `ReadOne` 和 `ReadThrough`。业务代码也要调用生成的公开方法。若将示例中的 `r.ReadOne(ctx, key)` 改为 `r.readOne(ctx, key)`，生成器会报告 `bypasses advice, use ReadOne`。该检查只覆盖本次构建选中的包源码。权限敏感的操作仍应校验真实调用者和资源归属。

共享接收者上的切面可以访问[构造时注入的服务](di.md)。每次调用的计时、跟踪信息请保存在返回函数的局部变量或 `ctx` 里。跨请求共享的可变字段需要自行同步。

## 显式声明一条调用链

若各业务方法使用的切面差别很大，也可以直接列出切面。要将上例改成显式链，移除 `audit` 和 `guard` 上两条 `rule` 声明，保留两个方法体，再分别将业务方法的声明替换为下表中的内容。

| 业务方法 | 替换声明 |
| --- | --- |
| `readOne` | `//hyperf:weave ReadOne once self.guard:10 self.audit:100` |
| `readThrough` | `//hyperf:weave ReadThrough once self.audit:100` |

`self.` 引用当前接收者的方法或已初始化的函数字段。包级切面直接写名称。显式链同优先级时按列出顺序进入。替换后重新执行 `hf generate .`，两个命令的业务行为保持一致。

## 控制委托次数

使用 `rules` 或显式链上的 `once` 时，每次调用都重新建立切面链，每一层最多委托一次。第二次调用 `next` 会得到输出类型的零值和 `aspect.ErrNextCalled`，即使第一次调用失败或触发 panic 也不会恢复次数。不要保存 `next` 留给下一次请求。

省略显式链的 `once` 时允许多次委托，应先确认业务操作可安全重复。需要手动装配时，可选用 `aspect.Bind` 绑定固定顺序的切面，或用 `aspect.BindRules` 在装配时为一个方法匹配规则。调用方须通过返回的函数进入切面链，直接调用原函数会跳过切面。

## 为已有方法添加编译期切面

假设已有一个 `Reader.Read` 方法。调用方传入 `" 42 "` 时，希望读取 `42`。传入 `" private "` 时，希望拒绝访问，同时记下这次失败。下面用三个切面实现，业务方法仍然只负责读取。

请使用支持 `hf go` 的 HF 版本。新项目可运行 `hf new --preset minimal demo example.org/demo`，再进入 `demo/`。已有应用直接新建下文的文件即可。

如果沿用上一个示例的应用，之后也要用 `hf go run . catalog read 42` 运行旧命令。两个命令共享应用入口，启动时都会初始化下面的 `files` 包。该包使用了 `aop.Require`，未织入时会阻止应用启动。

### 声明目标和切面

新建 `modules/files/reader.go`。这里用拼接字符串模拟读取，用固定键演示拒绝访问。实际授权应根据调用者身份和资源归属判断。

~~~go
package files

import (
	"context"
	"errors"
	"log/slog"
	"strings"

	"github.com/hyperf/hf/aop"
)

type Reader struct{}

func NewReader() *Reader { return &Reader{} }

func (*Reader) Read(ctx context.Context, key string) (string, error) {
	if err := ctx.Err(); err != nil {
		return "", err
	}
	return "file:" + key, nil
}

func trim(key *string) { *key = strings.TrimSpace(*key) }

var ErrDenied = errors.New("denied")

func guard(key string) error {
	if key == "" || key == "private" {
		return ErrDenied
	}
	return nil
}

func audit(ctx context.Context, p aop.Point, event string) error {
	err := p.Proceed()
	slog.InfoContext(ctx, event, "method", p.Meta().Method, "err", err)
	return err
}

var _ = aop.BindWithContext((*Reader).Read,
	aop.Around(audit, 100).With("event", "file.read"),
)

var _ = aop.Require(aop.Bind((*Reader).Read,
	aop.Before(trim, 80),
	aop.Before(guard, 60),
))

//hyperf:command files read
func ReadFile(ctx context.Context, args []string, reader *Reader) (string, error) {
	if len(args) != 1 {
		return "", errors.New("expected one key")
	}
	return reader.Read(ctx, args[0])
}
~~~

`aop.Bind` 放在目标所在包的顶层，使用 `var _ = ...` 声明。方法写成方法表达式 `(*Reader).Read`，不要传入已绑定实例的 `reader.Read`。包级函数直接传函数名。切面可以是本包函数或从其他包导入的导出函数。

普通 `Bind` 允许目标省略上下文或末尾的 `error`，具体要求取决于各个切面的签名。`BindWithContext` 要求所有命中目标的首参都是 `context.Context`。

同一目标的多个绑定按优先级从大到小进入，返回时顺序相反。优先级默认为 0，同优先级按编译输入中的声明顺序进入。下面按 `Read` 的实际执行顺序，说明为什么拒绝访问时仍能留下审计记录。

| 优先级 | 切面 | 执行过程 |
| --- | --- | --- |
| 100 | `audit` | `p.Proceed()` 调用内层，返回后记录方法名和错误。用 `return err` 将拒绝原因交给调用者 |
| 80 | `trim` | 按业务参数名 `key` 绑定。`*string` 让切面可以改写本次调用的参数，后续各层看到清理后的值 |
| 60 | `guard` | 返回 `error` 的 `Before` 就是守卫。返回 `nil` 才会进入业务方法，返回错误时业务结果为零值 |

`aop.Require` 保护它包住的绑定。普通 `go build` 可能编译成功，但未织入的程序在初始化这个包时会 panic。没有保护的绑定则会被原生 Go 跳过。请同时调整本地、IDE、CI 和发布流程的入口。

### 运行并核对执行顺序

在应用根目录执行。这里的 `hf generate .` 为新命令和构造函数生成装配。编译期切面在 `hf go` 或 `hf build` 编译时织入，默认只修改临时编译输入。

~~~sh
hf generate .
hf check .
hf aop explain ./modules/files Reader.Read
hf go run . files read " 42 "
~~~

`explain` 应依次列出 `100 point audit`、`80 before trim` 和 `60 guard guard`，还能看到参数来源、切面定义和绑定位置。第一条业务命令返回 `file:42`，审计日志含 `file.read method=Read err=<nil>`。

再单独运行拒绝用例。保留引号中的空格，才能验证守卫收到的是清理后的键。

~~~sh
hf go run . files read " private "
~~~

命令输出 `denied` 并以非零状态退出。日志含 `file.read method=Read err=denied`。如果把守卫放到 `trim` 之前，带空格的键会绕过本例的检查。

### 用测试固定成功和拒绝行为

新建 `modules/files/reader_test.go`。直接调用公开方法即可覆盖整个切面链。

~~~go
package files

import (
	"errors"
	"testing"
)

func TestRead(t *testing.T) {
	r := NewReader()
	got, err := r.Read(t.Context(), " 42 ")
	if got != "file:42" || err != nil {
		t.Fatalf("read: got %q, %v", got, err)
	}
	got, err = r.Read(t.Context(), " private ")
	if got != "" || !errors.Is(err, ErrDenied) {
		t.Fatalf("guard: got %q, %v", got, err)
	}
}
~~~

~~~sh
hf go test -race -count=1 ./modules/files
hf build .
./dist/app files read " 42 "
~~~

测试应通过，发布产物也应返回 `file:42`。需要验证防漏保护时，单独执行 `go test -count=1 ./modules/files`，预期出现 `required binding was not woven`。

## 确定切面的目标模块

先确认要增强的方法在哪里定义。应用可以从依赖导入切面函数，在本地目标上使用它。独立组件通过 `//hyperf:component` 注册命令、服务等入口后，目标函数依然属于组件自己的 Go 模块。即便两个模块放在同一个仓库，或通过本地 `replace` 引入，应用构建也不会改写依赖源码。在同一个 `go.work` 中，多个模块都可能显示 `Module.Main=true`。判断目标归属时，检查目标目录向上最近的 `go.mod` 是否就是应用的模块文件。

| 绑定方式 | 交付前的行为 |
| --- | --- |
| 本地目标使用外部切面函数 | 可织入。构建并核对正常输出和拒绝路径 |
| 外部组件在自己的目标上声明 `aop.Require` | 生成、检查和构建均报错，指出模块与目标符号 |
| 外部组件在自己的目标上声明可选绑定 | 给出警告，严格检查拒绝。直接运行产物不会获得该增强 |

交付前在应用根目录运行 `hf generate`、`hf aop check --strict` 和 `hf build`。`hf go` 是底层 Go 命令代理，不负责检查完整的组件装配。

在 `hf aop check --json` 中检查 `diagnostics` 的 `dependency_binding`。若业务依赖增强效果，可将目标移入应用模块，也可由组件显式调用切面逻辑。移除 `Require` 只能取消必需约束，不能让外部目标生效。

生成、检查和构建时保持相同的 `GOFLAGS`、平台和 `CGO_ENABLED`。用 `go list -json ./modules/...` 核对 `GoFiles` 与 `CgoFiles`。支持的声明会从活动源文件中读取。方法包装遇到不支持的 cgo 目标时应先把目标移到普通 Go 包。指令中的冒号后允许空白，字符串中的同名文本不会注册切面。

## 检查切面与包装文件

准备发布时，先用 `hf aop check` 查出哪些方法依赖编译期织入，再按项目要求决定是否启用 `--strict`。命令只读项目文件，不启动应用。它能检查当前源码和生成的包装，无法证明某个二进制文件已织入切面。发布前仍要用实际产物测试正常和拒绝路径。

检查使用本机 Go 工具链，关闭工作区（`GOWORK=off`），不会联网下载依赖。请在应用模块根目录运行，先确保当前模块的依赖可用。省略包名时检查 `./...`，也可以传入一个 Go 包或包模式。检查范围随当前平台、构建标签和 cgo 开关变化。检查选中的本地包及其显式导入的组件绑定，不包括测试文件，也不会把整个依赖树当作可织入的目标。

~~~sh
hf aop check
hf aop check --json ./modules/files
~~~

| JSON 字段 | 如何判断 |
| --- | --- |
| `weave` | 按包列出包装文件和状态。`current` 表示内容与当前声明一致。`bindings` 按预期调用顺序列出切面，每条记录的 `file` 和 `line` 指向被包装的私有方法 |
| `compile_checked` | 为 `false` 时，编译期分析尚未完成。先处理报错再重查，此时切勿把空数组当作没有绑定 |
| `compile` | 按目标列出编译期切面。`file` 和 `line` 标明绑定位置，`required` 表示这条绑定是否直接由 `aop.Require` 保护 |
| `diagnostics` | 每项包含级别 `level`、诊断码 `code` 和说明 `message`。警告允许检查通过，有错误时 `ok` 为 `false` 并以非零状态退出 |

上例中，`Reader.Read` 的 `trim` 和 `guard` 共用一个 `Require`，`audit` 则单独绑定。默认检查会为 `audit` 报 `optional_binding` 警告，仍以零状态退出。单独运行 `hf aop check --strict ./modules/files`，同一条提示会升级为错误，命令以非零状态退出。虽然未织入时这个包已经无法初始化，严格模式仍逐条核对绑定。

如果团队要求连审计也必须织入，可用 `aop.Require(...)` 包住整个 `aop.BindWithContext(...)` 表达式，重跑严格检查和 `hf go test ./modules/files`。使用类型化注解时也要保护对应的绑定。注释指令无法直接加 `Require`，可改写成显式绑定。只提供元数据的 `aop.Tag` 不会单独增加切面。

包装文件缺失（`missing`）或与当前声明不符（`stale`）时，两种模式都会失败。核对声明后运行 `hf generate .`。如果移除了最后一个目标，原包装文件仍在（`orphan`），先排除构建标签选错的可能，再按[迁移指南](aop-migration.md#更换目标和切面)核对文件归属和内容。检查命令不会替你删除它。

自建工具若依赖完整 HF 模块，可导入 `github.com/hyperf/hf/weaving`，调用 `weaving.Inspect(dir, files)`。离线应用随附的 `framework/` 不含此工具包。传入 `go list -json` 中的 `Dir` 和 `GoFiles`，保持构建标签一致，依赖解析使用 `readonly` 或 `vendor` 模式。检查成功后，`Inspection.State` 为 `none` 表示该包既无包装声明，也无旧包装文件。`Inspection.Bindings` 给出计划中的切面顺序。编译期绑定请用上面的命令查询。

## 调整编译期切面的行为

下面每种写法都从原始的 `modules/files/reader.go` 出发。试下一种之前，先恢复原示例。每次修改后，用 `hf aop explain ./modules/files Reader.Read` 核对实际绑定，再运行 `hf go test ./modules/files`。

### 就近标注单个方法

只想在方法旁标注审计时，删除原先包含 `audit` 的整段 `var _ = aop.BindWithContext(...)`，保留 `audit` 函数和受 `Require` 保护的绑定。在 `Read` 的声明正上方添加一行。

~~~go
//hyperf:aspect audit priority=100 event="file.read"
~~~

`//hyperf:aspect` 声明环绕切面，`//hyperf:before` 声明前置切面或守卫。例如，`//hyperf:before trim priority=80` 等效于 `aop.Before(trim, 80)`。同一目标的同一切面只能选一种写法，重复绑定会报错。

这些指令可与 `//hyperf:route`、`//hyperf:command`、`//hyperf:provide` 一起使用。指令选项接受常量字面量，动态取值或要求强制织入时请用 Go 声明。

### 按需生成切面参数

`.With("event", "file.read")` 按切面形参名传入常量。若多个方法共用审计，可将 `audit` 函数和它的绑定替换为下面的代码，根据目标名称生成事件名。

~~~go
func eventName(m aop.Meta) string { return "file." + m.Method }

func audit(ctx context.Context, p aop.Point, event aop.Lazy[string]) error {
	err := p.Proceed()
	slog.InfoContext(ctx, event.Get(), "method", p.Meta().Method, "err", err)
	return err
}

var _ = aop.BindWithContext((*Reader).Read,
	aop.Around(audit, 100).WithMetaFunc("event", eventName),
)
~~~

日志中的事件名变为 `file.Read`。若无须读取目标信息，可改用 `.WithFunc("event", fn)`，其中 `fn` 的签名为 `func() string`。

形参写成 `string` 时，一进入切面就会求值。写成 `aop.Lazy[string]` 时，每次 `Get()` 都会调用提供函数。若要复用结果，请将它保存在局部变量中。选项名不能与目标业务参数名冲突。

### 用强类型 next 给下游设置超时

当切面知道目标的返回类型时，可直接接收 `next`。在导入列表中加入 `"time"`，将以下代码追加到文件末尾。守卫通过后才开始计时。

~~~go
func limit(ctx context.Context, next func(context.Context) (string, error)) (string, error) {
	child, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	return next(child)
}

var _ = aop.Bind((*Reader).Read, aop.Around(limit, 40))
~~~

`next(child)` 将派生上下文传给业务方法，下游仍需主动响应取消。若沿用当前上下文，可将 `next` 声明为 `func() (string, error)` 并调用 `next()`。业务参数已绑定，无需再传 `key`。

每层最多调用一次 `next`。重复调用时，若最后一个返回值为 `error`，会收到 `aop.ErrNextCalled`。没有这个返回值时会触发 panic。

### 用 Point 读取参数并提前返回

多个方法签名不同时，可用 `aop.Point` 复用切面。切面可在 `Point` 前接收 `context.Context`，也可以返回 `error`。无返回值时默认保留下游错误。声明了 `error` 的切面若要保留原错误，请像 `audit` 一样返回 `Proceed` 的结果。

将以下代码追加到文件末尾，用固定键模拟缓存命中。缓存切面的优先级低于守卫，让缓存命中也经过权限检查。

~~~go
func sample(p aop.Point) error {
	key, ok := aop.Arg[string](p, "key")
	if !ok {
		return aop.ErrBinding
	}
	if key == "sample" {
		return aop.Return(p, "cached:sample", nil)
	}
	return p.Proceed()
}

var _ = aop.Bind((*Reader).Read, aop.Around(sample, 40))
~~~

运行 `hf go run . files read " sample "` 应得到 `cached:sample`。命中时 `aop.Return` 写入业务值和错误，外层的 Go `return` 结束切面。未命中时 `p.Proceed()` 继续调用业务方法。

| 需要做什么 | 写法与约束 |
| --- | --- |
| 读取目标信息和接收者 | `p.Meta().Method` 获取方法名。`r, ok := aop.Receiver[*Reader](p)` 获取当前实例，使用前检查 `ok` |
| 改写参数 | 在委托前调用 `aop.SetArg(p, "key", value)` 并检查错误。开始委托后会返回 `aop.ErrStarted` |
| 替换上下文 | 目标首参是 `context.Context` 时可调用 `p.ProceedContext(child)`。它与 `p.Proceed()` 共用一次委托机会，重复调用返回 `aop.ErrNextCalled` |
| 修改成功结果 | 委托成功后用 `v, ok := aop.Value[string](p)` 读取唯一业务值，再用 `aop.SetValue(p, v)` 写回。多值用 `aop.Result[T](p, index)` 和 `aop.SetResult(p, index, v)`，从 0 开始，末尾的 `error` 不占序号 |
| 处理错误 | `aop.Error(p)` 读取当前错误。委托后可用 `aop.SetError(p, err)` 覆盖或 `aop.ClearError(p)` 清除。切面显式返回的非空错误优先。成功返回前必须写齐业务结果，否则会得到 `aop.ErrMissingResult` |

参数名和结果下标须是编译期常量，读写类型须与目标签名匹配。只在当前切面内同步操作 `p`，不要保存它、传给辅助函数或交给 goroutine。需要异步处理时先取出所需数据。

### 批量匹配、排除目标和覆盖注解

如果多个读取入口需要不同的审计事件，可以用 Go 类型描述配置。删除原示例的 `audit` 函数和它的 `BindWithContext` 声明，保留清理和守卫的绑定，再追加以下代码。

~~~go
func (r *Reader) ReadLatest(ctx context.Context) (string, error) {
	return r.Read(ctx, "42")
}

func (*Reader) ReadHealth() bool { return true }

type Audit struct{ Event string }

func record(ctx context.Context, p aop.Point, cfg Audit) error {
	err := p.Proceed()
	slog.InfoContext(ctx, cfg.Event, "method", p.Meta().Method, "err", err)
	return err
}

var policy = aop.Annotate[Audit](aop.Around(record, 100))

var _ = aop.BindWithContext(
	aop.Match("Reader.Read*").Exclude("Reader.ReadHealth"),
	policy.With(Audit{Event: "file.lookup"}),
)

var _ = aop.Bind((*Reader).Read, policy.With(Audit{Event: "file.read"}))
~~~

运行以下命令检查匹配结果。

~~~sh
hf aop usages ./modules/files Audit
hf aop explain ./modules/files Reader.Read
hf aop explain ./modules/files Reader.ReadLatest
~~~

| 目标 | 选中的配置 | 日志 |
| --- | --- | --- |
| `Read` | 显式 `Audit` 覆盖批量默认值，`record` 只执行一次 | `file.read` |
| `ReadLatest` | 使用批量默认值，内部再调用 `Read` | 先记录内层的 `file.read`，再记录外层的 `file.lookup` |
| `ReadHealth` | 在检查签名前就被排除，因此无需接收上下文 | 此绑定不记录日志 |

`Match` 只搜索当前包。`Reader.Read*` 匹配方法，`Read*` 只匹配包级函数。每个模式都必须命中。每个排除模式都要匹配原集合中的目标，最终至少保留一个目标。`Exclude` 只影响当前 `Match`，其他独立绑定仍然有效。

同一级别重复绑定同类型注解会报错。若只想附加元数据，可以在绑定中加入 `aop.Tag(...)`，在已有切面中用 `aop.Annotation[T](p)` 读取。标签本身不会增加切面。

## 生成、预览与排查

以下命令在应用根目录运行，目标选择器写作 `Reader.Read`，省略 Go 方法表达式里的括号和星号。

~~~sh
hf aop usages ./modules/files guard
hf aop preview ./modules/files Reader.Read
hf aop gen --dry-run --kind around --name Trace ./modules/files Reader.Read
~~~

`usages` 反查守卫绑定到哪些目标，`preview` 显示生成的入口和抽出的业务函数体。`gen` 根据目标签名生成切面模板，可选 `before`、`guard`、`around`、`point`。去掉 `--dry-run` 后会创建 `modules/files/aop_Trace_hook.go`，其中包含切面函数和绑定，遇到同名符号或现有文件会报错。

如需在源码中保留可阅读的织入预览，可按需执行下面的命令。快照只是注释，不能让原生 Go 构建执行切面。

~~~sh
hf aop sync ./modules/files
hf aop sync --check ./modules/files
hf aop clean ./modules/files
~~~

`sync` 写入快照，`sync --check` 只检查是否过期，`clean` 移除快照。省略包路径时三者默认选择 `./...`。

| 现象 | 检查方法 |
| --- | --- |
| `hf describe aspects` 看不到目标 | 用 `hf aop check` 同时查看两种来源。`describe aspects` 只列 `weave` 声明，编译期绑定详情用 `hf aop explain` 查询 |
| 业务结果没有变化或出现 `required binding was not woven` | 核对实际运行的测试和构建命令。使用 `hf go test`、`hf go run`、`hf go build` 或 `hf build` |
| 改名后无法编译 | 核对 `Match` 模式、切面形参名和 `Arg` 的常量名。守卫和返回 `error` 的 Point 切面要求目标以 `error` 结尾 |
| 批量绑定出现签名错误 | 检查命中集合，缩小模式或排除不兼容的目标。泛型函数、泛型接收者方法、变参函数、`init` 和直接调用 `recover` 的目标不支持织入 |

更多签名组合、跨包复用和生成代码示例见[编译期 AOP 完整示例与 API 手册](aop-examples.md)。已有 `//hyperf:weave` 项目可按[迁移指南](aop-migration.md)逐个切换目标。
