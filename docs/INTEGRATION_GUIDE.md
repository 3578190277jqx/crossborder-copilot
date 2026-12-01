# 企业接入指南（真实平台凭据）

> 这份文档面对的对象是：**准备把自己的真实店铺接进本系统的商家/实施工程师**。
>
> 项目当前没有真实业务账号，所以交付方式是：系统不自称"支持某某平台"，而是把**如何验证**交给配了凭据的人。你填完凭据，跑一条命令，就能知道到底能不能用——不需要读我们的源码，也不需要相信我们的说法。

---

## 0. 先理解一条设计原则：空凭据不是故障

| 你的状态 | 系统行为 | 你看到的 `delivery_status` |
| --- | --- | --- |
| 没填凭据 | 一个字节都不发出去 | `not_configured`（`http_status` 为 `null`） |
| 填了凭据但商品字段不合平台规则 | 不发请求，直接拒绝 | `rejected`（附具体字段错误） |
| 填了凭据、字段合规、平台接受 | 真实 HTTP 调用 | `delivered` + 平台商品 `external_id` |
| 填了凭据、平台拒绝或网络失败 | 真实 HTTP 调用 | `failed` + 平台原文 + `http_status` |
| 只导出 CSV 文件 | 不接触任何外部系统 | `exported_file_only` |

每一次尝试都会在 `listing_exports` 留一行审计记录，**包括被拒绝的那次**。所以"查不到记录"永远意味着"没发生过"。

---

## 1. 三步验证任意渠道

### 第 1 步：配置体检（不发网络请求，随时可跑）

```bash
cd backend
./.venv/Scripts/python.exe scripts/check_integrations.py --offline
```

输出会明确告诉你缺哪个变量：

```
[ OK ] csv_file         verdict=ok               not-sent
[ -- ] shopify          verdict=not_configured   not-sent missing=shop_domain,access_token
[ -- ] amazon_sp_api    verdict=not_configured   not-sent missing=seller_id,access_token
```

### 第 2 步：真实连通性探测（每个已配置渠道发一次只读 GET）

```bash
./.venv/Scripts/python.exe scripts/check_integrations.py
./.venv/Scripts/python.exe scripts/check_integrations.py --channel shopify --verbose
```

探测**只读**：`shop.json` / `marketplaceParticipations` / `inventory_item?limit=1`，绝不改动你的店铺数据。

判定表（`verdict` 字段）：

| verdict | 含义 | 你要做什么 |
| --- | --- | --- |
| `ok` | 平台返回 2xx | 凭据可用，进入第 3 步 |
| `not_configured` | 缺凭据，未发送 | 按第 2 节补齐 |
| `unauthorized` | 401，token 无效/过期 | 重新签发 token |
| `forbidden` | 403，token 有效但缺 scope | 回平台给应用加权限后重新授权 |
| `not_found` | 404，域名/版本/region 错 | 检查 `SHOPIFY_SHOP_DOMAIN`、`*_API_VERSION`、`*_ENDPOINT` |
| `unreachable` | DNS/TCP/TLS/超时 | 查网络代理、出口 IP 白名单 |
| `unsupported` | 该平台没有可用的轻量探测方式 | 见第 3 节对应平台说明 |

### 第 3 步：一次真实推送（不可逆程度最低的方式）

```bash
# 先在浏览器「商品管理 → 上架 → 预览请求（dry run）」看请求体
# dry run 不发请求、不写审计，凭据自动脱敏为 ***
```

确认请求体无误后，再执行真实推送。**Shopify 的商品固定以 `draft` 状态创建**，系统不会替你点击"上架发布"，所以在后台看到草稿是正常且安全的。

---

## 2. 各平台配置

> 下面的申请路径以各平台**当前公开文档**为准；平台改版后请以当时文档校正。本文件不承诺平台界面永不变化。

### 2.1 Shopify（已验证：探测端点可用）

| 变量 | 说明 |
| --- | --- |
| `SHOPIFY_SHOP_DOMAIN` | `acme-store.myshopify.com`，**不带** `https://`，**不带**末尾斜杠 |
| `SHOPIFY_ACCESS_TOKEN` | `shpat_...`，Custom App 的 Admin API access token |
| `SHOPIFY_API_VERSION` | 默认 `2024-10`，按平台当前稳定版本填 |

申请路径：Shopify 后台 → Settings → Apps and sales channels → Develop apps → Create an app → 授予 Admin API scope **`write_products`**（读店铺信息还需 `read_products`）→ Install app → 在 API credentials 里显示 Admin API access token（只显示一次，请立刻保存）。

自检期望：`verdict=ok`，探测 URL 为 `https://{shop}/admin/api/{version}/shop.json`。

