import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import TacticalFeed from "./pages/TacticalFeed";
import StrategicBriefings from "./pages/StrategicBriefings";
import SyncReport from "./pages/SyncReport";

const navItems = [
  { to: "/tactical", label: "Тактика" },
  { to: "/strategic", label: "Стратегия" },
  { to: "/sync", label: "Рассинхрон" },
];

export default function App() {
  return (
    <div className="min-h-screen bg-white text-slate-900">
      <header className="border-b border-slate-200">
        <div className="mx-auto flex max-w-6xl items-center gap-8 px-6 py-3">
          <span className="font-bold">Strategic Radar</span>
          <nav className="flex gap-1">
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
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-8">
        <Routes>
          <Route path="/" element={<Navigate to="/sync" replace />} />
          <Route path="/tactical" element={<TacticalFeed />} />
          <Route path="/strategic" element={<StrategicBriefings />} />
          <Route path="/sync" element={<SyncReport />} />
        </Routes>
      </main>
    </div>
  );
}
