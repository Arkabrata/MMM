import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Download, Play, RotateCcw, Save } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type AllocationRow, type Bound, type OptimizeRequest, type Plan } from "../api";
import { AllocationChart, ResponseCurvesChart } from "../components/charts";
import { Alert, Button, Card, ErrorMessage, Field, inputClass, PageHeader, Spinner, Stat, Table, Td, Th } from "../components/ui";
import { money, ratio, runLabel, signed, signedPct } from "../format";

type Goal = OptimizeRequest["goal"];

const GOALS: { value: Goal; label: string; help: string }[] = [
  { value: "fixed", label: "Fixed budget", help: "Best split of a total budget" },
  { value: "target_roi", label: "Target ROI", help: "Spend while overall ROI stays above a target" },
  { value: "target_mroi", label: "Target mROI", help: "Spend while the next unit (marginal ROI) still returns enough" },
];

export function allocationCsv(rows: AllocationRow[]): string {
  const cols: (keyof AllocationRow)[] = ["channel", "current_spend", "optimal_spend", "spend_change", "spend_change_pct", "current_roi", "optimal_roi", "optimal_marginal_roi"];
  return [cols.join(","), ...rows.map((r) => cols.map((c) => r[c]).join(","))].join("\n");
}

function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  URL.revokeObjectURL(url);
}

function PercentInput({ value, onChange, max }: { value: number; onChange: (v: number) => void; max?: number }) {
  return (
    <div className="relative w-20">
      <input
        type="number"
        min={0}
        max={max}
        step={5}
        value={Math.round(value * 100)}
        onChange={(e) => onChange(Math.max(0, Math.min(max ?? 1000, Number(e.target.value))) / 100)}
        className={clsx(inputClass, "py-1 pr-7 text-right")}
      />
      <span className="pointer-events-none absolute top-1/2 right-2.5 -translate-y-1/2 text-xs text-slate-400">%</span>
    </div>
  );
}

