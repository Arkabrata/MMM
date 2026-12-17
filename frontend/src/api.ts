// Typed client for the mmm-tool API (src/mmm_tool/api/server.py).

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(path, { credentials: "same-origin", ...init });
  if (!res.ok) {
    let message = res.statusText;
    try {
      const body = await res.json();
      message = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(message, res.status);
  }
  return res.json() as Promise<T>;
}

const post = <T>(path: string, body: unknown) =>
  request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface Status {
  project: string;
  auth_required: boolean;
  authenticated: boolean;
  runs: number;
  busy: boolean;
}

export interface ConfigSummary {
  id: string;
  name: string;
  location: "configs" | "uploads";
  kind: "model" | "sources";
  channels?: number;
  data?: string;
  calibrated?: boolean;
}

export interface LiftTestRow {
  channel: string;
  start_date: string;
  end_date: string;
  roi: number;
  roi_se: number;
  spend: number;
  kpi_type: string;
}

export interface CheckResult {
  ok: boolean;
  error?: string;
  periods?: number;
  geos?: number;
  start?: string;
  end?: string;
  warnings?: string[];
  channels?: string[];
  controls?: string[];
  kpi_type?: string;
  lift_tests?: LiftTestRow[];
}

export interface Upload {
  name: string;
  rows: number;
  columns: string[];
  numeric_columns: string[];
  preview: Record<string, unknown>[];
  guesses: {
    date_column: string | null;
    target_column: string | null;
    spend_columns: string[];
    geo_column: string | null;
    population_column: string | null;
  };
}

export interface UploadConfig {
  name: string;
  date_column: string;
  target_column: string;
  kpi_type: "revenue" | "non_revenue";
  spend_columns: string[];
  control_columns: string[];
  geo_column?: string | null;
  population_column?: string | null;
  adstock: string;
  adstock_max_lag: number;
  knots: number | "auto";
  roi_prior_median?: number | null;
  roi_prior_sigma?: number | null;
  lift_tests_file?: string | null;
}

export type JobStatus = "queued" | "running" | "succeeded" | "failed";

export interface Job<R = Record<string, unknown>> {
  id: string;
  kind: "fit" | "pull";
  label: string;
  status: JobStatus;
  created: string;
  started: string | null;
  finished: string | null;
  result: R | null;
  error: string | null;
  log?: string;
}

export interface FitResult {
  run_id: string;
  converged: boolean;
  summary: string;
}

export interface RunSummary {
  id: string;
  created: string;
  data: string;
  channels: string[];
  converged: boolean;
  quick: boolean;
  r_squared: number | null;
  mape: number | null;
  max_rhat: number | null;
  calibrated_channels: string[];
  geos: number;
  periods: number | null;
  roi?: number;
  spend?: number;
}

export interface ChannelRow {
  channel: string;
  spend: number;
  share_of_spend: number;
  incremental_outcome: number;
  share_of_total_outcome: number;
  share_of_media_outcome: number;
  roi_mean: number;
  roi_ci_lower: number;
  roi_ci_upper: number;
  marginal_roi: number | null;
  cost_per_incremental_kpi: number;
}

export interface FitRow {
  date: string;
  actual: number;
  predicted: number;
  predicted_ci_lower: number;
  predicted_ci_upper: number;
  baseline: number;
}

export interface CalibrationRow {
  channel: string;
  test_roi: number;
  test_roi_se: number;
  adjusted_roi: number;
  adjusted_roi_se: number;
}

export interface OptimisationTotals {
  scenario: string;
  start_date: string;
  end_date: string;
  current_budget: number;
  optimal_budget: number;
  current_outcome: number;
  optimal_outcome: number;
  outcome_change: number;
  outcome_change_pct: number;
  current_roi: number;
  optimal_roi: number;
}

export interface RunDetail extends RunSummary {
  info: Record<string, unknown>;
  channel_table: ChannelRow[];
  fit: FitRow[];
  calibration: CalibrationRow[];
  optimisations: (OptimisationTotals & { name: string })[];
  files: string[];
}

export interface Bound {
  max_cut: number;
  max_increase: number;
}

export interface OptimizeRequest {
  goal: "fixed" | "target_roi" | "target_mroi";
  budget?: number | null;
  target?: number | null;
  default_bounds: Bound;
  channel_bounds: Record<string, Bound>;
}

export interface AllocationRow {
  channel: string;
  current_spend: number;
  optimal_spend: number;
  spend_change: number;
  spend_change_pct: number;
  current_outcome: number;
  optimal_outcome: number;
  current_roi: number;
  optimal_roi: number;
  optimal_marginal_roi: number;
  min_allowed_spend: number;
  max_allowed_spend: number;
}

export interface CurvePoint {
  channel: string;
  spend: number;
  outcome: number;
  ci_lo: number;
  ci_hi: number;
}

export interface Plan {
  totals: OptimisationTotals;
  allocation: AllocationRow[];
  response_curves: CurvePoint[];
}

export interface Credential {
  name: string;
  set: boolean;
  optional: boolean;
}

export interface SourcesStatus {
  configs: ConfigSummary[];
  credentials: { meta: Credential[]; google_ads: Credential[] };
}

export interface PullResult {
  output: string;
  weeks: number;
  start: string;
  end: string;
  currency: string;
  warnings: string[];
  channels: { channel: string; spend: number; impressions: number }[];
  preview: Record<string, unknown>[];
  model_config_id: string | null;
}

// ---------------------------------------------------------------------------
// Endpoints
// ---------------------------------------------------------------------------

export const api = {
  status: () => request<Status>("/api/status"),
  login: (password: string) => post<{ ok: boolean }>("/api/login", { password }),
  logout: () => post<{ ok: boolean }>("/api/logout", {}),

  configs: () => request<ConfigSummary[]>("/api/configs"),
  config: (id: string) => request<{ id: string; name: string; text: string }>(`/api/configs/${id}`),
  check: (config_id: string) => post<CheckResult>("/api/check", { config_id }),

  upload: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Upload>("/api/uploads", { method: "POST", body: form });
  },
  uploadLiftTests: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<{ file: string }>("/api/uploads/lift-tests", { method: "POST", body: form });
  },
  createUploadConfig: (upload: string, body: UploadConfig) =>
    post<{ config_id: string }>(`/api/uploads/${encodeURIComponent(upload)}/config`, body),

  startFit: (config_id: string, quick: boolean) => post<Job<FitResult>>("/api/fits", { config_id, quick }),
  jobs: () => request<Job[]>("/api/jobs"),
  job: <R>(id: string) => request<Job<R>>(`/api/jobs/${id}`),

  runs: () => request<RunSummary[]>("/api/runs"),
  run: (id: string) => request<RunDetail>(`/api/runs/${id}`),
  fileUrl: (run: string, name: string) => `/api/runs/${run}/files/${name}`,
  optimize: (run: string, body: OptimizeRequest) => post<Plan>(`/api/runs/${run}/optimize`, body),
  saveOptimisation: (run: string, body: OptimizeRequest) =>
    post<{ name: string }>(`/api/runs/${run}/optimisations`, body),

  sources: () => request<SourcesStatus>("/api/sources"),
  startPull: (config_id: string) => post<Job<PullResult>>("/api/sources/pull", { config_id }),
};
