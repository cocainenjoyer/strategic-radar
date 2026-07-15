// Типы и клиент стратегического контура (docs/API.md)

export interface ThemeRef {
  slug: string;
  name: string;
}

export interface BriefingPreview {
  id: string;
  created_at: string;
  theme: ThemeRef;
  trend_score: number;
  trend_strength: number | null;
  business_impact: number | null;
  duration_months: number | null;
  sen_slope: number | null;
  related_b_goal_names: string[];
  headline: string | null;
  status: string;
}

export interface BriefingsResponse {
  items: BriefingPreview[];
  total: number;
}

export interface StrategicOption {
  label: string;
  description: string;
}

export interface BriefingDetails {
  id: string;
  created_at: string;
  theme: ThemeRef;
  trend_score: number;
  trend_strength: number | null;
  business_impact: number | null;
  addressing: string | null;
  score_breakdown: {
    persistence: number | null;
    duration: number | null;
    source_agreement: number | null;
    strategic_relevance: number | null;
    structural_break_score: number | null;
  };
  trend_stats: {
    mann_kendall_p: number | null;
    sen_slope: number | null;
    duration_months: number | null;
    source_agreement_details: {
      source_type: string;
      trend: string;
      p_value: number | null;
    }[];
  };
  narrative: {
    headline?: string;
    essence?: string;
    retrospective?: string;
    forecast?: string;
    strategic_options?: StrategicOption[];
    risks_of_ignoring?: string;
  };
  time_series: { labels: string[]; values: number[]; unit: string };
  related_signals: {
    signal_id: string;
    date: string;
    raw_snippet: string | null;
    source_url: string | null;
  }[];
  related_b_goals: { goal_id?: number; name?: string; owner_name?: string }[];
  status: string;
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

export const fetchBriefings = () =>
  getJson<BriefingsResponse>("/api/strategic/briefings");

export const fetchBriefing = (id: string) =>
  getJson<BriefingDetails>(`/api/strategic/${id}`);

export async function sendBriefingFeedback(
  id: string,
  action: "useful" | "not_useful",
): Promise<void> {
  const response = await fetch(`/api/strategic/${id}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
}
