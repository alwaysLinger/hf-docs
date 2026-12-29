# 中间件

[开发者手册](../README.md) · [路由与分组](routing.md) · [请求](request.md) · [响应与异常处理](response.md)

`web.Middleware` 接收下一个 `web.Handler`，返回包装后的处理器。可以在调用 `next(r)` 之前检查身份，在它返回后补充响应头或记录耗时。直接返回响应或错误可以提前结束本次请求。

要从一个可运行的包装函数开始，可用 `hf make middleware note` 生成 `modules/middleware_note/entry.go`。把 `Wrap` 显式应用到处理器后，成功响应会带上 `X-Content-Type-Options: nosniff`。生成文件本身不会修改全局中间件。参见[单接口示例](../quick-start/generators.md)。

## 给应用增加全局中间件

将以下代码保存到[示例项目](routing.md)的 `modules/app/middleware.go`，重新运行 `hf generate .` 并启动。请求 `curl -i http://127.0.0.1:19503/healthz` 会得到 `Cache-Control: no-store`。

~~~go
package app

import (
    "net/http"

    "github.com/hyperf/hf/src/web"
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

此例只修改下游直接返回的响应。下游将错误交给异常处理器时，错误响应会在中间件退出之后生成。需要为异常响应也加同样的头，请在[异常处理器](response.md)中设置。

## 只保护一组接口

若已有身份服务提供 `web.Authenticator`，可以复用同一套认证、权限与限流策略。将下列函数保存到 `modules/app/access.go`，在构造路由时把验证函数与业务处理器传给 `privateRoutes`，再把结果展开传给 `web.NewRouter(nil, routes...)`。

~~~go
package app

import (
    "time"

    "github.com/hyperf/hf/src/web"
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

请求 `GET /v1/orders` 需携带一个 `Authorization: Bearer …` 头。验证函数签名是 `func(context.Context, string) (web.Principal, error)`。验证成功时填入稳定、非秘密的 `Subject` 和权限列表 `Scopes`。无效凭据返回 `web.ErrInvalidToken`，验证服务自身故障返回其他错误。使用 TLS，并且避免记录令牌。

业务处理器用 `p, ok := web.PrincipalFrom(r.Context())` 读取身份副本。权限检查要求同时具有上述两项权限，名称区分大小写。处理具体资源时仍应按租户和资源归属过滤查询。

| 发生位置 | 默认结果 |
| --- | --- |
| 未提供凭据、凭据无效或验证器返回非法主体 | 401，附带认证挑战 |
| 重复提交认证头 | 400 |
| 权限不足 | 403 |
| 验证服务故障 | 503 |
| 当前主体没有可用令牌 | 429 和 `Retry-After` |
| 新主体进入时主体表已满且暂时无法回收 | 503 和 `Retry-After` |

示例每个主体初始有 30 个令牌，每 2 秒补充一个，最多保留 1024 个主体。每次通过限流即扣减，下游失败也不返还。共享同一限流器的路由共用配额。计数保存在进程内，重启会重置，多副本需要额外协调。

## 控制执行顺序

请求依次进入应用全局中间件、路由器全局中间件、外层组、内层组、路由自身中间件，最后调用处理器。响应按相反方向返回。每组内部按切片顺序进入。单条路由的中间件放在 `web.Route.Middleware`，例如将[上传解析](request.md)放在认证和配额检查之后。

- 404、405 也经过全局中间件。在全局要求认证时，未登录用户可能先收到 401。公开健康检查可放在受保护组之外。
- JSON 预处理早于所有上述中间件。语法错误和过大的 JSON 请求直接进入异常链。入口超时和请求大小应在服务配置中单独设置。
- 包装函数在装配路由时运行，返回的闭包会被并发复用。请求数据放在内层函数局部变量中。传递上下文时从 `r.Context()` 派生，用 `next(r.WithContext(ctx))` 保留取消、请求范围和已有身份。

## 避免重复执行业务

每次调用 `next(r)` 都会重新执行后续处理器。若第一次创建订单成功，第二次返回冲突，外层只返回第二次的错误，客户端就只会看到冲突响应。第一次写入仍可能有效。请求级实例由两次调用共享，终止事件和作用域清理仍按整个请求执行一次。

拒绝请求时直接返回。放行时调用一次 `next`，保存结果再处理响应头。需要重试的写操作应在业务层使用幂等键，避免重放整个中间件链。
