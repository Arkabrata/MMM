import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowRight, Check, FileSpreadsheet, FileText, FlaskConical, Play, Scale, Upload as UploadIcon } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type ConfigSummary, type FitResult, type Job, type Upload, type UploadConfig } from "../api";
import { JobProgress } from "../components/JobProgress";
import {
  Alert,
  Badge,
  Button,
  Card,
  ChipSelect,
  ErrorMessage,
  Field,
  inputClass,
  PageHeader,
  Select,
  Spinner,
  Table,
  Td,
  Th,
  Toggle,
} from "../components/ui";
import { money, ratio, shortDate } from "../format";

function Step({ n, title, done, children, disabled }: { n: number; title: string; done?: boolean; children: ReactNode; disabled?: boolean }) {
  return (
    <section className={clsx("relative pl-12", disabled && "pointer-events-none opacity-40")}>
      <div
        className={clsx(
          "absolute top-0 left-0 grid size-8 place-items-center rounded-full text-sm font-semibold",
          done ? "bg-emerald-600 text-white" : "bg-white text-slate-700 ring-1 ring-slate-300",
        )}
      >
        {done ? <Check className="size-4" /> : n}
      </div>
      <h2 className="mb-3 pt-1 text-base font-semibold text-slate-900">{title}</h2>
      {children}
    </section>
  );
}

function ConfigPicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const configs = useQuery({ queryKey: ["configs"], queryFn: api.configs });
  const [preview, setPreview] = useState<string | null>(null);
  const text = useQuery({ queryKey: ["config", preview], queryFn: () => api.config(preview!), enabled: !!preview });
  if (configs.isLoading) return <Spinner label="Loading configs…" />;
  if (configs.error) return <ErrorMessage error={configs.error} />;
  const models = (configs.data ?? []).filter((c) => c.kind === "model");
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {models.map((c: ConfigSummary) => (
          <button
            key={c.id}
            onClick={() => onChange(c.id)}
            className={clsx(
              "rounded-xl border bg-white p-4 text-left transition hover:border-brand-500",
              value === c.id ? "border-brand-600 ring-2 ring-brand-600/20" : "border-slate-200",
            )}
          >
            <div className="flex items-start justify-between gap-2">
              <span className="flex items-center gap-2 font-mono text-sm font-medium text-slate-900">
                <FileText className="size-4 text-slate-400" />
                {c.name}
              </span>
              {c.location === "uploads" && <Badge>upload</Badge>}
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <span>{c.channels} channels</span>·<span className="truncate font-mono">{c.data}</span>
              {c.calibrated && (
                <Badge tone="brand">
                  <FlaskConical className="size-3" /> lift tests
                </Badge>
              )}
            </div>
          </button>
        ))}
      </div>
      {value && (
        <button className="text-xs font-medium text-brand-700 hover:underline" onClick={() => setPreview(preview === value ? null : value)}>
          {preview === value ? "Hide" : "View"} {value.split("/")[1]}
        </button>
      )}
      {preview && text.data && <pre className="max-h-72 overflow-auto rounded-lg bg-slate-950 p-4 font-mono text-xs text-slate-200">{text.data.text}</pre>}
    </div>
  );
}

