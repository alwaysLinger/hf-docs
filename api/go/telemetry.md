# 日志、指标与追踪

[API 索引](README.md) · [开发手册](../../README.md)

[`logger`](#logger) · [`telemetry`](#telemetry) · [`telemetry/otel`](#telemetryotel) · [`telemetry/otlp`](#telemetryotlp)

## logger

`github.com/hyperf/hf/logger` · [源码](https://github.com/hyperf/hf/tree/main/logger)

用 `New` 一次配置应用的 JSON 日志通道。至少提供一个具名通道和有效的 `Writer`，多个通道可以共享同一写入器，关闭工作由调用方负责。`Get("orders", "audit")` 返回订单模块的审计日志器，缺少名称或通道不存在时返回错误。

工厂按通道和名称缓存日志器，请用固定的组件名，订单号等动态字段通过 `With` 追加。`Redact` 按属性名或组名匹配，忽略大小写，命中后输出 `[redacted]`。消息正文和任意 Go 对象的内部内容不会自动脱敏。

~~~text
func New(channels map[string]Channel) (*Factory, error)

type Channel struct
    field Channel.Level log/slog.Leveler
    field Channel.Redact []string
    field Channel.Writer io.Writer

type Factory struct
    func (*Factory).Get(name string, channel string) (*log/slog.Logger, error)
~~~

## telemetry

`github.com/hyperf/hf/telemetry` · [源码](https://github.com/hyperf/hf/tree/main/telemetry)

把请求、任务和下游调用关联起来时，先明确要记录的是哪一次操作。一次 RPC 逻辑调用可能包括多次尝试，不能直接把操作计数当作请求数。

| 要做的事 | 用法与边界 |
| --- | --- |
| 接收入站追踪 | `RequestContext` 最多接受一个 `traceparent` 和一个 `X-Request-ID`，不会从请求头继承任意附加数据或截止时间。`With` 写入元数据，`Current` 读取，`Meta.Valid` 用于检查格式。`Correlate` 从基础日志器派生带关联信息的实例。 |
| 记录一次操作 | `NewRecorder` 使用内置记录器，`NewTracingRecorder` 接收追踪适配器。`Begin` 返回子上下文和结束函数，成功传 `"ok"`。也可用 `Measure` 包装返回值和错误，错误或向外传播的 panic 会标为失败。`Snapshot` 读取当前统计。 |
| 汇总指标 | 将 `NewSignals(log)` 的 `Observe` 传入记录器，未采样的操作也计数。`nil` 日志器只关闭日志。用 `Prometheus` 暴露指标，`Signals.PrometheusText` 可直接取得文本。 |
| 记录异常 | 普通 `NewSignals` 的 `Guard` 直接运行回调。启用下列任一上报方式后，`Guard` 记录失败与向外传播的 panic，保留原返回值或 panic 行为。正常取消 `context.Canceled` 不计入异常。`NewReportingSignals` 回调接收精简的 `Fault`。`NewErrorReportingSignals` 还可同步读取原始错误，panic 时该参数为 `nil`。回调需支持并发，输出前须脱敏。 |

排查 HTTP 告警时，分别看操作失败数和异常数。应用的 `metrics` 模板和已启用的 [Sentry 集成](sentry.md#sentry)都会把直接返回的 4xx 计入操作失败。异常计数还取决于是否接入 [`web.ReportFailures`](http.md#响应异常与事件) 以及异常链的映射结果。参见[指标与异常对照](../../services/observability.md)。

首次投递可用 `PublishJob` 包装普通消息并计时，也可用 `Job` 创建带追踪信息的消息。重复投递同一 ID 时，如果存储按字节去重，请保留首次编码的信封。消费者先校验持久化信封，再用 `JobHandler` 恢复业务名和关联信息，将 `GuardJob` 放在内层。任务使用工作进程的上下文，不继承发布请求的超时。参见[任务追踪的升级和回退](../../services/observability.md#升级和回退任务追踪)。

`CPUProfile` 向调用方提供的本地写入器输出进程级 CPU 采样。时长必须大于零且不超过 30 秒，同一时刻只能运行一个采样器。

### 追踪上下文与计时

~~~text
func Current(ctx context.Context) Meta
func Job(ctx context.Context, id string, name string, payload any) (queue.Message, error)
func Measure[T any](ctx context.Context, r *Recorder, role string, method string, run func(context.Context) (T, error)) (T, error)
func NewRecorder(observers ...func(context.Context, CompletedSpan)) *Recorder
func NewTracingRecorder(t Tracer, observers ...func(context.Context, CompletedSpan)) *Recorder
func RequestContext(req *net/http.Request) (context.Context, error)
func With(ctx context.Context, m Meta) context.Context

type CompletedSpan struct
    field CompletedSpan.Span Span embedded
    field CompletedSpan.Start time.Time

type Meta struct
    field Meta.DeadlineMS int64 json:"deadline_ms,omitempty"
    field Meta.RequestID string json:"request_id,omitempty"
    field Meta.Traceparent string json:"traceparent,omitempty"
    func (Meta).Valid() bool

type Recorder struct
    func (*Recorder).Begin(ctx context.Context, role string, method string) (context.Context, func(string))
    func (*Recorder).JobHandler(h queue.Handler) queue.Handler
    func (*Recorder).Prometheus() net/http.Handler
    func (*Recorder).PublishJob(ctx context.Context, p queue.Publisher, m queue.Message) error
    func (*Recorder).Snapshot() Stats

type Span struct
    field Span.ID string json:"request_id"
    field Span.Method string json:"method"
    field Span.Micros int64 json:"micros"
    field Span.Outcome string json:"outcome"
    field Span.Parent string json:"parent"
    field Span.Role string json:"role"
    field Span.Trace string json:"trace"

type Stats struct
    field Stats.Buckets [5]uint64 json:"duration_us"
    field Stats.Calls uint64 json:"calls"
    field Stats.Errors uint64 json:"errors"
    field Stats.Spans []Span json:"spans"

type Tracer interface{Start(ctx context.Context, role string) (context.Context, string, func(string))}
~~~

### 指标、日志与异常

~~~text
func CPUProfile(ctx context.Context, dst io.Writer, duration time.Duration) error
func Correlate(ctx context.Context, log *log/slog.Logger) *log/slog.Logger
func NewErrorReportingSignals(log *log/slog.Logger, report func(context.Context, Fault, error)) *Signals
func NewReportingSignals(log *log/slog.Logger, report func(context.Context, Fault)) *Signals
func NewSignals(log *log/slog.Logger) *Signals

type Fault struct
    field Fault.Kind string
    field Fault.Meta Meta
    field Fault.Role string
    field Fault.Stack []uintptr
    field Fault.Type string

type Signals struct
    func (*Signals).Guard(ctx context.Context, role string, run func() error) (err error)
    func (*Signals).GuardJob(h queue.Handler) queue.Handler
    func (*Signals).Observe(ctx context.Context, span CompletedSpan)
    func (*Signals).Prometheus() net/http.Handler
    func (*Signals).PrometheusText() []byte
~~~

## telemetry/otel

`github.com/hyperf/hf/telemetry/otel` · [源码](https://github.com/hyperf/hf/tree/main/telemetry/otel)

已有 OpenTelemetry SDK 时，将应用的提供者传给 `NewRecorder` 或用 `NewTracer` 适配。传给 `NewRecorder` 的提供者为 `nil` 时使用 HF 内置记录器。应用仍负责关闭借入的提供者。

如果需要新建提供者，用 `NewProvider` 指定服务名和非空导出器。创建成功后，提供者接管导出器，使用非阻塞批量队列。停止接流、等待调用结束后再执行提供者的 `Shutdown`。初始化不会替换进程的全局提供者或错误处理器。

~~~text
func NewProvider(service string, exporter go.opentelemetry.io/otel/sdk/trace.SpanExporter) (*go.opentelemetry.io/otel/sdk/trace.TracerProvider, error)
func NewRecorder(p go.opentelemetry.io/otel/trace.TracerProvider, observers ...func(context.Context, telemetry.CompletedSpan)) *telemetry.Recorder
func NewTracer(p go.opentelemetry.io/otel/trace.TracerProvider) telemetry.Tracer
~~~

## telemetry/otlp

`github.com/hyperf/hf/telemetry/otlp` · [源码](https://github.com/hyperf/hf/tree/main/telemetry/otlp)

`New` 接收完整的 OTLP/HTTP 跟踪地址，例如 `http://127.0.0.1:4318/v1/traces`。生产地址应使用 HTTPS，明文 HTTP 只允许数字形式的回环地址。不能附加用户凭据、查询参数或片段。

把导出器交给 SDK 的批量处理器。`ExportSpans` 只发送采样数据的限定字段，采用 JSON。一个批次最多尝试 3 次，总时长受调用方截止时间和 5 秒上限中较早者限制。接收端部分拒绝时不会重放整个批次。`Shutdown` 拒绝新批次，等待已接纳的调用结束。若等待超时，可用新上下文再次等待。

~~~text
func New(endpoint string) (*Exporter, error)

type Exporter struct
    func (*Exporter).ExportSpans(ctx context.Context, batch []go.opentelemetry.io/otel/sdk/trace.ReadOnlySpan) error
    func (*Exporter).Shutdown(ctx context.Context) error
~~~
