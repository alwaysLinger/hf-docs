# Sentry 独立组件

[开发手册](../README.md) · [日志、指标与追踪](observability.md) · [消息队列](queue.md)

完整框架模块提供 `github.com/hyperf/hf/src/sentry`。组件通过 HTTP 发送 Sentry Envelope，无全局初始化，也不自动读取环境变量。创建应用时用 `hf new --with sentry demo` 选入该包。配置启用后骨架自行装配 HTTP 中间件，详见[内置组件](../core/components.md)。若无需接入，省略这个包和回调即可使用日志、Prometheus 与 OpenTelemetry。

## 手动注册 Provider

在应用构造时把 `sentry.Provider` 放进 `kernel.Build` 的服务列表。下例中的 dsn 是从应用密钥配置取得的项目公开 DSN，已有的全局中间件按原顺序传给 Provider。只注册一次全局中间件绑定。应用启动失败时容器会回收客户端，正常退出调用 `app.Close()`，发送器最多等待三秒。

~~~go
opts := sentry.Options{
    DSN: dsn, Environment: "production", Release: "orders@1.2.0",
    Logs: true, Metrics: true,
}
services := []di.Provider{sentry.Provider(opts)}
app, err := kernel.Build(cfg, bus, services, bindRoutes)
if err != nil {
    return err
}
defer app.Close()
~~~

该方式适用于由应用控制服务注册的启动入口。全局中间件在路由处理前读取请求标识和 W3C Traceparent，非法或重复的关联头会被忽略。已装配 HTTP 追踪或异常上报时，选择下面的手动方式复用现有边界，以免重复上报。无需接入时省略 Provider。

在绑定函数中通过 `di.Get[*sentry.Integration](a.Container)` 取得组件。子操作使用其 Recorder，队列通过 `i.Recorder.JobHandler(i.Signals.GuardJob(handle))` 接入。可配置 `opts.Tracer = otel.NewTracer(provider)` 复用已有 OpenTelemetry provider。设置 `opts.Logger` 可同时写入应用的本地 slog 日志。应用负责关闭借用的资源。

## HTTP 事务

在 Sentry 的 Backend 中按路由查看请求时，使用内建的 `Integration.Middleware`。例如注册 `GET /items/{id}` 后，已采样的 `GET /items/42?view=full` 生成以下事务字段。

| 字段 | 值 |
| --- | --- |
| `transaction` | `/items/{id}` |
| `contexts.trace.op` | `http.server` |
| `request.method` | `GET` |
| `transaction_info.source` | `route` |

不同 ID 共用一个模板。HEAD 借用 GET 路由时仍上报 HEAD。HTTP 事务保留链路标识，省略请求编号标签，`request` 只含方法。中间件不会从 URL、参数值、查询串、请求头或正文拼接事务名。路由模板中的固定文字会被发送，请勿把凭据等敏感信息写进模板，也不要用实际路径覆盖请求的 `Pattern`。

仅使用以斜杠开头、最多 200 字节的 ASCII 模板，允许字母、数字和 `._~:/{}-`。方法以字母开头，最多 32 字节，允许字母、数字、下划线和连字符。未匹配路由、方法不匹配或格式超出范围时，事务名和操作类型均为 `http.server`，省略方法和模板来源。未采样时不发送事务，仍可记录异常。

## 手动初始化

从应用配置读取项目的公开 DSN，使用 HTTPS。自托管服务可带路径前缀。仅允许数字回环地址使用 HTTP。不要使用含密钥密码的旧式 DSN。以下代码放在应用启动函数中，log 为应用的 slog 日志实例，provider 为已配置好的 OpenTelemetry TracerProvider。

~~~go
client, err := sentry.New(dsn, "production", "orders@1.2.0", 256)
if err != nil {
    return err
}
signals := telemetry.NewReportingSignals(log, client.Capture)
rec := otel.NewRecorder(provider, signals.Observe, client.Observe)
~~~

不使用 OpenTelemetry 时可调用 `telemetry.NewRecorder(signals.Observe, client.Observe)`。所有业务请求和任务结束后，用独立超时上下文调用 `client.Shutdown(ctx)`，等待缓冲中的事件发送完毕。应用仍负责关闭 OpenTelemetry provider。

## 接入方式

