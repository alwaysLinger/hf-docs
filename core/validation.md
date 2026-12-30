# 数据校验

[开发手册](../README.md) · [HTTP 请求与绑定](../web/request.md) · [集合](collection.md)

命令参数、队列消息和已解码的对象都可以直接交给 `validation.Validate` 检查，无需启动 HTTP 服务。校验通过后再执行业务操作。如果要先检查调用权限，请用 [`validation.FormRequest[T]`](#处理错误和授权)。

## 校验一组订单明细

本例规定，每张订单包含 1 到 50 条明细。每条都要有商品编号、正整数数量和取货方式。选择配送（`ship`）时必须填写地址，自提（`pickup`）时可以省略。

用 `hf new --preset minimal demo example.org/demo` 创建应用，在 `demo/modules/orders/check.go` 中加入以下代码。注意 `lines.*.address` 如何引用同一条明细里的 `delivery`。

~~~go
package orders

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"regexp"
	"strings"

	"github.com/hyperf/hf/validation"
)

func positive(value any) bool {
	number, ok := value.(json.Number)
	if !ok {
		return false
	}
	n, err := number.Int64()
	return err == nil && n > 0
}

var fields = []validation.Field{
	{Path: "lines", Rules: []validation.Rule{
		validation.Required(), validation.Array(), validation.Length(1, 50),
	}},
	{Path: "lines.*.sku", Rules: []validation.Rule{
		validation.Required(), validation.Match(regexp.MustCompile(`^[A-Z][0-9]+$`)),
	}},
	{Path: "lines.*.qty", Bail: true, Rules: []validation.Rule{
		validation.Required(), validation.Integer(), validation.Custom("positive", positive),
	}},
	{Path: "lines.*.delivery", Rules: []validation.Rule{
		validation.Required(), validation.Match(regexp.MustCompile(`^(ship|pickup)$`)),
	}},
	{Path: "lines.*.address", Rules: []validation.Rule{
		validation.RequiredIf("lines.*.delivery", "ship"), validation.String(),
	}},
}

//hyperf:command orders check
func Check(_ context.Context, args []string) (string, error) {
	if len(args) != 1 {
		return "", errors.New("expected one JSON object")
	}
	d := json.NewDecoder(strings.NewReader(args[0]))
	d.UseNumber()
	var input map[string]any
	if err := d.Decode(&input); err != nil || input == nil || d.Decode(new(any)) != io.EOF {
		return "", validation.ErrInput
	}

	err := validation.Validate(input, fields...)
	var failed *validation.Errors
	if errors.As(err, &failed) {
		var problems []string
		for _, path := range failed.Order {
			problems = append(problems, path+"="+strings.Join(failed.Fields[path], ","))
		}
		return "", fmt.Errorf("invalid order: %s", strings.Join(problems, " "))
	}
	if err != nil {
		return "", err
	}
	return "ok", nil
}
~~~

在应用根目录 `demo/` 运行。

~~~sh
hf generate .
hf check .
go run . orders check '{"lines":[{"sku":"A7","qty":2,"delivery":"pickup"}]}'
go run . orders check '{"lines":[{"sku":"B2","qty":0,"delivery":"ship"}]}'
~~~

第一笔订单选择自提，输出 `ok`。第二笔订单的数量为零，选择了配送却没有填写地址。命令以非零状态退出，指出两处错误。

~~~text
invalid order: lines.0.qty=positive lines.0.address=required_if
~~~

如果把数量改为字符串 `"2"`，错误码会变成 `integer`。`Bail: true` 让校验器在数量类型出错后跳过 `positive`，仍会继续检查地址。

## 选择字段和路径

校验器按输入对象的 JSON 表示读取字段。结构体遵循 `json` 标签，`omitempty` 可能省略零值。若需要区分字段缺失和显式零值，可用保留键的映射。

路径从根对象出发，以 `.` 分隔。数组从零开始编号。顶层必须是对象，路径不能以 `*` 开头。

| 路径 | 在本例中的含义 |
| --- | --- |
| `lines` | 校验数组本身。子项规则不会检查缺失或空数组，所以要给父路径加上 `Required()` 和 `Array()` |
| `lines.0.sku` | 第一条明细的商品编号 |
| `lines.*.sku` | 每条实际存在的明细的商品编号 |
| `lines.*.address` | 对照 `lines.*.delivery` 校验地址。两处星号代表同一条明细 |

关联路径也从根对象开始解析，星号不能比目标路径多。

