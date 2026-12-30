# 服务注册与发现

[开发手册](../README.md) · [RPC 服务与客户端](rpc.md) · [部署与停机](deployment.md)

服务提供方把自己的可访问地址注册到 Consul 或 Nacos。调用方按照服务名获取健康节点，交给 `discovery.Pool` 做平滑加权轮询。一个节点池只管理一个服务的一种协议，同一进程内的多个请求可以共享。

## 先验证选址

若节点地址来自配置文件，可以直接使用 `pool.Replace` 提交完整列表，无需注册中心。将下列代码放到应用的 `modules/app/nodes.go`，执行 `hf generate .` 和 `go run . nodes show` 即可观察分配。示例只输出地址，不发送请求。

~~~go
package app

import (
	"context"
	"strings"

	"github.com/hyperf/hf/discovery"
)

//hyperf:command nodes show
func ShowNodes(_ context.Context, _ []string) (string, error) {
	pool := discovery.New()
	if err := pool.Replace([]discovery.Node{
		{URL: "http://127.0.0.1:19504/rpc", Weight: 2},
		{URL: "http://127.0.0.1:19505/rpc", Weight: 1},
	}); err != nil {
		return "", err
	}
	var urls []string
	for range 3 {
		node, err := pool.Next()
		if err != nil {
			return "", err
		}
		urls = append(urls, node.URL)
	}
	return strings.Join(urls, "\n"), nil
}
~~~

预期三个端口依次为 `19504`、`19505`、`19504`。节点权重为 0 时按 1 处理。同一列表中地址必须唯一。重复提交相同的节点列表会保留轮询进度。

节点列表尚未刷新时，幂等 RPC 重试可能再次选中高权重的故障实例。共享池有两种可选策略，默认都关闭。