| 能力 | 应用接法 |
| --- | --- |
| HTTP 异常 | 在已建立请求跨度的上下文中使用 `web.ReportFailures(signals)`，保留原异常处理链 |
| 队列异常 | 用 `rec.JobHandler(signals.GuardJob(handle))` 处理携带追踪信息的任务 |
| 性能事务 | 在活动跨度内调用 `client.Transaction(ctx, "orders.create", run)`，将回调收到的上下文传给子操作 |
| 操作轨迹 | 将 `client.Observe` 注册到录制器。事务内先完成的子操作会形成 Breadcrumbs。需要轨迹时将 Guard 放在 Transaction 内部 |
| 定时任务 | 在 Sentry 预建监控项，使用 `client.Monitor(ctx, "nightly-report", run)` 发送开始和结束签到。错误返回或 panic 标记为失败 |

例如在已有 HTTP 或消费跨度中记录一次订单操作。将作用域内的上下文传给业务函数，确保其子跨度与异常关联在一起。

~~~go
return client.Transaction(ctx, "orders.create", func(work context.Context) error {
    return signals.Guard(work, "consumer", func() error {
        return createOrder(work)
    })
})
~~~

仅为已采样的根跨度发送事务，最多附带 128 个已完成子跨度。未采样请求仍能报告异常并关联最近 32 条操作轨迹。没有有效活动跨度时 Transaction 直接执行业务。通用 `Transaction` 的操作类型是 `operation`，事务名使用固定的字母数字和 `_.:-` 组合，最长 128 字节。监控标识允许字母数字、下划线及连字符，最长 50 字节。名称不合法会跳过相应上报，业务照常执行。

## 可选的异常诊断

默认的异常值是分类名，例如 `error` 或 `timeout`。若应用能将已知错误安全地映射为固定摘要，在启动时从容器取出 `*sentry.Integration`，对已启用的客户端设置诊断策略。下面的 `ErrDeclined` 是应用定义的错误，包路径需替换为自己的模块路径。

~~~go
if i.Client != nil {
    i.Client.SetDiagnostics(sentry.Diagnostics{
        InAppPrefixes: []string{"example.org/orders"},
        Summary: func(err error) string {
            if errors.Is(err, ErrDeclined) {
                return "订单被拒绝"
            }
            return ""
        },
    })
}
~~~

`Summary` 在返回错误的调用线程中同步执行，需要支持并发。请只返回经过审查的固定摘要，切勿直接返回 `err.Error()`、请求或 SQL。组件只校验格式，无法识别摘要里的敏感信息。超过 256 字节、无效 UTF-8、空白、控制字符、换行或回调 panic 时保留分类名。`kind` 标签和分组指纹不使用自定义摘要。panic 保留故障现场，不将 panic 值传给回调。

在需要保留来源的业务位置包装错误，例如在 HTTP 处理器内执行以下语句。

~~~go
return web.Response{}, sentry.WithStack(ErrDeclined)
~~~

`WithStack` 保存调用处最多 32 个返回地址，支持 `errors.Is`、`errors.As` 及外层 `%w` 包装，传入 nil 仍返回 nil。只有已保存的栈才能定位到这个业务位置。普通返回错误保留捕获边界的栈。应用帧按函数所属包的完整导入路径或其子包标记 `in_app`。未配置前缀时省略标记。再次调用 `SetDiagnostics` 替换当前客户端设置。

内建集成已连接诊断回调。手动装配时，用 `telemetry.NewErrorReportingSignals(log, client.CaptureError)` 获取返回错误和来源栈。原有的 `telemetry.NewReportingSignals(log, client.Capture)` 只提供脱敏后的故障信息，无法访问原始错误。

## 数据与故障边界

默认异常只使用分类、Go 类型名、文件名、函数名、行号及合法的请求和链路标识。不会复制原始错误文本、panic 值、请求体、业务负载或 SQL。请求编号、环境、版本、事务名及监控标识请使用无敏感信息的固定值或不透明编号。

环境与版本用于标记事件，不会创建发布记录。组件不采集会话回放。

## 发送队列与过载

`New` 的队列容量范围为 1 至 4096，`NewIntegration` 和 `Provider` 省略容量时使用 256。总上限为队列容量加一个原有的发送位置。正在编码、排队和发送的事件共用这个上限。事务、日志、指标和签到最多占用其中的队列容量，最后一个位置留给异常。例如容量为 1 时，单笔事务在途期间还可接纳一条异常，第二笔普通上报会被丢弃。异常也可能因容量耗尽、限流或网络故障丢失。

