import type {
  DuplicateGoalPair,
  GoalConflict,
  ListResponse,
  OrphanGoal,
} from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    detail: string,
  ) {
    super(detail);
  }
}

async function get<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      if (body.detail) detail = body.detail;
    } catch {
      // тело не JSON — оставляем код
    }
    throw new ApiError(response.status, detail);
  }
  return response.json();
}

export const fetchOrphans = () =>
  get<ListResponse<OrphanGoal>>("/api/sync/orphans");

export const fetchConflicts = () =>
  get<ListResponse<GoalConflict>>("/api/sync/conflicts");

export const fetchDuplicates = () =>
  get<ListResponse<DuplicateGoalPair>>("/api/sync/duplicates");
