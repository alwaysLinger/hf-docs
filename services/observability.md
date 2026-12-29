# 指标、日志与链路追踪

[开发手册](../README.md) · [RPC 服务](rpc.md) · [异步队列](queue.md) · [部署与停机](deployment.md)

启用 `metrics` 后，HTTP 进程在 `/metrics` 暴露 Prometheus 文本指标，每个进程把已完成操作的结构化日志写到标准错误。先用指标判断哪个环节出错，再用请求编号定位对应日志，最后通过链路标识还原上下游调用。

## 查看一次请求

~~~bash
hf new --with metrics,rpc monitor example.org/monitor
cd monitor
hf build .
./dist/app serve 127.0.0.1:19506 2>operations.log
~~~

另一终端进入 `monitor` 目录，发起一次 HTTP 请求和一次 RPC 调用。

~~~bash
curl -fsS -H 'X-Request-ID: demo-42' http://127.0.0.1:19506/healthz
curl -fsS http://127.0.0.1:19506/rpc \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":"ping-1","method":"/app/ping","params":{}}'
curl -fsS http://127.0.0.1:19506/metrics | grep '^hf_operations_total'
grep '"request_id":"demo-42"' operations.log
~~~

新进程首次抓取前只有上述两次调用时，`role="http"` 和 `role="server"` 各计一次。`POST /rpc` 由 RPC 服务器记录，HTTP 中间件跳过该入口。抓取 `/metrics` 本身也是一次 HTTP 调用，其结果会出现在后续快照中。探针和其他请求也会增加计数。

## 接入 Prometheus

将下面的抓取任务加入 Prometheus 配置的 `scrape_configs`。示例假定采集器与服务在同一网络环境中，可通过回环地址访问。跨容器部署时请换成采集器可达的地址，限制外部对指标端点的访问。

~~~yaml
scrape_configs:
  - job_name: hyperf-api
    metrics_path: /metrics
    static_configs:
      - targets: ["127.0.0.1:19506"]
~~~

| 指标 | 用途 |
| --- | --- |
| `hf_operations_total` | 已完成的操作总数，按 `role` 区分 |
| `hf_operation_errors_total` | 其中失败的操作数 |
| `hf_operation_duration_seconds` | 操作耗时直方图，桶上限为 1 毫秒、10 毫秒、100 毫秒、1 秒和无穷大 |

例如查看过去 5 分钟 RPC 服务端的错误比例，按下面的 PromQL 查询。业务量为零时没有有意义的错误比例，可搭配请求量设置告警条件。

~~~promql
sum(rate(hf_operation_errors_total{job="hyperf-api",role="server"}[5m]))
/
sum(rate(hf_operations_total{job="hyperf-api",role="server"}[5m]))
~~~

`client` 统计逻辑 RPC 调用，`attempt` 统计实际尝试。若后者持续高于前者，检查重试、超时和下游节点。其他角色包括 `sql`、`redis`、`producer`、`consumer`、`config`，自定义角色统一归入 `other`。只会统计接入录制器的操作。请求 ID、URL、用户和业务参数不会成为指标标签。

计数器在进程重启时重置。独立的 `worker`、`schedule` 及命令进程各有自己的内存与日志。HTTP 的 `/metrics` 无法读取其他进程的计数。如需采集后台进程，可在该进程单独挂载 `signals.Prometheus()` 并管理监听器和退出流程。

## 在业务代码中记录耗时

在 `modules/app/preview.go` 添加一个预览接口。`telemetry.Measure` 创建子操作，回调返回错误或抛出 panic 时将该次操作标记为失败。把回调收到的 `ctx` 传给下游，保留请求与父子链路关系。

~~~go
package app

import (
	"context"
	"net/http"

	"github.com/hyperf/hf/src/telemetry"
	"github.com/hyperf/hf/src/web"
)

//hyperf:route GET /preview
func Preview(r *http.Request, rec *telemetry.Recorder) (web.Response, error) {
	value, err := telemetry.Measure(r.Context(), rec, "preview", "build", func(ctx context.Context) (string, error) {
		return "ready", ctx.Err()
	})
	if err != nil {
		return web.Response{}, err
	}
	return web.Text(200, value), nil
}
~~~

