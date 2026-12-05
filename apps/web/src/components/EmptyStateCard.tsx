interface EmptyStateCardProps {
  title: string;
  statusLabel: string;
  description: string;
  requirements: string[];
}

export function EmptyStateCard({
  title,
  statusLabel,
  description,
  requirements,
}: EmptyStateCardProps) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold text-slate-900">{title}</h2>
        <span className="inline-flex items-center rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-800">
          {statusLabel}
        </span>
      </div>
      <p className="mt-2 text-sm text-slate-600">{description}</p>
      <div className="mt-4 rounded-lg bg-slate-50 p-4">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Required before activation
        </h3>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700">
          {requirements.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </div>
    </section>
  );
}
