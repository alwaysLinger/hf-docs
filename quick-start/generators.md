# 生成中间件、请求校验、切面和监听器

[开发手册](../README.md) · [命令行](cli.md) · [应用测试](testing.md)

下面在一个最小应用中组合四个生成器，实现统计文本长度的 `POST /note` 接口。需要已安装的 `hf`、Go 和可用的本地端口。示例无需数据库或 Redis。

~~~sh
hf new --preset minimal demo example.org/demo
cd demo
hf make middleware note
hf make request note
hf make aspect note
hf make listener note
~~~

每条命令都可在名称后指定项目目录，例如在父目录执行 `hf make middleware note demo`。名称以小写英文字母开头，后面可用小写字母、数字和下划线，最长 63 个字符。避开 Go 关键字和项目保留名。不同类型可以同名，已有的目标目录不会被覆盖。

| 源码目录 | 生成的能力 | 如何使用 |
| --- | --- | --- |
| `modules/middleware_note` | [中间件](../web/middleware.md) `Wrap` | 包装选定处理器，给正常返回的响应添加 `X-Content-Type-Options: nosniff`。不会自动修改全局中间件 |
| `modules/request_note` | [请求校验](../core/validation.md) `Bind` | 接收最多 16 KiB 的 JSON 请求体，要求 `text` 非空白且为 1 至 128 个 Unicode 码点。不提供授权函数时拒绝访问 |
| `modules/aspect_note` | [切面](../core/aop.md) `Normalize` | 调用生成的 `Service.Process`，在执行业务方法前去掉文本两端空白。只对显式声明的目标方法生效 |
| `modules/listener_note` | [事件](../core/events.md) `Event` 和优先级为 10 的监听器 `Handle` | 装配时自动注册。每次发布新的事件指针，成功后从 `Characters` 读取码点数 |

每个模块的 `entry.go` 可自由编辑。执行 `hf make` 时会自动生成装配和所需的方法包装。手工修改声明后运行 `hf generate .`，避免直接修改 `wired/` 或 `zz_hyperf_weave.gen.go`。

## 为已有函数生成切面

`hf make aspect` 创建 weave 示例模块。已有普通函数或方法可用 `hf aop gen` 在目标包内生成切面和显式 Bind。以下命令使用[迁移后的 Reader](../core/aop-migration.md)。

~~~sh
hf aop gen --dry-run --kind around --name Audit ./modules/catalog Reader.ReadOne
hf aop gen --kind around --name Audit ./modules/catalog Reader.ReadOne
hf go test ./modules/catalog
~~~

编辑 `modules/catalog/aop_Audit_hook.go` 添加业务逻辑。重复生成同名符号会报错。默认模板 point 可读取连接点，before 用于前置处理，guard 需要目标以 error 结尾，around 通过强类型 next 调用下游。

## 接入一条路由

四个生成器都不会自动添加 HTTP 路由。在应用根目录新建 `modules/note/entry.go`，写入以下代码。示例只在本机演示公开接口。处理受限数据时，请把 `validation.Allow` 换成应用自己的授权函数。

~~~go
package note

import (
    "net/http"

    "example.org/demo/modules/aspect_note"
    "example.org/demo/modules/listener_note"
    "example.org/demo/modules/middleware_note"
    "example.org/demo/modules/request_note"
    "github.com/hyperf/hf/src/event"
    "github.com/hyperf/hf/src/kernel"
    "github.com/hyperf/hf/src/validation"
    "github.com/hyperf/hf/src/web"
)

//hyperf:route POST /note
func Count(r *http.Request, bus *event.NamedDispatcher) (web.Response, error) {
    handle := middleware_note.Wrap(func(req *http.Request) (web.Response, error) {
        in, err := request_note.Bind(req, validation.Allow)
        if err != nil {
            return web.Response{}, err
        }
        text, err := new(aspect_note.Service).Process(req.Context(), in.Text)
        if err != nil {
            return web.Response{}, err
        }
        e := &listener_note.Event{Text: text}
        if err := kernel.Publish(req.Context(), bus, e); err != nil {
            return web.Response{}, err
        }
        return web.JSON(200, map[string]int{"characters": e.Characters})
    })
    return handle(r)
}
~~~

运行以下命令启动应用。

~~~sh
hf generate .
hf check .
go test ./...
go run . serve 127.0.0.1:19503
~~~

在另一个终端发送两次请求。

~~~sh
curl -i -H 'Content-Type: application/json' -d '{"text":"  你好  "}' http://127.0.0.1:19503/note
curl -i -H 'Content-Type: application/json' -d '{"text":"  "}' http://127.0.0.1:19503/note
~~~

第一次返回状态码 200、响应头 `X-Content-Type-Options: nosniff` 和正文 `{"characters":2}`。第二次在请求校验时被拒绝，最小应用的 JSON 异常处理器返回 422，切面和监听器均不会执行。用 Ctrl+C 停止服务。