- `pool.SetPreferDifferentNodeOnRetry(true)` 让重试优先[避开上一次选中的 URL](rpc.md#幂等-rpc-重试换址)。
- `pool.SetPreferUntriedNodesOnRetry(true)` 让重试优先[选择本次调用尚未尝试的 URL](rpc.md#重试优先未尝试的节点)。两项都开启时优先用这一项，关闭它后仍保留前一项的设置。

两种策略都在每次重试时读取当前快照。平滑加权轮询和加权随机只在候选节点之间按权重选址。首次尝试、`Next` 和 `Acquire` 不受影响。

## 在 Consul 注册并调用服务

以下示例沿用 [RPC 教程](rpc.md) 创建的 `api` 项目，依赖 `hf make rpc billing` 生成的 `modules/rpc_billing`。准备一套在本机 `127.0.0.1:8500` 运行的独立开发用 Consul。为了能分别观察上线和下线，示例将注册做成独立命令。正式部署时，应把注册句柄交给提供服务的进程管理。

将以下文件保存为 `modules/app/registry.go`。若你的 Go 模块名不同，请修改 `example.org/api` 导入前缀。

~~~go
package app

import (
	"context"
	"time"

	"example.org/api/modules/rpc_billing"
	"github.com/hyperf/hf/discovery"
	"github.com/hyperf/hf/rpc"
)

func localConsul() (*discovery.Consul, error) {
	return discovery.NewConsul(discovery.Config{
		Endpoint: "http://127.0.0.1:8500",
		Protocol: "jsonrpc-http",
	})
}

//hyperf:command billing announce
func Announce(ctx context.Context, _ []string) (string, error) {
	c, err := localConsul()
	if err != nil {
		return "", err
	}
	reg, err := discovery.RegisterScoped(ctx, c, discovery.Instance{
		Service: "billing", ID: "billing-local-a",
		Node: discovery.Node{URL: "http://127.0.0.1:19504/rpc", Weight: 2},
	})
	if err != nil {
		return "", err
	}
	<-reg.Done()
	return "", reg.Close()
}

//hyperf:command billing call
func CallBilling(ctx context.Context, _ []string) (string, error) {
	c, err := localConsul()
	if err != nil {
		return "", err
	}
	pool := discovery.New()
	if err := pool.Refresh(ctx, c, "billing"); err != nil {
		return "", err
	}
	client := &rpc.Client{
		Timeout: 2 * time.Second,
		Next: func() (string, error) {
			node, err := pool.Next()
			return node.URL, err
		},
	}
	out, err := rpc_billing.Call(ctx, client, rpc_billing.Request{Text: "invoice-42"})
	return out.Text, err
}
~~~

停止旧服务，在第一个终端进入 `api` 目录，构建后启动。

~~~bash
hf generate .
go build -o service .
./service serve 127.0.0.1:19504
~~~

第二个终端进入同一目录，确认应用就绪，再启动注册命令。

~~~bash
curl -fsS http://127.0.0.1:19504/readyz && ./service billing announce
~~~

等 Consul 健康检查通过，在第三个终端运行 `./service billing call`，预期输出 `invoice-42`。在第二个终端按 Ctrl+C，等待注销完成。若没有其他健康实例，再次调用会收到 `discovery.ErrNoNodes`。此时仍可直接访问原 HTTP 服务。最后停止第一个终端的服务。

### Consul HTTP 就绪检查

`discovery.NewConsul` 默认让 Consul 检查 TCP 端口。旧实例已停止接单但仍在监听时，这项检查仍可能通过。要让 Consul 根据业务就绪状态筛选实例，可把上例的 `localConsul` 换成以下实现，重新构建并注册。

~~~go
func localConsul() (*discovery.Consul, error) {
	cfg := discovery.Config{Endpoint: "http://127.0.0.1:8500"}
	return discovery.NewConsulWithHTTPCheck(cfg, "/readyz")
}
~~~

Consul 代理沿用 `Node.URL` 的协议、主机和端口，向 `http://127.0.0.1:19504/readyz` 发送 GET 请求。RPC 路径仍是 `/rpc`。检查不跟随重定向，使用 HTTPS 时保留证书校验。请确保代理能直接访问就绪路径，`Config.Token` 只用于访问 Consul。

- 传入 `/` 或以 `/` 开头的路径，例如 `/internal/readyz`。每段长 1 至 127 个字符，首字符可用 ASCII 字母、数字、`-` 或 `_`，其余字符还可用 `.`。完整 URL、查询串、片段和百分号转义会返回 `discovery.ErrInvalid`。
- 两种检查的间隔均为 1 秒，持续 `critical` 的自动注销阈值均为 2 分钟。就绪探针从 200 变为 503 后，等 Consul 将实例标为 `critical`，`Resolve` 就会排除该实例，无需等到注销。停机时仍应主动关闭注册句柄。
- PHP Hyperf 3.2.9 的 Consul 驱动注册 `jsonrpc-http` 时默认检查 `GET /`，持续 `critical` 的注销阈值默认是 90 分钟。[互通测试](rpc.md#独立-http-服务摘流)中的常驻 PHP 客户端每 5 秒刷新一次。刷新前仍可能访问旧地址，提供方应配合[摘流](rpc.md#rpc-服务摘流)拒绝新业务。

## 持续更新节点池

`Refresh` 适用于一次性查询。常驻客户端可在启动时刷新一次，然后把同一个池交给 RPC 客户端和订阅循环。为每个池启动一个更新循环，由应用负责取消上下文并等待退出。

| 更新方式 | 调用 | 错误处理 |
| --- | --- | --- |
| Consul 阻塞查询 | `c.Watch(ctx, "billing", pool, 2*time.Second, report)` | 保留最近有效列表，通过 `report func(error)` 报告错误，退避后继续 |
| Nacos HTTP v1 轮询 | `n.Watch(ctx, "billing", pool, 5*time.Second, report)` | 失败后保留最近有效列表，报告错误，自动退避并重试 |
| 通用定时轮询 | `pool.Watch(ctx, resolver, "billing", 5*time.Second)` | 遇到第一个错误就返回，由调用方决定何时重启、何时停止使用旧数据 |

Consul 客户端默认 HTTP 超时为 4 秒。自定义超时时要大于阻塞等待时长加上该时长的 1/16。错误回调同步执行，应尽快返回。有效的空结果会立即清空节点池，注册中心请求失败则保留旧地址。需要立即清空时，调用 `pool.Replace(nil)`。

## Nacos 轮询与自动恢复

常驻消费端想在注册中心恢复后自动接收新地址时，使用 `discovery.NewNacos` 创建的客户端调用 `n.Watch`。该方法立即查询一次，随后串行轮询。它会阻塞到上下文结束或配置检查失败。若需要遇错就退出，仍可使用 `pool.Watch`。

以 5 秒间隔为例，连续失败时先后等待 5、10、20、40 秒，此后每次等待 40 秒。任何一次成功刷新都会将等待恢复为 5 秒，包括相同列表和空列表。下次等待从本次查询和错误回调结束后开始。间隔至少为 1 毫秒，且乘以 8 不能超出 `time.Duration` 的范围。

- 每次查询失败都会同步调用可选的 `report func(error)`。回调应尽快返回。单次 HTTP 超时会重试，取消外层上下文则停止。应用退出时要取消并等待循环返回。
- 轮询与[限制旧地址的使用时间](#限制旧地址的使用时间)分别设置。若允许地址使用 15 秒，长时间退避时客户端可能暂时无地址可用。成功收到有效列表后会自动恢复选址。时限不会触发额外查询。
- 对于 HTTP v1 实例列表，`hosts: []` 是有效空表，会清空池。若元素为 `null`，或缺失布尔类型的 `healthy`，`Nacos.Resolve` 返回 `discovery.ErrResponse`。轮询会保留上次列表并退避。显式 `healthy: false` 的节点仍按不健康处理。
- 每个池只启动一个更新循环。多个进程的退避没有随机抖动，大批实例同时重启时可错开启动时间。

在包含该接口的应用中创建 `modules/app/nacos_test.go`。以下测试使用回环 HTTP 服务模拟首次查询返回 503，后续查询返回一个健康节点。测试间隔缩短到 50 毫秒，无需安装 Nacos。

~~~go
package app

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"

	"github.com/hyperf/hf/discovery"
)

func TestNacosRecovery(t *testing.T) {
	var requests atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if requests.Add(1) == 1 {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		fmt.Fprint(w, `{"hosts":[{"ip":"127.0.0.1","port":19505,"healthy":true}]}`)
	}))
	defer server.Close()

	n, err := discovery.NewNacos(discovery.Config{Endpoint: server.URL})
	if err != nil {
		t.Fatal(err)
	}
	pool := discovery.New()
	if err := pool.SetMaxSnapshotAge(15 * time.Second); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	done := make(chan error, 1)
	go func() {
		done <- n.Watch(ctx, "billing", pool, 50*time.Millisecond, func(err error) {
			t.Log("refresh", err)
		})
	}()

	for pool.Len() == 0 && ctx.Err() == nil {
		time.Sleep(10 * time.Millisecond)
	}
	cancel()
	if err := <-done; !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
	node, err := pool.Next()
	if err != nil || node.URL != "http://127.0.0.1:19505" {
		t.Fatal(node, err)
	}
}
~~~

在应用根目录运行 `go test -race -count=1 -v -run '^TestNacosRecovery$' ./modules/app`。预期日志包含一次 HTTP 503，随后测试通过。取消轮询不会清空池，仍能选到刚发现的端口 `19505`。测试通过 `Len` 等待首次非空列表，业务调用时仍要处理选址错误。

## 限制旧地址的使用时间

后台刷新失败时，节点池默认仍可使用上次的地址。若业务最多容忍 15 秒未确认的地址，在共享池上设置 `pool.SetMaxSnapshotAge(15 * time.Second)` 并检查返回的错误。时限应覆盖正常的轮询间隔或 Consul 阻塞等待、抖动及网络耗时，否则正常运行期间也可能拒绝选址。

- 从本地成功提交列表时开始计时。`Replace`、`Refresh` 和各类 `Watch` 提交相同列表也会重新计时，保留轮询进度和节点摘除状态。失败、无效响应和被舍弃的旧结果不会续期。注册中心返回的数据本身仍可能滞后。
- 非空列表达到时限时，`Next` 和 `Acquire` 返回 `discovery.ErrStaleSnapshot`，在途调用继续执行。`Len` 仍显示上次列表的大小。成功刷新为空表则立即停止选址，返回 `discovery.ErrNoNodes`。
- 调整时限不会重新计时。负值返回 `discovery.ErrInvalid` 并保留原设置。设为零后取消限制，池中尚未清除的旧地址可能重新可用。

使用包含此接口的 HF 版本。在应用中创建 `modules/app/snapshot_test.go`，用 Go 的虚拟时钟检查过期和恢复，无需启动注册中心。

~~~go
package app

import (
	"errors"
	"testing"
	"testing/synctest"
	"time"

	"github.com/hyperf/hf/discovery"
)

func TestSnapshotExpiry(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		pool := discovery.New()
		if err := pool.SetMaxSnapshotAge(15 * time.Second); err != nil {
			t.Fatal(err)
		}
		nodes := []discovery.Node{{URL: "http://127.0.0.1:19504/rpc"}}
		if err := pool.Replace(nodes); err != nil {
			t.Fatal(err)
		}
		time.Sleep(15 * time.Second)
		if _, err := pool.Next(); !errors.Is(err, discovery.ErrStaleSnapshot) {
			t.Fatalf("expected expiry, got %v", err)
		}
		if err := pool.Replace(nodes); err != nil {
			t.Fatal(err)
		}
		if n, err := pool.Next(); err != nil || n.URL != nodes[0].URL {
			t.Fatal(n, err)
		}
	})
}
~~~

