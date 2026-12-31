# ORM 模型与关联

[开发手册](../README.md) · [查询与事务](database.md) · [数据库迁移](migrations.md) · [缓存](cache.md)

如果商品下架后仍要保留历史记录，可以给模型配置软删除。普通查询会自动隐藏已删除的商品，查看历史时再显式包含它们。

这里用到两种模型。`database.Model[T]` 描述表和列如何映射到 Go 值。`orm.Model[T, K]` 在仓储上提供按主键操作、软删除、事件和变更追踪。`T` 是一行数据的类型，`K` 是可比较的主键类型。模型可以共享，执行操作时再传入连接池或事务。

## 创建带软删除的模型

先完成[商品应用](database.md#准备商品应用)的模型生成、[建表](migrations.md#注册迁移命令)和[列表命令](database.md#查询与分页)。生成的 `models.Product` 有 `ID`、`CategoryID`、`Title` 和 `DeletedAt` 四个字段。

在 `modules/app/product_model.go` 中配置软删除并添加一条演示命令。`DeletedAt` 指定删除时间列，`Deleted` 判断记录是否已删除，`Mark` 负责设置或清除删除时间。三项必须一起配置。若全部省略，`Delete` 会物理删除记录。

~~~go
package app

import (
    "context"
    "database/sql"
    "fmt"
    "time"

    "example.com/inventory/models"
    "github.com/hyperf/hf/database/transaction"
    "github.com/hyperf/hf/orm"
)

func productModel() (orm.Model[models.Product, uint64], error) {
    repo, err := models.ProductRepository()
    if err != nil {
        return orm.Model[models.Product, uint64]{}, err
    }
    return orm.New(repo, orm.Options[models.Product, uint64]{
        Key: func(p models.Product) uint64 { return p.ID },
        DeletedAt: "deleted_at",
        Deleted: func(p models.Product) bool { return p.DeletedAt.Valid },
        Mark: func(p *models.Product, at *time.Time) {
            p.DeletedAt = sql.NullTime{}
            if at != nil {
                p.DeletedAt = sql.NullTime{Time: *at, Valid: true}
            }
        },
    })
}

//hyperf:command products add
func AddProduct(ctx context.Context, _ []string, db *sql.DB) (string, error) {
    products, err := productModel()
    if err != nil {
        return "", err
    }
    row := models.Product{ID: 42, CategoryID: 7, Title: "茶杯"}
    out := transaction.Within(ctx, db, func(tx *transaction.Scope) error {
        return products.Create(ctx, tx, row)
    })
    if out.Err != nil {
        return "", fmt.Errorf("create product (%s): %w", out.State, out.Err)
    }
    return "created 42", nil
}
~~~

确认开发库的商品表为空，再运行以下命令。

~~~bash
hf generate .
go run . products add
go run . products list
~~~

`products add` 应输出 `created 42`，`products list` 的结果应包含 `茶杯`。再次执行 `products add` 会遇到重复主键。实际应用应分配唯一编号，并根据[事务结果](database.md#显式事务)决定是否重试。

| 操作 | 商品 42 的状态 |
| --- | --- |
| `products.Find(ctx, db, 42)` | 能读到刚创建的商品 |
| `products.Delete(ctx, tx, 42)` | 写入删除时间。普通 `Find` 返回 `sql.ErrNoRows`，`List` 在分页前排除该记录 |
| `products.WithDeleted().Find(ctx, db, 42)` | 能查看已删除的记录。`WithDeleted` 只改变模型副本的查询范围 |
| `products.Restore(ctx, tx, 42)` | 清除删除时间，普通查询可再次读到该商品 |

删除和恢复都要在事务中执行。后续示例需要商品 42 可见，若试过删除，请先恢复。

## 只更新变更列

假设你正在修改商品标题，管理员同时把分类从 7 改为 8。用旧快照调用 `Update` 会写入所有非主键列，有可能把分类改回 7。用 `UpdateDirty` 比较编辑前后的快照，只写变化的列，就能保留管理员提交的新分类。

只需比较一次时，调用 `products.Dirty(before, next)` 可取得排好序的变更列名。要在多次编辑中追踪变化，可用 `Track` 创建独立的编辑器。将下面的函数保存到 `modules/app/edit.go`，`before` 是编辑前读到的商品。

~~~go
package app

import (
    "context"
    "database/sql"

    "example.com/inventory/models"
    "github.com/hyperf/hf/database/transaction"
)

func renameProduct(ctx context.Context, db *sql.DB, before models.Product, title string) transaction.Outcome {
    products, err := productModel()
    if err != nil {
        return transaction.Outcome{State: transaction.NotStarted, Err: err}
    }
    edit, err := products.Track(before, func(p models.Product) models.Product { return p })
    if err != nil {
        return transaction.Outcome{State: transaction.NotStarted, Err: err}
    }
    next := edit.Current()
    next.Title = title
    if err := edit.Replace(next); err != nil {
        return transaction.Outcome{State: transaction.NotStarted, Err: err}
    }
    return transaction.Within(ctx, db, func(tx *transaction.Scope) error {
        return edit.Save(ctx, tx)
    })
}
~~~

`Current()` 返回可编辑的副本，调用 `Replace(next)` 后改动才进入编辑器。示例只有值字段，克隆函数可以原样返回。对于切片、映射、指针或含可变内容的 `orm.JSON[T]`，克隆函数还要复制底层数据。

| 想知道什么 | 调用方式 |
| --- | --- |
| 标题相对原始快照变了吗 | `edit.IsDirty("title")`，参数是 SQL 列名 |
| 本地有哪些待保存的变化 | `edit.Dirty()` |
| 最近一次保存实际改变了哪些值 | 外层事务提交后查看 `edit.Changes()` |
| 如何放弃本地修改 | `edit.DiscardChanges()` |

`edit.Save` 只在外层事务确认提交后才更新原始快照。`Changes()` 比较本次操作锁定的行和写后回读的行，包括保存事件和数据库生成的变化，排除其他连接先前提交的修改。

没有变更时仍刷新快照，清空上次变化。回滚或结果未知时保留原编辑状态。`SyncChanges()` 和 `SyncOriginal()` 只操作本地快照，`Save` 后无需手动调用。

若同时修改了标题和分类，想先保存标题、保留分类的本地修改，把事务回调中的 `return edit.Save(ctx, tx)` 替换为以下代码。

~~~go
return edit.SaveExcept(ctx, tx, func(dst *models.Product, src models.Product) {
    dst.CategoryID = src.CategoryID
})
~~~

这个函数会执行两次。写入前用原始分类替换待提交的分类，回读后再把本地分类放回编辑器。只复制需要暂缓保存的变更字段，不要在函数里执行其他操作。写入事件仍可修改字段。提交后 `Original()` 反映库中分类，`Current()` 保留本地分类，两者不同时 `IsDirty("category_id")` 仍为真。

同一编辑器不能在多个 goroutine 间共享。每个事务只保存一次，等 `Within` 返回后再继续编辑。如果在提交前修改编辑器，提交回调会报错并保留新编辑。先检查 `out.State`，已提交时不要重放写入，结果未知时先核对数据库。若随后又写过同一行，请重新加载快照。

`UpdateDirty` 只能避免覆盖未编辑的列。两个人都改标题时，后写入者仍可能覆盖前一人的修改。需要拒绝过期编辑时，在事务中增加版本检查。不要直接编辑主键或软删除状态。

处理 [PATCH 请求](../web/request.md#用-patch-区分省略和零值)时，在事务内检查租户、软删除状态和字段权限。保留原快照，只把 `Get()` 确认传入的字段合并到独立副本中。没有可修改的字段就提前结束。

若传入的列即使值相同也要写入，可以用仓储的 `UpdateColumns`。它只按主键定位。要在写入时核对租户、软删除状态或版本，请用 [`UpdateColumnsWhere`](database.md#带条件的局部更新) 显式传入条件。两种仓储写入都不会触发模型事件。

## 批量加载关联

一次列出多个分类下的商品时，先收集分类编号，再批量查询，避免每个分类都发起一次查询。在 `modules/app/category.go` 中加入以下函数。加载器使用 `productModel()` 返回的模型，因此会自动排除软删除记录。

~~~go
package app

import (
    "context"

    "example.com/inventory/models"
    "github.com/hyperf/hf/database"
    "github.com/hyperf/hf/orm"
)

func byCategory(ctx context.Context, db database.Executor, ids []uint64) (map[uint64][]models.Product, error) {
    products, err := productModel()
    if err != nil {
        return nil, err
    }
    load := orm.Batch[uint64](db, products, "category_id")
    return orm.HasMany(ctx, ids, load, func(p models.Product) uint64 {
        return p.CategoryID
    })
}
~~~

即使某个分类没有商品，`HasMany` 也会为它保留空切片。每个键至多对应一条记录时用 `HasOne`，出现多个匹配结果会报错。多对多关系用 `ManyToMany`，先加载中间表，再按目标键加载关联记录。

`Batch` 每组最多处理 500 个键，结果满 500 行时会继续查下一页。要在多页之间保持一致，请传入能提供稳定快照的事务。

## 按分类统计商品

分类列表只需展示商品数量时，用 `orm.WithCount`。只需判断分类里有没有商品时，用 `orm.WithExists`。若页面需要同时展示两项，查询一次数量即可，用 `counts[id] > 0` 得到是否存在。两种查询都按外键分组，不加载商品明细，也不触发 `Retrieved` 事件。

在 `modules/app/category_stats.go` 加入下面两个函数，按需调用。它们接收上文 `productModel()` 创建的模型，统计标题为“茶杯”的可见商品。

~~~go
package app

import (
	"context"

	"github.com/hyperf/hf/database"
	"github.com/hyperf/hf/orm"
)

func cupCounts[T any](ctx context.Context, db database.Executor, products orm.Model[T, uint64], ids []uint64) (map[uint64]int64, error) {
	q := database.Query{}.Where("title", "=", "茶杯")
	return orm.WithCount(ctx, db, products, q, "category_id", ids)
}

func hasCups[T any](ctx context.Context, db database.Executor, products orm.Model[T, uint64], ids []uint64) (map[uint64]bool, error) {
	q := database.Query{}.Where("title", "=", "茶杯")
	return orm.WithExists(ctx, db, products, q, "category_id", ids)
}
~~~

在只有编号 42 的示例商品时，传入 `ids := []uint64{7, 8, 7}`。调用 `cupCounts(ctx, db, products, ids)`，检查错误后应读到分类 7 有 1 件、分类 8 有 0 件。改用 `hasCups` 则分别为 `true`、`false`。两种结果都包含分类 8。软删除商品后，分类 7 的数量也为 0。若要计入已删除商品，传入 `products.WithDeleted()`。

- 过滤条件只用 `Where` 和 `WhereIn`，列名须在关联模型中映射。多租户表还要按已认证的租户加上 `q = q.Where("tenant_id", "=", tenantID)`。示例商品表没有租户列。
- 外键须满足 `orm.RelationKey`，支持字符串、有符号或无符号整数及其命名类型，不含 `uintptr`。数据库与 Go 对键的相等判断和回读值应一致。若数据库忽略大小写，先统一字符串键的存储和输入格式。
- 空输入不发查询。每种统计先去重，每 500 个不同的键执行一次查询，501 个键执行两次。每条语句连同过滤条件最多绑定 999 个参数，超出时返回错误。多批次需要相同视图时，传入有稳定快照的事务。取消或出错时不返回部分结果。

## 模型事件与字段转换

`orm.Options.On` 在操作过程中同步执行，签名为 `func(context.Context, orm.Event, *models.Product) error`。模型写入使用保存点，事件返回错误可撤销该次写入。把错误继续返回给外层事务，整个事务就会回滚。`AfterCommit` 在提交后才执行，此时无法撤销写入。

| 操作 | 同步事件 | `AfterCommit` 接收 |
| --- | --- | --- |
| 新建 | saving → creating → created → saved | `orm.Created` |
| 全量更新或确有变更的部分更新 | saving → updating → updated → saved | `orm.Updated` |
| 删除 | deleting → deleted | `orm.Deleted` |
| 恢复 | restoring → saving → updating → updated → saved → restored | `orm.Restored` |
| 查询 | 每条可见记录触发 retrieved | 无 |

### 区分已写入和已提交

`On` 收到 `created` 时，当前保存点中的插入已经成功，外层事务仍可能回滚。只有外层确认提交后才会调用 `AfterCommit`。需要可靠投递的通知请使用[事务发件箱](../services/queue.md)。如果 SQLite 的冲突策略忽略了插入，`Create` 返回错误，即使相同主键的记录本来就存在，也不会触发 `created`、`saved` 或提交事件。MySQL 全量更新为同一个值时，影响零行仍可成功。

启用任一回调后，`Create` 和全量 `Update` 会在同一保存点内按主键回读映射列。请保留读取权限，并为每次写入多预留一次查询。回读失败会撤销这次操作。事件反映该次写入时数据库实际保存的值，包括默认值和类型转换。同一事务后续再次修改该行，不会改写此前的快照。

每次模型写入只解析一次主键。若自定义主键实现 `driver.Valuer`，锁定、写入和回读都会使用同一个值。不同操作之间仍须确保主键稳定。

仅在写入前的回调修改允许的字段。`On` 中的写后值只在回调期间借用，切片与指针指向的内容也只能读取。需要在回调外持有时请自行复制。自定义扫描器应为每行提供独立存储。调用方在 `Create` 返回后可复用自己的字节缓冲区。

没有变更的 `UpdateDirty` 仍会读取并检查记录，通常只触发 saving、saved，不发送更新通知。直接调用仓储会绕过模型事件和软删除保护。依赖事件实现[缓存失效](cache.md#在事务提交后删除旧值)时，请统一写入入口。

从现有 MySQL 表生成映射，可通过环境变量 `HF_MYSQL_DSN` 提供连接串，再执行 `hf make model --from-db Product products`。它与手写字段规格的生成命令二选一，不会覆盖已有文件。默认要求单列主键，时间列可映射成 `sql.NullTime`。

遇到 JSON 或自定义字段时，可以手写 `database.Model`。`Values` 按列顺序返回非主键参数，`Dest` 先返回主键指针，再返回各列指针。对于 `orm.JSON[T]`，`Valid=false` 表示 SQL NULL，有效 JSON 文档中的 `null` 则是一个 JSON 值。

## 提交后更新 Elasticsearch 索引

商品改名后，如果先写搜索索引再提交数据库，事务回滚时搜索结果就会显示错误的标题。用 [`elasticsearch/projection`](../api/go/orm.md#elasticsearchprojection) 把变更登记在当前事务上。只有外层事务确认提交，框架才会把快照写入索引。

假设应用已有指向商品索引的别名 `products`，映射允许字符串字段 `title` 和布尔字段 `hf_deleted`。把下面的函数放到 `modules/app/index.go`。调用方在应用启动时通过 [`elasticsearch.New`](../api/go/orm.md#elasticsearch) 建立客户端，停止时调用 `Close`。框架的最小随附运行时也包含这两个包。

~~~go
package app

import (
	"errors"

	"github.com/hyperf/hf/database/transaction"
	"github.com/hyperf/hf/elasticsearch"
	"github.com/hyperf/hf/elasticsearch/projection"
)

func StageProductTitle(tx *transaction.Scope, client *elasticsearch.Client,
	id string, version int64, title string) error {
	if client == nil {
		return errors.New("missing Elasticsearch client")
	}
	p := projection.Projector{Engine: client, Index: "products"}
	return p.AfterCommit(tx, projection.Change{
		ID: id, Version: version, Fields: map[string]any{"title": title},
	})
}
~~~

在事务回调里完成 SQL 更新后，传入同一个 `tx` 和刚写入的版本号，将函数返回的错误交给外层事务。登记时立即序列化字段，回滚到保存点会移除该层登记的变更。`Version` 必须为正整数，同一商品的每次变更都要递增。删除使用 `Deleted: true`，恢复时写入更高版本的完整字段。不要自行设置 `hf_deleted`。

在隔离环境分别提交和回滚一次改名。用 `client.Refresh(ctx, "products")` 刷新，再用 `p.Search` 查询商品，确认只出现已提交的标题。若 `Outcome.State` 已为 `transaction.Committed` 而 `Outcome.Err` 非空，先核对失败原因，不要重跑商品更新。可用 `errors.As` 提取 `*projection.Failed` 检查逐项状态，传输失败时还需核对实际写入结果。必须可靠补发时，用[事务发件箱](../services/queue.md#用事务-outbox-补发通知)在同一事务内记录变更。

## 在测试中批量创建商品

在同一商品应用的 `modules/app/products_test.go` 中加入以下辅助函数。请使用已建表的独立测试库，确保编号 101–103 可用。运行 `go list github.com/hyperf/hf/hftest/factory` 可确认当前依赖包含[测试工厂](../quick-start/testing.md#准备可复现的测试数据)。

~~~go
package app

import (
    "context"
    "database/sql"

    "example.com/inventory/models"
    "github.com/hyperf/hf/database/transaction"
    "github.com/hyperf/hf/hftest/factory"
)

func createProducts(ctx context.Context, db *sql.DB) transaction.Outcome {
    products, err := productModel()
    if err != nil {
        return transaction.Outcome{State: transaction.NotStarted, Err: err}
    }
    base := factory.New(func(id uint64) models.Product {
        return models.Product{ID: id, CategoryID: 7, Title: "茶杯"}
    })
    rows, err := base.MakeMany(101, 3)
    if err != nil {
        return transaction.Outcome{State: transaction.NotStarted, Err: err}
    }
    return transaction.Within(ctx, db, func(tx *transaction.Scope) error {
        return factory.CreateMany(ctx, tx.Nested, rows, products.Create)
    })
}
~~~

在测试中调用 `out := createProducts(t.Context(), db)`。应得到 `out.State == transaction.Committed` 且 `out.Err == nil`，再用独立写连接确认三行都已入库。SQL Server 要传 `tx.NestedSQLServer`。

对于使用复合主键的流水记录，可传入签名为 `func(context.Context, *transaction.Scope, Row) error` 的业务写入函数。

`CreateMany` 按顺序写入，整批共用一个保存点，每行仍执行模型事件。如果商品编号 103 与已有记录冲突，错误中的 `row 3` 指批内第 3 行。行号从 1 开始，与商品编号不同。

要在测试里定位失败行，导入标准库 `errors`，声明 `var row *factory.RowError`。当 `errors.As(out.Err, &row)` 为真时，`row.Row` 是批内行号，`row.Err` 是该行错误。也可继续对 `out.Err` 使用 `errors.Is` 或 `errors.As` 检查底层原因。批次开始前的错误没有行号。

保存点回滚成功后，本批写入和提交钩子都会撤销，已经执行的外部操作无法撤销。

示例将错误返回给外层，整个事务回滚。若要保留本批之前的写入，只有在局部回滚和保存点清理都成功后，才可处理预期冲突并继续。遇到[保存点失败或整笔事务失效](database.md#区分局部回滚与事务失效)时，原来的 `Scope` 会拒绝后续读写。将错误返回给外层，保留行号和底层原因。

空批次不会建立保存点。取消后停止后续写入，最终结果以 `transaction.Within` 为准。`Committed` 带回调错误表示数据已提交，`Unknown` 需要先核对写入结果。两种情况都不要自动重试。
