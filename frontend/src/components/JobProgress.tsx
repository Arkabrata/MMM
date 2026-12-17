import { useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { CheckCircle2, Loader2, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Job } from "../api";

function elapsed(from: string | null, to: string | null): string {
  if (!from) return "";
  const seconds = Math.max(0, Math.round(((to ? new Date(to) : new Date()).getTime() - new Date(from).getTime()) / 1000));
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}

/** Polls a background job and shows its status and live log. Calls onDone once when it finishes. */
export function JobProgress<R>({ jobId, onDone }: { jobId: string; onDone?: (job: Job<R>) => void }) {
  const queryClient = useQueryClient();
  const [, tick] = useState(0);
  const done = useRef(false);
  const job = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => api.job<R>(jobId),
    refetchInterval: (q) => (q.state.data && ["succeeded", "failed"].includes(q.state.data.status) ? false : 1500),
  });
  const logRef = useRef<HTMLPreElement>(null);

  useEffect(() => {
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight });
  }, [job.data?.log]);

  useEffect(() => {
    const data = job.data;
    if (data && !done.current && (data.status === "succeeded" || data.status === "failed")) {
      done.current = true;
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      onDone?.(data);
    }
  }, [job.data, onDone, queryClient]);

  const data = job.data;
  if (!data) return <div className="text-sm text-slate-500">Loading job…</div>;
  const running = data.status === "running" || data.status === "queued";
  const log = (data.log ?? "").replace(/\x1b\[[0-9;]*m/g, "").split("\n").filter((l) => !/[━─]{5,}|it\/s/.test(l)).join("\n");

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        {running ? (
          <Loader2 className="size-5 animate-spin text-brand-600" />
        ) : data.status === "succeeded" ? (
          <CheckCircle2 className="size-5 text-emerald-600" />
        ) : (
          <XCircle className="size-5 text-red-600" />
        )}
        <div className="text-sm">
          <span className="font-medium text-slate-900">{data.label}</span>
          <span className={clsx("ml-2", running ? "text-brand-700" : data.status === "succeeded" ? "text-emerald-700" : "text-red-700")}>
            {data.status === "queued" ? "waiting for the previous job" : data.status}
          </span>
          <span className="ml-2 text-slate-400">{elapsed(data.started ?? data.created, data.finished)}</span>
        </div>
      </div>
      {running && (
        <div className="h-1 overflow-hidden rounded-full bg-slate-100">
          <div className="h-full w-1/3 animate-[progress_1.4s_ease-in-out_infinite] rounded-full bg-brand-500" />
        </div>
      )}
      {log.trim() && (
        <pre
          ref={logRef}
          className="max-h-64 overflow-auto rounded-lg bg-slate-950 p-3 font-mono text-[11px] leading-relaxed text-slate-300"
        >
          {log.trim()}
        </pre>
      )}
      <style>{`@keyframes progress { 0% { transform: translateX(-100%) } 100% { transform: translateX(300%) } }`}</style>
    </div>
  );
}
