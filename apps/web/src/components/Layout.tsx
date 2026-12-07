import { displayText } from "../lib/displayText";
import { useState, type ReactNode } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";

import { useAuth } from "../features/auth/AuthContext";
import { StatusPill, WristRehabMark } from "./ui";

interface NavItem {
  to: string;
  label: string;
  icon: (props: { className?: string }) => ReactNode;
}

function IconDashboard({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className={className}>
      <path d="M3 3.75A.75.75 0 0 1 3.75 3h4.5a.75.75 0 0 1 .75.75v4.5a.75.75 0 0 1-.75.75h-4.5A.75.75 0 0 1 3 8.25v-4.5ZM3 12.75a.75.75 0 0 1 .75-.75h4.5a.75.75 0 0 1 .75.75v3.5a.75.75 0 0 1-.75.75h-4.5A.75.75 0 0 1 3 16.25v-3.5ZM11 3.75A.75.75 0 0 1 11.75 3h4.5a.75.75 0 0 1 .75.75v3.5a.75.75 0 0 1-.75.75h-4.5A.75.75 0 0 1 11 7.25v-3.5ZM11 11.75a.75.75 0 0 1 .75-.75h4.5a.75.75 0 0 1 .75.75v4.5a.75.75 0 0 1-.75.75h-4.5a.75.75 0 0 1-.75-.75v-4.5Z" />
    </svg>
  );
}

function IconXray({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className={className}>
      <path
        fillRule="evenodd"
        d="M1 5.25A2.25 2.25 0 0 1 3.25 3h13.5A2.25 2.25 0 0 1 19 5.25v9.5A2.25 2.25 0 0 1 16.75 17H3.25A2.25 2.25 0 0 1 1 14.75v-9.5Zm1.5 5.81v3.69c0 .414.336.75.75.75h13.5a.75.75 0 0 0 .75-.75v-2.69l-2.22-2.219a.75.75 0 0 0-1.06 0l-1.91 1.909.47.47a.75.75 0 1 1-1.06 1.06L6.53 8.091a.75.75 0 0 0-1.06 0l-2.97 2.97ZM12 7a1 1 0 1 1-2 0 1 1 0 0 1 2 0Z"
        clipRule="evenodd"
      />
    </svg>
  );
}

function IconExercise({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className={className}>
      <path d="M11.983 1.907a.75.75 0 0 0-1.292-.657l-8.5 9.5A.75.75 0 0 0 2.75 12h6.572l-1.305 6.093a.75.75 0 0 0 1.292.657l8.5-9.5A.75.75 0 0 0 17.25 8h-6.572l1.305-6.093Z" />
    </svg>
  );
}

function IconProgress({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className={className}>
      <path d="M15.5 2A1.5 1.5 0 0 0 14 3.5v13a1.5 1.5 0 0 0 1.5 1.5h1a1.5 1.5 0 0 0 1.5-1.5v-13A1.5 1.5 0 0 0 16.5 2h-1ZM9.5 6A1.5 1.5 0 0 0 8 7.5v9A1.5 1.5 0 0 0 9.5 18h1a1.5 1.5 0 0 0 1.5-1.5v-9A1.5 1.5 0 0 0 10.5 6h-1ZM3.5 10A1.5 1.5 0 0 0 2 11.5v5A1.5 1.5 0 0 0 3.5 18h1A1.5 1.5 0 0 0 6 16.5v-5A1.5 1.5 0 0 0 4.5 10h-1Z" />
    </svg>
  );
}

function IconClinician({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className={className}>
      <path
        fillRule="evenodd"
        d="M6 3.75A2.75 2.75 0 0 1 8.75 1h2.5A2.75 2.75 0 0 1 14 3.75v.443c.572.055 1.14.122 1.706.2C17.053 4.582 18 5.75 18 7.07v3.469c0 1.126-.694 2.191-1.83 2.54-1.952.599-4.024.921-6.17.921s-4.219-.322-6.17-.921C2.694 12.73 2 11.665 2 10.539V7.07c0-1.321.947-2.489 2.294-2.676A41.047 41.047 0 0 1 6 4.193V3.75Zm6.5 0v.325a41.622 41.622 0 0 0-5 0V3.75c0-.69.56-1.25 1.25-1.25h2.5c.69 0 1.25.56 1.25 1.25ZM10 10a1 1 0 0 0-1 1v.01a1 1 0 0 0 2 0V11a1 1 0 0 0-1-1Z"
        clipRule="evenodd"
      />
      <path d="M3 15.055v-.684c.126.053.255.1.39.142 2.092.642 4.313.987 6.61.987 2.297 0 4.518-.345 6.61-.987.135-.041.264-.089.39-.142v.684c0 1.347-.985 2.53-2.363 2.686a41.454 41.454 0 0 1-9.274 0C3.985 17.585 3 16.402 3 15.055Z" />
    </svg>
  );
}

