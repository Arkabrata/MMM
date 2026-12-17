import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, CircleDashed, Download, KeyRound, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type Credential, type Job, type PullResult } from "../api";
import { JobProgress } from "../components/JobProgress";
import { Alert, Button, Card, EmptyState, ErrorMessage, Field, PageHeader, Select, Spinner, Stat, Table, Td, Th } from "../components/ui";
import { money, shortDate } from "../format";

function CredentialList({ title, items, subtitle }: { title: string; subtitle: string; items: Credential[] }) {
  const ready = items.filter((c) => !c.optional).every((c) => c.set);
  return (
    <div className="rounded-lg border border-slate-200 p-4">
      <div className="mb-3 flex items-center justify-between">
        <div>
          <div className="text-sm font-semibold text-slate-900">{title}</div>
          <div className="text-xs text-slate-500">{subtitle}</div>
        </div>
        {ready ? (
          <span className="flex items-center gap-1 text-xs font-medium text-emerald-700">
            <CheckCircle2 className="size-4" /> Ready
          </span>
        ) : (
          <span className="flex items-center gap-1 text-xs font-medium text-slate-500">
            <XCircle className="size-4" /> Not configured
          </span>
        )}
      </div>
      <ul className="space-y-1.5">
        {items.map((c) => (
          <li key={c.name} className="flex items-center gap-2 text-xs">
            {c.set ? (
              <CheckCircle2 className="size-3.5 text-emerald-600" />
            ) : c.optional ? (
              <CircleDashed className="size-3.5 text-slate-400" />
            ) : (
              <XCircle className="size-3.5 text-red-500" />
            )}
            <code className="font-mono text-slate-700">{c.name}</code>
            {c.optional && <span className="text-slate-400">optional</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function SourcesPage() {
  const [params, setParams] = useSearchParams();
  const sources = useQuery({ queryKey: ["sources"], queryFn: api.sources });
  const queryClient = useQueryClient();
  const [configId, setConfigId] = useState("");
  const jobId = params.get("job");
  const [finished, setFinished] = useState<Job<PullResult> | null>(null);
  const text = useQuery({ queryKey: ["config", configId], queryFn: () => api.config(configId), enabled: !!configId });
  const pull = useMutation({
    mutationFn: () => api.startPull(configId),
    onSuccess: (job) => {
      setFinished(null);
      setParams({ job: job.id }, { replace: true });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
  });

  useEffect(() => {
    if (!configId && sources.data?.configs.length) setConfigId(sources.data.configs[0].id);
  }, [sources.data, configId]);

  if (sources.isLoading) return <Spinner label="Loading data sources…" />;
  if (sources.error) return <ErrorMessage error={sources.error} />;
  const s = sources.data!;
  const result = finished?.status === "succeeded" ? finished.result : null;

  return (
    <>
      <PageHeader
        title="Data sources"
        subtitle="Pull weekly spend and impressions from Meta and Google Ads (including YouTube) into a CSV the model can use."
      />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
        <Card
          title={
            <span className="flex items-center gap-2">
              <KeyRound className="size-4 text-slate-400" /> Credentials
            </span>
          }
          description="Read from environment variables or the project's git-ignored .env file. Values are never shown or sent to the browser."
        >
          <div className="space-y-3">
            <CredentialList title="Meta" subtitle="Facebook and Instagram ads" items={s.credentials.meta} />
            <CredentialList title="Google Ads" subtitle="Search, YouTube, Display, PMax, Shopping, Demand Gen" items={s.credentials.google_ads} />
            <p className="text-xs text-slate-500">
              Setup guide: <code className="font-mono">docs/connectors.md</code> · template: <code className="font-mono">.env.example</code>
            </p>
          </div>
        </Card>

        <Card title="Pull" description="Sources configs in configs/ define accounts, dates and how campaigns map to channels.">
          {s.configs.length === 0 ? (
            <EmptyState title="No sources config">
              Copy <code className="font-mono">configs/sources_example.yaml</code>, set your account IDs and dates, then reload.
            </EmptyState>
          ) : (
            <div className="space-y-4">
              <Field label="Sources config" htmlFor="sources-config">
                <Select id="sources-config" value={configId} onChange={setConfigId} options={s.configs.map((c) => ({ value: c.id, label: c.name }))} />
              </Field>
              {text.data && <pre className="max-h-56 overflow-auto rounded-lg bg-slate-950 p-4 font-mono text-xs text-slate-200">{text.data.text}</pre>}
              <Button variant="primary" loading={pull.isPending} disabled={!configId} onClick={() => pull.mutate()} icon={<Download className="size-4" />}>
                Pull data
              </Button>
              {pull.error && <ErrorMessage error={pull.error} />}
              {jobId && <JobProgress<PullResult> key={jobId} jobId={jobId} onDone={setFinished} />}
              {finished?.status === "failed" && <Alert tone="error" title="The pull failed">{finished.error}</Alert>}
            </div>
          )}
        </Card>
      </div>

      {result && (
        <div className="mt-6 space-y-6">
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Stat label="Weeks" value={result.weeks} delta={`${shortDate(result.start)} – ${shortDate(result.end)}`} />
            <Stat label="Channels" value={result.channels.length} />
            <Stat label="Total spend" value={money(result.channels.reduce((a, c) => a + c.spend, 0))} delta={result.currency || undefined} />
            <Stat label="Output" value={<span className="font-mono text-base">{result.output}</span>} />
          </div>
          {result.warnings.map((w) => (
            <Alert key={w} tone="warning">
              {w}
            </Alert>
          ))}
          {result.model_config_id && (
            <Alert tone="success" title="Model config written">
              <Link to={`/new?config=${encodeURIComponent(result.model_config_id)}`} className="inline-flex items-center gap-1 font-medium underline">
                Check and fit {result.model_config_id.split("/")[1]} <ArrowRight className="size-3.5" />
              </Link>
            </Alert>
          )}
          <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
            <Card title="Spend by channel" padded={false}>
              <Table>
                <thead className="bg-slate-50">
                  <tr>
                    <Th>Channel</Th>
                    <Th align="right">Spend</Th>
                    <Th align="right">Impressions</Th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {[...result.channels].sort((a, b) => b.spend - a.spend).map((c) => (
                    <tr key={c.channel}>
                      <Td className="font-medium">{c.channel}</Td>
                      <Td align="right">{money(c.spend)}</Td>
                      <Td align="right">{money(c.impressions)}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </Card>
            <Card title="Latest weeks" padded={false}>
              <div className="overflow-x-auto">
                <table className="min-w-full text-xs">
                  <thead className="bg-slate-50">
                    <tr>
                      {Object.keys(result.preview[0] ?? {}).map((k) => (
                        <th key={k} className="px-3 py-2 text-left font-mono font-medium whitespace-nowrap text-slate-600">
                          {k}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {result.preview.map((row, i) => (
                      <tr key={i}>
                        {Object.values(row).map((v, j) => (
                          <td key={j} className="px-3 py-1.5 whitespace-nowrap tabular-nums">
                            {typeof v === "number" ? money(v) : String(v)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
