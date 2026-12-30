# 定时任务与后台执行

[API 索引](README.md) · [开发手册](../../README.md)

[`schedule`](#schedule) · [`task`](#task) · [`starter/tasks`](#startertasks)

## schedule

`github.com/hyperf/hf/schedule` · [源码](https://github.com/hyperf/hf/tree/main/schedule)

用 `New` 创建一个具名任务。规则接受五或六个字段，`Zone` 单独设置，默认 UTC。默认遵循 Hyperf 的日期匹配规则，日期和星期要同时满足。开启 `Native` 后改用 robfig 规则。`Times` 接受整分钟，返回该分钟内的候选时刻，默认模式保留秒列表的顺序和重复值。

- `Job.Run` 等待未来时刻，跳过重叠、重复和已错过的触发。回调出错会终止循环，取消后要等回调退出。`RunOnce` 立即执行，也受同一互斥和租约约束。
- 多实例需一起设置 `Redis`、`LeaseKey` 和 `TTL`，租期至少 3 毫秒且取整毫秒。并发抢占失败返回 `ErrOverlap`。续租失败会取消回调上下文，应立即停止后续写入并检查 `ErrLeaseLost`。
- 用 `NewSlotJob` 为成功执行过的 UTC 时刻保存完成标记，要求 Redis 和至少 1 秒的整毫秒保留期。回调收到计划时间。`SlotJob.Run` 不自动补跑，`RunAt` 只接受已经到期且符合规则的整秒，已完成返回 `ErrSlotDone`。

要把每次调度变成队列任务，可用 `NewSlotPublisher`。它在构造时编码载荷，消息 ID 为 `<Config.Name>:<Unix 秒>`，单独传入的 `name` 为队列任务名。若发布后丢失回执，仍需按 ID 去重。参见[可补跑的多实例任务](../../services/scheduler.md#编写可补跑的多实例任务)。

~~~text
var ErrLeaseLost error
var ErrOverlap error
var ErrSlotDone error

func New(cfg Config, action func(context.Context) error) (*Job, error)
func NewSlotJob(cfg Config, retention time.Duration, action func(context.Context, time.Time) error) (*SlotJob, error)
func NewSlotPublisher(cfg Config, retention time.Duration, publisher queue.Publisher, name string, payload any) (*SlotJob, error)

type Config struct
    field Config.LeaseKey string
    field Config.Name string
    field Config.Native bool
    field Config.Redis *github.com/redis/go-redis/v9.Client
    field Config.Rule string
    field Config.TTL time.Duration
    field Config.Zone string

type Job struct
    func (*Job).Run(ctx context.Context) error
    func (*Job).RunOnce(ctx context.Context) error
    func (*Job).Times(minute time.Time) ([]time.Time, error)

type SlotJob struct
    func (*SlotJob).Run(ctx context.Context) error
    func (*SlotJob).RunAt(ctx context.Context, tick time.Time) error
~~~

## task

`github.com/hyperf/hf/task` · [源码](https://github.com/hyperf/hf/tree/main/task)

用 `New(limit)` 限制进程内同时执行的任务数，`limit` 必须大于零。`Submit` 在容量已满时立即返回 `ErrBusy`，不会额外启动等待的 goroutine。任务用提交时的上下文响应取消，回调 panic 会转为错误。

`Future.Wait` 可以反复调用。等待超时只结束这一次等待，任务可能稍后完成。例如首次等待返回 `context.DeadlineExceeded` 后，可换一个上下文再取结果。`Shutdown` 停止接收新任务并等待已接收的任务退出，新提交返回 `ErrClosed`。若等候超时，可再次调用 `Shutdown`。进程崩溃后还要恢复的任务请用[持久化队列](../../services/queue.md)。

~~~text
var ErrBusy error
var ErrClosed error

func New(limit int) (*Pool, error)
func Submit[T any](ctx context.Context, p *Pool, fn func(context.Context) (T, error)) (*Future[T], error)

type Future[T any] struct
    func (*Future[T]).Wait(ctx context.Context) (T, error)

type Pool struct
    func (*Pool).Shutdown(ctx context.Context) error
~~~

## starter/tasks

`github.com/hyperf/hf/starter/tasks` · [源码](https://github.com/hyperf/hf/tree/main/starter/tasks)

在应用骨架中用 `New` 创建可并发共享的字符串任务服务。让生产者、消费者和调度器共用专有的 Redis 前缀。Redis 客户端和可选的追踪记录器由调用方管理。构造函数只准备生产者，需另行运行 `Work` 才会转发到期任务并消费票据。

`Publish(ctx, "job-42", "tea")` 接受 1 至 4096 字节的 UTF-8 值。调用方指定的任务 ID 最长 64 个字符，首字符为英文字母或数字，后续可加点、下划线或连字符。格式不符返回 `ErrInvalid`，同一 ID 改投其他值返回 `ErrConflict`。`Result` 在结果写入前返回 `ErrNotFound`，成功后返回 `tea`。`New` 创建的服务不会自动清除结果键，结果的生命周期和成功任务的 24 小时去重窗口分开管理。

`NewExclusive` 需要 Redis 7 及以上的单组独占票据流。`Retention.Success` 和 `Retention.Result` 分别从成功记录完成、首次写入结果开始计时。零值分别选用 24 和 48 小时，非零值必须是整毫秒，成功记录至少保留 5 秒，结果保留期不得更短。不合规时可用 `errors.Is(err, ErrInvalid)` 识别。历史结果不自动过期。

任一记录仍在时，同值重投不会重新执行，异值冲突。结果过期后查询返回 `ErrNotFound`，两种记录均到期才能复用 ID。切换前核对[权限、前缀和清理步骤](../../services/queue.md#字符串任务的可选保留策略)。

`Schedule(ctx, rule, false)` 按 UTC 等待未来的调度时刻。传 `true` 或调用 `ScheduleOnce` 会先校验规则，然后立即触发当前 UTC 秒，即使这一秒不匹配规则。`ScheduleOnce` 返回 `tick:<Unix 秒>`，可据此查询结果 `scheduled`。参见[创建并处理第一个任务](../../services/queue.md#创建并处理第一个任务)。

~~~text
var ErrConflict error
var ErrInvalid error
var ErrNotFound error

func New(client *github.com/redis/go-redis/v9.Client, prefix string, rec *telemetry.Recorder) (*Tasks, error)

func NewExclusive(client *github.com/redis/go-redis/v9.Client, prefix string, rec *telemetry.Recorder, retention Retention) (*Tasks, error)

type Retention struct
    field Retention.Result time.Duration
    field Retention.Success time.Duration

type Tasks struct
    func (*Tasks).Publish(ctx context.Context, id string, value string) error
    func (*Tasks).Result(ctx context.Context, id string) (string, error)
    func (*Tasks).Schedule(ctx context.Context, rule string, once bool) error
    func (*Tasks).ScheduleOnce(ctx context.Context, rule string) (string, error)
    func (*Tasks).Work(ctx context.Context) error
~~~
