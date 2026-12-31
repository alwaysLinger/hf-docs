# Sentry 独立组件

[开发手册](../README.md) · [日志、指标与追踪](observability.md) · [消息队列](queue.md)

要把异常、性能事务或定时任务状态发送到 Sentry，先看应用由谁装配。同一个 HTTP 请求只应在一个入口上报，避免出现重复的异常和事务。

| 应用现状 | 接入方式 |
| --- | --- |
| 正在创建应用 | 运行 `hf new --with sentry demo`，启用配置后由[应用骨架](../core/components.md)装配 HTTP 中间件 |
| 自行调用 `kernel.Build` | [注册 Provider](#手动注册-provider)，把客户端的生命周期交给容器 |
| 已有 HTTP 追踪或异常上报 | [手动初始化客户端](#手动初始化)，复用现有中间件和录制器 |

骨架默认关闭 Sentry。运行时提供 `HF_CFG__SENTRY__DSN`、`HF_CFG__SENTRY__ENVIRONMENT` 和 `HF_CFG__SENTRY__RELEASE`，再设置 `HF_CFG__SENTRY__ENABLED=true`。精简镜像通过 HTTPS 发送时还需挂载可信的 CA 证书。

完整框架模块中的 `github.com/hyperf/hf/sentry` 通过 HTTP 发送 Sentry Envelope。包本身无需全局初始化，也不读取环境变量。不接入 Sentry 仍可使用[日志、Prometheus 和 OpenTelemetry](observability.md)。

## 手动注册 Provider

把 `sentry.Provider` 放入 `kernel.Build` 的服务列表。`dsn` 是从应用密钥配置取得的项目公开 DSN。若已有全局中间件，按原顺序作为附加参数传给 `sentry.Provider`，全局中间件只绑定一次。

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

全局中间件在处理路由前读取请求标识和 W3C `traceparent`。Sentry 中间件会忽略非法或重复的关联头。应用启动失败时容器会回收客户端，正常退出时调用 `app.Close()`，发送器最多等待 3 秒。

在绑定函数中用 `di.Get[*sentry.Integration](a.Container)` 取出组件。使用它的 `Recorder` 记录子操作，队列任务用 `i.Recorder.JobHandler(i.Signals.GuardJob(handle))` 包装。如果已有 OpenTelemetry provider，可设置 `opts.Tracer = otel.NewTracer(provider)`。设置 `opts.Logger` 可同时写入本地 slog 日志。借用的资源由应用关闭。

## HTTP 事务

在 Sentry 的 Backend 中按路由查看请求时，使用内建的 `Integration.Middleware`。例如注册 `GET /items/{id}` 后，已采样的 `GET /items/42?view=full` 生成以下事务字段。

| 字段 | 值 |
| --- | --- |
| `transaction` | `/items/{id}` |
| `contexts.trace.op` | `http.server` |
| `request.method` | `GET` |
| `transaction_info.source` | `route` |

`GET /items/42` 和 `GET /items/99` 会归入同一个路由模板。HEAD 借用 GET 路由时，方法仍记为 HEAD。事务保留链路标识，省略请求编号标签，`request` 中只有方法。

中间件不会用实际 URL、参数值、查询串、请求头或正文拼接事务名，但会发送模板中的固定文字。不要把凭据写入模板，也不要用实际路径覆盖请求的 `Pattern`。

仅使用以斜杠开头、最多 200 字节的 ASCII 模板，允许字母、数字和 `._~:/{}-`。方法以字母开头，最多 32 字节，允许字母、数字、下划线和连字符。未匹配路由、方法不匹配或格式超出范围时，事务名和操作类型均为 `http.server`，省略方法和模板来源。未采样时不发送事务，仍可记录异常。

手动接入时，把 `Integration.Middleware` 放在可能提前返回或改写状态码的中间件外侧。`sentry.Provider` 已将它放在全局链首位。操作和事务在这一层返回时记录。如果外层随后把 200 改为 503，已记录的操作仍会显示成功。

同一请求中，重复安装使用同一份 `Signals` 的 `web.ReportFailures` 只报告一次异常。这个去重范围不包括操作和事务。重复安装两层 Sentry 中间件会记录两次操作，采样时还可能发送两笔事务。

同一请求的操作失败与异常事件可能不同。HTTP 事务和指标对 4xx 记录操作失败。普通业务拒绝经异常链映射为 4xx 后不再上报告警。可按[响应、操作和异常的对照表](observability.md#核对-http-告警与失败数)复核。应用层中间件不覆盖请求体解析前的错误。

## 手动初始化

从应用配置读取项目的公开 DSN，使用 HTTPS。自托管服务可带路径前缀。仅允许数字回环地址使用 HTTP。不要使用含密钥密码的旧式 DSN。以下代码放在应用启动函数中，其中 `log` 为应用的 slog 日志实例，`provider` 为已配置好的 OpenTelemetry TracerProvider。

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

没有有效活动跨度时，`Transaction` 直接执行业务。只有已采样的根跨度会发送事务，最多附带 128 个已完成的子跨度。未采样的请求仍能报告异常，并关联最近 32 条操作轨迹。

通用 `Transaction` 的操作类型为 `operation`。事务名最多 128 字节，仅用字母、数字和 `_.:-` 组成固定名称。监控标识最多 50 字节，允许字母、数字、下划线和连字符。名称不合法时会跳过对应上报，业务照常执行。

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

`Summary` 在返回错误时同步执行，须支持并发。组件只能检查格式，无法判断内容是否敏感。只返回经过审查的固定摘要，切勿直接返回 `err.Error()`、请求或 SQL。

摘要超过 256 字节、不是有效的 UTF-8、全为空白、含控制字符或换行，或回调自身发生 panic 时，组件会保留分类名。自定义摘要不参与 `kind` 标签或分组指纹的计算。业务 panic 保留故障现场，panic 值不会传给回调。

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

`sentry.New` 接受 1 至 4096 的队列容量。`NewIntegration` 和 `Provider` 未指定容量时默认使用 256。把正在编码、排队和发送的事件加在一起，最多能容纳「队列容量 + 1」条。事务、日志、指标和签到最多占用其中的队列容量，多出的一个位置留给异常。

例如容量为 1 时，若有一笔事务正在发送，下一笔普通上报会被丢弃，但仍能接收一条异常。预留位置也无法保证异常一定送达，容量耗尽、限流和网络故障都可能造成丢失。

事务结束时，客户端先尝试占用位置，再创建上报对象、生成事件 ID 并编码 JSON。没有位置就立即放弃，业务无需等待，但采集子跨度的开销已经发生。每笔事务单独编码成一份信封，有独立的事件 ID 和 HTTP 响应。客户端复用已验证的地址和固定请求头，只序列化允许的字段。若代理按 Sentry 客户端标识过滤请求，请核对规则是否允许当前主线的 `sentry_client=hf/1`。

默认只有一个发送器，按入队顺序发送。需要并发时，在首次上报前设置发送器数量。下例中的 `client` 来自 `sentry.New` 或已启用的 `i.Client`。

~~~go
if err := client.SetSendConcurrency(4); err != nil {
    return err
}
~~~

并发数允许设置为 1 至 32。实际发送器数取配置值与总位置数中的较小值，连接池可为每个发送器保留一条空闲连接。一旦接纳首个事件或开始关闭，就不能再修改。并发发送时事件的到达顺序可能改变，监控签到仍按入队顺序串行发送。

每个请求超时 3 秒，拒绝重定向，不自动重试。所有发送器共用限流截止时间。新限制较短时，原来的等待时间不会缩短。已发出的请求可以完成，限流期间其余事件会被丢弃。关闭时客户端会等待已占位的事件排空，超时后取消在途请求并丢弃剩余事件。

排查丢失时，先看 `client.Stats()` 返回的 HTTP 成功响应数和丢弃总数，再用 `client.DropStats()` 按原因查看累计丢弃数。未完成的事件不计入两者，主动跳过的未采样事务不算丢弃。每条丢弃只计一次，开始和结束签到分别计数。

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

如果 `QueueFull` 持续增长，先看接收端能否处理更多事件。全采样服务可以从 4 路开始，在相同请求速率下比较每秒确认数、队满丢弃数、业务 p99 和 CPU。接收端仍有余量时再逐步增加并发，注意连接数和处理回执的开销。增大队列只能缓冲短时突发。若长期过载或出现限流，降低上报速率，例如减少事务采样。

## 日志与指标

`Logs` 和 `Metrics` 默认都关闭。开启 `Logs` 后，每个已完成的操作会发送一条固定名称的日志。开启 `Metrics` 后，每个操作还会发送一批计数和耗时分布指标。两个开关都开启时，每次操作会额外占用两个发送位置，未采样操作也一样。启用后留意队列丢弃量。

自动上报只带固定的角色、结果和链路标识，省略方法名、请求编号和原始日志参数。即使关闭自动上报，也可以在业务代码中用活动请求上下文 `ctx` 和客户端 `client` 手动上报。

~~~go
client.Log(ctx, slog.LevelInfo, "orders.created")
client.Count(ctx, "orders.created", 1)
client.Gauge(ctx, "orders.queue_depth", 8)
client.Distribution(ctx, "orders.latency_ms", 12.5)
~~~

名称沿用通用事务名限制，请传入固定事件名。计数增量不可为负，瞬时值和分布样本必须为有限数。丢弃无效的调用并计入 Stats。没有活动跨度时每次调用独立生成 Trace ID。

## 本地 CPU 剖析

在受控的诊断任务中使用 `telemetry.CPUProfile(ctx, dst, 5*time.Second)`。其中 `dst` 是应用管理的本地 `io.Writer`，请选用有访问限制的文件并自行关闭。采集时长须大于零且不超过 30 秒，取消上下文会提前停止采集。调用会等待写入完成，避免使用会阻塞的输出端。用 `go tool pprof` 分析生成的文件。

开启 `ProfileLabels` 时，HTTP 请求处理期间附加 `trace_id` 和 `span_id` 标签。该选项本身不会启动采样。Go 的 CPU 剖析覆盖整个进程，同一时刻只能有一个采集者。剖析文件可能包含函数名、路径和关联标识，仅保存在调用者指定的位置，不会上传到 Sentry。
