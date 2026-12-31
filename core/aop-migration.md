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

如果项目原本使用旧版编译期 `aop`（`Bind`/`Before`/`Around`/`Annotate`），按以下对照表一次性迁移：

| 旧版写法 | 新版写法 |
| --- | --- |
| `aop.Bind(target, aop.Around(fn, 100))` | `aop.Weave(target, aop.WithAspect(aop.Func(fn)), aop.WithPriority(100))` |
| `aop.BindWithContext(target, ...)` | `aop.Weave(target, ..., aop.WithRequireContext())` |
| `aop.Before(fn)` / `//hyperf:before` / `//hyperf:aspect` | 统一为 `func(ctx context.Context, p aop.Point) error` + `aop.Weave` 或 `//hyperf:annotation` |
| `aop.Annotate[A](hook)` + `.With(v)` / `.WithFunc` / `.WithMetaFunc` | `aop.OnAnnotation[A](aspect)` + `aop.WithAnnotation(v / fn)` |
| `aop.Tag(v)` | `aop.WithAnnotation(v)`（未注册 `OnAnnotation` 即为纯元数据） |
| `v, ok := aop.Arg[T](p, "k")` / `r, ok := aop.Receiver[T](p)` | `v := aop.Arg[T](p, "k")` / `r := aop.Receiver[T](p)`（不再返回 `ok`） |
| `aop.SetArg(p, "k", v)` 返回 `error` | `aop.SetArg(p, "k", v)` 无返回值 |
| `aop.Value[T](p)` / `aop.SetValue(p, v)` | `aop.Result[T](p)` / `aop.SetResult(p, v)`（省略下标默认第 0 项） |
| `aop.Return(p, v, err)` | `aop.SetResult(p, v); return err` |
| **`aop.SetResult(p, index, value)`（高危！）** | **`aop.SetResult(p, value, index...)`（值在前、下标在后！）** |
| `hf aop gen --kind around` | `hf aop gen --style struct` 或 `--style func` |

> **升级特别警示**：旧版 `aop.SetResult(p, 1, 0)`（写第 1 项为 `0`）在新版中与 `aop.SetResult(p, value, index)` **参数顺序相反**。当目标有两个 `int` 业务返回值时，未翻转顺序的旧调用仍能通过 Go 编译，但会把第 0 项写成 `1`。升级时请全局检索 `aop.SetResult(` 逐处核对。
