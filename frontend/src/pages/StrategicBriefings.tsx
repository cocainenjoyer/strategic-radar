import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  fetchBriefing,
  fetchBriefings,
  sendBriefingFeedback,
  type BriefingPreview,
} from "../api/strategic";

function AxisPill({
  label,
  value,
  tone,
  hint,
}: {
  label: string;
  value: number | null;
  tone: "strength" | "impact";
  hint: string;
}) {
  const styles =
    tone === "strength"
      ? "border-sber-200 bg-sber-50 text-sber-900"
      : "border-amber-200 bg-amber-50 text-amber-900";
  return (
    <div className={`min-w-[108px] rounded-xl border px-3 py-1.5 ${styles}`}>
      <div className="text-[11px] font-medium opacity-70">{label}</div>
      <div className="text-lg font-bold leading-tight">{value != null ? value.toFixed(2) : "—"}</div>
      <div className="text-[10px] opacity-60">{hint}</div>
    </div>
  );
}

function Factor({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="min-w-[92px] rounded-xl bg-slate-50 px-3 py-2 text-center">
      <div className="text-[11px] font-medium text-slate-500">{label}</div>
      <div className="font-mono text-sm font-semibold text-slate-800">{value?.toFixed(2) ?? "—"}</div>
    </div>
  );
}

