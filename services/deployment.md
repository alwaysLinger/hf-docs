# 构建、部署与优雅停机

[开发手册](../README.md) · [配置](../core/config.md) · [应用生命周期](../core/lifecycle.md) · [指标与追踪](observability.md)

同一个 `dist/app` 可以运行 HTTP 服务、队列消费者和调度器。部署时只构建一次，通过环境变量和挂载文件配置应用，再由进程管理器分别启动各个角色。

上线时先校验部署包，再用生产配置检查依赖。等新实例的就绪探针通过后，再把流量切过去。

## 构建并验证最小应用

以下示例在 Linux 主机上构建适用于同一架构的可执行文件。先安装 Go 和 `hf`，准备一个未使用的项目目录。

~~~bash
hf new --preset minimal portal example.org/portal
cd portal
hf doctor .
go test -mod=readonly ./...
CGO_ENABLED=0 hf build .
(cd dist && sha256sum -c SHA256SUMS)
./dist/app --version --json
./dist/app list --json
./dist/app describe routes --method GET --path /readyz --json
~~~

构建会检查装配文件，以只读模块模式编译，生成 `dist/app` 和 `dist/SHA256SUMS`，全程不启动应用。校验通过时输出 `app: OK`。如果项目依赖 CGO，调整构建参数，并确保运行环境提供目标动态库。

在发布流水线中，构建前给 `hf build` 设置 `HF_APP_VERSION` 和 `HF_APP_COMMIT`，把应用版本和提交号写入部署包。未设置的值显示为 `unknown`，构建后再改环境变量不会生效。

