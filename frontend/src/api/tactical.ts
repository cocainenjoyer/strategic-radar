// Типы и клиент тактического контура (docs/API.md)

export interface AffectedGoal {
  goal_id: number;
  name: string | null;
  level: string | null;
}

export interface FeedItem {
  id: string;
  signal_id: string;
  created_at: string;
  headline: string | null;
  score: number;
  score_class: "high" | "medium" | "low";
  affected_goal: AffectedGoal;
  competitor: string | null;
  signal_type: string | null;
  status: string;
}

export interface FeedResponse {
  items: FeedItem[];
  total: number;
}

export interface Variant {
  label: string;
  description: string;
  pros: string;
  cons: string;
  is_recommended: boolean;
}

export interface RecommendationDetails {
  id: string;
  signal_id: string;
  created_at: string;
  headline: string | null;
  score: number;
  score_breakdown: {
    impact: number | null;
    freshness: number | null;
    credibility: number | null;
    proximity: number | null;
  };
  affected_goal: AffectedGoal;
  signal_details: {
    type: string | null;
    date: string | null;
    raw_snippet: string | null;
    source_url: string | null;
  };
  portfolio_analysis: {
    substitutes: string[];
    net_effect: number;
    verdict: string;
  } | null;
  variants: Variant[];
  status: string;
}

export type FeedbackAction = "useful" | "not_useful" | "acted_on" | "ignore";

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

export const fetchTacticalFeed = () =>
  getJson<FeedResponse>("/api/tactical/feed?limit=50");

export const fetchRecommendation = (id: string) =>
  getJson<RecommendationDetails>(`/api/tactical/${id}`);

export async function sendFeedback(id: string, action: FeedbackAction): Promise<void> {
  const response = await fetch(`/api/tactical/${id}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
}
