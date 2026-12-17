import { useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Activity, BarChart3, Database, FolderKanban, LogOut, PlusCircle } from "lucide-react";
import type { ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import { api } from "../api";

const NAV = [
  { to: "/", label: "Runs", icon: FolderKanban, end: true },
  { to: "/new", label: "New model", icon: PlusCircle },
  { to: "/sources", label: "Data sources", icon: Database },
];

export function Layout({ children, authRequired }: { children: ReactNode; authRequired: boolean }) {
  const queryClient = useQueryClient();
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: api.jobs,
    refetchInterval: (q) => (q.state.data?.some((j) => j.status === "queued" || j.status === "running") ? 2000 : 10000),
  });
  const active = jobs.data?.find((j) => j.status === "running" || j.status === "queued");
  const status = useQuery({ queryKey: ["status"], queryFn: api.status });

  async function logout() {
    await api.logout();
    queryClient.invalidateQueries();
  }

  return (
    <div className="flex h-full">
      <aside className="hidden w-60 shrink-0 flex-col bg-slate-900 text-slate-300 md:flex">
        <Link to="/" className="flex items-center gap-2.5 px-5 py-5">
          <span className="grid size-8 place-items-center rounded-lg bg-brand-600 text-white">
            <BarChart3 className="size-4.5" />
          </span>
          <span>
            <span className="block text-sm font-semibold text-white">mmm-tool</span>
            <span className="block text-[11px] text-slate-400">Marketing mix modelling</span>
          </span>
        </Link>
        <nav className="mt-2 flex-1 space-y-0.5 px-3">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                clsx(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition",
                  isActive ? "bg-slate-800 text-white" : "text-slate-400 hover:bg-slate-800/60 hover:text-white",
                )
              }
            >
              <Icon className="size-4" />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="space-y-1 border-t border-slate-800 px-5 py-4 text-xs text-slate-500">
          <div>
            Project <span className="font-mono text-slate-400">{status.data?.project ?? "…"}</span>
          </div>
          <div>Built on Google Meridian</div>
          {authRequired && (
            <button onClick={logout} className="mt-2 flex items-center gap-1.5 text-slate-400 hover:text-white">
              <LogOut className="size-3.5" /> Sign out
            </button>
          )}
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center justify-between border-b border-slate-200 bg-white px-6">
          <nav className="flex gap-4 text-sm md:hidden">
            {NAV.map(({ to, label }) => (
              <NavLink key={to} to={to} className={({ isActive }) => (isActive ? "font-semibold text-brand-700" : "text-slate-600")}>
                {label}
              </NavLink>
            ))}
          </nav>
          <div className="hidden md:block" />
          {active ? (
            <Link
              to={active.kind === "fit" ? `/new?job=${active.id}` : `/sources?job=${active.id}`}
              className="flex items-center gap-2 rounded-full bg-brand-50 px-3 py-1 text-xs font-medium text-brand-700 ring-1 ring-brand-600/20"
            >
              <Activity className="size-3.5 animate-pulse" />
              {active.label}: {active.status}
            </Link>
          ) : (
            <span className="hidden text-xs text-slate-400 sm:inline">No jobs running</span>
          )}
        </header>
        <main className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-7xl px-6 py-8">{children}</div>
        </main>
      </div>
    </div>
  );
}
