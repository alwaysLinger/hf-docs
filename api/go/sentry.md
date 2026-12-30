# Sentry 异常上报

[API 索引](README.md) · [开发手册](../../README.md)

[`sentry`](#sentry) · [`components/sentry`](#componentssentry)

## sentry

`github.com/hyperf/hf/sentry` · [源码](https://github.com/hyperf/hf/tree/main/sentry)

使用 `NewIntegration` 共享应用的追踪、指标和异常上报资源。`Capacity` 为零时取 256。等请求处理结束再调用返回的释放函数。选择 `Provider` 由容器管理时，按顺序传入已有全局中间件，避免重复挂载 HTTP 上报。`Integration.Middleware` 在集成未启用时直接放行。

启用后，HTTP 操作和采样事务以这层中间件返回时的结果为准。没有错误且状态码为 200 至 399 才记为成功。例如直接返回 403 会记一次操作失败，但[异常报告](http.md#响应异常与事件)不会为这次业务拒绝告警。外层中间件事后改写状态码不会更新已记录的结果。

`Provider` 会把上报中间件放在全局链首位。手动接入时也应放在可能提前返回或修改响应的中间件外侧。同一请求重复挂载同一个集成会重复记录操作，采样时还可能发送多笔事务。

| 场景 | API 与注意事项 |
| --- | --- |
| 独立创建客户端 | `New` 要求公开 DSN、环境、发布版本和 1 至 4,096 的容量。使用前可用 `SetSendConcurrency` 设置 1 至 32 个发送者，默认串行。并发发送可能乱序，监控签到仍串行。 |
| 异常诊断 | `Capture` 接收 `telemetry.Fault`。`CaptureError` 还可同步检查返回的错误。`WithStack` 在调用处记录最多 32 个栈帧，保留 `errors.Is/As` 语义。`SetDiagnostics` 的摘要函数须支持并发，只返回经过审核的非敏感信息。 |
| 事务和监控 | `Transaction` 用当前追踪跨度作为根，`Observe` 收集完成的子操作。用固定操作名，避免传入 URL 或用户标识。`Monitor` 给已有定时监控发送开始与结束签到，panic 会记为失败后继续传播。 |
| 日志和指标 | `Log` 传固定事件名。`Count` 记录非负增量，`Gauge` 记录瞬时值，`Distribution` 每次提交一个样本。 |
| 排查丢弃 | `Stats` 只统计已确认和已丢弃的信封，排队中的不在其中。`DropStats` 按原因细分。`Shutdown` 等待发送，超过期限时取消发送并丢弃余下内容。 |

参见 [Sentry 配置、数据与故障边界](../../services/sentry.md)。

### 应用集成

~~~text
func NewIntegration(opts Options) (*Integration, func() error, error)
func Provider(opts Options, middleware ...web.Middleware) di.Provider

type Integration struct
    field Integration.Client *Client
    field Integration.Recorder *telemetry.Recorder
    field Integration.Signals *telemetry.Signals
    func (*Integration).Middleware(labels bool) web.Middleware

type Options struct
    field Options.Capacity int
    field Options.DSN string
    field Options.Environment string
    field Options.Logger *log/slog.Logger
    field Options.Logs bool
    field Options.Metrics bool
    field Options.ProfileLabels bool
    field Options.Release string
    field Options.Tracer telemetry.Tracer
~~~

### 客户端和诊断

~~~text
func New(dsn string, environment string, release string, capacity int) (*Client, error)
func WithStack(err error) error

type Client struct
    func (*Client).Capture(ctx context.Context, f telemetry.Fault)
    func (*Client).CaptureError(ctx context.Context, f telemetry.Fault, err error)
    func (*Client).Count(ctx context.Context, name string, delta int64)
    func (*Client).Distribution(ctx context.Context, name string, value float64)
    func (*Client).DropStats() DropStats
    func (*Client).Gauge(ctx context.Context, name string, value float64)
    func (*Client).Log(ctx context.Context, level log/slog.Level, name string)
    func (*Client).Monitor(ctx context.Context, name string, run func(context.Context) error) error
    func (*Client).Observe(ctx context.Context, s telemetry.CompletedSpan)
    func (*Client).SetDiagnostics(d Diagnostics)
    func (*Client).SetSendConcurrency(n int) error
    func (*Client).Shutdown(ctx context.Context) error
    func (*Client).Stats() (sent uint64, dropped uint64)
    func (*Client).Transaction(ctx context.Context, name string, run func(context.Context) error) error

type Diagnostics struct
    field Diagnostics.InAppPrefixes []string
    field Diagnostics.Summary func(error) string

type DropStats struct
    field DropStats.Canceled uint64
    field DropStats.Closed uint64
    field DropStats.Encoding uint64
    field DropStats.Invalid uint64
    field DropStats.QueueFull uint64
    field DropStats.RateLimited uint64
    field DropStats.Rejected uint64
    field DropStats.Transport uint64
~~~

## components/sentry

`github.com/hyperf/hf/components/sentry` · [源码](https://github.com/hyperf/hf/tree/main/components/sentry)

应用通过 `sentry` 配置段选用上报功能。`HFConfigTemplate` 只包含可公开的配置。`ConfigProvider` 默认使用 `local` 环境、`dev` 版本和容量 256，关闭上报、日志、指标及性能分析标签。DSN 由部署环境提供。

`Open` 接受非空的 `*Options`，即使未启用上报也会先检查容量是否在 1 至 4,096 之间。关闭时仍能在本地记录指标和追踪，返回的清理函数为 `nil`。启用时使用 [sentry](#sentry) 创建集成，应用退出时调用清理函数。

~~~text
const HFConfigTemplate untyped string = "{\"enabled\":false,\"capacity\":256,\"logs\":false,\"metrics\":false,\"profile_labels\":false}"

func ConfigProvider() map[string]any
func Open(opts *Options) (*sentry.Integration, func() error, error)

type Options struct
    field Options.Capacity int config:"capacity"
    field Options.DSN string config:"dsn"
    field Options.Enabled bool config:"enabled"
    field Options.Environment string config:"environment"
    field Options.Logs bool config:"logs"
    field Options.Metrics bool config:"metrics"
    field Options.ProfileLabels bool config:"profile_labels"
    field Options.Release string config:"release"
~~~
