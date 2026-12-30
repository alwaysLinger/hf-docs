# 数据库迁移

[开发手册](../README.md) · [数据库与查询](database.md) · [ORM 模型](orm.md) · [缓存](cache.md)

本例分两步升级商品库。版本 1 建立 `products` 表，版本 2 添加分类索引。回退一次会删除索引，商品数据仍保留。

把结构变更按版本写入 `database.Migration` 列表，由部署工具或独立的应用命令执行。每次升级都传入完整列表。框架会核对历史表中的版本和 SQL 摘要，只执行尚未应用的版本。已经上线的版本不要再改动 `Up` 或 `Down`，后续变更追加为新版本。

## 生成建表文件

接续[商品应用](database.md#准备商品应用)的 MySQL 示例。确认 `config/local.json` 指向独立的空开发库，在 `inventory` 项目根目录运行以下命令。

~~~bash
hf make migration 1 products id:uint64,category_id:uint64,title:string,deleted_at:nulltime
~~~

命令在 `migrations/v1.go` 中生成 `V1()`，不会连接数据库。第一列是主键，可用 `int64`、`uint64` 或 `string`。后续列还支持 `bool`、`time`、`nulltime` 和 `bytes`。生成器使用 MySQL InnoDB 和 utf8mb4，版本号必须是递增的正整数，不会覆盖已有文件。

首次执行前检查回退 SQL。默认的 `Down` 会删除整张表。为防止误删商品数据，下面的 `productPlan` 把版本 1 的 `Down` 设为空字符串。

## 注册迁移命令

在 `modules/app/schema.go` 中指定连接池、方言、历史表 `products_history` 和完整迁移计划，再注册查询、升级、回退三个命令。应用只会提供显式注册的命令。如果不允许从命令行回退，省略 `RollbackProducts` 和它的声明即可。

旧版 `database.MigrationCommand` 无法识别 `migrate status` 和 `migrate rollback`。若遇到 `database: unknown migration command`，请按[升级说明](../quick-start/install.md#升级和回退)更新框架依赖或随附运行时。仅升级 `hf` 不会替换运行时的 `database` 包。

迁移已有命令时，保留原来的历史表名和迁移计划。同步调整 `//hyperf:command`、帮助注释、启动脚本和传给 `db.MigrationCommand` 的命令名。命令行按词输入 `migrate status`，Go 函数接收完整字符串 `"migrate status"`。

~~~go
package app

import (
    "context"
    "database/sql"
    "time"

    "example.com/inventory/migrations"
    "github.com/hyperf/hf/database"
)

func productPlan() []database.Migration {
    initial := migrations.V1()
    initial.Down = ""
    return []database.Migration{
        initial,
        {
            Version: 2,
            Up: "CREATE INDEX products_category_idx ON products (category_id)",
            Down: "DROP INDEX products_category_idx ON products",
        },
    }
}

func productMigration(ctx context.Context, pool *sql.DB, name string, args []string) (string, error) {
    db, err := database.New(pool)
    if err != nil {
        return "", err
    }
    ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
    defer cancel()
    return db.MigrationCommand(ctx, database.MySQL, "products_history", productPlan(), name, args)
}

//hyperf:command migrate status
//hf:summary Show applied and pending product migrations without writing.
//hf:usage migrate status
func ProductMigrationStatus(ctx context.Context, args []string, pool *sql.DB) (string, error) {
    return productMigration(ctx, pool, "migrate status", args)
}

//hyperf:command migrate
//hf:summary Apply all pending product migrations.
//hf:usage migrate --confirm
func MigrateProducts(ctx context.Context, args []string, pool *sql.DB) (string, error) {
    return productMigration(ctx, pool, "migrate", args)
}

//hyperf:command migrate rollback
//hf:summary Revert only the most recently applied product migration.
//hf:usage migrate rollback --confirm
func RollbackProducts(ctx context.Context, args []string, pool *sql.DB) (string, error) {
    return productMigration(ctx, pool, "migrate rollback", args)
}
~~~

回到项目根目录生成并构建应用。若已有 `dist/`，先移走并保留原产物。最后一条命令在空库中会报错，原因是历史表尚未创建。

~~~bash
hf generate .
hf build .
./dist/app migrate status --help
./dist/app migrate status
~~~

`--help` 不连接数据库。`migrate status` 只检查历史表是否可见并读取记录，不建表，也不申请迁移写锁。它反映的是查询时刻的历史记录。

| 查询结果 | 如何判断 |
| --- | --- |
| `migration history table not found or not visible` | 命令返回非零。首次使用空库时符合预期。若已有部署，先核对目标数据库、表名和权限 |
| 连接或查询失败、历史有未完成标记、摘要不符 | 命令返回非零。先排查原因，不能据此认定迁移从未执行 |
| 每行显示版本号和 `applied` 或 `pending` | 历史记录与计划一致，可以看出哪些版本已执行、哪些待执行 |

确认目标确实是演示用空库后，执行升级并复查状态。所有环境的迁移写命令都只接受一个参数 `--confirm`，执行账号仍需具备相应的数据库权限。

~~~bash
./dist/app migrate --confirm
./dist/app migrate status
~~~

首次升级创建历史表、商品表和索引，输出 `migrate complete`。随后应看到以下状态。

~~~text
1 applied
2 applied
~~~

再次运行相同计划会跳过已完成的步骤。增加版本 3 时，保留前两项，在 `productPlan` 末尾追加即可。混用手写和生成的迁移时，记得检查版本号是否重复。

## 单步回退与错误恢复

回退前先核对目标数据库、备份和依赖当前结构的应用版本。若上一条回退命令超时、断连或提交结果不明，先核实实际表结构和历史记录。直接重试可能把更早的版本也撤销。

只在演示库中试验以下命令。

~~~bash
./dist/app migrate rollback --confirm
./dist/app migrate status
~~~

每次回退只撤销最后一个已应用的版本，使用的仍是原历史表和完整计划。在 MySQL 上可直接调用 `db.Rollback(ctx, "products_history", productPlan())`。

第一次回退删除分类索引，状态变为 `1 applied` 和 `2 pending`。此时再回退会得到 `database.ErrIrreversible`，因为版本 1 没有回退语句，商品表会保留。重新执行 `./dist/app migrate --confirm` 可恢复索引。历史为空时回退无操作。

在代码中可用 `errors.Is` 识别以下错误。

| 错误 | 处理方式 |
| --- | --- |
| `database.ErrMigrationBusy` | 迁移锁已被占用。检查并行部署任务，确认先前任务完成后再运行 |
| `database.ErrDrift` | 历史版本或摘要与计划不符。恢复原始 SQL，通过新版本修正结构。只改空格也可能改变摘要 |
| `database.ErrDirty` | 存在未完成标记。暂停部署，对照实际表结构、备份和执行日志判断 DDL 是否已生效 |
| `database.ErrIrreversible` | 该版本没有回退语句。另行规划恢复方案，或追加新版本修复 |

历史表只能核对已保存的记录。若有人删掉末尾记录、手动改表，或连接在提交时中断，需要另行核查数据库中的实际结果。不要清空历史，也不要反复执行结果不明的 DDL。

## 从 MySQL 现有表生成迁移

如果已有可信团队维护的 InnoDB 基表，可以在独立应用中通过 `HF_MYSQL_DSN` 提供只读连接串，运行 `hf make migration --from-db 27 products` 生成 `migrations/v27.go`。临时探测程序需要 Go 和已缓存的 MySQL 驱动。

命令只读取表定义并编译生成文件，不执行迁移。已有同名文件或版本倒退都会报错。

生成器保留 `SHOW CREATE TABLE` 返回的列、默认值和索引，移除当前自增计数。视图、分区、自定义存储选项，以及含分号或特殊注释的定义可能被拒绝。检查列注释、默认值、外键依赖和回退语句，避免把敏感信息写入源码。先在空库复核，不要把建表迁移直接应用到已有同名表的库。

## 方言和事务边界

| 方言 | 执行方式 | 失败时需要注意的事 |
| --- | --- | --- |
| MySQL | `Migrate`、`Rollback` 或传 `database.MySQL`。使用会话命名锁，要求自动提交 | DDL 可能隐式提交。执行前会写入 `up` 或 `down` 标记，中断后要核实真实状态 |
| PostgreSQL | `MigrateFor`、`RollbackFor` 配合 `database.PostgreSQL` 和事务级咨询锁 | 一次升级中的所有待执行版本和历史写入共用事务 |
| SQLite | `MigrateFor`、`RollbackFor` 配合 `database.SQLite`，在核对历史前取得写锁 | 一次升级共用事务，可能与其他写操作争用锁 |
| SQL Server | 当前没有迁移执行器 | 使用应用自己的结构部署流程 |

例如 PostgreSQL 应使用 `db.MigrateFor(ctx, database.PostgreSQL, "products_history", plan)`，并单独编写该方言的 `plan`。生成器的 MySQL 语句含无符号类型和引擎选项，不能直接复用。

每个方向只使用一条可信的 DDL。PostgreSQL 和 SQLite 的执行器接受建表、改表、删表以及创建或删除索引，拒绝多语句和显式事务控制。MySQL 连接应关闭多语句选项。生产环境建议为部署命令使用独立连接和权限，避免普通请求执行 DDL。
