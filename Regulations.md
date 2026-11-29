# 电商数据库项目设计规范

## 分工总结

- **A 负责 MySQL。** 实现库存、购物车、订单、支付和售后，绘制 ERD，装载并校验 MySQL 测试数据，交付 Q3、Q7–Q11、Q13。
- **B 负责 MongoDB。** 实现商品属性和行为事件的存储，装载 MongoDB 测试数据，交付 Q1、Q4–Q6，并为 Q2 提供 MongoDB 查询。统一生成全组使用的完整测试数据文件，由 A、B、C 分别导入自己负责的数据库，文件和格式见第 9 节。汇总最终报告和独立修订日志，整理根目录 `README.md`。
- **C 负责 Redis 和 Neo4j。** 实现会话、最近浏览缓存和共购图，交付 Q2 的查询入口和 Q12。使用同批测试数据初始化 Redis 会话并同步 Neo4j。维护统一查询入口，协调跨库联调并从空库复跑。

三人各自编写负责的报告正文，整理查询结果、性能记录、修订条目和运行说明。跨库功能通过第 6 节的接口联调。

本规范定义四库的模型、业务约束、交接接口和查询口径。第 8 节对照 Part 1 的十项要求，第 9 节规定全量数据装载、13 道查询的性能验收和最终提交。

## 1. 全组共用约定

- **共享 ID。** 业务新增记录时，由 MySQL 为独立主键自动生成 ID，其他数据库引用同一实体时复用该 ID。测试数据由 B 的统一生成脚本分配固定 ID，导入 MySQL 时显式保留，四库使用同一批 ID。ID 为不超过 `2^53 - 1` 的正整数。MySQL 用 `BIGINT`，MongoDB 用 BSON `Int64`，Neo4j 用 `INTEGER`。Redis 和跨模块 JSON 用无前导零的十进制字符串，如 `"105"`。
- **时间。** 统一用 UTC，跨库精度为毫秒。接口使用固定格式的 RFC 3339 时间戳，保留三位小数并以 `Z` 结尾，如 `2026-01-15T14:30:00.000Z`。全组共用同一个统计截止时间 `as_of`，时间窗包含起点和终点。按本地日期或时段统计时用 `America/Chicago`。
- **类目和设备名称。** 商品类目至少包含 `fashion`、`headphones`、`home_decor`。新增类目时，先在 MySQL 的 `categories` 表登记小写名称，其他库沿用同一拼写。设备类型用 `tablet`、`laptop`、`phone`、`desktop`。
- **接口调用。** 应用层统一使用 Python，通过 Python 函数调用各库模块。各模块使用对应驱动执行 SQL、MongoDB 查询、Redis 命令或 Cypher。数据生成器使用 Python。代码注释和 README 使用英文。
- **金额和空值。** MySQL 用整数美分存金额。程序直接查库时，可以拿这个整数计算。例如，118 美元存为 `11800`。如果用 JSON 文件或接口交换数据，金额加引号，写成 `{"subtotal_cents": "11800"}`。收到后先转回整数再计算。JSON 中的可空字段没有值时写 `null`。

## 2. MySQL｜A 负责交易与库存

在 `mysql/schema.sql` 定义下列 13 张表、约束和索引。数据库名建议用 `shop`。除标为可空的字段和生成列 `active_user_id` 外，字段均为 `NOT NULL`。

独立主键使用 `AUTO_INCREMENT`。`cart_items` 保留复合主键，`return_refunds` 和 `return_exchanges` 沿用 `returns.return_id`，不设置自增。测试数据导入时显式指定 ID；业务插入时省略 ID，再用 `cursor.lastrowid` 取得新值。

### 用户与商品

| 表 | 字段与约束 | 功能 |
|---|---|---|
| `users` | `user_id BIGINT PK AUTO_INCREMENT`，`name VARCHAR(100)`，`email VARCHAR(254) UQ`，`created_at DATETIME(6)` | 保存用户信息，供购物车归属和 Q13 使用。 |
| `categories` | `category_id BIGINT PK AUTO_INCREMENT`，`name VARCHAR(64) NOT NULL UQ` | 登记第 1 节约定的商品类目。 |
| `products` | `product_id BIGINT PK AUTO_INCREMENT`，`category_id BIGINT FK → categories`，`name VARCHAR(160)`，`return_window_days SMALLINT`，`restocking_fee_cents BIGINT` | 款式身份、归类、名称和退货政策。本项目建档后保持商品所属类目不变。退货期限从送达起算，补货费为同一退货明细收取的固定费用。 |
| `product_variants` | `variant_id BIGINT PK AUTO_INCREMENT`，`product_id BIGINT FK → products`，`sku VARCHAR(64) UQ`，`unit_price_cents BIGINT`，`stock_qty INT` | 记录每个 SKU 的当前价格和库存。库存允许为零。已有交易的变体保持原 SKU 和商品归属。 |

### 购物车与配送

| 表 | 字段与约束 | 功能 |
|---|---|---|
| `carts` | `cart_id BIGINT PK AUTO_INCREMENT`，`user_id BIGINT FK → users`，`status ENUM`，`created_at DATETIME(6)`，`updated_at DATETIME(6)`，`last_device ENUM` 可空，`item_count BIGINT DEFAULT 0`，`version BIGINT DEFAULT 1`，`active_user_id BIGINT` 生成列且 UQ | `active_user_id` 在车为 `ACTIVE` 时等于 `user_id`，其他状态为 NULL。唯一约束保证每位用户最多一辆活跃车。 |
| `cart_items` | `cart_id BIGINT FK → carts`，`variant_id BIGINT FK → product_variants`，`quantity INT`，复合 PK `(cart_id, variant_id)` | 记录每个 SKU 的正整数数量。将数量改为零时删除该行。 |
| `shipping_options` | `shipping_option_id BIGINT PK AUTO_INCREMENT`，`name VARCHAR(64)`，`fee_cents BIGINT`，`dispatch_days SMALLINT`，`transit_days SMALLINT`，`is_enabled BOOLEAN` | `name` 是结账时显示的配送名称，例如标准配送、加急配送或隔夜配送。结账只展示启用的选项。下单后 `dispatch_days` 日预计发货，发货后 `transit_days` 日预计送达。 |

`carts.status` 取 `ACTIVE`、`CONVERTED` 或 `ABANDONED`。`last_device` 用第 1 节的设备类型，首次使用购物车前为 NULL。

### 订单、支付与售后

