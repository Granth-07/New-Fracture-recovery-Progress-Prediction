import type { ReactNode } from "react";

export type SemanticTone = "neutral" | "accent" | "success" | "warning" | "danger";

export function WristRehabMark({ className = "h-7 w-7" }: { className?: string }) {
  return (
    <svg viewBox="0 0 28 28" fill="none" aria-hidden="true" className={className}>
      <rect x="2" y="2" width="24" height="24" rx="6" className="fill-teal-700" />
      <path
        d="M7.5 16.5H14.5L19.5 11.5"
        stroke="#ffffff"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="7.5" cy="16.5" r="2" fill="#99f6e4" />
      <circle cx="14.5" cy="16.5" r="2.2" fill="#ffffff" />
      <circle cx="19.5" cy="11.5" r="2" fill="#99f6e4" />
    </svg>
  );
}

export function StatusIcon({
  tone,
  className = "h-4 w-4 shrink-0",
}: {
  tone: SemanticTone;
  className?: string;
}) {
  if (tone === "danger") {
    return (
      <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className={className}>
        <path
          fillRule="evenodd"
          d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16ZM8.28 7.22a.75.75 0 0 0-1.06 1.06L8.94 10l-1.72 1.72a.75.75 0 1 0 1.06 1.06L10 11.06l1.72 1.72a.75.75 0 1 0 1.06-1.06L11.06 10l1.72-1.72a.75.75 0 0 0-1.06-1.06L10 8.94 8.28 7.22Z"
          clipRule="evenodd"
        />
      </svg>
    );
  }
  if (tone === "warning") {
    return (
      <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className={className}>
        <path
          fillRule="evenodd"
          d="M8.485 2.495c.673-1.167 2.357-1.167 3.03 0l6.28 10.875c.673 1.167-.17 2.625-1.516 2.625H3.72c-1.347 0-2.189-1.458-1.515-2.625L8.485 2.495ZM10 6a.75.75 0 0 1 .75.75v3.5a.75.75 0 0 1-1.5 0v-3.5A.75.75 0 0 1 10 6Zm0 9a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z"
          clipRule="evenodd"
        />
      </svg>
    );
  }
  if (tone === "success") {
    return (
      <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className={className}>
        <path
          fillRule="evenodd"
          d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm3.857-9.809a.75.75 0 0 0-1.214-.882l-3.483 4.79-1.88-1.88a.75.75 0 1 0-1.06 1.061l2.5 2.5a.75.75 0 0 0 1.137-.089l4-5.5Z"
          clipRule="evenodd"
        />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className={className}>
      <path
        fillRule="evenodd"
        d="M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0Zm-7-4a1 1 0 1 1-2 0 1 1 0 0 1 2 0ZM9 9a.75.75 0 0 0 0 1.5h.253a.25.25 0 0 1 .244.304l-.459 2.066A1.75 1.75 0 0 0 10.747 15H11a.75.75 0 0 0 0-1.5h-.253a.25.25 0 0 1-.244-.304l.459-2.066A1.75 1.75 0 0 0 9.253 9H9Z"
        clipRule="evenodd"
      />
    </svg>
  );
}

const PILL_STYLES: Record<SemanticTone, string> = {
  neutral: "border-slate-200 bg-slate-100 text-slate-700",
  accent: "border-teal-200 bg-teal-50 text-teal-900",
  success: "border-emerald-200 bg-emerald-50 text-emerald-900",
  warning: "border-amber-200 bg-amber-50 text-amber-900",
  danger: "border-rose-200 bg-rose-50 text-rose-900",
};

export function StatusPill({
  children,
  tone = "neutral",
  withIcon = false,
  className = "",
}: {
  children: ReactNode;
  tone?: SemanticTone;
  withIcon?: boolean;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border px-2.5 py-0.5 text-xs font-medium ${PILL_STYLES[tone]} ${className}`}
    >
      {withIcon && <StatusIcon tone={tone} className="h-3.5 w-3.5 shrink-0" />}
      <span>{children}</span>
    </span>
  );
}

const BANNER_STYLES: Record<SemanticTone, string> = {
  neutral: "border-slate-200 bg-slate-50 text-slate-800",
  accent: "border-teal-200 bg-teal-50/70 text-teal-950",
  success: "border-emerald-200 bg-emerald-50 text-emerald-950",
  warning: "border-amber-200 bg-amber-50 text-amber-950",
  danger: "border-rose-200 bg-rose-50 text-rose-950",
};

export function NoticeBanner({
  title,
  children,
  tone = "neutral",
  role,
  className = "",
}: {
  title?: string;
  children: ReactNode;
  tone?: SemanticTone;
  role?: "alert" | "status";
  className?: string;
}) {
  return (
    <div
      role={role}
      className={`flex items-start gap-2.5 rounded-lg border px-4 py-3 text-xs leading-relaxed ${BANNER_STYLES[tone]} ${className}`}
    >
      <StatusIcon tone={tone} className="mt-0.5 h-4 w-4 shrink-0" />
      <div className="min-w-0 flex-1 space-y-1">
        {title && <p className="font-semibold">{title}</p>}
        <div>{children}</div>
      </div>
    </div>
  );
}

export function PageHeader({
  title,
  subtitle,
  badge,
  actions,
}: {
  title: string;
  subtitle?: string;
  badge?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 pb-4">
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className="text-xl font-semibold tracking-tight text-slate-900">{title}</h2>
          {badge}
        </div>
        {subtitle && <p className="max-w-3xl text-sm text-slate-600">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function SurfaceCard({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-lg border border-slate-200 bg-white shadow-sm ${className}`}>
      {children}
    </section>
  );
}
