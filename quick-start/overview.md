# 创建第一个服务

[开发手册](../README.md) · [安装](install.md) · [目录结构](structure.md) · [应用测试](testing.md)

把“你好”交给问候服务，命令行会输出 `command:greeting:你好`，HTTP 返回的值则是 `http:greeting:你好`。这两次调用共用一个 Go 方法。下面先跑通两个入口，再看看结果中的三段文字分别从哪里来。

## 创建应用

确认终端能运行 `hf version`。在框架仓库外选一个工作目录，确保其中还没有 `hello` 目录。

~~~sh
hf new --preset minimal hello example.org/hello
cd hello
hf make service greeting
hf check .
go run . service greeting 你好
~~~

`hello` 是应用目录，`example.org/hello` 是它的 Go 模块路径。`hf make service` 创建问候服务并注册命令、HTTP、RPC 和任务入口。`hf check .` 检查源码声明和生成的装配代码是否一致。

最后一条命令应输出 `command:greeting:你好`。接下来的命令都在 `hello` 目录执行。项目根目录的 [`AGENTS.md`](structure.md) 也列出了常用的开发和验证命令。

## 启动 HTTP 服务

~~~sh
go run . serve 127.0.0.1:9501
~~~

看到 `LISTEN 127.0.0.1:9501` 后，保持服务运行，在第二个终端用支持 `--json` 的 curl 发送请求。

~~~sh
curl -fsS http://127.0.0.1:9501/
curl -fsS http://127.0.0.1:9501/healthz
curl -fsS --json '{"text":"你好"}' http://127.0.0.1:9501/services/greeting
~~~

首页返回 `{"method":"GET","message":"Hi, HF."}`，健康检查返回 `ok`。第三个请求才会调用问候服务。

~~~json
{"value":"http:greeting:你好"}
~~~

再传一段只有空格的文本。这次使用 `-i` 查看响应头，应该能看到状态码 422。

~~~sh
curl -i --json '{"text":"   "}' http://127.0.0.1:9501/services/greeting
~~~

## 改一次配置

在第一个终端按 Ctrl+C 停止服务，让下面这次命令行调用使用新前缀。

~~~sh
HF_CFG__SERVICES__GREETING__PREFIX=welcome go run . service greeting 你好
~~~

这次输出 `command:welcome:你好`。对照三次成功的调用，就能看出每一段的来源。

| 调用方式 | 入口类型 | 配置 `services.greeting.prefix` | 业务输入 |
| --- | --- | --- | --- |
| 命令行 | `command` | `greeting` | 第一个业务参数 `你好` |
| HTTP | `http` | `greeting` | JSON 的 `text` 字段 `你好` |
| 命令行，临时覆盖配置 | `command` | `welcome` | 第一个业务参数 `你好` |

环境变量中的双下划线分隔[配置路径](../core/config.md)的层级。这里把变量写在命令前，只对这次运行生效。

## 查看服务入口

打开 `modules/service_greeting/entry.go`。`Command` 从命令行参数构造 `Input`，`HTTP` 从请求体读取 `Input`。两者都通过 `Processor` 接口调用 `Service.Execute`。这个方法从本次调用的上下文取得入口类型，读取配置前缀，再拼上输入文本。它也负责拒绝空白文本，`HTTP` 将这个错误转换为 422。

想从路径找到处理函数，或在业务子目录[查命令用法](cli.md#从源码查询应用命令)，可以执行这两条命令。括号让目录切换只在子进程内生效。

~~~sh
hf describe routes --method POST --path /services
(cd modules/service_greeting && hf help --app service greeting)
~~~

第一条会列出 `POST /services/greeting` 对应的 Go 函数和源码位置，第二条会显示 `service greeting TEXT`。

## 加一个自己的接口

现在添加 `GET /status/{name}`，让它把路径中的名称和状态一起返回。新建 `modules/status` 目录，将下列代码保存为 `modules/status/entry.go`。

~~~go
package status

import (
	"net/http"

	"github.com/hyperf/hf/web"
)

//hyperf:route GET /status/{name}
func Show(req *http.Request) (web.Response, error) {
	return web.JSON(http.StatusOK, map[string]string{
		"name":  req.PathValue("name"),
		"state": "ready",
	})
}
~~~

`//hyperf:route` 声明了新路由。重新生成装配，检查这条路由指向的函数，再运行测试并启动应用。

~~~sh
hf generate .
hf explain 'GET /status/{name}'
go test ./...
go run . serve 127.0.0.1:9501
~~~

在第二个终端运行 `curl -fsS http://127.0.0.1:9501/status/shop`，应看到 `{"name":"shop","state":"ready"}`。

用 `go run .` 启动后，改动函数体需要重新编译并启动。修改路由、依赖或切面声明时，还要先执行 `hf generate .`。开发时也可以让 [`hf dev` 自动重启](cli.md#开发时自动重启)。

## 核对构建结果

在第一个终端按 Ctrl+C 停止服务。首次构建时，应用目录中应当还没有 `dist/`。

~~~sh
hf build .
./dist/app service greeting --help
./dist/app describe routes
~~~

帮助中应当仍有 `service greeting TEXT`，路由清单中应当能看到问候接口和刚添加的 `GET /status/{name}`。这份清单记录的是构建时的声明。以后要保留旧版本，先移走 `dist/` 再构建。可以替换旧版本时，使用 [`hf build --force .`](cli.md#覆盖构建)。

接下来可以[给问候服务写测试](testing.md)，或了解[怎样校验请求参数](../web/request.md)。
