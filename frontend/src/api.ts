// Client duy nhất cho backend. Phiên nằm trong cookie httpOnly nên không có bí mật nào ở đây.

export type Priority = "critical" | "high" | "medium" | "low" | "info";
export type AlertStatus = "open" | "reviewing" | "closed";
export type Resolution = "confirmed_abuse" | "legitimate" | "configuration_fixed" | "inconclusive";
export type Mode = "synthetic" | "simulated" | "verified" | "aws_live" | "imported";
export type Outcome = "succeeded" | "denied" | "failed" | "unknown";

export interface Dataset {
  name: string;
  mode: Mode;
  created_at: string;
}
export interface Job {
  id: string;
  source: string;
  status: string;
  coverage: string;
  error_code: string | null;
  started_at: string | null;
  finished_at: string | null;
  inserted_count: number;
  duplicate_count: number;
  conflict_count: number;
  rejected_count: number;
}
export type AppMode = "live" | "demo";
export interface Collection {
  app_mode: AppMode;
  processing: {
    workers: { name: string; alive: boolean; state: string; detail: string | null; beat_at: string }[];
    last_run: { status: string; error_code: string | null; started_at: string; finished_at: string | null } | null;
    pending: boolean;
  };
  aws_enabled_in_env: boolean;
  aws_active: boolean;
  aws_connected_at: string | null;
  jobs: Job[];
  checkpoints: { prefix: string; resume_date: string; updated_at: string }[];
}
export interface DayCount {
  day: string;
  succeeded: number;
  denied: number;
  failed: number;
  unknown: number;
}
export interface Overview {
  dataset: Dataset;
  identities: number;
  service_linked_identities: number;
  workloads: number;
  workloads_linked: number;
  events: number;
  last_event_at: string | null;
  last_updated_at: string | null;
  alerts_by_status: Record<AlertStatus, number>;
  open_alerts_by_class: Record<string, number>;
  open_alerts_by_priority: Record<Priority, number>;
  event_days: DayCount[];
  identities_with_alerts: {
    identity_id: string;
    name: string;
    arn: string;
    open_alerts: number;
    highest_priority: Priority;
  }[];
  collection: Collection;
}
export interface IdentityRow {
  id: string;
  arn: string;
  aws_unique_id: string | null;
  name: string;
  identity_type: string;
  service_linked: boolean;
  workloads: number;
  open_alerts: number;
  highest_priority: Priority | null;
  has_profile: boolean;
  has_draft_profile: boolean;
  has_baseline: boolean;
  last_event_at: string | null;
}
export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}
export interface Scope {
  action: string;
  bucket: string;
  prefix: string;
  workload_arn: string | null;
  utc_hour_start: number | null;
  utc_hour_end: number | null;
}
export interface Profile {
  id: string;
  identity_id: string;
  version: number;
  revision: number;
  status: "draft" | "approved" | "retired";
  origin: "declared" | "suggested";
  purpose: string;
  scopes: Scope[];
  expected_workloads: string[];
  approved_cidrs: string[];
  approved_vpc_endpoints: string[];
  expected_user_agents: string[];
  valid_from: string | null;
  valid_to: string | null;
  approver_ref: string | null;
  approved_at: string | null;
  suggestion_basis: {
    scopes?: { action: string; bucket: string; prefix: string; source: string; events: number }[];
    warning?: string;
  };
}
export type ProfileInput = Omit<
  Profile,
  | "id" | "identity_id" | "version" | "revision" | "status" | "origin"
  | "approver_ref" | "approved_at" | "suggestion_basis"
