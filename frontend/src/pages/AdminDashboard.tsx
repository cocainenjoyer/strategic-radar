import { useQuery } from "@tanstack/react-query";
import {
  fetchLlmUsage,
  fetchSourcesHealth,
  fetchStats,
  type SourceHealth,
} from "../api/admin";

function Tile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="card p-4">
      <div className="text-xs font-medium text-slate-500">{label}</div>
      <div className="mt-1 text-2xl font-bold text-slate-900">{value}</div>
      {hint && <div className="mt-0.5 text-xs text-slate-400">{hint}</div>}
    </div>
  );
}

const statusStyle: Record<SourceHealth["status"], string> = {
  healthy: "bg-sber-50 text-sber-800 border border-sber-200",
  stale: "bg-amber-50 text-amber-700 border border-amber-200",
  no_documents: "bg-slate-100 text-slate-500 border border-slate-200",
  disabled: "bg-slate-100 text-slate-400 border border-slate-200",
};

const statusLabel: Record<SourceHealth["status"], string> = {
  healthy: "здоров",
  stale: "устарел",
  no_documents: "нет документов",
  disabled: "выключен",
};

export default function AdminDashboard() {
  const stats = useQuery({ queryKey: ["admin", "stats"], queryFn: fetchStats });
  const sources = useQuery({ queryKey: ["admin", "sources"], queryFn: fetchSourcesHealth });
  const usage = useQuery({ queryKey: ["admin", "usage"], queryFn: () => fetchLlmUsage(7) });

  return (
    <div>
      <h1 className="mb-1 text-2xl font-bold tracking-tight text-slate-900">Система</h1>
      <p className="mb-6 text-sm text-slate-500">
        Метрики пайплайна: документы, источники, потребление токенов GigaChat.
      </p>

      {stats.isLoading && <p className="text-sm text-slate-400">Загрузка…</p>}
      {stats.error != null && (
        <p className="text-sm text-rose-600">Не удалось получить метрики</p>
      )}
      {stats.data && (
        <div className="mb-8 grid grid-cols-2 gap-3 md:grid-cols-5">
          <Tile
            label="Документов всего"
            value={String(stats.data.raw_documents_total)}
            hint={`+${stats.data.raw_documents_last_24h} за 24 ч`}
          />
          <Tile
            label="Очередь на LLM"
            value={String(stats.data.documents_pending)}
            hint={
              stats.data.documents_failed
                ? `${stats.data.documents_failed} с ошибками`
                : undefined
            }
          />
          <Tile
            label="Качество извлечения"
            value={
              stats.data.extraction_success_rate !== null
                ? `${Math.round(stats.data.extraction_success_rate * 100)}%`
                : "—"
            }
            hint={
              stats.data.average_extraction_latency_sec !== null
                ? `задержка ~${stats.data.average_extraction_latency_sec}с`
                : "LLM ещё не запускалась"
            }
          />
          <Tile
            label="Сигналов в графе"
            value={String(stats.data.signals_in_graph)}
            hint={`${stats.data.goals_in_graph} целей`}
          />
          <Tile
            label="Карточки / досье"
            value={`${stats.data.recommendations_today} / ${stats.data.briefings_this_week}`}
            hint="за день / за неделю"
          />
        </div>
      )}

      <section className="mb-8">
        <h2 className="mb-3 text-lg font-semibold text-slate-900">Источники</h2>
        {sources.data && (
          <div className="card overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-slate-500">
                <tr>
                  <th className="px-4 py-2.5 font-medium">Источник</th>
                  <th className="px-4 py-2.5 font-medium">Статус</th>
                  <th className="px-4 py-2.5 font-medium">Интервал</th>
                  <th className="px-4 py-2.5 font-medium">Последний успех</th>
                  <th className="px-4 py-2.5 font-medium">За 24 ч</th>
                  <th className="px-4 py-2.5 font-medium">Всего</th>
                </tr>
              </thead>
              <tbody>
                {sources.data.items.map((s) => (
                  <tr key={s.id} className="border-t border-slate-100">
                    <td className="px-4 py-2.5">
                      {s.name}
                      <span className="ml-1 text-xs text-slate-400">{s.id}</span>
                    </td>
                    <td className="px-4 py-2.5">
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${statusStyle[s.status]}`}
                      >
                        {statusLabel[s.status]}
                      </span>
                    </td>
                    <td className="px-4 py-2.5">{s.fetch_interval_minutes} мин</td>
                    <td className="px-4 py-2.5">
                      {s.last_success_at
                        ? new Date(s.last_success_at).toLocaleString("ru-RU")
                        : "—"}
                    </td>
                    <td className="px-4 py-2.5">{s.docs_last_24h}</td>
                    <td className="px-4 py-2.5">{s.docs_total}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section>
        <h2 className="mb-3 flex items-center gap-2 text-lg font-semibold text-slate-900">
          Токены GigaChat за 7 дней
          {usage.data && (
            <span className="rounded-full bg-sber-50 px-2.5 py-0.5 text-xs font-semibold text-sber-800">
              всего {usage.data.total_tokens.toLocaleString("ru-RU")}
            </span>
          )}
        </h2>
        {usage.data && usage.data.items.length === 0 && (
          <p className="text-sm text-slate-400">Вызовов LLM ещё не было.</p>
        )}
        {usage.data && usage.data.items.length > 0 && (
          <div className="card overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-slate-500">
                <tr>
                  <th className="px-4 py-2.5 font-medium">Операция</th>
                  <th className="px-4 py-2.5 font-medium">Вызовов</th>
                  <th className="px-4 py-2.5 font-medium">Prompt</th>
                  <th className="px-4 py-2.5 font-medium">Completion</th>
                  <th className="px-4 py-2.5 font-medium">Всего</th>
                  <th className="px-4 py-2.5 font-medium">Задержка</th>
                  <th className="px-4 py-2.5 font-medium">Ошибок</th>
                </tr>
              </thead>
              <tbody>
                {usage.data.items.map((u) => (
                  <tr key={u.operation} className="border-t border-slate-100">
                    <td className="px-4 py-2.5">
                      {u.operation}
                      {u.has_estimates && (
                        <span className="ml-1 text-xs text-amber-600" title="есть оценки">
                          ~
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5">{u.calls}</td>
                    <td className="px-4 py-2.5">{u.prompt_tokens.toLocaleString("ru-RU")}</td>
                    <td className="px-4 py-2.5">
                      {u.completion_tokens.toLocaleString("ru-RU")}
                    </td>
                    <td className="px-4 py-2.5 font-semibold text-slate-800">
                      {u.total_tokens.toLocaleString("ru-RU")}
                    </td>
                    <td className="px-4 py-2.5">
                      {u.avg_latency_sec !== null ? `${u.avg_latency_sec.toFixed(1)}с` : "—"}
                    </td>
                    <td className="px-4 py-2.5">{u.errors || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
