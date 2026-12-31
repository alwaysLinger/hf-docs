# ORM 与索引

[API 索引](README.md) · [开发手册](../../README.md)

[`orm`](#orm) · [`elasticsearch/projection`](#elasticsearchprojection) · [`elasticsearch`](#elasticsearch) · [`starter/catalog`](#startercatalog)

## orm

`github.com/hyperf/hf/orm` · [源码](https://github.com/hyperf/hf/tree/main/orm)

`New` 在 `database.Repository[T]` 上增加可见范围、事件和关联查询。用 `Options.Key` 取主键，启用[软删除](../../data/orm.md#创建带软删除的模型)时一起提供非主键列名 `DeletedAt`、状态判断 `Deleted` 和设置函数 `Mark`。模型本身不持有连接，共享时回调必须支持并发。

`Find` 默认对已删除的行返回 `sql.ErrNoRows`，`List` 在排序、分页前排除已删除行。可见行逐条触发 `Retrieved`。`WithDeleted` 返回扩大读取范围的副本，不能借此直接更新已删除的行。

写操作要求传入 [`*transaction.Scope`](database.md#databasetransaction)。每次写入使用独立保存点，锁定、写入和回读共用同一次解析得到的主键。`Options.On` 同步接收事件，返回错误可否决操作。仅在写入前的回调中修改非主键字段。写后事件中的值只在回调期间供读取，若需保留切片、指针等引用的数据，请自行复制。

| 操作 | 同步事件与写入行为 |
| --- | --- |
| `Create` | `Saving`、`Creating` → 插入 → `Created`、`Saved` |
| `Update` | `Saving`、`Updating` → 写入所有非主键列，含零值 → `Updated`、`Saved` |
| `Delete` | `Deleting` → 标记 UTC 删除时间或物理删除 → `Deleted` |
| `Restore` | `Restoring` → 清除删除标记并执行保存、更新事件 → `Restored`。只适用于已软删除的行。 |

`Create` 要求实际插入一行。如果 SQLite 的冲突策略忽略插入，方法会返回错误，不触发 `Created` 或 `Saved`。MySQL 将已有字段更新为相同值时，`Update` 返回成功仍可能只影响零行。

设置 `On` 或 `AfterCommit` 后，`Create` 和全量 `Update` 会在保存点内按主键回读映射列，让回调看到数据库实际保存的值。请预留一次额外查询，确保有读取权限，自定义扫描器须为每行分配独立存储。回读失败会撤销本次操作。`Created` 等同步事件发生时，外层事务仍可能回滚。[确认提交](../../data/orm.md#区分已写入和已提交)后才调用 `AfterCommit`，此时回调失败不能撤销提交。

[只更新变更列](../../data/orm.md#只更新变更列)时，`Model.Dirty` 返回按名称排序的变更列，`UpdateDirty` 对比调用方提供的原始快照和编辑结果。例如只改商品标题时，其他人刚修改的分类会保留，同列冲突仍以后写者为准。最终没有变化时会触发 `Saved`，跳过 UPDATE 和提交后的更新通知。

需要跨多次编辑保留差异时，用 `Track(original, clone)` 创建独立的编辑器。`clone` 必须复制每个可变字段，编辑器不能并发共享。

| 操作 | 影响 |
| --- | --- |
| `Original`、`Current`、`Replace` | 读取基线和当前值的副本。编辑副本后调用 `Replace` 暂存整行，校验失败时保留原状态。 |
| `Dirty`、`IsDirty`、`IsClean` | 查看待写入的列值，或判断指定列中是否有变化。不指定列时检查全部列。 |
| `Changes`、`WasChanged` | 查看最近一次同步或成功提交时记录的变化。 |
| `SyncChanges`、`SyncOriginal` | 前者记录差异但保留基线，后者把当前值设为新基线并保留已记录的变化。两者都不写数据库。 |
| `DiscardChanges` | 恢复基线，清空两组差异。 |
| `Save`、`SaveExcept` | 保存变更列，外层提交成功后更新基线。每个编辑器每笔事务只保存一次，等 `Within` 返回后再编辑。`SaveExcept` 的回调执行两次，仅将要延后保存的字段从第二个参数复制到第一个参数。 |

[批量加载关联](../../data/orm.md#批量加载关联)时，`Batch` 把仓储或模型转换成 `Loader`，每批最多 500 个键，每页 500 行。`HasOne` 省略没有结果的键，同一键匹配多行则返回 `ErrCardinality`。`HasMany` 保留加载顺序，未匹配的键得到空切片。`ManyToMany` 根据中间表顺序及重复次数组装结果，跳过缺失或不可见的目标。

只需[按分类统计商品](../../data/orm.md#按分类统计商品)时，用 `WithCount` 或 `WithExists`，没有记录的分类会得到 0 或 `false`。二者遵循软删除可见性，不触发 `Retrieved`。调用方用 `Where` 或 `WhereIn` 显式提供租户等条件。每条语句最多 500 个不同键、999 个绑定参数。字符串键的数据库比较规则应与 Go 相符，多批查询要求一致时使用快照事务。

`JSON[T]` 通过 `Scan` 和 `Value` 在 SQL 与 Go 之间转换。SQL NULL 对应 `Valid=false`，要存 JSON 文档 `null`，请使用可空的 `T` 并设 `Valid=true`。

### 模型与事件

~~~text
const Created Event = "created"
const Creating Event = "creating"
const Deleted Event = "deleted"
const Deleting Event = "deleting"
const Restored Event = "restored"
const Restoring Event = "restoring"
const Retrieved Event = "retrieved"
const Saved Event = "saved"
const Saving Event = "saving"
const Updated Event = "updated"
const Updating Event = "updating"

func New[T any, K comparable](repo database.Repository[T], opt Options[T, K]) (Model[T, K], error)

type Event string

type Model[T any, K comparable] struct
    func (Model[T, K]).Create(ctx context.Context, tx *database/transaction.Scope, v T) error
    func (Model[T, K]).Delete(ctx context.Context, tx *database/transaction.Scope, id K) error
    func (Model[T, K]).Dirty(original T, current T) ([]string, error)
    func (Model[T, K]).Find(ctx context.Context, db database.Executor, id K) (T, error)
    func (Model[T, K]).List(ctx context.Context, db database.Executor, q database.Query) ([]T, error)
    func (Model[T, K]).Restore(ctx context.Context, tx *database/transaction.Scope, id K) error
    func (Model[T, K]).Track(original T, clone func(T) T) (*Tracked[T], error)
    func (Model[T, K]).Update(ctx context.Context, tx *database/transaction.Scope, v T) error
    func (Model[T, K]).UpdateDirty(ctx context.Context, tx *database/transaction.Scope, original T, current T) error
    func (Model[T, K]).WithDeleted() Model[T, K]

type Options[T any, K comparable] struct
    field Options.AfterCommit func(context.Context, Event, T) error
    field Options.Deleted func(T) bool
    field Options.DeletedAt string
    field Options.Key func(T) K
    field Options.Mark func(*T, *time.Time)
    field Options.On func(context.Context, Event, *T) error
~~~

### 字段变更与 JSON

~~~text
type JSON[T any] struct
    field JSON.Data T
    field JSON.Valid bool
    func (*JSON[T]).Scan(src any) error
    func (JSON[T]).Value() (database/sql/driver.Value, error)

type Tracked[T any] struct
    func (*Tracked[T]).Changes() map[string]any
    func (*Tracked[T]).Current() T
    func (*Tracked[T]).Dirty() map[string]any
    func (*Tracked[T]).DiscardChanges()
    func (*Tracked[T]).IsClean(columns ...string) bool
    func (*Tracked[T]).IsDirty(columns ...string) bool
    func (*Tracked[T]).Original() T
    func (*Tracked[T]).Replace(next T) error
    func (*Tracked[T]).Save(ctx context.Context, tx *database/transaction.Scope) error
    func (*Tracked[T]).SaveExcept(ctx context.Context, tx *database/transaction.Scope, keep func(*T, T)) error
    func (*Tracked[T]).SyncChanges(columns ...string)
    func (*Tracked[T]).SyncOriginal()
    func (*Tracked[T]).WasChanged(columns ...string) bool
~~~

### 关联与统计

~~~text
var ErrCardinality error

func Batch[K comparable, T any](db database.Executor, source Lister[T], column string) Loader[K, T]
func HasMany[K comparable, T any](ctx context.Context, keys []K, load Loader[K, T], owner func(T) K) (map[K][]T, error)
func HasOne[K comparable, T any](ctx context.Context, keys []K, load Loader[K, T], owner func(T) K) (map[K]T, error)
func ManyToMany[K, F comparable, P, T any](ctx context.Context, keys []K, pivots Loader[K, P], pair func(P) (K, F), targets Loader[F, T], key func(T) F) (map[K][]T, error)
func WithCount[K RelationKey, T any, ID comparable](ctx context.Context, db database.Executor, m Model[T, ID], q database.Query, column string, keys []K) (map[K]int64, error)
func WithExists[K RelationKey, T any, ID comparable](ctx context.Context, db database.Executor, m Model[T, ID], q database.Query, column string, keys []K) (map[K]bool, error)

type Lister[T any] interface{List(context.Context, database.Executor, database.Query) ([]T, error)}

type Loader[K comparable, T any] func(context.Context, []K) ([]T, error)

type RelationKey interface{~string | ~int | ~int8 | ~int16 | ~int32 | ~int64 | ~uint | ~uint8 | ~uint16 | ~uint32 | ~uint64}
~~~

## elasticsearch/projection

`github.com/hyperf/hf/elasticsearch/projection` · [源码](https://github.com/hyperf/hf/tree/main/elasticsearch/projection)

在[模型写入后同步搜索索引](../../data/orm.md#提交后更新-elasticsearch-索引)时，使用 `projection.Projector{Engine: client, Index: name}`。主线最小随附运行时同时提供投影包和 [`elasticsearch`](#elasticsearch) 客户端。应用负责创建和关闭客户端。

`Projector` 根据模型变更维护搜索索引。提供实现 `Bulk` 的 `Engine` 和目标 `Index`。同一 ID 的 `Version` 从正整数开始递增，删除和恢复也要增加版本。删除时将 `Deleted` 设为真，写入带版本的删除标记，防止晚到的旧消息恢复数据。`hf_deleted` 是保留字段。

`Apply` 立即批量写入，已过期的版本冲突可忽略。其余单项失败可用 `errors.As` 取出 `*Failed` 查看 `Items`，`Failed.Error()` 只报告失败数量，`Unwrap` 返回 `elasticsearch.ErrPartial`，可用 `errors.Is` 匹配。`AfterCommit` 在[事务作用域](database.md#databasetransaction)中登记时就序列化字段，等数据库提交成功才投递。投递失败不会回滚已提交的 SQL，需要可靠重投时应另行保存变更。

`Search` 要求引擎支持查询，会在传入的查询子句上增加过滤条件，排除逻辑删除的文档。`Rebuild` 还要求引擎支持建索引、刷新和切换别名。暂停写入后提供包含删除标记的完整快照，`Index` 作为别名，旧、新物理索引名须与别名互异。切换回执丢失时先核对别名指向，失败不会自动清理索引。

~~~text
type Change struct
    field Change.Deleted bool
    field Change.Fields map[string]any
    field Change.ID string
    field Change.Version int64

type Engine interface{Bulk(context.Context, string, []elasticsearch.Document) ([]elasticsearch.Result, error)}

type Failed struct
    field Failed.Items []elasticsearch.Result
    func (*Failed).Error() string
    func (*Failed).Unwrap() error

type Projector struct
    field Projector.Engine Engine
    field Projector.Index string
    func (Projector).AfterCommit(s *database/transaction.Scope, changes ...Change) error
    func (Projector).Apply(ctx context.Context, changes ...Change) error
    func (Projector).Rebuild(ctx context.Context, old string, next string, mapping encoding/json.RawMessage, changes []Change) error
    func (Projector).Search(ctx context.Context, query encoding/json.RawMessage, size int) ([]elasticsearch.Hit, error)
~~~

## elasticsearch

`github.com/hyperf/hf/elasticsearch` · [源码](https://github.com/hyperf/hf/tree/main/elasticsearch)

`New` 接受可信的 HTTP 或 HTTPS 基础地址，认证和 TLS 可交给调用方提供的 HTTP 客户端。传入 `nil` 时，内部客户端超时 10 秒且不跟随重定向。`Close` 只释放内部客户端的空闲连接。单次响应上限为 16 MiB。

`Create` 接收索引名和映射内容。每次操作只指定一个索引或别名，名称以小写英文字母或数字开头，其余字符还可以包含下划线、点和连字符，最多 255 字节。非法名称返回 `ErrName`。

`Bulk` 按输入顺序写入文档，ID 必须是 1～512 字节的 UTF-8 字符串，`Source` 为 JSON 对象，同一 ID 的外部版本号从正整数开始严格递增。返回 `ErrPartial` 时仍有逐项结果。用 `OK()` 判断成功，用 `Stale()` 识别版本冲突。例如版本 5 已经写入，再发版本 4 会遇到版本冲突。传输错误时结果未知，不能假定整批均未写入。

`Refresh` 检查刷新是否有分片失败。`SwapAlias` 在一次请求中移除旧绑定并把新索引设为写入目标，首次绑定可传空的 `old`。`Search` 接受查询子句和 1～1000 的条数，返回一页命中记录。查询超时或存在失败分片时返回错误。

~~~text
var ErrName error
var ErrPartial error

func New(endpoint string, client *net/http.Client) (*Client, error)

type Client struct
    func (*Client).Bulk(ctx context.Context, index string, docs []Document) ([]Result, error)
    func (*Client).Close()
    func (*Client).Create(ctx context.Context, index string, mapping encoding/json.RawMessage) error
    func (*Client).Refresh(ctx context.Context, index string) error
    func (*Client).Search(ctx context.Context, index string, query encoding/json.RawMessage, size int) ([]Hit, error)
    func (*Client).SwapAlias(ctx context.Context, alias string, old string, next string) error

type Document struct
    field Document.ID string
    field Document.Source encoding/json.RawMessage
    field Document.Version int64

type Hit struct
    field Hit.ID string json:"_id"
    field Hit.Source encoding/json.RawMessage json:"_source"

type Result struct
    field Result.Error *struct{Type string "json:\"type\""} json:"error"
    field Result.ID string json:"_id"
    field Result.Status int json:"status"
    func (Result).OK() bool
    func (Result).Stale() bool
~~~

## starter/catalog

`github.com/hyperf/hf/starter/catalog` · [源码](https://github.com/hyperf/hf/tree/main/starter/catalog)

`New` 借用 MySQL 连接池和可选的缓存，调用方负责释放。传入 `nil` 缓存会直接读库。首次使用时显式执行 `Migrate` 创建 `hf_catalog`，已有表的结构不会被更改。

`Put` 按 ID 创建不可改名的商品。ID 是正的十进制 `uint64` 字符串，`"01"` 不合法。名称必须是有效 UTF-8，不能全为空白，最多 128 个 Unicode 码点。输入无效时返回 `ErrInvalid`。

| 写入情况 | `Put` 的结果 |
| --- | --- |
| 首次成功写入 | `true, nil` |
| 唯一键冲突，已确认回滚，回查同 ID 同名 | `false, nil` |
| 回查同 ID 不同名 | `false, ErrConflict` |
| 提交结果不确定 | 返回错误，不自动重试 |

`Find` 查无商品时返回 `ErrNotFound`。启用缓存后，通过 `Store.Remember` 缓存成功读取的商品 5 分钟，键为 `catalog:v1:` 加 ID。等待缓存填充时用上下文限制等待时间，损坏或 ID 不符的缓存内容会报错。

~~~text
var ErrConflict error
var ErrInvalid error
var ErrNotFound error

func New(db *database/sql.DB, store Store, rec *telemetry.Recorder) (*Catalog, error)

type Catalog struct
    func (*Catalog).Find(ctx context.Context, id string) (Item, error)
    func (*Catalog).Migrate(ctx context.Context) error
    func (*Catalog).Put(ctx context.Context, item Item) (bool, error)

type Item struct
    field Item.ID string json:"id"
    field Item.Name string json:"name"

type Store interface{Remember(context.Context, string, time.Duration, func(context.Context) ([]byte, error)) ([]byte, error)}
~~~
