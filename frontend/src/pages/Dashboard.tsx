import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { LineChart } from "echarts/charts";
import { GridComponent, TooltipComponent } from "echarts/components";
import { init, use, type EChartsType } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import {
  Activity, AlertTriangle, ArrowRight, ArrowUpRight, Boxes, CalendarDays, ClipboardCheck, FileText,
  MessagesSquare, Sparkles,
} from "lucide-react";
import { api } from "../lib/api";
import type { DashboardSummary } from "../lib/types";
import { money, num, pct, relativeTime, statusLabel } from "../lib/format";
import { Badge, Card, CardHeader, ErrorBanner, Spinner } from "../components/ui";

use([LineChart, GridComponent, TooltipComponent, CanvasRenderer]);

const TREND_METRICS = [
  { id: "gross_revenue", label: "销售额" },
  { id: "gross_profit", label: "毛利" },
  { id: "order_count", label: "订单量" },
] as const;

type TrendMetric = (typeof TREND_METRICS)[number]["id"];

export function DashboardPage() {
  const [data, setData] = useState<DashboardSummary | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [metric, setMetric] = useState<TrendMetric>("gross_revenue");
  const chartRef = useRef<HTMLDivElement>(null);
  const chartInstance = useRef<EChartsType | null>(null);

  useEffect(() => {
    let active = true;
    api.get<DashboardSummary>("/dashboard/summary")
      .then((result) => { if (active) setData(result); })
      .catch((err: unknown) => { if (active) setError(err instanceof Error ? err.message : String(err)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const hasTrend = Boolean(data?.trend_7d.length);

  useEffect(() => {
    if (!hasTrend || !chartRef.current) return;
    const chart = init(chartRef.current);
    chartInstance.current = chart;
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(chartRef.current);
    return () => {
      observer.disconnect();
      chart.dispose();
      chartInstance.current = null;
    };
  }, [hasTrend]);

  useEffect(() => {
    if (!data || !chartInstance.current) return;
    const orders = metric === "order_count";
    const label = TREND_METRICS.find((entry) => entry.id === metric)?.label ?? "";
    const format = (value: number) => orders ? num(value) + " 单" : money(value, data.base_currency);
    chartInstance.current.setOption({
      grid: { left: 12, right: 16, top: 14, bottom: 8, containLabel: true },
      textStyle: { fontFamily: "IBM Plex Sans, system-ui, sans-serif", fontSize: 12 },
      animation: !window.matchMedia("(prefers-reduced-motion: reduce)").matches,
      animationDurationUpdate: 220,
      tooltip: {
        trigger: "axis",
        confine: true,
        valueFormatter: (value: unknown) => format(Number(value)),
        axisPointer: { lineStyle: { type: "dashed", color: "#82969f" } },
      },
      xAxis: {
        type: "category",
        boundaryGap: false,
        data: data.trend_7d.map((entry) => entry.date.slice(5)),
        axisTick: { show: false },
        axisLabel: { color: "#61717b", hideOverlap: true, margin: 13 },
        axisLine: { lineStyle: { color: "#dce5e9" } },
      },
      yAxis: {
        type: "value",
        splitNumber: 4,
        minInterval: orders ? 1 : 0,
        axisLabel: {
          color: "#61717b",
          formatter: orders ? (value: number) => num(value) : undefined,
        },
        splitLine: { lineStyle: { color: "#e9eff1" } },
      },
      series: [{
        name: label,
        type: "line",
        data: data.trend_7d.map((entry) => entry[metric]),
        symbol: "circle",
        symbolSize: 6,
        lineStyle: { width: 2.5, color: "#167285" },
        itemStyle: { color: "#167285", borderColor: "#ffffff", borderWidth: 1.5 },
      }],
    });
  }, [data, metric]);

  if (loading) return <Spinner label="正在加载经营总览…" />;
  if (error) return <ErrorBanner message={error} />;
  if (!data) return <ErrorBanner message="未获取到总览数据" />;

  const { today, counts, base_currency: currency } = data;
  const activeMetric = TREND_METRICS.find((entry) => entry.id === metric);
  const todaySource = today.data_origins.map((source) => source === "none" ? "暂无订单" : statusLabel(source)).join(" / ");
  const comparison = today.revenue_vs_7d_pct;
  const metricSummaries = {
    gross_revenue: {
      value: money(today.gross_revenue, currency),
      context: "较前 7 日均值 " + (comparison > 0 ? "+" : "") + pct(comparison, 1),
    },
    gross_profit: { value: money(today.gross_profit, currency), context: "毛利率 " + pct(today.gross_margin_pct, 1) },
    order_count: { value: num(today.order_count), context: "客单价 " + money(today.avg_order_value, currency) },
  };
  const queues = [
    { to: "/approvals", icon: ClipboardCheck, label: "待人工审批", count: counts.pending_approvals },
    { to: "#stock-alerts", icon: Boxes, label: "库存预警 SKU", count: counts.inventory_alerts },
    { to: "/support", icon: MessagesSquare, label: "进行中的客服会话", count: counts.open_cs_sessions },
  ];

  return (
    <div className="overview">
      <header className="overview-heading">
        <div>
          <p className="overview-date"><CalendarDays size={14} aria-hidden="true" /> <time dateTime={today.report_date}>{today.report_date} UTC</time><span aria-hidden="true">·</span>{currency} 基准</p>
          <h1>经营总览</h1>
        </div>
        <div className="overview-actions">
          <Link to="/reports" className="btn-secondary"><FileText size={16} aria-hidden="true" /> 经营报告</Link>
          <Link to="/agent" className="btn-primary"><Sparkles size={16} aria-hidden="true" /> 打开 Agent 工作台<ArrowUpRight size={15} aria-hidden="true" /></Link>
        </div>
      </header>

      <div className="overview-grid">
        <Card className="overview-trend min-w-0">
          <div className="overview-section-heading">
            <div><h2>近 7 日经营趋势</h2><p>今日指标{todaySource ? " · " + todaySource : ""}</p></div>
            <span className="overview-period">{data.trend_7d.length ? data.trend_7d[0].date.slice(5) + " — " + data.trend_7d[data.trend_7d.length - 1].date.slice(5) : "近 7 日"}</span>
          </div>
          <div className="overview-metrics" role="group" aria-label="趋势指标">
            {TREND_METRICS.map(({ id, label }) => (
              <button
                key={id}
                type="button"
                className="overview-metric"
                aria-pressed={metric === id}
                aria-controls={hasTrend ? "overview-chart" : undefined}
                onClick={() => setMetric(id)}
              >
                <span>{label}</span>
                <strong title={metricSummaries[id].value}>{metricSummaries[id].value}</strong>
                <small>{metricSummaries[id].context}</small>
              </button>
            ))}
          </div>
          {hasTrend ? (
            <div className="overview-chart-wrap">
              <div ref={chartRef} id="overview-chart" className="overview-chart" role="img" aria-label={"近 7 日" + activeMetric?.label + "趋势"} />
              <details className="overview-chart-values">
                <summary>查看趋势数据</summary>
                <table>
                  <thead><tr><th scope="col">日期</th><th scope="col">{activeMetric?.label}</th></tr></thead>
                  <tbody>{data.trend_7d.map((entry) => (
                    <tr key={entry.date}><td>{entry.date}</td><td>{metric === "order_count" ? num(entry[metric]) : money(entry[metric], currency)}</td></tr>
                  ))}</tbody>
                </table>
              </details>
            </div>
          ) : <p className="overview-empty">近 7 日暂无趋势数据</p>}
        </Card>

        <Card className="overview-queue">
          <div className="overview-section-heading">
            <h2>运营待办</h2>
            <ClipboardCheck size={20} strokeWidth={1.55} aria-hidden="true" />
          </div>
          <div className="overview-queue-list">
            {queues.map(({ to, icon: Icon, label, count }) => {
              const row = <><Icon size={17} strokeWidth={1.65} aria-hidden="true" /><span>{label}</span><strong>{num(count)}</strong><ArrowRight size={15} aria-hidden="true" /></>;
              return to.startsWith("#")
                ? <a key={to} href={to} className="overview-queue-row">{row}</a>
                : <Link key={to} to={to} className="overview-queue-row" data-attention={to === "/approvals" && count > 0 || undefined}>{row}</Link>;
            })}
          </div>
          <div className="overview-notice">
            <h3><AlertTriangle size={16} aria-hidden="true" /> 今日经营异常 <span>{today.anomalies.length}</span></h3>
            {today.anomalies.length ? (
              <ul>{today.anomalies.map((entry) => (
                <li key={entry.code}><Badge value={entry.severity} /> <span>{entry.message}</span></li>
              ))}</ul>
            ) : <p>今日未检测到经营异常</p>}
          </div>
        </Card>
      </div>

      <dl className="overview-facts">
        <div><dt>今日退款率</dt><dd>{pct(today.refund_rate_pct, 1)}</dd><small>{money(today.refund_amount, currency)} · {num(today.refunded_order_count)} 单退款</small></div>
        <div><dt>商品总数</dt><dd>{num(counts.total_products)}</dd><small>{num(counts.inventory_alerts)} 个 SKU 触发预警</small></div>
        <div><dt>工作流成功率</dt><dd>{counts.workflow_runs_total ? pct(counts.workflow_success_rate_pct, 1) : "—"}</dd><small>{counts.workflow_runs_total ? num(counts.workflow_runs_total) + " 次运行" : "暂无运行"}</small></div>
        <div><dt>模型用量</dt><dd>{num(data.llm_usage.total_tokens)} <span>tokens</span></dd><small>成本 {money(data.llm_usage.total_cost_usd)}</small></div>
      </dl>

      <div className="overview-tables">
        <Card className="min-w-0">
          <CardHeader title="今日畅销商品" extra={<Link to="/products" className="overview-link">商品管理 <ArrowUpRight size={15} aria-hidden="true" /></Link>} />
          <div className="overview-table-scroll" tabIndex={0} role="region" aria-label="今日畅销商品明细">
            <table className="min-w-full">
              <thead><tr><th className="th" scope="col">商品 / SKU</th><th className="th text-right" scope="col">销量</th><th className="th text-right" scope="col">销售额</th><th className="th text-right" scope="col">成本</th></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {today.top_skus.length ? today.top_skus.map((row) => (
                  <tr key={row.sku}>
                    <td className="td"><strong>{row.product_title}</strong><small className="overview-table-id">{row.sku}</small></td>
                    <td className="td text-right">{num(row.units)}</td>
                    <td className="td text-right">{money(row.revenue, currency)}</td>
                    <td className="td text-right">{money(row.cogs, currency)}</td>
                  </tr>
                )) : <tr><td className="td text-slate-500" colSpan={4}>今日暂无成交明细</td></tr>}
              </tbody>
            </table>
          </div>
        </Card>

        <section id="stock-alerts" className="card min-w-0">
          <CardHeader title="库存预警" extra={<span className="text-xs text-slate-500">低于安全库存</span>} />
          <div className="overview-table-scroll" tabIndex={0} role="region" aria-label="库存预警明细">
            <table className="min-w-full">
              <thead><tr><th className="th" scope="col">商品 / SKU</th><th className="th text-right" scope="col">在库</th><th className="th text-right" scope="col">安全线</th><th className="th" scope="col">级别</th><th className="th text-right" scope="col">建议补货</th></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {data.inventory_alerts.length ? data.inventory_alerts.map((row) => (
                  <tr key={row.sku}>
                    <td className="td"><strong>{row.title}</strong><small className="overview-table-id">{row.sku}</small></td>
                    <td className="td text-right">{num(row.stock_qty)}</td>
                    <td className="td text-right">{num(row.safety_stock)}</td>
                    <td className="td"><Badge value={row.severity} /></td>
                    <td className="td text-right">{num(row.recommended_reorder_qty)}</td>
                  </tr>
                )) : <tr><td className="td text-slate-500" colSpan={5}>无低于安全库存的 SKU</td></tr>}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      {data.recent_traces.length ? (
        <Card>
          <CardHeader title="最近 Agent 执行" extra={<Link to="/traces" className="overview-link">执行追踪 <ArrowUpRight size={15} aria-hidden="true" /></Link>} />
          <ul className="overview-traces">
            {data.recent_traces.slice(0, 5).map((record) => (
              <li key={String(record.trace_id ?? record.id)}>
                <Activity aria-hidden="true" size={16} strokeWidth={1.65} />
                <span><strong>{statusLabel(String(record.task_type ?? record.intent ?? ""))}</strong><small title={String(record.trace_id ?? record.id)}>{String(record.trace_id ?? record.id)}</small></span>
                <Badge value={String(record.status ?? "")} />
                <time>{relativeTime(String(record.created_at ?? ""))}</time>
              </li>
            ))}
          </ul>
        </Card>
      ) : null}
    </div>
  );
}
