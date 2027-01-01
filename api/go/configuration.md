# 配置与容器

[API 索引](README.md) · [开发手册](../../README.md)

[`config`](#config) · [`configcenter`](#configcenter) · [`config/provider`](#configprovider) · [`di`](#di)

## config

`github.com/hyperf/hf/config` · [源码](https://github.com/hyperf/hf/tree/main/config)

`New` 复制初始配置树。`Get("mailer.limit", 3)` 在路径缺失时返回 3，键已存在且值为 `nil` 时返回 `nil`。`Set` 可以沿点分路径创建或替换节点，`*` 表示更新已有子项。`Has` 先查根层字面键再查路径，把 `*` 当作普通字符。`Get` 总按路径读取，应优先用嵌套映射表示配置。

| 操作 | 规则 |
| --- | --- |
| `ParseProfile` | 只接受单个 UTF-8 JSON 对象，最多 1 MiB，键为小写蛇形命名，同层不能重复。 |
| `LoadProfile` | 在默认值的副本上依次加载 `app.json`、环境文件、已有标量的 `HF_CFG__` 覆盖值和声明的挂载密钥。未指定目录和环境时使用 `config` 和 `local`。两个 JSON 文件都必须存在。 |
| `LoadProfileWithComponents` | 在通用配置和环境文件之间插入可选的 `components/<挂载路径>.json`。用 `CheckMounts` 排查重复、父子路径重叠和保留路径。 |
| `Decode[T]` | 按路径生成结构体快照。每个字段都要导出、单独声明、带唯一的 `config` 标签，并有对应输入。缺少字段、存在未知键、类型或范围不符都会失败。成功解码后调用可选的 `Validate() error`。 |

`CheckMounts` 检查一组配置文件挂载路径。每条路径最多 180 字节、32 段，各段以小写英文字母开头，其余可用小写字母、数字和分隔单词的单个下划线。顶层不得使用 `hf_deployment`、`dependencies`、`http` 或 `shutdown`。同一条路径只能出现一次，`shop` 与 `shop.cache` 也不能一起挂载。

`Decode` 失败时不返回半成品。用 `errors.Is(err, config.ErrInvalidOptions)` 判断配置错误，`errors.As` 取出 `*config.OptionsError` 查看 `Path` 和 `Reason`。`Error` 和 `GoString` 隐藏校验错误原文，`Is` 仍可匹配自定义校验错误。`Set` 不会更新已经注入的快照，变更后需重新解码。详见[环境覆盖与校验](../../core/config.md#按环境覆盖配置)。

`LoadRuntime` 优先读取 `HF_HTTP_ADDR`、`HF_HTTP_MAX_JSON_BYTES` 和 `HF_SHUTDOWN_GRACE`，再读取仓库值，最后分别回退到 `127.0.0.1:19503`、1 MiB 和 3 秒。传入 `nil` 查询函数可忽略环境变量。`ValidateHTTPAddr` 检查主机和数字端口的格式，不发起 DNS 查询。

`HTTPTimeouts` 默认返回读 30 秒、写 60 秒、空闲 90 秒，显式为零可关闭对应限制。`DrainDelay` 在未启用 `hf_deployment` 时返回零，启用后要求摘流等待时间非负，且加上两段停机宽限期后仍小于总停机时间。

~~~text
var ErrInvalidOptions error

func CheckMounts(mounts ...string) error
func Decode[T any](r *Repository, path string) (options *T, err error)
func LoadProfile(defaults map[string]any, dir string, env string, lookup func(string) (string, bool)) (map[string]any, error)
func LoadProfileWithComponents(defaults map[string]any, dir string, env string, lookup func(string) (string, bool), mounts ...string) (map[string]any, error)
func LoadRuntime(r *Repository, lookup func(string) (string, bool)) (Runtime, error)
func New(initial map[string]any) *Repository
func ParseProfile(b []byte) (map[string]any, error)
func ValidateHTTPAddr(addr string) error

type OptionsError struct
    field OptionsError.Path string
    field OptionsError.Reason string
    func (*OptionsError).Error() string
    func (*OptionsError).GoString() string
    func (*OptionsError).Is(target error) bool

type Repository struct
    func (*Repository).DrainDelay(grace time.Duration) (time.Duration, error)
    func (*Repository).Get(key string, fallback any) any
    func (*Repository).HTTPTimeouts() (read time.Duration, write time.Duration, idle time.Duration, err error)
    func (*Repository).Has(key string) bool
    func (*Repository).Set(key string, value any)

type Runtime struct
    field Runtime.HTTPAddr string
    field Runtime.MaxJSONBytes int
    field Runtime.ShutdownGrace time.Duration
~~~

## configcenter

`github.com/hyperf/hf/configcenter` · [源码](https://github.com/hyperf/hf/tree/main/configcenter)

每个 `Center` 管理一个配置源。`New` 只保留当前版本，`NewWithHistory` 在内存中保留含当前版本在内的 2 至 64 个不同版本。启用历史时，单份内容最多 4 MiB，版本号非空且不超过 4096 字节。可用 `SourceFunc` 将自定义读取函数适配为 `Source`。

`Refresh` 串行拉取和应用配置，只有新版本被 `apply` 接受才返回 `true`。回调应先校验，再一次性替换应用状态，失败时保留原值。回调中可读 `Current`、`Versions`、`Pinned`，不要重入同一实例的刷新、回滚或恢复操作。`Run` 立即刷新一次，此后每次尝试结束再等一个正的 `interval`。失败时通知可选的 `onError` 并继续重试，重复启动轮询返回 `ErrRunning`。

`Current` 返回副本，首次成功前第二个返回值为 `false`。`Status` 同时取得当前版本排在首位的版本列表和固定状态。例如当前为 `v3`，调用 `Rollback(ctx, "v3", "v2")` 成功后会固定本机的 `v2`，普通刷新暂停。`Resume(ctx, "v2")` 重新取源，失败时仍固定原版本。重启会丢失历史和固定状态。预期版本不符或已保留的版本号对应不同内容时返回 `ErrConflict`，找不到回滚目标时返回 `ErrNotFound`。

| 配置源 | `Fetch` 与配套操作 |
| --- | --- |
| `File` | 读取可信路径的常规文件，按内容确定版本。`WriteFile` 用同目录临时文件和原子重命名替换内容，需由调用方校验数据并协调并发写入。 |
| `Apollo` | 指定 `AppID`、`Cluster` 和 `Namespace`。`Wait` 每次只做一次长轮询，从 `-1` 开始，配置被接受后再推进通知游标。 |
| `Nacos` | `URL` 填不含 `/nacos` 的服务根地址，`DataID` 和 `Group` 必填，`Tenant` 可选。返回原始内容。 |
| `ZooKeeper` | 默认路径为 `/conf`。调用方提供的 `Get` 须在同一次读取中取得 JSON 和非负的 `mzxid`，并自行管理会话。 |
| `Etcd` | 通过 v3 HTTP 网关读取 `Key`。`Prefix` 单次最多取 1000 个键，拒绝截断结果。`Grant` 按正秒数申请租约，`Put` 传入租约 ID，传零表示持久写入，`Revoke` 撤销非零租约。写入超时后先核对服务端结果。 |

HTTP 配置源借用客户端，不跟随重定向。常规请求上限为 10 秒，`Apollo.Wait` 为 65 秒，响应体最多 4 MiB。参数或响应无效时可检查 `ErrInvalid`。

当前主线中，无条件读取收到 HTTP 304 会返回 `ErrInvalid`，此时 `Resume` 仍保持固定。Apollo 用已接受的 releaseKey 发起条件读取时，304 确认当前内容仍有效，恢复可解除固定且不重复执行回调。`Apollo.Wait` 收到 304 只表示没有新通知，游标不变。

[动态更新业务配置](../../core/config.md#动态更新业务配置)演示了如何在回调中校验候选并一次替换仓库子树。提交前取消会阻止尚未开始的回调。回调已成功时，即使此时上下文被取消，中心也会记录该版本。

### 版本管理与更新

~~~text
var ErrConflict error
var ErrInvalid error
var ErrNotFound error
var ErrRunning error

func New(source Source, apply func(context.Context, Snapshot) error) (*Center, error)
func NewWithHistory(source Source, apply func(context.Context, Snapshot) error, limit int) (*Center, error)

type Center struct
    func (*Center).Current() (Snapshot, bool)
    func (*Center).Pinned() bool
    func (*Center).Refresh(ctx context.Context) (bool, error)
    func (*Center).Resume(ctx context.Context, expectedVersion string) error
    func (*Center).Rollback(ctx context.Context, expectedVersion string, targetVersion string) error
    func (*Center).Run(ctx context.Context, interval time.Duration, onError func(error)) error
    func (*Center).RunApollo(ctx context.Context, retry time.Duration, onError func(error)) error
    func (*Center).Status() ([]string, bool)
    func (*Center).Versions() []string

type Snapshot struct
    field Snapshot.Data []byte
    field Snapshot.Version string

type Source interface{Fetch(context.Context) (Snapshot, error)}

type SourceFunc func(context.Context) (Snapshot, error)
    func (SourceFunc).Fetch(ctx context.Context) (Snapshot, error)
~~~

### etcd 前缀读取

`e.Prefix(ctx, "/shop/")` 通过 v3 HTTP 网关一次读取同一修订点下的所有匹配项，返回以完整键为索引的 `map[string]Snapshot`。前缀按字节匹配，末尾的斜杠能把 `/shopping` 排除在外。每项的 `Version` 是该键的 `mod_revision`。`Prefix` 使用传入的前缀，单键读取 `Fetch` 才使用 `e.Key`。

- 完整的空范围返回空映射和 `nil` 错误。是否允许某个键缺失，由应用决定。
- 空前缀、响应体超过 4 MiB、`more=true`、返回了前缀外的键或缺少键修订号，均返回 `nil, ErrInvalid`。当前主线也拒绝超过 1000 行、重复键，以及提供了 `count` 但它无效或与实际行数不符的响应。网关可以省略 `count`。先检查完整范围，再筛选业务键，未选中的键也占用额度。
- 超限时可以缩小前缀或把需共同发布的配置放在一个键中。拆成多次读取可能跨越修订点。

把同一前缀下的多个字段一起交给 `Center` 时，用 [`SourceFunc` 映射选中的键](../../core/config.md#从-etcd-前缀更新业务配置)，按映射后的内容生成版本。只需一个键时，直接把 `Etcd` 传给 `New` 或 `NewWithHistory`。

### Apollo 长轮询

当前主线的 [`Center.RunApollo`](../../core/config.md#等待-apollo-配置变更) 只用于直接传给中心的单个 `Apollo` 或非空 `*Apollo`。它与 `Run` 共用同一个运行标记，同时启动第二个循环会返回 `ErrRunning`。应用持有客户端，运行期间不要修改源或客户端。

配置源类型不匹配、`retry <= 0`、应用或命名空间标识不合要求、服务 URL 未通过格式检查时，调用会直接返回 `ErrInvalid`。URL 必须使用 HTTP 或 HTTPS，包含主机名，且不带用户信息、查询参数或片段。通过格式检查只说明可以尝试请求。建连时才发现的端口错误和其他网络错误会进入重试流程。

每次启动先刷新配置，成功后用通知 ID `-1` 开始等待。等待期间可手动刷新或回退。收到更大的通知 ID 后，中心串行检查固定状态并用最新接受的 releaseKey 读取配置。通知 ID 决定下一次等待的起点，releaseKey 标识本地已接受的配置。

| 结果 | 通知 ID 与配置版本 |
| --- | --- |
| 新版本通过回调 | 记录版本，推进通知 ID |
| 条件读取返回 304，或版本和内容均相同 | 保留版本，推进通知 ID，不重复调用回调 |
| 等待返回 304、重复 ID 或其他命名空间的通知 | 两者不变，不读配置 |
| 拉取失败、同版本内容冲突或回调拒绝 | 两者不变，重试时沿用旧通知 ID |
| 等待期间回退，处理通知时仍固定 | 不确认通知，也不读取配置。`Resume` 成功后继续等待 |

出错时同步调用可选的 `onError`，回调应及时返回。错误、无新通知或本地固定时，循环等待 `retry` 再尝试。取消上下文可中断请求和重试等待，退出时返回 `ctx.Err()`。应用回调也要响应取消。

### 组合多份 JSON 对象

当前主线可用 `GroupJSON` 构造一个 [具名组合源](../../core/config.md#一起应用多份-json-配置)。至少传入一个 `JSONPart`。别名区分大小写，匹配 `^[A-Za-z][A-Za-z0-9_-]*$`。空集合、重复或非法别名、空源均返回 `ErrInvalid`。构造时复制分区列表，客户端仍由调用方管理。

每次 `Fetch` 按别名的字节顺序串行全量读取，使用同一个上下文。每个分区都要返回一个有效的 UTF-8 JSON 对象。对象无效或总输出超过 4 MiB 时返回 `ErrInvalid`，包含外层花括号、别名和标点在内恰好 4 MiB 可用。子源报错时立即停止，不返回部分数据。不会把整组版本当成 Apollo 的 releaseKey。

版本取最终 JSON 字节的 SHA-256 小写十六进制摘要。交换参数顺序或只改子版本号不会触发更新。子源返回的原始对象字节会保留，内部空白或键顺序改变可能产生新版本。组合时保留大整数、字符串和带点的字面键。若使用 `config.ParseProfile` 挂载，整份结果还须满足配置档的 1 MiB、深度和键名约束。带点的键需由应用显式映射。

~~~text
func GroupJSON(parts ...JSONPart) (Source, error)

type JSONPart struct
    field JSONPart.Name string
    field JSONPart.Source Source
~~~

### 文件与远端来源

~~~text
func WriteFile(path string, data []byte) error

type Apollo struct
    field Apollo.AppID string
    field Apollo.Client *net/http.Client
    field Apollo.Cluster string
    field Apollo.IP string
    field Apollo.Namespace string
    field Apollo.URL string
    func (Apollo).Fetch(ctx context.Context) (Snapshot, error)
    func (Apollo).Wait(ctx context.Context, after int64) (int64, error)

type Etcd struct
    field Etcd.Client *net/http.Client
    field Etcd.Key string
    field Etcd.URL string
    func (Etcd).Fetch(ctx context.Context) (Snapshot, error)
    func (Etcd).Grant(ctx context.Context, seconds int64) (int64, error)
    func (Etcd).Prefix(ctx context.Context, prefix string) (map[string]Snapshot, error)
    func (Etcd).Put(ctx context.Context, data []byte, lease int64) error
    func (Etcd).Revoke(ctx context.Context, lease int64) error

type File struct
    field File.Path string
    func (File).Fetch(ctx context.Context) (Snapshot, error)

type Nacos struct
    field Nacos.Client *net/http.Client
    field Nacos.DataID string
    field Nacos.Group string
    field Nacos.Tenant string
    field Nacos.URL string
    func (Nacos).Fetch(ctx context.Context) (Snapshot, error)

type ZooKeeper struct
    field ZooKeeper.Get func(ctx context.Context, path string) (data []byte, mzxid int64, err error)
    field ZooKeeper.Path string
    func (ZooKeeper).Fetch(ctx context.Context) (Snapshot, error)
~~~

## config/provider

`github.com/hyperf/hf/config/provider` · [源码](https://github.com/hyperf/hf/tree/main/config/provider)

默认包名是 `provider`。同时使用配置提供器和其他服务提供器时，可用 `configprovider` 作为导入别名。[`di.Provider`](#di) 用于注册服务，配置装配由本包完成。

合并组件默认值时，`Merge` 递归合并映射，顺序追加列表，把同名标量收集成列表。例如两个提供器分别给 `port` 填入 80 和 81，结果是含两个值的列表。输入映射和切片不会被改写，数值索引应使用 `[]any`。`LoadProviders` 按顺序调用非空提供器再合并，重复登记会重复调用，panic 会向上传播。

[应用配置装配](../../core/config.md#选择配置提供器)用 `Assemble` 合并命名的 `Source`，或用 `AssembleContext` 加载支持取消的 `Component`。两者都拒绝顶层的 `dependencies`、`listeners`、`commands`、`aspects`、`annotations` 和 `publish`。`AssembleContext` 先检查名称唯一、加载函数和挂载路径，再按参数顺序加载。`Path` 留空表示根层，非空时用 `ValidMount` 核对点分路径，例如 `shop.cache`。加载失败不返回部分配置，错误文本隐藏提供器的原始消息，仍可用 `errors.Is` 或 `errors.As` 检查原因。

`ValidMount` 只接受非空路径，最多 32 段，分段语法与 [`config.CheckMounts`](#config) 相同。它单独检查一个提供器的挂载位置，拒绝上面六个可执行配置键作为首段。例如 `provider.ValidMount("http.api")` 返回 `true`，而 `config.CheckMounts("http.api")` 因 `http` 是配置文件保留路径而返回错误。

单独调用 `Merge` 时，根层 `dependencies` 有专门的选择规则。普通字符串定义由后者覆盖，`NewPriorityDefinition` 创建的候选优先于普通字符串。`PriorityDefinition.Merge` 保留每个候选的最高优先级和首次登记顺序。`GetDefinition` 选最高分，同分选首次登记较晚的候选。`GetDependencies` 返回独立的优先级表。

~~~text
func Assemble(sources ...Source) (map[string]any, error)
func AssembleContext(ctx context.Context, components ...Component) (map[string]any, error)
func LoadProviders(providers ...func() map[string]any) (map[string]any, error)
func Merge(configs ...map[string]any) (map[string]any, error)
func NewPriorityDefinition(class string, priority int) PriorityDefinition
func ValidMount(path string) bool

type Component struct
    field Component.Load func(context.Context) (map[string]any, error)
    field Component.Name string
    field Component.Path string

type PriorityDefinition struct
    func (PriorityDefinition).GetDefinition() string
    func (PriorityDefinition).GetDependencies() map[string]int
    func (PriorityDefinition).Merge(other PriorityDefinition) PriorityDefinition

type Source struct
    field Source.Load func() map[string]any
    field Source.Name string
~~~

## di

`github.com/hyperf/hf/di` · [源码](https://github.com/hyperf/hf/tree/main/di)

在 `Build` 的提供器中用 `Provide` 为每种服务类型登记一个构造函数。注册完成后，容器会冻结定义并在启动期间创建共享实例。重复绑定、缺少依赖、构造循环和返回空服务都会导致装配失败。选择[对象的有效期](../../core/di.md#选择对象的有效期)时，先确定哪些调用需要共享同一次创建的结果。

| 需求 | 用法与边界 |
| --- | --- |
| 共享已有实例 | `Get[T]` 取共享值。`Bind[I, T]` 让非空接口 `I` 与实现 `T` 共用实例和清理函数。 |
| 为接口单独创建实例 | `BindSeparate[I, T]` 复用构造函数，按接口和实现各创建一次。两者通过 `Get` 取得的依赖仍共享。 |
| 每次重新构造 | 启动结束后调用 `Make[T]`，只重新构造所请求的根服务。临时资源由调用方释放。 |
| 首次使用时创建 | `NewLazy` 的首次 `Get` 会缓存结果，包括初始化错误，工厂不能递归调用自身的 `Get`。所有使用者退出后调用 `Lazy.Close`，此后取值返回 `ErrLazyClosed`。 |
| 每次请求独立 | `NewScoped` 按工厂实例和作用域缓存首次结果，包括错误。首次 `Get(ctx)` 的上下文传给构造函数，取消其他等待者只中断各自的等待。 |

`ProvideResource` 允许构造函数同时返回清理函数，初始化失败但仍需清理时也要返回它。`Container.Own` 只在启动期间接受登记。若通过 `Make` 在启动后创建带清理函数的托管资源，框架会立即清理并返回含 `ErrResourceScope` 的错误。启动失败或执行 `Container.Close` 时，资源按获取的逆序释放，重复关闭只清理一次。

`WithScope` 即使在已有作用域内也会创建独立作用域。嵌套构造时沿用工厂传入的上下文，缺少作用域、已关闭或循环等待分别返回 `ErrNoScope`、`ErrScopeClosed`、`ErrScopeCycle`。作用域所有者等使用者退出后调用 `Scope.Close`，它会取消上下文、等待构造完成并逆序释放资源。构造和清理回调不能关闭自己的作用域。

~~~text
var ErrLazyClosed error
var ErrNoScope error
var ErrResourceScope error
var ErrScopeClosed error
var ErrScopeCycle error

func BindSeparate[I, T any](r *Registry) error
func Bind[I, T any](r *Registry) error
func Build(providers ...Provider) (*Container, error)
func Get[T any](c *Container) (T, error)
func Make[T any](c *Container) (T, error)
func NewLazy[T any](f func() (T, func() error, error)) *Lazy[T]
func NewScoped[T any](factory func(context.Context) (T, func() error, error)) *Scoped[T]
func ProvideResource[T any](r *Registry, open func(*Container) (T, func() error, error)) error
func Provide[T any](r *Registry, f func(*Container) (T, error)) error
func WithScope(parent context.Context) (context.Context, *Scope)

type Container struct
    func (*Container).Close() error
    func (*Container).Own(release func() error) error

type Lazy[T any] struct
    func (*Lazy[T]).Close() error
    func (*Lazy[T]).Get() (T, error)

type Provider func(*Registry) error

type Registry struct

type Scope struct
    func (*Scope).Close() error

type Scoped[T any] struct
    func (*Scoped[T]).Get(ctx context.Context) (T, error)
~~~
