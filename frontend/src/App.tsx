import type { ReactNode } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import TacticalFeed from "./pages/TacticalFeed";
import StrategicBriefings from "./pages/StrategicBriefings";
import AdminDashboard from "./pages/AdminDashboard";
// MVP: контур «Рассинхрон целей» отключён (решение 2026-07-15). Страница
// SyncReport.tsx и её API сохранены. Чтобы вернуть: раскомментируй импорт,
// nav-пункт и маршрут ниже (а во backend — router в app/main.py).
// import SyncReport from "./pages/SyncReport";

function TacticalIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="none" className="h-4 w-4">
      <path
        d="M10 2v3M10 15v3M2 10h3M15 10h3M4.5 4.5l2 2M13.5 13.5l2 2M4.5 15.5l2-2M13.5 6.5l2-2"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <circle cx="10" cy="10" r="3" stroke="currentColor" strokeWidth="1.6" />
    </svg>
  );
}

function StrategicIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="none" className="h-4 w-4">
      <path
        d="M3 15.5 8 9l3.5 3L17 5"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path d="M12.5 5H17v4.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function SystemIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="none" className="h-4 w-4">
      <circle cx="10" cy="10" r="2.4" stroke="currentColor" strokeWidth="1.6" />
      <path
        d="M10 2.5v2M10 15.5v2M17.5 10h-2M4.5 10h-2M15.1 4.9l-1.4 1.4M6.3 13.7l-1.4 1.4M15.1 15.1l-1.4-1.4M6.3 6.3 4.9 4.9"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}

function RadarMark() {
  return (
    <span className="relative flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-sber-400 to-sber-700 shadow-sm">
      <svg viewBox="0 0 20 20" fill="none" className="h-5 w-5 text-white">
        <circle cx="10" cy="10" r="7.5" stroke="currentColor" strokeOpacity="0.55" strokeWidth="1.2" />
        <circle cx="10" cy="10" r="4.5" stroke="currentColor" strokeOpacity="0.75" strokeWidth="1.2" />
        <circle cx="10" cy="10" r="1.6" fill="currentColor" />
      </svg>
    </span>
  );
}

const navItems: { to: string; label: string; icon: () => ReactNode }[] = [
  { to: "/tactical", label: "Тактика", icon: TacticalIcon },
  { to: "/strategic", label: "Стратегия", icon: StrategicIcon },
];

export default function App() {
  return (
    <div className="min-h-screen text-slate-900">
      <header className="sticky top-0 z-10 border-b border-slate-200/70 bg-white/85 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-8 gap-y-2 px-6 py-3">
          <div className="flex items-center gap-2.5">
            <RadarMark />
            <div className="leading-tight">
              <div className="font-bold tracking-tight text-slate-900">Strategic Radar</div>
              <div className="text-[11px] font-medium text-slate-400">мониторинг внешнего инфополя</div>
            </div>
          </div>
          <nav className="flex flex-wrap gap-1">
            {navItems.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) =>
                    `flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-sm font-medium transition-colors ${
                      isActive
                        ? "bg-sber-50 text-sber-800 ring-1 ring-inset ring-sber-200"
                        : "text-slate-500 hover:bg-slate-100 hover:text-slate-800"
                    }`
                  }
                >
                  <Icon />
                  {item.label}
                </NavLink>
              );
            })}
          </nav>
          <NavLink
            to="/admin"
            className={({ isActive }) =>
              `ml-auto flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-sm font-medium transition-colors ${
                isActive
                  ? "bg-slate-900 text-white shadow-sm"
                  : "text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              }`
            }
          >
            <SystemIcon />
            Система
          </NavLink>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-8">
        <Routes>
          <Route path="/" element={<Navigate to="/tactical" replace />} />
          <Route path="/tactical" element={<TacticalFeed />} />
          <Route path="/strategic" element={<StrategicBriefings />} />
          {/* MVP: рассинхрон отключён — <Route path="/sync" element={<SyncReport />} /> */}
          <Route path="/admin" element={<AdminDashboard />} />
        </Routes>
      </main>
    </div>
  );
}
