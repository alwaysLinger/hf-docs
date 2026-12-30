# 请求与输入校验

[开发者手册](../README.md) · [路由](routing.md) · [中间件](middleware.md) · [响应与错误](response.md) · [验证器](../core/validation.md)

处理器通过 `*http.Request` 接收请求。将 `r.Context()` 传给下游数据库或网络调用，让超时与客户端断开能结束相关工作。普通输入可以按键读取，有明确数据结构的接口建议使用绑定。

| 需求 | 入口 |
| --- | --- |
| 路由参数、请求头、Cookie | `r.PathValue("id")`、`r.Header.Get("Accept")`、`r.Cookie("sid")` |
| 单个查询参数或嵌套 JSON | `web.Inputs(r).Query("page")`、`web.Inputs(r).Post("lines.0.name")` |
| 路径、查询和正文分别绑定 | `web.Bind` |
| PATCH 只更新传入的字段 | `web.Bind` 和 `web.Optional[T]` |
| 只接收 JSON 对象，含嵌套结构体 | `web.BindJSON` |
| 文件和普通表单字段一起上传 | 给路由挂载 `web.Upload` 后使用 `web.Uploads(r)` |

要接收带有 `text` 字段的 JSON，可用 `hf make request note` 生成 `modules/request_note/entry.go`。生成的 `Bind` 接受请求和授权函数，缺省授权会拒绝请求。按业务需要修改字段和规则，再在处理器里调用。详见[请求校验示例](../quick-start/generators.md)。