草稿创建请求支持同一规格维度下的多个 SKU，以及通过 `product.images[].src` 引用的图片 URL。请求形状以假 HTTP 响应测试，本轮尚无真实店铺验证。二进制图片上传、多个规格维度及商品更新尚未接入。该适配器使用 Shopify 的旧版 REST 商品接口。参见 [Shopify Product 资源](https://shopify.dev/docs/api/admin-rest/latest/resources/product)。

### 2.2 Amazon SP-API（单 SKU 映射，未验证真实提交）

| 变量 | 说明 |
| --- | --- |
| `SP_API_ACCESS_TOKEN` | LWA access token（短期有效，需 refresh token 续期） |
| `SP_API_SELLER_ID` | 卖家 ID |
| `SP_API_MARKETPLACE_ID` | 默认 `ATVPDKIKX0DER`（美国站） |
| `SP_API_ENDPOINT` | 北美 `https://sellingpartnerapi-na.amazon.com`；欧洲/远东不同 |
| `SP_API_PRODUCT_TYPE` | 默认 `PRODUCT` |

当前适配器可组装单 SKU 的商品数据，并使用手动提供的 LWA access token。自动换取和续期尚未接入。父子 SKU 需要按商品类型和市场分别组装与提交，当前会在发送前拦截多变体。参见 [Amazon SP-API 调用说明](https://developer-docs.amazon.com/sp-api/docs/using-postman-for-selling-partner-api-models)和[商品类型定义](https://developer-docs.amazon.com/sp-api/docs/retrieve-a-product-type-definition)。

### 2.3 TikTok Shop（**重要：签名未实现，不可探测**）

| 变量 | 说明 |
| --- | --- |
| `TIKTOK_ACCESS_TOKEN` | Partner Center 应用的 access token |
| `TIKTOK_SHOP_ENDPOINT` | 默认 `https://open-api.tiktokglobalshop.com` |
| `TIKTOK_CATEGORY_ID` / `TIKTOK_WAREHOUSE_ID` | 类目与仓库 ID |

**诚实声明**：TikTok Shop 每个请求都要求 `sign` + `timestamp` 查询参数（对排序后的参数+路径+请求体做 HMAC-SHA256）。本项目**没有实现签名**，因此：

- 自检返回 `unsupported` 并说明原因（而非伪造一个 `ok`）
- 平台要求 `Upload Product Image` 返回的 URI。当前缺少上传步骤，配置凭据后也会在商品发送前返回 `rejected`。参见 [TikTok Shop Create Product](https://partner.tiktokshop.com/docv2/page/6502fc8da57708028b42b18a)。

### 2.4 eBay Sell Inventory API（**部分实现：还缺 offer 步骤**）

| 变量 | 说明 |
| --- | --- |
| `EBAY_ACCESS_TOKEN` | OAuth user token，scope `https://api.ebay.com/oauth/api_scope/sell.inventory` |
| `EBAY_ENDPOINT` | 默认 `https://api.ebay.com`（沙箱为 `https://api.sandbox.ebay.com`） |
| `EBAY_CONTENT_LANGUAGE` | 默认 `en-US` |

自检期望：`verdict=ok`，探测 URL `{endpoint}/sell/inventory/v1/inventory_item?limit=1`。

单 SKU 适配器只到库存项写入。`204` 缺少刊登编号时，系统保留 HTTP 状态并记录 `failed`，提示核对执行结果。多变体需要库存项、Inventory Item Group 和 Offer 发布，当前在发请求前返回 `rejected`。参见 [eBay Offer 发布流程](https://www.developer.ebay.com/api-docs/sell/static/inventory/managing-offers.html)。

---

## 3. 填完凭据后你应该看到什么

`商品管理 → 上架渠道（后端真实凭据状态）` 卡片的颜色由后端真实判定，前端不做任何假设：

- 未配置：黄色，`NOT_CONFIGURED：缺少 X, Y，绝不会假装上架成功`
- 已配置：绿色
- 点「测试连接」→ 显示真实 `HTTP 200` / `HTTP 401` / 网络错误原文

商品行「上架」按钮仅在状态为 `approved` / `exported` 时可点——审批门禁不会因为配了凭据而放宽。

---

## 4. 排错速查

| 现象 | 最可能原因 | 处理 |
| --- | --- | --- |
| 一直 `not_configured` | `.env` 改了但后端没重启 | 重启 uvicorn（本项目**不用 `--reload`**，改配置必须重启） |
| `not_found` | shop 域名带了 `https://` 或末尾 `/` | 只填 `xxx.myshopify.com` |
| `forbidden` | 应用 scope 缺 `write_products` | 加权限后需**重新安装应用**才会生成新 token |
| `unreachable` | 公司网络/代理不通 | 出口 IP 需加白名单（Amazon/eBay 有 IP 限制） |
| `rejected` 且提示标题超限 | 平台字段上限（eBay 80 / Amazon 200 / Shopify 255） | 调短本地化标题；系统不会静默截断 |
| `delivered` 但店铺看不到商品 | Shopify 是 `draft`；eBay 只到 inventory item | 见 2.1 / 2.4 的"未实现"说明 |

---

## 5. 这份指南的边界

- 本项目**没有真实店铺**，所以 `delivered` 分支只有单元测试覆盖（模拟 HTTP 响应），没有端到端生产验证。第一次真实接入时请以第 1 节三步法逐项确认。
- 四个 mapper 的字段按各平台公开文档写成，**平台改版需校正**，改动集中在 `backend/app/services/listing_mapper.py`，不影响工作流与审批门禁。
- 任何凭据都不写入源码或 `.env.example`；`.env` 不入版本库。
