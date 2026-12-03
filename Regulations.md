# 电商数据库项目设计规范

本文件仅用于组内协作。正式代码和 README 不引用本文件，也不依赖本文件运行。

## 分工总结

- **A 负责 MySQL 和统一数据生成。** 设计并实现库存、购物车、订单、支付和售后的数据模型、基本事务接口与查询，绘制 ERD，装载并校验 MySQL 测试数据，交付 Q3、Q7–Q11、Q13。维护全组数据生成脚本，生成、校验并交付完整测试数据文件和同批压缩包，维护根目录 `load.py` 统一装载入口。各库装载与同步函数仍由 A、B、C 在各自模块维护，文件和格式见第 9 节。
- **B 负责 MongoDB。** 实现商品属性和行为事件的存储，装载 A 交付的 MongoDB 测试数据，交付 Q1、Q4–Q6，并为 Q2 提供 MongoDB 查询。汇总最终报告和独立修订日志，整理根目录 `README.md`。
- **C 负责 Redis 和 Neo4j。** 实现会话、最近浏览缓存和共购图，交付 Q2 的查询入口和 Q12。使用同批测试数据初始化 Redis 会话并同步 Neo4j。维护统一查询入口，协调跨库联调并按运行说明复跑。

三人各自编写负责的报告正文，整理查询结果、性能记录、修订条目和运行说明。跨库功能通过第 6 节的接口联调。

本规范的必交实现是四库模型与数据装载、数据生成脚本、13 道查询及跨库合并代码、性能测量。Part 1 按题目提交设计说明和图。第 8 节逐项对照作业要求，第 9 节规定数据、性能和最终提交。

数据库产品、字段、文件格式和统计口径是本组为完成作业采用的实现约定。

## 1. 全组共用约定

