import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart3, LockKeyhole } from "lucide-react";
import { useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { api } from "./api";
import { Layout } from "./components/Layout";
import { Alert, Button, inputClass, Spinner } from "./components/ui";
import { NewModelPage } from "./pages/NewModel";
import { OptimiserPage } from "./pages/Optimiser";
import { RunDetailPage } from "./pages/RunDetail";
import { RunsPage } from "./pages/Runs";
import { SourcesPage } from "./pages/Sources";

function Login() {
  const queryClient = useQueryClient();
  const [password, setPassword] = useState("");
  const login = useMutation({
    mutationFn: () => api.login(password),
    onSuccess: () => queryClient.invalidateQueries(),
  });
  return (
    <div className="grid min-h-full place-items-center bg-slate-900 px-4">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          login.mutate();
        }}
        className="w-full max-w-sm rounded-2xl bg-white p-8 shadow-xl"
      >
        <div className="mb-6 flex items-center gap-3">
          <span className="grid size-10 place-items-center rounded-xl bg-brand-600 text-white">
            <BarChart3 className="size-5" />
          </span>
          <div>
            <div className="font-semibold text-slate-900">mmm-tool</div>
            <div className="text-xs text-slate-500">Sign in to continue</div>
          </div>
        </div>
        <label htmlFor="password" className="mb-1.5 block text-sm font-medium text-slate-700">
          Password
        </label>
        <input id="password" type="password" autoFocus className={inputClass} value={password} onChange={(e) => setPassword(e.target.value)} />
        {login.error && (
          <div className="mt-3">
            <Alert tone="error">{login.error.message}</Alert>
          </div>
        )}
        <Button type="submit" variant="primary" className="mt-5 w-full" loading={login.isPending} icon={<LockKeyhole className="size-4" />}>
          Sign in
        </Button>
      </form>
    </div>
  );
}

export function App() {
  const status = useQuery({ queryKey: ["status"], queryFn: api.status });
  if (status.isLoading) {
    return (
      <div className="grid h-full place-items-center">
        <Spinner label="Starting…" />
      </div>
    );
  }
  if (status.error) {
    return (
      <div className="mx-auto max-w-lg p-10">
        <Alert tone="error" title="Can't reach the mmm-tool server">
          {status.error.message}. Start it with <code>uv run mmm-tool ui</code>.
        </Alert>
      </div>
    );
  }
  if (status.data!.auth_required && !status.data!.authenticated) return <Login />;

  return (
    <Layout authRequired={status.data!.auth_required}>
      <Routes>
        <Route path="/" element={<RunsPage />} />
        <Route path="/new" element={<NewModelPage />} />
        <Route path="/sources" element={<SourcesPage />} />
        <Route path="/runs/:runId" element={<RunDetailPage />} />
        <Route path="/runs/:runId/optimise" element={<OptimiserPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Layout>
  );
}
