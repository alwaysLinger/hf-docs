# 调用上下文与并行任务

[开发手册](../README.md) · [依赖注入](di.md) · [生命周期](lifecycle.md)

要让下游操作随请求一起取消，沿调用链传递同一个上下文。HTTP 处理器使用 `r.Context()`，命令、RPC 和任务使用框架传入的 `ctx`。中途换成 `context.Background()` 会丢失取消信号、调用元数据和本次调用的依赖。

## 在调用中存取数据

租户标记等临时值可以放进 `contextx`，供同一次调用里的多个函数读取。需要按调用创建、复用或释放的服务，交给 `di.Scoped[T]` 管理。

| 用法 | 行为 |
| --- | --- |
| `contextx.Set(ctx, key, value)` | 写入当前数据区。没有数据区时返回 `contextx.ErrNoScope` |
| `contextx.Get(ctx, key, fallback)` | 键缺失、值为 `nil` 或没有数据区时返回默认值 |
| `contextx.Has(ctx, key)` | 检查非空值。`false`、`0` 和空字符串均视为存在，带类型的空指针视为不存在 |
| `contextx.Destroy(ctx, key)` | 删除单个键，键不存在时无操作 |
| `contextx.GetOrSet(ctx, key, create)` | 返回已有值，缺失时尝试保存回调生成的非空值 |

`GetOrSet` 的回调在锁外执行。多个调用同时遇到缺失键时，回调可能执行多次，最先成功写入的非空值会供其他调用者复用。回调应当轻量且可以重复执行。若需要只打开一次连接并登记清理函数，应选择作用域工厂。

## 在并行任务中隔离实例

报表命令并行处理订单和库存。两个任务共用租户标记，各自使用独立的缓冲区。用 `hf new --preset minimal demo example.org/demo` 创建应用，在 `demo/modules/report/entry.go` 中写入以下代码。

~~~go
package report

import (
	"bytes"
	"context"
	"strings"

	"github.com/hyperf/hf/contextx"
	"github.com/hyperf/hf/di"
	"github.com/hyperf/hf/invocation"
)

//hyperf:provide scoped
func NewBuffer(ctx context.Context) (*bytes.Buffer, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return new(bytes.Buffer), nil
}

//hyperf:command report build
func Build(ctx context.Context, _ []string, buffers *di.Scoped[*bytes.Buffer]) (string, error) {
	if err := contextx.Set(ctx, "tenant", "demo"); err != nil {
		return "", err
	}
	task := func(name string) func(context.Context) (string, error) {
		return func(child context.Context) (string, error) {
			b, err := buffers.Get(child)
			if err != nil {
				return "", err
			}
			label, err := contextx.GetOrSet(child, "label", func() any {
				return contextx.Get(child, "tenant", "guest").(string) + "/" + name
			})
			if err != nil {
				return "", err
			}
			b.WriteString(label.(string))
			return b.String(), child.Err()
		}
	}
	rows, err := invocation.Parallel(ctx, 2, []string{"tenant"}, task("orders"), task("stock"))
	if err != nil {
		return "", err
	}
	return strings.Join(rows, ", "), nil
}
~~~

在应用根目录 `demo/` 执行。

~~~sh
hf generate .
hf check .
go run . report build
~~~

即使库存任务先完成，输出仍是 `demo/orders, demo/stock`。将 `[]string{"tenant"}` 改为 `nil` 再运行，输出变为 `guest/orders, guest/stock`。

`invocation.Parallel` 的第二个参数限制并行数，必须为正。第三个参数决定从父调用复制哪些 `contextx` 键。提交时取一次浅拷贝，每个任务再从这份快照创建自己的数据区和 DI 作用域。因此，两个任务都能写入 `label`，各自的值互不覆盖，也不会影响父调用。

普通 Go 上下文值、调用元数据、截止时间和取消信号仍从父调用传递。任务应返回作用域关闭后仍可使用的数据。这里返回字符串，避免把即将释放的资源或指向可变缓冲区的切片交给调用方。