export function OptimiserPage() {
  const { runId = "" } = useParams();
  const queryClient = useQueryClient();
  const run = useQuery({ queryKey: ["run", runId], queryFn: () => api.run(runId) });

  const channels = useMemo(() => run.data?.channel_table.filter((c) => c.channel !== "All Channels") ?? [], [run.data]);
  const historical = channels.reduce((s, c) => s + c.spend, 0);

  const [goal, setGoal] = useState<Goal>("fixed");
  const [budget, setBudget] = useState<number | null>(null);
  const [target, setTarget] = useState<number>(2);
  const [defaults, setDefaults] = useState<Bound>({ max_cut: 0.3, max_increase: 0.3 });
  const [overrides, setOverrides] = useState<Record<string, Bound>>({});
  const [plan, setPlan] = useState<Plan | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  const request: OptimizeRequest = {
    goal,
    budget: goal === "fixed" ? (budget ?? historical) : null,
    target: goal === "fixed" ? null : target,
    default_bounds: defaults,
    channel_bounds: overrides,
  };

  const optimise = useMutation({
    mutationFn: (body: OptimizeRequest) => api.optimize(runId, body),
    onSuccess: (p) => {
      setPlan(p);
      setSaved(null);
    },
  });
  const save = useMutation({
    mutationFn: () => api.saveOptimisation(runId, request),
    onSuccess: (res) => {
      setSaved(res.name);
      queryClient.invalidateQueries({ queryKey: ["run", runId] });
    },
  });

  // Run the default scenario once the run has loaded, so the page opens with an answer.
  useEffect(() => {
    if (run.data && !plan && !optimise.isPending && !optimise.isError) {
      optimise.mutate({ ...request, budget: historical });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run.data]);

  if (run.isLoading) return <Spinner label="Loading run…" />;
  if (run.error) return <ErrorMessage error={run.error} />;
  const r = run.data!;
  const t = plan?.totals;
  const profitChange = t ? t.optimal_outcome - t.optimal_budget - (t.current_outcome - t.current_budget) : 0;
  const bound = (ch: string) => overrides[ch] ?? defaults;

  return (
    <>
      <PageHeader
        eyebrow={
          <>
            <Link to="/" className="hover:text-slate-700">Runs</Link> /{" "}
            <Link to={`/runs/${r.id}`} className="hover:text-slate-700">{runLabel(r.id)}</Link>
          </>
        }
        title="Budget optimiser"
        subtitle="Re-split spend across channels to maximise incremental outcome, within limits you set."
      />

      {(r.quick || !r.converged) && (
        <div className="mb-6">
          <Alert tone="warning" title={r.quick ? "Quick test run" : "Unconverged model"}>
            Recommendations from this run are not reliable. Use a converged full fit for decisions.
          </Alert>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[360px_minmax(0,1fr)]">
        <div className="space-y-6">
          <Card title="Scenario">
            <div className="space-y-5">
              <div className="grid grid-cols-3 gap-1 rounded-lg bg-slate-100 p-1" role="tablist">
                {GOALS.map((g) => (
                  <button
                    key={g.value}
                    role="tab"
                    aria-selected={goal === g.value}
                    title={g.help}
                    onClick={() => setGoal(g.value)}
                    className={clsx(
                      "rounded-md px-2 py-1.5 text-xs font-medium transition",
                      goal === g.value ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-700",
                    )}
                  >
                    {g.label}
                  </button>
                ))}
              </div>
              <p className="-mt-2 text-xs text-slate-500">{GOALS.find((g) => g.value === goal)?.help}.</p>

              {goal === "fixed" ? (
                <Field label="Total budget" hint={`Historical spend: ${money(historical)}`} htmlFor="budget">
                  <input
                    id="budget"
                    type="number"
                    min={1}
                    className={inputClass}
                    value={Math.round(budget ?? historical)}
                    onChange={(e) => setBudget(Number(e.target.value) || null)}
                  />
                </Field>
              ) : (
                <Field label={goal === "target_roi" ? "Minimum overall ROI" : "Minimum marginal ROI"} hint={goal === "target_mroi" ? "1.0 = keep spending while the next unit still pays for itself" : undefined} htmlFor="target">
                  <input id="target" type="number" step={0.1} min={0.1} className={inputClass} value={target} onChange={(e) => setTarget(Number(e.target.value))} />
                </Field>
              )}

              <div className="grid grid-cols-2 gap-3">
                <Field label="Max cut">
                  <PercentInput value={defaults.max_cut} max={100} onChange={(v) => setDefaults({ ...defaults, max_cut: v })} />
                </Field>
                <Field label="Max increase">
                  <PercentInput value={defaults.max_increase} onChange={(v) => setDefaults({ ...defaults, max_increase: v })} />
                </Field>
              </div>

              <Button variant="primary" className="w-full" loading={optimise.isPending} icon={<Play className="size-4" />} onClick={() => optimise.mutate(request)}>
                Optimise
              </Button>
            </div>
          </Card>

          <Card
            title="Per-channel limits"
            description="Override the limits for individual channels"
            actions={
              Object.keys(overrides).length > 0 && (
                <Button size="sm" variant="ghost" icon={<RotateCcw className="size-3.5" />} onClick={() => setOverrides({})}>
                  Reset
                </Button>
              )
            }
            padded={false}
          >
            <Table>
              <thead className="bg-slate-50">
                <tr>
                  <Th>Channel</Th>
                  <Th align="right">Max cut</Th>
                  <Th align="right">Max increase</Th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {channels.map((c) => (
                  <tr key={c.channel} className={overrides[c.channel] ? "bg-brand-50/40" : undefined}>
                    <Td className="font-medium">
                      {c.channel}
                      <div className="text-xs font-normal text-slate-400">{money(c.spend)}</div>
                    </Td>
                    <Td align="right">
                      <div className="flex justify-end">
                        <PercentInput value={bound(c.channel).max_cut} max={100} onChange={(v) => setOverrides({ ...overrides, [c.channel]: { ...bound(c.channel), max_cut: v } })} />
                      </div>
                    </Td>
                    <Td align="right">
                      <div className="flex justify-end">
                        <PercentInput value={bound(c.channel).max_increase} onChange={(v) => setOverrides({ ...overrides, [c.channel]: { ...bound(c.channel), max_increase: v } })} />
                      </div>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </Card>
        </div>

        <div className="min-w-0 space-y-6">
          {optimise.error && <ErrorMessage error={optimise.error} />}
          {!plan && optimise.isPending && <Card><Spinner label="Optimising… the first run of a session also loads the model, which takes about 15 seconds." /></Card>}
          {plan && t && (
            <>
              <div className={clsx("grid grid-cols-2 gap-4 2xl:grid-cols-4", optimise.isPending && "opacity-60")}>
                <Stat label="Budget" value={money(t.optimal_budget)} delta={`${signed(t.optimal_budget - t.current_budget)} vs current`} />
                <Stat label="Incremental outcome" value={money(t.optimal_outcome)} delta={`${signedPct(t.outcome_change_pct)} (${signed(t.outcome_change)})`} deltaTone={t.outcome_change >= 0 ? "up" : "down"} />
                <Stat label="Media ROI" value={ratio(t.optimal_roi)} delta={`was ${ratio(t.current_roi)}`} deltaTone={t.optimal_roi >= t.current_roi ? "up" : "down"} />
                <Stat label="Profit (outcome − spend)" value={money(t.optimal_outcome - t.optimal_budget)} delta={`${signed(profitChange)} vs current`} deltaTone={profitChange >= 0 ? "up" : "down"} />
              </div>
              <p className="-mt-3 text-xs text-slate-500">
                {t.scenario[0].toUpperCase() + t.scenario.slice(1)}, evaluated over {t.start_date} to {t.end_date}. "Current" is the historical split scaled to the same budget.
              </p>

              <div className="grid gap-6 2xl:grid-cols-2">
                <Card title="Current vs optimised spend">
                  <AllocationChart rows={plan.allocation} />
                </Card>
                <Card title="Response curves" description="Incremental outcome vs spend. Circles: current; diamonds: optimised; shaded: 94% interval.">
                  <ResponseCurvesChart curves={plan.response_curves} allocation={plan.allocation} />
                </Card>
              </div>

              <Card
                title="Recommended allocation"
                padded={false}
                actions={
                  <div className="flex gap-2">
                    <Button size="sm" icon={<Download className="size-3.5" />} onClick={() => download(`allocation_${r.id}.csv`, allocationCsv(plan.allocation))}>
                      CSV
                    </Button>
                    <Button size="sm" variant="primary" loading={save.isPending} icon={<Save className="size-3.5" />} onClick={() => save.mutate()}>
                      Save to run
                    </Button>
                  </div>
                }
              >
                {saved && (
                  <div className="px-4 pt-3">
                    <Alert tone="success">Saved as {saved}, with charts and Meridian's optimisation report, in the run folder.</Alert>
                  </div>
                )}
                {save.error && (
                  <div className="px-4 pt-3">
                    <ErrorMessage error={save.error} />
                  </div>
                )}
                <Table>
                  <thead className="bg-slate-50">
                    <tr>
                      <Th>Channel</Th>
                      <Th align="right">Current</Th>
                      <Th align="right">Optimised</Th>
                      <Th align="right">Change</Th>
                      <Th align="right">ROI now → after</Th>
                      <Th align="right">mROI after</Th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {plan.allocation.map((a) => {
                      const tol = Math.max(1, a.current_spend * 0.002); // Meridian rounds spend to a grid
                      const atLimit = Math.abs(a.optimal_spend - a.min_allowed_spend) <= tol || Math.abs(a.optimal_spend - a.max_allowed_spend) <= tol;
                      return (
                        <tr key={a.channel}>
                          <Td className="font-medium">{a.channel}</Td>
                          <Td align="right">{money(a.current_spend)}</Td>
                          <Td align="right" className="font-medium">{money(a.optimal_spend)}</Td>
                          <Td align="right">
                            <span className={a.spend_change >= 0 ? "text-emerald-700" : "text-red-700"}>{signedPct(a.spend_change_pct, 0)}</span>
                            {atLimit && <span className="ml-1.5 rounded bg-slate-100 px-1 py-0.5 text-[10px] text-slate-500">at limit</span>}
                          </Td>
                          <Td align="right">
                            {ratio(a.current_roi)} → <span className="font-medium">{ratio(a.optimal_roi)}</span>
                          </Td>
                          <Td align="right">{ratio(a.optimal_marginal_roi)}</Td>
                        </tr>
                      );
                    })}
                  </tbody>
                </Table>
                <p className="border-t border-slate-100 px-4 py-2.5 text-xs text-slate-500">
                  Each channel keeps its historical weekly pattern and cost per unit; only its total changes. Channels "at limit" would move further if allowed.
                </p>
              </Card>
            </>
          )}
        </div>
      </div>
    </>
  );
}
