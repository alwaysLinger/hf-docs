# 定时任务

[开发手册](../README.md) · [异步队列](queue.md) · [部署与停机](deployment.md)

如果任务只需按时投递，允许稍后执行，用模板里的 `schedule` 和 `worker` 即可。前者按规则向 Redis 投递任务，后者消费任务并保存结果。需要在指定时区执行、让多个实例争用同一次任务，或补跑停机期间错过的任务时，用 [`schedule.SlotJob` 编写调度命令](#编写可补跑的多实例任务)。

## 在本进程运行任务

单机清理临时文件等任务可以直接使用本地调度。先用回调输出验证时刻。

~~~sh
hf new --with schedule-local timer example.org/timer
cd timer
hf build .
./dist/app schedule list
./dist/app schedule --once
HF_CFG__SCHEDULE__RULE='* * * * * *' ./dist/app schedule
~~~

默认规则是 `tick UTC 0 * * * * *`。`--once` 立即输出一次 `tick` 并结束。最后一条命令每秒输出一次，按 Ctrl+C 停止。将 `modules/app/schedule.go` 中的回调替换为自己的业务操作，并传递取消信号。每个副本独立触发，没有跨副本去重、分布式租约或消息投递。

本地模式没有 Redis 配置，也不创建客户端。`schedule` 包同时提供分布式调度，构建时仍会编译 go-redis 和 cron。下面介绍需要 Redis 服务的队列调度。

## 启动调度器

本例用三个终端分别运行消费者、查询服务和调度器。准备一套独立的 Redis 6.2 或更高版本实例。默认连接 `127.0.0.1:6379`，使用其他地址时，在三个终端设置相同的 `HF_CFG__REDIS__ADDR`。

先在第一个终端创建项目、核对规则并启动消费者。`--with schedule` 会同时启用队列。

~~~bash
hf new --with schedule clock example.org/clock
cd clock
hf build .
export HF_CFG__REDIS__PREFIX=clock_dev
./dist/app schedule list
./dist/app worker
~~~

`schedule list` 默认输出 `tick UTC 0 * * * * *`，加 `--json` 可得到包含 `name`、`zone` 和 `rule` 的数组。这个命令会装配应用并校验规则，只列出模板中的 `tick`。它不会启动调度器、投递任务或检查其他进程是否存活。旧项目若缺少此命令，需要自行添加。

在第二个终端进入 `clock` 目录，启动用于查询结果的 HTTP 服务。

~~~bash
export HF_CFG__REDIS__PREFIX=clock_dev
./dist/app serve 127.0.0.1:19503
~~~

在第三个终端进入同一目录，手动投递一次，再用返回的 ID 查询结果。

~~~bash
export HF_CFG__REDIS__PREFIX=clock_dev
id=$(./dist/app schedule --once)
echo "$id"
curl -sS "http://127.0.0.1:19503/jobs/$id"
~~~

成功时，响应中的 `value` 为 `scheduled`。若返回 404，可能是消费者还没提交结果，稍后只需重试 `curl`。

`schedule --once` 先校验配置，再按当前 UTC 秒强制投递，即使当前时间不符合规则。返回的 ID 形如 `tick:<Unix 秒>`。在同一 Redis 前缀下，一秒内多次执行可能得到相同的 ID。

要改为每 15 秒投递一次，在第三个终端运行以下命令，按 Ctrl+C 停止。

~~~bash
HF_CFG__SCHEDULE__RULE='*/15 * * * * *' ./dist/app schedule
~~~

## 规则与时区

在 `config/app.json` 的 `schedule.rule` 设置默认规则，或像上例一样临时覆盖。模板按 UTC 调度，默认是每分钟第 0 秒。五段规则从分钟开始，六段规则在最前面增加秒。

| 规则 | 触发时间 |
| --- | --- |
| `0 9 * * *` | 每天 09:00 |
| `0 */10 * * * *` | 每十分钟的第 0 秒 |
| `0 30 8 * * 1-5` | 每周一到周五 08:30 |

默认解析器支持数字、列表、范围、星号和步长。同时限定日期和星期时，两个条件都要满足。例如 `0 9 1 * 1` 只在每月 1 日恰逢周一时于 09:00 触发。

自定义任务用 `schedule.Config.Zone` 设置时区。使用 `Asia/Shanghai` 等名称时，运行环境需提供时区数据库，也可以在应用中导入 `_ "time/tzdata"`。夏令时回拨时，同一个本地钟点对应两个 UTC 时刻，任务可能各执行一次。

## 编写可补跑的多实例任务

假设每天上海时间 09:00 生成对账单。多个副本可能同时触发，稍后还可能有人手动补跑。让副本共享 Redis 租约，可以防止并发执行。再为每个计划时刻保存完成记录，就能识别晚到的重复请求。

在 `clock` 项目中创建 `modules/app/billing.go`。示例用注入的 Redis 客户端管理租约和完成记录，回调只把计划时刻写入日志。接入业务时，换成幂等的对账操作。

~~~go
package app

import (
	"context"
	"errors"
	"log/slog"
	"time"
	_ "time/tzdata"

	"github.com/hyperf/hf/config"
	"github.com/hyperf/hf/schedule"
	"github.com/redis/go-redis/v9"
)

//hyperf:command billing run
func Bill(ctx context.Context, args []string, rc *redis.Client, cfg *config.Repository) (string, error) {
	prefix, _ := cfg.Get("redis.prefix", nil).(string)
	job, err := schedule.NewSlotJob(schedule.Config{
		Name: "billing", Rule: "0 9 * * *", Zone: "Asia/Shanghai",
		Redis: rc, LeaseKey: prefix + ":cron:billing", TTL: 30 * time.Second,
	}, 48*time.Hour, func(ctx context.Context, tick time.Time) error {
		slog.InfoContext(ctx, "billing", "scheduled_at", tick)
		return ctx.Err()
	})
	if err != nil {
		return "", err
	}
	switch len(args) {
	case 0:
		return "", job.Run(ctx)
	case 1:
		tick, err := time.Parse(time.RFC3339, args[0])
		if err != nil {
			return "", err
		}
		err = job.RunAt(ctx, tick)
		if errors.Is(err, schedule.ErrSlotDone) {
			return "already completed", nil
		}
		return "completed", err
	default:
		return "", errors.New("usage: billing run [RFC3339]")
	}
}
~~~

在 `clock` 目录生成装配，补跑一次历史任务并重复提交。使用同一 Redis 前缀，且该时刻尚无成功记录时，第一次输出 `completed`，第二次输出 `already completed`。

~~~bash
hf generate .
go run . billing run 2025-01-06T09:00:00+08:00
go run . billing run 2025-01-06T09:00:00+08:00
~~~

不带参数运行 `go run . billing run` 即可持续调度。`Run` 只等待将来的触发点，不自动补跑。要补跑，传给 `RunAt` 的时刻必须已经到达、精确到整秒，并符合配置的规则和时区。上例传入上海时间 09:00，回调收到的是当天 01:00 UTC。可以用任务名和这个 UTC 时刻组成业务幂等键。

## 验证重复触发和停机

[组件示例](../quick-start/testing.md#运行组件示例)在 `demo` 中注册了 [`ticks run` 命令](https://github.com/hyperf/hf/blob/main/.github/checks/application/testdata/explicit/modules/ticks/ticks.go)。启动 HTTP 服务不会自动调度。准备好独占的 Redis 后，用同一个新前缀补跑两次。

~~~bash
export HF_EXAMPLES_REDIS=1 HF_CFG__REDIS__ADDR=127.0.0.1:16379
export HF_CFG__REDIS__PREFIX="ticks_$(date +%s)_$$"
hf go run . ticks run 2025-01-06T09:00:00+08:00
hf go run . ticks run 2025-01-06T01:00:00Z
hf go test -race -count=1 -v ./modules/ticks
~~~

两个时间表示同一时刻，应依次看到 `completed` 和 `already completed`。任务使用 30 秒租约，完成记录保留 48 小时。`TestTicksRedis` 在一个副本持有租约时让另一个副本抢占，预期得到 `schedule.ErrOverlap`。取消前者并等待它退出后，该时刻可以重试。

不传时刻时，命令调用 `SlotJob.Run(ctx)` 等待后续触发。按 Ctrl+C 或发送 SIGTERM 会取消上下文。命令等待回调结束和租约清理后才返回，容器随后关闭借给任务的 Redis 客户端。`TestTicksStop` 用虚拟时钟验证等待期间也能停止。

## 并发和失败处理

| 任务配置 | 能防止的重复执行 | 仍可能重复的情况 |
| --- | --- | --- |
| `schedule.New` 默认配置 | 同一 `Job` 对象并发执行 | 其他进程或对象也执行了同一任务 |
| `Job` 配置 Redis、专用 `LeaseKey` 和 `TTL` | 租约有效时其他实例同时执行 | 租约释放后，晚到的实例再次执行 |
| `NewSlotJob` | 在租约之外，还会跳过已有成功记录的时刻 | 完成记录过期，或业务已提交但完成记录未写入 |

各副本要使用相同的规则、时区和租约键。例中的租约有效期为 30 秒，会自动续租。完成记录保留 48 小时，实际保留期应根据补跑窗口和触发频率设置。

`Run` 跳过重叠执行和已完成的时刻，遇到其他错误会退出。若续租失败或持有者改变，回调会收到取消信号。用 `errors.Is(err, schedule.ErrLeaseLost)` 判断是否失去租约。记录失败并告警，核对外部操作结果后再补跑。

要直接投递到消息系统，可用 `schedule.NewSlotPublisher`。消息 ID 形如 `billing:<Unix 秒>`。队列接受消息后，进程可能还没写入完成记录就退出。补跑会再次投递同一条消息，因此消费端也要[按业务键去重](queue.md#幂等与停机)。
