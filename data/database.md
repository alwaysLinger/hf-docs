# 数据库连接、查询与事务

[开发手册](../README.md) · [数据库迁移](migrations.md) · [ORM 模型](orm.md) · [缓存](cache.md)

本章用一个商品应用演示如何读写 MySQL。先生成模型并[建表](migrations.md)，再[查询商品](#查询与分页)、[写入事务](#显式事务)。如果已有应用，想把查询分给副本，可以直接看[连接池和读写分离](#连接池和读写分离)。

`database/sql` 管理连接池，`database.Repository` 根据列映射构建参数化查询，`transaction.Within` 管理事务和提交后的回调。需要软删除、变更追踪或模型事件时，再用 [`orm.Model`](orm.md) 包装仓储。

## 准备商品应用

数据访问的四篇示例共用 `example.com/inventory`。先准备一个独立的 MySQL 开发库 `inventory` 和有建表权限的账号。`--with cache` 同时生成 MySQL 和 Redis 配置。只练习数据库操作时改用 `--with orm`，跳过[缓存](cache.md)一章即可。

~~~bash
hf new --preset minimal --with cache inventory example.com/inventory
cd inventory
hf make model Product products id:uint64,category_id:uint64,title:string,deleted_at:nulltime
~~~

在 `config/local.json` 中合并以下[本地配置](../core/config.md)，按实际环境修改账号和端口。这里假设 Redis 监听本机回环地址。若未启用缓存，省略 `redis` 项。不要把密码提交到版本库。

~~~json
{
  "database": {"dsn": "shop@tcp(127.0.0.1:3306)/inventory?parseTime=true&loc=UTC"},
  "redis": {"addr": "127.0.0.1:6379", "prefix": "inventory_local"}
}
~~~

连接串中的 `parseTime=true` 让驱动能读取 `deleted_at`，`loc=UTC` 指定解析时间时使用的时区。请另行确认数据库会话时区与应用约定一致。示例使用 `local` 环境，必要时在当前终端执行 `export HF_ENV=local`。

按[数据库迁移](migrations.md#生成建表文件)建立 `products` 表，再运行本页的应用命令。模板的 `/readyz` 还会检查另一张表 `hf_catalog`，需要就绪检查时请单独运行 `go run . catalog migrate` 建表。

## 查询与分页

生成的 `models/product_model.go` 提供 `models.Product`、`ProductModel()` 和 `ProductRepository()`。在 `modules/app/products.go` 中添加一个命令，按标题升序列出分类 7 和 8 中的前 20 件商品。直接使用仓储时要显式排除软删除记录，因此这里加上了 `deleted_at IS NULL` 条件。

~~~go
package app

import (
    "context"
    "database/sql"
    "fmt"

    "example.com/inventory/models"
    "github.com/hyperf/hf/database"
)

//hyperf:command products list
func ListProducts(ctx context.Context, _ []string, db *sql.DB) (string, error) {
    repo, err := models.ProductRepository()
    if err != nil {
        return "", err
    }
    q := database.Query{}.
        Where("deleted_at", "=", nil).
        WhereIn("category_id", 7, 8).
        OrderBy("title", false).
        Page(20, 0)
    rows, total, err := repo.Paginate(ctx, db, q)
    if err != nil {
        return "", err
    }
    return fmt.Sprintf("total=%d rows=%v", total, rows), nil
}
~~~

运行 `hf generate .`，再执行 `go run . products list`。新表应返回 `total=0 rows=[]`。按[模型示例](orm.md#创建带软删除的模型)写入商品后，再次运行就能看到商品标题。

`Query` 的方法都返回新值。分步添加条件时要保留返回值，例如 `q = q.Where(...)`。表名和列名来自映射，参数值通过驱动占位符传入。

| 方法 | 用法 |
| --- | --- |
| `repo.Find(ctx, db, id)` | 按单列主键读取，未命中时用 `errors.Is(err, sql.ErrNoRows)` 判断 |
| `Where`、`WhereIn` | 多个条件取交集。支持 `=`、`!=`、`<`、`<=`、`>`、`>=`。与 `nil` 判等生成 `IS NULL`，空的 `WhereIn` 匹配零行 |
| `OrderBy(column, descending)` | `false` 表示升序。非主键列的值相同时，框架再按主键升序排列 |
| `Page(limit, offset)` | 偏移量从 0 开始，每页 1–1,000 条。不调用 `Page` 时默认最多返回 100 条 |
| `List`、`Count`、`Paginate` | 分别返回列表、匹配总数、列表和总数。`Paginate` 会发出两次查询，需要结果一致时传入能提供同一快照的事务 |
| `Aggregate` | 支持 `COUNT`、`SUM`、`MIN`、`MAX` 和 `AVG`。结果可能为 SQL NULL 时用可空类型接收 |
| `SelectSQL(q)` | 返回 SQL、参数切片和错误，可在执行前检查语句。写日志时隐藏参数值 |

跨表筛选可用 `Join`、`LeftJoin` 或 `WhereInQuery`，通过另一仓储的 `Source()` 指定目标表。连接查询只返回主表字段，一对多连接可能让同一主表行出现多次。要按父键组织结果时，用 [ORM 批量加载](orm.md#批量加载关联)。

## 双向游标分页

列表持续新增记录时，可以用 `CursorPage` 从上一页的边界继续查，避免依赖不断变化的行偏移量。比如两件商品都叫「茶杯」，主键分别为 42 和 43。如果本页最后一行是「茶杯」42，游标里要同时保留标题和主键，下一页才不会跳过「茶杯」43。

~~~go
q := database.Query{}.Where("deleted_at", "=", nil).OrderBy("title", false)
rows, more, err := repo.CursorPage(ctx, db, q, nil, false, 20)
if err == nil && more {
    last := rows[len(rows)-1]
    next := &database.Cursor{Value: last.Title, Key: last.ID}
    rows, more, err = repo.CursorPage(ctx, db, q, next, false, 20)
}
~~~

| 要取哪一页 | 游标 | `before` |
| --- | --- | --- |
| 首页 | `nil` | `false` |
| 下一页 | 当前页最后一行 | `false` |
| 上一页 | 当前页第一行 | `true` |
| 末页 | `nil` | `true` |

游标行本身不在返回结果中。`more` 表示沿本次翻页方向是否还有数据。即使向前翻页，返回的行也保持原来的排序。只按主键排序时，游标只需填 `Key`。按其他列排序时，排序值相同的行按主键升序排列，排序值为 NULL 的行不参与分页。

每页可取 1–1,000 条，不能叠加 `Join` 或 `Page`。翻页期间应保持过滤条件、排序和权限范围一致。排序字段若被修改，仍可能漏读或重复。必须读取一致快照时，请选用合适的事务隔离级别。

## 按主键分批处理

假设要导出分类 7 中的商品，符合条件的 ID 是 2、5、9。每批读两条时，`ChunkByID` 先取出 `[2, 5]`，再查主键大于 5 的记录，得到 `[9]`。即使在处理第一批时删除了这两行，第二批也不会跳过 9。

`ChunkByID` 复用 `CursorPage`，按单列主键升序遍历。先执行 `go doc github.com/hyperf/hf/database.Repository.ChunkByID` 确认当前应用的运行时提供这个方法。

将以下函数保存为 `modules/app/export.go`。用上面的商品仓储调用 `exportProducts(ctx, db, repo, dst)`，将分类 7 中未软删除的商品逐行写入 `io.Writer`。示例编码整个商品结构体，导出前请核对允许输出的字段。

~~~go
package app

import (
	"context"
	"encoding/json"
	"io"

	"github.com/hyperf/hf/database"
)

func exportProducts[T any](ctx context.Context, db database.Executor, repo database.Repository[T], dst io.Writer) error {
	q := database.Query{}.Where("category_id", "=", 7).Where("deleted_at", "=", nil)
	enc := json.NewEncoder(dst)
	return repo.ChunkByID(ctx, db, q, 2, func(batch []T) (bool, error) {
		for _, product := range batch {
			if err := ctx.Err(); err != nil {
				return false, err
			}
			if err := enc.Encode(product); err != nil {
				return false, err
			}
		}
		return true, nil
	})
}
~~~

上例输出三行 JSON。没有匹配记录时不会调用回调。如果写入失败，函数会返回错误，已经写出的内容仍然保留。

每批可读 1 至 1000 条。允许使用空查询、`Where` 和 `WhereIn`，不接受排序、分页、连接或子查询。映射的 `Dest` 第一项必须指向能作为查询参数的主键。

回调返回 `true, nil` 继续读取，返回 `false, nil` 提前结束。回调报错或上下文取消后，框架不再查询下一批。框架在进入回调前就保存了末行主键，因此在回调中重排切片也不会改变下一批的起点。

遍历期间要保持主键稳定。`ChunkByID` 不自动开启事务。每批都读最新数据时，新插入的较大主键可能出现在后续批次，已经越过的主键不会回访。若导出结果必须对应同一时刻，由调用方开启能保持同一快照的事务，再把这个事务作为 `db` 传入。

## 选择事务包与驱动

只需事务、保存点和提交回调时，导入 `github.com/hyperf/hf/data/transaction`。这个包不注册数据库驱动，也不依赖 Redis。应用要自行引入实际使用的驱动，或交给所选的数据库组件注册。

在应用根目录运行 `GOWORK=off go doc github.com/hyperf/hf/data/transaction.Within`。若当前运行时还没有这个包，先[升级项目依赖或随附源码](../quick-start/install.md#升级和回退)。只升级 CLI 不会改变已有应用。能看到函数签名后，再改用新包，将 `data.Within`、`*data.Scope` 等改为 `transaction.Within`、`*transaction.Scope`。若旧项目依赖隐式注册 MySQL 驱动，切换前先显式导入 `_ "github.com/go-sql-driver/mysql"`。

在应用入口目录运行 `GOWORK=off go list -deps .`，再用 `sql.Drivers()` 核对进程已注册的驱动。例如，只引入 `github.com/mattn/go-sqlite3` 驱动的最小 SQLite 应用应只列出 `sqlite3`，编译依赖中不应出现 MySQL 驱动和 Redis 客户端。启用 MySQL 或 Redis 组件的应用仍会引入相应依赖。

原 `github.com/hyperf/hf/data` 包保留 `Within` 转发、四个事务状态常量以及 `State`、`Outcome`、`Scope`、`Hook` 类型别名。旧回调可继续使用。若代码依赖反射得到的包路径或 `%T` 输出，请核对类型的声明包已变为 `data/transaction`。完整模块的旧包还提供历史订单互通用的 `Open`、`Cache` 等接口，导入它仍会注册 MySQL 驱动并引入 Redis。随附运行时只保留旧包的事务接口。若要回退到没有新包的版本，先恢复旧导入和调用。

## 显式事务

将以下函数保存为 `modules/app/insert.go`。插入和回读都传入同一个 `tx`，任一步返回错误就回滚。仓储的 `Insert` 从独立参数取得主键，`Update` 则会写入所有映射的非主键字段，包括零值。

~~~go
package app

import (
    "context"
    "database/sql"

    "example.com/inventory/models"
    "github.com/hyperf/hf/data/transaction"
)

func insertProduct(ctx context.Context, db *sql.DB, p models.Product) transaction.Outcome {
    repo, err := models.ProductRepository()
    if err != nil {
        return transaction.Outcome{State: transaction.NotStarted, Err: err}
    }
    return transaction.Within(ctx, db, func(tx *transaction.Scope) error {
        if err := repo.Insert(ctx, tx, p.ID, p); err != nil {
            return err
        }
        _, err := repo.Find(ctx, tx, p.ID)
        return err
    })
}
~~~

决定是否重试时，先看 `Outcome.State`。即使 `Err` 不为空，数据库也可能已经提交。

| `Outcome.State` | 如何处理 |
| --- | --- |
| `transaction.NotStarted` | 事务未开始，检查配置、连接和上下文 |
| `transaction.RolledBack` | 已确认回滚，按业务错误决定是否重试 |
| `transaction.Committed` | 已提交。若 `Err` 非空，检查提交后回调，只补偿失败的后续工作 |
| `transaction.Unknown` | 无法确认提交或回滚结果，先按业务唯一键核实，避免重复写入 |

例如，提交时连接断开，服务器可能已经完成写入，只是客户端没有收到回执。此时框架不会调用提交钩子或重放事务。后续独立操作可以从连接池取得新连接。请保留原业务键，在确认包含该次提交的主库上核对金额、状态等字段。无法核实时返回待确认结果，不要换键再写。

`*transaction.Scope` 仅供当前回调在单个 goroutine 内使用。查询时检查 `Scan` 和 `Rows.Err()`，把意外错误返回给事务。部分驱动直到读取结果时才报告错误，框架无法在返回 `*sql.Row` 或 `*sql.Rows` 时获知这些错误。

用 `tx.AfterCommit` 登记[缓存失效](cache.md#在事务提交后删除旧值)等操作。回调按登记顺序运行，共用 3 秒的上下文时限，某个回调失败后仍会继续执行后面的回调。

进程可能在提交后、执行回调前退出。需要可靠投递的任务，应把待发消息和业务变更写入同一笔 MySQL 事务，重启后再[用事务 Outbox 补发通知](../services/queue.md#用事务-outbox-补发通知)。

### 区分局部回滚与事务失效

内层写入失败时，先确认局部回滚成功，再决定是否继续外层事务。比如导入一批商品时，允许跳过编号重复的商品。用 `tx.Nested(ctx, fn)` 为单件商品建立保存点，SQL Server 用 `tx.NestedSQLServer(ctx, fn)`。在内层回调中返回写入错误，让框架先回滚这次操作并丢弃内层登记的提交回调，再由外层处理预期的冲突。

| 发生的情况 | 外层如何处理 |
| --- | --- |
| MySQL 唯一键冲突 1062，或 SQLite `INSERT OR ABORT` 冲突，保存点已成功回滚且清理完成 | 可按业务规则跳过这件商品，继续处理下一件 |
| 保存点建立、回滚或释放失败 | 返回错误，结束整笔事务。即使错误中还包含 1062，也不能当作已恢复的重复写入 |
| `go-sql-driver/mysql` 在执行语句时返回死锁错误 1213，或 `mattn/go-sqlite3` 在 `INSERT OR ROLLBACK` 冲突后已恢复自动提交 | 原事务已结束，立即返回错误。其他驱动识别整笔回滚的能力可能不同 |

新版随附运行时和完整模块都在[通用事务包](#选择事务包与驱动)中识别 MySQL 死锁。包装语句错误时保留错误链中的 `*mysql.MySQLError`。只保留错误文本或错误码可能导致框架无法识别死锁。

事务失效后，即使外层忽略内层错误，原来的 `Scope` 也会拒绝后续查询、写入和嵌套操作。使用仍有效的上下文再次调用 `tx.QueryRowContext(...).Scan(...)` 会得到 `sql.ErrTxDone`。不要改用连接池补写商品或待发消息，否则这些写入会脱离原事务。

最后检查 `Outcome.Err` 中的原始原因和 `Outcome.State`。确认回滚时为 `transaction.RolledBack`，回滚本身返回错误时为 `transaction.Unknown`。两种情况都不执行提交回调，也不会自动重放。验证时用独立连接核对商品和待发消息，不能仅凭后续操作返回的 `sql.ErrTxDone` 推断数据库结果。

## 带条件的局部更新

客户端读到版本 3 后，其他请求可能已经转移资源、软删除记录或更新版本。使用 `UpdateColumnsWhere`，在同一条 `UPDATE` 中核对主键、租户、软删除状态和预期版本，所有条件都满足时才写入。

先在应用根目录运行 `go doc github.com/hyperf/hf/database.Repository.UpdateColumnsWhere`，确认运行时支持这个方法。下面的函数使用另一张带版本号的资源表。仓储要映射主键 `id` 和列 `tenant_id`、`deleted_at`、`version`、`enabled`，版本列使用非负的有符号 64 位整数。

先检查资源和字段权限，从已认证的身份取得租户，从客户端取得预期版本。在 `transaction.Within` 的回调中，传入事务和[已绑定的 PATCH 字段](../web/request.md#用-patch-区分省略和零值)，把函数返回的错误交给事务处理。

~~~go
package app

import (
    "context"
    "errors"
    "math"

    "github.com/hyperf/hf/data/transaction"
    "github.com/hyperf/hf/database"
    "github.com/hyperf/hf/web"
)

var errConflict = errors.New("resource unavailable or version changed")

func setEnabled[T any](ctx context.Context, tx *transaction.Scope, repo database.Repository[T],
    id, tenant, version int64, enabled web.Optional[bool], notify transaction.Hook) error {
    value, present := enabled.Get()
    if !present {
        return nil
    }
    if version < 0 || version == math.MaxInt64 {
        return errors.New("invalid version")
    }
    where := database.Query{}.
        Where("tenant_id", "=", tenant).
        Where("deleted_at", "=", nil).
        Where("version", "=", version)
    changes := map[string]any{"enabled": value, "version": version + 1}
    n, err := repo.UpdateColumnsWhere(ctx, tx, id, where, changes)
    if err != nil {
        return err
    }
    if n != 1 {
        return errConflict
    }
    if notify != nil {
        tx.AfterCommit(notify)
    }
    return nil
}
~~~

假设资源属于租户 7，尚未删除，当前版本为 3。

| 请求 | 写入结果 | 通知 |
| --- | --- | --- |
| 以版本 3 发送 `{"enabled":false}` | 停用资源，版本更新到 4 | 若提供了 `notify`，登记提交回调 |
| 再次使用版本 3、租户不符或记录已软删除 | 影响 0 行，返回 `errConflict` | 不登记 |
| 省略 `enabled` | 不执行更新 | 不登记 |

已登记的通知只在最外层事务提交后执行，回滚时丢弃。

`UpdateColumnsWhere` 要求至少一个单表 `Where` 或 `WhereIn` 条件，不接受连接、排序、分页或子查询。修改集不能为空，只能包含允许写入的列。租户条件和新版本值由服务端决定。

受影响行数来自驱动。MySQL 默认只统计实际改变的行数，同值更新和未匹配都可能返回 0。启用 `clientFoundRows=true` 后统计匹配行数。示例每次匹配都递增版本，因此可以用行数识别冲突。所有写入方都要遵守同一版本约定。

`UpdateColumns` 仍只按主键定位。两种仓储方法都不会自动添加软删除条件，也不会触发 [ORM 事件](orm.md#模型事件与字段转换)。

## 连接池和读写分离

内置 `database` 组件提供共享的写池 `*sql.DB` 和路由器 `*database.Router`，应用退出时关闭连接池。建池时不会验证连通性，可用 `db.PingContext(ctx)` 主动检查。自己管理连接池时，用 `database.NewRouter(writer, replica)` 把现有连接池交给路由器，关闭仍由创建者负责。

每个请求创建一次 `s := router.Session()`，不要跨请求或并发共享会话。多个读池按会话轮换，每个普通会话选定一个读池。

| 场景 | 使用哪个连接 |
| --- | --- |
| 普通查询 | `s.Reader()` 使用选定的读池，没有读池时使用写池 |
| 必须读主库 | 用 `s.Primary()` |
| 在 `s.Within` 中读写 | `Reader()` 和 `Primary()` 都使用当前事务 |
| `s.Within` 已提交或提交结果未知 | 该会话后续的 `Reader()` 也读主库，避免读到落后的副本 |

`database.NewRepository` 默认使用 MySQL 方言。PostgreSQL、SQLite 和 SQL Server 需要应用注册对应驱动，再创建相应的仓储，例如 `database.NewRepositoryFor(database.PostgreSQL, models.ProductModel())`。列类型和取值范围仍需匹配目标数据库。

### 用 MySQL GTID 检查副本是否追上主库

一次请求写入商品，下一次请求就要读到这次提交。可以用 MySQL 的全局事务标识（GTID）记录读操作至少要看到哪些事务。前提是启用 GTID、复制拓扑固定且没有复制过滤，每个连接池只指向一个实例。不要与同池多地址回退混用。

确认提交后，调用 `router.MySQLPosition(ctx)` 采样，再用同一个路由器的 `router.SessionAfterMySQL(ctx, pos)` 创建后续会话。位置只在当前进程和原路由器中有效。

| 检查时机 | 框架行为 |
| --- | --- |
| 创建会话 | 检查主库可写状态、服务器 UUID、GTID 模式和已执行集合。副本尚未追上时改读主库，探测失败则报错 |
| 事务外每次执行 SQL 前 | 重新核对主库，读副本时还要确认副本仍包含所需 GTID。原主降级、目标位置丢失或探测失败时返回错误，不发送业务 SQL |
| 调用 `s.Within` | 在事务连接上复核主库。失败时尝试回滚，不进入业务回调。成功后事务沿用同一连接，不逐句探测 |

把会话返回的执行器当作 `database.Executor` 使用，不要断言成 `*sql.DB`。`QueryRowContext` 的探测错误可通过 `Err` 或 `Scan` 取得。

探测完成后、SQL 发出前仍可能发生主库切换。切换时先隔离旧主库并停止复用旧会话，确认新主库已包含所需提交，再重建路由器并重新采样。

### 配置读写池和建连回退

用 `hf new --with database shop example.org/shop` 创建独立项目。

旧应用升级框架模块后应运行 `hf generate .` 和 `hf check .`。单 DSN、`Open(*Options)` 和 `*sql.DB` 注入仍可用。若已自行注册 `*database.Router`，重新生成前要移除重复的提供者，或继续使用自己的装配。

在 `config/app.json` 的 `database` 对象中合并以下字段，保留 `database.dsn`。所有端点都复用 DSN 的用户名、密码、数据库名和驱动参数。请替换示例主机名，生产环境通过[密钥文件](../core/config.md)提供 DSN。

~~~json
{
  "database": {
    "write_addrs": "write-a:3306,write-b:3306",
    "read_addrs": "read-a:3306|read-a-backup:3306,read-b:3306",
    "dial_timeout": "2s",
    "read_timeout": "5s",
    "write_timeout": "5s",
    "max_open": 16,
    "max_idle": 4
  }
}
~~~

这里有一个写池、两个读池。`write_addrs` 中的逗号分隔同一写池的候选地址，`read_addrs` 中的逗号分隔独立读池，竖线分隔同一读池的候选地址。

~~~text
写池   write-a:3306 → 建连失败时尝试 write-b:3306
读池 1  read-a:3306  → 建连失败时尝试 read-a-backup:3306
读池 2  read-b:3306
~~~

未设置 `write_addrs` 时沿用 DSN 地址，未设置 `read_addrs` 时 `Reader()` 使用写池。地址覆盖只支持 TCP，IPv6 写作 `[::1]:3306`。部署方要保证各写端点都可写且数据一致。组件只在新建连接时尝试候选地址，不选主、不检查复制进度，也不重放已交给驱动执行的写入。

`max_open`、`max_idle`、`lifetime` 和 `idle_timeout` 分别对每个池生效。上例单进程最多打开 `3 × 16 = 48` 条连接。建池时不会拨号，可用注入的 `*sql.DB` 调用 `PingContext` 检查写池，在读会话里查询以检查读池。

拨号、读取、写入三项超时各自优先使用组件显式值。留空时依次取 DSN 的对应字段（`timeout`、`readTimeout`、`writeTimeout`）和默认值（2 秒、5 秒、5 秒）。显式 `0s` 关闭对应驱动超时，负值无效。调用方的取消和截止时间始终有效。

单端点沿用驱动的拨号、读取和写入超时。多端点共用一次建连的时限，覆盖拨号和握手。截止时间取调用方与拨号超时中更早的一个，剩余时间平分给尚未尝试的端点。

例如只有 A 和 B 两个候选，总时限为 2 秒，A 最多用 1 秒。如果 A 在 0.1 秒后失败，B 还有约 1.9 秒。若拨号超时为零且调用方没有截止时间，慢端点可能一直阻塞后续尝试。

遇到网络故障、连接数已满（1040）或实例正在关闭（1053），组件可尝试下一个端点。认证失败时立即返回，保留 MySQL 错误码并隐藏服务端消息。

握手超时等驱动诊断可能把本地和目标地址写入标准错误。组件为读写池设置 `mysql.NopLogger`，关闭握手及后续操作的驱动日志。`mysql.SetLogger` 设置的全局日志器对这些池无效。其他连接池和调用方收到的错误不受影响。

框架关闭时先逆序释放读池，再释放写池。直接在 Go 中创建连接池时，给 `components/database.OpenWriter` 和 `OpenRouter` 传入同一份 `*ConnectionOptions`。打开写池后立即登记关闭回调。创建路由器失败时，已创建的读池会自动释放，写池仍由调用方关闭。成功时再登记路由器的关闭回调。

### 在同一读池内轮换首选端点

如果两个副本可以互换，但每个进程只允许打开一条读连接，把两个地址放进同一个读池，共享打开和空闲连接上限。写池另有一份相同的额度。

~~~json
{
  "database": {
    "read_addrs": "round_robin(read-a:3306|read-b:3306)",
    "max_open": 1,
    "max_idle": 1
  }
}
~~~

`read_addrs`（Go 中的 `ConnectionOptions.ReadAddrs`）里的 `round_robin(...)` 在新建物理连接时轮换首选地址。复用空闲连接不会触发轮换，连续查询可能都落在同一个副本上。

上例连续四次建连依次首选 A、B、A、B。遇到允许回退的错误时，从本次首选地址起循环尝试，每个候选最多一次。若两个副本都返回 1040，尝试顺序就是 `AB BA AB BA`。

各读池独立选择策略。例如 `round_robin(a:3306|b:3306),c:3306|d:3306` 中，第一池轮换首选地址，第二池始终先尝试 C。写池保持原顺序。建连时限、取消和认证错误的处理规则不变，组件不会重放已发出的 SQL。

### 只对可重复的查询回主

建连回退仅处理连接建立阶段。副本上的查询已经发出后，能否再查一次主库，要由业务判断。[按 ID 查商品的示例](https://github.com/hyperf/hf/blob/main/components/database/example_test.go)演示了如何为只读查询保留一次机会。

每个请求通过注入的 `*database.Router` 创建 `s := router.Session()`，调用 `catalogName(ctx, s, 42, false)`。示例查询的是模板的 `hf_catalog` 表。副本最多用掉剩余时间的一半，且不超过 100 毫秒。

| 副本查询结果 | 示例如何处理 |
| --- | --- |
| 连接故障或副本查询超时 | 在原请求剩余时间内查一次主库 |
| 未命中 | 默认返回 `sql.ErrNoRows`。需要确认另一请求刚写入的记录时，把最后一个参数改为 `true`，再向主库确认 |
| 权限错误、SQL 错误或调用方取消 | 直接返回错误 |

若只有写池、提交后已固定读主库、处于事务中或使用 GTID 定位，示例遵循原会话的路由，只查一次。在框架仓库根目录可运行内存驱动示例和故障用例，无需启动 MySQL。

~~~sh
GOWORK=off go test -count=1 -v -run '^(Example|TestCatalogName.*)$' ./components/database
~~~

### 为同步任务设置连接预算

按数据库实例计算可用连接数，先给运维和后台作业留出余量，再分给所有服务副本的读写池。滚动升级时要把新旧副本一起计入。未经配置的 `database/sql` 池默认不限制打开数，通常只保留两个空闲连接，突发并发结束后会关闭多余连接。

假设每个进程有 12 个并发任务，写池最多可用 8 条连接。启动时为新建的 `*sql.DB` 调用 `database.ConfigurePool(db, database.PoolOptions{MaxOpen: 8, MaxIdle: 8})`。检查错误后再把连接池交给处理器共享。

此时 `db.Stats().MaxOpenConnections` 应为 8，空闲上限不会让池预先建立连接。

`MaxIdle` 不能超过 `MaxOpen`。上例未限制连接寿命与空闲时间，需要时在同一次调用中传入 `Lifetime` 和 `IdleTimeout`。

在相同流量下比较 `db.Stats()` 的增量。`MaxIdleClosed` 增长快，说明连接数频繁超过空闲上限。`WaitCount` 和 `WaitDuration` 分别是等待连接的次数和累计时长。多个任务的等待会重叠，还应单独测量每笔任务的总耗时和事务提交耗时。

有排队且数据库还有余量时，再尝试提高连接上限。若提交本身变慢，先检查数据库负载和持久化延迟。使用[按键分区](../services/queue.md#按键分区处理同步任务)时，还要区分等待连接和等待分区。

事务中沿用同一个 `*sql.Tx`，不要持有连接再向池申请另一条。若所有任务都这样做，连接池可能耗尽，任务彼此等待。给数据库操作传入有超时的上下文。
