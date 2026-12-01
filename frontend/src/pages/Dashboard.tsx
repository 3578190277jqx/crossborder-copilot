import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { BarChart, LineChart } from "echarts/charts";
import { GridComponent, LegendComponent, TooltipComponent } from "echarts/components";
import { init, use } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { AlertTriangle, ArrowUpRight, Boxes, ClipboardCheck, DollarSign, Percent, ShoppingCart } from "lucide-react";
import { api } from "../lib/api";
import type { DashboardSummary } from "../lib/types";
import { money, num, pct, relativeTime, statusLabel } from "../lib/format";
import { Badge, Card, CardBody, CardHeader, ErrorBanner, PageHeader, Spinner, StatCard } from "../components/ui";

use([BarChart, LineChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer]);

export function DashboardPage() {
  const [data, setData] = useState<DashboardSummary | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const chartRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .get<DashboardSummary>("/dashboard/summary")
      .then((res) => {
        if (alive) setData(res);
      })
      .catch((err: unknown) => {
        if (alive) setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  const trend = useMemo(() => data?.trend_7d ?? [], [data]);

  useEffect(() => {
    if (!chartRef.current || trend.length === 0) return;
    const chart = init(chartRef.current);
    chart.setOption({
      grid: { left: 48, right: 24, top: 32, bottom: 28 },
      tooltip: { trigger: "axis" },
      legend: { data: ["销售额", "毛利", "订单数"], top: 0, textStyle: { fontSize: 11, color: "#64748b" } },
      xAxis: {
        type: "category",
        data: trend.map((t) => t.date.slice(5)),
        axisLabel: { fontSize: 11, color: "#94a3b8" },
        axisLine: { lineStyle: { color: "#e2e8f0" } },
      },
      yAxis: [
        {
          type: "value",
          axisLabel: { fontSize: 11, color: "#94a3b8" },
          splitLine: { lineStyle: { color: "#f1f5f9" } },
        },
        { type: "value", axisLabel: { show: false }, splitLine: { show: false } },
      ],
      series: [
        {
          name: "销售额",
          type: "line",
          smooth: true,
          data: trend.map((t) => t.gross_revenue),
          itemStyle: { color: "#2563eb" },
          areaStyle: { color: "rgba(37,99,235,0.08)" },
        },
        {
          name: "毛利",
          type: "line",
          smooth: true,
          data: trend.map((t) => t.gross_profit),
          itemStyle: { color: "#10b981" },
        },
        {
          name: "订单数",
          type: "bar",
          yAxisIndex: 1,
          barWidth: 12,
          data: trend.map((t) => t.order_count),
          itemStyle: { color: "rgba(148,163,184,0.35)" },
        },
      ],
    });
    const onResize = () => chart.resize();
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      chart.dispose();
    };
  }, [trend]);

  if (loading) return <Spinner label="正在加载经营总览…" />;
  if (error) return <ErrorBanner message={error} />;
  if (!data) return <ErrorBanner message="未获取到总览数据" />;

  const today = data.today;
  const counts = data.counts;

  return (
    <div>
      <PageHeader
        title="经营总览"
        description={`${today.report_date} · 基准币种 ${data.base_currency} · 数据来源 ${today.data_origins.map((o) => (o === "none" ? "今日暂无订单" : statusLabel(o))).join(", ")}`}
        actions={
          <div className="flex items-center gap-2 text-xs text-slate-500">
            <Badge value={data.data_mode} />
            <span>近 7 日对比已计算</span>
          </div>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 xl:grid-cols-6">
        <StatCard
          label="今日销售额"
          value={money(today.gross_revenue, data.base_currency)}
          sub={`较前 7 日均值 ${today.revenue_vs_7d_pct >= 0 ? "+" : ""}${today.revenue_vs_7d_pct.toFixed(1)}%`}
          tone="default"
          icon={<DollarSign className="h-4 w-4" />}
        />
        <StatCard
          label="毛利 / 毛利率"
          value={money(today.gross_profit, data.base_currency)}
          sub={`毛利率 ${pct(today.gross_margin_pct)}`}
          tone={today.gross_profit >= 0 ? "good" : "bad"}
          icon={<Percent className="h-4 w-4" />}
        />
        <StatCard
          label="订单数"
          value={num(today.order_count)}
          sub={`客单价 ${money(today.avg_order_value, data.base_currency)}`}
          icon={<ShoppingCart className="h-4 w-4" />}
        />
        <StatCard
          label="退款率"
          value={pct(today.refund_rate_pct)}
          sub={`退款 ${money(today.refund_amount, data.base_currency)} · ${today.refunded_order_count} 单`}
          tone={today.refund_rate_pct > 10 ? "bad" : "default"}
        />
        <StatCard
          label="待审批"
          value={num(counts.pending_approvals)}
          sub="上架 / 退款建议门禁"
          tone={counts.pending_approvals > 0 ? "warn" : "default"}
          icon={<ClipboardCheck className="h-4 w-4" />}
        />
        <StatCard
          label="库存预警 SKU"
          value={num(counts.inventory_alerts)}
          sub={`在库商品 ${num(counts.total_products)} 个`}
          tone={counts.inventory_alerts > 0 ? "warn" : "default"}
          icon={<Boxes className="h-4 w-4" />}
        />
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card className="min-w-0 xl:col-span-2">
          <CardHeader title="近 7 日销售与毛利趋势" extra={<span className="text-xs text-slate-400">确定性财务引擎计算</span>} />
          <CardBody>
            <div ref={chartRef} className="h-64 w-full" />
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title="异常与待办"
            extra={
              <Link to="/approvals" className="flex items-center gap-1 text-xs text-brand-600 hover:underline">
                审批中心 <ArrowUpRight className="h-3 w-3" />
              </Link>
            }
          />
          <CardBody className="space-y-3">
            {today.anomalies.length === 0 ? (
              <p className="text-sm text-slate-400">今日未检测到经营异常。</p>
            ) : (
              today.anomalies.map((a) => (
                <div key={a.code} className="flex gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                  <div>
                    <p className="text-xs font-medium text-amber-800">{statusLabel(a.severity)} · {a.code}</p>
                    <p className="text-xs text-amber-700">{a.message}</p>
                  </div>
                </div>
              ))
            )}
            <div className="rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-600">
              <p>
                LLM 用量：{num(data.llm_usage.total_tokens)} tokens · 成本 {money(data.llm_usage.total_cost_usd)}
              </p>
              <p className="mt-1">
                工作流运行 {num(counts.workflow_runs_total)} 次 · 成功率 {pct(counts.workflow_success_rate_pct)}
              </p>
            </div>
          </CardBody>
        </Card>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card className="min-w-0">
          <CardHeader title="今日 TOP SKU" extra={<Link to="/products" className="text-xs text-brand-600 hover:underline">商品管理</Link>} />
          <div className="overflow-x-auto">
            <table className="min-w-full">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">SKU</th>
                  <th className="th">商品</th>
                  <th className="th text-right">销量</th>
                  <th className="th text-right">销售额</th>
                  <th className="th text-right">成本</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {today.top_skus.length === 0 ? (
                  <tr>
                    <td className="td text-slate-400" colSpan={5}>
                      今日暂无成交明细
                    </td>
                  </tr>
                ) : (
                  today.top_skus.map((s) => (
                    <tr key={s.sku}>
                      <td className="td whitespace-nowrap font-mono text-xs">{s.sku}</td>
                      <td className="td">{s.product_title}</td>
                      <td className="td text-right tabular-nums">{num(s.units)}</td>
                      <td className="td text-right tabular-nums">{money(s.revenue, data.base_currency)}</td>
                      <td className="td text-right tabular-nums">{money(s.cogs, data.base_currency)}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </Card>

        <Card className="min-w-0">
          <CardHeader title="库存预警" extra={<span className="text-xs text-slate-400">低于安全库存</span>} />
          <div className="overflow-x-auto">
            <table className="min-w-full">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">SKU</th>
                  <th className="th">标题</th>
                  <th className="th text-right">在库</th>
                  <th className="th text-right">安全线</th>
                  <th className="th">级别</th>
                  <th className="th text-right">建议补货</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.inventory_alerts.length === 0 ? (
                  <tr>
                    <td className="td text-slate-400" colSpan={6}>
                      无低于安全库存的 SKU
                    </td>
                  </tr>
                ) : (
                  data.inventory_alerts.map((row) => (
                    <tr key={row.sku}>
                      <td className="td whitespace-nowrap font-mono text-xs">{row.sku}</td>
                      <td className="td max-w-[14rem] truncate" title={row.title}>
                        {row.title}
                      </td>
                      <td className="td text-right tabular-nums">{num(row.stock_qty)}</td>
                      <td className="td text-right tabular-nums">{num(row.safety_stock)}</td>
                      <td className="td">
                        <Badge value={row.severity} />
                      </td>
                      <td className="td text-right tabular-nums">{num(row.recommended_reorder_qty)}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </Card>
      </div>

      {data.recent_traces.length > 0 ? (
        <Card className="mt-4">
          <CardHeader title="最近 Agent 执行" extra={<Link to="/traces" className="text-xs text-brand-600 hover:underline">执行追踪</Link>} />
          <CardBody className="space-y-2">
            {data.recent_traces.slice(0, 5).map((t) => (
              <div key={String(t.trace_id ?? t.id)} className="flex items-center justify-between rounded-lg border border-slate-100 px-3 py-2 text-sm">
                <span className="font-mono text-xs text-slate-500">{String(t.trace_id ?? t.id)}</span>
                <span className="text-slate-600">{statusLabel(String(t.task_type ?? t.intent ?? ""))}</span>
                <Badge value={String(t.status ?? "")} />
                <span className="text-xs text-slate-400">{relativeTime(String(t.created_at ?? ""))}</span>
              </div>
            ))}
          </CardBody>
        </Card>
      ) : null}
    </div>
  );
}
