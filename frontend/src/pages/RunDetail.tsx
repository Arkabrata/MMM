import { useQuery } from "@tanstack/react-query";
import { Download, ExternalLink, FlaskConical, Scale } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api";
import { FitChart, RoiChart } from "../components/charts";
import { Alert, Badge, Button, Card, ErrorMessage, PageHeader, Spinner, Stat, Table, Td, Th } from "../components/ui";
import { money, pct, ratio, runLabel, shortDate } from "../format";
import { StatusBadges } from "./Runs";

const FILE_LABELS: Record<string, string> = {
  "channels.csv": "Channel results (CSV)",
  "fit.csv": "Model fit (CSV)",
  "calibration.csv": "Calibration (CSV)",
  "convergence.csv": "Convergence (CSV)",
  "posterior.nc": "Posterior samples (NetCDF)",
};

export function RunDetailPage() {
  const { runId = "" } = useParams();
  const run = useQuery({ queryKey: ["run", runId], queryFn: () => api.run(runId) });

  if (run.isLoading) return <Spinner label="Loading run…" />;
  if (run.error) return <ErrorMessage error={run.error} />;
  const r = run.data!;
  const channels = r.channel_table.filter((c) => c.channel !== "All Channels");
  const total = r.channel_table.find((c) => c.channel === "All Channels");
  const info = r.info as Record<string, unknown>;
  const range = (info.date_range as string[] | undefined) ?? [];

  return (
    <>
      <PageHeader
        eyebrow={
          <Link to="/" className="hover:text-slate-700">
            Runs
          </Link>
        }
        title={runLabel(r.id)}
        subtitle={
          <>
            <span className="font-mono">{r.data}</span> · {r.periods} weeks
            {range.length === 2 && ` (${shortDate(range[0])} – ${shortDate(range[1])})`} · {channels.length} channels
          </>
        }
        actions={
          <>
            {r.files.includes("meridian_report.html") && (
              <a href={api.fileUrl(r.id, "meridian_report.html")} target="_blank" rel="noreferrer">
                <Button icon={<ExternalLink className="size-4" />}>Meridian report</Button>
              </a>
            )}
            <Link to={`/runs/${r.id}/optimise`}>
              <Button variant="primary" icon={<Scale className="size-4" />}>
                Optimise budget
              </Button>
            </Link>
          </>
        }
      />

      <div className="mb-4">
        <StatusBadges run={r} />
      </div>
      <div className="mb-6 space-y-3">
        {r.quick && <Alert tone="warning" title="Quick test run">Too few samples for decisions. Fit again without quick mode before using these numbers.</Alert>}
        {!r.converged && (
          <Alert tone="error" title="The model did not converge">
            Treat these results with caution. Try more samples, fewer or merged channels, or fewer knots.
          </Alert>
        )}
      </div>

      <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-5">
        <Stat label="Media ROI" value={ratio(total?.roi_mean)} delta={total ? `94%: ${ratio(total.roi_ci_lower)} – ${ratio(total.roi_ci_upper)}` : undefined} />
        <Stat label="Media-driven outcome" value={money(total?.incremental_outcome)} delta={total ? `${pct(total.share_of_total_outcome)} of total` : undefined} />
        <Stat label="Media spend" value={money(total?.spend)} />
        <Stat label="R²" value={ratio(r.r_squared, 3)} delta={`MAPE ${pct(r.mape, 1)}`} hint="How well the model reproduces weekly outcome" />
        <Stat label="Worst r-hat" value={ratio(r.max_rhat, 3)} delta={r.converged ? "below 1.2: converged" : "should be below 1.2"} deltaTone={r.converged ? "up" : "down"} hint="Sampler convergence; below 1.2 is required" />
      </div>

      <Card title="Model fit" description="Actual vs predicted outcome per week, with the baseline the model expects without any media." className="mb-6">
        {r.fit.length ? <FitChart data={r.fit} /> : <div className="text-sm text-slate-500">No fit data saved for this run.</div>}
      </Card>

      <div className="mb-6 grid gap-6 lg:grid-cols-5">
        <Card title="Channels" description="Totals over the whole period. ROI = incremental outcome per unit of spend." padded={false} className="lg:col-span-3">
          <Table>
            <thead className="bg-slate-50">
              <tr>
                <Th>Channel</Th>
                <Th align="right">Spend</Th>
                <Th align="right">Share</Th>
                <Th align="right">Incremental</Th>
                <Th align="right">Share</Th>
                <Th align="right">ROI (94%)</Th>
                <Th align="right">mROI</Th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {[...channels].sort((a, b) => b.incremental_outcome - a.incremental_outcome).map((c) => (
                <tr key={c.channel}>
                  <Td className="font-medium">
                    {c.channel}
                    {r.calibrated_channels.includes(c.channel) && (
                      <span title="Calibrated with lift tests">
                        <FlaskConical className="ml-1.5 inline size-3.5 text-brand-600" />
                      </span>
                    )}
                  </Td>
                  <Td align="right">{money(c.spend)}</Td>
                  <Td align="right" className="text-slate-500">{pct(c.share_of_spend)}</Td>
                  <Td align="right">{money(c.incremental_outcome)}</Td>
                  <Td align="right" className="text-slate-500">{pct(c.share_of_media_outcome)}</Td>
                  <Td align="right">
                    <span className="font-medium">{ratio(c.roi_mean)}</span>
                    <span className="ml-1 text-xs text-slate-400">
                      {ratio(c.roi_ci_lower)}–{ratio(c.roi_ci_upper)}
                    </span>
                  </Td>
                  <Td align="right">
                    <span className={c.marginal_roi != null && c.marginal_roi < 1 ? "text-amber-700" : undefined}>{ratio(c.marginal_roi)}</span>
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <p className="border-t border-slate-100 px-4 py-2.5 text-xs text-slate-500">
            mROI is the return on the next unit of spend; below 1 means the channel is past break-even at the margin.
          </p>
        </Card>
        <Card title="ROI by channel" description="Mean with 94% credible interval" className="lg:col-span-2">
          <RoiChart rows={channels} />
        </Card>
      </div>

      {r.calibration.length > 0 && (
        <Card
          title={
            <span className="flex items-center gap-2">
              <FlaskConical className="size-4 text-brand-600" /> Lift-test calibration
            </span>
          }
          description="Experiment results before and after Meridian's adjustments for spend level, recency and test duration. Adjusted values entered the model as ROI priors."
          padded={false}
          className="mb-6"
        >
          <Table>
            <thead className="bg-slate-50">
              <tr>
                <Th>Channel</Th>
                <Th align="right">Test ROI</Th>
                <Th align="right">Test SE</Th>
                <Th align="right">Adjusted ROI</Th>
                <Th align="right">Adjusted SE</Th>
                <Th align="right">Model ROI</Th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {r.calibration.map((c, i) => (
                <tr key={i}>
                  <Td className="font-medium">{c.channel}</Td>
                  <Td align="right">{ratio(c.test_roi)}</Td>
                  <Td align="right">{ratio(c.test_roi_se)}</Td>
                  <Td align="right">{ratio(c.adjusted_roi)}</Td>
                  <Td align="right">{ratio(c.adjusted_roi_se)}</Td>
                  <Td align="right" className="font-medium">{ratio(channels.find((x) => x.channel === c.channel)?.roi_mean)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Saved budget scenarios" description="Saved from the optimiser for this run">
          {r.optimisations.length === 0 ? (
            <p className="text-sm text-slate-500">
              None yet.{" "}
              <Link to={`/runs/${r.id}/optimise`} className="font-medium text-brand-700 hover:underline">
                Open the optimiser
              </Link>
            </p>
          ) : (
            <ul className="divide-y divide-slate-100 text-sm">
              {r.optimisations.map((o) => (
                <li key={o.name} className="flex items-center justify-between py-2">
                  <span>
                    <span className="font-medium capitalize">{o.scenario}</span>
                    <span className="ml-2 text-slate-500">budget {money(o.optimal_budget)}</span>
                  </span>
                  <Badge tone={o.outcome_change_pct >= 0 ? "green" : "red"}>
                    {o.outcome_change_pct >= 0 ? "+" : ""}
                    {(o.outcome_change_pct * 100).toFixed(1)}% outcome
                  </Badge>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Downloads">
          <div className="flex flex-wrap gap-2">
            {r.files
              .filter((f) => FILE_LABELS[f])
              .map((f) => (
                <a key={f} href={api.fileUrl(r.id, f)} download>
                  <Button size="sm" icon={<Download className="size-3.5" />}>
                    {FILE_LABELS[f]}
                  </Button>
                </a>
              ))}
          </div>
          <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-1 text-xs">
            {["kpi_type", "adstock", "adstock_max_lag", "knots", "divergences"].map((k) =>
              info[k] != null ? (
                <div key={k} className="flex justify-between border-b border-slate-100 py-1">
                  <dt className="text-slate-500">{k.replace(/_/g, " ")}</dt>
                  <dd className="font-medium text-slate-700">{String(info[k])}</dd>
                </div>
              ) : null,
            )}
          </dl>
        </Card>
      </div>
    </>
  );
}