事务结束时，客户端在构造上报对象、生成事件 ID 和编码 JSON 前尝试占用位置。没有位置时立即放弃该条上报，业务请求不会等待队列腾空。已记录的子跨度仍有采集成本。持续过载时应根据接收端吞吐控制事务采样。增大容量只能缓冲短时突发。

每个事务独立编码为一份信封，使用各自的事件 ID 和 HTTP 响应。客户端复用已验证的地址及固定请求头，事务仅序列化允许的字段。

默认单路按入队顺序发送。需要并发投递时，在创建客户端后、首次上报前设置发送并发数。下例中的 client 来自 `sentry.New` 或已启用的 `i.Client`。

~~~go
if err := client.SetSendConcurrency(4); err != nil {
    return err
}
~~~

允许 1 至 32 路。实际发送器数取配置值和总位置数中的较小值，连接池可为每个发送器保留一条空闲连接。首次接纳事件或开始关闭后不能修改。并发发送可能改变到达顺序，监控签到仍按入队顺序串行发送。每个请求超时三秒，拒绝重定向，不自动重试。所有发送器共享限流截止时间，较短的新限制不会缩短已生效的等待时间。已发出的请求可以完成，限流期间其余事件会被丢弃。关闭时等候已占位的事件排空，超时后取消在途请求并丢弃余下事件。

全采样服务可先从 4 路开始，用相同请求速率比较每秒确认数、队满丢弃数、业务 p99 和 CPU。若仍频繁队满且接收端有余量，再逐步增加并发。并发越高，占用的连接和处理回执的开销越大。若收到限流响应，应降低上报速率。

`client.Stats()` 返回 HTTP 成功响应数和丢弃总数，未完成的事件不计入两者。用 `client.DropStats()` 按原因查看累计丢弃数，每条丢弃只计一次。开始和结束签到分别计数。主动跳过的未采样事务不计为丢弃。

| 字段 | 含义 |
| --- | --- |
| `QueueFull` | 该类事件没有可用位置 |
| `RateLimited` | 收到 HTTP 429 或处于共享限流期 |
| `Transport` | 请求失败或超时 |
| `Rejected` | 除 429 外的非 2xx 响应 |
| `Invalid` | 无效的异常、日志或指标输入 |
| `Encoding` | 编码失败或载荷超过 256 KiB |
| `Canceled` | 关闭超时后取消已接纳的事件 |
| `Closed` | 开始关闭后尝试上报 |

## 日志与指标

`Logs` 和 `Metrics` 默认关闭，分别开启可让每个已完成的操作发送一条固定名称的日志、一个含计数和耗时分布的指标批次。每个开启的开关会多占用一个发送队列位置。未采样的操作也会发送。仅带固定的角色、结果和链路标识，省略方法名、请求编号和原始日志参数。监测队列丢弃量，按业务量决定是否开启。

手动调用始终发送，与自动开关无关。以下调用放在持有活动请求上下文 ctx 和客户端 client 的业务代码中。

~~~go
client.Log(ctx, slog.LevelInfo, "orders.created")
client.Count(ctx, "orders.created", 1)
client.Gauge(ctx, "orders.queue_depth", 8)
client.Distribution(ctx, "orders.latency_ms", 12.5)
~~~

名称沿用通用事务名限制，请传入固定事件名。计数增量不可为负，瞬时值和分布样本必须为有限数。丢弃无效的调用并计入 Stats。没有活动跨度时每次调用独立生成 Trace ID。

## 本地 CPU 剖析

在受控的诊断任务中使用 `telemetry.CPUProfile(ctx, dst, 5*time.Second)`。dst 为应用管理的本地 io.Writer，请选用有访问限制的文件并自行关闭。采集时长须大于零且不超过 30 秒，取消上下文会提前停止采集。调用会等待写入完成，避免使用会阻塞的输出端。用 `go tool pprof` 分析生成的文件。

开启 `ProfileLabels` 时，HTTP 请求处理期间附加 trace_id 和 span_id 标签。该选项本身不会启动采样。Go 的 CPU 剖析覆盖整个进程，同一时刻只能有一个采集者。剖析文件可能包含函数名、路径和关联标识，仅保存在调用者指定的位置，不会上传到 Sentry。
