import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";

import { useAuth } from "../features/auth/AuthContext";

const NAV_ITEMS = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/xrays", label: "X-rays", end: false },
  { to: "/exercises", label: "Exercises", end: false },
  { to: "/progress", label: "Progress", end: false },
  { to: "/models", label: "Models", end: false },
  { to: "/clinician-review", label: "Clinician Review", end: false },
] as const;

export function Layout() {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const { user, signOut } = useAuth();

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
      <div className="border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-950">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2">
          <span className="font-semibold">
            Research prototype only — clinical validation is not established.
          </span>
          <span className="text-amber-900">
            Webcam movement measures function, not bone healing or fracture union.
          </span>
        </div>
      </div>

      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wider text-sky-700">
              Wrist Fracture Rehabilitation
            </p>
            <h1 className="truncate text-base font-semibold text-slate-900 sm:text-lg">
              Functional Recovery Research Platform
            </h1>
          </div>

          <button
            type="button"
            className="inline-flex items-center rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-100 md:hidden"
            aria-expanded={mobileMenuOpen}
            aria-controls="primary-navigation"
            onClick={() => setMobileMenuOpen((open) => !open)}
          >
            {mobileMenuOpen ? "Close menu" : "Menu"}
          </button>

          <div className="hidden items-center gap-3 md:flex">
            <nav aria-label="Primary navigation" className="flex items-center gap-1">
              {NAV_ITEMS.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) =>
                    [
                      "rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                      isActive
                        ? "bg-sky-700 text-white"
                        : "text-slate-700 hover:bg-slate-100 hover:text-slate-900",
                    ].join(" ")
                  }
                >
                  {item.label}
                </NavLink>
              ))}
            </nav>

            {user && (
              <div className="flex items-center gap-2 border-l border-slate-200 pl-3 text-xs">
                <span className="font-medium text-slate-800">{user.full_name}</span>
                <span className="rounded bg-slate-100 px-2 py-0.5 font-mono uppercase text-slate-700">
                  {user.role}
                </span>
                <button
                  type="button"
                  onClick={() => void signOut()}
                  className="rounded border border-slate-300 px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100"
                >
                  Sign out
                </button>
              </div>
            )}
          </div>
        </div>

        {mobileMenuOpen && (
          <nav
            id="primary-navigation"
            aria-label="Mobile primary navigation"
            className="border-t border-slate-200 bg-white px-4 py-2 md:hidden"
          >
            <div className="flex flex-col gap-1">
              {NAV_ITEMS.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  onClick={() => setMobileMenuOpen(false)}
                  className={({ isActive }) =>
                    [
                      "rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                      isActive
                        ? "bg-sky-700 text-white"
                        : "text-slate-700 hover:bg-slate-100 hover:text-slate-900",
                    ].join(" ")
                  }
                >
                  {item.label}
                </NavLink>
              ))}
              {user && (
                <div className="mt-2 flex items-center justify-between border-t border-slate-200 pt-2 text-xs">
                  <span>
                    {user.full_name} ({user.role})
                  </span>
                  <button
                    type="button"
                    onClick={() => void signOut()}
                    className="rounded border border-slate-300 px-2 py-1 font-medium text-slate-700"
                  >
                    Sign out
                  </button>
                </div>
              )}
            </div>
          </nav>
        )}
      </header>

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6">
        <Outlet />
      </main>

      <footer className="border-t border-slate-200 bg-white px-4 py-4 text-xs text-slate-500">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2">
          <span>
            Academic Project BCD705 / SIH 2026 PS 26200 — Initial Anatomical Scope: Wrist Only
          </span>
          <span>Phase 2 Auth, Cases &amp; Private Uploads (ML Pipelines Pending Later Phases)</span>
        </div>
      </footer>
    </div>
  );
}
