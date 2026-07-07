// Клиент админки (docs/API.md, раздел «Админка»)

export interface SystemStats {
  raw_documents_total: number;
  raw_documents_last_24h: number;
  documents_pending: number;
  documents_failed: number;
  extraction_success_rate: number | null;
  signals_in_graph: number;
  goals_in_graph: number;
  recommendations_today: number;
  briefings_this_week: number;
  average_extraction_latency_sec: number | null;
}

export interface SourceHealth {
  id: string;
  name: string;
  enabled: boolean;
  status: "healthy" | "stale" | "no_documents" | "disabled";
  fetch_interval_minutes: number;
  last_success_at: string | null;
  docs_last_24h: number;
  docs_total: number;
}

export interface UsageRow {
  operation: string;
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  avg_latency_sec: number | null;
  has_estimates: boolean;
  errors: number;
}

export interface UsageResponse {
  days: number;
  items: UsageRow[];
  total_tokens: number;
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

export const fetchStats = () => getJson<SystemStats>("/api/admin/stats");
export const fetchSourcesHealth = () =>
  getJson<{ items: SourceHealth[] }>("/api/admin/sources/health");
export const fetchLlmUsage = (days = 7) =>
  getJson<UsageResponse>(`/api/admin/llm-usage?days=${days}`);