| 表 | 字段与约束 | 功能 |
|---|---|---|
| `orders` | `order_id BIGINT PK AUTO_INCREMENT`，`cart_id BIGINT FK → carts UQ`，`shipping_option_id BIGINT FK → shipping_options`，`shipping_name_snapshot VARCHAR(64)`，`status ENUM`，`placed_at DATETIME(6)`，`subtotal_cents BIGINT`，`tax_cents BIGINT`，`shipping_fee_cents BIGINT`，`total_cents BIGINT`，`estimated_ship_at DATETIME(6)`，`estimated_delivery_at DATETIME(6)`，`shipped_at DATETIME(6)` 可空，`delivered_at DATETIME(6)` 可空 | 通过来源购物车关联用户。总额等于小计、税、运费之和，预计送达时间不得早于预计发货时间。 |
| `order_items` | `order_item_id BIGINT PK AUTO_INCREMENT`，`order_id BIGINT FK → orders`，`variant_id BIGINT FK → product_variants`，`quantity INT`，`product_name_snapshot VARCHAR(160)`，`unit_price_cents BIGINT`，`return_window_days SMALLINT`，`restocking_fee_cents BIGINT`，UQ `(order_id, variant_id)` | 购买数量、成交价、商品名和当时适用的退货政策。订单小计等于购买明细金额之和。 |
| `payments` | `payment_id BIGINT PK AUTO_INCREMENT`，`order_id BIGINT FK → orders UQ`，`method ENUM`，`provider_token VARCHAR(160)`，`amount_cents BIGINT`，`approved_at DATETIME(6)` | 本项目每笔确认订单约定一条已获批支付。支付方式为 `CARD/BANK_ACCOUNT`，支付金额与订单总额相同。样例使用支付方风格的模拟 token，数据库禁止保存完整卡号。 |
| `returns` | `return_id BIGINT PK AUTO_INCREMENT`，`order_item_id BIGINT FK → order_items UQ`，`quantity INT`，`resolution ENUM`，`status ENUM`，`reason VARCHAR(255)`，`requested_at DATETIME(6)`，`updated_at DATETIME(6)`，`return_shipping_method VARCHAR(24)` 可空，`return_label_ref VARCHAR(160)` 可空，`return_tracking_code VARCHAR(64)` 可空，`estimated_resolution_at DATETIME(6)` 可空 | 保存退回申请、原订单明细、退回件数、处理类型、进度和寄回信息。退货标签引用可供界面打印。 |
| `return_refunds` | `return_id BIGINT PK, FK → returns`，`refund_amount_cents BIGINT` 可空，`restocking_fee_cents BIGINT DEFAULT 0` | 保存实际扣除的补货费和扣费后的净退款额。退款完成前，净退款额留空。 |
| `return_exchanges` | `return_id BIGINT PK, FK → returns`，`exchange_variant_id BIGINT FK → product_variants NOT NULL`，`shipped_at DATETIME(6)` 可空 | 保存要换的新 SKU。替换商品寄出后记录发货时间。 |

### 约束与索引

- 在 `mysql/schema.sql` 声明表中列出的主键、外键、唯一约束和生成列。用 `CHECK` 限制件数为正、库存、金额和配送天数为非负。在 `orders` 检查总额等于小计、税费和运费之和，预计送达不得早于预计发货。
- 在同一文件建立初始索引 `carts(user_id, status)`、`carts(status, cart_id)`、`carts(created_at)`、`product_variants(product_id, variant_id)`、`product_variants(stock_qty)`。每组完全相同的索引建一次，运行查询后用 `EXPLAIN` 复核。

### ERD

将含全部字段、类型、主外键和关系基数的乌鸦脚 ERD 保存在 `mysql/erd.mmd`，把渲染图放入报告 Part 1 的关系型设计部分。

下图仅展示表间关系。每条退换申请恰好关联一种处理明细。

