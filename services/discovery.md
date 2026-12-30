# 服务注册与发现

[开发手册](../README.md) · [RPC 服务与客户端](rpc.md) · [部署与停机](deployment.md)

地址固定时，用 `pool.Replace` 直接把节点列表交给调用方。服务经常扩缩容时，由提供方把地址注册到 Consul 或 Nacos，调用方按服务名查询健康节点并持续更新本地列表。

两种方式共用 `discovery.Pool`。一个池只管理一个服务的一种协议，同进程的请求可以共用它。调用方从本地池选址，因此[注销实例后仍可能收到请求](#nacos-刷新失败时的旧地址)。

## 先验证选址

下面用两个地址演示默认的平滑加权轮询。无需启动注册中心或 RPC 服务。将代码保存为 `modules/app/nodes.go`，在应用根目录运行 `hf generate .` 和 `go run . nodes show`。这个命令只打印地址，不发请求。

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

输出的端口依次为 `19504`、`19505`、`19504`。权重为 2 的节点分到了三次中的两次。节点的权重为 0 时按 1 处理。同一列表中的地址必须唯一，重复提交相同列表会保留轮询进度。

高权重节点发生故障而列表尚未刷新时，幂等 RPC 重试可能再次选中它。要优先尝试其他节点，可在共享池上启用以下设置。

| 希望重试时怎么选 | 设置 |
| --- | --- |
| [避开上一次的地址](rpc.md#幂等-rpc-重试换址) | `pool.SetPreferDifferentNodeOnRetry(true)` |
| [先试本次调用尚未用过的地址](rpc.md#重试优先未尝试的节点) | `pool.SetPreferUntriedNodesOnRetry(true)` |

两项默认都关闭。同时开启时第二项优先，关闭第二项后第一项仍然有效。每次重试都从当前快照挑选候选节点，再在候选范围内按权重轮询或随机选择。首次尝试、`Next` 和 `Acquire` 不受影响。

## 在 Consul 注册并调用服务

沿用 [RPC 教程](rpc.md#创建服务)创建的 `api` 项目，确认已用 `hf make rpc billing` 生成 `modules/rpc_billing`。在 `127.0.0.1:8500` 启动独立的开发用 Consul。

本例将 HTTP 服务和注册命令分开运行，这样就能单独注销实例，观察调用方的变化。正式部署时，让服务进程管理自己的注册句柄。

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

等 Consul 健康检查通过，在第三个终端运行 `./service billing call`，预期输出 `invoice-42`。

在第二个终端按 Ctrl+C，等待注销完成，再执行一次 `./service billing call`。如果没有其他健康实例，选址会返回 `discovery.ErrNoNodes`。此时仍可直接访问第一个终端的 HTTP 服务。验证完再停止它。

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

一次性查询用 `Refresh`。常驻客户端可在启动时先刷新一次，再把同一个池交给 RPC 客户端和订阅循环。每个池只启动一个循环，应用退出时取消其上下文并等待循环结束。

注册中心返回有效的空列表时，节点池会立即清空。查询失败则保留最近的有效列表。若希望主动清空，调用 `pool.Replace(nil)`。

| 更新方式 | 调用 | 错误处理 |
| --- | --- | --- |
| Consul 阻塞查询 | `c.Watch(ctx, "billing", pool, 2*time.Second, report)` | 调用 `report` 后退避重试 |
| Nacos HTTP v1 轮询 | `n.Watch(ctx, "billing", pool, 5*time.Second, report)` | 调用 `report` 后退避重试 |
| 通用定时轮询 | `pool.Watch(ctx, resolver, "billing", 5*time.Second)` | 首次出错即返回，由调用方决定何时重启、何时停用旧数据 |

`report func(error)` 同步执行，应尽快返回。Consul 客户端的 HTTP 超时默认为 4 秒。自定义超时须大于阻塞等待时长的 17/16，例如阻塞等待 2 秒时，超时应大于 2.125 秒。

## Nacos 轮询与自动恢复

用 `discovery.NewNacos` 创建客户端后，调用 `n.Watch` 即可在注册中心恢复后自动更新地址。它会立即查询一次，随后串行轮询，直到上下文结束或配置检查失败。

假设轮询间隔为 5 秒。一次查询和错误回调结束后，才开始计算下次等待时间。连续失败时，等待时间依次为 5、10、20、40 秒，之后固定为 40 秒。任一次成功刷新都会把等待时间恢复到 5 秒，包括返回相同列表和空列表的情况。间隔至少为 1 毫秒，乘以 8 后不能超出 `time.Duration` 的范围。退避没有随机抖动，大批实例重启时可错开启动时间。

| HTTP v1 查询结果 | 节点池如何处理 |
| --- | --- |
| `hosts: []` | 有效空列表，立即清空池 |
| 节点明确标注 `healthy: false` | 按不健康处理，排除该节点 |
| 元素为 `null`，或 `healthy` 缺失、类型不是布尔值 | `Nacos.Resolve` 返回 `discovery.ErrResponse`，保留旧列表并退避 |
| 单次 HTTP 请求超时 | 保留旧列表并退避重试。取消外层上下文才会停止轮询 |

每次失败都会同步调用可选的 `report`。轮询间隔与[旧地址的使用时限](#限制旧地址的使用时间)独立。例如时限为 15 秒时，客户端可能在 40 秒的退避期内失去可用地址。到期不会触发额外查询，等成功刷新出健康节点后才能恢复选址。

在应用中创建 `modules/app/nacos_test.go`。测试用本地 HTTP 服务模拟首次查询返回 503，随后返回一个健康节点，轮询间隔缩短为 50 毫秒，无需安装 Nacos。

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

默认情况下，即使一直刷新失败，调用方也能继续使用上一次的地址。若业务最多容忍 15 秒未经确认的地址，在共享池上调用 `pool.SetMaxSnapshotAge(15 * time.Second)` 并检查返回的错误。时限要覆盖正常轮询间隔或 Consul 阻塞等待，还要留出网络耗时和抖动的余量。

计时从本地成功提交列表开始。`Replace`、`Refresh` 和各类 `Watch` 提交同一列表也会重新计时，并保留轮询进度和节点摘除状态。失败、无效响应和被舍弃的旧结果不会续期。时限只能约束本地快照的年龄，注册中心返回的数据仍可能滞后。

非空列表恰好满 15 秒时，`Next` 和 `Acquire` 返回 `discovery.ErrStaleSnapshot`。在途调用继续执行，`Len` 仍显示上次列表的大小。若刷新成功但列表为空，选址立即返回 `discovery.ErrNoNodes`。

调整时限不会重新计时。负值返回 `discovery.ErrInvalid` 并保留原设置。设为零会取消限制，让池中尚未清除的旧地址重新可用。

在应用中创建 `modules/app/snapshot_test.go`。下面用 Go 的虚拟时钟检查过期和恢复，无需启动注册中心或实际等待 15 秒。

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

`Endpoint` 填注册中心的 HTTP 或 HTTPS 根地址，不附加 API 路径。`Node.URL` 填调用方可达的完整服务地址，含端口和 RPC 路径。跨容器部署时，把示例中的回环地址换成可路由地址。

| 注册中心 | 需要核对的配置 |
| --- | --- |
| Consul | `Config.Token` 用于 ACL。同一代理内的实例 ID 须唯一。按下线要求选择 TCP 检查或 [HTTP 就绪检查](#consul-http-就绪检查) |
| Nacos | `discovery.NewNacos` 使用 HTTP v1 临时实例，每 5 秒发送心跳。实例地址使用 IP。通过 `Group` 和 `Namespace` 选择分组与命名空间，默认分组为 `DEFAULT_GROUP`。不支持 Consul 的 `Token` 选项 |

确认监听器和业务都已就绪，再用进程级上下文调用 `RegisterScoped` 同步注册。若传入短请求的上下文，请求结束就可能触发注销。要让多个实例同时上线和下线，用 [`RegisterGroup` 管理整组的回滚与注销](governance.md#一组服务共同启动和退出)。

父上下文取消、心跳失败或显式调用 `reg.Close()` 都会触发注销。`Close` 等待注销完成，合并返回心跳与注销错误。注销使用独立的 3 秒超时。下线时及时启动摘流，按停机预算等待在途请求。若注册中心写入超时，先查询实际状态，再决定能否复用实例 ID。

### 核对丢失的注册回执

注册中心可能已经写入实例，但调用方没有收到响应。希望单实例和实例组在这种情况下采取同一种处置方式时，在调用处显式选择策略。两种策略都提供 `RegisterScoped(ctx, registry, instance)` 和 `RegisterGroup(ctx, registry, instances)`。

| 选择 | 读取要求 | 回滚范围 |
| --- | --- | --- |
| `discovery.AcknowledgedOnly` | 只需写入和注销权限 | 撤回已确认写入的实例，未收到回执的实例须人工核查 |
| `discovery.VerifyOwnership` | 能查询完整目录，能保留归属标记 | 先查占用，失败时反向核查，包括未收到回执的写入。只注销仍持有本次标记的实例 |

包级 `RegisterScoped` 和 `Serve` 只需写入和注销权限，仍由具体注册中心校验实例。包级 `RegisterGroup` 直接收到原生 Consul、Nacos 客户端时使用 `VerifyOwnership`，收到其他实现或包装客户端时使用 `AcknowledgedOnly`。显式选择策略后，单实例和组入口都会预先检查服务名、ID 和地址。URL 要包含端口，组内 ID 不能重复。

使用 `VerifyOwnership` 时，包装器要实现 `discovery.OwnershipRegistry`，把收到的上下文传给底层客户端。自定义实现要保存 `discovery.RegistrationMarker(ctx)`，用 `RegistrationOwner` 按实际注册键查完整目录，包括不健康或已禁用的实例。目录不完整时应返回错误。参见[两种注册中心的键和权限](governance.md#一组服务共同启动和退出)。

**包装 Nacos 时要保留心跳方法。** 仅嵌入 `discovery.OwnershipRegistry` 会隐藏 `Heartbeat`。可以直接嵌入 `*discovery.Nacos`，也可以显式转发 `Heartbeat(ctx, instance)`。心跳触发的重新注册也应保留本次标记。

### 关闭与重试

从注册前到清理和重试结束都要独占注册键。核对标记和注销之间存在时间窗口，无法防止其他写入者同时抢占。注册期间观察到父上下文取消时，客户端按策略反向清理并返回错误。注册成功后取消父上下文，等 `Done()` 关闭，再调用 `Close()` 检查结果。只有取消本身引起的心跳错误会被忽略。心跳同时报告的其他错误和注销错误仍会返回。

检查注册和 `Close()` 的返回错误。只有增强策略会为未完成的清理提供 `*discovery.RegistrationCleanupError`。用 `errors.As` 提取后，先恢复读取和注销权限，再调用 `Retry(ctx)`。请传入仍保留原租户及路由信息、带新截止时间的上下文。一次重试最多 3 秒，只回查尚未完成的实例。请勿并发调用。若重试失败，保留最新错误供下次处理。

`Close()` 或 `Retry(ctx)` 返回 `nil` 不能证明目录已清空。增强策略会跳过已消失、标记丢失或标记已被替换的实例。复用注册键之前先核对实际目录，禁止直接注销其他所有者的实例。