在项目根目录运行 `go test -race -count=1 -run '^TestSnapshotExpiry$' ./modules/app`。预期测试通过。恰好满 15 秒时选址失败，再次提交相同列表后即可选中原地址。

## Nacos 刷新失败时的旧地址

从 Nacos 注销服务后，常驻客户端仍可能向原地址发请求。下线时应同时查看注册中心的目录、调用方最近一次成功刷新的时间，以及原节点实际收到的请求。只看目录无法判断流量是否已经停止。

以下行为适用于 Nacos 1.4.7 HTTP v1 和 PHP Hyperf 3.2.9 的 `jsonrpc-http` 客户端。PHP 使用同一个 `ServiceClient` 和加权轮询器，Go 使用同一个 `discovery.Pool` 和一个持续运行的 `Nacos.Watch`。

| 发现结果 | PHP Hyperf | Go HF |
| --- | --- | --- |
| 成功发现 A | 向 A 发请求 | 向 A 发请求 |
| A 已注销，查询实例列表连续返回 HTTP 503 | 自动刷新失败，仍可能调用正在监听的 A | `Watch` 报告错误并退避，池内保留 A。设置时限后，到期拒绝向 A 分配新请求 |
| 查询成功，健康列表为空 | 下次选址抛出 `NoNodesAvailableException` | 成功刷新后，选址返回 `discovery.ErrNoNodes` |
| 随后只发现 B | 自动刷新后向 B 发请求 | 成功刷新后向 B 发请求 |

