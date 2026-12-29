# 应用测试

[开发手册](../README.md) · [创建第一个服务](overview.md) · [生命周期](../core/lifecycle.md)

下面的测试使用快速入门中的 `example.org/hello` 模块和 `greeting` 服务，不需要占用 TCP 端口。若你的模块名不同，请把导入路径改成自己 `go.mod` 中的模块名。

## 从两个入口验证同一个服务

在应用根目录运行 `go list github.com/hyperf/hf/hftest`，确认当前依赖包含这个包。主线新建的离线项目已随附它。旧应用升级 CLI 后仍使用原来的运行时，若尚无此包，可以继续使用下文的[原生测试入口](#原生测试入口)。

在应用根目录新建 `greeting_test.go`，只在测试文件里导入 `hftest`。命令行按词传入命令名，例如 `./dist/app service greeting Lin`。测试里用 `c.Call` 时，完整命令名 `"service greeting"` 是一个参数，后面才是业务输入。

~~~go
package main

import (
	"net/http"
	"testing"

	"example.org/hello/wired"
	"github.com/hyperf/hf/hftest"
)

func TestGreeting(t *testing.T) {
	t.Setenv("HF_CFG__SERVICES__GREETING__PREFIX", "shop")
	c := hftest.New(t, wired.Build)
	got, err := c.Call(t.Context(), "service greeting", "Lin")
	if err != nil || got != "command:shop:Lin" {
		t.Fatalf("command = %q, error = %v", got, err)
	}

	for _, tc := range []struct {
		text string
		code int
	}{
		{"Lin", http.StatusOK},
		{" ", http.StatusUnprocessableEntity},
	} {
		rec, err := c.JSON(t.Context(), http.MethodPost, "/services/greeting", map[string]string{"text": tc.text})
		if err != nil {
			t.Fatal(err)
		}
		hftest.AssertStatus(t, rec, tc.code)
		if tc.code == http.StatusOK {
			result, err := hftest.DecodeJSON[struct{ Value string }](rec)
			if err != nil || result.Value != "http:shop:Lin" {
				t.Fatalf("response = %q, error = %v", result.Value, err)
			}
		}
	}
}
~~~

~~~sh
hf check .
go test -run '^TestGreeting$' -v .
go test -race -count=1 ./...
~~~

使用 `-race` 时需要当前平台支持 Go 的竞态检测器，以及可用的 C 编译器。`t.Setenv` 修改进程环境，请勿在这个测试内调用 `t.Parallel()`。

测试应通过。命令和 HTTP 共享 `shop` 前缀，但各自保留入口名称。空白输入返回 422。若出现 `[no tests to run]`，核对模块目录和测试名。

### 生命周期和断言

- `hftest.New(t, wired.Build)` 构建一次应用。构建失败立即停止当前测试，成功后在测试结束时调用 `Close` 并报告清理错误。可通过 `c.App()` 访问容器和 HTTP 处理器。让自己启动的并发请求先退出，无需再手动关闭应用。
- `c.JSON` 接受非空请求方法和形如 `/path?query` 的目标，按 JSON 编码传入的值。构造或编码失败返回错误，HTTP 4xx、5xx 仍返回可检查的响应。测试自定义请求头、重复键或非法 JSON 时，用 `httptest.NewRequestWithContext` 构造服务端请求并交给 `c.Do(req)`。
- `hftest.DecodeJSON[T](rec)` 可重复读取响应。结构体要覆盖返回的全部字段，只检查部分内容时可解码为 map。配置了 [JSON 异常处理](../web/request.md)且响应包含字段规则码时，可用 `hftest.AssertFieldError(t, rec, "title", "required")` 同时核对 422、字段和规则。上例的空白输入由业务层拒绝，响应里没有字段错误码，因此用 `AssertStatus` 检查 422。
- `hftest.AssertCount(t, db, repo, query, 1)` 调用 [Repository.Count](../data/database.md)，由测试指定查询条件和执行器。核对未提交数据时传同一事务，核对已提交结果时用隔离库的写连接。租户和软删除条件由调用方显式指定。查询失败会使测试失败。测试包不会替换服务或自动回滚数据库。

## 准备可复现的测试数据

先在应用中运行 `go list github.com/hyperf/hf/hftest/factory`。如果依赖中有这个包，在测试文件里导入它。用 `base := factory.New(func(id uint64) Order { return Order{ID: id} })` 定义订单。假设 `Order` 还包含 `Paid bool`，可用 `paid := base.State(func(o *Order) { o.Paid = true })` 派生已支付订单。此时 `base.Make(101)` 仍未支付。

`rows, err := paid.MakeMany(101, 3)` 只在内存中生成编号 101、102、103。零条返回空切片，负数和序号溢出会在构造前返回错误。多个 `State` 按声明顺序执行。需要固定时间时，在构造函数中使用测试提供的时间值。每次构造应分配独立的切片、映射和指针，工厂不会深拷贝引用字段。

写入隔离库时，参见[在测试中批量创建商品](../data/orm.md#在测试中批量创建商品)。测试事务只覆盖通过该事务执行的 SQL。若 HTTP 或命令自行提交，请在独立测试库中复核并清理。

## 原生测试入口

也可以直接调用 `app, err := wired.Build()`，检查构建错误后用 `t.Cleanup` 注册清理并检查 `app.Close()` 的错误。用 `app.Call(t.Context(), "service greeting", "Lin")` 执行命令。HTTP 测试创建 `httptest.NewRecorder()`，调用 `app.HTTP.ServeHTTP(rec, req)`，再检查状态码和正文。

## 测试编译期切面

使用 `aop` 或切面指令 `//hyperf:before`、`//hyperf:aspect` 时，本地与 CI 都运行 `hf go test -race -count=1 ./...`。原生 Go 会跳过织入。带 `aop.Require` 的包会在未织入时初始化失败。仅有 `//hyperf:weave` 的项目生成包装后仍可运行原生测试。

通过公开方法分别断言正常结果和守卫拒绝的错误。针对内部调用也应覆盖一次拒绝路径。参见[同一组测试验证迁移前后行为](../core/aop-migration.md)。若项目提交了注释快照，在测试前运行 `hf aop sync --check`，避免自动同步掩盖过期内容。

## 选择测试边界

- 只验证业务算法时，直接调用普通 Go 函数或提供接口的测试实现，便于精确控制输入与失败条件。
- 要测试依赖注入、路由、配置和切面时，像上例一样通过 `wired.Build` 创建完整应用。使用 `app.Call` 和 `app.HTTP` 进入真实调用作用域。
- 要验证监听地址、信号停机或客户端断开时，启动独立进程并使用回环地址。内存响应记录器不会模拟真实套接字。
- 为每个拥有资源的应用安排清理。并发调用结束之前，不要从测试代码直接关闭容器或连接池。
