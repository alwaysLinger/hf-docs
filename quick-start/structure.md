# 目录结构

[开发手册](../README.md) · [快速入门](overview.md) · [命令行](cli.md)

想改问候语的格式，打开 `modules/service_greeting/entry.go`。想知道请求为什么会进入这个文件，在项目根目录运行 `hf explain 'POST /services/greeting'`。业务逻辑写在 `modules/` 里，HF 根据其中的声明生成 `wired/` 下的装配代码，把入口和依赖连起来。

## 应用文件

这里沿用[问候服务](overview.md)。如果还没有这个项目，在框架仓库外执行下面两条命令。第二条命令末尾的 `hello` 指定要修改的项目目录。

~~~sh
hf new --preset minimal hello example.org/hello
hf make service greeting hello
~~~

| `hello/` 下的路径 | 何时打开它 |
| --- | --- |
| `modules/service_greeting/entry.go` | 修改问候服务的请求类型、业务规则或各入口的参数处理 |
| `modules/app/base.go` | 定制首页、公共配置、健康检查、就绪检查或应用信息 |
| `config/` | 设置应用默认值，按环境覆盖配置 |
| `modules/hfrpc/`、`modules/hfjobs/` | 定制多个服务共用的 RPC 服务端或任务注册表，保留其他入口需要的注入依赖 |
| `main.go` | 查看应用如何创建，以及命令行参数如何交给内核 |
| `main_test.go` | 查看应用启动和内置入口的内存测试，添加业务测试 |
| `AGENTS.md` | 查看给编程助手的项目指南，开发约定或验证流程变化时同步更新 |
| `wired/zz_hyperf.gen.go`、`wired/manifest.json` | 排查生成的装配代码和声明清单。修改源码声明后用 `hf generate .` 更新 |
| `framework/` | 核对随附的 Go 运行时，或[切换到固定模块版本](install.md#升级和回退) |
| `dist/app`、`dist/SHA256SUMS` | 执行 `hf build` 后才会出现。部署时一起取用，重建时可[覆盖已校验的产物](cli.md#覆盖构建) |

提交应用时，一并提交生成的装配文件和模块依赖清单。默认项目的 `go.mod` 用 `replace` 指向 `./framework`，因此也要保留这个目录。

## 一次请求的执行过程

新项目的 `main.go` 先监听退出信号，再通过 `wired.BuildContext(ctx)` 装配配置、共享依赖、监听器和路由。运行 `go run . serve` 时，`kernel.RunContext` 启动 HTTP 服务。已有项目可以[对照新入口迁移](../core/lifecycle.md#迁移已有入口)。

以 `POST /services/greeting` 为例，请求到达后会经过以下步骤。

1. 路由匹配成功，框架为这次调用创建独立的上下文和依赖作用域。
2. 生成的适配函数把共享的 `Processor` 和本次调用专用的 `*Call` 传给 `HTTP`。
3. `HTTP` 把请求体读入 `Input`，调用 `Service.Execute`。成功时，它把 `Output` 编码为 JSON。如果服务拒绝空白文本，它就返回 422。
4. 请求结束时，框架释放本次调用的资源。共享服务等应用级资源一直保留到[应用停机](../core/lifecycle.md)。

想核对依赖的生命周期，查看 `NewService` 上的 `//hyperf:bind Processor` 和 `NewCall` 上的 `//hyperf:provide scoped`。前者指定接口实现，后者限定每次调用各用一份实例。详见[依赖注入](../core/di.md)。

## 添加业务包

需要 HF 扫描声明的包放在 `modules/` 下，同一个包的函数和类型可以分散在多个 Go 文件里。纯计算逻辑和协议类型可以放在普通 Go 包中，由业务模块导入。一组服务要供多个项目复用时，可以做成[独立组件](../core/components.md)。

例如，在应用根目录执行 `hf make listener note`，然后修改 `modules/listener_note/entry.go` 中的事件和监听器。用 `hf describe listeners` 检查注册结果。中间件、请求和切面的目录命名遵循[同样的规则](generators.md)。手动修改声明或依赖关系后，运行 `hf generate .`。

使用 weave 时，`hf describe aspects` 能列出切面声明（见[切面包装与代码生成](../core/aspect.md)）。使用[编译期 AOP](../core/aop.md) 时，无论目标是本包、兄弟包还是第三方模块依赖，都直接在模块 Go 源码中用 `aop.Weave` 或 `aop.Match(...).In(pkgPath)` 声明绑定（不再需要单独的 `.hf/aop/` 目录）；复用的切面结构体和函数可以单独放在策略包。`hf aop gen` 创建的 `aop_<名称>_aspect.go` 可以直接编辑。编译器生成的入口只在本次构建中生效，用 `hf aop preview` 查看，按需用 `hf aop sync` 把快照写入源码注释。

`hf build` 和 [`hf run`](cli.md#从源码运行应用) 通过临时 Go overlay 加入[帮助、命令清单、版本和路由查询](cli.md#部署环境的只读查询)，应用根目录不会多出源码文件。`go run .` 直接使用原有的 `main.go`，适合调用业务命令。