>;
export interface Baseline {
  id: string;
  segment: string;
  version: number;
  status: "draft" | "approved" | "retired";
  window_start: string;
  window_end: string;
  sample_count: number;
  coverage: string;
  excluded: Record<string, number>;
  effective_from: string | null;
  approver_ref: string | null;
}
export interface IdentityDetail {
  identity: { id: string; arn: string; aws_unique_id: string | null; name: string };
  workloads: { arn: string; observed_at: string; state: string | null }[];
  active_profile: Profile | null;
  baselines: Baseline[];
  first_event_at: string | null;
  last_event_at: string | null;
  events: number;
  open_alerts: Record<string, number>;
  unknown_reasons: string[];
}
export interface Grant {
  action: string;
  resource: string;
  certain: boolean;
  notes: string[];
}
export interface Permissions {
  declared: {
    completeness: string;
    not_evaluated: string[];
    problems: string[];
    observed_at: string | null;
    grants: Grant[];
  };
}
export interface Policy {
  policy_type: string;
  policy_name: string;
  policy_arn: string | null;
  policy_version: string | null;
  document: unknown;
  observed_at: string;
}
export interface EventItem {
  relation?: "trigger" | "same_session";
  event_id: string;
  identity_id: string | null;
  occurred_at: string;
  received_at: string;
  event_source: string | null;
  event_name: string | null;
  iam_actions: { action: string; resource_arn: string | null }[];
  outcome: Outcome;
  error_code: string | null;
  resource_name: string | null;
  source_ip_address: string | null;
  vpc_endpoint_id: string | null;
  user_agent: string | null;
  unknown_fields: Record<string, string>;
  data_source: string;
  source_ref: string;
  payload_sha256: string;
  normalizer_version?: string;
  collection_job?: { id: string; source: string; started_at: string | null } | null;
  payload?: unknown;
}
export interface Explained {
  code: string;
  detail: string;
}
export interface AlertRow {
  id: string;
  incident_id: string | null;
  identity_id: string | null;
  title: string;
  classification: string;
  priority: Priority;
  confidence: "low" | "medium" | "high" | null;
  status: AlertStatus;
  resolution: Resolution | null;
  is_current: boolean;
  revision: number;
  event_count: number;
  first_event_at: string;
  last_event_at: string;
}
interface Counted {
  value: string;
  events: number;
}
interface SignalGroup {
  type: string;
  reasons: string[];
  confidence: string | null;
  count: number;
}
export interface AlertDetail extends AlertRow {
  limitations: Explained[];
  recommendations: string[];
  reason_details: Record<string, string>;
  signals: { id: string; type: string; confidence: string | null; reasons: Explained[] }[];
  evidence: {
    classification_reason: Explained;
    priority_reason: Explained;
    identity: { id: string; arn: string; name: string } | null;
    actual: {
      events: number;
      apis: Counted[];
      iam_actions: string[];
      outcomes: Partial<Record<Outcome, number>>;
      resources: Counted[];
      sources: Counted[];
      clients: Counted[];
      data_sources: string[];
    };
    expected: {
      business_profiles: {
        id: string;
        version: number;
        purpose: string;
        scopes: Pick<Scope, "action" | "bucket" | "prefix">[];
        expected_workloads: string[];
        approved_cidrs: string[];
        approved_vpc_endpoints: string[];
      }[];
      baselines: { id: string; version: number; window_start: string; window_end: string; apis: string[] }[];
    };
    signals: SignalGroup[];
    correlation: {
      session_known: boolean;
      signals: SignalGroup[];
      permission_changes: { event_id: string; occurred_at: string; api: string }[];
    };
    dataset: { name: string; data_status: string };
    policy_versions: { policy: string; version: string | null; sha256: string | null }[];
    missing?: string[];
    configuration?: { excess: Grant[] | null; excess_count: number | null };
  };
}
export interface HistoryItem {
  revision: number;
  kind: string;
  actor_ref: string;
  reason: string;
  occurred_at: string;
  snapshot: { status: AlertStatus; classification: string; priority: Priority; resolution: Resolution | null };
}
export interface ValueCount {
  value: string;
  baseline: number;
  current: number;
  is_new: boolean | null;
}
export interface Behavior {
  segment: string;
  workload_arn: string | null;
  baseline: Baseline | null;
  baseline_sufficiency: Record<string, { reason: string | null; events: number; active_days: number }> | null;
  since: string;
  until: string;
  events: number;
  outcomes: Partial<Record<Outcome, number>>;
  baseline_outcomes: Partial<Record<Outcome, number>> | null;
  values: Record<"apis" | "resources" | "sources" | "clients", ValueCount[]>;
  hours: { api: string; baseline_median: (number | null)[]; current_max: number[] }[];
}
export interface BaselineSettings {
  min_events: number;
  min_active_days: number;
  min_slot_samples: number;
  z_threshold: number;
  min_excess: number;
  stale_after_days: number;
}
export interface Settings {
  app_mode: AppMode;
  problems: string[];
  collection_mode: "offline" | "aws";
  aws_enabled_in_env: boolean;
  aws_active: boolean;
  connection: {
    account: string | null;
    regions: string[];
    cloudtrail_bucket_configured: boolean;
    organization_trail: boolean;
  };
  baseline: BaselineSettings;
  baseline_defaults: BaselineSettings;
  revision: number;
  updated_by: string | null;
  updated_at: string | null;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly requestId: string | null = null,
  ) {
    super(message);
  }
}

export const SESSION_LOST = "nhi:session-lost";

type Params = Record<string, string | number | boolean | null | undefined>;

export function query(params: Params): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export async function api<T>(
  path: string,
  options: { method?: string; body?: unknown; signal?: AbortSignal } = {},
): Promise<T> {
  const headers: Record<string, string> = { "X-NHI-Request": "1" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
      credentials: "same-origin",
    });
  } catch (error) {
    if (options.signal?.aborted) throw error;
    throw new ApiError(0, "network_error", "Cannot reach the backend");
  }
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/auth/")) {
      window.dispatchEvent(new Event(SESSION_LOST));
    }
    throw new ApiError(
      response.status,
      body?.code ?? "http_error",
      body?.message ?? response.statusText,
      body?.request_id ?? null,
    );
  }
  if (body === null) throw new ApiError(response.status, "bad_response", "Unexpected response");
  return body as T;
}
