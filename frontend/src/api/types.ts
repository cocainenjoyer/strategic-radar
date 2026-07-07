// Типы по контракту docs/API.md

export interface OrphanGoal {
  goal_id: number;
  name: string | null;
  owner_name: string | null;
  owner_position: string | null;
  weight: number | null;
  level: string;
  metrics_count: number;
}

export interface ConflictSide {
  goal_id: number;
  name: string | null;
  owner_name: string | null;
  polarity: string;
}

export interface GoalConflict {
  metric_name: string;
  goal_a: ConflictSide;
  goal_b: ConflictSide;
}

export interface DuplicateSide {
  goal_id: number;
  name: string;
  owner_name: string | null;
}

export interface LLMVerdict {
  is_duplicate: boolean;
  confidence: number;
  reason: string;
  recommendation: string;
}

export interface DuplicateGoalPair {
  goal_a: DuplicateSide;
  goal_b: DuplicateSide;
  cosine_similarity: number;
  llm_verdict: LLMVerdict | null;
}

export interface ListResponse<T> {
  items: T[];
  total: number;
}
