import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CartesianGrid,
  Line,
  LineChart,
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
}: {
  label: string;
  value: number | null;
  tone: "strength" | "impact";
}) {
  const colors =
    tone === "strength"
      ? "bg-indigo-100 text-indigo-700"
      : "bg-amber-100 text-amber-700";
  return (
    <span className={`rounded px-2 py-0.5 text-xs font-semibold ${colors}`}>
      {label}: {value != null ? value.toFixed(2) : "—"}
    </span>
  );
}

function Factor({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="text-center">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="font-mono text-sm">{value?.toFixed(2) ?? "—"}</div>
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
    return <p className="py-3 text-sm text-red-600">Не удалось загрузить досье</p>;
  const d = details.data;
  const chartData = d.time_series.labels.map((label, i) => ({
    month: label,
    value: d.time_series.values[i],
  }));
  const n = d.narrative;

  return (
    <div className="mt-4 space-y-5 border-t border-slate-100 pt-4 text-sm">
      <div className="flex flex-wrap gap-3">
        <div className="rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2">
          <div className="text-xs text-indigo-600">Сила тренда</div>
          <div className="text-xl font-bold text-indigo-800">
            {d.trend_strength?.toFixed(2) ?? "—"}
          </div>
          <div className="text-[11px] text-indigo-500">есть ли тренд в мире</div>
        </div>
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2">
          <div className="text-xs text-amber-600">Значимость для банка</div>
          <div className="text-xl font-bold text-amber-800">
            {d.business_impact?.toFixed(2) ?? "—"}
          </div>
          <div className="text-[11px] text-amber-500">насколько это касается нас</div>
        </div>
      </div>

      <div>
        <h4 className="mb-2 font-medium text-slate-700">
          Тайм-серия за {d.time_series.labels.length} мес. ({d.time_series.unit})
        </h4>
        <div className="h-56 w-full">
          <ResponsiveContainer>
            <LineChart data={chartData} margin={{ top: 4, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="month" tick={{ fontSize: 11 }} minTickGap={24} />
              <YAxis tick={{ fontSize: 11 }} width={36} />
              <Tooltip />
              <Line
                type="monotone"
                dataKey="value"
                stroke="#4f46e5"
                strokeWidth={2}
                dot={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div>
        <h4 className="mb-1 font-medium text-slate-700">Разбор факторов</h4>
        <div className="flex flex-wrap gap-6">
          <Factor label="Persistence" value={d.score_breakdown.persistence} />
          <Factor label="Duration" value={d.score_breakdown.duration} />
          <Factor label="StructuralBreak" value={d.score_breakdown.structural_break_score} />
          <Factor label="SourceAgreement" value={d.score_breakdown.source_agreement} />
          <Factor label="StrategicRelevance" value={d.score_breakdown.strategic_relevance} />
        </div>
        <p className="mt-2 text-xs text-slate-500">
          Манн-Кендалл p={d.trend_stats.mann_kendall_p} · наклон Сена{" "}
          {d.trend_stats.sen_slope} / мес ·{" "}
          {d.trend_stats.source_agreement_details
            .map((s) => `${s.source_type}: ${s.trend}`)
            .join(" · ")}
        </p>
      </div>

      {(n.essence || n.retrospective || n.forecast) && (
        <div className="space-y-2">
          {n.essence && <p>{n.essence}</p>}
          {n.retrospective && <p className="text-slate-600">{n.retrospective}</p>}
          {n.forecast && (
            <p>
              <span className="font-medium text-slate-700">Прогноз: </span>
              {n.forecast}
            </p>
          )}
          {n.risks_of_ignoring && (
            <p className="text-red-700">
              <span className="font-medium">Риск бездействия: </span>
              {n.risks_of_ignoring}
            </p>
          )}
        </div>
      )}

      {n.strategic_options && n.strategic_options.length > 0 && (
        <div>
          <h4 className="mb-1 font-medium text-slate-700">Стратегические варианты</h4>
          <ul className="space-y-2">
            {n.strategic_options.map((option) => (
              <li key={option.label} className="rounded-md border border-slate-200 p-2">
                <div className="font-medium">{option.label}</div>
                <div className="text-slate-600">{option.description}</div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {d.related_signals.length > 0 && (
        <div>
          <h4 className="mb-1 font-medium text-slate-700">
            Сигналы-точки ({d.related_signals.length})
          </h4>
          <ul className="space-y-1">
            {d.related_signals.slice(0, 8).map((signal) => (
              <li key={signal.signal_id} className="text-xs text-slate-600">
                {signal.date} —{" "}
                {signal.source_url ? (
                  <a
                    href={signal.source_url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-blue-600 underline"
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

      <div className="flex items-center gap-2">
        <span className="text-xs text-slate-400">
          создано {new Date(d.created_at).toLocaleDateString("ru-RU")}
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

export default function StrategicBriefings() {
  const briefings = useQuery({ queryKey: ["strategic", "list"], queryFn: fetchBriefings });
  const [openId, setOpenId] = useState<string | null>(null);
  const items: BriefingPreview[] = briefings.data?.items ?? [];

  return (
    <div>
      <h1 className="mb-1 text-2xl font-bold text-slate-900">Стратегические досье</h1>
      <p className="mb-6 text-sm text-slate-500">
        Медленные устойчивые тренды: тайм-серии, статистические тесты, согласованность
        источников.
      </p>

      {briefings.isLoading && <p className="text-sm text-slate-400">Загрузка…</p>}
      {briefings.error != null && (
        <p className="text-sm text-red-600">Не удалось получить список досье</p>
      )}
      {briefings.data && items.length === 0 && (
        <p className="text-sm text-slate-400">
          Досье пока нет — стратегический анализ ещё не находил устойчивых трендов.
        </p>
      )}

      <ul className="space-y-3">
        {items.map((item) => (
          <li key={item.id} className="rounded-lg border border-slate-200 p-4">
            <div className="flex items-start gap-3">
              <div className="flex flex-col gap-1">
                <AxisPill label="Сила" value={item.trend_strength} tone="strength" />
                <AxisPill label="Важность" value={item.business_impact} tone="impact" />
              </div>
              <div className="min-w-0 flex-1">
                <div className="font-medium text-slate-900">
                  {item.headline ?? item.theme.name}
                </div>
                <div className="mt-1 text-xs text-slate-500">
                  {item.theme.name} · {item.duration_months ?? "—"} мес. · наклон{" "}
                  {item.sen_slope ?? "—"}/мес
                  {item.related_b_goal_names.length > 0 &&
                    ` · цели: ${item.related_b_goal_names.join(", ")}`}
                  {item.status !== "new" && ` · ${item.status}`}
                </div>
              </div>
              <button
                onClick={() => setOpenId(openId === item.id ? null : item.id)}
                className="rounded-md border border-slate-300 px-3 py-1 text-xs text-slate-600 hover:bg-slate-50"
              >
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
