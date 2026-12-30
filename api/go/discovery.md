# 服务发现与治理

[API 索引](README.md) · [开发手册](../../README.md)

[`discovery`](#discovery) · [`governance`](#governance)

## discovery

`github.com/hyperf/hf/discovery` · [源码](https://github.com/hyperf/hf/tree/main/discovery)

一个服务使用一个可并发共享的 `Pool`。`New` 默认平滑加权轮询，权重 0 按 1 处理。用 `UseWeightedRandom` 改为加权随机，各实例宜选择不同种子。`NewResilient` 还会按 URL 统计连续失败，达到阈值后暂时摘除该节点。

| 目标 | 调用与结果 |
| --- | --- |
| 更新节点 | `Replace` 整体替换，拒绝重复 URL。`Refresh` 调用 `Resolver.Resolve`，失败时保留上次有效结果。合法的空列表会清空节点池。 |
| 限制旧地址 | `SetMaxSnapshotAge` 从上一次成功更新开始计时，默认 0 表示不限。非空快照达到期限后选址返回 `ErrStaleSnapshot`，无可用节点返回 `ErrNoNodes`。`Len` 仍包括过期或暂时摘除的节点。 |
| 获取并反馈 | `Next` 只选址。需要恢复探测时用 `Acquire`，每次都应调用返回的完成函数。传 `nil` 表示成功，传 `context.Canceled` 表示放弃，依赖故障则传实际错误。 |
| 重试换址 | `AcquireForRetry` 接收上次的 URL，`AcquireWithHistory` 接收本次调用从早到晚的 URL 列表。两种偏好默认关闭。`SetPreferDifferentNodeOnRetry` 尽量避开上一节点，`SetPreferUntriedNodesOnRetry` 优先选未试过的节点，没有候选时可复用已选节点。 |

`Config.Endpoint` 填注册中心的 HTTP(S) 源地址，不带 API 路径。协议默认为 `jsonrpc-http`，HTTP 客户端超时默认 4 秒。`NewConsul` 注册 TCP 健康检查，`NewConsulWithHTTPCheck` 在实例自身地址检查指定路径，例如 `/health/ready`。需要读写 Consul 键值时使用 `GetKV`、`PutKV`，缺键返回 `ErrMissing`。`NewNacos` 使用 HTTP v1 临时实例，注册地址要求 IP，默认组为 `DEFAULT_GROUP`，不接受 Consul 的 `Token`。

`Pool.Watch` 遇到刷新错误就返回。要自动恢复，使用对应客户端的 `Watch`，每个池只挂一个监听器。`Consul.Watch` 使用阻塞查询，客户端超时必须大于 `wait + wait/16`。`Nacos.Watch` 的轮询间隔至少 1 毫秒，连续失败时按 1、2、4、8 倍间隔退避。错误回调同步执行，需尽快返回。

### 注册、注销与解析

监听器就绪后才注册。直接调用 `Register`、`Deregister` 时自行安排生命周期和 Nacos 的 `Heartbeat`。托管单个实例用包级 `RegisterScoped`，需要阻塞到取消或心跳失败时用 `Serve`。托管多个实例用包级 `RegisterGroup`，按传入顺序注册。注册失败时，这两个托管函数都返回 `nil` 和错误，回滚失败的原因也会保留。

| 策略 | 默认使用该策略的包级入口 | 注册回执丢失时 |
| --- | --- | --- |
| `AcknowledgedOnly` | `RegisterScoped`、`Serve`，以及传入包装器或自定义注册中心的 `RegisterGroup` | 无需读取目录。仅撤回收到成功回执的实例，另行核查未确认的写入。 |
| `VerifyOwnership` | 直接传入 `*Consul` 或 `*Nacos` 的 `RegisterGroup`，即使只有一个实例 | 逐个检查键是否已占用再写入。回滚时也核查未收到回执的写入，只有标记仍匹配才注销。 |

显式选择策略前，在应用根目录运行 `GOWORK=off go doc github.com/hyperf/hf/discovery.RegistrationPolicy` 确认依赖提供该类型。两种策略都提供 `RegisterScoped` 和 `RegisterGroup` 方法，例如 `VerifyOwnership.RegisterScoped(ctx, r, v)`。未定义的策略值返回 `ErrInvalid`。策略方法和包级 `RegisterGroup` 会拒绝空组、无效实例或重复 ID，返回 `ErrInvalid`。包级 `RegisterScoped` 仍由注册中心校验实例。

`VerifyOwnership` 要求实现 `OwnershipRegistry`，否则返回 `ErrInvalid`。注册和心跳重注册时保存 `RegistrationMarker(ctx)`，普通注册得到空串。包装器要透传上下文。`RegistrationOwner` 按注册键返回标记和存在状态，确认键不存在时返回 `found=false`。禁用和不健康实例也算占用，目录不完整须报错。查询和注销分两步执行，从注册前到清理及重试结束都要独占注册键。

支持心跳的实例每 5 秒续约。父上下文取消、心跳失败或调用 `Close` 都会触发整组逆序注销，清理使用独立的 3 秒超时。`Done` 在清理结束后关闭。并发调用 `Close` 会等待并返回相同结果，单纯取消视为正常退出，伴随的心跳和注销错误仍会返回。`Serve` 还会返回父上下文的错误。

核验归属时如有实例未能清理，用 `errors.As` 从注册或 `Close` 返回的错误中提取 `*RegistrationCleanupError`。恢复权限后串行调用 `Retry(ctx)`，只对未解决项重查原标记，受传入上下文和 3 秒超时限制。仍失败时保留新错误并核查目录。参见[服务注册与下线](../../services/discovery.md#注册中心配置与下线)。

~~~text
const AcknowledgedOnly RegistrationPolicy = 0
const VerifyOwnership RegistrationPolicy = 1

func RegisterGroup(ctx context.Context, r Registry, instances []Instance) (*Registration, error)
func RegisterScoped(ctx context.Context, r Registry, v Instance) (*Registration, error)
func RegistrationMarker(ctx context.Context) string
func Serve(ctx context.Context, r Registry, v Instance) (err error)

type Instance struct
    field Instance.ID string
    field Instance.Node Node
    field Instance.Service string

type Node struct
    field Node.URL string
    field Node.Weight int

type OwnershipRegistry interface{RegistrationOwner(context.Context, Instance) (marker string, found bool, err error); Registry}

type Registration struct
    func (*Registration).Close() error
    func (*Registration).Done() <-chan struct{}

type RegistrationCleanupError struct
    func (*RegistrationCleanupError).Error() string
    func (*RegistrationCleanupError).Retry(ctx context.Context) error
    func (*RegistrationCleanupError).Unwrap() error

type RegistrationPolicy uint8
    func (RegistrationPolicy).RegisterGroup(ctx context.Context, r Registry, instances []Instance) (*Registration, error)
    func (RegistrationPolicy).RegisterScoped(ctx context.Context, r Registry, v Instance) (*Registration, error)

type Registry interface{Deregister(context.Context, Instance) error; Register(context.Context, Instance) error; Resolver}

type Resolver interface{Resolve(context.Context, string) ([]Node, error)}
~~~

### 注册中心客户端

~~~text
func NewConsul(c Config) (*Consul, error)
func NewConsulWithHTTPCheck(c Config, path string) (*Consul, error)
func NewNacos(c Config) (*Nacos, error)

type Consul struct
    func (*Consul).Deregister(ctx context.Context, v Instance) error
    func (*Consul).GetKV(ctx context.Context, key string) ([]byte, error)
    func (*Consul).PutKV(ctx context.Context, key string, value []byte) error
    func (*Consul).Register(ctx context.Context, v Instance) error
    func (*Consul).RegistrationOwner(ctx context.Context, v Instance) (string, bool, error)
    func (*Consul).Resolve(ctx context.Context, name string) ([]Node, error)
    func (*Consul).Watch(ctx context.Context, service string, pool *Pool, wait time.Duration, onError func(error)) error

type Nacos struct
    func (*Nacos).Deregister(ctx context.Context, v Instance) error
    func (*Nacos).Heartbeat(ctx context.Context, v Instance) error
    func (*Nacos).Register(ctx context.Context, v Instance) error
    func (*Nacos).RegistrationOwner(ctx context.Context, v Instance) (string, bool, error)
    func (*Nacos).Resolve(ctx context.Context, name string) ([]Node, error)
    func (*Nacos).Watch(ctx context.Context, service string, pool *Pool, interval time.Duration, onError func(error)) error
~~~

### 节点选择与故障处理

~~~text
var ErrInvalid error
var ErrMissing error
var ErrNoNodes error
var ErrResponse error
var ErrStaleSnapshot error

func New() *Pool
func NewResilient(threshold int, cooldown time.Duration) (*Pool, error)

type Config struct
    field Config.Client *net/http.Client
    field Config.Endpoint string
    field Config.Group string
    field Config.Namespace string
    field Config.Protocol string
    field Config.Token string

type Pool struct
    func (*Pool).Acquire() (Node, func(error), error)
    func (*Pool).AcquireForRetry(previousURL string) (Node, func(error), error)
    func (*Pool).AcquireWithHistory(attemptedURLs []string) (Node, func(error), error)
    func (*Pool).Len() int
    func (*Pool).Next() (Node, error)
    func (*Pool).Refresh(ctx context.Context, r Resolver, service string) error
    func (*Pool).Replace(nodes []Node) error
    func (*Pool).SetMaxSnapshotAge(age time.Duration) error
    func (*Pool).SetPreferDifferentNodeOnRetry(enabled bool)
    func (*Pool).SetPreferUntriedNodesOnRetry(enabled bool)
    func (*Pool).UseWeightedRandom(seed uint64)
    func (*Pool).Watch(ctx context.Context, r Resolver, service string, interval time.Duration) error
~~~

## governance

`github.com/hyperf/hf/governance` · [源码](https://github.com/hyperf/hf/tree/main/governance)

在单个进程内控制调用频率、重试次数和熔断。用 `NewBucket(rate, burst)` 创建初始满额的令牌桶，按每秒 `rate` 个令牌补充，容量为 `burst`。`Allow` 立即返回能否取得一个令牌。不同调用要共享同一个桶才会共用配额。

`Policy.Do` 先检查熔断器，再为每次实际尝试取令牌。熔断返回 `ErrOpen`，配额不足返回 `ErrLimited`。`Attempts` 包含首次调用，默认一次，最多 100 次。只有显式声明幂等且 `transient(err)` 为真才会重试。所有尝试及等待共享父级截止时间。

`DoWithBackoff` 可按重试序号改变间隔。传 `nil` 使用固定的 `Backoff`，返回负间隔则停止重试。`ExponentialBackoff` 要求初始间隔大于零且不超过上限。例如初始 100 毫秒、上限 300 毫秒，前三次重试依次等 100、200、300 毫秒。

`DoWithBackoff` 的退避受上下文剩余时间限制。取消通知尚未到达时也会检查截止时间。回调需要自行响应取消，详情见[超时后的处理](../../services/governance.md#判断超时后的调用结果)。

`NewBreaker` 统计连续失败的逻辑调用。`NewWindowBreaker` 统计滑动窗口内的失败，中间的成功不会清空记录。`CountsFailure` 可以独立指定哪些错误计入熔断。冷却期结束只放行一个[半开探测](../../services/governance.md#判断半开探测是否有效)，本地未发出请求时不能据此判定依赖已恢复。

~~~text
var ErrLimited error
var ErrOpen error

func ExponentialBackoff(initial time.Duration, maximum time.Duration) (func(int) time.Duration, error)
func NewBreaker(threshold int, cooldown time.Duration) (*Breaker, error)
func NewBucket(rate float64, burst int) (*Bucket, error)
func NewWindowBreaker(threshold int, window time.Duration, cooldown time.Duration) (*Breaker, error)

type Breaker struct

type Bucket struct
    func (*Bucket).Allow() bool

type Policy struct
    field Policy.Attempts int
    field Policy.Backoff time.Duration
    field Policy.Breaker *Breaker
    field Policy.Bucket *Bucket
    field Policy.CountsFailure func(error) bool
    func (Policy).Do(ctx context.Context, idempotent bool, transient func(error) bool, fn func(context.Context, int) error) (err error)
    func (Policy).DoWithBackoff(ctx context.Context, idempotent bool, transient func(error) bool, backoff func(int) time.Duration, fn func(context.Context, int) error) (err error)
~~~
