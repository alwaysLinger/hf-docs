# HTTP 服务与校验

[API 索引](README.md) · [开发手册](../../README.md)

[`web`](#web) · [`validation`](#validation) · [`web/session`](#websession)

## web

`github.com/hyperf/hf/web` · [源码](https://github.com/hyperf/hf/tree/main/web)

用 `NewServer` 组装带输入解析的 HTTP 服务。`Options.Events` 必须提供事件分发器，`MaxJSONBytes` 必须为正数。只需保留原始请求体时可用 `New`。两个入口都会在启动时编译中间件，构造失败要先修正路由或依赖。

| 开发任务 | 入口与边界 |
| --- | --- |
| 组织路由 | `Group` 和 `NamedGroup` 直接拼接前缀，不补斜杠。`NewRouter` 拒绝同方法下有交集的命名路由。`Mount` 返回新的配置，已有全局中间件在外层。`URL` 接收未编码的路径参数，每个值只能占一段，查询参数按键排序。 |
| 读取参数 | `Inputs(r).Query` 取同名查询参数的最后一个值。`Post` 按点路径读 JSON，`null` 返回 `nil, true`。`Get` 先看查询串，一个同名顶层键会遮住整棵 JSON 子树。 |
| 绑定请求 | `Bind` 用 `bind` 标签标注路径、查询及一种正文来源，分别限制原始查询串和正文大小，失败时返回零值和错误。需要嵌套结构时用只读正文的 `BindJSON`。两者都需要明确的授权策略。 |
| 认证和限流 | `Bearer` 只从单个 Authorization 头取凭据。`ErrInvalidToken` 对应 401，验证器故障对应 503。`PrincipalFrom` 返回身份快照。`RequireScopes` 要求所有权限精确匹配，缺少权限返回 403。鉴权后再挂 `RateLimit`，多个路由复用同一个中间件会共享进程内配额。`SharedRateLimit` 的回调返回正等待时间时响应 429，后端出错时响应 503。 |
| 上传文件 | `Upload` 必须填写 `AllowedTypes`，零值限制默认为请求 8 MiB、单文件 4 MiB、单字段 64 KiB、4 个文件和 32 个字段。用 `Uploads` 取表单，`Open` 返回的读取器须在本次处理结束前读完并关闭。 |
| 生成响应 | `Text` 返回文本，`JSON` 在内存中编码完整响应，编码失败把错误交回异常链。`HTTPError.Error()` 只返回 `Message`，需要状态码时读取 `Status`。专用处理器放在 `JSONExceptions` 前，首个匹配者生效。`WithErrorHeaders` 只传递与状态匹配的认证挑战、允许方法和重试延迟。 |

更新商品时，`Optional[bool].Get()` 的第二个返回值决定是否写入。省略 `enabled` 时得到 `false, false`，明确提交 `false` 时得到 `false, true`。如果备注还允许清空，可用 `Optional[*string]` 接收显式的 `null`。参见 [PATCH 绑定示例](../../web/request.md#用-patch-区分省略和零值)。

`NewServer` 创建的服务在 `ServeHTTP` 分发前解析输入，解析失败可交给异常处理器生成响应，但不会进入中间件或触发请求事件。使用 `New` 时，`Inputs` 只能读取查询参数。正常分发依次触发 `Received`、`Handled` 和 `Terminated`，最后一个事件能观察到写回失败。`Handled` 和 `Terminated` 的监听器返回错误时，框架日志保留事件名，省略错误原文。另见[路由](../../web/routing.md)、[响应](../../web/response.md)和[中间件](../../web/middleware.md)。

### 路由与服务

~~~text
func Group(prefix string, middleware []Middleware, routes ...Route) []Route
func NamedGroup(prefix string, middleware []Middleware, routes ...NamedRoute) []NamedRoute
func New(events Events, routes []Route, global []Middleware, handlers ...ExceptionHandler) (*App, error)
func NewRouter(global []Middleware, routes ...NamedRoute) (*Router, error)
func NewServer(opts Options) (*App, error)

type App struct
    func (*App).ServeHTTP(w net/http.ResponseWriter, r *net/http.Request)

type GlobalMiddleware []Middleware

type Handler func(*net/http.Request) (Response, error)

type Middleware func(Handler) Handler

type NamedRoute struct
    field NamedRoute.Name string
    field NamedRoute.Route Route

type Options struct
    field Options.Events Events
    field Options.Exceptions []ExceptionHandler
    field Options.Global []Middleware
    field Options.MaxJSONBytes int64
    field Options.Routes []Route

type Route struct
    field Route.Handle Handler
    field Route.Method string
    field Route.Middleware []Middleware
    field Route.Pattern string

type Router struct
    func (*Router).Mount(opts Options) (Options, error)
    func (*Router).URL(name string, params map[string]string, query net/url.Values) (string, error)
~~~

### 请求绑定和上传

~~~text
func BindJSON[T any](r *net/http.Request, limit int64, form validation.FormRequest[T]) (T, error)
func Bind[T any](r *net/http.Request, limit int64, form validation.FormRequest[T]) (T, error)
func Inputs(r *net/http.Request) Input
func Upload(limits UploadLimits) (Middleware, error)
func Uploads(r *net/http.Request) (*UploadForm, bool)

type Input struct
    func (Input).Get(key string) (any, bool)
    func (Input).Post(key string) (any, bool)
    func (Input).Query(key string) (any, bool)

type Optional[T any] struct
    func (Optional[T]).Get() (T, bool)

type UploadForm struct
    field UploadForm.Files map[string][]UploadedFile
    field UploadForm.Values net/url.Values

type UploadLimits struct
    field UploadLimits.AllowedTypes []string
    field UploadLimits.MaxBytes int64
    field UploadLimits.MaxFieldBytes int64
    field UploadLimits.MaxFields int
    field UploadLimits.MaxFileBytes int64
    field UploadLimits.MaxFiles int
    field UploadLimits.TempDir string

type UploadedFile struct
    field UploadedFile.ContentType string
    field UploadedFile.Size int64
    func (UploadedFile).Open() (io.ReadCloser, error)
~~~

### 身份与限流

~~~text
var ErrInvalidToken error

func Bearer(resolve Authenticator) Middleware
func PrincipalFrom(ctx context.Context) (Principal, bool)
func RateLimit(limit int, period time.Duration, maxSubjects int) (Middleware, error)
func RequireScopes(scopes ...string) Middleware
func SharedRateLimit(admit func(context.Context, string) (time.Duration, error)) (Middleware, error)

type Authenticator func(context.Context, string) (Principal, error)

type Principal struct
    field Principal.Scopes []string
    field Principal.Subject string
~~~

### 响应、异常与事件

调用 `NewServer` 时，如果 `Options.Events` 使用的是内建的 [`*event.Dispatcher` 或 `*event.NamedDispatcher`](context.md#event)，框架仅在对应事件有监听器时复制响应头和正文。`Handled` 与 `Terminated` 各用一份快照，同一阶段的监听器共享快照，请只读访问。监听器返回错误会中止该阶段的后续分发，框架仍会继续写出或收尾。自定义总线及包装器仍通过 `Events.Dispatch` 收到完整事件，无需实现 `DispatchLazy`。

把 `ReportFailures(signals)` 放在追踪中间件内侧，传入[已启用异常记录的 `Signals`](telemetry.md#telemetry)。在 `App` 中，无论通过全局中间件、路由中间件还是直接包裹处理器接入，框架都会在异常链生成响应后判断返回的错误。同一请求中重复使用同一份 `Signals` 只报告一次异常。若外层超时可能早于内层处理器启动，请把报告器放到超时中间件外侧。已登记的报告器按收尾时的超时结果记一次，迟到的下游返回不会改写结果。子协程需要自行处理 panic 和资源释放，请勿在作用域关闭后继续使用请求资源。

普通业务错误映射为 4xx 时不告警。异常链将 403 错误映射为 503，或处理器直接返回 5xx 且错误为空时，都会报告异常。处理器返回 `context.DeadlineExceeded` 时，即使响应为 408 仍记为 `timeout`。正常取消不告警，向外传播的 panic 按 `panic` 记录。脱离 `App` 单独调用时没有异常链，只能依据显式 HTTP 错误和处理器返回值判断。升级已有应用时，请先[核对实际依赖版本](README.md#确认应用实际使用的版本)。

~~~text
const Handled untyped string = "http.RequestHandled"
const Received untyped string = "http.RequestReceived"
const Terminated untyped string = "http.RequestTerminated"

func JSON(status int, value any) (Response, error)
func JSONExceptions(log *log/slog.Logger) ExceptionHandler
func ReportFailures(signals *telemetry.Signals) Middleware
func Text(status int, body string) Response
func WithErrorHeaders(err error, headers net/http.Header) error

type Events interface{Dispatch(context.Context, string, any) error}

type ExceptionChain []ExceptionHandler

type ExceptionHandler func(*net/http.Request, error) (Response, bool)

type HTTPError struct
    field HTTPError.Message string
    field HTTPError.Status int
    func (*HTTPError).Error() string

type Problem struct
    field Problem.Errors map[string][]string json:"errors,omitempty"
    field Problem.Message string json:"message"
    field Problem.Status int json:"status"

type RequestEvent struct
    field RequestEvent.Err error
    field RequestEvent.Request *net/http.Request
    field RequestEvent.Response *Response

type Response struct
    field Response.Body []byte
    field Response.Headers net/http.Header
    field Response.Status int
~~~

## validation

`github.com/hyperf/hf/validation` · [源码](https://github.com/hyperf/hf/tree/main/validation)

已有解码结果时调用 `Validate`。`FormRequest[T].Validate` 先执行 `Authorize`，未配置授权会拒绝访问，公开表单可明确传入 `Allow`。校验按 JSON 表示进行，结构体的 `omitempty` 会影响键是否存在。需要精确区分省略与零值时保留原始键。

| 规则 | 判断条件 |
| --- | --- |
| `Present`、`Missing` | 只检查键是否存在。显式的 `null` 仍算存在。 |
| `Required`、`Filled` | 前者要求提供非空值，后者仅在键存在时检查非空。`false` 和数值 `0` 都是有效值。 |
| `RequiredIf`、`RequiredUnless` | 按另一字段的值决定是否必填。比较时区分 JSON 类型，例如字符串 `"7"` 不匹配数字 `7`。 |
| `RequiredWith`、`RequiredWithAll` | 任一或全部关联字段已填时必填。`RequiredWithout`、`RequiredWithoutAll` 对应任一或全部未填。 |
| `Same`、`Different`、`Confirmed` | 比较类型和值。`Different` 要求各参照字段存在且分别与目标不同，`Confirmed` 查找带 `_confirmation` 后缀的字段。 |
| `String`、`Boolean`、`Integer`、`Array` | 检查 JSON 类型。`Integer` 接受能按十进制解析为 `int64` 的 JSON 数字。 |
| `Length`、`Match`、`Custom` | 长度按 Unicode 码点或元素个数计算，含两端。正则匹配整串需自行加锚点。自定义检查接收规范化值，数值为 `json.Number`，请勿原地修改。 |

`lines.*.sku` 只遍历实际存在的明细。要拒绝空数组，还需单独约束 `lines`。`Nullable` 让显式的 `null` 跳过普通规则，`Required` 等存在性检查仍会执行。空字符串和空数组仍需参与校验。`Bail` 在首个失败处停止该字段的后续检查。`Errors.Error()` 只返回 `validation failed`。用 `errors.As` 提取 `*Errors`，按 `Order` 访问 `Fields` 中的错误码。`ErrInput`、`ErrRules` 和 `ErrUnauthorized` 分别指向输入、规则配置与授权问题。参见[校验订单明细](../../core/validation.md)。

### 入口、规则配置与错误

~~~text
var ErrInput error
var ErrRules error
var ErrUnauthorized error

func Allow(context.Context) (bool, error)
func Validate(input any, fields ...Field) error

type Errors struct
    field Errors.Fields map[string][]string json:"errors"
    field Errors.Order []string json:"-"
    func (*Errors).Error() string

type Field struct
    field Field.Bail bool
    field Field.Nullable bool
    field Field.Path string
    field Field.Rules []Rule

type FormRequest[T any] struct
    field FormRequest.Authorize func(context.Context) (bool, error)
    field FormRequest.Fields []Field
    func (FormRequest[T]).Validate(ctx context.Context, input T) error

type Rule struct
~~~

### 字段规则

~~~text
func Array() Rule
func Boolean() Rule
func Confirmed() Rule
func Custom(code string, check func(any) bool) Rule
func Different(others ...string) Rule
func Filled() Rule
func Integer() Rule
func Length(min int, max int) Rule
func Match(pattern *regexp.Regexp) Rule
func Missing() Rule
func Present() Rule
func Required() Rule
func RequiredIf(other string, values ...any) Rule
func RequiredUnless(other string, values ...any) Rule
func RequiredWith(others ...string) Rule
func RequiredWithAll(others ...string) Rule
func RequiredWithout(others ...string) Rule
func RequiredWithoutAll(others ...string) Rule
func Same(other string) Rule
func String() Rule
~~~

## web/session

`github.com/hyperf/hf/web/session` · [源码](https://github.com/hyperf/hf/tree/main/web/session)

[保存会话](../../web/request.md#用-redis-保存会话)需要完整的 HF 模块和 Redis。当前 CLI 的随附运行时未包含这个包，即使已启用 Redis 组件。导入 [`web`](#web) 本身不会引入会话包或 Redis。

`New` 用应用持有的 Redis 客户端创建可共享的 `Manager`。设置命名空间和至少一秒的整秒 `TTL`，Cookie 名默认是 `hf_session`。名称和命名空间均限 1～64 个英文字母、数字、下划线或连字符。浏览器只保留随机 ID，默认启用 Secure、HttpOnly 和 SameSite=Lax。`InsecureHTTP` 仅供本地 HTTP 开发，不能用于以 `__Host-`、`__Secure-` 或 `__Http-` 开头的 Cookie 名（忽略大小写）。

每次请求调用 `Load`，返回的 `Session` 只在当前 goroutine 中使用。Cookie 缺失、ID 无效或记录过期时分配新 ID，可通过 `ID()` 读取。同名 Cookie 重复、Redis 故障或存储内容损坏会返回错误。

| 操作 | 当前请求与后续请求 |
| --- | --- |
| `Set`、`Get`、`Delete` | 写入持久字段、读取值和存在标记、清除同名持久与临时字段 |
| `Now` | 仅本次请求可见，覆盖并清除同名持久字段 |
| `Flash` | 当前和下一次成功保存会话的请求可见，适合跳转后的提示 |

在响应发出前调用 `Commit(ctx, &response, action)`，也可以直接向 `http.ResponseWriter` 调用同名操作。`Save` 续期并推进临时字段，登录后用 `Rotate` 保留字段并更换 ID，退出时用 `Invalidate` 删除记录并使 Cookie 过期。持久化内容必须是有效 UTF-8，编码后的记录上限为 64 KiB。Redis 校验原始快照并更新成功后才追加 Cookie。并发提交发生冲突时返回 `ErrConflict`，应重新加载并核对状态。成功提交后复用同一会话再次提交会返回 `ErrClosed`。

~~~text
const Invalidate Action = 3
const Rotate Action = 2
const Save Action = 1

var ErrClosed error
var ErrConflict error

func New(client github.com/redis/go-redis/v9.Cmdable, opt Options) (*Manager, error)

type Action uint8

type Manager struct
    func (*Manager).Load(r *net/http.Request) (*Session, error)

type Options struct
    field Options.InsecureHTTP bool
    field Options.Name string
    field Options.Namespace string
    field Options.TTL time.Duration

type Session struct
    func (*Session).Commit(ctx context.Context, response *web.Response, action Action) error
    func (*Session).Delete(key string)
    func (*Session).Flash(key string, value string)
    func (*Session).Get(key string) (string, bool)
    func (*Session).ID() string
    func (*Session).Invalidate(ctx context.Context, w net/http.ResponseWriter) error
    func (*Session).Now(key string, value string)
    func (*Session).Rotate(ctx context.Context, w net/http.ResponseWriter) error
    func (*Session).Save(ctx context.Context, w net/http.ResponseWriter) error
    func (*Session).Set(key string, value string)
~~~
