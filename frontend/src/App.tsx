import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import TacticalFeed from "./pages/TacticalFeed";
import StrategicBriefings from "./pages/StrategicBriefings";
import AdminDashboard from "./pages/AdminDashboard";
// MVP: контур «Рассинхрон целей» отключён (решение 2026-07-15). Страница
// SyncReport.tsx и её API сохранены. Чтобы вернуть: раскомментируй импорт,
// nav-пункт и маршрут ниже (а во backend — router в app/main.py).
// import SyncReport from "./pages/SyncReport";

const navItems = [
  { to: "/tactical", label: "Тактика" },
  { to: "/strategic", label: "Стратегия" },
  // { to: "/sync", label: "Рассинхрон" },
];

export default function App() {
  return (
    <div className="min-h-screen bg-white text-slate-900">
      <header className="border-b border-slate-200">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-8 gap-y-2 px-6 py-3">
          <span className="font-bold">Strategic Radar</span>
          <nav className="flex flex-wrap gap-1">
            {navItems.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) =>
                  `rounded-md px-3 py-1.5 text-sm ${
                    isActive
                      ? "bg-slate-900 text-white"
                      : "text-slate-600 hover:bg-slate-100"
                  }`
                }
              >
                {item.label}
              </NavLink>
            ))}
          </nav>
          <NavLink
            to="/admin"
            className={({ isActive }) =>
              `ml-auto rounded-md px-3 py-1.5 text-sm ${
                isActive ? "bg-slate-900 text-white" : "text-slate-400 hover:bg-slate-100"
              }`
            }
          >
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