要保留局部更新中每个字段的传入状态，可以用 [`hf make request --patch product`](../quick-start/generators.md#生成-patch-请求) 创建带 `web.Optional` 字段的请求模块。生成后在自己的 PATCH 处理器中调用 `request_product.Bind(r, authorize)`，按[字段是否传入](#用-patch-区分省略和零值)构造修改集。

## 指定每个字段的来源

在[路由示例](routing.md)的 `modules/app/preview.go` 中加入以下处理器。它只回显校验后的数据，适合先确认客户端请求格式。

~~~go
package app

import (
    "net/http"

    "github.com/hyperf/hf/validation"
    "github.com/hyperf/hf/web"
)

type PreviewInput struct {
    ID     uint64   `bind:"path,id" json:"id"`
    Notify bool     `bind:"query,notify,optional" json:"notify"`
    Title  string   `bind:"json,title" json:"title"`
    Tags   []string `bind:"json,tags,optional" json:"tags,omitempty"`
}

//hyperf:route POST /products/{id}/preview
func Preview(r *http.Request) (web.Response, error) {
    form := validation.FormRequest[PreviewInput]{
        Authorize: validation.Allow,
        Fields: []validation.Field{
            {Path: "title", Rules: []validation.Rule{
                validation.Required(), validation.Length(2, 40),
            }},
        },
    }
    input, err := web.Bind(r, 4096, form)
    if err != nil {
        return web.Response{}, err
    }
    return web.JSON(http.StatusOK, input)
}
~~~

执行 `hf generate .` 并启动服务，发送一条带查询参数的 JSON 请求。

~~~bash
curl -i 'http://127.0.0.1:19503/products/42/preview?notify=false' \
  -H 'Content-Type: application/json' \
  -d '{"title":"茶杯","tags":["陶瓷","蓝色"]}'
~~~

输出中 `id` 为数字 42，`notify` 为布尔值 `false`。给正文加上 `"id":7` 会收到 400，因为接口只允许从路径取编号。将标题改为空字符串会收到 422。`validation.Allow` 允许所有调用者通过表单授权，省略 `Authorize` 默认拒绝。实际修改数据前仍应检查资源归属。

- `bind` 的第三段 `optional` 允许省略该键。省略时返回 Go 零值，校验期间仍能区分省略和显式传入的零值。需要非空文本时另加 `Required()`。
- `path` 会解码一次，`query` 和 `form` 遵循 URL 编码规则。表单使用 `application/x-www-form-urlencoded`。`json` 使用 `application/json`。一个结构体只能选择一种正文来源，仅绑定路径和查询时正文必须为空。
- `Bind` 处理扁平结构体，支持字符串、布尔、整数和 `[]string`。布尔值用 `true` 或 `false`。重复的查询或表单键应绑定到 `[]string`。未知输入键、重复标量、普通字段收到 `null` 或数字类型错误返回 400。校验的 `Path` 按 `json` 标签命名。
- `4096` 是原始查询串与请求体各自的字节上限。超出时分别返回 414 和 413，媒体类型不匹配返回 415。两种绑定都会消费正文，请选一种调用。

## 用 PATCH 区分省略和零值

修改商品时，省略 `enabled` 表示保持原状，发送 `false` 表示停用。用 `web.Optional[bool]` 接收这个字段。调用 `v, ok := input.Enabled.Get()`，仅在 `ok` 为真时写入 `v`。如果业务允许清空备注，可用 `web.Optional[*string]` 区分省略、空字符串和 `null`。

在应用根目录用 `go doc github.com/hyperf/hf/web.Optional` 确认运行时支持这个类型。升级 CLI 不会替换已有项目的离线运行时。在[最小应用](../quick-start/overview.md)中新增 `modules/app/patch.go`。这个公开接口只预览变更，不写数据库。

~~~go
package app

import (
	"net/http"

	"github.com/hyperf/hf/validation"
	"github.com/hyperf/hf/web"
)

type EditProduct struct {
	Enabled web.Optional[bool]    `bind:"json,enabled,optional" json:"enabled"`
	Quota   web.Optional[int64]   `bind:"json,quota,optional" json:"quota"`
	Remark  web.Optional[*string] `bind:"json,remark,optional" json:"remark"`
}

//hyperf:route PATCH /products/preview
func PreviewEdit(r *http.Request) (web.Response, error) {
	input, err := web.Bind(r, 4096, validation.FormRequest[EditProduct]{
		Authorize: validation.Allow,
		Fields: []validation.Field{
			{Path: "remark", Nullable: true, Rules: []validation.Rule{
				validation.String(), validation.Length(0, 500),
			}},
		},
	})
	if err != nil {
		return web.Response{}, err
	}
	changes := make(map[string]any)
	if v, ok := input.Enabled.Get(); ok {
		changes["enabled"] = v
	}
	if v, ok := input.Quota.Get(); ok {
		changes["quota"] = v
	}
	if v, ok := input.Remark.Get(); ok {
		changes["remark"] = v
	}
	return web.JSON(http.StatusOK, changes)
}
~~~

运行 `hf generate .`、`hf check .` 后，用 `go run . serve 127.0.0.1:19503` 启动服务，在另一终端发送以下请求。也可以直接运行[应用测试](../quick-start/testing.md#测试-patch-部分更新)。

~~~bash
curl -i -X PATCH http://127.0.0.1:19503/products/preview \
  -H 'Content-Type: application/json' -d '{"enabled":false,"quota":0}'
~~~

| 请求体 | 预览结果 | 写入时的处理 |
| --- | --- | --- |
| `{}` | `{}` | 完成授权和资源检查后跳过更新和通知 |
| `{"enabled":false,"quota":0}` | 保留两个键及其零值 | 只改启用状态和配额 |
| `{"remark":null}` | `{"remark":null}`，`Get()` 返回 `nil, true` | 有清空权限时写入 SQL NULL |
| `{"remark":""}` | `{"remark":""}`，得到指向空串的指针 | 写入空串 |
| `{"enabled":null}` 或 `{"quota":"0"}` | 400 | 无写入 |
| 备注超过 500 个 Unicode 码点 | 422，`errors.remark` 包含 `length` | 无写入 |

- `bind` 的第三段 `optional` 决定能否省略字段，去掉它时缺键会触发必填校验。`Optional[T]` 只负责记录是否传入。校验仍按 `json` 标签检查原始标量或空值，参见[缺失、空值和类型](../core/validation.md#缺失空值和类型)。
- 仅支持 `web.Bind` 中的 `json` 来源，`T` 可用字符串、布尔值、带符号或无符号整数（不含 `uintptr`）及其单层指针。包装切片、嵌套包装、双层指针或绑定到查询串均属配置错误。将包装类型留在输入结构体中。用 `Get()` 取值，不要直接将其作为响应或模型字段。`BindJSON` 沿用标准 JSON 解码规则。
- JSON 键必须精确匹配。重复键、大小写变体、未知键和尾随文档返回 400。结构检查通过后执行授权，再执行字段规则。绑定失败只返回零值结构体和错误。以上状态码以启用 `web.JSONExceptions` 为前提。
- 实际写入时将 `validation.Allow` 换为业务授权，检查资源归属和每个字段的修改权限，按白名单收集列。用 [`UpdateColumnsWhere`](../data/database.md#带条件的局部更新) 在写入时核对租户、软删除状态和版本。`UpdateColumns` 只按主键更新，使用时需另行保护这些条件。需要模型事件时参见 [ORM 局部更新](../data/orm.md)。

## 按键读取与嵌套 JSON

给定查询串 `?item=&lang=zh&lang=en` 和 JSON 正文 `{"item":{"qty":0},"remark":null}`，可以用 `in := web.Inputs(r)` 获取输入视图。第二个返回值表明键是否存在。

| 调用 | 值 | 存在 |
| --- | --- | --- |
| `in.Query("lang")` | `"en"` | 是 |
| `in.Post("item.qty")` | `json.Number("0")` | 是 |
| `in.Post("remark")` | `nil` | 是 |
| `in.Get("item")` | 空字符串 | 是 |
| `in.Get("item.qty")` | `nil` | 否 |

`Get` 会让查询串同名顶层键覆盖整个 JSON 子树。需要保证数值只来自正文时选择 `Post` 或 `BindJSON`。后者接受嵌套结构体，拒绝未知字段，字段大小写和同名键处理遵循 Go 的 `encoding/json`。

`web.NewServer` 在路由和中间件前解析 `application/json`、`text/json`，成功后恢复正文供绑定读取。生成应用的全局上限默认 1 MiB，可通过 `HF_HTTP_MAX_JSON_BYTES` 设置正整数字节数。端点的上限只能进一步收紧。普通表单和文件上传各自设置限制。

## 表单和 JSON 的类型差异

同一个字段的实际类型取决于绑定方式。用 `BindJSON[map[string]any]` 时，JSON 数字保留为 `json.Number`。用 `Bind` 将表单字段绑定到字符串时，校验器收到文本。改用整数类型会先尝试转换，无法转换时返回 400。

| 规则 | JSON | 表单绑定到字符串 | 校验结果 |
| --- | --- | --- | --- |
| `Integer()` | `{"x":"7"}` | `x=7` | 422，`x.integer` |
| `Boolean()` | `{"x":1}` | `x=1` | 422，`x.boolean` |
| `RequiredIf("id", 1)` | `{"id":"1"}` | `id=1` | 字符串与数字不相等，允许缺少 x |
| `Same("y")` | `{"x":null}` | `x=` | 两种输入均与缺失的 y 不匹配，返回 422 |
| `Same("y")` | `{"x":"  ","y":"a"}` | `x=++&y=a` | 422，`x.same` |

表单没有 JSON 的 `null`，`x=` 表示存在且为空字符串。上表假设字段允许缺省、未设置 `Nullable`，并启用了 `JSONExceptions`。校验失败后应立即返回错误，避免执行业务写入。

## 接收上传文件

以下代码可保存为 `modules/app/upload.go`。这个独立示例和路由章节的 `ShopRoutes` 都提供 `*web.Router`。同一应用只能注册一个这样的提供者。已有 `ShopRoutes` 时，可将这里的上传中间件和命名路由合并到它的路由表。此接口只演示读取上传文件的长度与类型。

~~~go
package app

import (
    "net/http"

    "github.com/hyperf/hf/web"
)

//hyperf:provide
func UploadRoutes() (*web.Router, error) {
    upload, err := web.Upload(web.UploadLimits{
        MaxBytes: 2 << 20, MaxFileBytes: 1 << 20, MaxFiles: 1,
        AllowedTypes: []string{"image/jpeg", "image/png"},
    })
    if err != nil {
        return nil, err
    }
    return web.NewRouter(nil, web.NamedRoute{Name: "photo.inspect", Route: web.Route{
        Method: "POST", Pattern: "/photos", Middleware: []web.Middleware{upload},
        Handle: func(r *http.Request) (web.Response, error) {
            form, ok := web.Uploads(r)
            if !ok || len(form.Files["photo"]) != 1 {
                return web.Response{}, &web.HTTPError{Status: 400, Message: "expected photo"}
            }
            file := form.Files["photo"][0]
            return web.JSON(200, map[string]any{"size": file.Size, "type": file.ContentType})
        },
    }})
}
~~~

用 `curl -F 'photo=@cup.png' http://127.0.0.1:19503/photos` 发送本地图片。`MaxBytes` 包括整份 multipart 的分隔符和各部分头部。`AllowedTypes` 必填，内容检测最多读取前 512 字节，保存前仍应校验完整内容。

将上传中间件放在认证和配额检查之后。普通字段保存在 `form.Values`。读取文件时调用 `file.Open()` 并关闭返回的流。处理器返回后临时文件会被清理，需要异步处理时先复制到业务存储。

当客户端中断上传或停机超出宽限期时，未完成的上传不会进入业务处理器。上传中间件退出时会关闭文件并清理临时目录。连接已断开时，服务端的 408 只代表内部处理结果，客户端可能收不到它。

临时目录空间耗尽时，即使前面的文件已经写完，整批上传也会失败。默认返回 500，业务处理器不会收到部分数据。中间件在返回前关闭已打开的文件并尝试删除本批目录。将 `TempDir` 指向可监控的独立目录，检查容量和文件系统权限后再重试。自定义错误响应时避免向客户端公开临时路径。
