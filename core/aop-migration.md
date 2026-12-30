# 从 weave 迁移到编译期 AOP

[开发手册](../README.md) · [原有 Reader 示例](aop.md) · [编译期 AOP 手册](aop-examples.md)

本例将 [`Reader` 的生成式包装](aop.md#为一组方法添加审计)改为编译期织入。调用方仍使用 `Reader.ReadThrough`、`Reader.ReadOne` 和 `catalog read`。

迁移前先检查两点。编译期 AOP 的每一层只能调用一次下游。依赖多次调用 `next` 的重试逻辑应保留原方案。本地、CI 和发布环境还要能运行相同版本的 `hf`，因为迁移后必须通过它执行测试和构建。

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
| 审计 | 用 `p.Meta().Method` 获取方法名。用两个精确模式限定审计范围，以后新增的读取方法需显式加入 |
| 守卫 | 按参数名绑定 `key`，返回错误即可阻断调用。守卫优先级为 10，外层审计为 100，因此拒绝访问也会记录日志 |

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

func guard(key string) error {
	if key == "private" {
		return errors.New("denied")
	}
	return nil
}

var _ = aop.Bind(aop.Match("Reader.ReadOne", "Reader.ReadThrough"), aop.Around(audit, 100))
var _ = aop.Require(aop.Bind((*Reader).ReadOne, aop.Before(guard, 10)))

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

如果原切面依赖实例状态，可在 `Point` 切面中通过 `aop.Receiver[*Reader](p)` 读取接收者，并检查第二个返回值。

本例迁移了包内全部 `weave` 目标。此时运行 `hf aop check ./modules/catalog` 会报告 `orphan`，因为旧的 `modules/catalog/zz_hyperf_weave.gen.go` 还在。先核对文件头和版本差异，确认它只含旧包装后再移出项目，保留一份可回退的副本。若保留原文件，生成器会报告 `no //hyperf:weave targets`。

如果只迁移部分方法，保留其他目标和对应规则，调整匹配范围后重新生成包装。同一公开方法只能保留一套入口。

## 验证和发布

~~~sh
hf generate .
hf check .
hf aop check ./modules/catalog
hf aop explain ./modules/catalog Reader.ReadOne
hf go test -race -count=1 ./modules/catalog
hf go run . catalog read 42
hf build .
./dist/app catalog read 42
~~~

`hf aop check` 应列出编译期绑定。`guard` 受 `Require` 保护，两个目标上的 `audit` 都是可选的，因此[严格检查](aop.md#检查切面与包装文件)会失败。再看 `explain` 是否依次列出 `audit` 和 `guard`。开发命令与发布产物都应输出 `item:42`，日志顺序与迁移前一致。再运行 `./dist/app catalog read private` 验证拒绝路径。命令应输出 `denied` 并以非零状态退出，两层审计日志仍然可见。

将 CI 的测试入口改为 `hf go test ./...`。也可以单独执行 `go test -count=1 ./modules/catalog` 检查防漏保护。由于守卫的绑定使用了 `aop.Require`，预期会在包初始化时看到 `required binding was not woven`。没有这层保护，原生 Go 会跳过绑定。

需要回退时，恢复旧源码和包装文件，撤销为该目标新增的绑定，运行 `hf generate .` 并重跑原测试。若项目还有其他编译期绑定，继续用 `hf` 运行和发布。