function UploadForm({ onSaved }: { onSaved: (configId: string) => void }) {
  const [upload, setUpload] = useState<Upload | null>(null);
  const [form, setForm] = useState<UploadConfig | null>(null);
  const [usePrior, setUsePrior] = useState(false);
  const [liftName, setLiftName] = useState<string | null>(null);

  const uploadFile = useMutation({
    mutationFn: api.upload,
    onSuccess: (u) => {
      setUpload(u);
      setForm({
        name: u.name,
        date_column: u.guesses.date_column ?? u.columns[0],
        target_column: u.guesses.target_column ?? u.numeric_columns[0],
        kpi_type: "revenue",
        spend_columns: u.guesses.spend_columns,
        control_columns: [],
        geo_column: null,
        population_column: null,
        adstock: "geometric",
        adstock_max_lag: 8,
        knots: "auto",
        roi_prior_median: null,
        roi_prior_sigma: null,
      });
    },
  });
  const uploadLift = useMutation({ mutationFn: api.uploadLiftTests, onSuccess: (r) => setLiftName(r.file) });
  const save = useMutation({
    mutationFn: () =>
      api.createUploadConfig(upload!.name, {
        ...form!,
        roi_prior_median: usePrior ? form!.roi_prior_median ?? 2 : null,
        roi_prior_sigma: usePrior ? form!.roi_prior_sigma ?? 0.5 : null,
        lift_tests_file: liftName,
      }),
    onSuccess: (r) => onSaved(r.config_id),
  });

  if (!upload || !form) {
    return (
      <div className="space-y-3">
        <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-white px-6 py-10 text-center transition hover:border-brand-500 hover:bg-brand-50/30">
          <UploadIcon className="mb-2 size-8 text-slate-400" />
          <span className="text-sm font-medium text-slate-900">{uploadFile.isPending ? "Uploading…" : "Choose a CSV file"}</span>
          <span className="mt-1 text-xs text-slate-500">One row per week (or per region per week): date, outcome, spend per channel, optional controls</span>
          <input type="file" accept=".csv" className="sr-only" onChange={(e) => e.target.files?.[0] && uploadFile.mutate(e.target.files[0])} />
        </label>
        {uploadFile.error && <ErrorMessage error={uploadFile.error} />}
      </div>
    );
  }

  const set = <K extends keyof UploadConfig>(k: K, v: UploadConfig[K]) => setForm({ ...form, [k]: v });
  const opts = (cols: string[]) => cols.map((c) => ({ value: c, label: c }));
  const numericRest = upload.numeric_columns.filter((c) => c !== form.target_column);
  const controlOptions = numericRest.filter((c) => !form.spend_columns.includes(c) && c !== form.population_column);

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-4 py-3">
        <span className="flex items-center gap-2 text-sm">
          <FileSpreadsheet className="size-4 text-emerald-600" />
          <span className="font-mono font-medium">{upload.name}.csv</span>
          <span className="text-slate-500">
            {upload.rows.toLocaleString()} rows · {upload.columns.length} columns
          </span>
        </span>
        <Button size="sm" variant="ghost" onClick={() => setUpload(null)}>
          Change file
        </Button>
      </div>

      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table className="min-w-full text-xs">
          <thead className="bg-slate-50">
            <tr>
              {upload.columns.map((c) => (
                <th key={c} className="px-3 py-2 text-left font-mono font-medium whitespace-nowrap text-slate-600">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {upload.preview.slice(0, 5).map((row, i) => (
              <tr key={i}>
                {upload.columns.map((c) => (
                  <td key={c} className="px-3 py-1.5 whitespace-nowrap text-slate-700 tabular-nums">
                    {String(row[c] ?? "")}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Model name" htmlFor="name">
          <input id="name" className={inputClass} value={form.name} onChange={(e) => set("name", e.target.value)} />
        </Field>
        <Field label="Date column" htmlFor="date">
          <Select id="date" value={form.date_column} onChange={(v) => set("date_column", v)} options={opts(upload.columns)} />
        </Field>
        <Field label="Outcome (KPI)" htmlFor="target">
          <Select id="target" value={form.target_column} onChange={(v) => set("target_column", v)} options={opts(upload.numeric_columns)} />
        </Field>
        <Field label="Outcome type" htmlFor="kpi" hint={form.kpi_type === "revenue" ? "ROI is in currency" : "e.g. units or sign-ups"}>
          <Select
            id="kpi"
            value={form.kpi_type}
            onChange={(v) => set("kpi_type", v as UploadConfig["kpi_type"])}
            options={[
              { value: "revenue", label: "Revenue" },
              { value: "non_revenue", label: "Non-revenue" },
            ]}
          />
        </Field>
      </div>

      <Field label="Spend columns (one per channel)" hint="Spend in the same currency as revenue">
        <ChipSelect options={numericRest} value={form.spend_columns} onChange={(v) => set("spend_columns", v)} disabled={form.control_columns} />
      </Field>
      <Field label="Control columns (optional)" hint="Non-media drivers such as promotions, holidays or price">
        <ChipSelect options={controlOptions} value={form.control_columns} onChange={(v) => set("control_columns", v)} />
      </Field>

      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Region column (optional)" htmlFor="geo" hint="For geo-level data: one row per region per week">
          <Select
            id="geo"
            value={form.geo_column ?? ""}
            onChange={(v) => setForm({ ...form, geo_column: v || null, population_column: v ? form.population_column ?? upload.guesses.population_column : null })}
            options={opts(upload.columns.filter((c) => !upload.numeric_columns.includes(c)))}
            placeholder="National data"
          />
        </Field>
        {form.geo_column && (
          <Field label="Population column" htmlFor="pop">
            <Select id="pop" value={form.population_column ?? ""} onChange={(v) => set("population_column", v || null)} options={opts(upload.numeric_columns)} placeholder="Choose…" />
          </Field>
        )}
      </div>

      <details className="group rounded-lg border border-slate-200 bg-white">
        <summary className="cursor-pointer px-4 py-3 text-sm font-medium text-slate-700">Model settings and calibration</summary>
        <div className="grid gap-4 border-t border-slate-100 p-4 sm:grid-cols-3">
          <Field label="Carryover shape" htmlFor="adstock">
            <Select
              id="adstock"
              value={form.adstock}
              onChange={(v) => set("adstock", v)}
              options={[
                { value: "geometric", label: "Geometric" },
                { value: "binomial", label: "Binomial" },
              ]}
            />
          </Field>
          <Field label="Max carryover (weeks)" htmlFor="lag">
            <input id="lag" type="number" min={1} max={52} className={inputClass} value={form.adstock_max_lag} onChange={(e) => set("adstock_max_lag", Number(e.target.value))} />
          </Field>
          <Field label="Baseline knots" htmlFor="knots" hint="auto: one per ~9 weeks">
            <input
              id="knots"
              className={inputClass}
              value={form.knots}
              onChange={(e) => set("knots", e.target.value === "auto" || e.target.value === "" ? "auto" : Number(e.target.value) || "auto")}
            />
          </Field>
          <div className="sm:col-span-3">
            <Toggle checked={usePrior} onChange={setUsePrior} label="Set an ROI prior" description="From benchmarks; applies to channels without lift tests" />
            {usePrior && (
              <div className="mt-3 grid max-w-md grid-cols-2 gap-3">
                <Field label="Expected median ROI">
                  <input type="number" step={0.1} min={0.1} className={inputClass} value={form.roi_prior_median ?? 2} onChange={(e) => set("roi_prior_median", Number(e.target.value))} />
                </Field>
                <Field label="Uncertainty (log sigma)">
                  <input type="number" step={0.05} min={0.05} className={inputClass} value={form.roi_prior_sigma ?? 0.5} onChange={(e) => set("roi_prior_sigma", Number(e.target.value))} />
                </Field>
              </div>
            )}
          </div>
          <div className="sm:col-span-3">
            <Field label="Lift tests (optional CSV)" hint="channel, start_date, end_date, and roi + roi_se or incremental_outcome + incremental_outcome_se">
              <input
                type="file"
                accept=".csv"
                className="text-sm file:mr-3 file:rounded-md file:border-0 file:bg-slate-100 file:px-3 file:py-1.5 file:text-sm file:font-medium"
                onChange={(e) => e.target.files?.[0] && uploadLift.mutate(e.target.files[0])}
              />
            </Field>
            {liftName && <p className="mt-1 text-xs text-emerald-700">Uploaded {liftName}</p>}
          </div>
        </div>
      </details>

      {save.error && <ErrorMessage error={save.error} />}
      <Button variant="primary" loading={save.isPending} disabled={!form.spend_columns.length} onClick={() => save.mutate()} icon={<ArrowRight className="size-4" />}>
        Use these settings
      </Button>
    </div>
  );
}

function Checks({ configId }: { configId: string }) {
  const check = useQuery({ queryKey: ["check", configId], queryFn: () => api.check(configId) });
  if (check.isLoading) return <Spinner label="Checking data…" />;
  if (check.error) return <ErrorMessage error={check.error} />;
  const c = check.data!;
  if (!c.ok) return <Alert tone="error" title="This data can't be used yet">{c.error}</Alert>;
  return (
    <div className="space-y-3">
      <Alert tone="success" title="Data OK">
        {c.periods} weeks{c.geos! > 1 ? ` × ${c.geos} geos` : " (national)"}, {shortDate(c.start!)} – {shortDate(c.end!)} · {c.channels!.length} channels ({c.channels!.join(", ")})
        {c.controls!.length > 0 && ` · controls: ${c.controls!.join(", ")}`}
      </Alert>
      {c.warnings!.map((w) => (
        <Alert key={w} tone="warning">
          {w}
        </Alert>
      ))}
      {c.lift_tests!.length > 0 && (
        <Card
          title={
            <span className="flex items-center gap-2">
              <FlaskConical className="size-4 text-brand-600" /> Lift-test calibration
            </span>
          }
          description={`${c.lift_tests!.length} experiment(s) will calibrate the ROI of ${[...new Set(c.lift_tests!.map((t) => t.channel))].join(", ")}.`}
          padded={false}
        >
          <Table>
            <thead className="bg-slate-50">
              <tr>
                <Th>Channel</Th>
                <Th>Test period</Th>
                <Th align="right">ROI</Th>
                <Th align="right">SE</Th>
                <Th align="right">Spend</Th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {c.lift_tests!.map((t, i) => (
                <tr key={i}>
                  <Td className="font-medium">{t.channel}</Td>
                  <Td>
                    {shortDate(t.start_date)} – {shortDate(t.end_date)}
                  </Td>
                  <Td align="right">{ratio(t.roi)}</Td>
                  <Td align="right">{ratio(t.roi_se)}</Td>
                  <Td align="right">{money(t.spend)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
      )}
    </div>
  );
}

export function NewModelPage() {
  const [params, setParams] = useSearchParams();
  const [mode, setMode] = useState<"config" | "upload">("config");
  const configId = params.get("config") ?? "";
  const jobId = params.get("job");
  const [quick, setQuick] = useState(false);
  const [finished, setFinished] = useState<Job<FitResult> | null>(null);
  const check = useQuery({ queryKey: ["check", configId], queryFn: () => api.check(configId), enabled: !!configId });
  const queryClient = useQueryClient();
  // Same cache entry JobProgress polls, so this stays in sync without extra requests.
  const current = useQuery({ queryKey: ["job", jobId], queryFn: () => api.job<FitResult>(jobId!), enabled: false });
  const jobRunning = current.data?.status === "running" || current.data?.status === "queued";

  const update = (next: Record<string, string | null>) => {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) {
      if (v) p.set(k, v);
      else p.delete(k);
    }
    setParams(p, { replace: true });
  };
  const start = useMutation({
    mutationFn: () => api.startFit(configId, quick),
    onSuccess: (job) => {
      setFinished(null);
      update({ job: job.id });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
  });

  useEffect(() => setFinished(null), [jobId]);

  return (
    <>
      <PageHeader title="New model" subtitle="Pick or upload data, review the checks, then fit. Fits run in the background; you can leave this page." />
      <div className="max-w-5xl space-y-10">
        <Step n={1} title="Data" done={!!configId}>
          <div className="mb-4 inline-grid grid-cols-2 gap-1 rounded-lg bg-slate-200/60 p-1">
            {(["config", "upload"] as const).map((m) => (
              <button
                key={m}
                onClick={() => setMode(m)}
                className={clsx("rounded-md px-3 py-1.5 text-sm font-medium transition", mode === m ? "bg-white text-slate-900 shadow-sm" : "text-slate-600")}
              >
                {m === "config" ? "From a config" : "Upload a CSV"}
              </button>
            ))}
          </div>
          {mode === "config" ? (
            <ConfigPicker value={configId} onChange={(id) => update({ config: id, job: null })} />
          ) : (
            <UploadForm
              onSaved={(id) => {
                setMode("config");
                update({ config: id, job: null });
              }}
            />
          )}
        </Step>

        <Step n={2} title="Checks" done={!!check.data?.ok} disabled={!configId}>
          {configId ? <Checks configId={configId} /> : <p className="text-sm text-slate-500">Choose data first.</p>}
        </Step>

        <Step n={3} title="Fit" done={finished?.status === "succeeded"} disabled={!check.data?.ok && !jobId}>
          <Card>
            <div className="space-y-4">
              <Toggle checked={quick} onChange={setQuick} label="Quick test run" description="About 15 seconds with few samples: checks the pipeline, not for decisions" />
              <Button variant="primary" icon={<Play className="size-4" />} loading={start.isPending} disabled={!check.data?.ok || jobRunning} onClick={() => start.mutate()}>
                {quick ? "Start quick fit" : "Start fit"}
              </Button>
              {start.error && <ErrorMessage error={start.error} />}
              {jobId && <JobProgress<FitResult> key={jobId} jobId={jobId} onDone={setFinished} />}
              {finished?.status === "succeeded" && finished.result && (
                <Alert tone={finished.result.converged ? "success" : "warning"} title={finished.result.converged ? "Model fitted and converged" : "Model fitted but not converged"}>
                  <div>{finished.result.summary}</div>
                  <div className="mt-3 flex gap-2">
                    <Link to={`/runs/${finished.result.run_id}`}>
                      <Button size="sm" variant="primary" icon={<ArrowRight className="size-3.5" />}>
                        View results
                      </Button>
                    </Link>
                    <Link to={`/runs/${finished.result.run_id}/optimise`}>
                      <Button size="sm" icon={<Scale className="size-3.5" />}>
                        Optimise budget
                      </Button>
                    </Link>
                  </div>
                </Alert>
              )}
              {finished?.status === "failed" && <Alert tone="error" title="The fit failed">{finished.error}</Alert>}
            </div>
          </Card>
        </Step>
      </div>
    </>
  );
}
