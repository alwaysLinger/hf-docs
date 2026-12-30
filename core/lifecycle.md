# 应用生命周期

[开发手册](../README.md) · [配置](config.md) · [依赖注入](di.md) · [调用上下文](context.md)

预热索引、初始化客户端或启动后台服务时，用 `*kernel.Lifecycle` 注册启动和停止钩子。所有启动钩子都成功后，应用才会处理命令和 HTTP 请求。只在一次请求或任务中使用的对象，交给[调用作用域](context.md)管理。

## 注册启动和停止钩子

搜索服务需要一份只读索引。用 `hf new --preset minimal demo example.org/demo` 创建应用，在 `demo/modules/search/entry.go` 中注册钩子，让应用启动时建立索引，关闭时清空索引。

~~~go
package search

import (
	"context"
	"errors"
	"log/slog"

	"github.com/hyperf/hf/kernel"
)

type Index struct{ titles map[string]string }

func NewIndex() *Index { return &Index{} }

//hyperf:boot
func Register(lc *kernel.Lifecycle, idx *Index) error {
	return lc.Append(kernel.Hook{
		Name: "search.index",
		Start: func(ctx context.Context) error {
			if err := ctx.Err(); err != nil {
				return err
			}
			idx.titles = map[string]string{"42": "Go services"}
			slog.Info("search index ready")
			return nil
		},
		Stop: func(ctx context.Context) error {
			idx.titles = nil
			slog.Info("search index released")
			return ctx.Err()
		},
	})
}

//hyperf:command search title
func Title(_ context.Context, args []string, idx *Index) (string, error) {
	if len(args) != 1 {
		return "", errors.New("expected one ID")
	}
	title, ok := idx.titles[args[0]]
	if !ok {
		return "", errors.New("unknown ID")
	}
	return title, nil
}
~~~

在应用根目录 `demo/` 运行。

~~~sh
hf generate .
hf check .
go run . search title 42
go run . search title missing
~~~

运行 `search title 42` 得到 `Go services`，运行 `search title missing` 得到错误 `unknown ID` 和非零退出码。两次都能看到索引就绪和释放日志。示例只在启动和关闭时修改映射，命令执行期间可并发读取。

每个钩子的 `Name` 必须在应用内唯一且非空，`Start` 和 `Stop` 至少提供一个。构造函数及 `//hyperf:boot` 监听器都能调用 `Append`。务必返回注册错误。第一个启动钩子执行前列表会冻结，此后追加会失败。

## 了解启动顺序

1. 应用汇总配置并检查运行参数。内核创建 DI 容器，构造共享依赖。需要长期持有的资源可以在[资源工厂](di.md)里登记释放函数。
2. 绑定路由、命令和监听器，派发 `kernel.Boot`。启动监听器可以登记生命周期钩子。随后内核重新检查运行参数并完成路由装配。
3. 按注册顺序同步执行 `Start`。全部成功后，应用才能通过 `app.Call`、`app.HTTP` 或运行入口接收工作。
4. 关闭时先停止接收新工作，等待已进入的调用结束，再逆序执行 `Stop`，最后逆序释放 DI 资源。

`Start` 收到的上下文仅在启动期间有效。若使用 `kernel.BuildContext`，应用成功构建后取消其父上下文不会停止应用。使用带路径或可返回错误的[配置提供器](config.md)时，生成的 `wired.BuildContext(ctx)` 也会把启动上下文传给支持此参数的提供器。

后台任务应使用自己持有的取消函数，在 `Stop` 中通知退出并等待完成。同步构造函数和启动钩子需要主动处理超时。框架无法强制中断一个阻塞且忽略取消的函数。

## 启动失败时回滚

假设依次注册了连接、索引和后台任务三个钩子。如果索引启动到一半失败，回滚顺序如下。

~~~text
启动连接 → 启动索引失败 → 停止索引 → 停止连接 → 释放容器资源
~~~

钩子在进入 `Start` 前就已纳入回滚，因此索引的 `Stop` 要能处理初始化尚未完成的状态。后台任务尚未启动，框架会跳过它。每个资源只交给一处管理，避免钩子和 DI 工厂重复释放。

构建失败时不返回应用。启动错误和清理错误会合并，可用 `errors.Is` 分别检查。`Stop` 触发 panic 时会记录为错误，后续清理继续执行。启动钩子发生 panic 时，框架先回滚再重新抛出。启动中收到关闭请求时，框架会取消启动上下文，并等待正在执行的钩子返回。

## 选择运行入口

