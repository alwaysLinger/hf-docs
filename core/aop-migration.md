# 从 `weave` 或旧版迁移到新版编译期 AOP

[开发手册](../README.md) · [原有 Reader 示例](aspect.md) · [编译期 AOP 手册](aop.md)

本例将 [`Reader` 的生成式包装](aspect.md#为一组方法添加审计)改为编译期织入。调用方仍使用 `Reader.ReadThrough`、`Reader.ReadOne` 和 `catalog read`。如果你原本已经在使用旧版编译期 AOP（`Bind`/`Before`/`Around`），可直接跳到文末的[从旧版编译期 AOP 升级](#从旧版编译期-aop-升级)。

迁移前只需确认一点：本地、CI 和发布环境都能运行相同版本的 `hf`，因为迁移后测试和构建必须通过 `hf test` / `hf go` / `hf build` 执行。新版编译期 AOP 支持串行重试，原本依赖多次调用 `next` 的逻辑也可以直接迁入。

## 固定公开行为

在原有示例项目中添加 `modules/catalog/reader_test.go`。测试通过公开入口调用，能发现内部调用绕过鉴权的问题。

~~~go
package catalog

import "testing"

func TestReadThrough(t *testing.T) {
	r := NewReader()
	if got, err := r.ReadThrough(t.Context(), "42"); got != "item:42" || err != nil {
		t.Fatalf("read: %q, %v", got, err)
	}
	if got, err := r.ReadThrough(t.Context(), "private"); got != "" || err == nil || err.Error() != "denied" {
		t.Fatalf("guard: %q, %v", got, err)
	}
}
~~~

~~~sh
hf generate .
go test -count=1 ./modules/catalog
go run . catalog read 42
~~~

确认测试通过，命令输出 `item:42`。日志顺序应为进入 `ReadThrough`、进入 `ReadOne`、退出 `ReadOne`、退出 `ReadThrough`。保存当前源码和生成文件，便于对照和回退。

## 更换目标和切面

用下列代码替换 `modules/catalog/reader.go`。注意保留内部的 `r.ReadOne` 调用。主要改动集中在三个位置。

| 位置 | 迁移后的写法 |
| --- | --- |
| 公开入口 | 把两个私有实现改成同名公开方法，调用方直接进入织入后的方法 |
| 审计 | 使用标准签名 `func(ctx context.Context, p aop.Point) error`，通过 `p.Meta().Method` 获取方法名；用 `aop.Weave` + `aop.Match` 限定范围 |
| 守卫 | 使用 `aop.Arg[string](p, "key")` 读取参数，拒绝时直接返回错误不调用 `p.Proceed()`；用 `aop.WithRequireError()` 确保目标带错误返回，用 `aop.Require` 防止漏织入 |

~~~go
package catalog

import (
	"context"
	"errors"
	"log/slog"

	"github.com/hyperf/hf/aop"
)

type Reader struct{}

func NewReader() *Reader { return &Reader{} }

func audit(ctx context.Context, p aop.Point) error {
	name := p.Meta().Method
	slog.InfoContext(ctx, "begin", "method", name)
	defer slog.InfoContext(ctx, "end", "method", name)
	return p.Proceed()
}

func guard(_ context.Context, p aop.Point) error {
	if aop.Arg[string](p, "key") == "private" {
		return errors.New("denied")
	}
	return p.Proceed()
}

var _ = aop.Weave(
	aop.Match("Reader.ReadOne", "Reader.ReadThrough"),
	aop.WithAspect(aop.Func(audit)),
	aop.WithPriority(100),
)
var _ = aop.Require(aop.Weave(
	(*Reader).ReadOne,
	aop.WithAspect(aop.Func(guard)),
	aop.WithPriority(10),
	aop.WithRequireError(),
))

func (r *Reader) ReadOne(_ context.Context, key string) (string, error) {
	return "item:" + key, nil
}

func (r *Reader) ReadThrough(ctx context.Context, key string) (string, error) {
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

如果原切面依赖业务实例状态，在切面中直接调用 `aop.Receiver[*Reader](p)` 获取当前接收者（快路径下编译期校验接收者类型，不再返回第二个布尔值）。

本例迁移了包内全部 `weave` 目标。此时运行 `hf aop check ./modules/catalog` 会报告 `orphan`，因为旧的 `modules/catalog/zz_hyperf_weave.gen.go` 还在。核对文件头和版本差异，确认只含旧包装后再移出项目（保留一份可回退副本）。若保留原文件，生成器会报告 `no //hyperf:weave targets`。

如果只迁移部分方法，保留其他目标和对应规则，调整匹配范围后重新生成包装。同一公开方法只能保留一套入口。

## 验证和发布

~~~sh
hf generate .
hf check .
hf aop check ./modules/catalog
hf aop explain ./modules/catalog Reader.ReadOne
hf test -race -count=1 ./modules/catalog
hf go run . catalog read 42
hf build .
./dist/app catalog read 42
~~~

`hf aop check` 会列出编译期绑定。`guard` 受 `Require` 保护，两个目标上的 `audit` 都是可选的，因此[严格检查](aop.md#142-hf-aop-check-静态检查与-json-输出)会提示未保护的 `audit`。再看 `explain` 是否依次列出 `100 audit` 与 `10 guard`。开发命令与发布产物都应输出 `item:42`，日志顺序与迁移前一致。运行 `./dist/app catalog read private` 验证拒绝路径，预期输出 `denied` 并以非零状态退出，两层审计日志仍然可见。

将 CI 的测试入口改为 `hf test -race -count=1 ./...`（等价于 `hf go test`）。也可以单独执行原生 `go test -count=1 ./modules/catalog` 检查防漏保护：由于 `guard` 使用了 `aop.Require`，包初始化时会报 `required weaving was not applied`。没有这层保护，原生 Go 会跳过绑定。

需要回退时，恢复旧源码和包装文件，撤销为该目标新增的绑定，运行 `hf generate .` 并重跑原测试。若项目还有其他编译期绑定，继续用 `hf` 运行和发布。

## 从旧版编译期 AOP 升级

先用 `hf version` 和 `go list -f '{{.Dir}}' github.com/hyperf/hf/aop` 核对 CLI 与应用实际加载的运行时。升级全局 CLI 不会更新应用随附的框架源码，也不会改变 `go.mod` 的版本或 `replace`。把框架、工具链和旧声明放在同一轮迁移中。需要回退时一并恢复这三项。

新版 CLI 在应用源码里识别到旧运行时的绑定标记时，会在检查或织入构建阶段提示 `legacy aop.Bind` 等错误，并指出文件和行号。若暂时无法迁移，请使用与旧运行时配套的 CLI。

对使用 `Bind`、`Before`、`Around` 或 `Annotate` 的项目，先保留能观测切面效果的测试。例如原来会去除首尾空格的切面，测试必须用带空格的输入。这样即使应用启动成功，也能看出绑定是否真的执行。

| 旧版写法 | 新版写法 |
| --- | --- |
| `aop.Bind(target, aop.Around(fn, 100))` | `aop.Weave(target, aop.WithAspect(aop.Func(fn)), aop.WithPriority(100))` |
| `aop.BindWithContext(target, ...)` | `aop.Weave(target, ..., aop.WithRequireContext())` |
| `aop.Before(fn)` / `//hyperf:before` / `//hyperf:aspect` | 统一为 `func(ctx context.Context, p aop.Point) error` + `aop.Weave` 或 `//hyperf:annotation` |
| `aop.Annotate[A](hook)` + `.With(v)` / `.WithFunc` / `.WithMetaFunc` | `aop.OnAnnotation[A](aspect)` + `aop.WithAnnotation(v / fn)` |
| `aop.Tag(v)` | `aop.WithAnnotation(v)`（未注册 `OnAnnotation` 即为纯元数据） |
| `v, ok := aop.Arg[T](p, "k")` / `r, ok := aop.Receiver[T](p)` | `v := aop.Arg[T](p, "k")` / `r := aop.Receiver[T](p)`（不再返回 `ok`） |
| `aop.SetArg(p, "k", v)` 返回 `error` | `aop.SetArg(p, "k", v)` 无返回值 |
| `aop.Value[T](p)` / `aop.SetValue(p, v)` | 用 `v, ok := aop.Result[T](p)` 读取首项。`aop.SetValue(p, v)` 仍写首项，已无返回值 |
| `aop.Return(p, v, err)` | 先调用 `aop.SetValue(p, v)`，再 `return err` |
| `aop.SetResult(p, index, value)` | 保持下标在前、值在后，已无返回值 |
| `hf aop gen --kind around` | `hf aop gen --style struct` 或 `--style func` |
| `.hf/aop/<import-path>/bind.go` | 直接在模块任意 Go 源码写 `aop.Weave((*pkg.Type).Method, ...)` 或 `aop.Match("...").In("<import-path>")` |
| 导入 `github.com/hyperf/hf/aop/runtime` | 移除直接导入；应用统一使用 `github.com/hyperf/hf/aop`，单测使用 `github.com/hyperf/hf/aop/aoptest` |

例如，目标返回两个整数和一个 `error`，`aop.SetResult(p, 1, 0)` 仍把第二个整数写为 0。迁移时移除对写入函数返回值的处理，业务错误由 `Process` 返回。

迁移时还要核对以下行为。

- **移除 `.hf/aop/` 目录**　新版已彻底移除 `.hf/aop/<import-path>/bind.go` 外部绑定目录。若项目或工作区根目录仍残留 `.hf/aop/` 下的 `.go` 文件，构建与检查会直接报错提示迁移。将原 `bind.go` 中的规则搬回应用模块任意 Go 源码（直接传目标函数/方法表达式，或用 `aop.Match("...").In("pkg/path")` 匹配第三方未导出类型或私有方法），然后删除 `.hf/aop/`。迁移后，包裹跨包规则的 `aop.Require(...)` 也会在原生 `go test` / `go build` 启动时立即触发防漏保护。
- **传递 Point**　如果升级后出现 `cannot pass Point to woven helper` 或 `cannot defer`，用 `hf aop explain` 核对辅助函数及其转调目标命中的切面。可以将辅助函数排除在批量绑定之外，或在切面内读出所需字段后再传递。缓存加载函数捕获 `Point` 时，也要[核对调用链上的织入](aop.md#132-完整限制清单)。

- **短路返回**　旧版在短路时未写齐业务结果会报 `ErrMissingResult`。新版未写的槽位保持零值，`aop.Result` 返回 `ok == false`。如果切面直接返回 `nil`，调用方可能收到零值和空错误。拒绝请求时应明确返回错误，正常短路时应写入要交付的结果，哪怕结果是 0。
- **批量注解**　精确声明和批量声明命中同一个目标时，精确声明可覆盖同类型的批量注解。`Require` 保证织入，不能用来锁定注解的值。用 `hf aop explain` 核对目标，再通过真实请求验证限流、重试等参数。相同匹配层级的重复声明仍会报错。

旧指令即使在 `//hyperf:` 后带空格或制表符也会报迁移错误。替换后用 `hf aop check --strict` 核对绑定，再用 `hf test` 验证切面实际执行。
