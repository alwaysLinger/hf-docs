# 响应与异常处理

[开发者手册](../README.md) · [请求与输入校验](request.md) · [中间件](middleware.md) · [路由](routing.md)

处理器返回 `(web.Response, error)`。操作成功时返回响应和 `nil`，失败时返回空响应和错误。框架在处理链结束后统一写出状态、响应头与正文。

## 返回 JSON 与响应头

将以下代码保存到[示例项目](routing.md)的 `modules/app/receipt.go`，运行 `hf generate .` 后重启。请求 `GET /receipts/42` 可看到 JSON 和 `Cache-Control` 响应头。

~~~go
package app

import (
    "net/http"
    "strconv"

    "github.com/hyperf/hf/src/web"
)

//hyperf:route GET /receipts/{id}
func ShowReceipt(r *http.Request) (web.Response, error) {
    id, err := strconv.ParseUint(r.PathValue("id"), 10, 64)
    if err != nil || id == 0 {
        return web.Response{}, &web.HTTPError{Status: 400, Message: "invalid receipt id"}
    }
    res, err := web.JSON(http.StatusOK, map[string]uint64{"id": id})
    if err != nil {
        return web.Response{}, err
    }
    res.Headers.Set("Cache-Control", "private, no-store")
    return res, nil
}
~~~

`web.JSON` 在返回前完成编码。先检查错误再改响应头，避免失败时操作空的 `Headers`。输出业务数据时只选择允许公开的字段，避免直接序列化带有内部信息的数据库对象。

| 目的 | 在处理器中使用 |
| --- | --- |
| 简短文本 | `return web.Text(200, "ok"), nil` |
| JSON | `return web.JSON(200, value)` |
| 创建成功 | 用 `web.JSON(201, value)` 构造响应，检查错误后通过 `res.Headers.Set("Location", path)` 标示资源地址 |
| 无正文 | `return web.Response{Status: http.StatusNoContent}, nil` |
| 重定向 | 返回 302 或 303，设置 `Location`。站内路径可用[命名路由](routing.md)生成 |
| 二进制数据 | `return web.Response{Status: 200, Headers: http.Header{"Content-Type": {"application/octet-stream"}}, Body: data}, nil` |

`Headers.Set` 替换同名头，`Headers.Add` 追加一个值。例如使用 `res.Headers.Add("Set-Cookie", cookie.String())` 追加独立的 `http.Cookie`。手动构造响应时要先分配 `http.Header`。

可返回的状态范围为 200–599，超出时框架改为 500。`web.JSON` 额外拒绝 204、205 和 304。`HEAD`、204、304 的响应不写正文。此接口会在内存中保留完整正文，较大的下载或持续推送应使用专门的流式处理器。

## 统一错误格式

`minimal` 模板已在 `modules/app/base.go` 提供 `*web.ExceptionChain`，默认使用 `web.JSONExceptions(nil)`。例如 `GET /receipts/abc` 会返回 400 和以下内容。

~~~json
{"status":400,"message":"Bad Request"}
~~~

`JSONExceptions` 使用标准 HTTP 状态描述，避免向客户端返回原始错误。需要业务错误码时，将专用处理器放在它前面。以下函数可以替换模板中已有的 `Exceptions`，并为该文件增加 `database/sql` 导入。不要重复注册同一类型的提供者。

~~~go
//hyperf:provide
func Exceptions() *web.ExceptionChain {
    missing := func(_ *http.Request, err error) (web.Response, bool) {
        if !errors.Is(err, sql.ErrNoRows) {
            return web.Response{}, false
        }
        res, encodeErr := web.JSON(404, map[string]string{"code": "record_missing"})
        return res, encodeErr == nil
    }
    return &web.ExceptionChain{missing, web.JSONExceptions(nil)}
}
~~~

只有在整个应用都把 `sql.ErrNoRows` 视为资源不存在时才使用这条映射。否则由业务层识别场景，再返回明确的领域错误。第一位返回 `true` 的处理器决定结果，返回 `false` 则继续查找。

| 错误 | `web.JSONExceptions` 返回 |
| --- | --- |
| 取消或超时 | 408，已断开连接的客户端可能收不到响应 |
| 表单授权拒绝 | 403 |
| 字段校验错误 | 422，`errors` 按字段列出规则名 |
| 带有标准 4xx 或 5xx 状态的 `*web.HTTPError` | 对应状态及标准描述 |
| 未匹配的错误或处理器 panic | 500 |

如果没有安装 JSON 异常处理器，默认文本处理可能直接发送 `HTTPError.Message`。请只写适合公开的消息。认证挑战、可用方法和重试时间可用 `web.WithErrorHeaders` 附加到错误上，框架会按最终状态筛选 `WWW-Authenticate`、`Allow` 和 `Retry-After`。

## 响应已开始写出

`Handled` 在写出前触发。`Terminated` 在写出后、请求作用域释放前触发。如果 `ResponseWriter.Write` 返回错误或只写入部分正文，`RequestEvent.Err` 会保留写入失败和已有的业务错误。可用 `errors.Is` 检查 `io.ErrShortWrite`，也可以用 `errors.As` 找到原始业务错误。

此时状态码已提交，框架不会再次调用异常处理器或追加错误正文。写入器发生 panic 时，终止事件仅记录固定描述，随后原 panic 继续交给 HTTP 服务器处理。写入成功只能说明写入器接收了数据，不能证明客户端已收到全部正文。