新应用的 `main.go` 在装配前开始监听中断信号和 `SIGTERM`。它把同一个可取消的上下文传给 `wired.BuildContext(ctx)` 和 `kernel.RunContext(ctx, app, os.Args[1:], os.Stdout)`。同一实例只能有一个运行入口。

直接运行编译好的应用时，第一次信号通知当前阶段取消。配置加载或 Start 期间取消，入口等候启动回滚，构建失败时以 1 退出。已就绪的 HTTP 服务走[正常停机流程](#关闭时间预算)，成功时退出码为 0。连接上的[读写时限](config.md#设置受管-http-时限)与停机宽限期分别生效。

若收到取消信号 10 秒后构建仍未返回，默认入口以 124 强制退出。此上限只约束启动取消后的等待。第二次信号会直接终止进程，Unix 下第二次 SIGTERM 对应 143，第二次 SIGINT 对应 130。强制退出可能中断清理。通过 `hf run`、`hf serve` 或进程管理器启动时，还要核对外层的信号转发和等待时限。

只使用 `app.Call(ctx, name, args...)` 或自行挂载 `app.HTTP` 时，应用由宿主负责关闭。调用结束后再执行 `app.Close()` 并处理返回错误。自建 HTTP 服务还应自行管理监听器、连接和超时。

## 迁移已有入口

如果现有 `main.go` 先调用 `wired.Build()` 再进入 `kernel.Run`，构建期间收到终止信号时可能来不及释放资源。`hf generate .` 会保留用户入口。升级 CLI 和运行时后，在临时目录运行 `hf new --preset minimal sample example.org/sample`。对照 `sample/main.go`，将信号处理和启动顺序合入已有入口，保留项目自己的模块路径、参数和初始化逻辑。

重新运行 `hf generate .`、`hf check .` 和 `hf build .`。在测试环境分别等到 Start 进入和 `/readyz` 正常后，对应用进程发送 SIGTERM。核对已经取得的资源只按逆序释放一次。自定义配置提供器与启动钩子应响应上下文取消，避免把正常清理拖到强制退出。

## 摘流和关闭

| 需求 | 调用 | 行为 |
| --- | --- | --- |
| 滚动部署，等待上游移除实例 | `app.BeginDrain()` | 新业务 HTTP 请求返回 503，保留显式注册的存活探针和命令。摘流完成后再取消运行上下文 |
| 在命令、路由或生命周期回调中请求关闭 | `app.RequestShutdown()` | 停止接纳新工作，包括探针，发出取消信号，异步清理 |
| 外部管理程序限制等待时间 | `app.Shutdown(ctx)` | 发起关闭并等待。若期限先到，返回 `ctx.Err()`，实际清理继续 |
| 等待全部清理结束 | `app.Close()` | 发起关闭并等待最终结果，并发和重复调用共享同一次清理 |

在同步回调中需要停止应用时，调用 `RequestShutdown` 并尽快返回。`Close` 和 `Shutdown` 要等待这些回调退出，在回调内部调用会等待自身。

`RequestShutdown` 会通知运行入口、启动过程和命令取消。在途 HTTP 请求继续使用各自的请求上下文，有机会正常完成响应。`BeginDrain` 仅改变 HTTP 接入状态，`app.Draining()` 可以查询该状态。摘流和关闭都不可逆，恢复服务需要新建实例。

## 关闭时间预算

启用 `hf_deployment` 时，`drain_delay` 必须非负，且 `drain_delay + 2 × shutdown.grace < termination_grace`。这里计算了两次宽限期。受管 HTTP 服务先用一段时间等待请求结束，随后所有 `Stop` 钩子共用另一段等长的时间。最后才轮到容器释放资源。

例如，摘流等待 2 秒，`shutdown.grace` 为 10 秒，两段宽限期加起来是 20 秒。若 `termination_grace` 为 30 秒，按预算还剩 8 秒供资源清理和进程退出使用。恰好设成 22 秒则无法通过校验。

`Shutdown` 的等待期限只约束当前调用方。超时后可再次调用 `Close` 取得最终结果。框架会等待通过受管入口进入的调用，不会追踪业务代码直接启动的 goroutine。进程内仍有工作使用共享资源时，应先通知这些使用者退出并等待完成。

HTTP 宽限期结束后，受管服务会关闭仍在处理请求的连接并取消请求上下文。服务仍要等同步处理器退出、请求资源释放后才执行停止钩子。

如果处理器返回 `context.Canceled`，严格 HTTP 入口会尝试写出 408，但此时连接可能已经关闭。即使客户端没有收到响应，业务也可能已经执行。重试写请求前，先按业务键查询结果。