function IconResearch({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className={className}>
      <path d="M10.75 16.82A7.462 7.462 0 0 1 15 15.5c.71 0 1.396.098 2.046.282A.75.75 0 0 0 18 15.06v-11a.75.75 0 0 0-.546-.721A9.006 9.006 0 0 0 15 3a8.963 8.963 0 0 0-4.25 1.065V16.82ZM9.25 4.065A8.963 8.963 0 0 0 5 3c-.85 0-1.673.118-2.454.339A.75.75 0 0 0 2 4.06v11a.75.75 0 0 0 .954.721A7.506 7.506 0 0 1 5 15.5c1.579 0 3.042.487 4.25 1.32V4.065Z" />
    </svg>
  );
}

function IconDiagnostics({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className={className}>
      <path
        fillRule="evenodd"
        d="M2 4.25A2.25 2.25 0 0 1 4.25 2h11.5A2.25 2.25 0 0 1 18 4.25v8.5A2.25 2.25 0 0 1 15.75 15h-3.105a3.501 3.501 0 0 0 1.1 1.677A.75.75 0 0 1 13.26 18H6.74a.75.75 0 0 1-.484-1.323A3.501 3.501 0 0 0 7.355 15H4.25A2.25 2.25 0 0 1 2 12.75v-8.5Zm1.5 0a.75.75 0 0 1 .75-.75h11.5a.75.75 0 0 1 .75.75v7.5a.75.75 0 0 1-.75.75H4.25a.75.75 0 0 1-.75-.75v-7.5Z"
        clipRule="evenodd"
      />
    </svg>
  );
}

function getPageLabel(pathname: string): string {
  if (pathname === "/") return "Dashboard";
  if (
    pathname.startsWith("/xrays") ||
    pathname.startsWith("/scans") ||
    pathname.startsWith("/cases")
  ) {
    return "X-rays & Wrist Cases";
  }
  if (pathname.startsWith("/exercises")) return "Exercises";
  if (pathname.startsWith("/progress")) return "Functional Progress";
  if (pathname.startsWith("/clinician-review")) return "Clinician Archive & Admin";
  if (pathname.startsWith("/admin")) return "Account Administration";
  if (pathname.startsWith("/models")) return "Research & Models";
  if (pathname.startsWith("/diagnostics")) return "System Diagnostics";
  return "Wrist Rehabilitation";
}

