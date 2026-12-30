# 实时连接

[API 索引](README.md) · [开发手册](../../README.md)

[`websocket`](#websocket) · [`socketio`](#socketio)

## websocket

`github.com/hyperf/hf/websocket` · [源码](https://github.com/hyperf/hf/tree/main/websocket)

`NewServer` 返回的服务通过 `ServeHTTP` 接受升级请求，通常挂在独立路由上。处理函数负责循环 `Read`，遇到读取错误应退出。每条连接只安排一个读者，可由多个协程并发 `Write`。`ID` 在本端生成。要从服务端推送，请保存服务端看到的 ID。`Push` 成功只确认本地写入。

| 选项 | 默认值与约束 |
| --- | --- |
| `MaxBytes` | 1 MiB，按完整消息计算，分片也受限。超限可检查 `ErrTooLarge`，非法 UTF-8 文本可检查 `ErrText`。 |
| `Heartbeat` | 20 秒，负值禁用主动 Ping。 |
| `ReadTimeout`、`WriteTimeout` | 分别为 60 秒和 5 秒。对端需在读超时前发消息、Ping 或 Pong。 |

`Dial` 的上下文只管握手，使用结束要调用 `Close`。需要重连时用 `Client.Run`，`MaxRetries` 为零时仅尝试一次。`RetryDelay` 默认 1 秒，`OnOpen` 可重新订阅。`Key` 返回的非空键在消费成功后才会进入去重历史，默认保留最近 1,024 个键。初始化或消费回调返回错误会结束循环。

跨实例推送可用 `Subscribe` 建立专用 Redis 订阅，确认订阅成功后再 `Publish`。回调按顺序执行，不能在其中调用会等待订阅协程退出的 `Relay.Close`。关闭中继不关闭传入的 Redis 客户端。Pub/Sub 没有持久化和送达确认。服务退出时用 `Drain` 或 `Shutdown` 停止接入并等待处理器，等待时间受上下文限制。

### 连接与服务端

~~~text
var ErrClosed error
var ErrText error
var ErrTooLarge error

func NewServer(o Options, handler func(*net/http.Request, *Conn) error) *Server

type Conn struct
    func (*Conn).Close() error
    func (*Conn).ID() string
    func (*Conn).Read() (Message, error)
    func (*Conn).Write(m Message) error

type Message struct
    field Message.Binary bool
    field Message.Data []byte

type Options struct
    field Options.Heartbeat time.Duration
    field Options.MaxBytes int64
    field Options.ReadTimeout time.Duration
    field Options.WriteTimeout time.Duration

type Server struct
    field Server.OnError func(error)
    func (*Server).Drain(ctx context.Context) error
    func (*Server).Push(id string, m Message) error
    func (*Server).ServeHTTP(w net/http.ResponseWriter, r *net/http.Request)
    func (*Server).Shutdown(ctx context.Context) error
~~~

### 客户端与中继

~~~text
func Dial(ctx context.Context, url string, header net/http.Header, o Options) (*Conn, error)
func Subscribe(ctx context.Context, client github.com/redis/go-redis/v9.UniversalClient, channel string, deliver func(string, Message) error, onError func(error)) (*Relay, error)

type Client struct
    field Client.Header net/http.Header
    field Client.History int
    field Client.Key func(Message) string
    field Client.MaxRetries int
    field Client.OnOpen func(*Conn) error
    field Client.Options Options
    field Client.RetryDelay time.Duration
    func (Client).Run(ctx context.Context, url string, consume func(Message) error) error

type Relay struct
    func (*Relay).Close() error
    func (*Relay).Publish(ctx context.Context, key string, m Message) error
~~~

## socketio

`github.com/hyperf/hf/socketio` · [源码](https://github.com/hyperf/hf/tree/main/socketio)

`New` 注册按命名空间划分的处理器，支持 Socket.IO 2.x 的 JSON 事件、ACK 和房间。`ServeHTTP` 要求直接用 WebSocket 连接，例如 `?EIO=3&transport=websocket`，不接受带 `sid` 的升级请求。协议不匹配时先检查客户端版本。

每条连接串行执行 `Handler`。用 `Socket.Request` 读取握手请求，通过 `ID` 和 `Namespace` 定位会话。客户端请求 ACK 时，处理器的结果作为一个参数返回。处理器报错会结束会话。

`Join` 要求房间名为 1 至 256 字节，每个 Socket 在所属命名空间内最多加入 256 个房间，包含连接时自动加入的 ID 房间。保留它时还可加入 255 个房间。`Leave` 退出房间。`Socket.Broadcast` 使用当前命名空间，`Server.Broadcast` 显式指定命名空间，发送者在房间内也会收到消息。跨实例时在启动前设置 `Publish`，让所有实例（包括发布方）订阅后调用 `Deliver` 完成本地分发。`Drain` 和 `Shutdown` 交给底层 [WebSocket 服务](#websocket) 处理。

~~~text
var ErrPacket error

func New(opts websocket.Options, handlers map[string]Handler) *Server

type Handler func(*Socket, string, []encoding/json.RawMessage) (any, error)

type Server struct
    field Server.Publish func(context.Context, string, websocket.Message) error
    func (*Server).Broadcast(ctx context.Context, namespace string, room string, event string, value any) error
    func (*Server).Deliver(key string, m websocket.Message) error
    func (*Server).Drain(ctx context.Context) error
    func (*Server).ServeHTTP(w net/http.ResponseWriter, r *net/http.Request)
    func (*Server).Shutdown(ctx context.Context) error

type Socket struct
    func (*Socket).Broadcast(room string, event string, value any) error
    func (*Socket).ID() string
    func (*Socket).Join(room string) error
    func (*Socket).Leave(room string)
    func (*Socket).Namespace() string
    func (*Socket).Request() *net/http.Request
~~~
