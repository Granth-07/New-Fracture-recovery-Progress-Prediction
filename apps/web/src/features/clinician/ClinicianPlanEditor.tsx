import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import {
  approvePlan,
  createCasePlanDraft,
  listCasePlans,
  listExerciseCatalog,
  transitionPlan,
  updatePlanDraft,
  type ExercisePlan,
} from "../../lib/api";

export function ClinicianPlanEditor({ caseId }: { caseId: string }) {
  const queryClient = useQueryClient();
  const [editingPlanId, setEditingPlanId] = useState<string | null>(null);
  const [selectedExerciseId, setSelectedExerciseId] = useState("");
  const [sets, setSets] = useState(2);
  const [repsPerSet, setRepsPerSet] = useState(10);
  const [holdSeconds, setHoldSeconds] = useState(2);
  const [frequencyPerDay, setFrequencyPerDay] = useState(2);
  const [targetRomDeg, setTargetRomDeg] = useState("30");
  const [romMinDeg, setRomMinDeg] = useState("-30");
  const [romMaxDeg, setRomMaxDeg] = useState("35");
  const [startDate, setStartDate] = useState("2026-12-04");
  const [endDate, setEndDate] = useState("2026-12-18");
  const [reviewDate, setReviewDate] = useState("2026-12-11");
  const [scheduleTimezone, setScheduleTimezone] = useState(
    () =>
      (typeof Intl !== "undefined" ? Intl.DateTimeFormat().resolvedOptions().timeZone : "") ||
      "UTC",
  );
  const [restrictions, setRestrictions] = useState("");
  const [stopInstructions, setStopInstructions] = useState("");
  const [clinicalNotes, setClinicalNotes] = useState("");
  const [formErr, setFormErr] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const catalogQuery = useQuery({
    queryKey: ["exercise-catalog"],
    queryFn: listExerciseCatalog,
  });

  const plansQuery = useQuery({
    queryKey: ["case-plans", caseId],
    queryFn: () => listCasePlans(caseId),
  });

  const effectiveExerciseId =
    selectedExerciseId ||
    catalogQuery.data?.find((e) => e.slug === "wrist_flexion_extension")?.id ||
    catalogQuery.data?.[0]?.id ||
    "";

  const saveDraftMutation = useMutation({
    mutationFn: () => {
      if (!effectiveExerciseId) {
        throw new Error("Select an exercise from the catalog.");
      }
      const payload = {
        effective_start_date: startDate || null,
        effective_end_date: endDate || null,
        review_date: reviewDate || null,
        schedule_timezone: scheduleTimezone.trim() || null,
        permitted_rom_min_deg: romMinDeg.trim() ? Number(romMinDeg) : null,
        permitted_rom_max_deg: romMaxDeg.trim() ? Number(romMaxDeg) : null,
        restrictions: restrictions.trim() || null,
        stop_instructions: stopInstructions.trim() || null,
        clinical_notes: clinicalNotes.trim() || null,
        exercises: [
          {
            exercise_id: effectiveExerciseId,
            sets,
            reps_per_set: repsPerSet,
            hold_seconds: holdSeconds,
            frequency_per_day: frequencyPerDay,
            target_rom_deg: targetRomDeg.trim() ? Number(targetRomDeg) : null,
          },
        ],
      };
      return editingPlanId
        ? updatePlanDraft(editingPlanId, payload)
        : createCasePlanDraft(caseId, payload);
    },
    onSuccess: (saved) => {
      setFormErr(null);
      setStatusMsg(`Saved draft plan v${saved.version_number}. Approve it when ready.`);
      setEditingPlanId(null);
      void queryClient.invalidateQueries({ queryKey: ["case-plans", caseId] });
      void queryClient.invalidateQueries({ queryKey: ["today-exercises"] });
    },
    onError: (err) => {
      setStatusMsg(null);
      setFormErr(err instanceof Error ? err.message : "Failed to save draft plan.");
    },
  });

  const approveMutation = useMutation({
    mutationFn: ({ planId, activate }: { planId: string; activate: boolean }) =>
      approvePlan(planId, activate),
    onSuccess: (plan) => {
      setFormErr(null);
      setStatusMsg(`Plan v${plan.version_number} is now ${plan.status}.`);
      void queryClient.invalidateQueries({ queryKey: ["case-plans", caseId] });
      void queryClient.invalidateQueries({ queryKey: ["today-exercises"] });
    },
    onError: (err) => {
      setStatusMsg(null);
      setFormErr(err instanceof Error ? err.message : "Failed to approve plan.");
    },
  });

  const transitionMutation = useMutation({
    mutationFn: ({
      planId,
      action,
      reason,
    }: {
      planId: string;
      action: "activate" | "pause" | "resume" | "complete" | "supersede";
      reason?: string;
    }) => transitionPlan(planId, action, reason),
    onSuccess: (plan) => {
      setFormErr(null);
      setStatusMsg(`Plan v${plan.version_number} transitioned to ${plan.status}.`);
      void queryClient.invalidateQueries({ queryKey: ["case-plans", caseId] });
      void queryClient.invalidateQueries({ queryKey: ["today-exercises"] });
    },
    onError: (err) => {
      setStatusMsg(null);
      setFormErr(err instanceof Error ? err.message : "Failed to update plan status.");
    },
  });

  const loadDraftIntoForm = (plan: ExercisePlan) => {
    setEditingPlanId(plan.id);
    if (plan.exercises[0]) {
      setSelectedExerciseId(plan.exercises[0].exercise_id);
      setSets(plan.exercises[0].sets);
      setRepsPerSet(plan.exercises[0].reps_per_set);
      setHoldSeconds(plan.exercises[0].hold_seconds);
      setFrequencyPerDay(plan.exercises[0].frequency_per_day);
      setTargetRomDeg(
        plan.exercises[0].target_rom_deg !== null ? String(plan.exercises[0].target_rom_deg) : "",
      );
    }
    setStartDate(plan.effective_start_date ?? "");
    setEndDate(plan.effective_end_date ?? "");
    setReviewDate(plan.review_date ?? "");
    setRomMinDeg(plan.permitted_rom_min_deg !== null ? String(plan.permitted_rom_min_deg) : "");
    setRomMaxDeg(plan.permitted_rom_max_deg !== null ? String(plan.permitted_rom_max_deg) : "");
    setRestrictions(plan.restrictions ?? "");
    setStopInstructions(plan.stop_instructions ?? "");
    setClinicalNotes(plan.clinical_notes ?? "");
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    saveDraftMutation.mutate();
  };

  return (
    <div className="space-y-4 border-t border-slate-200 pt-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-base font-semibold text-slate-900">
          {editingPlanId ? "Edit Draft Exercise Plan" : "Create New Versioned Exercise Plan Draft"}
        </h4>
        {editingPlanId && (
          <button
            type="button"
            onClick={() => setEditingPlanId(null)}
            className="rounded border border-slate-300 px-2.5 py-1 text-xs text-slate-700"
          >
            Cancel Edit
          </button>
        )}
      </div>

      {formErr && (
        <p role="alert" className="rounded bg-rose-50 p-3 text-xs text-rose-800">
          {formErr}
        </p>
      )}
      {statusMsg && (
        <p className="rounded bg-emerald-50 p-3 text-xs text-emerald-800">{statusMsg}</p>
      )}

      <form
        onSubmit={handleSubmit}
        className="grid gap-3 rounded-lg bg-slate-50 p-4 sm:grid-cols-3"
      >
        <div className="sm:col-span-3">
          <label htmlFor={`plan-ex-${caseId}`} className="block text-xs font-medium text-slate-700">
            Exercise from Catalog
          </label>
          <select
            id={`plan-ex-${caseId}`}
            value={effectiveExerciseId}
            onChange={(e) => setSelectedExerciseId(e.target.value)}
            className="mt-1 w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
          >
            {(catalogQuery.data ?? []).map((item) => (
              <option key={item.id} value={item.id}>
                {item.name} (tracking: {item.tracking_support_status})
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor={`plan-sets-${caseId}`} className="block text-xs font-medium">
            Sets
          </label>
          <input
            id={`plan-sets-${caseId}`}
            type="number"
            min={1}
            max={20}
            value={sets}
            onChange={(e) => setSets(Number(e.target.value))}
            className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-sm"
          />
        </div>

        <div>
          <label htmlFor={`plan-reps-${caseId}`} className="block text-xs font-medium">
            Reps per Set
          </label>
          <input
            id={`plan-reps-${caseId}`}
            type="number"
            min={1}
            max={100}
            value={repsPerSet}
            onChange={(e) => setRepsPerSet(Number(e.target.value))}
            className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-sm"
          />
        </div>

        <div>
          <label htmlFor={`plan-freq-${caseId}`} className="block text-xs font-medium">
            Sessions / Day
          </label>
          <input
            id={`plan-freq-${caseId}`}
            type="number"
            min={1}
            max={10}
            value={frequencyPerDay}
            onChange={(e) => setFrequencyPerDay(Number(e.target.value))}
            className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-sm"
          />
        </div>

        <div>
          <label htmlFor={`plan-rom-min-${caseId}`} className="block text-xs font-medium">
            Permitted ROM Min (deg)
          </label>
          <input
            id={`plan-rom-min-${caseId}`}
            type="number"
            value={romMinDeg}
            onChange={(e) => setRomMinDeg(e.target.value)}
            className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-sm"
          />
        </div>

        <div>
          <label htmlFor={`plan-rom-max-${caseId}`} className="block text-xs font-medium">
            Permitted ROM Max (deg)
          </label>
          <input
            id={`plan-rom-max-${caseId}`}
            type="number"
            value={romMaxDeg}
            onChange={(e) => setRomMaxDeg(e.target.value)}
            className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-sm"
          />
        </div>

        <div>
          <label htmlFor={`plan-target-rom-${caseId}`} className="block text-xs font-medium">
            Target ROM (deg)
          </label>
          <input
            id={`plan-target-rom-${caseId}`}
            type="number"
            value={targetRomDeg}
            onChange={(e) => setTargetRomDeg(e.target.value)}
            className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-sm"
          />
        </div>

        <div>
          <label htmlFor={`plan-start-${caseId}`} className="block text-xs font-medium">
            Effective Start Date
          </label>
          <input
            id={`plan-start-${caseId}`}
            type="date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-sm"
          />
        </div>

        <div>
          <label htmlFor={`plan-end-${caseId}`} className="block text-xs font-medium">
            Effective End Date
          </label>
          <input
            id={`plan-end-${caseId}`}
            type="date"
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
            className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-sm"
          />
        </div>

        <div>
          <label htmlFor={`plan-review-${caseId}`} className="block text-xs font-medium">
            Follow-up Review Date
          </label>
          <input
            id={`plan-review-${caseId}`}
            type="date"
            value={reviewDate}
            onChange={(e) => setReviewDate(e.target.value)}
            className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-sm"
          />
        </div>

        <div>
          <label htmlFor={`plan-tz-${caseId}`} className="block text-xs font-medium">
            Schedule Timezone (IANA)
          </label>
          <input
            id={`plan-tz-${caseId}`}
            type="text"
            value={scheduleTimezone}
            onChange={(e) => setScheduleTimezone(e.target.value)}
            placeholder="e.g. Asia/Kolkata"
            className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-sm"
          />
        </div>

        <div className="sm:col-span-3">
          <label htmlFor={`plan-rest-${caseId}`} className="block text-xs font-medium">
            Permitted ROM &amp; Movement Restrictions (required for approval)
          </label>
          <input
            id={`plan-rest-${caseId}`}
            type="text"
            value={restrictions}
            onChange={(e) => setRestrictions(e.target.value)}
            placeholder="e.g., Active pain-free wrist flexion/extension only; no resistance loading"
            className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-sm"
          />
        </div>

        <div className="sm:col-span-3">
          <label htmlFor={`plan-stop-${caseId}`} className="block text-xs font-medium">
            Patient-Specific Stop Instructions (required for approval)
          </label>
          <input
            id={`plan-stop-${caseId}`}
            type="text"
            value={stopInstructions}
            onChange={(e) => setStopInstructions(e.target.value)}
            placeholder="e.g., Stop immediately if sharp radial pain, numbness, or swelling increases"
            className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-sm"
          />
        </div>

        <div className="sm:col-span-3">
          <button
            type="submit"
            disabled={saveDraftMutation.isPending}
            className="rounded-md bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50"
          >
            {saveDraftMutation.isPending
              ? "Saving..."
              : editingPlanId
                ? "Update Draft Plan"
                : "Create Plan Draft"}
          </button>
        </div>
      </form>

      <div className="space-y-2">
        <h5 className="text-sm font-semibold text-slate-900">
          Plan Version History ({plansQuery.data?.length ?? 0})
        </h5>
        {plansQuery.data?.map((plan) => (
          <div
            key={plan.id}
            className="space-y-2 rounded-lg border border-slate-200 bg-white p-3 text-xs"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-semibold text-slate-900">Version {plan.version_number}</span>
                <span className="rounded bg-slate-100 px-2 py-0.5 font-mono font-semibold uppercase text-slate-800">
                  {plan.status}
                </span>
                {plan.clinician_name && (
                  <span className="text-slate-600">by {plan.clinician_name}</span>
                )}
              </div>
              <span className="text-slate-500">
                {plan.effective_start_date ?? "Unset"} to {plan.effective_end_date ?? "Open"}
              </span>
            </div>

            <p className="text-slate-700">
              Exercises:{" "}
              {plan.exercises
                .map((e) => `${e.exercise_name} (${e.sets}×${e.reps_per_set})`)
                .join(", ")}
            </p>
            {plan.stop_instructions && (
              <p className="text-slate-600">Stop instructions: {plan.stop_instructions}</p>
            )}

            <div className="flex flex-wrap gap-2 pt-1">
              {plan.status === "draft" && (
                <>
                  <button
                    type="button"
                    onClick={() => loadDraftIntoForm(plan)}
                    className="rounded border border-slate-300 px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Edit Draft
                  </button>
                  <button
                    type="button"
                    onClick={() => approveMutation.mutate({ planId: plan.id, activate: false })}
                    className="rounded bg-teal-700 px-2.5 py-1 font-medium text-white hover:bg-teal-800"
                  >
                    Approve Plan
                  </button>
                  <button
                    type="button"
                    onClick={() => approveMutation.mutate({ planId: plan.id, activate: true })}
                    className="rounded bg-emerald-700 px-2.5 py-1 font-medium text-white hover:bg-emerald-800"
                  >
                    Approve &amp; Activate
                  </button>
                </>
              )}
              {plan.status === "approved" && (
                <button
                  type="button"
                  onClick={() => transitionMutation.mutate({ planId: plan.id, action: "activate" })}
                  className="rounded bg-emerald-700 px-2.5 py-1 font-medium text-white hover:bg-emerald-800"
                >
                  Activate Plan
                </button>
              )}
              {plan.status === "active" && (
                <>
                  <button
                    type="button"
                    onClick={() =>
                      transitionMutation.mutate({
                        planId: plan.id,
                        action: "pause",
                        reason: "Paused by clinician for symptom review",
                      })
                    }
                    className="rounded border border-amber-400 bg-amber-50 px-2.5 py-1 font-medium text-amber-900"
                  >
                    Pause
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      transitionMutation.mutate({ planId: plan.id, action: "complete" })
                    }
                    className="rounded border border-slate-300 px-2.5 py-1 font-medium text-slate-700"
                  >
                    Mark Completed
                  </button>
                </>
              )}
              {plan.status === "paused" && (
                <button
                  type="button"
                  onClick={() => transitionMutation.mutate({ planId: plan.id, action: "resume" })}
                  className="rounded bg-emerald-700 px-2.5 py-1 font-medium text-white"
                >
                  Resume Plan
                </button>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