function SidebarContent({ onNavigate }: { onNavigate?: () => void }) {
  const { user, signOut } = useAuth();
  const isAdmin = user?.role === "admin";

  // Clinician Review is intentionally removed from primary navigation in the
  // patient-first workflow; admin account management stays under Research & System.
  const primaryItems: NavItem[] = [
    { to: "/", label: "Dashboard", icon: IconDashboard },
    { to: "/xrays", label: "X-rays & Prescriptions", icon: IconXray },
    { to: "/exercises", label: "Exercises", icon: IconExercise },
    { to: "/progress", label: "Progress", icon: IconProgress },
  ];

  const secondaryItems: NavItem[] = [
    { to: "/models", label: "Research", icon: IconResearch },
    { to: "/diagnostics", label: "Diagnostics", icon: IconDiagnostics },
    ...(isAdmin ? [{ to: "/admin", label: "Admin", icon: IconClinician }] : []),
  ];

  const renderNavLink = (item: NavItem) => {
    const Icon = item.icon;
    return (
      <NavLink
        key={item.to}
        to={item.to}
        end={item.to === "/"}
        onClick={onNavigate}
        className={({ isActive }) =>
          `flex items-center gap-2.5 whitespace-nowrap rounded-md px-3 py-2 text-sm font-medium transition-colors ${
            isActive
              ? "bg-teal-50 text-teal-900 ring-1 ring-inset ring-teal-200"
              : "text-slate-700 hover:bg-slate-100 hover:text-slate-900"
          }`
        }
      >
        <Icon className="h-4 w-4 shrink-0" />
        <span>{item.label}</span>
      </NavLink>
    );
  };

  return (
    <div className="flex h-full flex-col">
      {/* Brand Block */}
      <div className="flex items-center gap-2.5 border-b border-slate-200 px-4 py-4">
        <WristRehabMark className="h-7 w-7 shrink-0" />
        <div className="min-w-0">
          <h1 className="whitespace-nowrap text-sm font-semibold tracking-tight text-slate-900">
            Wrist Rehabilitation
          </h1>
          <p className="text-[11px] font-medium text-slate-500">Research Prototype</p>
        </div>
      </div>

      {/* Role-Aware Navigation */}
      <nav aria-label="Main navigation" className="flex-1 space-y-6 overflow-y-auto px-3 py-4">
        <div>
          <p className="px-3 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Care Pathway
          </p>
          <div className="mt-2 space-y-1">{primaryItems.map(renderNavLink)}</div>
        </div>

        <div>
          <p className="px-3 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Research &amp; System
          </p>
          <div className="mt-2 space-y-1">{secondaryItems.map(renderNavLink)}</div>
        </div>
      </nav>

      {/* Compact Account Area */}
      <div className="border-t border-slate-200 bg-slate-50/70 p-3">
        {user ? (
          <div className="space-y-2.5">
            <div className="min-w-0">
              <p
                className="truncate text-xs font-semibold text-slate-900"
                title={displayText(user.full_name)}
              >
                {displayText(user.full_name)}
              </p>
              <div className="mt-1 flex items-center justify-between gap-2">
                <StatusPill
                  tone={user.is_demo_account ? "warning" : isAdmin ? "accent" : "neutral"}
                  className="uppercase"
                >
                  {user.is_demo_account ? "Demo Mode" : user.role}
                </StatusPill>
                <button
                  type="button"
                  onClick={() => {
                    void signOut();
                    onNavigate?.();
                  }}
                  className="whitespace-nowrap rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
                >
                  Sign out
                </button>
              </div>
            </div>
          </div>
        ) : (
          <div className="space-y-1.5 px-1">
            <p className="text-xs font-medium text-slate-700">Guest session</p>
            <p className="text-[11px] text-slate-500">
              Sign in from Dashboard to manage wrist cases or clinician reviews.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

export function Layout({ children }: { children?: ReactNode }) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const { user } = useAuth();
  const location = useLocation();
  const pageTitle = getPageLabel(location.pathname);

  return (
    <div className="flex min-h-screen bg-canvas text-slate-900">
      {/* Desktop Fixed Sidebar */}
      <aside className="hidden w-60 shrink-0 border-r border-slate-200 bg-white lg:block">
        <div className="sticky top-0 h-screen">
          <SidebarContent />
        </div>
      </aside>

      {/* Mobile & Tablet Navigation Drawer */}
      {drawerOpen && (
        <div
          className="fixed inset-0 z-50 flex lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Navigation menu"
        >
          <button
            type="button"
            aria-label="Close navigation backdrop"
            className="fixed inset-0 bg-slate-900/40"
            onClick={() => setDrawerOpen(false)}
          />
          <div className="relative z-10 flex w-64 max-w-[82vw] flex-col border-r border-slate-200 bg-white shadow-lg">
            <button
              type="button"
              onClick={() => setDrawerOpen(false)}
              aria-label="Close navigation menu"
              className="absolute right-3 top-3.5 rounded-md p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
            >
              <svg viewBox="0 0 20 20" fill="currentColor" className="h-5 w-5" aria-hidden="true">
                <path d="M6.28 5.22a.75.75 0 0 0-1.06 1.06L8.94 10l-3.72 3.72a.75.75 0 1 0 1.06 1.06L10 11.06l3.72 3.72a.75.75 0 1 0 1.06-1.06L11.06 10l3.72-3.72a.75.75 0 0 0-1.06-1.06L10 8.94 6.28 5.22Z" />
              </svg>
            </button>
            <SidebarContent onNavigate={() => setDrawerOpen(false)} />
          </div>
        </div>
      )}

      {/* Main Content Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Clean Minimal Top Bar */}
        <header className="sticky top-0 z-30 border-b border-slate-200 bg-white">
          <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-3 px-4 sm:px-6 lg:px-8">
            <div className="flex min-w-0 items-center gap-3">
              <button
                type="button"
                onClick={() => setDrawerOpen(true)}
                aria-label="Open navigation menu"
                className="inline-flex items-center justify-center rounded-md border border-slate-200 bg-white p-1.5 text-slate-700 hover:bg-slate-100 lg:hidden"
              >
                <svg viewBox="0 0 20 20" fill="currentColor" className="h-5 w-5" aria-hidden="true">
                  <path
                    fillRule="evenodd"
                    d="M2 4.75A.75.75 0 0 1 2.75 4h14.5a.75.75 0 0 1 0 1.5H2.75A.75.75 0 0 1 2 4.75ZM2 10a.75.75 0 0 1 .75-.75h14.5a.75.75 0 0 1 0 1.5H2.75A.75.75 0 0 1 2 10Zm0 5.25a.75.75 0 0 1 .75-.75h14.5a.75.75 0 0 1 0 1.5H2.75a.75.75 0 0 1-.75-.75Z"
                    clipRule="evenodd"
                  />
                </svg>
              </button>
              <span className="truncate text-sm font-medium text-slate-700">{pageTitle}</span>
            </div>

            <div className="flex shrink-0 items-center gap-2">
              <span className="hidden whitespace-nowrap rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-900 sm:inline-flex">
                Research prototype · Function tracking only
              </span>
              <span className="inline-flex whitespace-nowrap rounded-md border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-900 sm:hidden">
                Research Prototype
              </span>
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6 lg:px-8">
          {user?.is_demo_account && (
            <div
              role="status"
              className="mb-5 rounded-lg border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs text-amber-950"
            >
              <strong className="font-semibold">Temporary Isolated Demo Workspace Active:</strong>{" "}
              This visitor session uses a separate sample workspace that expires automatically and
              is never shared with other visitors or real patient cases.{" "}
              <strong className="font-semibold">
                Do not upload personal X-rays or private medical documents in demo mode.
              </strong>
            </div>
          )}
          {children ?? <Outlet />}
        </main>

        <footer className="border-t border-slate-200 bg-white">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs text-slate-500 sm:px-6 lg:px-8">
            <span>BCD705 · SIH 2026 PS 26200 · Wrist Rehabilitation Scope</span>
            <span>Research prototype — clinical validation not established</span>
          </div>
        </footer>
      </div>
    </div>
  );
}
