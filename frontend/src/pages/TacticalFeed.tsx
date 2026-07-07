import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  fetchRecommendation,
  fetchTacticalFeed,
  sendFeedback,
  type FeedbackAction,
  type FeedItem,
} from "../api/tactical";

const scoreColors: Record<FeedItem["score_class"], string> = {
  high: "bg-red-100 text-red-700",
  medium: "bg-amber-100 text-amber-700",
  low: "bg-slate-100 text-slate-600",
};

function ScoreBadge({ item }: { item: FeedItem }) {
  return (
    <span className={`rounded px-2 py-0.5 text-xs font-semibold ${scoreColors[item.score_class]}`}>
      {item.score.toFixed(2)}
    </span>
  );
}

function CardDetails({ id }: { id: string }) {
  const queryClient = useQueryClient();
  const details = useQuery({
    queryKey: ["tactical", id],
    queryFn: () => fetchRecommendation(id),
  });
  const feedback = useMutation({
    mutationFn: (action: FeedbackAction) => sendFeedback(id, action),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["tactical"] });
    },
  });

  if (details.isLoading)
    return <p className="py-3 text-sm text-slate-400">Загрузка деталей…</p>;
  if (details.error || !details.data)
    return <p className="py-3 text-sm text-red-600">Не удалось загрузить детали</p>;
  const d = details.data;

  const factors: [string, number | null][] = [
    ["Impact", d.score_breakdown.impact],
    ["Freshness", d.score_breakdown.freshness],
    ["Credibility", d.score_breakdown.credibility],
    ["Proximity", d.score_breakdown.proximity],
  ];

  return (
    <div className="mt-3 space-y-4 border-t border-slate-100 pt-3 text-sm">
      <div>
        <h4 className="mb-1 font-medium text-slate-700">Разбор скоринга</h4>
        <div className="flex gap-4">
          {factors.map(([label, value]) => (
            <div key={label} className="text-center">
              <div className="text-xs text-slate-500">{label}</div>
              <div className="font-mono">{value?.toFixed(2) ?? "—"}</div>
            </div>
          ))}
        </div>
      </div>

      {d.portfolio_analysis && (
        <div>
          <h4 className="mb-1 font-medium text-slate-700">Портфельный анализ</h4>
          <p className="text-slate-600">{d.portfolio_analysis.verdict}</p>
        </div>
      )}

      <div>
        <h4 className="mb-1 font-medium text-slate-700">Варианты действий</h4>
        <ul className="space-y-2">
          {d.variants.map((v) => (
            <li
              key={v.label}
              className={`rounded-md border p-2 ${
                v.is_recommended ? "border-emerald-300 bg-emerald-50" : "border-slate-200"
              }`}
            >
              <div className="font-medium">
                {v.is_recommended && <span title="рекомендовано">★ </span>}
                {v.label}
              </div>
              <div className="text-slate-600">{v.description}</div>
              <div className="mt-1 text-xs text-slate-500">
                <span className="text-emerald-700">+ {v.pros}</span>{" "}
                <span className="text-red-700">− {v.cons}</span>
              </div>
            </li>
          ))}
        </ul>
      </div>

      <div className="flex items-center gap-3">
        {d.signal_details.source_url && (
          <a
            href={d.signal_details.source_url}
            target="_blank"
            rel="noreferrer"
            className="text-blue-600 underline"
          >
            Первоисточник
          </a>
        )}
        <span className="text-xs text-slate-400">
          сигнал {d.signal_id.slice(0, 8)} · {d.signal_details.date}
        </span>
        <span className="ml-auto flex gap-2">
          <button
            onClick={() => feedback.mutate("useful")}
            disabled={feedback.isPending}
            className="rounded-md bg-emerald-600 px-3 py-1 text-xs text-white hover:bg-emerald-700 disabled:opacity-50"
          >
            Полезно
          </button>
          <button
            onClick={() => feedback.mutate("not_useful")}
            disabled={feedback.isPending}
            className="rounded-md bg-slate-200 px-3 py-1 text-xs text-slate-700 hover:bg-slate-300 disabled:opacity-50"
          >
            Не полезно
          </button>
        </span>
      </div>
    </div>
  );
}

export default function TacticalFeed() {
  const feed = useQuery({ queryKey: ["tactical", "feed"], queryFn: fetchTacticalFeed });
  const [goalFilter, setGoalFilter] = useState("");
  const [competitorFilter, setCompetitorFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);

  const items = feed.data?.items ?? [];

  const goals = useMemo(
    () => [...new Set(items.map((i) => i.affected_goal.name).filter(Boolean))] as string[],
    [items],
  );
  const competitors = useMemo(
    () => [...new Set(items.map((i) => i.competitor).filter(Boolean))] as string[],
    [items],
  );

  const visible = items.filter(
    (i) =>
      (!goalFilter || i.affected_goal.name === goalFilter) &&
      (!competitorFilter || i.competitor === competitorFilter) &&
      (!dateFrom || i.created_at >= dateFrom),
  );

  return (
    <div>
      <h1 className="mb-1 text-2xl font-bold text-slate-900">Тактическая лента</h1>
      <p className="mb-6 text-sm text-slate-500">
        Карточки реакции на внешние события с трассируемостью до первоисточника.
      </p>

      <div className="mb-4 flex flex-wrap gap-3">
        <select
          value={goalFilter}
          onChange={(e) => setGoalFilter(e.target.value)}
          className="rounded-md border border-slate-300 px-2 py-1.5 text-sm"
        >
          <option value="">Все цели</option>
          {goals.map((g) => (
            <option key={g}>{g}</option>
          ))}
        </select>
        <select
          value={competitorFilter}
          onChange={(e) => setCompetitorFilter(e.target.value)}
          className="rounded-md border border-slate-300 px-2 py-1.5 text-sm"
        >
          <option value="">Все конкуренты</option>
          {competitors.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
        <input
          type="date"
          value={dateFrom}
          onChange={(e) => setDateFrom(e.target.value)}
          className="rounded-md border border-slate-300 px-2 py-1.5 text-sm"
          title="Не раньше даты"
        />
      </div>

      {feed.isLoading && <p className="text-sm text-slate-400">Загрузка…</p>}
      {feed.error != null && (
        <p className="text-sm text-red-600">Не удалось получить ленту</p>
      )}
      {feed.data && visible.length === 0 && (
        <p className="text-sm text-slate-400">Карточек нет</p>
      )}

      <ul className="space-y-3">
        {visible.map((item) => (
          <li key={item.id} className="rounded-lg border border-slate-200 p-4">
            <div className="flex items-start gap-3">
              <ScoreBadge item={item} />
              <div className="min-w-0 flex-1">
                <div className="font-medium text-slate-900">{item.headline}</div>
                <div className="mt-1 text-xs text-slate-500">
                  {item.competitor} · {item.signal_type} ·{" "}
                  {item.affected_goal.name} ({item.affected_goal.level}) ·{" "}
                  {new Date(item.created_at).toLocaleDateString("ru-RU")}
                  {item.status !== "new" && ` · ${item.status}`}
                </div>
              </div>
              <button
                onClick={() => setOpenId(openId === item.id ? null : item.id)}
                className="rounded-md border border-slate-300 px-3 py-1 text-xs text-slate-600 hover:bg-slate-50"
              >
                {openId === item.id ? "Свернуть" : "Раскрыть"}
              </button>
            </div>
            {openId === item.id && <CardDetails id={item.id} />}
          </li>
        ))}
      </ul>
    </div>
  );
}