如果装配文件过期，在项目根目录执行 `hf generate .`，检查生成内容后重新构建。如果已有 `dist/`，默认构建会报错并保留原目录。先另存可回退的版本，再在构建副本中用 [`CGO_ENABLED=0 hf build --force .`](../quick-start/cli.md#覆盖构建) 替换校验通过的旧产物，避免直接覆盖线上目录。

通过可信渠道同时交付二进制和校验文件，并在目标机器重新校验。单独管理配置和密钥，避免把它们写入二进制、镜像层或构建参数。

## 区分离线查询和部署预检

| 想确认什么 | 在项目根目录执行 | 运行条件 |
| --- | --- | --- |
| 构建版本、命令清单 | `./dist/app --version --json`、`./dist/app --help --json` | 离线查询 |
| 部署包声明了哪些路由 | `./dist/app describe routes --json` | 内置命令可离线查询 |
| 应用名、环境和已启用的功能 | `./dist/app app info` | 需要装配应用 |
| 生产依赖能否通过就绪检查 | `./dist/app app preflight` | 需要生产配置，使用与 `/readyz` 相同的检查 |

[内置查询](../quick-start/cli.md#部署环境的只读查询)在进入 `main` 前返回，无需源码、配置和 Go 工具链。上例按方法和路径筛选，只返回 `GET /readyz` 的声明，去掉筛选条件还能看到 `GET /` 和 `GET /healthz`。若业务注册了同名命令，运行条件由业务决定。脚本查询命令清单时可直接使用 `--help --json`。

预检不监听 HTTP 端口。检查完成后直接退出，成功时退出码为 0，失败时为非零。查看用法可执行 `./dist/app app preflight --help`。

## 使用生产配置

在 `portal` 目录设置 `HF_ENV=production`，应用会读取 `app.json` 和 `production.json`。`HF_ENV=prod` 选择的是另一份配置，模板的 `app preflight` 只支持 `production`。切换环境不会自动开启 TLS、身份认证或授权。

先用本地监听地址试运行。预检应输出 `production preflight OK`，确认成功后再启动服务。

~~~bash
export HF_CONFIG_DIR="$PWD/config"
export HF_ENV=production
export HF_CFG__APP__NAME=portal
./dist/app app info
./dist/app app preflight
./dist/app serve 127.0.0.1:19503
~~~

在另一个终端分别访问两个探针。

~~~bash
curl -fsS http://127.0.0.1:19503/healthz
curl -fsS http://127.0.0.1:19503/readyz
~~~

`/healthz` 返回 `ok`，表示进程存活。上游分配流量时要看 `/readyz`。它在依赖就绪时返回 `ready`，否则返回 503。

## 带数据库和 Redis 的项目

`hf new --preset service` 创建的项目还包含商品目录、Redis 缓存、队列、调度、RPC 与观测。使用 `--with` 选择组件的项目按实际依赖提供配置。

| 组件 | 生产环境需要提供的值 | 预检和就绪检查 |
| --- | --- | --- |
| 所有项目 | `HF_CFG__APP__NAME` | 检查应用可正常装配 |
| ORM | 挂载 `database.dsn` 文件，内容为单行 MySQL DSN | 验证可查询 `hf_catalog` 的 `id`、`name` 两列 |
| 缓存、队列或调度 | `HF_CFG__REDIS__ADDR`、`HF_CFG__REDIS__PREFIX`，挂载 `redis.password` | 检查 Redis `PING` |

在生成的 `config/production.json` 中核对 `hf_deployment.secret_files`，把列出的文件只读挂载到应用专用目录。首次使用示例商品目录时，还要由具备建表权限的独立进程先执行 `./dist/app catalog migrate`。日常启动与探针不会自动建表。业务表的版本变更需[单独注册迁移命令](../data/migrations.md#注册迁移命令)。

以下是完整服务的预检示例，请替换为实际地址和目录。

~~~bash
export HF_ENV=production
export HF_CONFIG_DIR=/etc/portal/config
export HF_SECRETS_DIR=/run/secrets/portal
export HF_CFG__APP__NAME=portal
export HF_CFG__REDIS__ADDR=redis.internal:6379
export HF_CFG__REDIS__PREFIX=portal_prod
./dist/app app preflight
~~~

`HF_SECRETS_DIR` 必须是绝对路径。文件名保留点号，例如 `/run/secrets/portal/database.dsn`。每个文件不超过 64 KiB，内容为非空单行 UTF-8，可带一个末尾换行。请使用常规文件存放普通配置。

密钥在 JSON 中保留空字符串占位。通过文件提供密钥后，不要再设置对应的 `HF_CFG__DATABASE__DSN` 或 `HF_CFG__REDIS__PASSWORD`，即使环境变量为空也会冲突。预检只能确认相应的读操作或连接成功，业务写权限需要另外验证。

为各角色单独配置启动命令。`serve` 处理 HTTP 和 RPC，`worker` 消费示例字符串任务，`jobs run` 消费可重试的[注册任务](queue.md#选择对应的消费者)，`schedule` 运行[定时调度](scheduler.md)。若进程管理器使用参数数组，多词命令要拆开传入，例如 `["/app", "jobs", "run"]`。

## 构建容器镜像

对前面的最小应用，可在 Linux 目标架构上使用生成的 Dockerfile。先停止占用相同端口的旧服务。以下命令在 `portal` 根目录执行，配置目录须允许容器用户读取。

~~~bash
docker build -t portal:local .
docker run --rm --stop-timeout 40 \
  -e HF_ENV=production -e HF_CFG__APP__NAME=portal \
  -v "$PWD/config:/config:ro" \
  -p 127.0.0.1:19503:8080 portal:local serve
~~~

模板从 `scratch` 构建，使用 `65532:65532` 运行，默认监听容器内的 `0.0.0.0:8080`。上例只向宿主机回环地址发布端口。容器没有 shell、系统 CA 证书或外部时区数据库。需要这些资源时请调整镜像，若任务要写入本地文件，请挂载可写目录并设置 `HF_JOB_DIR`。容器内的 Redis 和数据库地址应使用该容器可达的地址。

## 滚动更新和停机预算

1. 启动新实例，确认 `/readyz` 成功，再把流量分配给它。若使用[服务发现](discovery.md)，在监听就绪后注册新地址。
2. 从上游移除旧实例，向旧 HTTP 进程发送 SIGTERM。客户端可能继续使用[旧地址](discovery.md#nacos-刷新失败时的旧地址)，无需等所有客户端刷新才开始摘流。生成的服务会在摘流期拒绝新业务请求和就绪探针，返回 503，已注册的存活探针仍可用。
3. 摘流期结束后关闭监听器并等待在途请求。HTTP 宽限期到达时，框架取消受管请求并关闭连接。等待同步处理器返回后，再逆序停止组件、释放资源。
4. 观察退出结果和错误日志。后台消费者及调度器是独立进程，需分别停止并等待退出。自建后台工作必须响应取消，避免超出进程管理器的强制终止时限。

生成的 `production.json` 把 `termination_grace` 设为 40 秒。扣除 2 秒摘流时间（`drain_delay`）和 HTTP、停止钩子各 15 秒的宽限期（`shutdown.grace`），还剩 8 秒用于资源释放和调度。调整时须满足 `drain_delay + 2 × shutdown.grace < termination_grace`。进程管理器的实际终止时限要单独配置。

自行管理应用或在同一进程中另开监听器时，先让所有入口停止接单，再在同一个停机预算内等待各自完成。

| 入口 | 发起摘流 | 后续操作 |
| --- | --- | --- |
| [应用 HTTP 和 JSON-RPC](rpc.md#rpc-服务摘流) | `app.BeginDrain()` | `/readyz` 返回 503，`/healthz` 仍可用。分别核对入口拒绝数和业务执行数 |
| [独立 HTTP RPC 服务](rpc.md#独立-http-服务摘流) | `srv.BeginHTTPDrain()` | 直接挂载 `*rpc.Server` 时让就绪路由返回 503。完成信号只覆盖已接纳请求的写回，监听器所有者还要限时调用 `http.Server.Shutdown` |
| [顺序 JSON-RPC](rpc.md#顺序-tcp-服务摘流) | `rpc.Server` 的 `BeginTCPDrain()` | 响应写完或预算耗尽后，取消 `ServeTCP` 上下文 |
| [`multiplex.default`](rpc.md#多路复用服务摘流) | `rpc.MultiplexServer` 的 `BeginDrain()` | 同样先等响应写完或预算耗尽，再取消 `ServeTCP` 上下文 |

直接用进程信号取消 `ServeTCP` 可能截断在途响应。等所有监听器退出后再释放共用的数据库等资源。若使用 [Consul HTTP 就绪检查](discovery.md#consul-http-就绪检查)，选择 `/readyz`，把检查间隔和客户端刷新时间计入预算，并确认旧实例已从健康列表移除。

已摘流的应用实例不能恢复接单。回退时启动新的健康实例并重新注册。若要从同步回调直接请求关闭，调用 `app.RequestShutdown()`，它还会拒绝新探针和命令。外部管理程序可用 `app.Shutdown(ctx)` 限制本次等待时间，超时后清理会继续。详见[应用生命周期](../core/lifecycle.md)。