~~~mermaid
erDiagram
    USERS ||--o{ CARTS : owns
    CATEGORIES ||--o{ PRODUCTS : classifies
    PRODUCTS ||--|{ PRODUCT_VARIANTS : has
    CARTS ||--o{ CART_ITEMS : holds
    PRODUCT_VARIANTS ||--o{ CART_ITEMS : selected
    CARTS ||--o| ORDERS : converts
    SHIPPING_OPTIONS ||--o{ ORDERS : selected
    ORDERS ||--|{ ORDER_ITEMS : contains
    PRODUCT_VARIANTS ||--o{ ORDER_ITEMS : purchased
    ORDERS ||--|| PAYMENTS : paid
    ORDER_ITEMS ||--o| RETURNS : returned
    RETURNS ||--o| RETURN_REFUNDS : refunded
    RETURNS ||--o| RETURN_EXCHANGES : exchanged
    PRODUCT_VARIANTS ||--o{ RETURN_EXCHANGES : replacement
~~~

### 写入事务

在 `mysql/transactions/` 按业务分文件：`mysql/transactions/carts.py` 放购物车操作；`mysql/transactions/orders.py` 放结账和订单操作；`mysql/transactions/returns.py` 放退换货操作。各文件保留本模块使用的私有辅助函数，共用 `mysql.db.get_connection()`，`__init__.py` 保持为空。调用时从对应模块导入，例如 `from mysql.transactions.orders import checkout`。每个业务函数管理自己的连接与事务，跨表检查和相关写入在同一个事务内完成。

- **打开购物车。** 提供 `open_cart(user_id, device)`，由函数管理连接并提交或回滚事务。先锁定用户记录，再查找并锁定其活跃购物车。有活跃车时恢复；没有时由 MySQL 自动生成 `cart_id` 并创建空车。更新 `last_device` 和 `updated_at`，已有车的明细、件数和版本保持原值，返回购物车信息。
- **修改购物车。** 提供 `set_cart_item_quantity(user_id, cart_id, variant_id, quantity, device, expected_version)`，数量表示修改后的最终件数，0 表示删除。用 `SELECT ... FOR UPDATE` 锁住购物车，检查用户归属、活跃状态和确认版本。版本不符时结束事务，返回最新购物车供重新确认。核对 SKU 存在后，在同一事务修改明细、重算 `item_count`、更新设备和时间，实际改变明细时才递增 `version`。返回 `cart`（含明细）、`requires_confirmation` 和 `event`；未改变明细时 `event` 为 None。提交成功后，由应用按第 3 节的事件 ID 和重试规则将事件交给 B 记录。结账时才扣减库存。
- **预览结账。** 提供 `preview_checkout(user_id, cart_id, tax_cents, shipping_option_id=None)`。检查购物车归属、活跃状态和非空明细，以同一只读快照读取版本、当前 SKU 价格及启用的配送选项。返回 `cart_id`、`version`、`items`（含单价、数量、行金额和当前库存）、按明细合计的 `item_count`、`subtotal_cents`、`tax_cents`、`shipping_options`、`shipping_option`、`shipping_fee_cents`、`total_cents`、`quoted_at`、`estimated_ship_at` 和 `estimated_delivery_at`。未选配送时，选中选项、运费、总额和两个预计时间为 None；选定后按当前费用计算，预计发货时间为报价时间加配送准备天数，预计送达再加运输天数。非法输入、无效购物车或未启用的配送选项抛出 ValueError。预览不修改数据，库存不足仍可展示；结账时重新检查库存、版本和金额，并以实际下单时间重算预计日期。
- **结账。** 提供 `checkout(user_id, cart_id, confirmed_quote, payment_method, provider_token)`，`confirmed_quote` 使用已选配送的预览结果。返回 `order`（含明细和支付信息）、`cart`、`quote` 和 `requires_confirmation`。先锁车并核对归属，已有订单时直接返回原订单及原支付；新单检查活跃状态和确认版本，版本变化时返回最新购物车（即使已删空）供重新确认。购物车为空时不能创建订单。按 `variant_id` 升序逐行锁定 SKU，读取当前单价和库存，并共享锁定商品名称、退货政策及启用配送选项。以服务端数量、单价、运费及确认报价中的税费重算费用，核对各行数量和单价、四项费用及选中配送属性；变化时结束事务并返回新报价，配送停用时新报价为未选配送状态。用 `stock_qty >= quantity` 条件扣库并执行本地模拟支付。支付方式为 CARD 或 BANK_ACCOUNT，模拟 token 以 `tok_` 开头且最长 160 字符，`tok_declined` 用于演示失败。库存不足或模拟支付失败抛出 ValueError 并回滚。成功时用自增 ID 写入订单、明细和获批支付，保存商品名、成交价、退货政策和配送信息快照，核对小计与支付金额，再将购物车标为 CONVERTED、更新件数和版本后一起提交。实际预计日期按本次下单时间重算；确认时不比较预览的绝对日期。
- **更新订单状态。** 提供 `update_order_status(order_id, target_status)`，供后台或演示脚本调用，返回订单及其明细、支付信息。锁定订单后，只允许 `CONFIRMED → SHIPPED → DELIVERED` 或 `CONFIRMED → CANCELLED`。发货、送达时分别记录实际时间，时间不能早于前一业务步骤；重复设置当前状态直接返回，不改时间或库存。取消时按 `variant_id` 升序恢复各明细的库存，防止库存整数溢出，与状态更新一起提交；保留购物车的 CONVERTED 历史及原获批支付记录。非法状态转换或写入失败时回滚。
- **申请退换货。** 提供 `request_return(user_id, order_item_id, quantity, resolution, reason, exchange_variant_id=None)`，返回申请全部字段和 `refund`、`exchange` 两个明细字段，不适用的明细为 None。锁定订单明细并核对用户归属，每条购买明细最多一条申请。新申请要求订单为 DELIVERED，退回件数为 1 到购买件数；以订单明细的退货政策快照判断期限，从实际送达时间起算，包含截止时刻。理由去首尾空白后为 1–255 字符。REFUND 不传替换变体，写入 `returns` 和 `return_refunds`，净退款额为 NULL、实际补货费初始为 0；EXCHANGE 必须传同款商品的另一变体，写入 `returns` 和 `return_exchanges`，替换品发货时间为 NULL。申请初始状态为 REQUESTED，寄回信息暂留空，不退款、不预留或变更库存。相同参数重试返回原申请的当前进度，不再检查是否超期；同一购买明细的不同申请报错。主表与匹配明细一起提交，失败回滚。
- **更新退换进度。** 提供 `update_return_status(return_id, target_status, *, return_shipping_method=None, return_label_ref=None, return_tracking_code=None, estimated_resolution_at=None)`，供后台或演示脚本调用，返回申请及对应处理明细。锁定申请后允许 `REQUESTED → IN_TRANSIT → RECEIVED`，只允许从 REQUESTED 转为 REJECTED。从 REQUESTED 转入 IN_TRANSIT 时，保存的信息中必须有寄回方式和运单号；标签引用和预计处理时间可选。在非终态保持当前状态时，也可补充或修改寄回信息。可选参数 None 表示保留原值；字符串去首尾空白，长度遵守表定义。预计处理时间使用 Python datetime，无时区时按 UTC，有时区时转 UTC，保存为毫秒精度且不早于申请时间。实际变更时更新 `updated_at`，不能早于已有申请和更新时间；相同状态与信息重试不写库。COMPLETED 和 REJECTED 不再接受变更，但相同状态与信息可重复读取。本函数不退款、不改库存，进入 COMPLETED 必须调用完成函数；失败回滚。
- **完成退换货。** 提供 `complete_return(return_id, *, restock_returned)`，供后台或演示脚本调用，返回申请及对应处理明细。`restock_returned` 必须为 bool，由调用方根据质检结果决定：True 将本次退回件数全部加回原 SKU 库存，False 不加入可售库存。锁定申请后，已为 COMPLETED 的直接返回原结果，重试传入的入库参数不再生效；其他状态仅允许 RECEIVED 继续处理。普通读取不可变的订单明细，核对退回数量，再按 `variant_id` 升序锁定需要处理的 SKU。退款为本地模拟：商品金额为退回件数乘成交单价，补货费按订单明细中的固定政策快照收取一次，上限为商品金额，净退款额为商品金额减补货费；保存两项金额，不修改原获批支付记录。换货重新确认是同款另一 SKU，用库存不低于退回件数的条件扣减替换品库存，并记录本次实际发货时间；本项目换货不处理差价。入库时防止库存整数溢出。完成时间用 UTC 毫秒精度且不早于申请和已有更新时间。处理明细、库存变化、COMPLETED 和 `updated_at` 一起提交；库存不足或任何写入失败均回滚。

### A 的交付清单

**给 B、C 的只读接口。** 在 `mysql/interfaces.py` 提供以下 Python 函数。使用 PyMySQL 执行 SQL，SQL 直接写在函数中。调用方通过 `mysql.db.get_connection()` 创建连接并传给接口。接口只管理游标，连接和事务由调用方管理。

- `product_catalog`（B、C 共用）。返回全部商品，每款一行，字段为 `product_id`、`name`、`category_name`。名称分别取自 `products.name` 和 `categories.name`。B 用它同步 MongoDB 商品目录，C 用它构建 Neo4j 商品和类目节点。
- `product_variants_by_ids(product_ids)`（给 B）。输入一批商品 ID，每个匹配变体返回一行，字段为 `product_id`、`variant_id`、`sku`、`unit_price_cents`、`stock_qty`。空输入返回空数组。B 在 Q4 用 `variant_id` 匹配规格和库存。
- `purchased_order_products`（给 C）。返回已支付且未取消的订单商品，字段为 `order_id`、`product_id`、`quantity`。同一订单内同款商品的不同 SKU 按数量合计为一行。C 用它构建 Neo4j 的 `CONTAINS` 边，与商品目录使用同一次 MySQL 读取快照。
- `active_cart_by_user_id(user_id)`（给 C）。输入已验证会话的 `user_id`，返回对应 `ACTIVE` 购物车的 `cart_id`，没有活跃车时返回 `null`。C 用它从不同设备的会话找到同一辆购物车。

**给助教运行的 MySQL 查询。** 在 `queries/` 放 Q3、Q7、Q8、Q9、Q10、Q11、Q13 的 Python 文件，如 `q03.py`，SQL 直接写在 Python 函数中，用 PyMySQL 执行。每题提供 `qXX(connection, ...)`，由调用方管理连接和事务，函数返回结果列表。业务参数通过函数签名和必要的文档字符串说明，口径见第 7 节。在项目根目录按模块运行，如 `python -m queries.q03`；入口通过 `mysql.db.get_connection()` 读取 `.env` 配置并连接 MySQL、输出结果，异常时打印错误并以非零状态退出；也可由 C 导入查询函数接入统一入口。

## 3. MongoDB｜B 负责商品属性与事件

在 `mongo/schema.py` 使用 PyMongo 创建 `catalog` 和 `events`，配置字段验证和索引。数据库名建议用 `shop_catalog`。

### 商品目录 `catalog`

每款商品存一份文档，用 `product_id` 对应 MySQL 商品。

| 字段 | 类型与用途 |
|---|---|
| `_id` | ObjectId，MongoDB 内部键。 |
| `product_id` | Int64，唯一。与 MySQL 同一个商品。 |
| `name`、`category_name` | String，从 MySQL 同步。两者分别是商品名称和类目名称。 |
| `attributes` | Object，存同一款商品的各变体共用的属性，按类目验证字段。服装 `material` String。耳机 `battery_minutes` Int32、`connectivity` String 数组、`weight_g` Int32。家居装饰 `ceramic_type` String、`care_instructions` String、`weight_g` Int32。 |
| `variants` | Array，每项含 `variant_id`（Int64）和 `attributes`（Object）。规格随类目变化。服装用 `color` 和 `size_code`（String）。花瓶按尺寸区分变体时，可用 `width_mm`、`height_mm` 和 `depth_mm`（Int32，单位毫米，正整数）。耳机有需要时也可用 `color`。 |

没有区别规格的商品也有一个可售变体，规格填 `{}`。服装用小写颜色名和大写尺码。Q4 的蓝色包含 `blue` 和 `aqua-blue`，大码用 `L`。同款花瓶各变体的尺寸相同时，尺寸放在商品级 `attributes`。尺寸随变体变化时，放在各变体的 `attributes`。

### 行为事件 `events`

每次行为存一条事件，用于查浏览历史、搜索词频、点击和停留时长。

| 字段 | 类型与用途 |
|---|---|
| `_id` | ObjectId，事件唯一键。 |
| `user_id`、`event_type`、`occurred_at`、`device` | Int64、String、Date、String，必填。设备值与 SQL 保持一致。时间是行为实际发生时点。 |
| `product_id` | Int64，商品页浏览和点击时必填。 |
| `search_term` | String，搜索时必填。统一去首尾空白和转小写后再按词统计。 |
| `duration_ms` | Int32，可空，浏览页离开时可按原事件 ID 补写，最小值为 0。 |
| `cart_id`、`variant_id`、`cart_action` | Int64、Int64、String，购物车行为时必填。动作取 `ADD/SET_QUANTITY/REMOVE`。 |

### 约束与索引

- 在 `mongo/schema.py` 按上表检查 BSON 类型、必填字段与值域。`catalog.product_id` 建唯一索引，`(category_name, product_id)` 建目录索引。
- `events.event_type` 取 `VIEW`、`SEARCH`、`CLICK` 或 `CART_ACTION`。按事件类型验证必填字段。为 `events` 建 `(user_id, event_type, occurred_at)` 索引支持 Q2、Q6，建 `(event_type, product_id)` 索引支持 Q5。

### 数据写入与同步

在 `mongo/write.py` 放 B 维护的商品同步和事件写入代码。

- **同步商品。** 调用 A 的 `product_catalog`，按 `product_id` 同步 `name` 和 `category_name`。新商品建文档时同时写入属性和变体规格。已有商品的属性和规格由 B 的写入流程单独维护。
- **写入变体规格。** 用 A 的 `product_variants_by_ids(product_ids)` 核对每款商品在两库的变体 ID 集合一致。新增 SKU 后同步补齐对应规格。保存前检查同款商品内的变体 ID 和规格组合各自唯一。已经用于交易的变体沿用原规格。
- **记录行为。** 打开商品页写 `VIEW`，点击商品链接写 `CLICK`，提交搜索写 `SEARCH`。上报前生成 `_id`，重试复用同一个 ID。写入端按 `_id` 保留一条事件。离开商品页时按原 `VIEW` 的 ID 补写 `duration_ms`。MySQL 成功更新购物车后再写 `CART_ACTION`。新 `VIEW` 写入成功后，由应用调用 C 的 `invalidate_recent_views(user_id)`。

### B 的交付清单

**给 C 的只读接口。** 在 `mongo/interfaces.py` 提供 `recent_views(user_id, as_of)`，供 C 在 Q2 缓存未命中时调用。输入用户 ID 和统计截止时间，按第 7 节口径返回有序数组，每项含 `product_id`（Int64）、`name`（String）、`last_viewed_at`（Date）。没有记录时返回空数组。

**给助教运行的查询。** 在 `queries/` 放 `q01.py`、`q04.py`、`q05.py`、`q06.py`，在文件开头按第 7 节标明参数，由 C 接入统一运行入口。

- Q1、Q5、Q6 直接查 MongoDB，返回结果按第 7 节。
- Q4 的入口放在 `queries/q04.py`。先按第 7 节筛选候选变体，每行含 `product_id`、`variant_id` 和 `name`，再按候选商品 ID 批量调用 A 的 `product_variants_by_ids(product_ids)`。匹配同一商品的同一变体，再按第 7 节的库存条件和去重规则返回结果。

**报告。** 在 Part 1 比较 MongoDB 文档和 MySQL JSON 列的类目属性建模方式，说明选择 MongoDB 的理由、变体如何对应 MySQL 库存，以及事件如何采集和查询。选型表和报告的交付分工见第 8、9 节。

## 4. Redis｜C 负责会话和最近浏览缓存

在 `redis/keys.md` 记录以下键的结构、字段类型和过期时间。在 `redis/interfaces.py` 实现会话与缓存操作。购物车和最后使用设备保存在 MySQL，会话过期后可重新登录并恢复活跃购物车。

### 键和值

| 键 | 值和生命周期 | 功能 |
|---|---|---|
| `session:{session_id}` | JSON 字符串，`user_id`（十进制字符串）、`device`（第 1 节约定的设备类型）、`issued_at` 和 `last_seen_at`（UTC 字符串）。30 分钟空闲 TTL。 | 每个设备登录时建立独立会话。 |
| `recent_views:{user_id}` | JSON 字符串，含 `as_of`（UTC 时间字符串）和 `items`（最多五项的数组）。每项含 `product_id`（十进制字符串）、`name`（商品名称字符串）和 `last_viewed_at`（UTC 时间字符串）。5 分钟 TTL。 | 缓存用户在指定统计时点的最近浏览结果。查询无结果时缓存空数组。 |

### 调用的接口

- **A 的 `active_cart_by_user_id(user_id)`。** 从有效会话取 `user_id` 后调用，让同一用户的不同设备找到同一辆 MySQL 活跃车。调用结果见第 2 节。
- **B 的 `recent_views(user_id, as_of)`。** Q2 在 Redis 无匹配缓存时调用。B 的返回格式见第 3 节。C 按第 1 节转换商品 ID 和时间后写入 Redis。

### 提供的接口

会话与缓存操作函数放在 `redis/interfaces.py`，Q2 查询入口放在 `queries/q02.py`。

- `create_session(user_id, device)`。应用确认登录成功后调用，写入会话并返回随机生成的 `session_id`。
- `read_session(session_id)`。应用用请求中的会话 ID 调用。在一次原子操作中检查会话键、更新 `last_seen_at` 并按上表续期。成功时返回会话数据，键不存在时返回 `null`。
- `end_session(session_id)`。退出登录时删除当前设备的会话。
- `invalidate_recent_views(user_id)`。供 B 的事件写入流程在新 `VIEW` 保存成功后调用，用 `DEL` 清除该用户的缓存。重载数据集时清理最近浏览缓存。
- `q02(sarah_user_id, as_of)`。入口脚本放在 `queries/q02.py`，供统一运行入口调用。先用 `GET` 查缓存，命中且 `as_of` 相同就返回数组。否则调用 B 的 `recent_views`，再用 `SET ... EX 300` 回填并返回结果。空数组也是有效缓存结果。

## 5. Neo4j｜C 负责共购图

在 `neo4j/schema.cypher` 为 `Order.order_id`、`Product.product_id` 和 `Category.name` 创建唯一约束。

### 节点与关系

| 节点或关系 | 属性与唯一性 |
|---|---|
| `(:Order)` | `order_id` Integer，唯一。以 MySQL 已确认、发货或送达的已支付订单构图。 |
| `(:Product)` | `product_id` Integer，唯一，`name` String。按款式建节点。 |
| `(:Category)` | `name` String，唯一，取 MySQL 中的类目名称。 |
| `(:Order)-[:CONTAINS]->(:Product)` | `quantity` Integer。在同一订单中把同款多个 SKU 的购买数量相加，按订单与商品保留一条边。 |
| `(:Product)-[:IN_CATEGORY]->(:Category)` | 每款商品一条主类目关系。 |

### 调用的接口

在 `neo4j/interfaces.py` 放同步代码，从同一次 MySQL 读取快照调用 A 的两个只读接口。

- `product_catalog` 用于建立商品、类目节点及 `IN_CATEGORY` 关系。
- `purchased_order_products` 用于建立订单节点及 `CONTAINS` 关系。返回字段见第 2 节。

### 提供的接口

- `sync_purchase_graph()` 放在 `neo4j/interfaces.py`，供初始化和定期刷新调用。按业务键用 `MERGE` 创建或更新节点和关系，按快照写入主类目和购买数量。全量数据读取并写入成功后，再清理不在有效快照内的订单和失效的关系。同一快照可重复同步，成功后记录同步时间。
- Q12 的 Cypher 放在 `queries/q12.cypher`，供统一运行入口调用。读取完整同步后的图快照，查询口径见第 7 节 Q12。

## 6. 跨库接口和同步

接口的输入和返回字段见第 2 至 5 节。由应用入口组装跨库调用，共享 ID 按第 1 节转换。

### 数据写入与同步

| 数据 | 来源 | 目标 | 写入或同步时机 | 负责人 |
|---|---|---|---|---|
| 用户和交易数据 | 应用的用户、购物车、结账和售后操作 | MySQL | 业务操作成功时提交。结账在同一事务读取并扣减当前库存。 | A |
| 商品目录 | MySQL 的商品 ID、名称和类目 | MongoDB 的 `catalog` | 初次装载后同步，之后计划每 5 分钟刷新一次。已有商品按 ID 更新名称和类目，规格由 B 的写入流程维护。 | A 提供目录数据，B 执行同步。 |
| 商品属性和规格 | 应用的商品维护流程 | MongoDB 的 `catalog` | 新建商品文档或修改属性、规格时写入。写入变体规格前核对 MySQL 的变体归属。 | B |
| 行为事件 | 应用的浏览、搜索、点击和购物车操作 | MongoDB 的 `events` | 浏览、搜索和点击发生时写入。购物车事件等 MySQL 更新成功提交后再写。 | B |
| 各设备的登录会话 | 应用的登录验证结果 | Redis | 登录成功时创建，有效操作时续期，退出时删除。空闲 30 分钟后过期。 | C |
| Q2 最近浏览结果 | MongoDB 的浏览记录与商品目录 | Redis | Q2 无匹配缓存时回填，有效期 5 分钟。新浏览事件写入成功后清除该用户的缓存，重载数据集时清理最近浏览缓存。 | B 提供查询和新浏览事件，C 负责回填和清除。 |
| 共购图 | 同一次 MySQL 读取快照中的商品目录及已支付、未取消订单的商品明细 | Neo4j | 初次装载后同步，之后计划每 5 分钟刷新一次。全量写入成功后再清理已失效的订单和关系。 | A 提供快照数据，C 执行同步。 |

图中的跨库箭头表示应用层读取来源、再写入目标。虚线表示缓存删除的触发关系。

~~~mermaid
flowchart LR
    APP[应用] -->|A 提交用户和交易数据| SQL[MySQL]
    APP -->|B 写入商品规格和行为事件| DOC[MongoDB]
    APP -->|C 管理登录会话| KV[Redis]
    SQL -->|B 同步目录名称和类目| DOC
    DOC -->|C 回填 Q2 最近浏览结果| KV
    DOC -.->|新浏览触发 C 清除缓存| KV
    SQL -->|C 同步商品和有效订单| GRAPH[Neo4j]
~~~

### 查询时跨库读取

- **跨设备购物车。** 打开购物车时，C 从 Redis 会话取已验证的用户 ID 和设备，再读 MySQL 活跃购物车。应用调用第 2 节 A 的购物车写入逻辑记录访问设备。
- **Q4 查规格和库存。** B 先读 MongoDB 候选规格，再批量读 MySQL 当前库存。合并方式见第 3 节。

### 同步失败与延迟

目录或共购图同步失败时，B 或 C 保留上次成功同步时间并重跑。共购图刷新时暂停 Q12，直到全部同步成功再开放查询。缓存删除失败或遇到并发回填时，旧结果最多保留一个缓存周期，到期后从 MongoDB 重建。

目录和共购图按上表的间隔刷新。报告记录实际同步完成时间和耗时，并标明 Q12 使用的图快照。跨库查询从发出请求到取得完整结果计时，包含各库读取和应用合并，性能记录见第 9 节。

## 7. 13 道查询的交付口径

13 道作业查询的脚本统一放在 `queries/`，按 `q01` 至 `q13` 命名，扩展名对应所用语言。跨库查询的入口也放在此处，调用各数据库目录提供的接口。各题负责人按下表分配。

涉及 Sarah 的查询均指向同一批数据中的指定用户。Q8 通过 `users.name = 'Sarah'` 查找；需要用户 ID 的其他查询使用该用户的 `sarah_user_id`。含 `as_of` 的查询把它作为统计截止时间。近 30 天按 UTC 从 `as_of` 往前推 30 天，近六个日历月按 UTC 往前推六个月。目标月无对应日时取月末，时间窗两端都计入。复跑用同一批数据库快照和同一个 `as_of`，订单、购物车、退换状态和共购图读取该快照中的值。

| 查询 | 负责人 | 数据库 | 参数 | 返回结果 | 统计口径 |
|---|---|---|---|---|---|
| Q1 服装规格 | B | MongoDB | 无 | 每款商品一行。返回 `product_id`、`name`、`material` 和 `variants`。变体列表含 `variant_id`、`color`、`size_code`。 | 只查 `fashion`，返回商品的全部变体，包含缺货变体。 |
| Q2 最近浏览 | C 负责查询入口，B 提供 MongoDB 查询 | Redis、MongoDB | `sarah_user_id`、`as_of` | 最多五款商品，每款一行。返回 `product_id`、`name`、`last_viewed_at`。没有结果时返回空列表。 | 统计 Sarah 近六个日历月的 `VIEW`，每款商品取最后一次浏览时间。按时间降序、商品 ID 升序取前五款。Redis 命中时返回同一统计截止时间的结果，未命中时从 MongoDB 回填。 |
| Q3 低库存变体 | A | MySQL | 无 | 每个变体一行。返回 `product_id`、`variant_id`、`sku`、`stock_qty`。 | 查所有类目中当前库存少于 5 件的变体，包含库存为 0 的变体。 |
| Q4 指定规格且有货的服装 | B | MongoDB、MySQL | 无 | 每款符合条件的商品一行。返回 `product_id`、`name`，名称取自 MongoDB 目录。 | 在 `fashion` 中按第 3 节的颜色和尺码取值筛选蓝色或 L 码。至少有一个符合规格的同一变体在 MySQL 的库存大于 0 才返回该商品。按商品去重。 |
| Q5 商品浏览量 | B | MongoDB | 无 | 每款目录商品一行。返回 `product_id`、`name`、`view_count`。 | 每条 `VIEW` 计一次，零次浏览的商品返回 0。按次数降序、商品 ID 升序排列。 |
| Q6 搜索词频与时段 | B | MongoDB | `sarah_user_id`、`as_of` | 每个搜索词一行。返回 `search_term`、`total_count`、`night_count`、`morning_count`、`afternoon_count`、`evening_count`。 | 筛选 Sarah 近 30 天的 `SEARCH`，搜索词去首尾空白并转小写后分组。将事件时间转为 `America/Chicago` 后按下方时段计数。某时段无记录时计 0，总次数等于四个时段之和。 |
| Q7 活跃购物车 | A | MySQL | 无 | 每辆活跃车一行。返回 `cart_id`、`last_device`、`item_count`、`subtotal_cents`。 | 查快照中状态为 `ACTIVE` 的购物车。件数直接读取 `carts.item_count`。购物车总额取结账前商品小计，按当前 SKU 单价乘数量后求和，税费和运费在结账时确定。空车件数和小计为 0，首次使用购物车前 `last_device` 为 NULL。 |
| Q8 Sarah 的订单 | A | MySQL | 无 | 每条订单明细一行。返回 `order_id`、`order_item_id`、`product_name_snapshot`、`sku`、`quantity`、`unit_price_cents`、`payment_method`、`shipping_name_snapshot`、`order_status`。 | 通过 `users.name = 'Sarah'` 找到指定用户，查询其全部订单，包含取消订单，不加时间限制。商品名、成交单价和配送名称取下单时保存的值。 |
| Q9 Sarah 的退换货 | A | MySQL | 无 | 每条退换申请一行。返回 `return_id`、`order_item_id`、`product_name_snapshot`、`sku`、退回件数 `quantity`、`resolution`、`status`、`refund_amount_cents`、`restocking_fee_cents`。 | 查 Sarah 的全部退换记录，展示当前退款或换货状态，不增加时间或状态筛选。按 `return_id` 左连接退款明细。换货的净退款额为 NULL，补货费为 0。退款未完成时净退款额也为 NULL。 |
| Q10 平均购买间隔 | A | MySQL | 无 | 一行 `average_days_between_purchases`，单位为天。 | 只统计 Sarah 的有效购买。有效购买为已获批支付且状态未取消的订单。按获批时间排序，用 `America/Chicago` 的日历日期计算相邻购买的天数差，再取平均。同日间隔为 0，不足两笔有效购买时返回 NULL。 |
| Q11 购物车未转化率 | A | MySQL | 无（运行时自动取当前时间） | 一行，返回 `cart_count`、`unconverted_cart_count`、`unconverted_pct`。 | 分母是近 30 天创建的购物车数。分子是其中没有关联订单满足 `placed_at <= as_of` 的购物车数。取消的关联订单也算曾转化。百分比为分子除以分母再乘 100，分母为 0 时返回 NULL。 |
| Q12 耳机共购商品 | C | Neo4j | 无 | 最多三行，每款商品一行。返回 `product_id`、`name`、`order_count`。 | 在已同步的图快照中从 `headphones` 找同单商品。候选商品可为另一款耳机，商品 ID 必须与触发查询的耳机不同。每个候选商品在同一订单只计一次。按订单数降序、商品 ID 升序取前三。 |
| Q13 用户订单数与最近购买 | A | MySQL | 无（运行时自动取当前时间） | 快照中每位用户一行。返回 `user_id`、`order_count`、`days_since_last_purchase`。 | 统计全部订单，包含取消订单；`as_of` 仅用于计算距最近购买的天数。最近购买沿用 Q10 的有效购买定义，计算最近付款日到截止日的 `America/Chicago` 日历天数。无订单时订单数为 0，无有效购买时天数为 NULL。 |

Q6 的本地时段按左闭右开划分。夜间为 00:00 至 06:00，上午为 06:00 至 12:00，下午为 12:00 至 18:00，晚间为 18:00 至次日 00:00。

## 8. Part 1 要求与分工

表中的「报告」指最终报告的 Part 1，仓库路径用于提交相应代码、配置或图源。设计细节按「对应章节」查看。

| 作业要求 | 负责人 | 要交什么 | 放在哪 | 对应章节 |
|---|---|---|---|---|
| 1. 为功能选数据库 | B 汇总，A、C 各写本模块的选型理由 | 功能选型表，四列为功能、数据库类型、产品、理由。覆盖商品规格、花瓶尺寸对照、SKU 库存、最近浏览与行为、跨设备购物车和会话、费用与配送选项、支付与订单确认、预计到货、退换货路径及进度、共购。 | 报告「数据库选型」 | 第 2 至 5 节的模块设计和第 6 节数据流 |
| 2. 关系型 ERD | A | 与建表 SQL 一致的完整乌鸦脚 ERD。 | 报告「关系型设计」放渲染图。仓库放 `mysql/erd.mmd` 和 `mysql/schema.sql`。 | 第 2 节的表定义及「ERD」 |
| 3. 多样属性和变体 | B 主写，A 定义 SKU 和库存 | 比较至少两种属性建模方案，说明选型理由和按 SKU 跟踪库存的做法。 | 报告「商品属性和变体」。模型放 `mongo/schema.py` 和 `mysql/schema.sql`。 | 第 2 节「用户与商品」，第 3 节「商品目录」及报告说明 |
| 4. 跨设备会话和购物车 | C 主写，A 提供活跃购物车查询和访问记录逻辑 | 说明每台设备如何建立会话，以及换设备或重新登录后如何找到同一辆活跃购物车。 | 报告「跨设备会话和购物车」。会话流程放 `redis/`，购物车查询放 `mysql/`。 | 第 2 节「A 的交付清单」，第 4 节会话接口，第 6 节「查询时跨库读取」 |
| 5. 反规范化 | A | 说明 `carts.item_count` 对读取、写入、一致性和存储的影响，以及发现差异时怎么用明细重算。 | 报告「反规范化」。字段定义放 `mysql/schema.sql`，更新逻辑放 `mysql/`。 | 第 2 节「购物车与配送」「写入事务」，第 7 节 Q7 |
| 6. 数据流 | C | 跨库数据流图，附数据方向、同步时点、数据新鲜度、查询延迟和失败重试说明。 | 报告「跨库数据流」，渲染第 6 节已有的图。 | 第 6 节「数据写入与同步」「同步失败与延迟」 |
| 7. 挑战与支付安全 | A | 说明并发扣库存与同步失败的处理方式。参照题目指定的 PCI DSS，说明如何按第 2 节仅存支付服务方令牌、避免保存完整卡号。 | 报告「挑战与支付安全」。支付表和交易实现分别放 `mysql/schema.sql`、`mysql/`。 | 第 2 节支付表和「写入事务」，第 6 节「同步失败与延迟」 |
| 8. 内存型存储 | C | 说明会话和最近浏览为何适合用 Redis，以及失效、回填和过期如何控制缓存的新鲜度。 | 报告「内存型存储」。键定义放 `redis/keys.md`，应用逻辑放 `redis/`。 | 第 4 节「键和值」「提供的接口」，第 6 节同步规则 |
| 9. 用户行为追踪 | B | 说明行为事件的采集时机、结构和索引，明确如何记录商品页停留时长。 | 报告「用户行为追踪」。集合与索引放 `mongo/schema.py`，事件写入放 `mongo/`。 | 第 3 节「行为事件」「约束与索引」「数据写入与同步」 |
| 10. 图模型 | C | 交付可运行的 Neo4j 图模型，说明节点、关系、属性和约束。用 Q12 说明何时从少量起点沿关系查找同单商品可能比多次关系型连接更高效，同时考虑候选订单量和路径范围。 | 报告「图模型」。约束放 `neo4j/schema.cypher`，同步放 `neo4j/`，查询放 `queries/q12.cypher`。 | 第 5 节图模型和同步，第 7 节 Q12 |

## 9. 实现顺序和交付责任

各人按第 2 至 5 节和第 7 节的分工实现功能与查询，跨库功能按第 6 节的接口联调。三人从开始就记录各自的重大设计改动，日志格式见本节「最终提交」。

### 各阶段分工

| 步骤 | A | B | C | 并行条件与完成标志 |
|---|---|---|---|---|
| Step 1. 确认模型和交接格式 | 确认 MySQL 字段、约束、只读接口和数据导入格式。 | 按各模块字段约定确认统一生成脚本的输出格式。 | 确认 Redis 会话所需字段和图同步接口，记录四库版本，准备统一运行入口的结构。 | 全组确认共享 ID、文件字段、Sarah ID 和参考时间的记录方式，作为同一批全量数据的交接约定。 |
| Step 2. 并行开发并生成完整数据 | 按第 2 节实现 MySQL 表、事务、只读接口和查询，绘制 ERD，准备数据装载脚本。优先交付 B、C 需要的只读接口。 | 按第 3 节实现 MongoDB 集合、写入和同步、查询及给 C 的接口；完成统一生成脚本，按本节的文件格式交付一批全量测试数据文件。 | 按第 4、5 节实现 Redis 会话与 Q2、Neo4j 同步与 Q12，在 `queries/run_queries.py` 接入 `queries/` 中的查询。 | 三人并行实现各自的模块，并各自撰写第 8 节分配的报告正文。依赖尚未接通时按约定接口格式开发。B 根据已确认的模型生成数据，接口变更时同步更新规范。 |
| Step 3. 全量数据装载与联调 | 装载并校验 B 交付的 MySQL 全量数据，提供真实接口，核对库存、活跃购物车和有效订单的结果。 | 装载同批 MongoDB 规格和事件，同步目录，和 A 验证 Q4，和 C 验证 Q2。 | 根据同批会话清单初始化 Redis 并接通缓存，从已装载的 MySQL 同步 Neo4j，验证 Q12 和统一入口。 | 四库使用 B 生成的同一批全量数据。先装载 MySQL，再按依赖装载和同步其他库。按下文顺序联调，运行全部 13 题并核对关键结果。 |
| Step 4. 全量查询性能测量 | 测量第 7 节归 A 的查询。 | 测量第 7 节归 B 的查询，协助 C 核对 Q2 回填。 | 测量 Q2、Q12。 | 直接复用 Step 3 已装载并联调通过的同批全量数据。各题运行三次、记录中位数和可获取的执行计划，各自整理查询结果和性能记录。 |
| Step 5. 提交前核对 | 核对 MySQL 交付和运行说明。 | 统一格式并合并最终报告，汇总独立修订日志，整理根目录 `README.md`。 | 按 README 从空库装载并用统一入口复跑，整理提交的仓库。 | 三人各自提交负责的报告正文、查询结果、性能记录、修订条目和运行说明。汇总后一起核对报告、修订日志和仓库。 |

### Step 3 的联调顺序

1. **先接通 Q2 和 Q4。** A 装载该批 MySQL 全量数据后，B 同步目录、装载同批商品规格与事件。B 和 C 验证 Q2 的回填、缓存命中及新浏览后的失效。A 和 B 验证 Q4 的规格与有货库存来自同一变体。两题按第 7 节核对输出。
2. **再接通跨设备购物车和 Q12。** A 和 C 验证两个设备会话能找到同一辆活跃购物车，并在打开或修改时更新最后使用设备。C 从同一次 MySQL 快照同步商品和订单，验证 Q12 的结果。MySQL 数据就绪后，图同步和 MongoDB 装载可以并行。最后用统一入口复跑全部 13 题。

### 测试数据与性能验收

- **统一生成。** B 在 `generator/generate.py` 维护统一脚本，一次生成供联调和性能测试共用的全量数据文件。生成器只负责生成和导出数据，不连接数据库。A、B、C 各自维护并运行所负责数据库的导入或同步代码。先分配用户、商品和变体 ID，再生成引用它们的购物车、订单、支付、退换货和行为事件；所有文件复用同一批 ID 和时间线。

**B 交付的文件与格式：**

- **批次信息：`data/manifest.json`。** 一个 JSON 对象，包含 `seed`（整数）、`as_of`（第 1 节的 UTC 时间字符串）、`sarah_user_id`（十进制字符串）和 `counts`（以数据文件相对 `data/` 的路径为键、记录数为整数值的对象；CSV 不计表头）。`as_of` 在开始生成时取实际当天的 UTC 时间，不写死日期。
- **MySQL：`data/mysql/<table>.csv`。** 第 2 节的 13 张表各一个文件：`users.csv`、`categories.csv`、`shipping_options.csv`、`products.csv`、`product_variants.csv`、`carts.csv`、`cart_items.csv`、`orders.csv`、`order_items.csv`、`payments.csv`、`returns.csv`、`return_refunds.csv`、`return_exchanges.csv`。格式与 `mysql/load.py` 开头的注释一致：UTF-8、逗号分隔，逗号和换行按标准 CSV 规则加引号；表头包含 `mysql/schema.sql` 的全部普通字段，各出现一次，顺序不限，省略生成列 `carts.active_user_id`。没有记录的表也交付带表头的文件。显式填写原始 ID；金额用整数美分，数量用整数，BOOLEAN 用 `0/1`，ENUM 按表定义的拼写。时间用 UTC `YYYY-MM-DD HH:MM:SS.ffffff`，毫秒精度的末三位为 `000`，不加时区后缀。可空字段用空单元格表示 SQL NULL，不写字面量 `NULL` 或 `None`；非空字段不能留空。支付信息只用模拟 token。
- **MongoDB：`data/mongo/catalog.jsonl` 和 `data/mongo/events.jsonl`。** UTF-8，每行一个完整 JSON 对象。`catalog.jsonl` 每款商品一行，字段为第 3 节的 `product_id`、`name`、`category_name`、`attributes` 和 `variants`，内部 `_id` 由 MongoDB 创建；名称、类目和变体 ID 必须与同批 MySQL 数据一致。`events.jsonl` 每次行为一行，包含第 3 节规定的公共字段及该事件类型需要的字段；不适用的字段省略，`duration_ms` 可为 `null`。共享 ID 写成十进制字符串，时间写成第 1 节的 RFC 3339 UTC 毫秒字符串，属性对象和变体数组保留 JSON 结构，数值属性和停留时长用整数。事件 `_id` 由 B 生成并固定为 24 位十六进制字符串，同一事件重复导入时复用。
- **Redis：`data/redis/sessions.jsonl`。** UTF-8，每行一个 JSON 对象，只含 `user_id`（十进制字符串）和 `device`（第 1 节的设备名称），例如 `{"user_id":"101","device":"tablet"}`。用户必须在同批 MySQL 中存在，Sarah 至少有两种设备。文件只提供会话初始化信息，会话 ID、创建时间和有效期由 C 在导入时生成。

**各自如何导入：**

1. **A 导入 MySQL。** 先在项目根目录运行 `python -m mysql.setup` 建表，再运行 `python -m mysql.load` 读取上述 13 个 CSV。由 `mysql/load.py` 按外键依赖顺序分批插入，保留原始 ID，在一个事务中提交，失败回滚；不自动覆盖或删除已有数据。CSV 中的库存是该批数据的最终库存，导入时直接写入，不再调用结账函数重复扣库。
2. **B 导入 MongoDB。** MySQL 就绪后，B 在 `mongo/load.py` 读取两个 JSONL 文件。先按 `mongo/schema.py` 创建集合和索引，再把共享 ID 转为 BSON `Int64`、时间转为 UTC `datetime`（写入后为 BSON Date）、事件 `_id` 转为 `ObjectId`。读取商品文件时调用第 2 节的 `product_catalog` 取得名称和类目，并用 `product_variants_by_ids` 核对变体 ID 集合，按第 3 节的写入流程保存商品和事件。事件按固定 `_id` 保留一条。普通 JSON 字符串必须完成上述类型转换后再写入。
3. **C 初始化 Redis。** C 在 `redis/load.py` 读取 `sessions.jsonl`，将用户 ID 转为 Python 整数，调用第 4 节的 `create_session(user_id, device)`；会话时间和 30 分钟空闲 TTL 从创建时开始。加载同批数据时按第 4 节清理最近浏览缓存，Q2 查询时再回填缓存。此步骤不修改 MySQL 购物车。
4. **C 同步 Neo4j。** MySQL 就绪后，C 创建第 5 节约束，调用 `neo4j/interfaces.py` 的 `sync_purchase_graph()`，从同一次 MySQL 快照读取商品目录和有效订单并构图。B 不额外生成 Neo4j 数据文件。MySQL 装载完成后，MongoDB 导入、Redis 初始化和 Neo4j 同步可以并行。

- **生成后校验。** B 校验文件记录数和 ID 引用，保证购物车事件的用户与购物车归属一致、商品与 SKU 存在、MongoDB 与 MySQL 的变体 ID 集合一致。沿用第 2 节的约束：每位用户最多一辆活跃车，购物车件数等于明细数量之和，订单小计等于明细金额之和，支付金额等于订单总额，退换货引用已购买明细且数量合法。时间顺序合理。各库负责人导入后核对本库记录数和这些关联。

- **数据规模。** 按作业 Part 3 生成并装载至少 10,000 名用户、5,000 款商品、100,000 笔订单和 500,000 条用户事件。时间戳合理分布在截至生成日的过去 12 个月内，符合从购物车到下单、配送、退货的先后顺序。按第 1、3 节覆盖不同类目的商品属性和变体，并包含购物车、会话和行为记录。四类数据库都要有数据，并各用于至少一道查询。
- **Sarah 的数据。** B 在同一批数据中生成唯一一名 `name` 为 Sarah 的指定用户，其他用户不使用此名称；为她生成过去 12 个月内至少 5 笔订单（至少一笔含耳机，至少两笔属于 Q10 的有效购买）、至少 1 条符合 Q9 口径的退货记录、近 6 个月的商品浏览和近 30 天的搜索记录，并准备同一辆活跃购物车以及至少两台设备的会话和操作记录。A 和 C 联调时验证 Sarah 能用两台设备操作这辆车。时间窗按第 7 节约定。
- **性能记录。** 在全量数据上实际运行第 7 节全部 13 题。各题负责人记录结果、三次耗时的中位数和可获取的执行计划。跨库题按第 6 节的端到端口径计时。Q2 的三次测试使用同一缓存条件并注明命中或未命中。目标是每道题在 2 秒内完成。超出时定位瓶颈，提出或实施优化；实施后记录优化前后耗时和提升幅度。

### 最终提交

1. **一份 PDF 或 Word 报告。** 由 B 按 Step 5 汇总，在正文对应位置放图、查询、结果、性能记录和设计理由。写明 A、B、C 各自的贡献。引用用到的外部资料并说明学到了什么、是否认同或如何调整。题目允许使用 AI。样例数据可自由使用 AI 生成，设计和代码建议由组员独立完成。报告引用所有用过的 AI 工具并注明用途。用 AI 做头脑风暴或辅助设计决策时，显式引用相关交互并评估哪些建议被采用、修改或舍弃。
2. **一份独立修订日志。** B 汇总三人记录的改动，日志包含至少 5 项实际发生的重大设计改动。每项写明日期、涉及的设计部分、改了什么和原因。
3. **GitHub 仓库链接或 ZIP。** 包含第 2 至 5 节的四库定义、B 维护的统一数据生成脚本、第 7 节 `queries/` 中的 13 道查询和跨库应用代码。B 把各成员提供的运行说明整理到根目录 `README.md`，写明实际数据库产品及版本、测试数据生成、初始化、导入、同步和运行步骤，以及统一入口的参数示例。C 负责按文档验证可复现性。
