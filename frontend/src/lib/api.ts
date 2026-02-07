/**
 * Typed API client for FileQL backend.
 */

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: string
  ) {
    super(detail);
    this.name = "ApiError";
  }
}

function normalizeErrorDetail(detail: unknown): string {
  if (typeof detail === "string") return detail;
  // FastAPI 422 returns detail as an array of {type, loc, msg, input} objects
  if (Array.isArray(detail)) {
    return detail.map((e: any) => e.msg || JSON.stringify(e)).join("; ");
  }
  if (detail && typeof detail === "object") return JSON.stringify(detail);
  return "Unknown error";
}

async function request<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const url = `${API_BASE}${path}`;
  const res = await fetch(url, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...options.headers,
    },
  });

  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    throw new ApiError(res.status, normalizeErrorDetail(body.detail));
  }

  return res.json();
}

// ─── Metadata API ─────────────────────────────────────────────────────────

export interface UploadResponse {
  metadata_id: string;
  database_name: string;
  dialect: string;
  table_count: number;
  column_count: number;
  relationship_count: number;
  format_source: string;
  warnings: string[];
}

export interface MetadataSet {
  id: string;
  database_name: string;
  dialect: string;
  description: string;
  format_source: string;
  created_at: string;
  table_count: number;
  column_count: number;
}

export interface MetadataStats {
  metadata_id: string;
  table_count: number;
  column_count: number;
  columns_with_description: number;
  description_coverage_pct: number;
  columns_with_value_profile: number;
  profile_coverage_pct: number;
  foreign_key_count: number;
  suggested_relationship_count: number;
  enum_column_count: number;
}

export interface TableListItem {
  name: string;
  schema_name: string;
  description: string;
  domain: string;
  column_count: number;
  has_value_profiles: boolean;
  foreign_key_count: number;
}

export interface TableDetail {
  name: string;
  schema_name: string;
  description: string;
  domain: string;
  columns: ColumnDetail[];
  primary_key: string[];
  foreign_keys: ForeignKey[];
  indexes: any[];
  row_count: number | null;
}

export interface ColumnDetail {
  name: string;
  data_type: string;
  nullable: boolean;
  description: string;
  is_primary_key: boolean;
  semantic_type: string;
  value_profile: ValueProfile | null;
}

export interface ValueProfile {
  distinct_count: number | null;
  null_percentage: number | null;
  min_value: string | null;
  max_value: string | null;
  top_values: Array<{ value: string; frequency: number }>;
  sample_values: string[];
  semantic_type: string;
  pattern: string | null;
}

export interface ForeignKey {
  from_column: string;
  to_table: string;
  to_column: string;
  is_suggested: boolean;
}

export async function uploadMetadata(files: File[]): Promise<UploadResponse> {
  const formData = new FormData();
  files.forEach((f) => formData.append("files", f));

  const url = `${API_BASE}/api/v1/metadata/upload`;
  const res = await fetch(url, { method: "POST", body: formData });

  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    throw new ApiError(res.status, normalizeErrorDetail(body.detail));
  }
  return res.json();
}

export async function listMetadataSets(): Promise<MetadataSet[]> {
  return request("/api/v1/metadata/sets");
}

export async function getMetadataStats(id: string): Promise<MetadataStats> {
  return request(`/api/v1/metadata/stats/${id}`);
}

export async function listTables(id: string): Promise<TableListItem[]> {
  return request(`/api/v1/metadata/tables/${id}`);
}

export async function getTableDetail(
  metadataId: string,
  tableName: string
): Promise<TableDetail> {
  return request(`/api/v1/metadata/tables/${metadataId}/${tableName}`);
}

export async function updateTableDescription(
  metadataId: string,
  tableName: string,
  description: string
): Promise<void> {
  return request(
    `/api/v1/metadata/tables/${metadataId}/${tableName}/description`,
    { method: "PATCH", body: JSON.stringify({ description }) }
  );
}

export async function updateColumnDescription(
  metadataId: string,
  tableName: string,
  columnName: string,
  description: string
): Promise<void> {
  return request(
    `/api/v1/metadata/tables/${metadataId}/${tableName}/column-description`,
    { method: "PATCH", body: JSON.stringify({ column_name: columnName, description }) }
  );
}

export async function deleteMetadata(id: string): Promise<void> {
  return request(`/api/v1/metadata/${id}`, { method: "DELETE" });
}

export async function approveMetadata(
  id: string
): Promise<{ success: boolean; metadata_id: string }> {
  return request(`/api/v1/metadata/${id}/approve`, { method: "POST" });
}

export async function getApprovalStatus(
  id: string
): Promise<{ approved: boolean }> {
  return request(`/api/v1/metadata/${id}/approval-status`);
}

export async function exportMetadata(
  id: string,
  format: string = "yaml"
): Promise<{ format: string; content: string }> {
  return request(`/api/v1/metadata/export/${id}?format=${format}`);
}

// Metadata Management
export interface GroupedMetadataSet {
  id: string;
  database_name: string;
  table_count: number;
  created_at: string;
  approved: boolean;
}

export interface GroupedMetadata {
  grouped: Record<string, GroupedMetadataSet[]>;
}

export async function getMetadataGrouped(): Promise<GroupedMetadata> {
  return request("/api/v1/metadata/sets/grouped");
}

