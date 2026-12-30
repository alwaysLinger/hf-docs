# 中间件

[开发手册](../README.md) · [路由与分组](routing.md) · [请求](request.md) · [响应与异常处理](response.md)

`web.Middleware` 接收下一个 `web.Handler`，返回包装后的处理器。可以在 `next(r)` 前检查身份，返回后补充响应头或记录耗时。拒绝请求时直接返回响应或错误，放行时只调用一次 `next(r)`。

只给单个接口加响应头时，运行 `hf make middleware note`，再用 `modules/middleware_note/entry.go` 中的 `Wrap` 包装处理器。成功响应会带上 `X-Content-Type-Options: nosniff`。生成文件不会改变全局配置，完整用法见[单接口示例](../quick-start/generators.md)。

## 给应用增加全局中间件

要禁止缓存所有正常返回的响应，在[示例项目](routing.md#注册第一个接口)中新建 `modules/app/middleware.go`。

~~~go
package app

import (
    "net/http"

    "github.com/hyperf/hf/web"
)

func noStore(next web.Handler) web.Handler {
    return func(r *http.Request) (web.Response, error) {
        res, err := next(r)
        if err != nil {
            return web.Response{}, err
        }
        if res.Headers == nil {
            res.Headers = make(http.Header)
        } else {
            res.Headers = res.Headers.Clone()
        }
        res.Headers.Set("Cache-Control", "no-store")
        return res, nil
    }
}

//hyperf:provide
func Global() *web.GlobalMiddleware {
    return &web.GlobalMiddleware{noStore}
}
~~~

重新执行 `hf generate .` 并启动服务。运行 `curl -i http://127.0.0.1:19503/healthz`，应看到 `Cache-Control: no-store`。

`noStore` 先复制已有的响应头，再修改副本。如果下游返回错误，`noStore` 会直接把错误交给框架。此时中间件已经退出，错误响应稍后才生成。要给它加上相同的头，请在[异常处理器](response.md#统一错误格式)中设置。

## 只保护一组接口

假设 `GET /v1/orders` 需要登录、两项权限和访问配额，而健康检查要对外开放。把认证、权限检查和限流都挂在 `/v1` 组上，按这个顺序执行。未通过权限检查的请求不会消耗配额。

在 `modules/app/access.go` 中定义以下函数。构造路由时，将身份服务的验证函数和订单处理器传给 `privateRoutes`，检查返回的错误，再把路由切片传给 `web.NewRouter(nil, routes...)`。

~~~go
package app

import (
    "time"

    "github.com/hyperf/hf/web"
)

func privateRoutes(verify web.Authenticator, list web.Handler) ([]web.NamedRoute, error) {
    quota, err := web.RateLimit(30, time.Minute, 1024)
    if err != nil {
        return nil, err
    }
    return web.NamedGroup("/v1", []web.Middleware{
        web.Bearer(verify),
        web.RequireScopes("orders:read", "store:member"),
        quota,
    }, web.NamedRoute{
        Name: "orders.list",
        Route: web.Route{Method: "GET", Pattern: "/orders", Handle: list},
    }), nil
}
~~~

客户端通过 TLS 发送一个 `Authorization: Bearer …` 请求头。不要记录令牌。

验证函数 `web.Authenticator` 的签名为 `func(context.Context, string) (web.Principal, error)`。成功时返回权限列表 `Scopes` 和稳定、非敏感的主体标识 `Subject`。标识不能为空或带首尾空白，最长 256 字节。

凭据无效时返回 `web.ErrInvalidToken`，验证服务故障时返回其他错误。

处理器可用 `p, ok := web.PrincipalFrom(r.Context())` 取得身份副本。这里要求同时拥有 `orders:read` 和 `store:member`，名称区分大小写。查询订单时仍需按租户和资源归属过滤。

| 请求被拒绝的原因 | 默认响应 |
| --- | --- |
| 缺少凭据、凭据无效或主体标识不合法 | 401，附带 `WWW-Authenticate` |
| 重复提交认证头 | 400 |
| 缺少任一必要权限 | 403 |
| 验证服务故障 | 503 |
| 当前主体用完配额 | 429，附带 `Retry-After` |
| 主体表已满，暂时没有可回收的条目供新主体使用 | 503，附带 `Retry-After` |

示例最多记录 1,024 个主体。每个主体初始有 30 个令牌，按每 2 秒一个的速率补充。请求通过限流检查就会扣减一个令牌，下游失败也不返还。复用同一限流器的路由共享配额。计数保存在进程内，重启后重置，多副本共享配额需要额外协调。

## 控制执行顺序

请求按下图进入，响应沿原路返回。同一层的中间件按切片顺序执行。

~~~text
应用全局 → 路由器全局 → 外层组 → 内层组 → 单条路由 → 处理器
~~~

单条路由的中间件放在 `web.Route.Middleware`。例如将[上传解析](request.md#接收上传文件)放在认证和配额检查之后，就能在读取文件前拒绝无权上传的请求。

404 和 405 也会经过全局中间件。若全局要求认证，未登录的用户可能先收到 401。需要公开健康检查时，只在受保护的组上要求认证。

JSON 预处理比全局中间件更早。语法错误和超出全局大小限制的 JSON 会直接进入异常处理链。入口超时和请求大小要在服务配置中单独设置。

包装函数在装配路由时运行，返回的闭包会被多个请求并发调用。把请求数据放在内层函数的局部变量中。需要传递上下文时从 `r.Context()` 派生，再调用 `next(r.WithContext(ctx))`，以保留取消信号、请求作用域和已有身份。

## 避免重复执行业务

假设第一次调用 `next(r)` 已成功创建订单，第二次调用因订单重复而失败。如果外层只返回第二次的错误，客户端会看到冲突，数据库里却已有订单。

同一请求的两次调用共用请求级实例，终止事件和作用域清理也只执行一次。要检查或修改下游响应，保存第一次调用的结果即可。写操作需要重试时，在业务层使用幂等键，避免重放整条中间件链。
