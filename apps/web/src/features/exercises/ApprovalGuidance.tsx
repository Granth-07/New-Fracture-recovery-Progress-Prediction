import { Link } from "react-router-dom";
import { resolveApiUrl, type PrescriptionSummary, type TodayAvailability } from "../../lib/api";

export function ApprovalGuidance({
  caseId,
  availability,
  clarificationReasons = [],
  prescription = null,
}: {
  caseId: string;
  availability: TodayAvailability;
  clarificationReasons?: string[];
  prescription?: PrescriptionSummary | null;
}) {
  const rxAnchor = `/xrays#prescription-${caseId}`;
  const isClarification = availability === "needs_clarification";
  const isInstructionsNeeded = availability === "no_active_plan";

  return (
    <section
      aria-label="Prescription guidance"
      className={`rounded-lg border p-4 text-sm text-slate-800 ${
        isClarification ? "border-rose-200 bg-rose-50" : "border-teal-200 bg-teal-50/70"
      }`}
    >
      <h4 className="font-semibold text-slate-900">
        {isClarification
          ? "What is missing?"
          : isInstructionsNeeded
            ? "Add your doctor's instructions to unlock exercises"
            : "Exercise Schedule Guidance"}
      </h4>

      {isClarification && clarificationReasons.length > 0 && (
        <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-rose-900">
          {clarificationReasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      )}

      {!isClarification && (
        <p className="mt-2 text-xs text-slate-700">
          {isInstructionsNeeded
            ? "Upload your doctor-provided rehabilitation prescription or enter the instructions manually. X-ray reports alone describe bone findings and cannot substitute for movement instructions."
            : availability === "scheduled"
              ? "Your recorded exercise schedule starts on its recorded future start date."
              : availability === "paused"
                ? "This exercise plan is currently paused. Resume it below or update your recorded instructions."
                : availability === "expired"
                  ? "This plan's effective period has ended. Add or review updated instructions from your doctor before continuing."
                  : "Review or add your doctor's written instructions to organize your exercise schedule."}
        </p>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-3 text-xs">
        <Link
          to={rxAnchor}
          className="rounded-md bg-teal-700 px-3 py-1.5 font-semibold text-white hover:bg-teal-800"
        >
          {prescription || isClarification
            ? "Review extracted instructions"
            : "Add doctor's instructions"}
        </Link>
        {prescription?.document_url && (
          <a
            href={resolveApiUrl(prescription.document_url)}
            target="_blank"
            rel="noreferrer"
            className="font-semibold text-teal-800 underline"
          >
            View prescription
          </a>
        )}
      </div>
    </section>
  );
}
