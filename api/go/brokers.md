# 消息代理

[API 索引](README.md) · [开发手册](../../README.md)

[`components/queue`](#componentsqueue) · [`queue/redisstream`](#queueredisstream) · [`queue/rabbit`](#queuerabbit) · [`queue/kafka`](#queuekafka) · [`queue/nats`](#queuenats) · [`queue/nsq`](#queuensq)

## components/queue

`github.com/hyperf/hf/components/queue` · [源码](https://github.com/hyperf/hf/tree/main/components/queue)

在应用中装配 Redis Streams 时，`Registry()` 提供一个新的任务注册表。`ConfigProvider()` 和 `HFConfigTemplate` 提供相同的 `queue` 默认配置，消费组为 `registry`，接管等待时间为 `30s`。

`Open` 读取 `redis.prefix`，将流名设为前缀加 `:registry|stream`。传入的 `Options` 必须包含非空组名和至少 100 毫秒的 `Idle`。例如前缀为 `shop` 时，消费者应连接 `shop:registry|stream`。返回的清理函数关闭驱动，Redis 客户端仍由提供方管理。参见[选择对应的消费者](../../services/queue.md#选择对应的消费者)。

~~~text
const HFConfigTemplate untyped string = "{\"group\":\"registry\",\"idle\":\"30s\"}"

func ConfigProvider() map[string]any
func Open(client *github.com/redis/go-redis/v9.Client, cfg *config.Repository, opts *Options) (*queue/redisstream.Driver, func() error, error)
func Registry() *queue.Registry

type Options struct
    field Options.Group string config:"group"
    field Options.Idle time.Duration config:"idle"
~~~

## queue/redisstream

`github.com/hyperf/hf/queue/redisstream` · [源码](https://github.com/hyperf/hf/tree/main/queue/redisstream)

使用 Redis 6.2 或更高版本。`New` 借用客户端，要求非空流名和消费组。`Idle` 决定未确认消息多久可被接管，默认 30 秒，最小 100 毫秒，按整毫秒计算。`Publish` 将编码后的消息写入流的 `message` 字段。

`Consume` 从位置 `0` 创建缺失的组，优先尝试接管超时消息，再读取新消息。处理期间自动续租，超时或所有权转移时可通过 `errors.Is(err, redisstream.ErrLost)` 判断。此时旧消费者不能再确认消息。即使停机信号已到，处理器成功返回后驱动仍会尝试确认。

`NewExclusiveWithCleanup` 适用于 Redis 7 及以上的专属流。它在领取任务前检查额外权限。正常退出时，仅当本消费者没有待确认项才注销。若退出清理失败，`Consume` 会同时保留消费错误和清理错误，收到取消信号后仍要检查其他原因。进程强退后的遗留需另行核对。

普通驱动确认后保留流条目。仅当流专属于一个组且无需归档时才用 `NewExclusive`，确认成功且当时只有一个组时会删除条目。同组可有多个消费者，每个驱动只运行一个消费循环。先取消消费并等待返回，再调用 `Close`。参见 [Redis Streams 接管与切主](../../services/queue.md#redis-streams-接管与切主)。

~~~text
var ErrLost error

func New(c Config) (*Driver, error)
func NewExclusive(c Config) (*Driver, error)
func NewExclusiveWithCleanup(c Config) (*Driver, error)

type Config struct
    field Config.Client github.com/redis/go-redis/v9.UniversalClient
    field Config.Group string
    field Config.Idle time.Duration
    field Config.Stream string

type Driver struct
    func (*Driver).Close() error
    func (*Driver).Consume(ctx context.Context, h queue.Handler) error
    func (*Driver).Publish(ctx context.Context, m queue.Message) error
~~~

## queue/rabbit

`github.com/hyperf/hf/queue/rabbit` · [源码](https://github.com/hyperf/hf/tree/main/queue/rabbit)

使用 `queue.Message` 收发任务时，`New` 会声明持久队列，路由键留空时用队列名。`Driver.Publish` 首次发送时另建连接，开启强制路由和发布确认。`Consume` 一次处理一条，失败时重新入队并退出。用 `NewWithDeadLetter` 指定另一个队列后，损坏的消息和永久失败会转入死信队列，消费继续。已有源队列的声明参数必须匹配。

向现有系统[发送原始 AMQP 消息](../../services/queue.md#向已有-rabbitmq-交换机发布原始消息)时，使用 `NewPublisher` 和 `Publisher.Publish`，直接传路由键和 `amqp.Publishing`。空交换机名表示默认交换机。

| 选项 | 生效条件与结果 |
| --- | --- |
| `Confirm`、`Mandatory` | 默认成功只表示客户端写出。开启确认后等待代理应答，同时开启强制路由时，退回的消息报告 `ErrUnroutable`。两者都不能证明消费完成。 |
| `DeclareDurableTopic` | `NewPublisherWithOptions` 可声明具名的持久 topic 交换机。队列和绑定需另行配置。 |
| `ReuseChannel` | 仅在两个确认相关选项均关闭时可用。代理错误可能延后到达，此后遇到 `queue.ErrClosed` 应新建发布器。 |
| `CloseTimeout` | 发布器空闲关闭默认最多等 5 秒。要发完已有消息，先等发送返回再调用 `Close`。 |

同一发布器串行写入。发送途中取消会中断连接，原始发布器需要重建。若错误匹配 `queue.ErrPublishUnknown`，消息可能已经投递，按业务 ID 对账后再决定是否补发。

~~~text
var ErrUnroutable error

func New(cfg Config) (*Driver, error)
func NewPublisher(ctx context.Context, cfg PublisherConfig) (*Publisher, error)
func NewPublisherWithOptions(ctx context.Context, cfg PublisherConfig, opts PublisherOptions) (*Publisher, error)
func NewWithDeadLetter(cfg Config, deadQueue string) (*Driver, error)

type Config struct
    field Config.Exchange string
    field Config.Queue string
    field Config.RoutingKey string
    field Config.URL string

type Driver struct
    func (*Driver).Close() error
    func (*Driver).Consume(ctx context.Context, h queue.Handler) error
    func (*Driver).Publish(ctx context.Context, msg queue.Message) error

type Publisher struct
    func (*Publisher).Close() error
    func (*Publisher).Publish(ctx context.Context, routingKey string, msg github.com/rabbitmq/amqp091-go.Publishing) error

type PublisherConfig struct
    field PublisherConfig.Confirm bool
    field PublisherConfig.Exchange string
    field PublisherConfig.Mandatory bool
    field PublisherConfig.URL string

type PublisherOptions struct
    field PublisherOptions.CloseTimeout time.Duration
    field PublisherOptions.DeclareDurableTopic bool
    field PublisherOptions.ReuseChannel bool
~~~

## queue/kafka

`github.com/hyperf/hf/queue/kafka` · [源码](https://github.com/hyperf/hf/tree/main/queue/kafka)

先创建主题。`New` 校验 `Brokers`、`Topic`，首次使用才联系代理。`Publish` 同步等待发布结果，分区键默认取消息 ID。要让同一订单的不同事件进入同一分区，可用并发安全的 `Config.Key` 返回订单号。空键会使发布失败，改变分区数会影响键的映射。

消费时必须指定 `Group`。每次调用都重新加入消费组，从已提交的位置恢复。两种消费方式的差别在于[处理期间能否移交分区](../../services/brokers.md#kafka-分区转移)。

- `Consume` 在处理和提交当前记录后才放行本地再均衡回调。
- `ConsumeRebalancing` 允许处理期间移交。分区被撤销时取消处理器上下文，迟到的成功结果也不能提交。若返回 `ErrRevoked` 且服务仍在运行，退避后重新调用。

`Close` 会中止消费并关闭生产者。等消费调用返回，再释放处理器依赖的资源。

~~~text
var ErrRevoked error

func New(cfg Config) (*Driver, error)

type Config struct
    field Config.Brokers []string
    field Config.Group string
    field Config.Key func(queue.Message) string
    field Config.Topic string

type Driver struct
    func (*Driver).Close() error
    func (*Driver).Consume(ctx context.Context, h queue.Handler) error
    func (*Driver).ConsumeRebalancing(ctx context.Context, h queue.Handler) error
    func (*Driver).Publish(ctx context.Context, msg queue.Message) error
~~~

## queue/nats

`github.com/hyperf/hf/queue/nats` · [源码](https://github.com/hyperf/hf/tree/main/queue/nats)

先在 JetStream 中准备流和持久消费者，启用显式确认及重投。`New` 按 `Subject` 绑定精确匹配的拉取消费者。`NewFiltered` 要求单个过滤条件与现有配置一致，组名留空表示拉取，填写组名时必须匹配推送消费者的投递组。

`Publish` 发到默认主题，`PublishTo` 允许改用过滤范围内的具体主题，两者都等待 PubAck，最长 5 秒。例如 `orders.*` 接受 `orders.paid`，会在发送前拒绝 `orders.paid.eu`。

`Consume` 逐条处理。成功后同步确认，出错时请求重投并退出本次消费。`Close` 关闭连接，持久消费者继续保留。参见 [JetStream 通配订阅与队列组](../../services/brokers.md#nats-jetstream-通配订阅与队列组)。

~~~text
func New(cfg Config) (*Driver, error)
func NewFiltered(cfg Config, filter string, group string) (*Driver, error)

type Config struct
    field Config.Durable string
    field Config.Options []github.com/nats-io/nats.go.Option
    field Config.Stream string
    field Config.Subject string
    field Config.URL string

type Driver struct
    func (*Driver).Close() error
    func (*Driver).Consume(ctx context.Context, handler queue.Handler) error
    func (*Driver).Publish(ctx context.Context, m queue.Message) error
    func (*Driver).PublishTo(ctx context.Context, subject string, m queue.Message) error
~~~

## queue/nsq

`github.com/hyperf/hf/queue/nsq` · [源码](https://github.com/hyperf/hf/tree/main/queue/nsq)

用 `New` 直连 nsqd，配置 TCP 地址、持久主题和持久 Channel。需要发现多个节点时，`NewWithLookupd` 接受互不重复的 lookupd HTTP 地址，如 `lookup-a:4161`，轮询间隔为 10 毫秒至 5 分钟。调用 `Consume` 才开始订阅，处理成功后完成消息，失败则重新入队并返回错误。

两种方式的 `Publish` 都只向 `Config.Address` 发送。每个驱动一次等待一条确认，排队、建连、发送和回复共用调用方时限，最长 6 秒，拨号和单次写入另有 1 秒上限。收到 `queue.ErrPublishUnknown` 时先核对结果，驱动不会自动换节点补发。取消消费并等待退出后可重复调用 `Close`。参见 [NSQ 多节点发现](../../services/brokers.md#nsq-多节点发现)。

~~~text
func New(cfg Config) (*Driver, error)
func NewWithLookupd(cfg Config, addresses []string, interval time.Duration) (*Driver, error)

type Config struct
    field Config.Address string
    field Config.Channel string
    field Config.Topic string

type Driver struct
    func (*Driver).Close() error
    func (*Driver).Consume(ctx context.Context, handler queue.Handler) error
    func (*Driver).Publish(ctx context.Context, m queue.Message) error
~~~
