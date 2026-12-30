# 事件与监听器

[开发手册](../README.md) · [依赖注入](di.md) · [异步队列](../services/queue.md)

如果创建一条记录后要先审计、再通知，可以把两个操作分别写成监听器，订阅同一个事件。HF 同步执行监听器，发布者会等待它们结束。通知需要持久化、重试或跨进程处理时，请使用[异步队列](../services/queue.md)，并为有副作用的操作设置幂等键。

## 定义事件

用 `hf new --preset minimal hello example.org/hello` 创建应用。在 `hello/modules/notice/entry.go` 中声明 `Created` 事件，让两个监听器把自己的名称依次写入 `Steps`。

~~~go
package notice

import (
	"context"
	"strings"

	"github.com/hyperf/hf/event"
	"github.com/hyperf/hf/kernel"
)

//hyperf:event
type Created struct {
	Steps []string
}

//hyperf:listen 10
func Notify(_ context.Context, e *Created) error {
	e.Steps = append(e.Steps, "notify")
	return nil
}

//hyperf:listen 50
func Audit(_ context.Context, e *Created) error {
	e.Steps = append(e.Steps, "audit")
	return nil
}

//hyperf:command notice send
func Send(ctx context.Context, _ []string, bus *event.NamedDispatcher) (string, error) {
	e := &Created{}
	if err := kernel.Publish(ctx, bus, e); err != nil {
		return "", err
	}
	return strings.Join(e.Steps, ","), nil
}
~~~

在 `hello/` 目录查看监听器并发布事件。

~~~sh
hf generate .
hf describe listeners
go run . notice send
~~~

`notice send` 输出 `audit,notify`。虽然 `Notify` 写在前面，`Audit` 的优先级更高（50 大于 10），因此先执行。优先级相同时按注册顺序执行。可用 `hf describe listeners` 核对顺序。

监听器收到同一个事件指针，后执行的监听器能读到前面写入的内容。需要额外依赖时，在事件参数后声明即可。要生成一组事件和监听器，可用 [`hf make listener note`](../quick-start/generators.md)。

## 选择首次发布的时机

应用先构造共享服务、绑定监听器，再分发 Boot 事件并依次执行生命周期的 Start 回调。需要在启动时发出业务事件，可以在 Boot 监听器里发布，或者在所依赖的服务启动后用 Start 回调发布。构造函数可接收并保存总线。

在共享构造函数或绑定回调中调用应用总线的 `Dispatch` 或 `kernel.Publish`，会收到包含事件名的错误。此时没有监听器执行，也不会缓存空队列。将错误返回给构建方会使启动失败。框架不会在启动后重发这次事件。升级时请把提前发布的调用移到上述时机，并继续处理返回的错误。

独立使用 `event.NewNamed` 时，每个具体事件名首次分发后仍会缓存监听器。请在首次发布前完成注册。如果向 `kernel.BuildContext` 传入已经用过的总线，绑定的具体名或别名匹配到已冻结队列时，启动会报错。建议每个应用实例使用新的总线。

## 按需构造事件

独立使用 `event.Dispatcher` 或 `event.NamedDispatcher` 时，可以调用 `DispatchLazy(ctx, name, build)` 延迟准备开销较大的事件内容。传入非空事件名和 `func() any` 构造函数。总线先确定本次分发的监听器，如果没有监听器就不会执行构造函数。有监听器时同步构造一次，同一次分发的监听器共享这个值。不要在构造函数里执行必须发生的业务写入。

即使没有构造事件，第一次分发仍会固定该具体事件名的监听器列表。应用启动期间的发布限制也适用。参看[响应写出时的观察范围](../web/response.md#响应已开始写出)。

## 失败与中止

`kernel.Publish` 接受指向具名结构体的非空指针。传入结构体值、空指针或匿名结构体都会返回错误。监听器执行可取消的 I/O 时，应使用收到的 `ctx`。

| `Audit` 的执行结果 | `Notify` 会执行吗 | 发布者收到的结果 |
| --- | --- | --- |
| 返回 `nil`，事件继续传播 | 会 | 取决于 `Notify` 的返回值 |
| 返回错误 | 不会 | `Audit` 返回的错误 |
| 返回 `nil`，事件的 `IsPropagationStopped()` 返回 `true` | 不会 | `nil`，传播正常中止 |

第三种情况需要事件实现 `IsPropagationStopped() bool`。框架在每个监听器成功返回后检查一次。无论因何停止，之前写入的文件或发出的请求都不会自动撤销。

## 在测试中统计事件

在测试文件中导入 `github.com/hyperf/hf/hftest/fake`。事件名称由完整包导入路径和类型名组成，上例为 `example.org/hello/modules/notice.Created`。

用 `seen, err := fake.NewEvents(name)` 创建独立的具名事件总线。至少需要一个名称，空名和重复名都会返回错误。检查错误后，将 `seen.Bus()` 交给待测代码。

`seen.Count(name)` 返回次数和是否登记。已登记但未触发返回 `(0, true)`，未登记返回 `(0, false)`。计数监听器优先级为 0，只记录实际到达的事件。高优先级监听器先停止传播或返回错误时，计数不会增加。

首次分发前完成注册。独立总线只能看到交给它的事件。验证生成应用时，在隔离项目中用声明式监听器记录实际调用，保留应用内置总线。参见[出站请求与通知示例](../quick-start/testing.md#验证出站请求和通知)。