## 共享还是复制

| 操作 | `contextx` 数据 | DI 作用域 |
| --- | --- | --- |
| 直接传递 `ctx` 或使用 `context.WithTimeout` | 共享 | 共享 |
| `contextx.New(parent)` | 空 | 继承 |
| `contextx.Fork(parent, "tenant")` | 只复制指定键，不传键时为空 | 继承 |
| `contextx.Copy(dst, src, keys...)` | 用选定键替换目标数据区，不传键时复制全部 | 保持目标原有作用域 |
| `di.WithScope(parent)` | 继承 | 新建，调用方负责关闭 |
| `invocation.Run` 或 `invocation.Begin` | 空 | 新建 |
| `invocation.Parallel` | 每个任务一份选定键的快照 | 每个任务独立创建和关闭 |

留意没有传键时的区别。`Fork` 和 `Parallel` 默认不复制任何键，`Copy` 默认复制全部。`Copy` 会替换目标原有的全部键。若源没有数据区，目标保持原样。

这三种操作都只做浅拷贝。数据区本身支持并发读写，但指针、映射和切片仍可能引用相同的数据。多个任务要修改这些数据时，需要自行同步。

## 调用边界

`info, ok := invocation.Current(ctx)` 可以读取当前调用的 `Kind` 和 `Name`。名称只标识入口，不能据此判断权限。HTTP 使用请求方法，命令使用命令名，RPC 使用已注册的方法名，队列使用消息名。

每个 HTTP 请求、命令和有效的 RPC 方法调用都有独立的作用域。HTTP 的接收、处理和结束事件共享该请求的作用域。通过 HTTP 进入 RPC 方法时，方法会拥有独立作用域。队列任务每次执行都创建新的作用域，包括重试。`contextx` 数据和 DI 实例不会通过队列自动传往其他进程。

在已有处理函数里复用依赖时，传递当前上下文即可。在自定义消费者中，可为每条消息使用 `invocation.Run(parent, invocation.Job, name, handle)`，其中 `handle` 接收子上下文并返回结果与错误。需要按协议单独处理关闭结果时，可以用 `invocation.Begin` 取得上下文和作用域，等所有使用者退出后调用 `scope.Close()`。

## 取消与清理

任一任务失败或清理出错，`invocation.Parallel` 就会发出取消信号。已启动的任务要检查 `ctx.Err()`，阻塞操作也应支持取消。等所有已启动任务和清理工作结束后，框架才返回。失败时结果为 `nil`，任务错误会标注下标并合并返回。

两个调用入口对 panic 的处理不同。

| 入口 | 业务函数发生 panic | 其他错误如何返回 |
| --- | --- | --- |
| `invocation.Parallel` | 转为任务错误，触发取消 | 任务错误和清理错误一起返回 |
| `invocation.Run` | 先清理，再重新抛出 | 合并业务和清理错误，可用 `errors.Is` 分别判断 |

HTTP 清理失败时，响应可能已经发出，框架会记录告警。命令则会把清理错误返回给调用方。

同一作用域内，`di.Scoped[T].Get(ctx)` 按工厂实例缓存首次结果，包括构造失败。构造函数收到首次调用的上下文，其他等待者取消时只会中断自己的等待。构造另一个作用域服务时，应继续传递工厂收到的 `ctx`。发生循环等待时会返回 `di.ErrScopeCycle`。

关闭作用域时，框架先取消上下文，再等待构造完成，最后按获取的逆序释放资源。重复关闭也只会清理一次。手动创建的作用域仍需调用 `Close`。仅取消上下文不会关闭作用域，也不会等待应用自行启动的 goroutine。

取服务时收到 `di.ErrNoScope`，说明上下文缺少作用域。`di.ErrScopeClosed` 表示作用域已经关闭。即使 `invocation.Current` 还能读到调用元数据，也要检查上下文状态和服务获取结果。