- **共享 ID。** 业务新增记录时，由 MySQL 为独立主键自动生成 ID，其他数据库引用同一实体时复用该 ID。测试数据由 A 的统一生成脚本分配固定 ID，导入 MySQL 时显式保留，四库使用同一批 ID。ID 为正的有符号 64 位整数，范围是 `1` 到 `2^63 - 1`。MySQL 用 `BIGINT`，MongoDB 用 BSON `Int64`，Neo4j 用 `INTEGER`。Redis 和跨模块 JSON 用无前导零的十进制字符串，如 `"105"`。
- **时间。** 统一用 UTC，跨库精度为毫秒。接口使用固定格式的 RFC 3339 时间戳，保留三位小数并以 `Z` 结尾，如 `2026-01-15T14:30:00.000Z`。查询需要当前时间时，在运行时自动取得 UTC 时间。时间窗包含起点和终点，时段统计也按 UTC 划分。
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
| `products` | `product_id BIGINT PK AUTO_INCREMENT`，`category_id BIGINT FK → categories`，`name VARCHAR(160)`，`return_window_days SMALLINT`，`restocking_fee_cents BIGINT` | 款式身份、归类、名称和退货政策。同一批数据中的商品类目保持一致；类目调整后同步 MongoDB 和 Neo4j。退货期限从送达起算，补货费为同一退货明细收取的固定费用。 |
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
| `payments` | `payment_id BIGINT PK AUTO_INCREMENT`，`order_id BIGINT FK → orders UQ`，`method ENUM`，`provider_token VARCHAR(160)`，`amount_cents BIGINT`，`approved_at DATETIME(6)` | 每单最多一笔支付；确认、发货、送达订单须有一笔获批支付，取消订单可以没有支付记录。支付方式为 `CARD/BANK_ACCOUNT`，支付金额与订单总额相同。样例使用支付方风格的模拟 token，数据库禁止保存完整卡号。 |
| `returns` | `return_id BIGINT PK AUTO_INCREMENT`，`order_item_id BIGINT FK → order_items UQ`，`quantity INT`，`resolution ENUM`，`status ENUM`，`reason VARCHAR(255)`，`requested_at DATETIME(6)`，`updated_at DATETIME(6)`，`return_shipping_method VARCHAR(24)` 可空，`return_label_ref VARCHAR(160)` 可空，`return_tracking_code VARCHAR(64)` 可空，`estimated_resolution_at DATETIME(6)` 可空 | 保存退回申请、原订单明细、退回件数、处理类型、进度和寄回信息。本组简化为每条购买明细最多一次申请。 |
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
    ORDERS ||--o| PAYMENTS : paid
    ORDER_ITEMS ||--o| RETURNS : returned
    RETURNS ||--o| RETURN_REFUNDS : refunded
    RETURNS ||--o| RETURN_EXCHANGES : exchanged
    PRODUCT_VARIANTS ||--o{ RETURN_EXCHANGES : replacement
~~~

### 数据一致性说明

报告说明主外键、唯一约束和 CHECK 如何保证单行与引用关系正确。购物车、结账和退换货接口在同一事务中维护相关记录，失败时回滚；生成与装载时同时校验数量、金额和关联。每条退换申请对应退款或换货中的一种处理明细。


### A 的交付清单

**给 B、C 的只读接口。** 商品目录、变体和已购商品接口放在 `mysql/interfaces.py`。使用 PyMySQL 执行 SQL，SQL 直接写在函数中。调用方通过 `mysql.db.get_connection()` 创建连接并传给接口。接口只管理游标，连接和事务由调用方管理。

- `product_catalog`（B、C 共用）。返回全部商品，每款一行，字段为 `product_id`、`name`、`category_name`。名称分别取自 `products.name` 和 `categories.name`。B 可用它核对 MongoDB 商品目录，C 用它构建 Neo4j 商品和类目节点。
- `product_variants_by_ids(product_ids)`（给 B）。输入一批商品 ID，每个匹配变体返回一行，字段为 `product_id`、`variant_id`、`sku`、`unit_price_cents`、`stock_qty`。空输入返回空数组。B 在 Q4 用 `variant_id` 匹配规格和库存。
- `get_active_cart(connection, user_id)`。读取用户的活跃购物车，返回购物车字段、商品明细 `items` 和当前商品小计 `subtotal_cents`；没有活跃购物车时返回 `None`。该接口只读，供跨设备购物车流程调用。
- `purchased_order_products`（给 C）。返回已支付且未取消的订单商品，字段为 `order_id`、`product_id`、`quantity`。同一订单内同款商品的不同 SKU 按数量合计为一行。C 用它构建 Neo4j 的 `CONTAINS` 边，与商品目录使用同一次 MySQL 读取快照。

**基本事务接口。** 放在 `mysql/transactions/`，每次调用自行创建并关闭 MySQL 连接，成功提交，失败回滚。参数是业务操作的数据，与第 7 节无需人工输入业务参数的作业查询分开。

- `carts.py` 的 `open_cart(user_id, device)`：创建或恢复同一用户的活跃购物车，更新设备和时间，返回 `cart_id`。
- `carts.py` 的 `set_cart_item_quantity(user_id, cart_id, variant_id, quantity, device)`：检查归属并锁定活跃车，设置最终数量，零数量删除明细；在同一事务重算 `item_count`，返回总件数。内容变化时递增版本。
- `orders.py` 的 `checkout(user_id, cart_id, shipping_option_id, payment_method, provider_token, tax_cents=0)`：检查购物车与配送选项，按当前价格计算费用，条件扣减库存，写入订单、购买时快照和模拟支付记录，将购物车转为 `CONVERTED`，返回 `order_id`。模拟令牌使用 `tok_` 前缀。
- `returns.py` 的 `request_return(user_id, order_item_id, quantity, resolution, reason, exchange_variant_id=None)`：检查购买归属、送达、退货期限与数量，创建 `REQUESTED` 申请及唯一匹配的退款或换货明细，返回 `return_id`。换货须选同款的另一个变体。
- `returns.py` 的 `complete_return(user_id, return_id, *, restock_returned=False)`：工作人员收货并确认后调用。退款按成交金额扣除封顶补货费；换货扣减替换 SKU 库存并记录寄出时间。验货确认可售时才回补原 SKU 库存，最后设为 `COMPLETED`。拒绝重复完成或已拒绝的申请。

**给助教运行的 MySQL 查询。** 在 `queries/` 放 Q3、Q7、Q8、Q9、Q10、Q11、Q13 的 Python 文件，如 `q03.py`，SQL 直接写在 Python 函数中，用 PyMySQL 执行。每题提供 `qXX(connection)`，只接收内部数据库连接，由调用方管理连接和事务，函数返回结果列表，不要求人工输入业务参数，口径见第 7 节。在项目根目录按模块运行，如 `python -m queries.q03`；入口通过 `mysql.db.get_connection()` 读取 `.env` 配置并连接 MySQL、输出结果，异常时打印错误并以非零状态退出；也可由 C 导入查询函数接入统一入口。A 在 `queries/context.py` 提供 `get_sarah_user_id(connection)`，按 `users.name = 'Sarah'` 自动查找用户 ID，供 Q2、Q6 内部调用。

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

### 商品写入与行为采集

在 `mongo/write.py` 提供以下写入接口。数据库对象由调用方传入并管理。样例数据仍通过 `mongo/load.py` 批量装载。

- `sync_products(db, mysql_products, new_product_specs=None)`：同步 MySQL 商品的 ID、名称和类目。新增商品或更换类目时须提供完整属性与变体规格；同类目商品传入完整规格时也更新属性和规格。规格 ID 与组合须各自唯一，并在同一次文档更新中保存。调用方提供按 MySQL 核对后的商品规格。
- `write_variant_specs(db, product_id, variants_input, mysql_variants)`：核对同商品的完整 MySQL 变体 ID 集合，检查 ID 与规格组合唯一性，再更新该商品的变体规格。共享 ID 转为 BSON Int64，类目属性由集合验证器检查。
- `record_event(db, event_doc)`：写入 `VIEW`、`CLICK`、`SEARCH` 或 `CART_ACTION`，将共享 ID、时间和事件 `_id` 转为对应 BSON 类型。搜索词去首尾空白并转小写。按 `_id` 保留一条事件，返回事件 ID。需要重试的事件由调用方在首次写入前提供 `_id`，重试复用同一 ID。
- `update_view_duration(db, event_id, duration_ms)`：按原浏览事件 ID 更新非负停留时长，只允许更新已存在的 `VIEW`。

应用在浏览、点击和搜索发生时调用事件接口；离开商品页时补写停留时长。购物车事件在 MySQL 更新成功提交后由调用方写入。跨库写入分别提交；Redis 最近浏览缓存按 5 分钟 TTL 到期后回填。

### B 的交付清单

**给 C 的只读接口。** 在 `mongo/interfaces.py` 提供 `recent_views(db, user_id)`，供 Q2 在缓存未命中时内部调用。数据库对象和用户 ID 由 Q2 内部传入，接口自己取得当前 UTC 时间并计算近六个月范围。按第 7 节口径返回有序数组，每项含 `product_id`（Int64）、`name`（String）、`last_viewed_at`（Date）。没有记录时返回空数组。

**给助教运行的查询。** 在 `queries/` 放 `q01.py`、`q04.py`、`q05.py`、`q06.py`，函数只接收数据库连接或库存查询函数等运行依赖，不要求人工输入业务参数，由 C 接入统一运行入口。

- Q1、Q5 直接查 MongoDB。Q6 使用 `get_sarah_user_id(connection)` 自动从 MySQL 查找 Sarah，再查询 MongoDB 近 30 天的搜索记录。返回结果按第 7 节。
- Q4 的入口放在 `queries/q04.py`。先按第 7 节筛选候选变体，每行含 `product_id`、`variant_id` 和 `name`，再按候选商品 ID 批量调用 A 的 `product_variants_by_ids(product_ids)`。匹配同一商品的同一变体，再按第 7 节的库存条件和去重规则返回结果。

**报告。** 在 Part 1 比较 MongoDB 文档和 MySQL JSON 列的类目属性建模方式，说明选择 MongoDB 的理由、变体如何对应 MySQL 库存，以及事件如何采集和查询。选型表和报告的交付分工见第 8、9 节。

## 4. Redis｜C 负责会话和最近浏览缓存

在 `redis_store/keys.md` 记录以下键的结构、字段类型和过期时间。在 `redis_store/interfaces.py` 实现会话与缓存操作。购物车和最后使用设备保存在 MySQL，会话过期后可重新登录并恢复活跃购物车。

### 键和值

| 键 | 值和生命周期 | 功能 |
|---|---|---|
| `session:{session_id}` | JSON 字符串，`user_id`（十进制字符串）、`device`（第 1 节约定的设备类型）、`issued_at` 和 `last_seen_at`（UTC 字符串）。30 分钟空闲 TTL。 | 每个设备登录时建立独立会话。 |
| `recent_views:{user_id}` | JSON 字符串，含 `items`（最多五项的数组）。每项含 `product_id`（十进制字符串）、`name`（商品名称字符串）和 `last_viewed_at`（UTC 时间字符串）。5 分钟 TTL。 | 缓存用户最近一次计算的浏览结果，最多陈旧 5 分钟。查询无结果时缓存空数组。 |

### 调用的接口

- **跨设备购物车。** `read_session` 返回有效会话后，调用方取出 `user_id` 和 `device`，调用 A 的 `open_cart` 创建或恢复购物车，再通过 `get_active_cart` 读取明细。不同设备以同一 `user_id` 找到同一辆车。
- **B 的 `recent_views(db, user_id)`。** Q2 在 Redis 缓存未命中时内部调用，参数由程序提供。B 的返回格式见第 3 节。C 按第 1 节转换商品 ID 和时间后写入 Redis。

### 提供的接口

会话与缓存清理函数放在 `redis_store/interfaces.py`，Q2 查询入口放在 `queries/q02.py`。

- `create_session(user_id, device)`。应用确认登录成功后调用，写入会话并返回随机生成的 `session_id`。
- `read_session(session_id)`。应用用请求中的会话 ID 调用。在一次原子操作中检查会话键、更新 `last_seen_at` 并按上表续期。成功时返回会话数据，键不存在时返回 `null`。
- `end_session(session_id)`。退出登录时删除当前设备的会话。
- `clear_recent_views_cache()`。装载器重载数据时清理最近浏览缓存，返回删除的键数。
- `q02(db, connection)`。入口脚本放在 `queries/q02.py`，只接收 MongoDB 和 MySQL 连接，由统一运行入口提供。程序自动查找 Sarah 的用户 ID，再用 `GET` 查缓存。缓存未过期时返回缓存数组；未命中时调用 B 的 `recent_views`，由该接口内部取得当前 UTC 时间，再用 `SET ... EX 300` 回填并返回结果。空数组也是有效缓存结果。

## 5. Neo4j｜C 负责共购图

在 `neo4j_store/schema.cypher` 为 `Order.order_id`、`Product.product_id` 和 `Category.name` 创建唯一约束。

### 节点与关系

| 节点或关系 | 属性与唯一性 |
|---|---|
| `(:Order)` | `order_id` Integer，唯一。以 MySQL 已确认、发货或送达的已支付订单构图。 |
| `(:Product)` | `product_id` Integer，唯一，`name` String。按款式建节点。 |
| `(:Category)` | `name` String，唯一，取 MySQL 中的类目名称。 |
| `(:Order)-[:CONTAINS]->(:Product)` | `quantity` Integer。在同一订单中把同款多个 SKU 的购买数量相加，按订单与商品保留一条边。 |
| `(:Product)-[:IN_CATEGORY]->(:Category)` | 每款商品一条主类目关系。 |

### 调用的接口

在 `neo4j_store/interfaces.py` 放同步代码，从同一次 MySQL 读取快照调用 A 的两个只读接口。

- `product_catalog` 用于建立商品、类目节点及 `IN_CATEGORY` 关系。
- `purchased_order_products` 用于建立订单节点及 `CONTAINS` 关系。返回字段见第 2 节。

### 提供的接口

- `sync_purchase_graph()` 放在 `neo4j_store/interfaces.py`，供首次装载和数据变更后同步调用。按业务键用 `MERGE` 创建或更新节点和关系，按快照写入主类目和购买数量。商品类目变化时替换旧 `IN_CATEGORY` 关系，保持每款商品一条主类目关系，保留商品 ID 和订单关联。全量数据读取并写入成功后，再清理不在有效快照内的订单和失效的关系。同一快照可重复同步，成功后记录同步时间。
- Q12 的 Cypher 放在 `queries/q12.cypher`，供统一运行入口调用。读取完整同步后的图快照，查询口径见第 7 节 Q12。

## 6. 跨库接口和同步

接口的输入和返回字段见第 2 至 5 节。由应用入口组装跨库调用，共享 ID 按第 1 节转换。

### 数据写入与同步

| 数据 | 来源 | 目标 | 写入或同步时机 | 负责人 |
|---|---|---|---|---|
| 用户和交易数据 | 同批生成的 CSV 文件 | MySQL | 按外键依赖导入，校验数量、金额和关联。 | A |
| 商品目录、属性和规格 | 同批生成的 `catalog.jsonl` | MongoDB 的 `catalog` | 装载时批量导入，核对名称、类目及变体 ID 与同批 MySQL 数据一致。 | A 生成，B 装载。 |
| 行为事件 | 同批生成的 `events.jsonl`，或调用方采集的行为 | MongoDB 的 `events` | 装载时批量导入；在线操作调用第 3 节事件接口。购物车事件等 MySQL 成功提交后再写。 | A 生成，B 维护装载和写入接口。 |
| 各设备的登录会话 | 同批生成的 `sessions.jsonl` | Redis | 装载时验证用户并创建会话；读取时续期，退出时删除，空闲 30 分钟后过期。 | A 生成，C 装载并维护会话操作。 |
| Q2 最近浏览结果 | MongoDB 的浏览记录与商品目录 | Redis | 缓存未命中时回填，有效期 5 分钟；重载数据集时清理缓存。 | B 提供查询，C 负责回填和清理。 |
| 共购图 | 同一次 MySQL 读取快照中的商品目录及已支付、未取消订单的商品明细 | Neo4j | MySQL 装载完成后同步；来源数据变更后可重新运行同步，测量前确认数据批次一致。 | A 提供快照数据，C 执行同步。 |

图中实线表示统一装载和查询的数据流；虚线表示调用方读取 MySQL 目录与变体后，通过 `sync_products` 同步商品目录或 `write_variant_specs` 更新规格。业务接口按需调用，不会由统一查询入口自动执行。

~~~mermaid
flowchart LR
    DATA[生成的数据文件] -->|导入用户和交易数据| SQL[MySQL]
    DATA -->|导入商品目录、规格和行为事件| DOC[MongoDB]
    DATA -->|初始化设备会话| KV[Redis]
    SQL -.->|调用方同步目录或更新规格| DOC
    DOC -->|回填 Q2 最近浏览结果| KV
    SQL -->|同步商品和有效订单| GRAPH[Neo4j]
~~~

### 查询时跨库读取

- **跨设备购物车。** 从 Redis 会话取用户 ID 和设备，调用第 2 节 `open_cart` 和 `get_active_cart`。前者维护最后访问设备和时间，后者读取持久购物车。
- **Q2、Q6 定位 Sarah。** 使用 `queries/context.py` 的 `get_sarah_user_id(connection)` 从 MySQL 自动查找指定用户，再按同一用户 ID 查询其他库。该 SQL 读取计入跨库查询的总耗时。
- **Q4 查规格和库存。** B 先读 MongoDB 候选规格，再批量读 MySQL 当前库存。合并方式见第 3 节。

### 同步失败与延迟

商品目录装载或共购图同步失败时，修正问题后重新运行装载或同步，成功后再运行相关查询。最近浏览缓存最多保留 5 分钟，到期后从 MongoDB 重建。

MongoDB 从同批文件装载，共购图在 MySQL 装载后或来源数据变更后同步。报告记录同步完成时间和耗时，说明查询使用的数据批次，以及缓存最多 5 分钟的数据延迟。跨库查询从发出请求到取得完整结果计时，包含各库读取和应用合并，性能记录见第 9 节。

## 7. 13 道查询的交付口径

13 道作业查询的脚本统一放在 `queries/`，按 `q01` 至 `q13` 命名，扩展名对应所用语言。跨库查询的入口也放在此处，调用各数据库目录提供的接口。各题负责人按下表分配。

作业固定了每题的用户、类目和筛选条件。本项目的 13 道查询都不要求人工输入业务参数。下表的「业务输入」不包含数据库连接、客户端或跨库查询函数等内部运行依赖。涉及 Sarah 的查询按 `users.name = 'Sarah'` 自动定位；Q2、Q6 在程序内部取得她的用户 ID。

需要时间窗的查询自动取得本次运行的当前 UTC 时间作为截止时间。近 30 天往前推 30 天，近六个日历月往前推六个月；目标月无对应日时取月末，时间窗两端都计入。Q2 缓存命中时使用最近一次计算的结果，最多陈旧 5 分钟。复跑使用同一批数据库快照，记录实际运行时间和 Q2 缓存状态；订单、购物车、退换状态和共购图读取该快照中的值。

| 查询 | 负责人 | 数据库 | 业务输入 | 返回结果 | 统计口径 |
|---|---|---|---|---|---|
| Q1 服装规格 | B | MongoDB | 无 | 每款商品一行。返回 `product_id`、`name`、`material` 和 `variants`。变体列表含 `variant_id`、`color`、`size_code`。 | 只查 `fashion`，返回商品的全部变体，包含缺货变体。 |
| Q2 最近浏览 | C 负责查询入口，B 提供 MongoDB 查询 | MySQL、Redis、MongoDB | 无 | 最多五款商品，每款一行。返回 `product_id`、`name`、`last_viewed_at`。没有结果时返回空列表。 | 统计 Sarah 近六个日历月的 `VIEW`，每款商品取最后一次浏览时间。按时间降序、商品 ID 升序取前五款。用户 ID 从 MySQL 自动取得。Redis 命中时返回未过期的缓存快照，未命中时以当前 UTC 时间查询 MongoDB 并回填。 |
| Q3 低库存变体 | A | MySQL | 无 | 每个变体一行。返回 `product_id`、`variant_id`、`sku`、`stock_qty`。 | 查所有类目中当前库存少于 5 件的变体，包含库存为 0 的变体。 |
| Q4 指定规格且有货的服装 | B | MongoDB、MySQL | 无 | 每款符合条件的商品一行。返回 `product_id`、`name`，名称取自 MongoDB 目录。 | 在 `fashion` 中按第 3 节的颜色和尺码取值筛选蓝色或 L 码。至少有一个符合规格的同一变体在 MySQL 的库存大于 0 才返回该商品。按商品去重。 |
| Q5 商品浏览量 | B | MongoDB | 无 | 每款目录商品一行。返回 `product_id`、`name`、`view_count`。 | 每条 `VIEW` 计一次，零次浏览的商品返回 0。按次数降序、商品 ID 升序排列。 |
| Q6 搜索词频与时段 | B | MySQL、MongoDB | 无 | 每个搜索词一行。返回 `search_term`、`total_count`、`night_count`、`morning_count`、`afternoon_count`、`evening_count`。 | 从 MySQL 自动取得 Sarah 的用户 ID，以运行时当前 UTC 时间筛选近 30 天的 `SEARCH`，搜索词去首尾空白并转小写后分组。按事件的 UTC 时间和下方时段计数。某时段无记录时计 0，总次数等于四个时段之和。 |
| Q7 活跃购物车 | A | MySQL | 无 | 每辆活跃车一行。返回 `cart_id`、`last_device`、`item_count`、`subtotal_cents`。 | 查快照中状态为 `ACTIVE` 的购物车。件数直接读取 `carts.item_count`。购物车总额取结账前商品小计，按当前 SKU 单价乘数量后求和，税费和运费在结账时确定。空车件数和小计为 0，首次使用购物车前 `last_device` 为 NULL。 |
| Q8 Sarah 的订单 | A | MySQL | 无 | 每条订单明细一行。返回 `order_id`、`order_item_id`、`product_name_snapshot`、`sku`、`quantity`、`unit_price_cents`、`payment_method`、`shipping_name_snapshot`、`order_status`。 | 通过 `users.name = 'Sarah'` 找到指定用户，查询其全部订单，包含取消订单，不加时间限制。商品名、成交单价和配送名称取下单时保存的值。没有支付记录的订单仍返回，`payment_method` 为 NULL。 |
| Q9 Sarah 的退换货 | A | MySQL | 无 | 每条退换申请一行。返回 `return_id`、`order_item_id`、`product_name_snapshot`、`sku`、退回件数 `quantity`、`resolution`、`status`、`refund_amount_cents`、`restocking_fee_cents`。 | 查 Sarah 的全部退换记录，展示当前退款或换货状态，不增加时间或状态筛选。按 `return_id` 左连接退款明细。换货的净退款额为 NULL，补货费为 0。退款未完成时净退款额也为 NULL。 |
| Q10 平均购买间隔 | A | MySQL | 无 | 一行 `average_days_between_purchases`，单位为天。 | 只统计 Sarah 的有效购买。有效购买为已获批支付且状态未取消的订单。按 UTC 获批时间计算相邻购买的实际间隔，每 24 小时为一天，取平均并保留小数。不足两笔有效购买时返回 NULL。 |
| Q11 购物车未转化率 | A | MySQL | 无 | 一行，返回 `cart_count`、`unconverted_cart_count`、`unconverted_pct`。 | 分母是近 30 天创建的购物车数。分子是其中没有关联订单满足 `placed_at <= 当前 UTC 时间` 的购物车数。取消的关联订单也算曾转化。百分比为分子除以分母再乘 100，分母为 0 时返回 NULL。 |
| Q12 耳机共购商品 | C | Neo4j | 无 | 最多三行，每款商品一行。返回 `product_id`、`name`、`order_count`。 | 在已同步的图快照中从 `headphones` 找同单商品。候选商品可为另一款耳机，商品 ID 必须与触发查询的耳机不同。每个候选商品在同一订单只计一次。按订单数降序、商品 ID 升序取前三。 |
| Q13 用户订单数与最近购买 | A | MySQL | 无 | 快照中每位用户一行。返回 `user_id`、`order_count`、`days_since_last_purchase`。 | 统计全部订单，包含取消订单。最近购买沿用 Q10 的有效购买定义，计算从最近付款时刻到数据库当前 UTC 时刻经过的完整天数，每满 24 小时计一天。无订单时订单数为 0，无有效购买时天数为 NULL。 |

Q6 的 UTC 时段按左闭右开划分。夜间为 00:00 至 06:00，上午为 06:00 至 12:00，下午为 12:00 至 18:00，晚间为 18:00 至次日 00:00。

## 8. Part 1 要求与分工

表中的「报告」指最终报告的 Part 1，仓库路径用于提交相应代码、配置或图源。设计细节按「对应章节」查看。

| 作业要求 | 负责人 | 要交什么 | 放在哪 | 对应章节 |
|---|---|---|---|---|
| 1. 为功能选数据库 | B 汇总，A、C 各写本模块的选型理由 | 功能选型表，四列为功能、数据库类型、产品、理由。覆盖商品规格、花瓶尺寸对照、SKU 库存、最近浏览与行为、跨设备购物车和会话、费用与配送选项、支付与订单确认、预计到货、退换货路径及进度、共购。 | 报告「数据库选型」 | 第 2 至 5 节的模块设计和第 6 节数据流 |
| 2. 关系型 ERD | A | 与建表 SQL 一致的完整乌鸦脚 ERD。 | 报告「关系型设计」放渲染图。仓库放 `mysql/erd.mmd` 和 `mysql/schema.sql`。 | 第 2 节的表定义及「ERD」 |
| 3. 多样属性和变体 | B 主写，A 定义 SKU 和库存 | 比较至少两种属性建模方案，说明选型理由和按 SKU 跟踪库存的做法。 | 报告「商品属性和变体」。模型放 `mongo/schema.py` 和 `mysql/schema.sql`。 | 第 2 节「用户与商品」，第 3 节「商品目录」及报告说明 |
| 4. 跨设备会话和购物车 | C 主写，A 提供持久购物车模型和查询 | 说明每台设备如何建立会话，以及换设备或重新登录后如何找到同一辆活跃购物车。 | 报告「跨设备会话和购物车」。会话操作放 `redis_store/`，购物车读取放 `mysql/interfaces.py`，打开和修改放 `mysql/transactions/carts.py`。 | 第 2 节「A 的交付清单」，第 4 节会话接口，第 6 节「查询时跨库读取」 |
| 5. 反规范化 | A | 说明 `carts.item_count` 对读取、写入、一致性和存储的影响，以及发现差异时怎么用明细重算。 | 报告「反规范化」。字段定义放 `mysql/schema.sql`，事务维护放 `mysql/transactions/carts.py`，正文说明取舍与差异重算。 | 第 2 节「购物车与配送」「数据一致性说明」，第 7 节 Q7 |
| 6. 数据流 | C | 跨库数据流图，附数据方向、同步时点、数据新鲜度、查询延迟和失败重试说明。 | 报告「跨库数据流」，渲染第 6 节已有的图。 | 第 6 节「数据写入与同步」「同步失败与延迟」 |
| 7. 挑战与支付安全 | A | 识别本方案的设计挑战并说明缓解方法，必须包含支付数据安全：保存支付服务方令牌，避免保存完整卡号。 | 报告「挑战与支付安全」。支付模型放 `mysql/schema.sql`，结账事务放 `mysql/transactions/orders.py`，处理策略写入正文。 | 第 2 节支付表和「数据一致性说明」，第 6 节「同步失败与延迟」 |
| 8. 内存型存储 | C | 说明会话和最近浏览为何适合用 Redis，以及失效、回填和过期如何控制缓存的新鲜度。 | 报告「内存型存储」。键定义和应用逻辑放 `redis_store/`。 | 第 4 节「键和值」「提供的接口」，第 6 节同步规则 |
| 9. 用户行为追踪 | B | 说明行为事件的采集时机、结构和索引，明确如何记录商品页停留时长。 | 报告「用户行为追踪」说明采集策略与停留时长的记录方式。集合与索引放 `mongo/schema.py`，事件接口放 `mongo/write.py`，样例事件通过 `mongo/load.py` 装载。 | 第 3 节「行为事件」「约束与索引」「商品写入与行为采集」 |
| 10. 图模型 | C | 交付可运行的 Neo4j 图模型，说明节点、关系、属性和约束。用 Q12 说明何时从少量起点沿关系查找同单商品可能比多次关系型连接更高效，同时考虑候选订单量和路径范围。 | 报告「图模型」。约束和同步放 `neo4j_store/`，查询放 `queries/q12.cypher`。 | 第 5 节图模型和同步，第 7 节 Q12 |

## 9. 实现顺序和交付责任

各人按第 2 至 5 节和第 7 节的分工实现功能与查询，跨库功能按第 6 节的接口联调。三人从开始就记录各自的重大设计改动，日志格式见本节「最终提交」。

### 各阶段分工

| 步骤 | A | B | C | 并行条件与完成标志 |
|---|---|---|---|---|
| Step 1. 确认模型和交接格式 | 确认 MySQL 字段、约束、只读接口和数据导入格式，并汇总各模块字段约定，确认统一生成脚本的输出格式。 | 确认 MongoDB 商品属性、行为事件和导入格式。 | 确认 Redis 会话所需字段和图同步接口，记录四库版本，准备统一运行入口的结构。 | 全组确认共享 ID、文件字段和生成批次信息，作为同一批全量数据的交接约定。查询不要求手动填写 Sarah ID 或截止时间。 |
| Step 2. 并行开发并生成完整数据 | 按第 2 节实现 MySQL 表、只读与事务接口及查询，绘制 ERD，准备 MySQL 装载函数和根目录 `load.py` 统一装载入口。优先交付 B、C 需要的只读接口；完成统一生成脚本，按本节的文件格式交付一批全量测试数据文件。 | 按第 3 节实现 MongoDB 集合、索引、装载与写入函数、查询及给 C 的接口。 | 按第 4、5 节实现 Redis 会话与 Q2、Neo4j 同步与 Q12，在 `queries/run_queries.py` 接入 `queries/` 中的查询。 | 三人并行实现各自的模块，并各自撰写第 8 节分配的报告正文。依赖尚未接通时按约定接口格式开发。A 根据已确认的模型生成数据，接口变更时同步更新规范。 |
| Step 3. 全量数据装载与联调 | 运行统一装载入口，校验 MySQL 全量数据，提供真实接口，核对库存、活跃购物车和有效订单的结果。 | 维护并验证同批 MongoDB 规格、事件装载和跨库目录一致性，和 A 验证 Q4，和 C 验证 Q2。 | 维护并验证 Redis 会话初始化、缓存清理和 Neo4j 同步，验证 Q12 和统一入口。 | 四库使用 A 生成的同一批全量数据。运行 `python -m load`，先校验待装载的同批数据及四库配置和连接，再按 MySQL、MongoDB、Neo4j、Redis 的顺序无条件清除配置中的旧项目数据并重新装载。整体装载成功后按下文联调，运行全部 13 题并核对关键结果。 |
| Step 4. 全量查询性能测量 | 测量第 7 节归 A 的查询。 | 测量第 7 节归 B 的查询，协助 C 核对 Q2 回填。 | 测量 Q2、Q12。 | 直接复用 Step 3 已装载并联调通过的同批全量数据。各题运行三次、记录中位数和可获取的执行计划，各自整理查询结果和性能记录。 |
| Step 5. 提交前核对 | 核对 MySQL 交付、数据生成脚本、统一装载入口、同批压缩包与清单及运行说明。 | 统一格式并合并最终报告，汇总独立修订日志，整理根目录 `README.md`。 | 按 README 验证初始化、装载及统一入口，整理提交的仓库。 | 三人各自提交负责的报告正文、查询结果、性能记录、修订条目和运行说明。汇总后一起核对报告、修订日志和仓库。 |

### Step 3 的联调顺序

1. **先接通 Q2 和 Q4。** 统一装载入口整体成功后，B 核对目录和同批商品规格、事件的装载结果。B 和 C 验证 Q2 的回填、缓存命中和 TTL。A 和 B 验证 Q4 的规格与有货库存来自同一变体。两题按第 7 节核对输出。
2. **再接通跨设备购物车和 Q12。** A 和 C 验证两台设备的会话引用同一用户，并能读取同一辆活跃购物车；Q7 的最后使用设备取自该批购物车记录。C 核对同一次 MySQL 快照同步的商品和订单，验证 Q12 的结果。最后用统一查询入口复跑全部 13 题。

### 测试数据与性能验收

- **统一生成。** A 在 `generator/generate.py` 统一生成用户、商品、订单、行为事件和会话数据，并在每次生成后自动完成离线校验。校验全部通过后才写入批次清单并报告成功，无需单独运行验证命令。生成器只负责生成、导出和校验数据，不连接数据库。A、B、C 各自维护所负责数据库的导入或同步函数，由根目录统一装载入口调用。先分配用户、商品和变体 ID，再生成引用它们的购物车、订单、支付、退换货和行为事件；所有文件复用同一批 ID 和时间线。

- **现有批次与重新生成。** A 将当前已校验的同批数据及清单打包为 `data/dataset.tar.gz`，与 `data/manifest.json` 及生成脚本一并提交 GitHub。数据包保存提交时的固定批次，解压到 `data/` 后得到 `data/mysql/`、`data/mongo/`、`data/redis/` 和该批清单。需要从头生成新批次时，在项目根目录运行 `python -m generator.generate`；默认写入 `data/`，覆盖旧的生成 CSV、JSONL 和 `data/manifest.json`，生成后自动校验，生成日期以实际运行时间为准。此命令不自动修改 `data/dataset.tar.gz`。

**A 交付的文件与格式：**

- **批次信息：`data/manifest.json`。** 一个 JSON 对象，包含 `seed`（整数）、`generated_at`（第 1 节的 UTC 时间字符串）、`sarah_user_id`（十进制字符串）和 `counts`（以数据文件相对批次根目录的路径为键、记录数为整数值的对象；CSV 不计表头）。`generated_at` 记录开始生成数据时的实际 UTC 时间，不写死日期。
- **MySQL：`data/mysql/<table>.csv`。** 第 2 节的 13 张表各一个文件：`users.csv`、`categories.csv`、`shipping_options.csv`、`products.csv`、`product_variants.csv`、`carts.csv`、`cart_items.csv`、`orders.csv`、`order_items.csv`、`payments.csv`、`returns.csv`、`return_refunds.csv`、`return_exchanges.csv`。格式与 `mysql/load.py` 开头的注释一致：UTF-8、逗号分隔，逗号和换行按标准 CSV 规则加引号；表头包含 `mysql/schema.sql` 的全部普通字段，各出现一次，顺序不限，省略生成列 `carts.active_user_id`。没有记录的表也交付带表头的文件。显式填写原始 ID；金额用整数美分，数量用整数，BOOLEAN 用 `0/1`，ENUM 按表定义的拼写。时间用 UTC `YYYY-MM-DD HH:MM:SS.ffffff`，毫秒精度的末三位为 `000`，不加时区后缀。可空字段用空单元格表示 SQL NULL，不写字面量 `NULL` 或 `None`；非空字段不能留空。支付信息只用模拟 token。
- **MongoDB：`data/mongo/catalog.jsonl` 和 `data/mongo/events.jsonl`。** UTF-8，每行一个完整 JSON 对象。`catalog.jsonl` 每款商品一行，字段为第 3 节的 `product_id`、`name`、`category_name`、`attributes` 和 `variants`，内部 `_id` 由 MongoDB 创建；名称、类目和变体 ID 必须与同批 MySQL 数据一致。`events.jsonl` 每次行为一行，包含第 3 节规定的公共字段及该事件类型需要的字段；不适用的字段省略，`duration_ms` 可为 `null`。共享 ID 写成十进制字符串，时间写成第 1 节的 RFC 3339 UTC 毫秒字符串，属性对象和变体数组保留 JSON 结构，数值属性和停留时长用整数。事件 `_id` 由 A 的生成脚本生成并固定为 24 位十六进制字符串，同一事件重复导入时复用。
- **Redis：`data/redis/sessions.jsonl`。** UTF-8，每行一个 JSON 对象，只含 `user_id`（十进制字符串）和 `device`（第 1 节的设备名称），例如 `{"user_id":"101","device":"tablet"}`。用户必须在同批 MySQL 中存在，Sarah 至少有两种设备。文件只提供会话初始化信息，会话 ID、创建时间和有效期由 C 在导入时生成。

**统一装载入口与各库职责：**

A 在根目录 `load.py` 维护协调入口，在项目根目录运行 `python -m load`。入口先校验 `data/` 的同批文件、格式、ID 引用、金额和时间关系，并检查四库配置及连接；这些检查全部通过后，再按以下顺序无条件清除配置中的旧项目数据并重新装载。MySQL 连接预检只连接服务器，不指定可能尚未存在的目标数据库。不检查旧数据是否存在或是否需要删除，不查询旧表或统计旧记录来决定清除，也不要求人工确认。各库装载函数仍在各自目录维护，B、C 的模块编写归属不变。

1. **MySQL｜A。** 由 `mysql.setup` 删除配置中的 MySQL 数据库，再重建数据库并按 `mysql/schema.sql` 建表；`mysql/load.py` 按外键依赖顺序读取 13 个 CSV 并插入，保留原始 ID，完成驱动所需的整数、时间和 NULL 转换。CSV 中的库存是该批数据的最终库存，直接写入，不再调用结账函数重复扣库。
2. **MongoDB｜B。** `mongo/load.py` 删除配置中的 MongoDB 数据库，按 `mongo/schema.py` 重新创建 `catalog`、`events` 集合和索引，再导入两个 JSONL 文件。共享 ID 转为 BSON `Int64`，时间转为 UTC `datetime`（写入后为 BSON Date），事件 `_id` 转为 `ObjectId` 并沿用固定值。普通 JSON 字符串完成上述类型转换后再写入。
3. **Neo4j｜C。** 在配置的项目数据库中清空图数据，创建第 5 节约束，再调用 `neo4j_store/interfaces.py` 的 `sync_purchase_graph()`，从同一次 MySQL 快照读取商品目录和有效订单并构图。A 不额外生成 Neo4j 数据文件。
4. **Redis｜C。** 对配置的 Redis 逻辑库执行 `FLUSHDB`，再由 `redis_store/load.py` 读取 `sessions.jsonl`，将用户 ID 转为 Python 整数并创建会话；会话时间和 30 分钟空闲 TTL 从创建时开始。Q2 查询时再回填缓存，此步骤不修改 MySQL 购物车。

删除旧库或清空数据后无法通过回滚恢复旧数据，四库之间也没有整体事务。保留各驱动必要的类型转换和错误处理；中途失败时停止后续步骤并报告失败，修正问题后重新运行 `python -m load`。只有四库全部装载成功才报告完成。

- **生成后校验。** A 的生成器自动校验文件记录数和 ID 引用；统一装载入口在清除旧数据前再次校验待装载文件，保证购物车事件的用户与购物车归属一致、商品与 SKU 存在、MongoDB 与 MySQL 的变体 ID 集合一致。沿用第 2 节的约束：每位用户最多一辆活跃车，购物车件数等于明细数量之和，订单小计等于明细金额之和，支付金额等于订单总额，退换货引用已购买明细且数量合法。时间顺序合理。各库负责人导入后核对本库记录数和这些关联。

- **数据规模。** 按作业 Part 3 生成并装载至少 10,000 名用户、5,000 款商品、100,000 笔订单和 500,000 条用户事件。时间戳合理分布在截至生成日的过去 12 个月内，符合从购物车到下单、配送、退货的先后顺序。按第 1、3 节覆盖不同类目的商品属性和变体，并包含购物车、会话和行为记录。四类数据库都要有数据，并各用于至少一道查询。
- **Sarah 的数据。** A 在同一批数据中生成唯一一名 `name` 为 Sarah 的指定用户，其他用户不使用此名称；为她生成过去 12 个月内至少 5 笔订单（至少一笔含耳机，至少两笔属于 Q10 的有效购买）、至少 1 条符合 Q9 口径的退货记录、近 6 个月的商品浏览和近 30 天的搜索记录，并准备同一辆活跃购物车以及至少两台设备的会话和操作记录。A 和 C 联调时核对两台设备会话的用户与这辆活跃购物车的归属一致。时间窗按第 7 节约定。
- **性能记录。** 在全量数据上实际运行第 7 节全部 13 题。各题负责人记录结果、三次耗时的中位数和可获取的执行计划。跨库题按第 6 节的端到端口径计时。Q2 的三次测试使用同一缓存条件并注明命中或未命中。目标是每道题在 2 秒内完成。超出时定位瓶颈，提出或实施优化；实施后记录优化前后耗时和提升幅度。

### 最终提交

1. **一份 PDF 或 Word 报告。** 由 B 按 Step 5 汇总，在正文对应位置放图、查询、结果、性能记录和设计理由。写明 A、B、C 各自的贡献。引用用到的外部资料并说明学到了什么、是否认同或如何调整。题目允许使用 AI。样例数据可自由使用 AI 生成，设计和代码建议由组员独立完成。报告引用所有用过的 AI 工具并注明用途。用 AI 做头脑风暴或辅助设计决策时，显式引用相关交互并评估哪些建议被采用、修改或舍弃。
2. **一份独立修订日志。** B 汇总三人记录的改动，日志包含至少 5 项实际发生的重大设计改动。每项写明日期、涉及的设计部分、改了什么和原因。
3. **GitHub 仓库链接或 ZIP。** 包含第 2 至 5 节的四库定义、A 维护的 `generator/generate.py` 和根目录 `load.py`、提交时固定批次的数据包 `data/dataset.tar.gz` 和批次清单 `data/manifest.json`，以及第 7 节 `queries/` 中的 13 道查询和跨库应用代码。B 把各成员提供的运行说明整理到根目录 `README.md`，写明实际数据库产品及版本、测试数据生成、初始化、导入、同步和运行步骤，以及无需业务参数的查询运行命令。C 负责按文档验证可复现性。
