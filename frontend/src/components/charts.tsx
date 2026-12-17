// Charts built on Recharts, styled consistently.
import {
  Area,
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  ErrorBar,
  Legend,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { AllocationRow, ChannelRow, CurvePoint, FitRow } from "../api";
import { channelColor, compact, money, ratio } from "../format";

const AXIS = { fontSize: 11, fill: "#64748b" };
const GRID = "#e2e8f0";

function TooltipBox({ title, rows }: { title: string; rows: { label: string; value: string; color?: string }[] }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-lg">
      <div className="mb-1 font-medium text-slate-900">{title}</div>
      {rows.map((r) => (
        <div key={r.label} className="flex items-center justify-between gap-4">
          <span className="flex items-center gap-1.5 text-slate-500">
            {r.color && <span className="size-2 rounded-full" style={{ background: r.color }} />}
            {r.label}
          </span>
          <span className="font-medium text-slate-900 tabular-nums">{r.value}</span>
        </div>
      ))}
    </div>
  );
}

export function FitChart({ data }: { data: FitRow[] }) {
  const rows = data.map((d) => ({ ...d, band: [d.predicted_ci_lower, d.predicted_ci_upper] as [number, number] }));
  return (
    <ResponsiveContainer width="100%" height={320}>
      <ComposedChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis
          dataKey="date"
          tick={AXIS}
          tickLine={false}
          axisLine={{ stroke: GRID }}
          minTickGap={40}
          tickFormatter={(d: string) => new Date(d).toLocaleDateString("en-GB", { month: "short", year: "2-digit" })}
        />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} tickFormatter={compact} width={48} />
        <Tooltip
          content={({ active, payload }) => {
            if (!active || !payload?.length) return null;
            const d = payload[0].payload as FitRow;
            return (
              <TooltipBox
                title={new Date(d.date).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}
                rows={[
                  { label: "Actual", value: money(d.actual), color: "#f59e0b" },
                  { label: "Predicted", value: money(d.predicted), color: "#4f46e5" },
                  { label: "Baseline", value: money(d.baseline), color: "#10b981" },
                ]}
              />
            );
          }}
        />
        <Legend verticalAlign="top" align="right" iconType="plainline" wrapperStyle={{ fontSize: 12, paddingBottom: 8 }} />
        <Area dataKey="band" name="94% interval" stroke="none" fill="#4f46e5" fillOpacity={0.12} legendType="none" isAnimationActive={false} />
        <Line dataKey="baseline" name="Baseline (no media)" stroke="#10b981" strokeDasharray="5 4" dot={false} strokeWidth={1.5} isAnimationActive={false} />
        <Line dataKey="predicted" name="Predicted" stroke="#4f46e5" dot={false} strokeWidth={1.8} isAnimationActive={false} />
        <Line dataKey="actual" name="Actual" stroke="#f59e0b" dot={false} strokeWidth={1.5} isAnimationActive={false} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

export function RoiChart({ rows }: { rows: ChannelRow[] }) {
  const channels = rows.map((r) => r.channel);
  const data = [...rows]
    .sort((a, b) => b.roi_mean - a.roi_mean)
    .map((r) => ({ ...r, err: [r.roi_mean - r.roi_ci_lower, r.roi_ci_upper - r.roi_mean] }));
  return (
    <ResponsiveContainer width="100%" height={Math.max(160, 48 * data.length + 40)}>
      <BarChart data={data} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 4 }}>
        <CartesianGrid stroke={GRID} horizontal={false} />
        <XAxis type="number" tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} />
        <YAxis type="category" dataKey="channel" tick={{ ...AXIS, fill: "#334155" }} tickLine={false} axisLine={false} width={110} />
        <Tooltip
          cursor={{ fill: "#f1f5f9" }}
          content={({ active, payload }) => {
            if (!active || !payload?.length) return null;
            const r = payload[0].payload as ChannelRow;
            return (
              <TooltipBox
                title={r.channel}
                rows={[
                  { label: "ROI", value: ratio(r.roi_mean) },
                  { label: "94% interval", value: `${ratio(r.roi_ci_lower)} – ${ratio(r.roi_ci_upper)}` },
                  { label: "Marginal ROI", value: ratio(r.marginal_roi) },
                ]}
              />
            );
          }}
        />
        <ReferenceLine x={1} stroke="#94a3b8" strokeDasharray="3 3" label={{ value: "break-even", position: "top", fontSize: 10, fill: "#94a3b8" }} />
        <Bar
          dataKey="roi_mean"
          radius={[0, 4, 4, 0]}
          barSize={22}
          isAnimationActive={false}
          shape={(props: { x?: number; y?: number; width?: number; height?: number; payload?: ChannelRow }) => (
            <rect
              x={props.x}
              y={props.y}
              width={props.width}
              height={props.height}
              rx={4}
              fill={channelColor(props.payload?.channel ?? "", channels)}
              fillOpacity={0.85}
            />
          )}
        >
          <ErrorBar dataKey="err" width={6} strokeWidth={1.5} stroke="#334155" direction="x" />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