function BriefingCard({ id }: { id: string }) {
  const queryClient = useQueryClient();
  const details = useQuery({
    queryKey: ["strategic", id],
    queryFn: () => fetchBriefing(id),
  });
  const feedback = useMutation({
    mutationFn: (action: "useful" | "not_useful") => sendBriefingFeedback(id, action),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["strategic"] }),
  });

  if (details.isLoading)
    return <p className="py-3 text-sm text-slate-400">Загрузка досье…</p>;
  if (details.error || !details.data)
    return <p className="py-3 text-sm text-rose-600">Не удалось загрузить досье</p>;
  const d = details.data;
  const chartData = d.time_series.labels.map((label, i) => ({
    month: label,
    value: d.time_series.values[i],
  }));
  const n = d.narrative;

  return (
    <div className="mt-4 space-y-5 border-t border-slate-100 pt-4 text-sm">
      <div className="flex flex-wrap gap-3">
        <AxisPill label="Сила тренда" value={d.trend_strength} tone="strength" hint="есть ли тренд в мире" />
        <AxisPill label="Значимость для банка" value={d.business_impact} tone="impact" hint="насколько это касается нас" />
      </div>

      <div>
        <h4 className="eyebrow mb-2">
          Тайм-серия за {d.time_series.labels.length} мес. ({d.time_series.unit})
        </h4>
        <div className="h-56 w-full rounded-xl bg-slate-50/60 p-2">
          <ResponsiveContainer>
            <AreaChart data={chartData} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
              <defs>
                <linearGradient id={`sberFill-${id}`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#4C8967" stopOpacity={0.28} />
                  <stop offset="100%" stopColor="#4C8967" stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8e5" vertical={false} />
              <XAxis
                dataKey="month"
                tick={{ fontSize: 11, fill: "#94a3b8" }}
                minTickGap={24}
                axisLine={false}
                tickLine={false}
              />
              <YAxis tick={{ fontSize: 11, fill: "#94a3b8" }} width={32} axisLine={false} tickLine={false} />
              <Tooltip
                contentStyle={{
                  borderRadius: 12,
                  border: "1px solid #e2e8f0",
                  fontSize: 12,
                  boxShadow: "0 8px 24px -12px rgba(15,23,42,.25)",
                }}
              />
              <Area
                type="monotone"
                dataKey="value"
                stroke="#3B7052"
                strokeWidth={2.5}
                fill={`url(#sberFill-${id})`}
                dot={false}
                activeDot={{ r: 4, fill: "#3B7052" }}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div>
        <h4 className="eyebrow mb-2">Разбор факторов</h4>
        <div className="flex flex-wrap gap-2">
          <Factor label="Persistence" value={d.score_breakdown.persistence} />
          <Factor label="Duration" value={d.score_breakdown.duration} />
          <Factor label="StructuralBreak" value={d.score_breakdown.structural_break_score} />
          <Factor label="SourceAgreement" value={d.score_breakdown.source_agreement} />
          <Factor label="StrategicRelevance" value={d.score_breakdown.strategic_relevance} />
        </div>
        <p className="prose-muted mt-2 text-xs">
          Манн-Кендалл p={d.trend_stats.mann_kendall_p} · наклон Сена{" "}
          {d.trend_stats.sen_slope} / мес ·{" "}
          {d.trend_stats.source_agreement_details
            .map((s) => `${s.source_type}: ${s.trend}`)
            .join(" · ")}
        </p>
      </div>

      {(n.essence || n.retrospective || n.forecast) && (
        <div className="space-y-2.5 rounded-xl bg-slate-50/60 p-4">
          {n.essence && <p className="font-medium text-slate-800">{n.essence}</p>}
          {n.retrospective && <p className="prose-muted">{n.retrospective}</p>}
          {n.forecast && (
            <p className="prose-muted">
              <span className="font-semibold text-slate-700">Прогноз: </span>
              {n.forecast}
            </p>
          )}
          {n.risks_of_ignoring && (
            <p className="rounded-lg border border-rose-100 bg-rose-50 px-3 py-2 text-rose-700">
              <span className="font-semibold">Риск бездействия: </span>
              {n.risks_of_ignoring}
            </p>
          )}
        </div>
      )}

      {n.strategic_options && n.strategic_options.length > 0 && (
        <div>
          <h4 className="eyebrow mb-2">Стратегические варианты</h4>
          <ul className="space-y-2">
            {n.strategic_options.map((option) => (
              <li key={option.label} className="rounded-xl border border-slate-200 bg-white p-3">
                <div className="font-semibold text-slate-900">{option.label}</div>
                <div className="prose-muted">{option.description}</div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {d.related_signals.length > 0 && (
        <div>
          <h4 className="eyebrow mb-2">Сигналы-точки ({d.related_signals.length})</h4>
          <ul className="space-y-1">
            {d.related_signals.slice(0, 8).map((signal) => (
              <li key={signal.signal_id} className="prose-muted text-xs">
                {signal.date} —{" "}
                {signal.source_url ? (
                  <a
                    href={signal.source_url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-sber-700 hover:text-sber-800 hover:underline"
                  >
                    {signal.raw_snippet ?? signal.signal_id}
                  </a>
                ) : (
                  (signal.raw_snippet ?? signal.signal_id)
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex items-center gap-2 border-t border-slate-100 pt-3">
        <span className="text-xs text-slate-400">
          создано {new Date(d.created_at).toLocaleDateString("ru-RU")}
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

export default function StrategicBriefings() {
  const briefings = useQuery({ queryKey: ["strategic", "list"], queryFn: fetchBriefings });
  const [openId, setOpenId] = useState<string | null>(null);
  const items: BriefingPreview[] = briefings.data?.items ?? [];

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Стратегические досье</h1>
          <p className="mt-1 text-sm text-slate-500">
            Медленные устойчивые тренды: тайм-серии, статистические тесты, согласованность
            источников.
          </p>
        </div>
        {briefings.data && (
          <div className="card px-4 py-2">
            <div className="text-2xl font-bold leading-none text-sber-700">{items.length}</div>
            <div className="text-[11px] font-medium text-slate-400">действующих досье</div>
          </div>
        )}
      </div>

      {briefings.isLoading && <p className="text-sm text-slate-400">Загрузка…</p>}
      {briefings.error != null && (
        <p className="text-sm text-rose-600">Не удалось получить список досье</p>
      )}
      {briefings.data && items.length === 0 && (
        <p className="text-sm text-slate-400">
          Досье пока нет — стратегический анализ ещё не находил устойчивых трендов.
        </p>
      )}

      <ul className="space-y-3">
        {items.map((item) => (
          <li key={item.id} className="card card-hoverable p-4 sm:p-5">
            <div className="flex items-start gap-4">
              <div className="flex shrink-0 flex-col gap-1.5">
                <span className="rounded-full border border-sber-200 bg-sber-50 px-2.5 py-0.5 text-xs font-semibold text-sber-800">
                  Сила: {item.trend_strength != null ? item.trend_strength.toFixed(2) : "—"}
                </span>
                <span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-800">
                  Важность: {item.business_impact != null ? item.business_impact.toFixed(2) : "—"}
                </span>
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-[15px] font-semibold leading-snug text-slate-900">
                  {item.headline ?? item.theme.name}
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs text-slate-400">
                  <span className="tag">{item.theme.name}</span>
                  <span>{item.duration_months ?? "—"} мес.</span>
                  <span className="text-slate-300">·</span>
                  <span>наклон {item.sen_slope ?? "—"}/мес</span>
                  {item.related_b_goal_names.length > 0 && (
                    <>
                      <span className="text-slate-300">·</span>
                      <span>цели: {item.related_b_goal_names.join(", ")}</span>
                    </>
                  )}
                  {item.status !== "new" && (
                    <>
                      <span className="text-slate-300">·</span>
                      <span>{item.status}</span>
                    </>
                  )}
                </div>
              </div>
              <button onClick={() => setOpenId(openId === item.id ? null : item.id)} className="btn-secondary shrink-0">
                {openId === item.id ? "Свернуть" : "Открыть досье"}
              </button>
            </div>
            {openId === item.id && <BriefingCard id={item.id} />}
          </li>
        ))}
      </ul>
    </div>
  );
}
