# 切面包装与代码生成（`aspect` / `weave`）

[开发手册](../README.md) · [编译期 AOP](aop.md) · [迁移到编译期 AOP](aop-migration.md) · [Go API 参考](../api/go/aop.md#aspect)

使用 `github.com/hyperf/hf/aspect` 和 `//hyperf:weave` 为私有实现生成带切面的公开包装方法，提交生成的 `zz_hyperf_weave.gen.go` 后可继续使用纯原生 `go test` / `go build`。

如需直接增强已有函数、方法、泛型或第三方依赖而无需拆分私有实现，请改用[编译期 AOP（`aop`）](aop.md)。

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

## 检查包装文件

运行 `hf aop check` 或 `hf aop check --json ./modules/catalog` 可核对 `zz_hyperf_weave.gen.go` 的状态：

- `current`：包装文件与源码中的 `//hyperf:weave` 声明一致。
- `missing` 或 `stale`：缺失或过期，运行 `hf generate .` 重新生成。
- `orphan`：已删除全部 `//hyperf:weave` 目标但旧包装文件仍在，按[迁移指南](aop-migration.md#更换目标和切面)核对后移除。

自建检查工具依赖完整 HF 模块时，也可导入 `github.com/hyperf/hf/weaving` 调用 `weaving.Inspect(dir, files)`。

## 升级后重新生成包装文件

如果 `hf weave` 或 `hf generate` 提示 `refusing to overwrite unrecognized file`，先停止生成。旧版工具写入的文件头可能与当前版本不同。不要手改文件头来绕过检查。

在应用副本中核对文件头、版本记录和本地差异。确认文件只包含工具生成的包装方法，且包里仍有 `//hyperf:weave` 目标后，再按下面的步骤操作。若有手写代码或来源不明，保留原文件，先查明原因。已经移除全部目标时按[迁移指南](aop-migration.md#更换目标和切面)处理。

下面以 `modules/catalog` 为例。在应用根目录运行，确保父目录可信、可写，期间没有其他进程修改这个包。备份目录会建在应用之外。多个包受影响时，逐包替换 `pkg` 并执行这一段。

~~~sh
(
  set -eu
  pkg=./modules/catalog
  file="$pkg/zz_hyperf_weave.gen.go"
  test -f "$file"
  test ! -L "$file"
  backup=$(mktemp -d ../hf-weave.XXXXXXXX)
  printf '备份目录 %s\n' "$backup"
  mv "$file" "$backup/"
  hf weave "$pkg"
)
~~~

确认各包都已生成新包装，逐一与备份比较，核对方法、切面顺序和导入路径。任一步失败时停止，保留备份。修正问题后，在应用根目录重新生成整套装配并检查。

~~~sh
hf generate .
hf check .
hf aop check ./modules/catalog
hf test -count=1 ./...
~~~

将检查命令中的路径换成自己的包。每个包装文件都应显示 `current`，应用测试应通过。需要回退时，恢复原工具和应用副本，包括原包装文件、依赖和装配清单。
