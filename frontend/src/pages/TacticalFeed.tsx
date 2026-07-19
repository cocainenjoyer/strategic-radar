import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  fetchRecommendation,
  fetchTacticalFeed,
  sendFeedback,
  type FeedbackAction,
  type FeedItem,
} from "../api/tactical";

const scoreStyles: Record<FeedItem["score_class"], { bg: string; text: string; dot: string; label: string }> = {
  high: { bg: "bg-rose-50", text: "text-rose-700", dot: "bg-rose-500", label: "высокий" },
  medium: { bg: "bg-amber-50", text: "text-amber-700", dot: "bg-amber-500", label: "средний" },
  low: { bg: "bg-slate-100", text: "text-slate-600", dot: "bg-slate-400", label: "низкий" },
};

function ScoreBadge({ item }: { item: FeedItem }) {
  const s = scoreStyles[item.score_class];
  return (
    <div className={`flex min-w-[68px] flex-col items-center justify-center gap-0.5 rounded-2xl ${s.bg} px-3 py-2`}>
      <span className={`text-lg font-bold leading-none ${s.text}`}>{item.score.toFixed(2)}</span>
      <span className={`flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide ${s.text}`}>
        <span className={`h-1.5 w-1.5 rounded-full ${s.dot}`} />
        {s.label}
      </span>
    </div>
  );
}

function FactorTile({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="min-w-[72px] rounded-xl bg-sber-50/70 px-3 py-2 text-center">
      <div className="text-[11px] font-medium text-sber-800/70">{label}</div>
      <div className="font-mono text-sm font-semibold text-sber-900">{value?.toFixed(2) ?? "—"}</div>
    </div>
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
    return <p className="py-3 text-sm text-rose-600">Не удалось загрузить детали</p>;
  const d = details.data;

  const factors: [string, number | null][] = [
    ["Impact", d.score_breakdown.impact],
    ["Freshness", d.score_breakdown.freshness],
    ["Credibility", d.score_breakdown.credibility],
    ["Proximity", d.score_breakdown.proximity],
  ];

  return (
    <div className="mt-4 space-y-5 border-t border-slate-100 pt-4 text-sm">
      <div>
        <h4 className="eyebrow mb-2">Разбор скоринга</h4>
        <div className="flex flex-wrap gap-2">
          {factors.map(([label, value]) => (
            <FactorTile key={label} label={label} value={value} />
          ))}
        </div>
      </div>

      {d.portfolio_analysis && (
        <div>
          <h4 className="eyebrow mb-1">Портфельный анализ</h4>
          <p className="font-medium text-slate-800">{d.portfolio_analysis.verdict}</p>
        </div>
      )}

      <div>
        <h4 className="eyebrow mb-2">Варианты действий</h4>
        <ul className="space-y-2">
          {d.variants.map((v) => (
            <li
              key={v.label}
              className={`rounded-xl border p-3 ${
                v.is_recommended ? "border-sber-300 bg-sber-50" : "border-slate-200 bg-white"
              }`}
            >
              <div className="flex items-center gap-2 font-semibold text-slate-900">
                {v.is_recommended && (
                  <span className="rounded-full bg-sber-600 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-white">
                    рекомендовано
                  </span>
                )}
                {v.label}
              </div>
              <div className="prose-muted mt-1">{v.description}</div>
              <div className="mt-1.5 flex flex-wrap gap-x-4 text-xs">
                <span className="font-medium text-sber-700">+ {v.pros}</span>
                <span className="font-medium text-rose-600">− {v.cons}</span>
              </div>
            </li>
          ))}
        </ul>
      </div>

      <div className="flex flex-wrap items-center gap-3 border-t border-slate-100 pt-3">
        {d.signal_details.source_url && (
          <a
            href={d.signal_details.source_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 font-medium text-sber-700 hover:text-sber-800 hover:underline"
          >
            <svg viewBox="0 0 20 20" fill="none" className="h-3.5 w-3.5">
              <path
                d="M8.5 11.5 15 5M11 5h4v4M15 11v3a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h3"
                stroke="currentColor"
                strokeWidth="1.4"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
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
            className="btn-primary"
          >
            Полезно
          </button>
          <button
            onClick={() => feedback.mutate("not_useful")}
            disabled={feedback.isPending}
            className="btn-ghost-danger"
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
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Тактическая лента</h1>
          <p className="mt-1 text-sm text-slate-500">
            Карточки реакции на внешние события с трассируемостью до первоисточника.
          </p>
        </div>
        {feed.data && (
          <div className="card px-4 py-2">
            <div className="text-2xl font-bold leading-none text-sber-700">{items.length}</div>
            <div className="text-[11px] font-medium text-slate-400">активных карточек</div>
          </div>
        )}
      </div>

      <div className="mb-5 flex flex-wrap items-center gap-2 rounded-2xl border border-slate-200/70 bg-white p-2.5 shadow-[var(--shadow-card)]">
        <svg viewBox="0 0 20 20" fill="none" className="ml-1 h-4 w-4 shrink-0 text-slate-400">
          <path
            d="M3 5h14M6 10h8M8.5 15h3"
            stroke="currentColor"
            strokeWidth="1.6"
            strokeLinecap="round"
          />
        </svg>
        <select
          value={goalFilter}
          onChange={(e) => setGoalFilter(e.target.value)}
          className="select-pill"
        >
          <option value="">Все цели</option>
          {goals.map((g) => (
            <option key={g}>{g}</option>
          ))}
        </select>
        <select
          value={competitorFilter}
          onChange={(e) => setCompetitorFilter(e.target.value)}
          className="select-pill"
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
          className="select-pill"
          title="Не раньше даты"
        />
      </div>

      {feed.isLoading && <p className="text-sm text-slate-400">Загрузка…</p>}
      {feed.error != null && (
        <p className="text-sm text-rose-600">Не удалось получить ленту</p>
      )}
      {feed.data && visible.length === 0 && (
        <p className="text-sm text-slate-400">Карточек нет</p>
      )}

      <ul className="space-y-3">
        {visible.map((item) => (
          <li key={item.id} className="card card-hoverable p-4 sm:p-5">
            <div className="flex items-start gap-4">
              <ScoreBadge item={item} />
              <div className="min-w-0 flex-1">
                <div className="text-[15px] font-semibold leading-snug text-slate-900">
                  {item.headline}
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs text-slate-400">
                  {item.competitor && <span className="tag">{item.competitor}</span>}
                  <span>{item.signal_type}</span>
                  <span className="text-slate-300">·</span>
                  <span>
                    {item.affected_goal.name} ({item.affected_goal.level})
                  </span>
                  <span className="text-slate-300">·</span>
                  <span>{new Date(item.created_at).toLocaleDateString("ru-RU")}</span>
                  {item.status !== "new" && (
                    <>
                      <span className="text-slate-300">·</span>
                      <span>{item.status}</span>
                    </>
                  )}
                </div>
              </div>
              <button onClick={() => setOpenId(openId === item.id ? null : item.id)} className="btn-secondary shrink-0">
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
