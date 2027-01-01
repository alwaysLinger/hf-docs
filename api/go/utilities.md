# 集合与常用工具

[API 索引](README.md) · [开发手册](../../README.md)

[`collection`](#collection) · [`stringable`](#stringable) · [`carbon`](#carbon) · [`carbon/carbonsql`](#carboncarbonsql) · [`carbon/locale`](#carbonlocale) · [`translation`](#translation) · [`constants`](#constants) · [`codec/json`](#codecjson) · [`snowflake`](#snowflake) · [`rpn`](#rpn)

## collection

`github.com/hyperf/hf/collection` · [源码](https://github.com/hyperf/hf/tree/main/collection)

处理一批查询结果时，`Filter` 按原顺序筛选并重新编号，`Map` 逐项转换。若要[按仓库整理发货明细](../../core/collection.md)，对仓库依次为 `west, east, west` 的三行调用 `GroupBy`，第一组的 `Key` 为 `west`，`Items` 保留第 1、3 行。改用 `KeyBy` 时，同名键只保留最后一行，遍历顺序由 Go 的 map 决定。两者都要求键可比较。

`Chunk` 把切片分成每批最多 `size` 个元素的独立切片，`size <= 0` 时返回空切片。所有操作都立即执行，结果容器是新建的，元素只做浅拷贝。回调应避免修改原数据。

~~~text
func Chunk[T any](items []T, size int) [][]T
func Filter[T any](items []T, keep func(T) bool) []T
func GroupBy[T any, K comparable](items []T, key func(T) K) []Group[K, T]
func KeyBy[T any, K comparable](items []T, key func(T) K) map[K]T
func Map[T, U any](items []T, fn func(T) U) []U

type Group[K comparable, T any] struct
    field Group.Items []T
    field Group.Key K
~~~

## stringable

`github.com/hyperf/hf/stringable` · [源码](https://github.com/hyperf/hf/tree/main/stringable)

把字符串转换为 `Value` 后，可连用 `Trim`、`Append`、`Replace`、`Upper`、`Lower`，再用 `String` 取回字符串。原值保持不变。`Studly` 按空白、连字符和下划线分词，将各词首字母大写后拼接。`Camel` 再将结果首字母小写，如 `order_line-item` 变为 `orderLineItem`。

`Length` 和 `Substr` 按 Unicode 码点计数。起点从 0 开始，负起点从末尾倒数，负长度表示去掉末尾对应数量的码点。例如 `Value("中文-🐈-cli").Substr(3, 1)` 得到 `"🐈"`。`Before` 和 `After` 按第一次匹配分割，找不到分隔符时均返回原值。空串作为查找条件时，`Contains` 返回 `false`，`Replace` 保留原值。

~~~text
type Value string
    func (Value).After(part string) Value
    func (Value).Append(parts ...string) Value
    func (Value).Before(part string) Value
    func (Value).Camel() Value
    func (Value).Contains(part string) bool
    func (Value).Length() int
    func (Value).Lower() Value
    func (Value).Replace(search string, replace string) Value
    func (Value).String() string
    func (Value).Studly() Value
    func (Value).Substr(start int, length int) Value
    func (Value).Trim() Value
    func (Value).Upper() Value
~~~

## carbon

`github.com/hyperf/hf/carbon` · [源码](https://github.com/hyperf/hf/tree/main/carbon)

### 按月计算账期

每月 31 日出账，遇到 2 月就取当月最后一天，3 月仍要回到 31 日。用 `AddMonthsNoOverflow(n)` 从原始账单日分别计算每一期。它会保留当地时间，目标月没有这一天时才向前截到月末。

下面的函数接收首期日期、期数偏移量和业务地区。调用方用 `time.LoadLocation("America/New_York")` 加载地区并检查错误。运行环境需提供相应的时区数据。

~~~go
func billingDate(first string, n int, loc *time.Location) (string, error) {
	start, err := carbon.ParseInLocation(time.DateOnly, first, loc)
	if err != nil {
		return "", err
	}
	return start.AddMonthsNoOverflow(n).Format(time.DateOnly), nil
}
~~~

以 `2025-01-31` 为首期，传入 `1` 和 `2` 分别得到 `2025-02-28` 和 `2025-03-31`。如果从 2 月 28 日再加一个月，新的起算日是 28 日，结果就会变成 3 月 28 日。

### 选择输入方式

- 已有 `time.Time` 时，用 `New` 保留地区并截断到微秒。已有时间戳需要转到业务地区时，用 `carbon.New(t.In(loc))`。
- 带偏移量的时间戳用 `Parse`。它使用 Go 的 `time.RFC3339` 布局。数字偏移量保持固定，即使服务器所在地区有夏令时，也不会影响后续运算。
- 当地日期或时间用 `ParseInLocation`，布局和时区解释遵循 `time.ParseInLocation`。要按指定地区的夏令时规则计算，优先传入不含偏移量的当地时间。输入自带的数字偏移量与地区不符时，Go 会保留该偏移量。
- 逐项填写的年月日和时分秒用 `CreateSafe`。年份须在 1 到 9999 之间，微秒须在 0 到 999999 之间。2 月 30 日、纽约的 2025 年 3 月 9 日 02:30、会编码成 `null` 的零时刻和超出 JSON 年份范围的 UTC 时间都会返回错误。秋季回拨时，同一个当地时间可能出现两次，默认由 `time.Date` 选择。要指定其中一次，可用 `Parse` 传入明确的偏移量。

`ParseInLocation` 和 `CreateSafe` 都要求非空的 `loc`。三个解析和构造函数出错时均返回零值和错误，请先检查错误再计算日期。

### 选择日历规则

`AddDays`、`AddWeeks`、`AddMonths` 和 `AddYears` 按当地日历运算，接受负数并返回新值。跨越夏令时切换日时，加一天可能只过去 23 小时。正常进位遵循 `time.Time.AddDate`，例如 2025 年 1 月 31 日加一个月得到 3 月 3 日，2024 年 2 月 29 日加一年得到 2025 年 3 月 1 日。需要保留在目标月内时用 `AddMonthsNoOverflow` 或 `AddYearsNoOverflow`，后者在这个闰日示例中得到 2 月 28 日。遇到时钟跳过或重复的时间，日历运算沿用 Go 的处理规则。

### 按业务地区查询当天订单

先确定业务地区，用同一次时钟读数计算当天起点和下一日起点。假设订单时间按 UTC 存储，下面的函数把两个边界转成 UTC，供查询 `created_at >= ? AND created_at < ?` 使用。将返回值依次绑定到两个参数。相邻两天共用一道边界，下一天零点的订单只计一次。

~~~go
func orderDay(clock carbon.Clock) (time.Time, time.Time, bool) {
	start, end := clock.Now().DayBounds()
	if start.IsZero() || end.IsZero() {
		return time.Time{}, time.Time{}, false
	}
	return start.UTC(), end.UTC(), true
}
~~~

生产环境可用 `carbon.Clock{Location: loc}`。测试时给 `NowFunc` 传入返回固定 `time.Time` 的函数。例如地区为纽约，读数为当地 2025 年 3 月 9 日中午，起止时刻应为 `2025-03-09T05:00:00Z` 和 `2025-03-10T04:00:00Z`，相隔 23 小时。到 11 月 2 日，同样的查询覆盖 25 小时。

- `Clock{}` 默认读取系统时钟，使用 UTC。每次调用 `Now`、`Today`、`Yesterday`、`Tomorrow` 或 `IsToday` 各读取一次。跨协程共享时，传入的读取函数也要支持并发。需要同一份时间快照时，先取一次 `Now()`。如果读数为零值，示例返回 `false`，此时应跳过查询。
- `DayBounds`、`MonthBounds`、`QuarterBounds`、`YearBounds` 返回当地周期起点和下个周期起点。`WeekBounds(time.Monday)` 以周一为首日，传入无效的星期会返回错误。零值返回两个空边界。午夜跳时取当天第一个有效时刻，午夜重复取第一次。整天被跳过时，昨天和明天按实际存在的相邻日期计算。用上界排除下一周期，无需根据数据库精度减去一微秒。
- `t.InRange(start, end)` 按实际时刻判断是否在 `[start, end)` 内。任一值缺失、起止相同或倒置都返回 `false`。`t.IsSameDay(other)` 把两个时间都放在 `t` 的地区比较，交换顺序可能改变结果。`clock.IsToday(t)` 以时钟地区为准。
- `IsWeekend` 判断当地是否为周六或周日，`IsLeapYear` 判断当地年份是否为闰年。`ToDateString` 和 `ToDateTimeString` 分别按当地日期和精确到秒的日期时间输出，如 `2025-03-09` 和 `2025-03-09 12:00:00`。自定义显示仍用 Go 的 `Format`。零值的日期判断均返回 `false`，这两个格式化方法返回空字符串。

如果某个端点恰好是 Go 零值，或历史回拨把同一周期拆成不连续的两段，区间方法会返回两个零值。比如 `America/St_Johns` 在 2009 年 11 月 1 日 00:01 回拨到前一日 23:01，这两个当地日期都无法用单一区间准确查询。此时不要直接绑定零值。查询历史报表时需要按实际时区变化分段处理。

### 计算日期差和工作日

假设订单从 23:59 等到次日 00:01。计时器经过了两分钟，按日期统计却跨了一天。先确定业务地区，按需要选择计算方式。

| 业务问题 | 调用 | 如何理解结果 |
| --- | --- | --- |
| 实际等了多久 | `end.Sub(start.Time)` | 返回 Go 的 `time.Duration`。纽约切换夏令时的自然日可能经过 23 或 25 小时。超过约 290 年时结果会饱和。 |
| 跨了几个日期 | `start.CalendarDaysUntil(end)` | 只比较公历年月日。同日经过 23 小时仍为 0。地区改动日期线时，跳过的日期也计入日期差。 |
| 过了几个完整账月 | `start.FullMonthsUntil(end)` | 以较早的时刻为起点，用 `AddMonthsNoOverflow` 直接定位目标账月，只有达到对应时刻才计入。反向取负，余下的部分向零截断。 |

两个日期差方法都返回 `(int, error)`，都把终点换到起点地区。要在相同地区计算正反两个方向，先对两端调用 `carbon.New(t.In(loc))`。零值和业务地区中年份超出 1 到 9999 的日期会返回错误。按日期相减时，历史回拨可能使实际稍晚的时刻落在前一天。

从 2025 年 1 月 31 日中午到 2 月 28 日中午，完整账月为 1。提前一微秒就只过了 0 个完整账月。迁移 PHP Carbon 3 代码时要核对口径。在此例中，`diffInMonths` 返回 28/31，直接转成整数会丢掉这个账月。

**按工作日承诺发货时间**

`WorkCalendar{}` 默认只排除周六和周日。以下示例用业务地区的日期指定补班和放假。这里的日期安排是示例数据。

~~~go
func shippingDate(order carbon.Time, n int) (carbon.Time, error) {
	calendar := carbon.WorkCalendar{
		IsWorkday: func(day carbon.Time) bool {
			switch day.ToDateString() {
			case "2025-05-03":
				return true
			case "2025-05-05":
				return false
			}
			return !day.IsWeekend()
		},
		MaxDays: 30,
	}
	return calendar.Add(order, n)
}
~~~

从 2025 年 5 月 2 日周五 16:00 开始，加一个工作日得到补班的 5 月 3 日 16:00，加两个得到 5 月 6 日 16:00。`IsWorkday` 完全替换默认规则，接收当天的第一个有效时刻。共享日历时，回调也要支持并发调用。

- `Add` 从起点之后或之前寻找工作日，负数向前回推，0 返回起点。保留当地时分秒和微秒。如果目标时刻被夏令时跳过，会返回错误。重复时刻按 `CreateSafe` 处理。
- `Count(start, end)` 按起点地区统计日期，包含较早日，排除较晚日，反向取负。默认规则从周六加一个工作日得到周一，从周六到周一的工作日数却是 0，因为区间只含周六和周日。
- `MaxDays` 限制一次调用最多检查的日期数。0 使用默认的 3660 天，负值无效。整日被跳过时占用一天预算，跳过该日的回调。超过预算、遇到被历史回拨拆成两段的日期或缺失边界、输入无效时，方法返回零值和错误。先检查错误再使用结果。

### 按日历间隔遍历账期

需要列出一段时间内的每个账单日时，用 `carbon.Period` 指定起点、终点和步长。下面的函数从首期开始按月生成日期，直到下一期超过截止时刻。

~~~go
func billingDates(first, last carbon.Time) ([]string, error) {
	period := carbon.Period{
		Start: first,
		End:   last,
		Step:  carbon.Interval{Months: 1},
	}
	var dates []string
	for date, err := range period.Dates() {
		if err != nil {
			return nil, err
		}
		dates = append(dates, date.ToDateString())
	}
	return dates, nil
}
~~~

以当地 2025 年 1 月 31 日零点为起点，3 月 31 日零点为终点，结果为 `2025-01-31`、`2025-02-28`、`2025-03-31`。默认每一期都从首期加上相应的月数，因此 3 月仍在 31 日出账。设置 `Cumulative: true` 后，每次从上一个候选日期继续计算，2 月 28 日再加一个月就到了 3 月 28 日。

只移动一次时，可调用 `step.AddTo(first)`，检查返回的时间和错误。`Interval` 的 `Years` 和 `Months` 先合并为总月数，目标月没有对应日期时截到月末，再加 `Days` 个当地日历日。跨夏令时切换日沿用 Go 的日历规则。如果跳过整日导致结果停在原地或方向相反，`AddTo` 会返回错误。要经过固定的 24 小时，用 `time.Duration` 和 `first.Add(24 * time.Hour)`。

- `Start` 和 `End` 都必填，按实际时刻比较。默认包含起点，恰好到达终点时也包含终点。用 `ExcludeStart`、`ExcludeEnd` 分别排除对应端点。倒序遍历时让终点早于起点，使用负步长。
- `Filter` 接收候选时刻，返回 `true` 才输出。如果工作日规则只看日期，可以把同一个函数传给 `Filter` 和 `WorkCalendar.IsWorkday`。`Limit` 限制通过过滤后输出的条数，0 表示只受终点约束。即使全部被过滤，也会在到达范围边界时停止。
- `Dates()` 按需计算。示例为了返回完整列表才收集结果。只需要首个匹配项时，在循环内处理后直接 `break`，后续日期不会再计算。
- 步长至少有一项非零，各非零项须同号。端点缺失、年份超出 1 到 9999、步长无效、方向相反、`Limit` 为负或下一步无法沿指定方向推进时，迭代器返回一次零值和错误并停止。每次迭代都应先检查错误。

### JSON 往返

`UnmarshalJSON` 接受 RFC 3339 时间，`MarshalJSON` 统一输出 UTC 和六位小数。例如 `"2025-02-01T01:02:03.123456789+08:00"` 会输出为 `"2025-01-31T17:02:03.123456Z"`。零值与 JSON `null` 对应。输入格式有误时保留原值并返回错误。

### Carbon 公开声明

~~~text
func CreateSafe(year int, month time.Month, day int, hour int, minute int, second int, microsecond int, loc *time.Location) (Time, error)
func New(t time.Time) Time
func Parse(value string) (Time, error)
func ParseInLocation(layout string, value string, loc *time.Location) (Time, error)

type Clock struct
    field Clock.Location *time.Location
    field Clock.NowFunc func() time.Time
    func (Clock).IsToday(t Time) bool
    func (Clock).Now() Time
    func (Clock).Today() Time
    func (Clock).Tomorrow() Time
    func (Clock).Yesterday() Time

type Interval struct
    field Interval.Days int
    field Interval.Months int
    field Interval.Years int
    func (Interval).AddTo(t Time) (Time, error)

type Period struct
    field Period.Cumulative bool
    field Period.End Time
    field Period.ExcludeEnd bool
    field Period.ExcludeStart bool
    field Period.Filter func(Time) bool
    field Period.Limit int
    field Period.Start Time
    field Period.Step Interval
    func (Period).Dates() iter.Seq2[Time, error]

type Time struct
    field Time.Time time.Time embedded
    func (*Time).UnmarshalJSON(data []byte) error
    func (Time).AddDays(n int) Time
    func (Time).AddMonths(n int) Time
    func (Time).AddMonthsNoOverflow(n int) Time
    func (Time).AddWeeks(n int) Time
    func (Time).AddYears(n int) Time
    func (Time).AddYearsNoOverflow(n int) Time
    func (Time).CalendarDaysUntil(end Time) (int, error)
    func (Time).DayBounds() (start Time, end Time)
    func (Time).FullMonthsUntil(end Time) (int, error)
    func (Time).InRange(start Time, end Time) bool
    func (Time).IsLeapYear() bool
    func (Time).IsSameDay(other Time) bool
    func (Time).IsWeekend() bool
    func (Time).MarshalJSON() ([]byte, error)
    func (Time).MonthBounds() (start Time, end Time)
    func (Time).QuarterBounds() (start Time, end Time)
    func (Time).ToDateString() string
    func (Time).ToDateTimeString() string
    func (Time).WeekBounds(first time.Weekday) (start Time, end Time, err error)
    func (Time).YearBounds() (start Time, end Time)

type WorkCalendar struct
    field WorkCalendar.IsWorkday func(Time) bool
    field WorkCalendar.MaxDays int
    func (WorkCalendar).Add(start Time, n int) (Time, error)
    func (WorkCalendar).Count(start Time, end Time) (int, error)
~~~

## carbon/carbonsql

`github.com/hyperf/hf/carbon/carbonsql` · [源码](https://github.com/hyperf/hf/tree/main/carbon/carbonsql)

### 读写可空的支付时间

订单未支付时，`paid_at` 存 SQL `NULL`，支付后存精确到微秒的 UTC 时间。按需导入 `carbon/carbonsql`，用 `NullTime` 表示这两种状态。下面的函数把支付系统传来的时间指针转成 SQL 参数。

~~~go
import (
	"time"

	"github.com/hyperf/hf/carbon"
	"github.com/hyperf/hf/carbon/carbonsql"
)

func paidAt(t *time.Time) carbonsql.NullTime {
	if t == nil {
		return carbonsql.NullTime{}
	}
	return carbonsql.NullTime{Time: carbon.New(*t), Valid: true}
}
~~~

写入时，`database/sql` 调用 `Value()` 取值。`paidAt(nil)` 绑定 `NULL`。只要 `Valid` 为 `false`，`Value()` 就返回 `nil`，忽略 `Time` 字段。若 `t` 为 `2025-02-01T01:02:03.123456789+08:00`，`paidAt(&t).Value()` 返回的 `time.Time` 为 `2025-01-31T17:02:03.123456Z`。

只查询 `paid_at` 时，声明 `var paid carbonsql.NullTime`，调用 `row.Scan(&paid)`。先检查错误，再看 `paid.Valid`。读到 `NULL` 时，`Scan(nil)` 清空两个字段。读到有效时间时，`paid.Valid` 为 `true`，`paid.Time` 是截断到微秒的 UTC 时间。

`Scan` 接受 `time.Time`、`string` 和 `[]byte`。文本须为带偏移量或 `Z` 的严格 RFC 3339 时间，或按 UTC 解释的 `YYYY-MM-DD HH:MM:SS`。两种格式的秒后都可加小数点和 1 到 9 位数字。空串、`[]byte(nil)` 和其他不符合要求的输入都会报错。`Scan` 失败会保留原值。

读写非空值时，`Value` 和 `Scan` 都会转成 UTC 并截断到微秒。遇到 Go 零时刻、截断后变成零时刻或 UTC 年份超出 1 到 9999 时，两者都返回错误。已有代码可继续用标准库的 `sql.NullTime`。如果 `t` 是 `carbon.Time`，也可以继续显式绑定 `t.Time`，此时 Go 零值仍作为时间参数传给驱动。

手写 [ORM 字段映射](../../data/orm.md#模型事件与字段转换)时，`Values` 在对应列传入 `order.PaidAt`，`Dest` 传入 `&order.PaidAt`。`Dirty` 比较绑定后的时刻。同一时刻换个时区表示，或仅改动微秒以下的部分，都不会标记该列。支付时间从 `NULL` 变为有效时刻时，`Dirty` 会列出 `paid_at`。

| 数据库 | 列类型和驱动设置 |
| --- | --- |
| MySQL | 用 `DATETIME(6)` 存 UTC 时间。在[连接串](../../data/database.md#准备商品应用)中设置 `parseTime=true&loc=UTC`，并确认会话时区为 UTC。关闭 `parseTime` 时，驱动返回的无时区字节按 UTC 解析。 |
| PostgreSQL | 用 `timestamptz(6)` 保存时刻。会话时区会影响显示结果。 |
| SQLite | 将列声明为 `datetime`，使用能把该列读成 `time.Time` 的驱动，如 `go-sqlite3`。 |

建表时允许 `paid_at` 为 `NULL`。实际可存的年份和精度还受列类型和驱动限制。

~~~text
field NullTime.Time carbon.Time
field NullTime.Valid bool
func (*NullTime).Scan(src any) error
func (NullTime).Value() (database/sql/driver.Value, error)
type NullTime struct
~~~

## carbon/locale

`github.com/hyperf/hf/carbon/locale` · [源码](https://github.com/hyperf/hf/tree/main/carbon/locale)

### 按用户的语言和时区显示订单更新时间

订单列表显示“5分钟前”，详情页显示更新时的当地日期和时间。用同一个 `locale.Formatter` 生成这两段文字。每个请求分别传入语言和[时钟](#按业务地区查询当天订单)，无需修改全局设置。

~~~go
import (
	"time"

	"github.com/hyperf/hf/carbon"
	"github.com/hyperf/hf/carbon/locale"
)

func orderStatus(updated carbon.Time, lang string, clock carbon.Clock) (string, string, error) {
	f := locale.Formatter{Locale: lang, Clock: clock, JustNow: 10 * time.Second}
	relative, err := f.DiffForHumans(updated)
	if err != nil {
		return "", "", err
	}
	local, err := f.ISOFormat(updated, "LL dddd HH:mm")
	if err != nil {
		return "", "", err
	}
	return relative, local, nil
}
~~~

测试时，让 `clock.NowFunc` 固定返回 `2025-01-31T16:07:00Z`，把 `clock.Location` 设为 `time.FixedZone("UTC+8", 8*60*60)`。订单更新于 `2025-01-31T16:02:00Z`，此时当地已是 2 月 1 日。检查错误后，按下表核对两个返回值。

| `lang` | 列表 | 详情 |
| --- | --- | --- |
| `zh-CN` | `5分钟前` | `2025年2月1日 星期六 00:02` |
| `en` | `5 minutes ago` | `February 1, 2025 Saturday 00:02` |

`Locale` 不区分大小写。语言标记为 `zh` 或以 `zh-`、`zh_` 开头时使用简体中文。留空或传入其他语言标记时使用英文。语言和时区分别设置，`Clock.Location` 为 `nil` 时使用 UTC。多个协程共享同一个格式化器时，`Clock.NowFunc` 也要支持并发调用。

### 控制何时显示“刚刚”

`DiffForHumans` 读取一次时钟，按微秒精度比较两个时刻。两者相同或相差的时长严格小于 `JustNow` 时，返回“刚刚”或 `just now`。示例中，早或晚 9 秒都显示“刚刚”，恰好相差 10 秒则显示“10秒前”或“10秒后”。`JustNow` 为零时，只有相同的时刻才显示“刚刚”。负值会导致错误。

超出“刚刚”的范围后，按实际经过的时长，从秒、分钟、小时、天和周中选取最大的完整单位，舍去余数。不到 1 秒按 1 秒显示。英文区分单复数和方向，过去 1 小时 59 分钟显示为 `1 hour ago`，未来 2 小时显示为 `2 hours from now`。

一天按 24 小时，一周按 7 天，更长的间隔仍用周表示。例如 31 天前显示为 `4 weeks ago`。需要按当地日期或账月统计时，改用[日期差方法](#计算日期差和工作日)。

### 选择日期模板

`ISOFormat` 只使用 `Clock.Location` 转换时区，不读取当前时间。模板支持下表中的 PHP Carbon `isoFormat` 标记。各列沿用上例的订单时间。

| 标记 | 含义 | 中文 | 英文 |
| --- | --- | --- | --- |
| `L` | 短日期 | `2025/02/01` | `02/01/2025` |
| `LL` | 长日期 | `2025年2月1日` | `February 1, 2025` |
| `MMMM` | 月份全称 | `二月` | `February` |
| `dddd` | 星期全称 | `星期六` | `Saturday` |
| `YYYY-MM-DD` | 四位年、两位月和日 | `2025-02-01` | `2025-02-01` |
| `M/D` | 月和日不补零 | `2/1` | `2/1` |
| `HH:mm:ss` | 24 小时制的时、分、秒 | `00:02:00` | `00:02:00` |

中文和标点可直接写在模板中。要原样输出英文字母，用方括号括起来，例如 `YYYY-MM-DD[T]HH:mm:ss` 得到 `2025-02-01T00:02:00`。使用 Go 布局时，直接调用 `time.Time.Format`。

模板必须是非空的 UTF-8 字符串。遇到不支持的标记（如 `MMM`）、未加方括号的英文字面量、方括号不配对或嵌套时，`ISOFormat` 返回空字符串和错误。

如果时刻缺失，或转到指定地区后年份超出 1 到 9999，两个方法都会返回空字符串和错误。`DiffForHumans` 对时钟读数做同样的检查。订单尚未更新时，可在调用前检查 `updated.IsZero()` 并隐藏更新时间。

~~~text
field Formatter.Clock carbon.Clock
field Formatter.JustNow time.Duration
field Formatter.Locale string
func (Formatter).DiffForHumans(t carbon.Time) (string, error)
func (Formatter).ISOFormat(t carbon.Time, pattern string) (string, error)
type Formatter struct
~~~

## translation

`github.com/hyperf/hf/translation` · [源码](https://github.com/hyperf/hf/tree/main/translation)

`New` 复制按语言分组的消息表。`FromJSON` 也接受嵌套对象，把分组展开成 `order.paid` 这样的键。空键、非字符串叶子和展开后重名的路径都会导致导入失败。

`Get("zh-TW", key, vars)` 依次查找 `zh-TW`、`zh` 和配置的回退语言，全部缺失时原样返回 `key`。消息中的 `:name` 从 `vars["name"]` 取值，未提供的占位符保留。`Choice` 自动填入 `:count`，优先匹配用竖线分隔的数值或区间。例如 `{0} 暂无订单|[1,*] 共 :count 笔` 在数量为 3 时返回“共 3 笔”。没有命中显式条件时按实际找到的词典选词，中、日、韩文用第一项，其他语言在数量不为 1 且有第二项时用第二项。

~~~text
func FromJSON(fallback string, data []byte) (*Catalog, error)
func New(fallback string, lines map[string]map[string]string) *Catalog

type Catalog struct
    func (*Catalog).Choice(locale string, key string, count int, vars map[string]string) string
    func (*Catalog).Get(locale string, key string, vars map[string]string) string
~~~

## constants

`github.com/hyperf/hf/constants` · [源码](https://github.com/hyperf/hf/tree/main/constants)

用 `New` 把稳定的业务码映射成翻译键。比如 `constants.New(map[int]string{404: "item.missing"}, "unknown")` 会复制传入的映射，之后修改原表不影响查询。`Lookup(404)` 返回 `"item.missing", true`。对于未登记的 `500`，`Lookup` 返回空字符串和 `false`，`Key(500)` 则返回 `"unknown"`。按请求语言翻译键即可，不必改变对外返回的业务码。

~~~text
func New[T comparable](codes map[T]string, fallback string) *Registry[T]

type Registry[T comparable] struct
    func (*Registry[T]).Key(code T) string
    func (*Registry[T]).Lookup(code T) (string, bool)
~~~

## codec/json

`github.com/hyperf/hf/codec/json` · [源码](https://github.com/hyperf/hf/tree/main/codec/json)

包名为 `json`。用 `json.Encode(value)` 得到 JSON 字节串，编码规则与标准库 `encoding/json` 的 `Marshal` 相同。用 `json.Decode[T](data)` 读取一个完整的 JSON 值。输入含非法 UTF-8、对象中有目标结构体不认识的字段，或值后还有非空白内容时，解码会失败。失败时返回 `T` 的零值和错误。字段名匹配和重复键处理沿用标准库规则。

解码到 `any` 时，数字保留为标准库的 `json.Number`。同一文件需要两个包时，保留标准库的 `json` 名称，给 HF 包取别名 `hfjson`，见[缓存商品编号的示例](../../data/cache.md#缓存-json-时保留大整数)。要区分 `null` 和数字 `0`，用 `hfjson.Decode[*int]`，前者得到空指针，后者得到指向零值的指针。

~~~text
func Decode[T any](data []byte) (T, error)
func Encode(value any) ([]byte, error)
~~~

## snowflake

`github.com/hyperf/hf/snowflake` · [源码](https://github.com/hyperf/hf/tree/main/snowflake)

`New(dc, worker)` 采用默认起点 `EpochMS` 和系统毫秒时钟。每个运行中的生成器要分配唯一的机房与工作节点组合，两个编号各为 0～31。重启后复用同一组合，必须等到时钟超过上次发号的毫秒值。框架不分配跨进程租约。

`Next` 在同一实例内串行发号，返回十进制字符串。时钟回退会返回 `ErrBackward`，同一毫秒的序号用尽则等待后续时刻或上下文取消。`NewWithClock` 在构造和每次尝试时都读取传入的非阻塞 Unix 毫秒时钟，适合测试。

`Encode` 使用 41 位毫秒差、5 位机房号、5 位工作节点号和 12 位序号。序号 4095 只供显式编码使用。`Decode` 要传入与编码时相同的起点，才能还原正确时间。超出范围或传入非规范十进制字符串，如 `"001"`，会返回 `ErrRange`。

~~~text
const EpochMS int64 = 1560960000000

var ErrBackward error
var ErrRange error

func Decode(wire string, epoch int64) (Meta, error)
func Encode(m Meta) (string, error)
func New(dc int64, worker int64) (*Generator, error)
func NewWithClock(epoch int64, dc int64, worker int64, clock func() int64) (*Generator, error)

type Generator struct
    func (*Generator).Next(ctx context.Context) (string, error)

type Meta struct
    field Meta.DC int64 json:"dc"
    field Meta.Epoch int64 json:"epoch"
    field Meta.MS int64 json:"ms"
    field Meta.Seq int64 json:"seq"
    field Meta.Worker int64 json:"worker"
~~~

## rpn

`github.com/hyperf/hf/rpn` · [源码](https://github.com/hyperf/hf/tree/main/rpn)

`Calculate` 按空白拆分十进制后缀表达式，支持 `+`、`-`、`*`、`/` 和形如 `[0]` 的占位符。绑定表用字符串 `"0"` 作为该占位符的键。每次运算后都向零截断到 `scale` 位，结果以定长小数字符串返回。把 `[0]` 绑定为 `"-1"` 后，以两位小数计算 `[0] 3 / 3 *`，先得到 `-0.33`，最终得到 `"-0.99"`。

用 `errors.Is` 区分格式或栈错误 `ErrExpression`、缺失绑定 `ErrBinding`、除零 `ErrDivision` 和超限 `ErrLimit`。`scale` 范围是 0～64，表达式最多 16,384 字节、1,024 项，每个数值最多 256 字节，运算后分子的位长最多 4,096 位。

~~~text
var ErrBinding error
var ErrDivision error
var ErrExpression error
var ErrLimit error

func Calculate(expr string, bindings map[string]string, scale int) (string, error)
~~~
