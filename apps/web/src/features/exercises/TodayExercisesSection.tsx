import { displayText } from "../../lib/displayText";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import {
  formatPatientErrorMessage,
  getTodayExercises,
  listExerciseCatalog,
  resolveApiUrl,
  transitionPlan,
  type TodayExercisesResponse,
} from "../../lib/api";
import { useAuth } from "../auth/AuthContext";
import { ApprovalGuidance } from "./ApprovalGuidance";
import { availabilityLabel } from "./availabilityLabel";
import { WristTrackerPanel } from "./WristTrackerPanel";

function availabilityBadgeClass(availability: TodayExercisesResponse["availability"]): string {
  switch (availability) {
    case "active":
    case "ready_from_prescription":
      return "border-emerald-300 bg-emerald-50 text-emerald-900";
    case "needs_clarification":
    case "paused":
    case "expired":
      return "border-rose-300 bg-rose-50 text-rose-900";
    default:
      return "border-amber-300 bg-amber-50 text-amber-900";
  }
}

export function TodayExercisesSection() {
  const { user } = useAuth();
  const [searchParams] = useSearchParams();
  const debugHarnessMode = searchParams.get("debug") === "1";
  const queryClient = useQueryClient();
  const [selectedCaseId, setSelectedCaseId] = useState("");
  const [planActionMsg, setPlanActionMsg] = useState<string | null>(null);
  const [planActionErr, setPlanActionErr] = useState<string | null>(null);
  const [activeTrackerKey, setActiveTrackerKey] = useState<string | null>(null);

  const todayQuery = useQuery({
    queryKey: ["today-exercises"],
    queryFn: getTodayExercises,
    enabled: Boolean(user),
    refetchInterval: 30000,
  });

  const catalogQuery = useQuery({
    queryKey: ["exercise-catalog"],
    queryFn: listExerciseCatalog,
    enabled: Boolean(user),
  });

  const planTransitionMutation = useMutation({
    mutationFn: ({
      planId,
      action,
      reason,
    }: {
      planId: string;
      action: "pause" | "resume";
      reason?: string;
    }) => transitionPlan(planId, action, reason),
    onSuccess: (plan) => {
      setPlanActionErr(null);
      setPlanActionMsg(`Updated plan v${plan.version_number} status to '${plan.status}'.`);
      void queryClient.invalidateQueries({ queryKey: ["today-exercises"] });
      void queryClient.invalidateQueries({ queryKey: ["case-plans", plan.case_id] });
    },
    onError: (err) => {
      setPlanActionMsg(null);
      setPlanActionErr(formatPatientErrorMessage(err, "Unable to update exercise plan status."));
    },
  });

  if (!user) {
    return null;
  }

  return (
    <div className="space-y-6">
      <section className="space-y-4">
        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold text-slate-900">Your exercise plan</h2>
              <p className="mt-1 text-xs text-slate-600">
                Organized strictly from your recorded doctor&apos;s instructions (or existing
                clinician-verified plan). Only permitted and tracking-supported exercises enable
                live webcam guidance.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={todayQuery.isFetching}
                onClick={() => {
                  void todayQuery.refetch();
                }}
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-teal-800 hover:bg-slate-50 disabled:opacity-50"
              >
                {todayQuery.isFetching ? "Refreshing..." : "Refresh schedule status"}
              </button>
              <Link
                to="/xrays"
                className="rounded-md bg-teal-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-teal-800"
              >
                Add doctor&apos;s instructions
              </Link>
            </div>
          </div>
          {planActionMsg && (
            <p className="mt-3 rounded-lg bg-emerald-50 p-3 text-xs text-emerald-900">
              {planActionMsg}
            </p>
          )}
          {planActionErr && (
            <p role="alert" className="mt-3 rounded-lg bg-rose-50 p-3 text-xs text-rose-800">
              {planActionErr}
            </p>
          )}
        </div>

        {todayQuery.isLoading && (
          <p className="text-sm text-slate-600">Loading your exercise schedule...</p>
        )}
        {todayQuery.error && (
          <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm">
            {formatPatientErrorMessage(todayQuery.error, "Unable to load your exercise plan.")}
          </div>
        )}

        {todayQuery.data && todayQuery.data.length === 0 && (
          <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600 shadow-sm">
            Create a wrist case and add your doctor&apos;s instructions under{" "}
            <Link to="/xrays" className="font-semibold text-teal-700 underline">
              X-rays &amp; Prescriptions
            </Link>{" "}
            to prepare your exercise schedule.
          </div>
        )}

        {todayQuery.data && todayQuery.data.length > 1 && (
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <label htmlFor="exercise-case" className="text-sm font-medium">
              Wrist case
            </label>
            <select
              id="exercise-case"
              disabled={Boolean(activeTrackerKey)}
              value={
                todayQuery.data.some((c) => c.case_id === selectedCaseId)
                  ? selectedCaseId
                  : todayQuery.data[0].case_id
              }
              onChange={(e) => setSelectedCaseId(e.target.value)}
              className="mt-2 block w-full rounded border border-slate-300 p-2"
            >
              {todayQuery.data.map((c) => (
                <option key={c.case_id} value={c.case_id}>
                  {c.case_title} — {c.affected_side} wrist · {c.case_id.slice(0, 8)}
                </option>
              ))}
            </select>
            <p className="mt-2 text-xs text-slate-600">
              Showing one case at a time. Other cases and their records remain available here. Close
              the tracker before switching cases.
            </p>
          </div>
        )}
        {todayQuery.data
          ?.filter(
            (entry) =>
              entry.case_id ===
              (todayQuery.data.some((c) => c.case_id === selectedCaseId)
                ? selectedCaseId
                : todayQuery.data[0]?.case_id),
          )
          .map((entry) => {
            const isExecutable =
              entry.availability === "active" || entry.availability === "ready_from_prescription";
            const isPatientPrescriptionPlan =
              entry.plan?.plan_source === "recorded_prescription" ||
              entry.plan?.plan_source === "demo_prescription";
            const sourceLabel =
              entry.plan?.plan_source === "clinician_approved"
                ? `Clinician-approved plan${entry.plan.clinician_name ? ` (${entry.plan.clinician_name})` : ""}`
                : entry.plan?.plan_source === "demo_prescription"
                  ? "non-clinical sample prescription (Demo Mode)"
                  : entry.prescription
                    ? `Patient-reported doctor's instructions (${entry.prescription.prescribing_professional ?? "Unspecified"} · ${entry.prescription.prescription_date ?? "Date unset"})`
                    : "Recorded prescription instructions";

            return (
              <article
                key={entry.case_id}
                className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
                  <div>
                    <h3 className="text-base font-semibold text-slate-900">{entry.case_title}</h3>
                    <p className="text-xs text-slate-500">
                      Side: {entry.affected_side} · Date: {entry.as_of_date}
                      {entry.schedule_timezone ? ` (${entry.schedule_timezone})` : ""}
                    </p>
                  </div>
                  <span
                    className={`rounded-full border px-3 py-1 font-mono text-xs font-semibold ${availabilityBadgeClass(entry.availability)}`}
                  >
                    {availabilityLabel(entry.availability)}
                  </span>
                </div>

                <div className="rounded-md border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-800">
                  <p className="font-medium">{entry.message}</p>
                  {(entry.plan || entry.prescription) && (
                    <p className="mt-1 text-slate-600">
                      <span className="font-semibold text-slate-800">Source:</span> {sourceLabel}
                    </p>
                  )}
                </div>

                {!isExecutable && (
                  <ApprovalGuidance
                    caseId={entry.case_id}
                    availability={entry.availability}
                    clarificationReasons={entry.clarification_reasons ?? []}
                    prescription={entry.prescription ?? null}
                  />
                )}

                {isExecutable &&
                  entry.pending_clarification_plan &&
                  (entry.pending_clarification_reasons?.length ?? 0) > 0 && (
                    <div
                      role="status"
                      className="rounded-lg border border-amber-300 bg-amber-50 p-3.5 text-xs text-amber-950"
                    >
                      <p className="font-semibold">
                        Newer prescription upload v{entry.pending_clarification_plan.version_number}{" "}
                        is waiting for clarification or replacement confirmation
                      </p>
                      <p className="mt-0.5">
                        Your existing plan v{entry.plan?.version_number} remains active and
                        unchanged until clarification is resolved:
                      </p>
                      <ul className="mt-1 list-disc space-y-0.5 pl-5">
                        {entry.pending_clarification_reasons?.map((reason) => (
                          <li key={reason}>{reason}</li>
                        ))}
                      </ul>
                      <Link
                        to={`/xrays#prescription-${entry.case_id}`}
                        className="mt-2 inline-block font-semibold text-amber-900 underline"
                      >
                        Review pending prescription update
                      </Link>
                    </div>
                  )}

                {entry.plan && (
                  <div className="grid gap-3 rounded-lg bg-slate-50 p-4 text-xs text-slate-700 sm:grid-cols-2 lg:grid-cols-3">
                    <div>
                      <span className="font-semibold text-slate-900">Plan Version:</span> v
                      {entry.plan.version_number} ({entry.plan.status})
                    </div>
                    <div>
                      <span className="font-semibold text-slate-900">Source Verification:</span>{" "}
                      {entry.plan.source_verification_status === "clinician_verified"
                        ? `Clinician verified${entry.plan.clinician_name ? ` (${entry.plan.clinician_name})` : ""}`
                        : entry.plan.source_verification_status === "synthetic_demo"
                          ? "demo sample"
                          : "Patient-reported instructions"}
                    </div>
                    <div>
                      <span className="font-semibold text-slate-900">Effective Period:</span>{" "}
                      {entry.plan.effective_start_date ?? "Unset"} to{" "}
                      {entry.plan.effective_end_date ?? "Open"}
                    </div>
                    <div>
                      <span className="font-semibold text-slate-900">Next Review Date:</span>{" "}
                      {entry.plan.review_date ?? "Not scheduled"}
                    </div>
                    <div>
                      <span className="font-semibold text-slate-900">Permitted ROM:</span>{" "}
                      {entry.plan.permitted_rom_min_deg !== null &&
                      entry.plan.permitted_rom_max_deg !== null
                        ? `${entry.plan.permitted_rom_min_deg}° to ${entry.plan.permitted_rom_max_deg}°`
                        : "Unknown (not specified in prescription)"}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Link
                        to={`/xrays#prescription-${entry.case_id}`}
                        className="font-semibold text-teal-700 underline"
                      >
                        Review extracted instructions
                      </Link>
                      {entry.prescription?.document_url && (
                        <a
                          href={resolveApiUrl(entry.prescription.document_url)}
                          target="_blank"
                          rel="noreferrer"
                          className="font-semibold text-teal-700 underline"
                        >
                          View prescription
                        </a>
                      )}
                      {isPatientPrescriptionPlan &&
                        entry.availability === "ready_from_prescription" && (
                          <button
                            type="button"
                            disabled={planTransitionMutation.isPending}
                            onClick={() =>
                              planTransitionMutation.mutate({
                                planId: entry.plan!.id,
                                action: "pause",
                                reason: "Paused by patient",
                              })
                            }
                            className="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
                          >
                            Pause plan
                          </button>
                        )}
                      {isPatientPrescriptionPlan && entry.availability === "paused" && (
                        <button
                          type="button"
                          disabled={planTransitionMutation.isPending}
                          onClick={() =>
                            planTransitionMutation.mutate({
                              planId: entry.plan!.id,
                              action: "resume",
                              reason: "Resumed by patient",
                            })
                          }
                          className="rounded bg-teal-700 px-2 py-0.5 text-[11px] font-medium text-white hover:bg-teal-800"
                        >
                          Resume plan
                        </button>
                      )}
                    </div>
                    <div className="sm:col-span-2 lg:col-span-3">
                      <span className="font-semibold text-slate-900">Restrictions:</span>{" "}
                      {displayText(entry.plan.restrictions ?? "None specified")}
                    </div>
                    <div className="rounded border border-rose-200 bg-rose-50 p-2 text-rose-900 sm:col-span-2 lg:col-span-3">
                      <span className="font-semibold">Stop Instructions:</span>{" "}
                      {entry.plan.stop_instructions ??
                        "Stop immediately if sharp pain or numbness occurs."}
                    </div>
                  </div>
                )}

                {isExecutable && entry.exercises.length > 0 && (
                  <div className="space-y-3">
                    {entry.exercises.map((ex) => {
                      const trackerKey = `${entry.case_id}:${ex.id}`;
                      const isTrackerOpen = activeTrackerKey === trackerKey;
                      const normalizedSide =
                        entry.affected_side === "left" || entry.affected_side === "right"
                          ? entry.affected_side
                          : "unknown";
                      const totalReps = ex.sets * ex.reps_per_set;

                      return (
                        <div
                          key={ex.id}
                          className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 text-sm shadow-sm"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <h4 className="font-semibold text-slate-900">{ex.exercise_name}</h4>
                            <div className="flex flex-wrap items-center gap-2">
                              <span
                                className={`rounded-md border px-2 py-0.5 font-mono text-xs font-semibold ${
                                  ex.tracking_support_status === "supported"
                                    ? "border-teal-200 bg-teal-50 text-teal-900"
                                    : "border-amber-200 bg-amber-50 text-amber-900"
                                }`}
                              >
                                Tracking: {ex.tracking_support_status}
                              </span>
                              {ex.tracking_support_status === "supported" && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setActiveTrackerKey(isTrackerOpen ? null : trackerKey)
                                  }
                                  className="rounded-md bg-teal-700 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-teal-800"
                                >
                                  {isTrackerOpen ? "Close Webcam Session" : "Start Webcam Session"}
                                </button>
                              )}
                            </div>
                          </div>
                          <p className="mt-1 text-xs font-medium text-slate-800">
                            Dosage: {ex.sets} set(s) × {ex.reps_per_set} reps · Hold{" "}
                            {ex.hold_seconds}s · {ex.frequency_per_day}×/day
                            {ex.target_rom_deg !== null && ` · Target ROM: ${ex.target_rom_deg}°`}
                          </p>
                          <p className="mt-2 text-xs text-slate-700">{ex.instructions}</p>
                          <p className="mt-1 text-xs text-slate-600">
                            <span className="font-semibold">Camera setup:</span>{" "}
                            {ex.camera_positioning}
                          </p>
                          {isTrackerOpen && entry.plan && (
                            <WristTrackerPanel
                              caseId={entry.case_id}
                              planId={entry.plan.id}
                              planVersionNumber={entry.plan.version_number}
                              planExerciseId={ex.id}
                              exerciseId={ex.exercise_id}
                              caseTitle={entry.case_title}
                              initialAffectedSide={normalizedSide}
                              targetTotalReps={totalReps}
                              targetRomDeg={ex.target_rom_deg}
                              permittedRomMinDeg={entry.plan.permitted_rom_min_deg}
                              permittedRomMaxDeg={entry.plan.permitted_rom_max_deg}
                              restrictions={
                                entry.plan.restrictions
                                  ? displayText(entry.plan.restrictions)
                                  : entry.plan.restrictions
                              }
                              stopInstructions={entry.plan.stop_instructions}
                              onClose={() => setActiveTrackerKey(null)}
                            />
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </article>
            );
          })}
      </section>

      {debugHarnessMode && !activeTrackerKey && (
        <WristTrackerPanel
          caseTitle="Standalone Verification Harness"
          initialAffectedSide="unknown"
          isNonClinicalHarness
        />
      )}

      {/* Wrist Exercise Catalog Educational Reference */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">
          Wrist Exercise Catalog (Educational Reference Only)
        </h2>
        <p className="mt-1 text-xs text-slate-500">
          Educational descriptions and camera framing guidance only. Exercises remain locked until
          explicitly covered by your recorded doctor&apos;s prescription or verified plan.
        </p>

        {catalogQuery.isLoading && (
          <p className="mt-3 text-sm text-slate-600">Loading catalog...</p>
        )}
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          {catalogQuery.data?.map((item) => (
            <div
              key={item.id}
              className="rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-slate-900">{item.name}</h3>
                <span
                  className={`rounded px-2 py-0.5 font-mono font-semibold ${
                    item.tracking_support_status === "supported"
                      ? "bg-emerald-100 text-emerald-900"
                      : "bg-amber-100 text-amber-900"
                  }`}
                >
                  tracking: {item.tracking_support_status}
                </span>
              </div>
              <p className="mt-1.5 text-slate-700">{item.description}</p>
              <p className="mt-2 text-slate-600">
                <span className="font-semibold text-slate-800">Camera positioning:</span>{" "}
                {item.camera_positioning}
              </p>
              <p className="mt-1 text-slate-500">
                Source: {item.source} · {item.clinical_review_status}
              </p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
