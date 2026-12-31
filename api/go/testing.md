# 应用测试

[API 索引](README.md) · [开发手册](../../README.md)

[`hftest`](#hftest) · [`hftest/fake`](#hftestfake) · [`hftest/factory`](#hftestfactory)

## hftest

`github.com/hyperf/hf/hftest` · [源码](https://github.com/hyperf/hf/tree/main/hftest)

在测试中用 `New(t, wired.Build)` 构建一次应用，测试结束由 `t.Cleanup` 关闭。`App()` 只借用应用，退出测试前须等待并发调用结束。`Call` 接受完整命令名，后续实参按原样传入。

`Do` 直接处理入站请求并关闭原请求体，每次调用都要新建请求。`JSON` 接受本地路径，传入 `nil` 会编码为 `null`。构造请求失败才作为调用错误返回，HTTP 422 等业务结果仍保存在记录器里。

用 `AssertStatus` 检查状态码，`AssertFieldError` 同时检查 422、字段路径和规则码。`DecodeJSON[T]` 不消耗记录器内容。`AssertCount` 忽略排序和分页，租户及软删除条件须显式加入查询。参见[应用测试](../../quick-start/testing.md)。

~~~text
func AssertCount[T any](t testing.TB, db database.Executor, repo database.Repository[T], q database.Query, want int64)
func AssertFieldError(t testing.TB, r *net/http/httptest.ResponseRecorder, field string, code string)
func AssertStatus(t testing.TB, r *net/http/httptest.ResponseRecorder, want int)
func DecodeJSON[T any](r *net/http/httptest.ResponseRecorder) (T, error)
func New(t testing.TB, build func() (*kernel.App, error)) *Client

type Client struct
    func (*Client).App() *kernel.App
    func (*Client).Call(ctx context.Context, name string, args ...string) (string, error)
    func (*Client).Do(r *net/http.Request) *net/http/httptest.ResponseRecorder
    func (*Client).JSON(ctx context.Context, method string, target string, body any) (*net/http/httptest.ResponseRecorder, error)
~~~

## hftest/fake

`github.com/hyperf/hf/hftest/fake` · [源码](https://github.com/hyperf/hf/tree/main/hftest/fake)

每个测试单独创建替身，显式传给待测代码。已有应用的依赖不会自动替换。以下记录器可并发使用，适合验证失败后的第二次调用是否发生。

| 替身 | 设置与核对 |
| --- | --- |
| `NewTransport` | 将返回值设为 `http.Client.Transport`。`Expect` 按方法和完整 URL 精确匹配，查询顺序和转义也要一致。`Reply` 只设传输错误或提供 200–599 的响应。`RoundTrip` 关闭请求体，取消、读取失败或超过 1 MiB 不消耗预设。`Calls` 含失败记录，避免打印敏感头和正文。 |
| `NewPublisher` | 按顺序传入错误或 `nil`。没有预设时，`Publish` 接受任意次有效调用。`Attempts` 包含取消和无效消息，它们不消耗预设。`Published` 只列出成功消息，相同 ID 也逐次记录。 |
| `NewEvents` | 为不重复的非空名称注册监听器，将 `Bus()` 注入应用。`Count` 返回送达次数和是否已登记。前序监听器中断传播时不会计数，也不保存载荷。 |

HTTP 和队列替身都应在测试末尾调用 `Verify` 核对是否有预设未使用或调用超出预期。未匹配的请求或耗尽预设后的额外调用可用 `errors.Is(err, fake.ErrUnexpectedCall)` 识别。参见[验证出站请求和通知](../../quick-start/testing.md#验证出站请求和通知)。

### 出站请求

~~~text
var ErrUnexpectedCall error

func NewTransport() *Transport

type HTTPCall struct
    field HTTPCall.Body []byte
    field HTTPCall.Err error
    field HTTPCall.Header net/http.Header
    field HTTPCall.Method string
    field HTTPCall.Status int
    field HTTPCall.URL string

type Reply struct
    field Reply.Body []byte
    field Reply.Err error
    field Reply.Header net/http.Header
    field Reply.Status int

type Transport struct
    func (*Transport).Calls() []HTTPCall
    func (*Transport).Expect(method string, target string, replies ...Reply) error
    func (*Transport).RoundTrip(r *net/http.Request) (*net/http.Response, error)
    func (*Transport).Verify() error
~~~

### 消息与事件

~~~text
func NewEvents(names ...string) (*Events, error)
func NewPublisher(results ...error) *Publisher

type Events struct
    func (*Events).Bus() *event.NamedDispatcher
    func (*Events).Count(name string) (int, bool)

type PublishAttempt struct
    field PublishAttempt.Err error
    field PublishAttempt.Message queue.Message

type Publisher struct
    func (*Publisher).Attempts() []PublishAttempt
    func (*Publisher).Publish(ctx context.Context, m queue.Message) error
    func (*Publisher).Published() []queue.Message
    func (*Publisher).Verify() error
~~~

## hftest/factory

`github.com/hyperf/hf/hftest/factory` · [源码](https://github.com/hyperf/hf/tree/main/hftest/factory)

用 `New` 提供按序号构造测试行的函数，`State` 返回追加了修改步骤的新工厂，已有工厂不受影响。`Make` 和 `MakeMany` 只构造数据。例如 `MakeMany(100, 3)` 依次使用序号 100、101、102。数量为负或序号将溢出时，在运行任何回调前返回错误。需要独立的切片、映射或指针时，应在构造函数中逐行分配。

[批量写入](../../data/orm.md#在测试中批量创建商品)用 `CreateMany`，把[外层事务](database.md#databasetransaction)的 `tx.Nested` 或 SQL Server 的 `tx.NestedSQLServer` 作为保存点函数。整个批次共用一个保存点，空批次直接成功。写入出错或逐行检查发现取消时立即停止，不重试。用 `errors.As` 提取 `*RowError`，`Row` 从 1 开始计数，上例的第 2 行对应序号 101。`Error()` 包含行号和失败原因，`Unwrap` 保留底层错误。保存点自身的错误没有行号，外层事务的最终结果仍由调用者核对。

~~~text
func CreateMany[T any](ctx context.Context, save Savepoint, rows []T, create func(context.Context, *database/transaction.Scope, T) error) error
func New[T any](build func(seq uint64) T) Factory[T]

type Factory[T any] struct
    func (Factory[T]).Make(seq uint64) T
    func (Factory[T]).MakeMany(first uint64, n int) ([]T, error)
    func (Factory[T]).State(change func(*T)) Factory[T]

type RowError struct
    field RowError.Err error
    field RowError.Row int
    func (*RowError).Error() string
    func (*RowError).Unwrap() error

type Savepoint func(context.Context, func(*database/transaction.Scope) error) error
~~~