对于不能接受旧地址的请求，先检查本次 `pool.Refresh(ctx, resolver, service)` 的返回值。使用后台轮询时，可[给节点池设定时限](#限制旧地址的使用时间)。下线时让替代实例先就绪，撤下旧地址，随即在旧服务的 HTTP 入口[启动摘流](rpc.md#rpc-服务摘流)。留出传播和处理在途请求的时间。不要把轮询间隔当作最迟停发时间。

跨语言部署还应按协议隔离服务名或分组。上述 PHP 版本的 Nacos 驱动会把异协议和零权重记录交给负载均衡器，Go 的 Nacos 适配器会排除显式协议不匹配或权重非正的实例。需要摘除实例时，应禁用或注销并核对实收。

要在本机复现，按 [RPC 双向互通](rpc.md#在本机验证双向互通) 准备 PHP 环境，安装 JDK 21，在框架源码根目录执行 `make nacos-interop`。其中 `TestHyperfNacosRefresh` 只对实例列表查询注入 503，注册、注销和目录检查直连本机 Nacos。原服务保持监听。按下面的顺序核对输出。

1. 两端都经历至少两次查询失败后，Go 在原池启用 1 秒时限，选址返回 `ErrStaleSnapshot`，不发请求。
2. PHP 仍选 A。等 `php-stale` 进入报价处理器后启动摘流，这次调用仍能成功完成。
3. 同一 PHP 客户端发送 `php-drain`，A 的 HTTP 入口返回 503，报价处理器没有新增调用。这次拒绝由应用产生，发现代理只处理实例列表查询。
4. 恢复查询后先得到空表，两端均无实收。注册 B 后两端只访问 B，无需手动刷新或重启。

## 注册中心配置与下线

同时上线多个实例时，用 [`RegisterGroup` 管理整组的回滚与注销](governance.md#一组服务共同启动和退出)。

- `Endpoint` 填注册中心的 HTTP 或 HTTPS 根地址，不附加 API 路径。`Node.URL` 则应填消费方可达的完整服务地址，含端口和 RPC 路径。跨容器部署要换成可路由地址。样例的回环地址仅适合本机。
- Consul 的 `Config.Token` 用于 ACL。实例 ID 在同一个代理内须唯一。按服务的下线需求选择默认 TCP 检查或 [HTTP 就绪检查](#consul-http-就绪检查)。
- Nacos 使用 `discovery.NewNacos`、HTTP v1 临时实例、5 秒心跳。配置 `Group` 和 `Namespace` 选择分组与命名空间。实例地址使用 IP，默认分组为 `DEFAULT_GROUP`。当前适配器不接受 Consul 的 `Token` 选项。
- `RegisterScoped` 同步注册，成功后保持注册直至父上下文取消、心跳失败或显式调用 `reg.Close()`。使用进程级上下文，避免把短请求的上下文传入。`Close` 等待一次注销完成，合并返回心跳与注销错误，注销使用单独的 3 秒超时。
- 上线时先启动监听并确认业务就绪，再注册。下线时撤销注册并启动摘流，按停机预算等待在途请求。注册中心写入超时的结果可能不确定，复用实例 ID 前应查询并确认实际状态。
