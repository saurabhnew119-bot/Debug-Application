export type Platform = 'android' | 'ios' | 'both';
export type ValidationStatus = 'PASS' | 'FAIL' | 'WARNING' | 'NOT_EVALUATED';
export type CaptureCategory = 'http' | 'https_decrypted' | 'tls_client_rejected' | 'tls_passthrough' | 'tls_upstream_failed' | 'network_error';

export interface Session {
  id: number;
  name: string;
  description?: string | null;
  app_name?: string | null;
  platform: Platform;
  environment?: string | null;
  notes?: string | null;
  scenario?: string | null;
  app_version?: string | null;
  os_version?: string | null;
  device_model?: string | null;
  is_demo: boolean;
  flow_count?: number | null;
  created_at?: string | null;
}

export interface ProxyStatus {
  status: 'running' | 'stopped' | 'error' | 'starting';
  running: boolean;
  host?: string | null;
  port?: number | null;
  session_id?: number | null;
  pid?: number | null;
  error?: string | null;
  log_path?: string | null;
  active_connections?: number | null;
  ca_certificate_present?: boolean;
}

export interface FlowSummary {
  id: number;
  flow_id: string | null;
  session_id: number;
  method: string | null;
  url: string | null;
  host: string | null;
  path: string | null;
  status_code: number | null;
  duration_ms: number | null;
  timestamp: string | null;
  is_https: boolean;
  capture_category: CaptureCategory | null;
  content_type: string | null;
  response_size_bytes: number | null;
  error: string | null;
  validation_status: ValidationStatus | null;
  client_address: string | null;
  /** Heuristic label from the User-Agent, e.g. "ShopApp (iOS app)". */
  client_app: string | null;
  client_platform: 'ios' | 'android' | null;
  action_id: number | null;
}

export interface Action {
  id: number;
  session_id: number;
  name: string;
  started_at: string;
  ended_at: string | null;
  active: boolean;
  flow_count: number;
  failures: number;
}

export interface Facets { devices: { value: string; count: number }[]; apps: { value: string; count: number }[] }

export interface FlowValidation {
  rule_id: number;
  rule_name: string;
  status: ValidationStatus;
  message: string | null;
  evaluated_at: string | null;
}

export interface Flow extends FlowSummary {
  scheme: string | null;
  http_version: string | null;
  request_headers: Record<string, string> | null;
  response_headers: Record<string, string> | null;
  query_params: [string, string][] | null;
  request_body: string | null;
  response_body: string | null;
  request_content_type: string | null;
  request_size_bytes: number | null;
  request_body_truncated: boolean;
  response_body_truncated: boolean;
  body_note: string | null;
  tls_info: Record<string, unknown> | null;
  user_agent: string | null;
  findings?: Finding[];
  validations?: FlowValidation[];
}

export interface Page<T> { items: T[]; total: number }

export interface Rule {
  id: number;
  name: string;
  description: string | null;
  rule_set: string;
  url_pattern: string;
  method: string | null;
  assertion_type: string;
  json_path: string | null;
  expected: unknown;
  threshold: number | null;
  severity: 'critical' | 'high' | 'medium' | 'low' | 'info';
  warn_only: boolean;
  tags: string[];
  enabled: boolean;
}
export type RuleDraft = Omit<Rule, 'id'>;

export interface AssertionType {
  type: string;
  label: string;
  target: string;
  needs_json_path: boolean;
  expected_hint: string | null;
  uses_threshold: boolean;
}

export interface Finding {
  id: number;
  finding_id: string;
  session_id: number;
  flow_id: number | null;
  rule_id: number | null;
  rule_name: string;
  kind: 'rule' | 'sequence';
  status: 'FAIL' | 'WARNING';
  severity: string;
  endpoint: string | null;
  expected: string | null;
  actual: string | null;
  evidence: Record<string, unknown> | null;
  reproducibility: string | null;
  suggestions: string[];
  timestamp: string | null;
}

export interface CatalogEntry {
  endpoint: string;
  method: string;
  host: string;
  path: string;
  calls: number;
  successful: number;
  failed: number;
  latest_status: number | null;
  avg_ms: number | null;
  median_ms: number | null;
  p95_ms: number | null;
  timed_samples: number;
  status_codes: [string, number][];
  validation_failures: number;
  last_seen: string;
  flow_ids: number[];
}

export interface CaptureHealth {
  total: number;
  categories: { category: string; label: string; count: number }[];
  tls_rejected_hosts: [string, number][];
  undecodable_bodies: number;
  client_addresses: [string, number][];
  client_apps: [string, number][];
  platforms: Record<string, number>;
  https_verified: boolean;
  likely_causes: string[];
  limitations: string[];
}

export interface Analytics {
  totals: {
    flows: number; http_flows: number; endpoints: number; failures: number; slow: number; findings: number;
    median_ms: number | null; p95_ms: number | null;
  };
  slow_threshold_ms: number;
  traffic_over_time: { minute: string; count: number }[];
  status_distribution: { group: string; count: number }[];
  duration_histogram: { bucket: string; count: number }[];
  slowest_endpoints: { endpoint: string; median_ms: number; calls: number }[];
  failing_endpoints: { endpoint: string; failed: number; calls: number }[];
  validation_distribution: { status: string; count: number }[];
  capture_categories: { category: string; label: string; count: number }[];
}

export interface Settings {
  extra_redact_keys: string[];
  export_omit_bodies: boolean;
  slow_threshold_ms: number;
  normalization: 'exact' | 'smart';
  retention_days: number | null;
  auto_validate: boolean;
  sensitive_capture_acknowledged: boolean;
}

export interface ReportFile { name: string; size_bytes: number; created_at: string }

export interface LiveEvent {
  version: number;
  type: 'flow.created' | 'proxy.status' | 'diagnostic.error' | string;
  timestamp: string;
  data: Record<string, unknown>;
}
