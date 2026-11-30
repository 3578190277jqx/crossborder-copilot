import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Package, RefreshCw, Truck } from "lucide-react";
import { api } from "../lib/api";
import type {
  OrderAnomalyRow,
  OrderDetailResponse,
  OrderItemRow,
  OrderListResponse,
  OrderRow,
  ShipmentDetail,
} from "../lib/types";
import { datetime, money, num } from "../lib/format";
import {
  Badge,
  Button,
  Card,
  CardBody,
  CardHeader,
  EmptyState,
  ErrorBanner,
  KeyValue,
  Modal,
  PageHeader,
  Spinner,
  StatCard,
  cn,
} from "../components/ui";

export function OrdersPage() {
  const [data, setData] = useState<OrderListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [detail, setDetail] = useState<OrderDetailResponse | null>(null);
  const [detailNo, setDetailNo] = useState("");
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setData(await api.get<OrderListResponse>("/orders"));
    } catch (err) {
      setData(null);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const openDetail = useCallback(async (orderNo: string) => {
    setDetailNo(orderNo);
    setDetail(null);
    setDetailError("");
    setDetailLoading(true);
    try {
      setDetail(await api.get<OrderDetailResponse>(`/orders/${encodeURIComponent(orderNo)}`));
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : String(err));
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const orders = data?.orders ?? [];
  const anomaly = data?.anomaly_summary ?? null;
  const anomalies: OrderAnomalyRow[] = anomaly?.anomalies ?? [];

  return (
    <div>
      <PageHeader
        title="订单与物流"
        description="订单与履约只读视图：所有金额、币种、异常判定均来自后端确定性计算（finance_service / commerce_service），页面不做任何推算"
        actions={
          <Button variant="secondary" onClick={() => void load()} loading={loading}>
            <RefreshCw className="h-3.5 w-3.5" /> 刷新
          </Button>
        }
      />

      <ErrorBanner message={error} />

      {loading ? (
        <Card>
          <Spinner label="加载订单…" />
        </Card>
      ) : (
        <>
          <div className="mb-4 grid gap-3 sm:grid-cols-3">
            <StatCard
              label="扫描订单数（total_scanned）"
              value={num(anomaly?.total_scanned ?? 0)}
              sub="后端 detect_order_anomalies 实际扫描条数"
              icon={<Package className="h-4 w-4" />}
            />
            <StatCard
              label="异常订单数（anomaly_count）"
              value={num(anomaly?.anomaly_count ?? 0)}
              tone={(anomaly?.anomaly_count ?? 0) > 0 ? "bad" : "good"}
              sub="anomaly_flag 命中或付款超 SLA 未发货"
              icon={<AlertTriangle className="h-4 w-4" />}
            />
            <StatCard
              label="列表订单数"
              value={num(orders.length)}
              sub="GET /orders 返回（最多 100 条）"
              icon={<Truck className="h-4 w-4" />}
            />
          </div>

          <Card className="mb-4">
            <CardHeader title={`异常汇总 anomaly_summary（${anomalies.length}）`} />
            {anomalies.length === 0 ? (
              <CardBody>
                <EmptyState title="当前无异常订单" hint="后端对全部订单做 anomaly_flag 与 48 小时发货 SLA 检查，均未命中。" />
              </CardBody>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full">
                  <thead className="bg-slate-50">
                    <tr>
                      <th className="th">订单号</th>
                      <th className="th">订单状态</th>
                      <th className="th">异常原因</th>
                      <th className="th">严重级</th>
                      <th className="th text-right">金额</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {anomalies.map((a) => (
                      <tr key={`${a.order_no}-${a.reason}`}>
                        <td className="td font-mono text-xs">
                          <button className="hover:text-brand-700 hover:underline" onClick={() => void openDetail(a.order_no)}>
                            {a.order_no}
                          </button>
                        </td>
                        <td className="td">
                          <Badge value={a.status} />
                        </td>
                        <td className="td text-xs text-slate-600">{a.reason}</td>
                        <td className="td">
                          <Badge value={a.severity} />
                        </td>
                        <td className="td text-right tabular-nums">{money(a.gross_amount, a.currency)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card>
            <CardHeader title={`订单列表（${orders.length}）`} extra={<span className="text-xs text-slate-400">GET /orders</span>} />
            {orders.length === 0 ? (
              <CardBody>
                <EmptyState title="暂无订单" hint="当前租户下没有订单记录；数据可能来自模拟数据源或尚未导入。" />
              </CardBody>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full">
                  <thead className="bg-slate-50">
                    <tr>
                      <th className="th">订单号</th>
                      <th className="th">平台</th>
                      <th className="th">客户</th>
                      <th className="th">状态</th>
                      <th className="th text-right">金额</th>
                      <th className="th text-right">退款</th>
                      <th className="th">物流</th>
                      <th className="th">数据来源</th>
                      <th className="th">下单时间</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {orders.map((o: OrderRow) => (
                      <tr
                        key={o.id}
                        className="cursor-pointer hover:bg-slate-50/60"
                        onClick={() => void openDetail(o.order_no)}
                      >
                        <td className="td font-mono text-xs">
                          <span className="text-brand-700">{o.order_no}</span>
                          {o.anomaly_flag ? (
                            <span className="ml-1 rounded bg-rose-50 px-1 text-[11px] text-rose-600">{o.anomaly_flag}</span>
                          ) : null}
                        </td>
                        <td className="td text-xs">{o.platform}</td>
                        <td className="td text-xs">
                          {o.customer_name}
                          <span className="ml-1 text-slate-400">{o.customer_country}</span>
                        </td>
                        <td className="td">
                          <Badge value={o.status} />
                        </td>
                        <td className="td text-right tabular-nums">{money(o.gross_amount, o.currency)}</td>
                        <td className="td text-right tabular-nums text-slate-500">
                          {o.refund_amount ? money(o.refund_amount, o.currency) : "—"}
                        </td>
                        <td className="td text-xs text-slate-500">
                          {o.carrier ? (
                            <>
                              {o.carrier}
                              <br />
                              <span className="font-mono">{o.tracking_no}</span>
                              {o.shipment_status ? <span className="ml-1 text-slate-400">({o.shipment_status})</span> : null}
                            </>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="td">
                          <Badge value={o.data_origin} />
                        </td>
                        <td className="td text-xs text-slate-500">{datetime(o.ordered_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}

      <Modal
        open={detailNo !== ""}
        title={detailNo ? `订单 ${detailNo}` : "订单详情"}
        onClose={() => {
          setDetailNo("");
          setDetail(null);
          setDetailError("");
        }}
        wide
      >
        {detailLoading ? (
          <Spinner label="加载订单明细…" />
        ) : detailError ? (
          <ErrorBanner message={detailError} />
        ) : detail ? (
          <OrderDetailView detail={detail} />
        ) : null}
      </Modal>
    </div>
  );
}

/* ------------------------------------------------------------------ */

function OrderDetailView({ detail }: { detail: OrderDetailResponse }) {
  const o = detail.order;
  const shipment: ShipmentDetail | null = detail.shipment;

  return (
    <div className="space-y-4 text-sm">
      <KeyValue
        items={[
          { label: "订单号", value: <span className="font-mono text-xs">{o.order_no}</span> },
          { label: "平台", value: o.platform },
          { label: "订单状态", value: <Badge value={o.status} /> },
          { label: "数据来源", value: <Badge value={o.data_origin} /> },
          { label: "客户", value: `${o.customer_name}（${o.customer_country}）` },
          { label: "下单时间", value: datetime(o.ordered_at) },
          { label: "订单金额", value: money(o.gross_amount, o.currency) },
          { label: "退款金额", value: money(o.refund_amount, o.currency) },
          { label: "平台佣金", value: money(o.platform_fee, o.currency) },
          { label: "运费", value: money(o.shipping_cost, o.currency) },
          { label: "货品成本", value: money(o.cogs_amount, o.currency) },
          { label: "异常标记", value: o.anomaly_flag ? <Badge value={o.anomaly_flag} /> : "—" },
        ]}
      />

      <div>
        <p className="mb-2 text-xs font-semibold text-slate-700">订单明细（{detail.items.length}）</p>
        {detail.items.length === 0 ? (
          <EmptyState title="无订单行" hint="后端 order_items 中没有该订单的商品行记录。" />
        ) : (
          <div className="overflow-x-auto rounded-lg border border-slate-200">
            <table className="min-w-full">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">SKU</th>
                  <th className="th">商品</th>
                  <th className="th text-right">数量</th>
                  <th className="th text-right">单价</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {detail.items.map((i: OrderItemRow) => (
                  <tr key={`${i.sku}-${i.product_title}`}>
                    <td className="td font-mono text-xs">{i.sku}</td>
                    <td className="td text-xs">{i.product_title}</td>
                    <td className="td text-right tabular-nums">{num(i.quantity)}</td>
                    <td className="td text-right tabular-nums">{money(i.unit_price, o.currency)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div>
        <p className="mb-2 text-xs font-semibold text-slate-700">物流与轨迹</p>
        {!shipment ? (
          <EmptyState title="无物流记录" hint="该订单在 shipments 表中没有承运信息（尚未发货或未回传面单）。" />
        ) : (
          <div className="space-y-3">
            <KeyValue
              items={[
                { label: "承运商", value: shipment.carrier },
                { label: "运单号", value: <span className="font-mono text-xs">{shipment.tracking_no}</span> },
                { label: "当前状态", value: <Badge value={shipment.current_status} /> },
                { label: "预计送达", value: shipment.estimated_delivery || "—" },
              ]}
            />
            {(shipment.events ?? []).length === 0 ? (
              <EmptyState title="暂无物流节点" hint="后端 events_json 为空，页面不补造任何节点。" />
            ) : (
              <ol className="space-y-0">
                {(shipment.events ?? []).map((ev, idx, arr) => (
                  <li key={idx} className="flex gap-3">
                    <div className="flex flex-col items-center">
                      <span
                        className={cn(
                          "mt-1.5 h-2 w-2 shrink-0 rounded-full",
                          idx === arr.length - 1 ? "bg-brand-600" : "bg-slate-300",
                        )}
                      />
                      {idx < arr.length - 1 ? <span className="w-px flex-1 bg-slate-200" /> : null}
                    </div>
                    <div className="pb-3 text-xs">
                      <p className="text-slate-500">{datetime(ev.time)}</p>
                      <p className="font-medium text-slate-800">
                        {ev.location ?? "—"}
                        {ev.detail ? <span className="ml-2 font-normal text-slate-600">{ev.detail}</span> : null}
                      </p>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