`Validate` 只检查已声明的规则，不会清洗数据、删除未知键或把字符串转成数字。接收外部输入时，请在[解码或绑定](../web/request.md)阶段限制大小和允许的字段。

## 缺失、空值和类型

| 规则 | 含义 |
| --- | --- |
| `Required()` | 字段存在且有内容。`null`、纯空白字符串、空数组和空对象均不通过。`false` 和 `0` 通过 |
| `Present()` | 必须有这个键，允许值为 `null` |
| `Missing()` | 禁止该键，包括显式的 `null` 和零值 |
| `Filled()` | 可以省略，提供后必须有内容 |
| `String()`、`Boolean()`、`Array()` | 分别检查 JSON 字符串、布尔值和数组 |
| `Integer()` | JSON 数字必须能按十进制整数解析到 `int64` |
| `Length(min, max)` | 范围包含两端，按字符串的 Unicode 码点数或数组元素数计算 |
| `Match(pattern)` | 使用 Go 正则表达式。需要整串匹配时用 `^` 和 `$` 限定范围 |

缺失字段只执行存在性和条件必填规则。`Nullable: true` 让显式的 `null` 也跳过普通类型与内容检查，但不会跳过 `Required()` 等存在性规则。存在性检查失败后会停止该字段当前规则组的后续检查。若希望其他检查也遇错即停，可设置 `Bail: true`。

在 [PATCH 请求](../web/request.md#用-patch-区分省略和零值)中，`web.Bind` 只把实际传入的字段交给校验器，保留 `false` 和 `0`。例如配额规则 `RequiredIf("enabled", false)` 在停用时要求同时给出配额，传入 `0` 满足该规则。要求键存在且允许空值时，可用 `Present()` 和 `Nullable: true`。

`web.Optional[*string]` 可以绑定 `null`。若启用了 `String()` 且没有设置 `Nullable: true`，校验会拒绝它并返回 422。换成 `web.Optional[string]` 时，`null` 在类型检查阶段即返回 400。上述状态码以启用 `web.JSONExceptions` 为前提。是否有权清空某列由应用判断。

## 关联字段与自定义规则

| 规则 | 何时生效 |
| --- | --- |
| `RequiredIf(path, values...)` | 关联字段存在且匹配任一给定标量时必填 |
| `RequiredUnless(path, values...)` | 关联字段缺失或不匹配任何给定标量时必填 |
| `RequiredWith(paths...)`、`RequiredWithAll(paths...)` | 任一或全部关联字段有内容时必填 |
| `RequiredWithout(paths...)`、`RequiredWithoutAll(paths...)` | 任一或全部关联字段缺失或为空时必填 |
| `Same(path)`、`Different(paths...)` | 要求关联字段存在，且当前值与其相等或与每一个值都不同 |
| `Confirmed()` | 需要与同路径加 `_confirmation` 的字段相等 |

关联比较检查 JSON 类型和值。缺失和显式 `null` 有区别。`Same`、`Different` 和 `Confirmed` 属于普通规则，若目标字段必须存在，请同时加上 `Required`。

自定义规则用 `validation.Custom(code, check)`。错误码应是固定的公开标识符，以英文字母开头，后续可用字母、数字、下划线和连字符。回调接收规范化的 JSON 值，数字是 `json.Number`。回调应只读，不要把用户输入拼接进错误码。

## 处理错误和授权

如果输入需要授权，创建 `validation.FormRequest[T]`，传入 `Fields` 和 `Authorize func(context.Context) (bool, error)`，再调用 `form.Validate(ctx, input)`。授权先于字段校验。只有明确公开的入口才应使用 `validation.Allow`。

| 检查结果 | 如何处理 |
| --- | --- |
| `validation.ErrUnauthorized` | 授权函数缺失或拒绝了本次调用。如果授权函数自身出错，框架原样返回该错误 |
| `validation.ErrRules` | 修正规则声明，例如空规则组、颠倒的长度范围或无效的关联路径 |
| `validation.ErrInput` | 输入无法编码为 JSON 对象，先检查输入格式 |
| `*validation.Errors` | 按 `Order` 中字段首次出错的顺序，从 `Fields` 读取每个路径去重后的错误码，映射为本地化消息 |

前三类固定错误可用 `errors.Is` 判断，例如 `errors.Is(err, validation.ErrRules)`。要读取具体的字段错误，请像订单示例一样使用 `errors.As`。
