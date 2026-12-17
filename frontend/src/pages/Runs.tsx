import { useQuery } from "@tanstack/react-query";
import { ChevronRight, FlaskConical, FolderKanban, PlusCircle, Scale } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { api, type RunSummary } from "../api";
import { Badge, Button, Card, EmptyState, ErrorMessage, PageHeader, Spinner, Stat, Table, Td, Th } from "../components/ui";
import { money, pct, ratio, runLabel } from "../format";

export function StatusBadges({ run }: { run: RunSummary }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {run.converged ? <Badge tone="green">Converged</Badge> : <Badge tone="red">Not converged</Badge>}
      {run.quick && <Badge tone="amber">Quick test</Badge>}
      {run.calibrated_channels.length > 0 && (
        <Badge tone="brand">
          <FlaskConical className="size-3" /> Calibrated
        </Badge>
      )}
      {run.geos > 1 && <Badge tone="sky">{run.geos} geos</Badge>}
    </div>
  );
}

export function RunsPage() {
  const navigate = useNavigate();
  const runs = useQuery({ queryKey: ["runs"], queryFn: api.runs });

  const newButton = (
    <Link to="/new">
      <Button variant="primary" icon={<PlusCircle className="size-4" />}>
        New model
      </Button>
    </Link>
  );

  if (runs.isLoading) return <Spinner label="Loading runs…" />;
  if (runs.error) return <ErrorMessage error={runs.error} />;
  const data = runs.data ?? [];
  const usable = data.filter((r) => r.converged && !r.quick);
  const latest = usable[0];

  return (
    <>
      <PageHeader title="Runs" subtitle="Every fitted model, newest first. Open one to see results or optimise the budget." actions={newButton} />

      {data.length === 0 ? (
        <EmptyState
          icon={<FolderKanban className="size-10" />}
          title="No models yet"
          action={newButton}
        >
          Fit your first model from a config file or an uploaded CSV. The demo config <code className="font-mono">example.yaml</code> fits in under a minute.
        </EmptyState>
      ) : (
        <>
          <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Stat label="Runs" value={data.length} delta={`${usable.length} converged full fits`} />
            <Stat label="Latest media ROI" value={latest ? ratio(latest.roi) : "–"} delta={latest ? runLabel(latest.id) : "no converged run yet"} />
            <Stat label="Latest R²" value={latest ? ratio(latest.r_squared, 3) : "–"} hint="Share of weekly variation the model explains" />
            <Stat label="Channels modelled" value={latest ? latest.channels.length : "–"} delta={latest?.data} />
          </div>

          <Card padded={false}>
            <Table>
              <thead className="bg-slate-50">
                <tr>
                  <Th>Run</Th>
                  <Th>Data</Th>
                  <Th>Status</Th>
                  <Th align="right">Channels</Th>
                  <Th align="right">Spend</Th>
                  <Th align="right">Media ROI</Th>
                  <Th align="right">R²</Th>
                  <Th align="right">MAPE</Th>
                  <Th />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.map((run) => (
                  <tr key={run.id} className="cursor-pointer hover:bg-slate-50" onClick={() => navigate(`/runs/${run.id}`)}>
                    <Td className="font-medium text-slate-900">{runLabel(run.id)}</Td>
                    <Td className="font-mono text-xs text-slate-600">{run.data}</Td>
                    <Td>
                      <StatusBadges run={run} />
                    </Td>
                    <Td align="right">{run.channels.length}</Td>
                    <Td align="right">{money(run.spend)}</Td>
                    <Td align="right" className="font-medium">{ratio(run.roi)}</Td>
                    <Td align="right">{ratio(run.r_squared, 3)}</Td>
                    <Td align="right">{pct(run.mape, 1)}</Td>
                    <Td align="right">
                      <div className="flex items-center justify-end gap-1">
                        <Link to={`/runs/${run.id}/optimise`} onClick={(e) => e.stopPropagation()} title="Optimise budget">
                          <Button size="sm" variant="ghost" icon={<Scale className="size-3.5" />} aria-label="Optimise budget">
                            <span className="hidden 2xl:inline">Optimise</span>
                          </Button>
                        </Link>
                        <ChevronRight className="size-4 text-slate-400" />
                      </div>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </Card>
        </>
      )}
    </>
  );
}