export async function deleteMetadataByDialect(dialect: string): Promise<{ success: boolean; deleted_count: number }> {
  return request(`/api/v1/metadata/dialect/${dialect}`, { method: "DELETE" });
}

// ─── Chat API ─────────────────────────────────────────────────────────────

export interface GeneratedSQL {
  sql: string;
  explanation: string;
  tables_used: string[];
  confidence: number;
  dialect: string;
}

export interface QueryResult {
  columns: string[];
  rows: any[][];
  row_count: number;
  execution_time_ms: number;
  truncated: boolean;
}

export interface QueryResponse {
  question: string;
  generated_sql: GeneratedSQL;
  result: QueryResult | null;
  error: string | null;
  total_time_ms: number;
  phases: Record<string, number>;
}

export async function submitQuery(
  question: string,
  sessionId: string = "",
  execute: boolean = false,
  metadataId: string = ""
): Promise<QueryResponse> {
  return request("/api/v1/chat/query", {
    method: "POST",
    body: JSON.stringify({
      question,
      session_id: sessionId,
      execute,
      metadata_id: metadataId || undefined,
    }),
  });
}

export async function executeSQL(
  sql: string,
  sessionId: string
): Promise<QueryResult> {
  return request("/api/v1/chat/execute", {
    method: "POST",
    body: JSON.stringify({ sql, session_id: sessionId }),
  });
}

// ─── Settings API ─────────────────────────────────────────────────────────

export interface LLMSettings {
  provider: string;
  model: string;
  api_key: string;
  session_id: string;
}

export interface SettingsResponse {
  llm: {
    provider: string;
    model: string;
    has_api_key: boolean;
    session_id: string;
  };
  metadata_sets: number;
  active_sessions: number;
}

export async function getSettings(): Promise<SettingsResponse> {
  return request("/api/v1/settings");
}

export async function updateLLMSettings(
  settings: LLMSettings
): Promise<{ success: boolean; session_id?: string; message: string }> {
  return request("/api/v1/settings/llm", {
    method: "PUT",
    body: JSON.stringify(settings),
  });
}

export async function testLLM(
  settings: LLMSettings
): Promise<{ success: boolean; message: string; model_used: string }> {
  return request("/api/v1/settings/llm/test", {
    method: "POST",
    body: JSON.stringify(settings),
  });
}

// ─── Connection API ───────────────────────────────────────────────────────

export interface ConnectionConfig {
  dialect: string;
  host: string;
  port: number;
  database: string;
  username: string;
  password: string;
  account?: string;
  warehouse?: string;
  role?: string;
  schema_name?: string;
  passcode?: string;
  private_key_pem?: string;
  private_key_passphrase?: string;
  use_ssl?: boolean;
}

export async function testConnection(
  config: ConnectionConfig
): Promise<{ success: boolean; message: string; table_count: number | null }> {
  return request("/api/v1/connections/test", {
    method: "POST",
    body: JSON.stringify({ config }),
  });
}

export async function createConnection(
  config: ConnectionConfig,
  sessionId?: string
): Promise<{
  session_id: string;
  dialect: string;
  display_name: string;
  table_count: number;
}> {
  return request("/api/v1/connections/create", {
    method: "POST",
    body: JSON.stringify({ config, session_id: sessionId || "" }),
  });
}

export interface SchemaInfo {
  schema_name: string;
  tables: string[];
  table_count: number;
}

export async function listSchemas(sessionId: string): Promise<SchemaInfo[]> {
  return request(`/api/v1/connections/${sessionId}/schemas`);
}

export async function listDatabases(sessionId: string): Promise<{ dialect: string; databases: string[] }> {
  return request(`/api/v1/connections/${sessionId}/databases`);
}

export async function useDatabase(sessionId: string, database: string): Promise<{ success: boolean; database: string }> {
  return request(`/api/v1/connections/${sessionId}/use-database`, {
    method: "POST",
    body: JSON.stringify({ database }),
  });
}

// ─── Profiler API ─────────────────────────────────────────────────────────

export interface ProfileStartRequest {
  session_id: string;
  profiling_level: string;
  max_sample_values: number;
  sample_rows: number;
  include_schemas: string[];
  include_tables: string[];
  exclude_tables: string;
  exclude_columns: string;
  enrich_with_llm?: boolean;
  description_concurrency?: number;
}

export interface ProfileStatus {
  job_id: string;
  status: string; // running, completed, error
  total_tables: number;
  completed_tables: number;
  current_table: string;
  phase: string;
  metadata_id: string;
  error: string;
  elapsed_seconds: number;
  descriptions_total: number;
  descriptions_completed: number;
}

export interface ProfileDownload {
  job_id: string;
  metadata_id: string;
  format: string;
  content: string;
  table_count: number;
  column_count: number;
}

export async function startProfiling(
  req: ProfileStartRequest
): Promise<{ job_id: string; message: string }> {
  return request("/api/v1/profiler/start", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export async function getProfilingStatus(
  jobId: string
): Promise<ProfileStatus> {
  return request(`/api/v1/profiler/status/${jobId}`);
}

export async function downloadProfiledMetadata(
  jobId: string,
  format: string = "yaml"
): Promise<ProfileDownload> {
  return request(`/api/v1/profiler/download/${jobId}?format=${format}`);
}
