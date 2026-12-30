# 限流、重试与节点恢复

[开发手册](../README.md) · [HTTP 中间件](../web/middleware.md) · [RPC](rpc.md) · [注册与发现](discovery.md)

## 多个 HTTP 实例共用额度

在应用启动时创建一个专用 Redis 客户端。设置连接和读写超时，使用 `MaxRetries: -1` 禁止自动重放扣减命令，应用退出时关闭客户端。Redis 需要允许执行 Lua 脚本和读取服务器时间。以下函数接收已经建好的客户端，返回一个供所有相关路由复用的中间件。

~~~go
func orderLimit(client *redis.Client) (web.Middleware, error) {
    store, err := cache.New(client, "orders_read_v1")
    if err != nil {
        return nil, err
    }
    admit, err := store.RateLimit(8, time.Minute)
    if err != nil {
        return nil, err
    }
    return web.SharedRateLimit(admit)
}
~~~

按顺序安装 Bearer、权限检查和限流。身份来自认证结果的 `Principal.Subject`，多租户系统需要保证该值跨租户唯一。同一 Redis、命名空间和身份共用一个桶。瞬间最多通过 8 次，之后每 7.5 秒恢复一次。每次成功扣减后续期一分钟，闲置满一分钟自动清理。周期必须是整毫秒。

| 场景 | HTTP 行为 |
| --- | --- |
| 缺少认证身份 | 401 |
| 额度不足 | 429，Retry-After 向上取整到秒 |
| 存储出错、时钟倒退或同一活跃桶的配置冲突 | 503，下游处理器不会执行 |

每套策略使用独立命名空间，切换命名空间会重置额度。Redis 超时可能发生在扣减之后，丢失或驱逐键也会重置额度。单一命名空间中的键落在同一个 Redis 哈希槽。只需进程内限流时继续使用 `web.RateLimit`。

## RPC 失败后切换节点

每个服务长期复用一个池和一个熔断器。节点 URL 需要包含完整 RPC 路径，可通过 `Replace` 或发现服务更新。先用 `discovery.NewResilient(2, 10*time.Second)` 建池，连续两次依赖故障会摘除对应 URL 十秒。默认平滑加权轮询，可通过 `pool.UseWeightedRandom(seed)` 改为加权随机，每个进程使用不同种子。

1. 用 `governance.NewWindowBreaker(5, time.Minute, 15*time.Second)` 创建熔断器并赋给 `client.Policy.Breaker`。一分钟内五次逻辑调用失败即熔断，即使中间成功也保留窗口内的失败。十五秒后放行一次探测，成功清空历史，失败重新冷却。
2. 设置 `client.Timeout` 和 `client.Policy.Attempts`。例如总超时两秒，最多三次尝试。用 `governance.ExponentialBackoff(50*time.Millisecond, 200*time.Millisecond)` 构造退避函数。以上构造函数均需检查返回的错误。
3. 在带有效请求元数据的上下文中调用 `client.CallWithPool(ctx, call, pool, backoff)`。仅对可安全重放的请求声明 `Idempotent`。首次失败后等 50 毫秒，第二次等 100 毫秒。传 nil 沿用固定退避，自定义函数接收从 1 开始的重试序号，返回负值停止。等待时间计入总超时。

默认每次尝试独立选点。可让重试优先[避开上一次的地址](rpc.md#幂等-rpc-重试换址)或[选择本次调用未尝试的地址](rpc.md#重试优先未尝试的节点)。两种策略都不会增加尝试次数或延长总超时。传输故障和 HTTP 502、503、504 可重试。协议错误、远端内部错误或超时也影响节点健康，但不会因此自动重试。调用方取消不计节点故障。节点和服务的计数均在进程内，前者按尝试计数，后者按最终结果计数。

`CallWithPool` 和 [`rpc.InvokeWithPool`](rpc.md#强类型调用切换节点) 自动按调用记录已尝试的 URL 并逐次回报结果。自行选址时可按需传入历史。

- `pool.AcquireForRetry(previousURL)` 只传上次选中的 URL。任一策略开启时都只避让这一个地址，首次传空串。
- `pool.AcquireWithHistory(attemptedURLs)` 首次传 nil。每次选址成功后，把 `node.URL` 追加到本次调用的切片末尾，下次按尝试顺序传入。节点池只在选址时读取切片，不保存它。若仅开启避让上一次的策略，只考虑最后一项。

两项都关闭时，以上方法等同于 `pool.Acquire()`。这三个方法都可在冷却结束后触发单次探测。每次选址成功后必须调用返回的回调，成功传 nil，放弃传 `context.Canceled`，依赖失败传错误。`Next` 跳过已摘除节点，无法触发恢复。空池或没有可选节点时返回 `discovery.ErrNoNodes`。非空列表达到[快照时限](discovery.md#限制旧地址的使用时间)时优先返回 `discovery.ErrStaleSnapshot`，不会发起探测。`Len` 包含暂时摘除和已过期的节点。

如果半开探测时没有可选节点，熔断器仍等待真实探测。退避期间调用方取消、下一次尝试被本地令牌桶拒绝或选址时发现快照过期，已发生的节点故障仍计入对应节点，默认不改变服务熔断状态。若自定义 `Policy.CountsFailure` 对 `discovery.ErrStaleSnapshot` 返回 `true`，熔断器会按失败处理。进程内 `Policy.Bucket` 会在首次和每次重试选点前扣减，耗尽时返回 `governance.ErrLimited`。

## 一组服务共同启动和退出

监听器就绪后调用 `discovery.RegisterGroup(ctx, registry, instances)`。为每个实例提供不同的 ID 和带显式端口的 URL。注册失败时逆序撤回已成功的注册。启动成功后，任一心跳失败都会停止同组心跳并撤回全组。退出时调用 `Close()`，或等待 `Done()` 后调用 `Close()` 读取合并错误。

直接传入 `*discovery.Consul` 或 `*discovery.Nacos` 时，客户端会在注册前检查实例是否已被占用，并在元数据中加入本次注册组的 `hf_group_owner` 标记。遇到冲突时，先前已登记的组员会被撤回。写入回执丢失时，连同结果不确定的这一项一起核对，只删除仍属于本组的记录。重复调用 `Close` 不会再次注销。

部署前确认客户端能读取实例，写入和清理期间保持注册键独占。

- Consul 按同一代理上的服务 ID 查询 `/v1/agent/service/{ID}`，检查范围包括健康检查失败的实例。
- Nacos HTTP v1 需要服务与实例目录的读取权限。使用相同的命名空间、分组、服务、默认集群和 IP 端口识别实例。更换元数据 ID 不能复用仍被占用的地址。禁用实例也可能占用地址，不能只查健康列表。目录查询每页最多 1,000 条。遇到截断响应或满页且未命中时，客户端会返回错误，避免新增后无法安全核对。
- 自定义 `Registry` 和包装原生客户端的实现仍按已成功注册的前缀回滚。回执丢失时，调用方须自行核对失败的那一项。`RegisterScoped` 仍按单实例管理。

撤回共用独立的三秒超时。读取权限不足、返回不完整或注册中心失联时，应检查返回的合并错误，并在中心恢复后核对实际登记。查询与删除之间没有原子锁，不能防止并发抢占或服务端迟到的写入。确认旧记录已清理后再复用实例键。