停止旧服务，执行 `hf generate .`，再用 `go run . serve 127.0.0.1:19506` 启动。请求 `curl -fsS -H 'X-Request-ID: demo-43' http://127.0.0.1:19506/preview`，预期返回 `ready`。标准错误中会出现 `other` 和 `http` 两条日志，共享 `request_id` 和 `trace_id`。前者的 `parent_span_id` 对应后者的 `span_id`。

## 关联日志与跨服务追踪

- `X-Request-ID` 接受 1 至 128 个 ASCII 字母、数字或 `_.:-`。`traceparent` 支持 W3C 版本 00，小写十六进制、非零的 Trace ID 与 Span ID、采样标志 00 或 01。普通 HTTP 入口遇到重复或非法的关联头会返回 400。关联 ID 不能作为身份凭证。
- 日志中的 `duration_us` 使用微秒，Prometheus 直方图使用秒。`sampled=false` 的操作仍会计入指标及结构化日志。日志只记录限定字段，定位业务原因时可用 `telemetry.Current(ctx).RequestID` 补充关联信息，避免记录原始负载、口令或数据库连接串。
- 需要跨进程关联任务时，生产端用 `telemetry.Job` 构造消息，消费端用 `rec.JobHandler` 包装处理器，两端采用相同的消息格式。模板的字符串任务已经接入，普通注册任务需单独接入。
- 需要向 OpenTelemetry Collector 导出链路时，使用含 `src/telemetry/otel` 和 `src/telemetry/otlp` 的完整框架模块。默认骨架随附的精简运行时不含这两个包。使用 `otlp.New` 创建导出器，将其传给 `otel.NewProvider`，再用 `otel.NewRecorder(provider, signals.Observe)` 替换原有录制器，保留日志和指标。所有请求及后台任务退出后，在独立的超时上下文中依次调用 `provider.ForceFlush` 和 `provider.Shutdown`。
- OTLP 接收地址要包含完整路径，例如 `http://127.0.0.1:4318/v1/traces`。明文 HTTP 只支持数字回环 IP，其他地址使用 HTTPS。该导出器只发送链路，指标与日志仍走各自通道。批量导出队列有容量上限，采集器长期不可用时可能丢失部分链路。

## 队列与异常关联

使用 `telemetry.NewReportingSignals(log, report)` 开启异常分类。传入 nil 回调可只记日志与指标。将 `signals.Observe` 传入录制器，并在进程内复用同一份 signals。已有 `NewSignals` 的指标输出保持不变。

- 用 `telemetry.Correlate(ctx, log)` 获取带有效关联字段的业务日志实例。只在当前请求内使用，日志正文和自定义属性仍由应用负责脱敏。
- 在写入请求追踪上下文的中间件内安装 `web.ReportFailures(signals)`。它观察处理函数返回的错误和向外传播的 panic，排除 HTTP 4xx 错误和正常取消。仅返回 500 状态码且错误为空时不会产生异常事件。
- 普通任务首次发送时调用 `rec.PublishJob(ctx, publisher, message)`，消费端使用 `rec.JobHandler(signals.GuardJob(handle))`。原请求截止时间不会传到消费者，采样决定和请求编号会保留。按消息内容去重的存储应复用首次构造的完整信封，重新调用 PublishJob 会产生新的跨度 ID。
- 在需要捕获失败的业务边界调用 `signals.Guard(ctx, "sql", run)`。错误原样返回，panic 继续向上传播。同一处错误仅包装一次，避免多次统计。回调同步执行，应快速返回。

新增 `hf_exceptions_total` 按固定的 role 和 kind 分类，kind 取值为 error、timeout、permanent 和 panic。未采样的操作也参与统计。用 `sum by (role, kind) (rate(hf_exceptions_total[5m]))` 查看各角色的异常速率。需要错误归组、性能事务或定时任务监控时，可选用 [Sentry 独立组件](sentry.md)。