export function AllocationChart({ rows }: { rows: AllocationRow[] }) {
  return (
    <ResponsiveContainer width="100%" height={320}>
      <BarChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 0 }} barGap={4}>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey="channel" tick={{ ...AXIS, fill: "#334155" }} tickLine={false} axisLine={{ stroke: GRID }} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} tickFormatter={compact} width={48} />
        <Tooltip
          cursor={{ fill: "#f1f5f9" }}
          content={({ active, payload }) => {
            if (!active || !payload?.length) return null;
            const r = payload[0].payload as AllocationRow;
            return (
              <TooltipBox
                title={r.channel}
                rows={[
                  { label: "Current", value: money(r.current_spend), color: "#cbd5e1" },
                  { label: "Optimised", value: money(r.optimal_spend), color: "#4f46e5" },
                  { label: "Change", value: `${r.spend_change_pct >= 0 ? "+" : ""}${(r.spend_change_pct * 100).toFixed(0)}%` },
                ]}
              />
            );
          }}
        />
        <Legend verticalAlign="top" align="right" wrapperStyle={{ fontSize: 12, paddingBottom: 8 }} />
        <Bar dataKey="current_spend" name="Current" fill="#cbd5e1" radius={[4, 4, 0, 0]} isAnimationActive={false} />
        <Bar dataKey="optimal_spend" name="Optimised" fill="#4f46e5" radius={[4, 4, 0, 0]} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function ResponseCurvesChart({ curves, allocation }: { curves: CurvePoint[]; allocation: AllocationRow[] }) {
  const channels = allocation.map((a) => a.channel);
  const byChannel = channels.map((ch) => ({
    channel: ch,
    color: channelColor(ch, channels),
    points: curves.filter((c) => c.channel === ch).map((c) => ({ ...c, band: [c.ci_lo, c.ci_hi] as [number, number] })),
    row: allocation.find((a) => a.channel === ch)!,
  }));
  return (
    <ResponsiveContainer width="100%" height={320}>
      <ComposedChart margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
        <CartesianGrid stroke={GRID} />
        <XAxis type="number" dataKey="spend" tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }} tickFormatter={compact} name="Spend" />
        <YAxis type="number" tick={AXIS} tickLine={false} axisLine={false} tickFormatter={compact} width={52} />
        <Tooltip
          content={({ active, payload }) => {
            if (!active || !payload?.length) return null;
            const p = payload[0].payload as CurvePoint & { plan?: string };
            return (
              <TooltipBox
                title={`${p.channel}${p.plan ? ` · ${p.plan}` : ""}`}
                rows={[
                  { label: "Spend", value: money(p.spend) },
                  { label: "Incremental outcome", value: money(p.outcome) },
                ]}
              />
            );
          }}
        />
        <Legend verticalAlign="top" align="right" wrapperStyle={{ fontSize: 12, paddingBottom: 8 }} />
        {byChannel.map((c) => (
          <Area key={`${c.channel}-band`} data={c.points} dataKey="band" stroke="none" fill={c.color} fillOpacity={0.12} legendType="none" isAnimationActive={false} />
        ))}
        {byChannel.map((c) => (
          <Line key={c.channel} data={c.points} dataKey="outcome" name={c.channel} stroke={c.color} strokeWidth={2} dot={false} isAnimationActive={false} />
        ))}
        {byChannel.map((c) => (
          <Scatter
            key={`${c.channel}-pts`}
            data={[
              { channel: c.channel, plan: "current", spend: c.row.current_spend, outcome: c.row.current_outcome },
              { channel: c.channel, plan: "optimised", spend: c.row.optimal_spend, outcome: c.row.optimal_outcome },
            ]}
            dataKey="outcome"
            legendType="none"
            isAnimationActive={false}
            shape={(props: { cx?: number; cy?: number; payload?: { plan: string } }) =>
              props.payload?.plan === "current" ? (
                <circle cx={props.cx} cy={props.cy} r={6} fill="white" stroke={c.color} strokeWidth={2.5} />
              ) : (
                <rect x={(props.cx ?? 0) - 6} y={(props.cy ?? 0) - 6} width={12} height={12} transform={`rotate(45 ${props.cx} ${props.cy})`} fill={c.color} stroke="white" strokeWidth={1.5} />
              )
            }
          />
        ))}
      </ComposedChart>
    </ResponsiveContainer>
  );
}
