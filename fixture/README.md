# Fixture Marketplace (M1)

受控的双平台商城，用于可复现演示与评测。

- `NorthShop` / `StarMall` 两个店面
- 搜索、详情、购物车、结算、订单状态
- 服务端审计日志（请求/审批 token/幂等键/状态变化）
- 故障注入 API（价格变化/弹窗/延迟/超时/重复提交/注入）
- 只读对账 API（`GET /orders/{id}`、`GET /orders?idempotency_key=...`）

明确不是：真实淘宝/京东的克隆，不冒充真实平台；公开仓库标注 synthetic fixture。
