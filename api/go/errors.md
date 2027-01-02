# 错误处理与跨协议传播

[API 索引](README.md) · [开发手册](../../README.md)

核心包：[`errors`](#errors)

协议适配：[`errors/http`](#errorshttp) · [`errors/grpc`](#errorsgrpc) · [`errors/rpc`](#errorsrpc)

## 设计理念与边界

微服务里最常见的错误痛点有四类：只靠字符串拼接导致下游无法按错误语义分支；每层 `Wrap` 重复抓取调用栈拖慢热路径；下游服务的 4xx 或内部 SQL 细节直接透传给外部客户端造成信息泄露；同一份错误要在 HTTP、gRPC、JSON-RPC、熔断器和 `slog` 日志之间反复手工翻译。

HF 的错误处理包组按以下原则设计：

- **标准库超集与零迁移成本**：`github.com/hyperf/hf/errors` 完整导出了 Go 1.26 标准库 `errors` 的全部符号（`New`、`Is`、`As`、`AsType`、`Unwrap`、`Join`、`ErrUnsupported`），直接替换导入即可使用。`errors`、`errors/http` 与 `errors/rpc` 零第三方依赖，随离线运行时打包；`errors/grpc` 依赖 `grpc-go` 和 `protobuf`，属于完整模块可选包。
- **按需单次抓栈**：`errors.New` 直接透传标准库，不抓栈、零额外分配；4xx 类客户端错误默认不抓栈（需要时可显式调用 `WithStack()`）；5xx 服务端错误及 `Errorf`/`Wrap`/`Wrapf`/`WithStack`/`FromPanic` 仅在错误链尚未携带堆栈时抓一次栈，外层再次包装时直接复用已有堆栈，并能还原编译器内联帧。
- **AIP-193 统一错码与 COW 不可变结构**：16 个规范错码与 `OK` 对齐 Google AIP-193，`Code` 零值为 `Unknown`（防止未初始化值被误判成功）。`*errors.Error` 所有派生方法（`WithCause`、`WithMessage`、`WithDomain`、`WithMeta`、`WithMetadata`、`WithDetail`、`WithStack`、`WithRemote`）均采用写时复制（COW），哨兵错误定义后可安全并发派生。
- **Fail-Closed 远端错误脱敏**：所有客户端解码函数（`http.FromResponse`、`http.FromProblem`、`grpc.FromStatus`、`grpc.FromError`、`rpc.FromError`）产出的 `*errors.Error` 都带有远端标记（`IsRemote(err) == true`）。当本服务再把该错误通过 HTTP、gRPC 或 RPC 写回调用方时，**默认脱敏为通用 `Internal`（500），不会把下游的 4xx、原因码、元数据或内部详情透传给上游**；确需跨跳透传时，由业务层显式调用 `errors.Expose(err)` 或开启对应协议包的 `WithRemotePassthrough()`。
- **多错误树与 Panic 安全归约**：跨协议写出和 `CodeOf` 对 `errors.Join` 形成的多分支错误树采用有界防环 DFS（最大深度 256、最大节点数 4096），遵循 fail-closed 优先级——只要存在服务端故障（5xx），就优先输出服务端故障而非降级为 4xx；通过 `FromPanic` 封装的 `*PanicError` 永远归类为 `Internal`，即使 panic 载荷本身是 `NotFound` 也不会暴露为 4xx。
- **消除 typed-nil 陷阱**：所有可能返回空结果的解码函数统一返回 `(*errors.Error, bool)`；`Code.Wrap` / `Code.Wrapf` 在 `cause == nil` 时返回无类型 `nil`（`error`），不会产生 `err != nil` 但指针为 `nil` 的陷阱。
- **原生 `slog` 结构化输出**：`*errors.Error` 及包装类型直接实现 `slog.LogValuer`，传入 `slog.Error("msg", "error", err)` 即可输出结构化分组并在 `slog.HandlerOptions.ReplaceAttr` 中统一脱敏敏感 `meta` 键；若错误被标准库 `fmt.Errorf("%w", err)` 包装过，改传 `errors.LogAttr(err)` 保留结构化字段。

使用限制：

- `errors/grpc` 不包含在 `hf new` 的精简随附运行时中，仅完整模块可用。
- `WithDetail` 会自动将 `*FieldViolation`、`*RetryInfo`、`*RawDetail` 指针规范化为值类型；其他任意自定义详情按原类型保存，但跨网络传输仅编码内置详情与（在 gRPC 中）经 `grpc.WithProtoDetail` 封装的 protobuf 消息。
- 跨网络发送时，各协议包对消息和详情设有默认字节上限（超出后按「元数据 → 二分裁剪字段列表 → 仅保留核心码」顺序降级，不会截断非法 UTF-8 序列）。

---

## errors

`github.com/hyperf/hf/errors` · [源码](https://github.com/hyperf/hf/tree/main/errors)

核心包零第三方依赖，包含于随附运行时。可替代标准库 `errors` 导入，同时提供调用栈包装、AIP-193 结构化错误、错误树遍历、`PanicError` 与 `slog.LogValuer` 支持。

### 标准库兼容与调用栈包装

~~~text
var ErrUnsupported error

func As(err error, target any) bool
func AsType[E error](err error) (E, bool)
func Is(err error, target error) bool
func Join(errs ...error) error
func New(text string) error
func Unwrap(err error) error

func Cause(err error) error
func Errorf(format string, args ...any) error
func StackFrames(err error) iter.Seq[Frame]
func WithMessage(err error, msg string) error
func WithMessagef(err error, format string, args ...any) error
func WithStack(err error) error
func Wrap(err error, msg string) error
func Wrapf(err error, format string, args ...any) error

type Frame struct
    field Frame.File string
    field Frame.Function string
    field Frame.Line int
~~~

格式化动词说明：

- `%v` / `%s`：单行错误文本；`%q`：带引号的错误文本；支持宽度、精度和对齐（如 `%20s`、`%.5v`、`%-30v`）。
- `%+v`：逐层输出错误链与调用栈，遇到 `errors.Join` 时逐分支打印各分支堆栈。
- `%#v`：输出真实 Go 结构体类型与字段。

### AIP-193 错码与结构化错误

~~~text
type Code uint8
    const Unknown Code = 0
    const Canceled Code = 1
    const InvalidArgument Code = 2
    const DeadlineExceeded Code = 3
    const NotFound Code = 4
    const AlreadyExists Code = 5
    const PermissionDenied Code = 6
    const ResourceExhausted Code = 7
    const FailedPrecondition Code = 8
    const Aborted Code = 9
    const OutOfRange Code = 10
    const Unimplemented Code = 11
    const Internal Code = 12
    const Unavailable Code = 13
    const DataLoss Code = 14
    const Unauthenticated Code = 15
    const OK Code = 16

    func (Code).Errorf(reason string, format string, args ...any) *Error
    func (Code).Is(err error) bool
    func (Code).IsServerFault() bool
    func (Code).New(reason string, message string) *Error
    func (Code).String() string
    func (Code).Wrap(cause error, reason string, message string) error
    func (Code).Wrapf(cause error, reason string, format string, args ...any) error

func AsError(err error) (*Error, bool)
func CodeOf(err error) Code
func Define(code Code, reason string, message string) *Error
func Expose(err error) error
func IsRemote(err error) bool
func LogAttr(err error) log/slog.Attr

type Error struct
    func (*Error).CircuitNeutral() bool
    func (*Error).CloneMetadata() map[string]string
    func (*Error).Code() Code
    func (*Error).Details() iter.Seq[any]
    func (*Error).Domain() string
    func (*Error).Error() string
    func (*Error).Format(s fmt.State, verb rune)
    func (*Error).Is(target error) bool
    func (*Error).IsRemote() bool
    func (*Error).LogValue() log/slog.Value
    func (*Error).Message() string
    func (*Error).Meta(key string) (string, bool)
    func (*Error).Metadata() iter.Seq2[string, string]
    func (*Error).Reason() string
    func (*Error).Unwrap() error
    func (*Error).WithCause(cause error) *Error
    func (*Error).WithDetail(details ...any) *Error
    func (*Error).WithDomain(domain string) *Error
    func (*Error).WithMessage(msg string) *Error
    func (*Error).WithMessagef(format string, args ...any) *Error
    func (*Error).WithMeta(key string, val string) *Error
    func (*Error).WithMetadata(kv map[string]string) *Error
    func (*Error).WithRemote() *Error
    func (*Error).WithStack() *Error
~~~

`(*Error).Is(target)` 匹配规则：当 `target` 也是 `*Error` 时，要求 `Code` 相同；若 `target.Reason() != ""` 则要求 `Reason` 相同；若 `target.Domain() != ""` 则要求 `Domain` 相同。因此用 `Define` 声明哨兵错误后，通过 `WithCause`/`WithMessage`/`WithMeta` 派生出的实例仍能被 `errors.Is(err, ErrSentinel)` 精确匹配。

### 详情提取、错误树与 Panic

~~~text
func AsDetail(err error, dst any) bool
func Detail[T any](err error) (T, bool)
func Details[T any](err error) iter.Seq[T]

func Each(err error) iter.Seq[error]
func EachType[E error](err error) iter.Seq[E]
func FromPanic(v any) error
func IsType[E error](err error) bool
func JoinInto(dst *error, errs ...error)
func Opaque(err error) error

type FieldViolation struct
    field FieldViolation.Description string json:"description,omitempty"
    field FieldViolation.Field string json:"field,omitempty"
    field FieldViolation.Reason string json:"reason,omitempty"

type RetryInfo struct
    field RetryInfo.RetryDelay time.Duration

type RawDetail struct
    field RawDetail.TypeURL string
    field RawDetail.Value []byte

type PanicError struct
    field PanicError.Value any
    func (*PanicError).Error() string
    func (*PanicError).Format(s fmt.State, verb rune)
    func (*PanicError).Unwrap() error
~~~

### 构造、哨兵定义与单次抓栈示例

以下示例对应 `errors/example_test.go`，可在框架目录运行 `go test -v -run '^Example' ./errors` 验证输出。

~~~go
// 1. 构造结构化错误、读写元数据与判定错码
err := errors.NotFound.New("ORDER_NOT_FOUND", "order not found").
	WithDomain("orders.hf").
	WithMeta("order_id", "ord_42").
	WithMetadata(map[string]string{"region": "cn-sz"})

fmt.Println("is NotFound:", errors.NotFound.Is(err))
fmt.Println("code:", errors.CodeOf(err), "serverFault:", errors.CodeOf(err).IsServerFault())
if ae, ok := errors.AsError(err); ok {
	fmt.Println("reason:", ae.Reason(), "domain:", ae.Domain())
	if id, ok := ae.Meta("order_id"); ok {
		fmt.Println("order_id:", id)
	}
	for k, v := range ae.Metadata() {
		fmt.Printf("meta %s=%s\n", k, v)
	}
}

// 2. 定义可并发复用的业务哨兵，按次派生原因与动态消息
var ErrInsufficientStock = errors.Define(
	errors.FailedPrecondition, "INSUFFICIENT_STOCK", "insufficient stock",
).WithDomain("inventory.hf")

dbErr := errors.New("row lock conflict")
derived := ErrInsufficientStock.
	WithCause(dbErr).
	WithMessagef("sku %s out of stock", "A1").
	WithMeta("sku", "A1")

fmt.Println("matches sentinel:", errors.Is(derived, ErrInsufficientStock))
fmt.Println("matches cause:", errors.Is(derived, dbErr))

// 3. 单次防重复抓栈与根因提取
root := errors.New("dial tcp: connection refused")
repoErr := errors.Wrap(root, "load user")
svcErr := errors.Wrapf(repoErr, "profile %d", 42)
annotated := errors.WithMessage(svcErr, "handler")
fmt.Println("cause:", errors.Cause(annotated))
fmt.Println("has stack:", len(slices.Collect(errors.StackFrames(annotated))) > 0)
~~~

### 详情提取、多错误树、Opaque 与 Panic 示例

~~~go
// 1. 附加与提取结构化详情（泛型与非泛型写法）
err := errors.InvalidArgument.New("VALIDATION_FAILED", "invalid request").
	WithDetail(
		errors.FieldViolation{Field: "email", Reason: "FORMAT", Description: "must be a valid email"},
		errors.FieldViolation{Field: "age", Reason: "MIN", Description: "must be >= 18"},
		errors.RetryInfo{RetryDelay: 3 * time.Second},
		errors.RawDetail{TypeURL: "type.googleapis.com/demo.v1.Audit", Value: []byte("raw")},
	)

if ri, ok := errors.Detail[errors.RetryInfo](err); ok {
	fmt.Println("retry:", ri.RetryDelay)
}
for fv := range errors.Details[errors.FieldViolation](err) {
	fmt.Printf("field %s (%s)\n", fv.Field, fv.Reason)
}
var raw errors.RawDetail
if errors.AsDetail(err, &raw) {
	fmt.Println("raw:", raw.TypeURL)
}

// 2. JoinInto 聚合多错（fail-closed：5xx 覆盖 4xx）、Opaque 隐藏哨兵与 FromPanic 保护
var all error
errors.JoinInto(&all,
	errors.NotFound.New("MISSING", "missing"),
	nil,
	errors.Unavailable.New("DB_DOWN", "db down"),
)
fmt.Println("joined code:", errors.CodeOf(all)) // UNAVAILABLE

secret := errors.New("internal token mismatch")
hidden := errors.Opaque(secret)
fmt.Println("opaque hides sentinel:", errors.Is(hidden, secret)) // false

var recovered error
func() {
	defer func() { recovered = errors.FromPanic(recover()) }()
	panic(errors.NotFound.New("IGNORED", "must not downgrade panic"))
}()
fmt.Println("panic code:", errors.CodeOf(recovered)) // INTERNAL
~~~

### 结构化日志与字段脱敏

直接把 `*errors.Error`、`errors.Wrap(...)` 或 `errors.Expose(...)` 传给标准库 `slog` 即可触发 `LogValue()`，展开为 `code`、`reason`、`domain`、`message`、`meta` 分组；若经过标准库 `fmt.Errorf("%w", err)` 包装，使用 `errors.LogAttr(err)` 保留相同的结构化分组，使 `ReplaceAttr` 脱敏规则全链路一致生效。

以下示例对应 `errors/testdata/examples/slog_e2e_test.go`：

~~~go
var buf bytes.Buffer
log := slog.New(slog.NewJSONHandler(&buf, &slog.HandlerOptions{
	ReplaceAttr: func(groups []string, a slog.Attr) slog.Attr {
		if a.Key == slog.TimeKey {
			return slog.Attr{}
		}
		if (a.Key == "token" || a.Key == "secret") && slices.Contains(groups, "meta") {
			return slog.String(a.Key, "[REDACTED]")
		}
		return a
	},
}))

base := errors.Unauthenticated.New("BAD_TOKEN", "invalid token").
	WithDomain("auth.hf").
	WithMeta("token", "jwt-secret-999").
	WithMeta("user_id", "u42")

// 直接 *Error 与 errors.Wrap 均原生触发 slog.LogValuer
log.Error("direct", "error", base)
log.Error("wrapped-hf", "error", errors.Wrap(base, "verify"))

// 经 fmt.Errorf("%w") 包装后使用 errors.LogAttr 保持结构化与脱敏
log.Error("wrapped-fmt", errors.LogAttr(fmt.Errorf("gateway: %w", base)))
~~~

输出 JSON 中 `token` 全部被替换为 `"[REDACTED]"`，`user_id` 保留为 `"u42"`。

---

## errors/http

`github.com/hyperf/hf/errors/http` · [源码](https://github.com/hyperf/hf/tree/main/errors/http)

零第三方依赖，包含于随附运行时。将 `*errors.Error`、`*validation.Errors` 与 `*web.HTTPError` 渲染为 RFC 9457 `application/problem+json` 响应，并提供标准库 `net/http` 写入与客户端响应解码。

### 状态码映射

| `errors.Code` | HTTP 状态码 | `FromStatus` 反向归类 |
| --- | --- | --- |
| `OK` | 200 | `OK` |
| `InvalidArgument` / `OutOfRange` | 400（含字段校验详情时 `ToProblem` 可用 422） | 400 / 422 → `InvalidArgument` |
| `Unauthenticated` | 401 | 401 → `Unauthenticated` |
| `PermissionDenied` | 403 | 403 → `PermissionDenied` |
| `NotFound` | 404 | 404 → `NotFound` |
| `AlreadyExists` / `Aborted` | 409 | 409 → `Aborted` |
| `FailedPrecondition` | 412 | 412 → `FailedPrecondition` |
| `ResourceExhausted` | 429 | 429 → `ResourceExhausted` |
| `Canceled` | 499（`StatusClientClosedRequest`） | 499 → `Canceled` |
| `Internal` / `DataLoss` / `Unknown` | 500 | 500 / 502 → `Internal` |
| `Unimplemented` | 501 | 501 → `Unimplemented` |
| `Unavailable` | 503 | 503 → `Unavailable` |
| `DeadlineExceeded` | 504 | 408 / 504 → `DeadlineExceeded` |

### 公开声明

~~~text
const ContentType = "application/problem+json"
const StatusClientClosedRequest = 499

func DecodeResponse(resp *net/http.Response) ([]byte, *errors.Error, bool)
func ExceptionHandler(opts ...Option) web.ExceptionHandler
func FromProblem(p Problem) (*errors.Error, bool)
func FromResponse(resp *net/http.Response) (*errors.Error, bool)
func FromStatus(status int) errors.Code
func RetryAfter(err error) (string, bool)
func StatusCode(err error) int
func ToProblem(err error, opts ...Option) Problem
func ToStatus(c errors.Code) int
func Write(w net/http.ResponseWriter, err error, opts ...Option) error

type Option func(*config)
func WithInstance(instance string) Option
func WithRemotePassthrough() Option
func WithTypeBase(base string) Option

type Problem struct
    field Problem.Code string json:"code,omitempty"
    field Problem.Detail string json:"detail,omitempty"
    field Problem.Domain string json:"domain,omitempty"
    field Problem.Errors []errors.FieldViolation json:"errors,omitempty"
    field Problem.Instance string json:"instance,omitempty"
    field Problem.Metadata map[string]string json:"metadata,omitempty"
    field Problem.Reason string json:"reason,omitempty"
    field Problem.Status int json:"status"
    field Problem.Title string json:"title"
    field Problem.Type string json:"type,omitempty"
~~~

`FromResponse` 与 `DecodeResponse` 的分工：

- `FromResponse(resp)`：面向常规调用方。2xx 返回 `(nil, false)`；响应为 `Problem+JSON` 时完整还原错码、Reason、Metadata、`FieldViolation` 与 `Retry-After`；对网关返回的非 JSON 错误（如 Nginx 502 HTML）按 HTTP 状态码兜底合成远端 `*errors.Error`。
- `DecodeResponse(resp)`：面向需要保留原始响应体的调用方（例如对接第三方 API 或自定义错误结构）。始终先读取并返回原始 `[]byte`，**仅当**响应是结构化 `Problem+JSON` 时才解析并返回 `(*errors.Error, true)`，否则返回 `(rawBody, nil, false)`，不自动合成错误也不改写响应体。

### HTTP 服务端与客户端端到端示例

以下示例对应 `errors/testdata/examples/http_e2e_test.go` 与 `errors/http/example_test.go`：

~~~go
app, err := web.New(
	event.New(),
	[]web.Route{
		{
			Method:  http.MethodGet,
			Pattern: "/validate",
			Handle: func(*http.Request) (web.Response, error) {
				return web.Response{}, &validation.Errors{
					Fields: map[string][]string{"email": {"email"}, "sku": {"required"}},
					Order:  []string{"email", "sku"},
				}
			},
		},
		{
			Method:  http.MethodGet,
			Pattern: "/rate-limit",
			Handle: func(*http.Request) (web.Response, error) {
				return web.Response{}, errors.ResourceExhausted.New("RATE_LIMIT", "slow down").
					WithMeta("bucket", "checkout").
					WithDetail(errors.RetryInfo{RetryDelay: 3 * time.Second})
			},
		},
		{
			Method:  http.MethodGet,
			Pattern: "/downstream-hidden",
			Handle: func(*http.Request) (web.Response, error) {
				// 未显式 Expose 的远端错误自动脱敏为 500，不泄露 shard 元数据
				downstream := errors.InvalidArgument.New("UPSTREAM_BAD", "internal shard detail").
					WithMeta("shard", "db-03").
					WithRemote()
				return web.Response{}, errors.Wrap(downstream, "call billing")
			},
		},
		{
			Method:  http.MethodGet,
			Pattern: "/downstream-exposed",
			Handle: func(*http.Request) (web.Response, error) {
				downstream := errors.NotFound.New("COUPON_EXPIRED", "coupon expired").WithRemote()
				return web.Response{}, errors.Expose(downstream)
			},
		},
	},
	nil,
	httperror.ExceptionHandler(httperror.WithTypeBase("https://api.example.com/errors")),
	web.JSONExceptions(nil),
)

// 客户端消费 Problem+JSON
resp, _ := client.Get(baseURL + "/rate-limit")
defer resp.Body.Close()
if ae, ok := httperror.FromResponse(resp); ok {
	ri, _ := errors.Detail[errors.RetryInfo](ae)
	fmt.Println(ae.Code(), ae.Reason(), ri.RetryDelay) // RESOURCE_EXHAUSTED RATE_LIMIT 3s
}

// 非 Problem 响应保留原始正文
rawResp, _ := client.Get(baseURL + "/gateway-502")
defer rawResp.Body.Close()
body, ae, isProblem := httperror.DecodeResponse(rawResp)
// isProblem == false, ae == nil, body 包含原始 HTML
~~~

若在标准库 `net/http` 处理器中不经 `hf/web` 直接写出错误，调用 `httperror.Write(w, err, opts...)` 即可，它会自动设置 `Content-Type: application/problem+json`、按需附加 `Retry-After` 并写出状态码与正文。

---

## errors/grpc

`github.com/hyperf/hf/errors/grpc` · [源码](https://github.com/hyperf/hf/tree/main/errors/grpc)

需要完整模块（不包含于精简随附运行时）。使用标准 `google.golang.org/genproto/googleapis/rpc/errdetails`（`ErrorInfo`、`BadRequest`、`RetryInfo`）与任意 `proto.Message` 进行无损编解码。`hf/grpc.NewServer` 在一元调用上已自动对 `*errors.Error` 执行安全转换；需要自定义字节上限、panic 回调、流式拦截器或客户端自动解码时，按需安装对应拦截器。

### 公开声明

~~~text
func AsDetail(err error, dst google.golang.org/protobuf/proto.Message) bool
func Detail[T google.golang.org/protobuf/proto.Message](err error) (T, bool)
func FromCode(c google.golang.org/grpc/codes.Code) errors.Code
func FromError(err error) (*errors.Error, bool)
func FromStatus(st *google.golang.org/grpc/status.Status) (*errors.Error, bool)
func StreamClientInterceptor() google.golang.org/grpc.StreamClientInterceptor
func StreamServerInterceptor(opts ...Option) google.golang.org/grpc.StreamServerInterceptor
func ToCode(c errors.Code) google.golang.org/grpc/codes.Code
func ToError(err error, opts ...Option) error
func ToStatus(err error, opts ...Option) *google.golang.org/grpc/status.Status
func UnaryClientInterceptor() google.golang.org/grpc.UnaryClientInterceptor
func UnaryServerInterceptor(opts ...Option) google.golang.org/grpc.UnaryServerInterceptor
func WithProtoDetail(err *errors.Error, msgs ...google.golang.org/protobuf/proto.Message) (*errors.Error, error)

type Option func(*config)
func WithMaxDetailBytes(n int) Option
func WithMaxMessageBytes(n int) Option
func WithPanicHandler(fn func(ctx context.Context, err error)) Option
func WithRemotePassthrough() Option
~~~

关键行为：

- **Trailer 字节预算**：默认消息上限 1024 字节、详情上限 4096 字节（可通过 `WithMaxMessageBytes` / `WithMaxDetailBytes` 调整）。超出预算时按「裁剪 `ErrorInfo.Metadata` → 二分裁剪 `BadRequest.FieldViolations` → 保留核心 `ErrorInfo`」有序降级，避免触发 HTTP/2 8 KiB trailer 限制。
- **流式 `io.EOF` 保留**：`StreamClientInterceptor` 在 `RecvMsg` / `SendMsg` / `Header` / `CloseSend` 上透传 `io.EOF` 而不误转换为错误，并在返回真实 RPC 失败时自动解码为远端 `*errors.Error`。
- **并发取消与 4xx 保护**：当处理器返回已确定的本地 4xx 业务错误或 `*validation.Errors` 时，不会因上下文同时取消而被覆盖为 `Canceled`；但遇到 typed-nil `(*errors.Error)(nil)` 或未分类错误时仍正确响应 `ctx.Err()`。

### 与 `hf/grpc` 集成端到端示例

以下示例对应 `errors/testdata/examples/grpc_e2e_test.go` 与 `errors/grpc/example_test.go`：

~~~go
// 服务端：挂载一元（含 panic 观测钩子）与流式拦截器
srv, err := hfgrpc.NewServer(
	hfgrpc.ServerConfig{Plaintext: true, Timeout: 5 * time.Second},
	grpc.ChainUnaryInterceptor(grpcerr.UnaryServerInterceptor(
		grpcerr.WithPanicHandler(func(ctx context.Context, err error) {
			// err 为 *errors.PanicError，可安全记录堆栈；客户端仅收到通用 Internal
			log.ErrorContext(ctx, "grpc panic recovered", "error", err)
		}),
	)),
	grpc.ChainStreamInterceptor(grpcerr.StreamServerInterceptor()),
)

// 处理器中构造带 FieldViolation 与自定义 protobuf 详情的错误
base := errors.InvalidArgument.New("INVALID_SKU", "invalid sku").
	WithDomain("catalog.hf").
	WithMeta("sku", "bad#1").
	WithDetail(errors.FieldViolation{Field: "sku", Reason: "FORMAT"})
rich, err := grpcerr.WithProtoDetail(base, wrapperspb.String("audit-9"))
if err != nil {
	return nil, err
}
return nil, rich

// 客户端：挂载一元与流式解码拦截器
conn, err := hfgrpc.NewClient(
	addr,
	hfgrpc.ClientConfig{Credentials: insecure.NewCredentials(), Timeout: 5 * time.Second},
	grpc.WithChainUnaryInterceptor(grpcerr.UnaryClientInterceptor()),
	grpc.WithChainStreamInterceptor(grpcerr.StreamClientInterceptor()),
)

// 调用侧直接通过 errors.AsError / Detail / grpcerr.Detail 读取强类型详情
callErr := conn.Invoke(ctx, "/example.Catalog/Check", &emptypb.Empty{}, &emptypb.Empty{})
if ae, ok := errors.AsError(callErr); ok {
	fv, _ := errors.Detail[errors.FieldViolation](callErr)
	sv, _ := grpcerr.Detail[*wrapperspb.StringValue](callErr)
	fmt.Println(ae.Code(), ae.Reason(), fv.Field, sv.GetValue(), errors.IsRemote(callErr))
}
~~~

---

## errors/rpc

`github.com/hyperf/hf/errors/rpc` · [源码](https://github.com/hyperf/hf/tree/main/errors/rpc)

零第三方依赖，包含于随附运行时。桥接 `*errors.Error`、HF JSON-RPC 2.0（`*rpc.Error`）、PHP Hyperf 遗留异常响应，以及 `governance.Policy` 的熔断和重试分类器。

### JSON-RPC 2.0 错码映射

| `errors.Code` | JSON-RPC 2.0 错码 | 常量 |
| --- | --- | --- |
| `InvalidArgument` / `OutOfRange` | `-32602` | `rpc.InvalidParams`（解析/格式错误 `-32700`/`-32600` 反向也归入 `InvalidArgument`） |
| `Unimplemented` | `-32601` | `rpc.MethodNotFound` |
| `Internal` / `DataLoss` / `Unknown` | `-32603` | `rpc.InternalError` |
| `DeadlineExceeded` | `-32001` | `CodeTimeout`（同 `rpc.Timeout`） |
| `Canceled` | `-32002` | `CodeCanceled` |
| `FailedPrecondition` | `-32004` | `CodeFailedPrecondition` |
| `Unauthenticated` | `-32005` | `CodeUnauthenticated` |
| `PermissionDenied` | `-32006` | `CodePermissionDenied` |
| `NotFound` | `-32007` | `CodeNotFound` |
| `AlreadyExists` | `-32008` | `CodeAlreadyExists` |
| `Aborted` | `-32009` | `CodeAborted` |
| `ResourceExhausted` | `-32010` | `CodeResourceExhausted` |
| `Unavailable` | `-32011` | `CodeUnavailable` |

### 公开声明

~~~text
const CodeTimeout = -32001
const CodeCanceled = -32002
const CodeFailedPrecondition = -32004
const CodeUnauthenticated = -32005
const CodePermissionDenied = -32006
const CodeNotFound = -32007
const CodeAlreadyExists = -32008
const CodeAborted = -32009
const CodeResourceExhausted = -32010
const CodeUnavailable = -32011

func CountsFailure(err error) bool
func FromCode(code int) errors.Code
func FromError(e *rpc.Error) (*errors.Error, bool)
func ToCode(c errors.Code) int
func ToError(err error, opts ...Option) *rpc.Error
func Transient(err error) bool

type Option func(*config)
func WithMaxDataBytes(n int) Option
func WithRemotePassthrough() Option
~~~

### Go 互通与 PHP Hyperf 遗留响应兼容示例

PHP Hyperf 3.x 的 JSON-RPC 2.0 与 `multiplex.default` 服务抛出异常时，`error.data` 通常携带 `{"class":"...","code":404,"message":"..."}`（其中 `code` 为整数而非 AIP-193 字符串），且顶层 `error.code` 可能是 `-32000`、`400`、`500` 或标准 `-32601` 等值。

`rpcerr.FromError` 会隔离解析 `rpc.Error.Data`：

- 当对端是新版 Go HF 服务（`data.code` 为合法 AIP-193 错码名）时，完整还原 `Code`、`Reason`、`Domain`、`Metadata`、`FieldViolation` 与 `RetryInfo`；
- 当对端是 PHP Hyperf 遗留服务（`data` 为 PHP 异常对象、`[]` 或 `null`）时，**绝不报错或 panic**，自动回退为 `FromCode(e.Code)` 并保留远端原始消息，同时保留 `*rpc.Error` 供业务按需解析 PHP `class` 和业务码。

以下示例对应 `errors/testdata/examples/rpc_php_e2e_test.go` 与 `errors/rpc/example_test.go`（使用框架真实 PHP 互通测试载荷）：

~~~go
// phpExceptionData 对应 PHP Hyperf JSON-RPC / Multiplex 默认异常 data 结构
type phpExceptionData struct {
	Class   string `json:"class"`
	Code    int    `json:"code"`
	Message string `json:"message"`
}

// 1. Go 服务端编码结构化错误并在 Go 客户端还原
rpcServer, _ := hfrpc.NewServer(3*time.Second, nil)
_ = hfrpc.Register(rpcServer, "/pricing/quote", func(_ context.Context, in quoteReq) (quoteRes, error) {
	if in.OrderID == "missing" {
		return quoteRes{}, rpcerr.ToError(
			errors.NotFound.New("ORDER_MISSING", "order not found").
				WithDomain("pricing.hf").
				WithMeta("order_id", in.OrderID),
		)
	}
	return quoteRes{Price: 9900}, nil
})

// 2. 解码真实 PHP Hyperf JSON-RPC 2.0 响应（来自 Hyperf DomainException）
rawPHP := []byte(`{"jsonrpc":"2.0","id":"go-A-2","error":{"code":-32000,"message":"Order missing","data":{"class":"DomainException","code":404,"message":"Order missing"}}}`)
_, decErr := hfrpc.DecodeReply(rawPHP, telemetry.Meta{RequestID: "go-A-2"})
if rawRPC, ok := errors.AsType[*hfrpc.Error](decErr); ok {
	// 安全解码为远端 *errors.Error，不因 PHP data.code 为整数而失败
	remote, _ := rpcerr.FromError(rawRPC)
	fmt.Println(remote.Code(), remote.Message(), errors.IsRemote(remote)) // UNKNOWN Order missing true

	// 迁移过渡期如需识别 PHP 原始异常类与业务码，直接反序列化 rawRPC.Data
	var phpMeta phpExceptionData
	if json.Unmarshal(rawRPC.Data, &phpMeta) == nil {
		fmt.Println(phpMeta.Class, phpMeta.Code) // DomainException 404
	}
}

// 3. 兼容真实 PHP Hyperf Multiplex 错误响应
phpMultiplexErr := &hfrpc.Error{
	Code:    400,
	Message: "The params is invalid.",
	Data:    json.RawMessage(`{"class":"Hyperf\\RpcMultiplex\\Exception\\InvalidArgumentException","code":0,"message":"The params is invalid."}`),
}
remoteMux, _ := rpcerr.FromError(phpMultiplexErr)
fmt.Println(remoteMux.Code(), remoteMux.Message()) // UNKNOWN The params is invalid.
~~~

### 配合 `governance.Policy` 熔断与瞬时重试

将 `rpcerr.CountsFailure` 赋给 `governance.Policy.CountsFailure`，并用 `rpcerr.Transient` 作为 `Policy.Do` 的可重试判断函数：

- `NotFound`、`InvalidArgument`、`Canceled` 等客户端/中性错误不会计入熔断器失败次数，也不会触发重试；
- `Unavailable`、解码为 `Unavailable` 的 `*rpc.Error` 以及 `rpc.HTTPError(502/503/504)` 判定为瞬时故障，在幂等调用且预算内自动重试；
- 多错误 `Join` 树保持 fail-closed：一旦混入非瞬时服务端故障（如 `Internal`），立即停止重试并计入故障。

~~~go
breaker, _ := governance.NewBreaker(2, time.Hour)
policy := governance.Policy{
	Breaker:       breaker,
	Attempts:      3,
	CountsFailure: rpcerr.CountsFailure,
}

// 4xx 业务错误（如 NotFound）连续发生多次也不会触发熔断
err := policy.Do(ctx, true, rpcerr.Transient, func(ctx context.Context, _ int) error {
	_, err := hfrpc.Invoke[quoteReq, quoteRes](ctx, client, "/pricing/quote", quoteReq{OrderID: "missing"}, true)
	return err
})
// rpcerr.CountsFailure(err) == false

// 5xx Unavailable 在幂等读调用中自动重试直到成功或耗尽 Attempts
err = policy.Do(ctx, true, rpcerr.Transient, func(ctx context.Context, _ int) error {
	_, err := hfrpc.Invoke[quoteReq, quoteRes](ctx, client, "/pricing/quote", quoteReq{OrderID: "ok"}, true)
	return err
})
~~~
