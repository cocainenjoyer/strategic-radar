import { useQuery } from "@tanstack/react-query";
import { fetchConflicts, fetchDuplicates, fetchOrphans, ApiError } from "../api/client";
import type { DuplicateGoalPair, GoalConflict, OrphanGoal } from "../api/types";
import { DataTable, type Column } from "../components/DataTable";

const orphanColumns: Column<OrphanGoal>[] = [
  { key: "goal_id", header: "ID", value: (r) => r.goal_id },
  { key: "name", header: "Цель", value: (r) => r.name },
  { key: "owner", header: "Владелец", value: (r) => r.owner_name },
  { key: "position", header: "Должность", value: (r) => r.owner_position },
  { key: "weight", header: "Вес, %", value: (r) => r.weight },
  { key: "metrics", header: "Метрик", value: (r) => r.metrics_count },
];

const conflictColumns: Column<GoalConflict>[] = [
  { key: "metric", header: "Метрика", value: (r) => r.metric_name },
  {
    key: "goal_a",
    header: "Цель А",
    value: (r) => r.goal_a.name,
    render: (r) => <GoalCell side={r.goal_a} />,
  },
  {
    key: "goal_b",
    header: "Цель Б",
    value: (r) => r.goal_b.name,
    render: (r) => <GoalCell side={r.goal_b} />,
  },
];

function GoalCell({
  side,
}: {
  side: { name: string | null; owner_name: string | null; polarity: string };
}) {
  const polarityLabel =
    side.polarity === "higher_is_better" ? "↑ выше — лучше" : "↓ ниже — лучше";
  return (
    <div>
      <div>{side.name ?? "—"}</div>
      <div className="text-xs text-slate-500">
        {side.owner_name ?? "без владельца"} · {polarityLabel}
      </div>
    </div>
  );
}

const duplicateColumns: Column<DuplicateGoalPair>[] = [
  {
    key: "goal_a",
    header: "Цель А",
    value: (r) => r.goal_a.name,
    render: (r) => <DupCell name={r.goal_a.name} owner={r.goal_a.owner_name} />,
  },
  {
    key: "goal_b",
    header: "Цель Б",
    value: (r) => r.goal_b.name,
    render: (r) => <DupCell name={r.goal_b.name} owner={r.goal_b.owner_name} />,
  },
  { key: "sim", header: "Близость", value: (r) => r.cosine_similarity },
  {
    key: "verdict",
    header: "LLM-вердикт",
    value: (r) =>
      r.llm_verdict ? (r.llm_verdict.is_duplicate ? "дубль" : "не дубль") : "нужно ревью",
    render: (r) =>
      r.llm_verdict ? (
        <span
          className={
            r.llm_verdict.is_duplicate
              ? "rounded bg-red-100 px-2 py-0.5 text-xs text-red-700"
              : "rounded bg-green-100 px-2 py-0.5 text-xs text-green-700"
          }
          title={r.llm_verdict.reason}
        >
          {r.llm_verdict.is_duplicate ? "дубль" : "не дубль"} (
          {Math.round(r.llm_verdict.confidence * 100)}%)
        </span>
      ) : (
        <span className="rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-700">
          нужно ревью
        </span>
      ),
  },
];

function DupCell({ name, owner }: { name: string; owner: string | null }) {
  return (
    <div>
      <div>{name}</div>
      <div className="text-xs text-slate-500">{owner ?? "без владельца"}</div>
    </div>
  );
}

function Section({
  title,
  subtitle,
  total,
  children,
}: {
  title: string;
  subtitle: string;
  total?: number;
  children: React.ReactNode;
}) {
  return (
    <section className="mb-10">
      <h2 className="text-lg font-semibold text-slate-900">
        {title}
        {total !== undefined && (
          <span className="ml-2 rounded-full bg-slate-200 px-2 py-0.5 text-xs text-slate-700">
            {total}
          </span>
        )}
      </h2>
      <p className="mb-3 text-sm text-slate-500">{subtitle}</p>
      {children}
    </section>
  );
}

function QueryState({ error, isLoading }: { error: unknown; isLoading: boolean }) {
  if (isLoading) return <p className="py-4 text-sm text-slate-400">Загрузка…</p>;
  if (error) {
    const message = error instanceof ApiError ? error.message : "Не удалось получить данные";
    return <p className="py-4 text-sm text-red-600">{message}</p>;
  }
  return null;
}

export default function SyncReport() {
  const orphans = useQuery({ queryKey: ["sync", "orphans"], queryFn: fetchOrphans });
  const conflicts = useQuery({ queryKey: ["sync", "conflicts"], queryFn: fetchConflicts });
  const duplicates = useQuery({
    queryKey: ["sync", "duplicates"],
    queryFn: fetchDuplicates,
    retry: false, // без GigaChat-креденшелов стабильно 503 — не долбим API
  });

  return (
    <div>
      <h1 className="mb-1 text-2xl font-bold text-slate-900">Рассинхрон целей</h1>
      <p className="mb-8 text-sm text-slate-500">
        Осиротевшие цели, конфликты полярностей и семантические дубли в графе целей.
      </p>

      <Section
        title="Осиротевшие цели"
        subtitle="Цели уровня B-1 без связи CONTRIBUTES_TO с целями уровня B."
        total={orphans.data?.total}
      >
        <QueryState error={orphans.error} isLoading={orphans.isLoading} />
        {orphans.data && (
          <DataTable
            columns={orphanColumns}
            rows={orphans.data.items}
            rowKey={(r) => String(r.goal_id)}
            emptyText="Осиротевших целей не найдено"
          />
        )}
      </Section>

      <Section
        title="Конфликтующие цели"
        subtitle="Пары целей разных владельцев с разной полярностью на одной метрике."
        total={conflicts.data?.total}
      >
        <QueryState error={conflicts.error} isLoading={conflicts.isLoading} />
        {conflicts.data && (
          <DataTable
            columns={conflictColumns}
            rows={conflicts.data.items}
            rowKey={(r) => `${r.goal_a.goal_id}-${r.goal_b.goal_id}`}
            emptyText="Конфликтов не найдено"
          />
        )}
      </Section>

      <Section
        title="Подозрение на дубли"
        subtitle="Семантически близкие цели одного уровня (эмбеддинги + LLM-арбитраж)."
        total={duplicates.data?.total}
      >
        <QueryState error={duplicates.error} isLoading={duplicates.isLoading} />
        {duplicates.data && (
          <DataTable
            columns={duplicateColumns}
            rows={duplicates.data.items}
            rowKey={(r) => `${r.goal_a.goal_id}-${r.goal_b.goal_id}`}
            emptyText="Дублей не найдено"
          />
        )}
      </Section>
    </div>
  );
}
