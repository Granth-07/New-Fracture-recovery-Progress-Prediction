import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";

import {
  formatPatientErrorMessage,
  getTodayExercises,
  listExerciseCatalog,
  prepareCasePlanDraft,
  type TodayExercisesResponse,
} from "../../lib/api";
import { useAuth } from "../auth/AuthContext";
import { WristTrackerPanel } from "./WristTrackerPanel";

function availabilityBadgeClass(availability: TodayExercisesResponse["availability"]): string {
  switch (availability) {
    case "active":
      return "border-emerald-300 bg-emerald-50 text-emerald-900";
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
  const [draftMsg, setDraftMsg] = useState<string | null>(null);
  const [draftErr, setDraftErr] = useState<string | null>(null);
  const [activeTrackerKey, setActiveTrackerKey] = useState<string | null>(null);

  const todayQuery = useQuery({
    queryKey: ["today-exercises"],
    queryFn: getTodayExercises,
    enabled: user?.role === "patient",
  });

  const catalogQuery = useQuery({
    queryKey: ["exercise-catalog"],
    queryFn: listExerciseCatalog,
    enabled: Boolean(user),
  });

  const prepareMutation = useMutation({
    mutationFn: (caseId: string) => prepareCasePlanDraft(caseId),
    onSuccess: (plan) => {
      setDraftErr(null);
      setDraftMsg(
        `Prepared draft plan v${plan.version_number} (${plan.status}). It remains inactive until your assigned clinician reviews and approves it.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["today-exercises"] });
      void queryClient.invalidateQueries({ queryKey: ["case-plans", plan.case_id] });
    },
    onError: (err) => {
      setDraftMsg(null);
      setDraftErr(formatPatientErrorMessage(err, "Failed to prepare draft plan."));
    },
  });

  if (!user) {
    return null;
  }

  return (
    <div className="space-y-6">
      {user.role === "patient" && (
        <section className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <h2 className="text-lg font-semibold text-slate-900">
              Today&apos;s Approved Exercises
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              Only exercises from an active, clinician-approved plan within its effective period
              appear here. X-ray classifications never activate exercises.
            </p>
            {draftMsg && (
              <p className="mt-3 rounded-lg bg-amber-50 p-3 text-xs text-amber-900">{draftMsg}</p>
            )}
            {draftErr && (
              <p role="alert" className="mt-3 rounded-lg bg-rose-50 p-3 text-xs text-rose-800">
                {draftErr}
              </p>
            )}
          </div>

          {todayQuery.isLoading && (
            <p className="text-sm text-slate-600">Loading today&apos;s exercise plan...</p>
          )}
          {todayQuery.error && (
            <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm">
              {formatPatientErrorMessage(
                todayQuery.error,
                "Unable to load today's approved exercises.",
              )}
            </div>
          )}

          {todayQuery.data && todayQuery.data.length === 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600 shadow-sm">
              Create a wrist case under X-rays first. Once assigned, your clinician can approve an
              exercise plan for your case.
            </div>
          )}

          {todayQuery.data?.map((entry) => (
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
                  {entry.availability}
                </span>
              </div>

              <p className="text-sm text-slate-700">{entry.message}</p>

              {entry.availability === "no_active_plan" && (
                <button
                  type="button"
                  disabled={prepareMutation.isPending}
                  onClick={() => prepareMutation.mutate(entry.case_id)}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  {prepareMutation.isPending
                    ? "Preparing draft..."
                    : "Prepare Unapproved Draft Template for Clinician Review"}
                </button>
              )}

              {entry.plan && (
                <div className="grid gap-3 rounded-lg bg-slate-50 p-4 text-xs text-slate-700 sm:grid-cols-2 lg:grid-cols-3">
                  <div>
                    <span className="font-semibold text-slate-900">Plan Version:</span> v
                    {entry.plan.version_number} ({entry.plan.status})
                  </div>
                  <div>
                    <span className="font-semibold text-slate-900">Approving Clinician:</span>{" "}
                    {entry.plan.clinician_name ?? "Pending clinician"}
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
                      : "See clinician restrictions"}
                  </div>
                  <div className="sm:col-span-2 lg:col-span-3">
                    <span className="font-semibold text-slate-900">Restrictions:</span>{" "}
                    {entry.plan.restrictions ?? "None entered yet"}
                  </div>
                  <div className="rounded border border-rose-200 bg-rose-50 p-2 text-rose-900 sm:col-span-2 lg:col-span-3">
                    <span className="font-semibold">Patient-Specific Stop Instructions:</span>{" "}
                    {entry.plan.stop_instructions ?? "Pending clinician entry"}
                  </div>
                </div>
              )}

              {entry.availability === "active" && entry.exercises.length > 0 && (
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
                          Dosage: {ex.sets} set(s) × {ex.reps_per_set} reps · Hold {ex.hold_seconds}
                          s · {ex.frequency_per_day}×/day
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
                            restrictions={entry.plan.restrictions}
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
          ))}
        </section>
      )}

      {debugHarnessMode && !activeTrackerKey && (
        <WristTrackerPanel
          caseTitle="Standalone Verification Harness"
          initialAffectedSide="unknown"
          isNonClinicalHarness
        />
      )}

      {/* Wrist Exercise Catalog Reference */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Wrist Exercise Catalog</h2>
        <p className="mt-1 text-xs text-slate-500">
          Catalog entries describe instructions and camera setup only. No universal dosage or ROM
          limits are prescribed automatically.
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
                Source: {item.source} · Review: {item.clinical_review_status}
              </p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
