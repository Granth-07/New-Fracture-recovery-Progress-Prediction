import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import {
  createManualPrescription,
  formatPatientErrorMessage,
  listCasePrescriptions,
  listExerciseCatalog,
  resolveApiUrl,
  reviewUploadedPrescription,
  uploadCasePrescription,
  type AffectedSide,
  type CaseResponse,
  type PlanReplacementReview,
  type PrescribedExerciseEntryInput,
  type PrescriptionClearanceStatus,
  type PrescriptionResponse,
} from "../../lib/api";
import { formatLocalDateTime } from "../../lib/format";

interface EditableExerciseRow {
  raw_name: string;
  catalog_exercise_id: string;
  sets: string;
  reps_per_set: string;
  hold_seconds: string;
  frequency_per_day: string;
  target_rom_deg: string;
  notes: string;
}

interface ReviewFormState {
  prescribing_professional: string;
  prescription_date: string;
  prescribed_side: AffectedSide;
  clearance_status: PrescriptionClearanceStatus;
  start_date: string;
  end_date: string;
  review_date: string;
  start_condition: string;
  immobilization_status: string;
  permitted_rom_min_deg: string;
  permitted_rom_max_deg: string;
  restrictions: string;
  stop_instructions: string;
  exercises: EditableExerciseRow[];
}

function toReviewFormState(
  rx?: PrescriptionResponse | null,
  defaultSide: AffectedSide = "unknown",
): ReviewFormState {
  if (!rx) {
    return {
      prescribing_professional: "",
      prescription_date: "",
      prescribed_side: defaultSide,
      clearance_status: "unclear",
      start_date: "",
      end_date: "",
      review_date: "",
      start_condition: "",
      immobilization_status: "",
      permitted_rom_min_deg: "",
      permitted_rom_max_deg: "",
      restrictions: "",
      stop_instructions: "",
      exercises: [
        {
          raw_name: "",
          catalog_exercise_id: "",
          sets: "",
          reps_per_set: "",
          hold_seconds: "",
          frequency_per_day: "",
          target_rom_deg: "",
          notes: "",
        },
      ],
    };
  }
  const exRows: EditableExerciseRow[] =
    rx.exercises.length > 0
      ? rx.exercises.map((e) => ({
          raw_name: e.raw_name,
          catalog_exercise_id: e.catalog_exercise_id ?? "",
          sets: e.sets !== null && e.sets !== undefined ? String(e.sets) : "",
          reps_per_set:
            e.reps_per_set !== null && e.reps_per_set !== undefined ? String(e.reps_per_set) : "",
          hold_seconds:
            e.hold_seconds !== null && e.hold_seconds !== undefined ? String(e.hold_seconds) : "",
          frequency_per_day:
            e.frequency_per_day !== null && e.frequency_per_day !== undefined
              ? String(e.frequency_per_day)
              : "",
          target_rom_deg:
            e.target_rom_deg !== null && e.target_rom_deg !== undefined
              ? String(e.target_rom_deg)
              : "",
          notes: e.notes ?? "",
        }))
      : [
          {
            raw_name: "",
            catalog_exercise_id: "",
            sets: "",
            reps_per_set: "",
            hold_seconds: "",
            frequency_per_day: "",
            target_rom_deg: "",
            notes: "",
          },
        ];

  return {
    prescribing_professional: rx.prescribing_professional ?? "",
    prescription_date: rx.prescription_date ?? "",
    prescribed_side: (rx.prescribed_side as AffectedSide | null) ?? defaultSide,
    clearance_status: rx.clearance_status ?? "unclear",
    start_date: rx.start_date ?? "",
    end_date: rx.end_date ?? "",
    review_date: rx.review_date ?? "",
    start_condition: rx.start_condition ?? "",
    immobilization_status: rx.immobilization_status ?? "",
    permitted_rom_min_deg:
      rx.permitted_rom_min_deg !== null && rx.permitted_rom_min_deg !== undefined
        ? String(rx.permitted_rom_min_deg)
        : "",
    permitted_rom_max_deg:
      rx.permitted_rom_max_deg !== null && rx.permitted_rom_max_deg !== undefined
        ? String(rx.permitted_rom_max_deg)
        : "",
    restrictions: rx.restrictions ?? "",
    stop_instructions: rx.stop_instructions ?? "",
    exercises: exRows,
  };
}

function verificationBadgeLabel(rx: PrescriptionResponse): { text: string; tone: string } {
  if (rx.source_verification_status === "synthetic_demo") {
    return {
      text: "Synthetic Demo Sample",
      tone: "border-amber-300 bg-amber-50 text-amber-900",
    };
  }
  if (rx.source_verification_status === "clinician_verified") {
    return {
      text: "Clinician Verified",
      tone: "border-emerald-300 bg-emerald-50 text-emerald-900",
    };
  }
  return {
    text: "Patient-Reported Doctor's Instructions",
    tone: "border-slate-300 bg-slate-100 text-slate-800",
  };
}

export function PrescriptionWorkflowPanel({
  wristCase,
  canEdit,
}: {
  wristCase: CaseResponse;
  canEdit: boolean;
}) {
  const queryClient = useQueryClient();
  const docInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedDoc, setSelectedDoc] = useState<File | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);

  const [editingPrescription, setEditingPrescription] = useState<PrescriptionResponse | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [formState, setFormState] = useState<ReviewFormState>(() =>
    toReviewFormState(null, wristCase.affected_side),
  );
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [replacementReview, setReplacementReview] = useState<PlanReplacementReview | null>(null);
  const [confirmReplaceExisting, setConfirmReplaceExisting] = useState(false);
  const [confirmReplacePaused, setConfirmReplacePaused] = useState(false);

  const prescriptionsQuery = useQuery({
    queryKey: ["case-prescriptions", wristCase.id],
    queryFn: () => listCasePrescriptions(wristCase.id),
  });

  const catalogQuery = useQuery({
    queryKey: ["exercise-catalog"],
    queryFn: listExerciseCatalog,
  });

  const uploadMutation = useMutation({
    mutationFn: (file: File) => uploadCasePrescription(wristCase.id, file),
    onSuccess: (rx) => {
      setUploadError(null);
      setUploadNotice(
        `Stored prescription document ${rx.original_filename ?? "file"}. Review extracted details below before saving your schedule.`,
      );
      setSelectedDoc(null);
      if (docInputRef.current) {
        docInputRef.current.value = "";
      }
      setEditingPrescription(rx);
      setFormState(toReviewFormState(rx, wristCase.affected_side));
      setShowForm(true);
      setSaveMessage(null);
      setSaveError(null);
      setReplacementReview(null);
      setConfirmReplaceExisting(false);
      setConfirmReplacePaused(false);
      void queryClient.invalidateQueries({ queryKey: ["case-prescriptions", wristCase.id] });
      void queryClient.invalidateQueries({ queryKey: ["today-exercises"] });
    },
    onError: (err) => {
      setUploadNotice(null);
      setUploadError(
        formatPatientErrorMessage(
          err,
          "Document upload failed. Your selected file remains attached so you can retry.",
        ),
      );
    },
  });

  const saveReviewMutation = useMutation({
    mutationFn: async () => {
      const detectedTz =
        typeof Intl !== "undefined"
          ? Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"
          : "UTC";

      const parseNum = (s: string): number | null => {
        const trimmed = s.trim();
        if (!trimmed) return null;
        const val = Number(trimmed);
        return Number.isFinite(val) ? val : null;
      };

      const exercises: PrescribedExerciseEntryInput[] = formState.exercises
        .filter((row) => row.raw_name.trim().length > 0 || row.catalog_exercise_id)
        .map((row) => {
          const matchedCatalog = catalogQuery.data?.find((ex) => ex.id === row.catalog_exercise_id);
          return {
            raw_name: row.raw_name.trim() || matchedCatalog?.name || "Unnamed exercise",
            catalog_exercise_id: row.catalog_exercise_id || null,
            sets: parseNum(row.sets) !== null ? Math.trunc(parseNum(row.sets)!) : null,
            reps_per_set:
              parseNum(row.reps_per_set) !== null ? Math.trunc(parseNum(row.reps_per_set)!) : null,
            hold_seconds:
              parseNum(row.hold_seconds) !== null ? Math.trunc(parseNum(row.hold_seconds)!) : null,
            frequency_per_day:
              parseNum(row.frequency_per_day) !== null
                ? Math.trunc(parseNum(row.frequency_per_day)!)
                : null,
            target_rom_deg: parseNum(row.target_rom_deg),
            notes: row.notes.trim() || null,
          };
        });

      const payload = {
        prescribing_professional: formState.prescribing_professional.trim() || null,
        prescription_date: formState.prescription_date || null,
        prescribed_side: formState.prescribed_side,
        clearance_status: formState.clearance_status,
        start_date: formState.start_date || null,
        end_date: formState.end_date || null,
        review_date: formState.review_date || null,
        schedule_timezone: detectedTz,
        start_condition: formState.start_condition.trim() || null,
        immobilization_status: formState.immobilization_status.trim() || null,
        permitted_rom_min_deg: parseNum(formState.permitted_rom_min_deg),
        permitted_rom_max_deg: parseNum(formState.permitted_rom_max_deg),
        restrictions: formState.restrictions.trim() || null,
        stop_instructions: formState.stop_instructions.trim() || null,
        exercises,
        organize_plan: true,
        confirm_replace_existing: confirmReplaceExisting,
        confirm_replace_paused: confirmReplacePaused,
      };

      if (editingPrescription) {
        return reviewUploadedPrescription(editingPrescription.id, payload);
      }
      return createManualPrescription(wristCase.id, payload);
    },
    onSuccess: ({ prescription, plan, replacement_review }) => {
      setSaveError(null);
      setEditingPrescription(prescription);
      setFormState(toReviewFormState(prescription, wristCase.affected_side));
      setReplacementReview(replacement_review ?? null);
      if (replacement_review?.paused_due_to_contraindication) {
        setSaveMessage(replacement_review.message);
      } else if (replacement_review?.requires_confirmation) {
        setSaveMessage(
          "Saved prescription draft. Review the existing plan comparison below and confirm replacement if intended.",
        );
      } else if (plan?.status === "ready_from_prescription") {
        setConfirmReplaceExisting(false);
        setConfirmReplacePaused(false);
        setSaveMessage(
          `Prepared exercise schedule v${plan.version_number} from your recorded doctor's instructions.`,
        );
      } else {
        setSaveMessage(
          replacement_review?.message ??
            "Saved recorded instructions with clarification items highlighted before exercises can start.",
        );
      }
      void queryClient.invalidateQueries({ queryKey: ["case-prescriptions", wristCase.id] });
      void queryClient.invalidateQueries({ queryKey: ["case-plans", wristCase.id] });
      void queryClient.invalidateQueries({ queryKey: ["today-exercises"] });
    },
    onError: (err) => {
      setSaveMessage(null);
      setSaveError(formatPatientErrorMessage(err, "Unable to save prescription instructions."));
    },
  });

  const handleUpload = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setUploadError(null);
    setUploadNotice(null);
    if (!selectedDoc) {
      setUploadError("Select a PDF, JPEG, PNG, or TXT prescription document first.");
      return;
    }
    uploadMutation.mutate(selectedDoc);
  };

  return (
    <section
      id={`prescription-${wristCase.id}`}
      className="space-y-4 rounded-lg border border-slate-200 bg-slate-50/70 p-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-200 pb-3">
        <div>
          <h4 className="text-sm font-semibold text-slate-900">
            Doctor&apos;s Rehabilitation Prescription &amp; Instructions
          </h4>
          <p className="mt-0.5 text-xs text-slate-600">
            Separate from X-ray findings. Upload your prescription or enter your doctor&apos;s
            instructions manually to organize an exercise schedule.
          </p>
        </div>

        {canEdit && (
          <button
            type="button"
            onClick={() => {
              setEditingPrescription(null);
              setFormState(toReviewFormState(null, wristCase.affected_side));
              setShowForm((prev) => !prev || editingPrescription !== null);
              setSaveError(null);
              setSaveMessage(null);
              setReplacementReview(null);
              setConfirmReplaceExisting(false);
              setConfirmReplacePaused(false);
            }}
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-100"
          >
            {showForm && !editingPrescription ? "Hide Manual Form" : "Add doctor's instructions"}
          </button>
        )}
      </div>

      {canEdit && (
        <form
          onSubmit={handleUpload}
          className="rounded-md border border-slate-200 bg-white p-3.5 text-xs"
        >
          <p className="font-semibold text-slate-900">Upload Prescription or Report Document</p>
          <p className="mt-0.5 text-slate-600">
            Accepted formats: PDF (.pdf), JPEG, PNG, or plain text (.txt) up to 10 MB. Stored
            privately and processed locally without external transmission.
          </p>
          <div className="mt-2.5 flex flex-wrap items-center gap-3">
            <input
              ref={docInputRef}
              id={`rx-doc-${wristCase.id}`}
              type="file"
              accept=".pdf,.jpg,.jpeg,.png,.txt,application/pdf,image/jpeg,image/png,text/plain"
              onChange={(e) => {
                setSelectedDoc(e.target.files?.[0] ?? null);
                setUploadError(null);
              }}
              className="block text-xs text-slate-700"
            />
            <button
              type="submit"
              disabled={uploadMutation.isPending}
              className="rounded-md bg-teal-700 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-50"
            >
              {uploadMutation.isPending ? "Uploading..." : "Upload Prescription Document"}
            </button>
          </div>
          {uploadError && (
            <div role="alert" className="mt-2 rounded bg-rose-50 px-3 py-2 text-rose-800">
              <p className="font-medium">{uploadError}</p>
              {selectedDoc && (
                <p className="mt-0.5">Selected file kept ready for retry: {selectedDoc.name}</p>
              )}
            </div>
          )}
          {uploadNotice && (
            <p className="mt-2 rounded bg-teal-50 px-3 py-2 font-medium text-teal-900">
              {uploadNotice}
            </p>
          )}
        </form>
      )}

      {showForm && canEdit && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            saveReviewMutation.mutate();
          }}
          className="space-y-4 rounded-md border border-teal-200 bg-white p-4 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2.5">
            <div>
              <h5 className="text-sm font-semibold text-slate-900">
                {editingPrescription
                  ? "Review extracted instructions"
                  : "Enter Doctor's Instructions"}
              </h5>
              <p className="text-slate-600">
                Verify every field against your doctor&apos;s written plan. Missing or conflicting
                items keep exercises locked under Needs clarification.
              </p>
            </div>
            {editingPrescription?.document_url && (
              <a
                href={resolveApiUrl(editingPrescription.document_url)}
                target="_blank"
                rel="noreferrer"
                className="font-semibold text-teal-700 underline"
              >
                View prescription
              </a>
            )}
          </div>

          {editingPrescription?.extraction_notes && (
            <div className="rounded border border-amber-200 bg-amber-50 p-3 text-amber-950">
              <strong className="font-semibold">Extraction note:</strong>{" "}
              {editingPrescription.extraction_notes}
            </div>
          )}

          {editingPrescription && editingPrescription.clarification_needed_reasons.length > 0 && (
            <div className="rounded border border-rose-200 bg-rose-50 p-3 text-rose-900">
              <p className="font-semibold">What is missing or needs clarification?</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-5">
                {editingPrescription.clarification_needed_reasons.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            </div>
          )}

          {editingPrescription && editingPrescription.source_references.length > 0 && (
            <details className="rounded border border-slate-200 bg-slate-50 p-3">
              <summary className="cursor-pointer font-semibold text-slate-800">
                Extracted document references ({editingPrescription.source_references.length})
              </summary>
              <ul className="mt-2 space-y-1 text-[11px] text-slate-700">
                {editingPrescription.source_references.map((ref, idx) => (
                  <li key={`${ref.field}-${idx}`} className="flex flex-wrap items-baseline gap-1.5">
                    <span className="font-mono font-semibold text-slate-900">{ref.field}</span>
                    {ref.polarity && ref.polarity !== "neutral" && (
                      <span
                        className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                          ref.polarity === "negated"
                            ? "border-rose-200 bg-rose-50 text-rose-800"
                            : ref.polarity === "conditional"
                              ? "border-amber-200 bg-amber-50 text-amber-800"
                              : ref.polarity === "historical"
                                ? "border-slate-300 bg-slate-200 text-slate-800"
                                : "border-emerald-200 bg-emerald-50 text-emerald-800"
                        }`}
                      >
                        {ref.polarity}
                      </span>
                    )}
                    {ref.page !== null ? ` (Page ${ref.page})` : ""}: &ldquo;{ref.line_snippet}
                    &rdquo;
                  </li>
                ))}
              </ul>
            </details>
          )}

          {editingPrescription &&
            ((editingPrescription.revisions?.length ?? 0) > 0 ||
              editingPrescription.original_extracted_fields !== null) && (
              <details className="rounded border border-slate-200 bg-slate-50 p-3">
                <summary className="cursor-pointer font-semibold text-slate-800">
                  Provenance &amp; Append-Only Revision History (
                  {editingPrescription.revisions?.length ?? 0})
                </summary>
                <div className="mt-2 space-y-2 text-[11px] text-slate-700">
                  {editingPrescription.original_extracted_fields && (
                    <div className="rounded border border-slate-200 bg-white p-2">
                      <p className="font-semibold text-slate-900">
                        Immutable Initial Snapshot (before patient edits)
                      </p>
                      <p className="mt-0.5 text-slate-600">
                        Clearance:{" "}
                        {String(
                          editingPrescription.original_extracted_fields.clearance_status ??
                            "unclear",
                        )}{" "}
                        · Side:{" "}
                        {String(
                          editingPrescription.original_extracted_fields.prescribed_side ??
                            "unknown",
                        )}
                      </p>
                    </div>
                  )}
                  {editingPrescription.revisions?.map((rev) => (
                    <div key={rev.id} className="rounded border border-slate-200 bg-white p-2">
                      <p className="font-semibold text-slate-900">
                        Revision #{rev.revision_number} · {rev.event_type} ·{" "}
                        {rev.source_verification_status}
                      </p>
                      <p className="text-slate-600">
                        Changed by {rev.changed_by_name ?? "User"} ({rev.changed_by_role ?? "user"})
                        on {formatLocalDateTime(rev.created_at)} · Fields:{" "}
                        {rev.changed_fields.length > 0 ? rev.changed_fields.join(", ") : "none"}
                      </p>
                    </div>
                  ))}
                </div>
              </details>
            )}

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <label
                htmlFor={`rx-prof-${wristCase.id}`}
                className="block font-medium text-slate-700"
              >
                Prescribing Doctor / Therapist *
              </label>
              <input
                id={`rx-prof-${wristCase.id}`}
                type="text"
                value={formState.prescribing_professional}
                onChange={(e) =>
                  setFormState((prev) => ({ ...prev, prescribing_professional: e.target.value }))
                }
                placeholder="e.g., Dr. A. Sharma (Orthopedics)"
                className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5"
              />
            </div>

            <div>
              <label
                htmlFor={`rx-date-${wristCase.id}`}
                className="block font-medium text-slate-700"
              >
                Prescription Date *
              </label>
              <input
                id={`rx-date-${wristCase.id}`}
                type="date"
                value={formState.prescription_date}
                onChange={(e) =>
                  setFormState((prev) => ({ ...prev, prescription_date: e.target.value }))
                }
                className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5"
              />
            </div>

            <div>
              <label
                htmlFor={`rx-side-${wristCase.id}`}
                className="block font-medium text-slate-700"
              >
                Prescribed Wrist Side *
              </label>
              <select
                id={`rx-side-${wristCase.id}`}
                value={formState.prescribed_side}
                onChange={(e) =>
                  setFormState((prev) => ({
                    ...prev,
                    prescribed_side: e.target.value as AffectedSide,
                  }))
                }
                className="mt-1 w-full rounded border border-slate-300 bg-white px-2.5 py-1.5"
              >
                <option value="right">Right</option>
                <option value="left">Left</option>
                <option value="bilateral">Bilateral</option>
                <option value="unknown">Unknown</option>
              </select>
            </div>

            <div>
              <label
                htmlFor={`rx-clear-${wristCase.id}`}
                className="block font-medium text-slate-700"
              >
                Clearance / Start Status *
              </label>
              <select
                id={`rx-clear-${wristCase.id}`}
                value={formState.clearance_status}
                onChange={(e) =>
                  setFormState((prev) => ({
                    ...prev,
                    clearance_status: e.target.value as PrescriptionClearanceStatus,
                  }))
                }
                className="mt-1 w-full rounded border border-slate-300 bg-white px-2.5 py-1.5"
              >
                <option value="cleared_to_start">Cleared to start exercises</option>
                <option value="conditional_unmet">Conditional (unmet event / follow-up)</option>
                <option value="immobilized_no_movement">Immobilized (no movement yet)</option>
                <option value="unclear">Unclear</option>
              </select>
            </div>

            <div>
              <label
                htmlFor={`rx-start-${wristCase.id}`}
                className="block font-medium text-slate-700"
              >
                Effective Start Date *
              </label>
              <input
                id={`rx-start-${wristCase.id}`}
                type="date"
                value={formState.start_date}
                onChange={(e) => setFormState((prev) => ({ ...prev, start_date: e.target.value }))}
                className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5"
              />
            </div>

            <div>
              <label
                htmlFor={`rx-end-${wristCase.id}`}
                className="block font-medium text-slate-700"
              >
                Effective End Date (optional)
              </label>
              <input
                id={`rx-end-${wristCase.id}`}
                type="date"
                value={formState.end_date}
                onChange={(e) => setFormState((prev) => ({ ...prev, end_date: e.target.value }))}
                className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5"
              />
            </div>

            <div>
              <label
                htmlFor={`rx-rom-min-${wristCase.id}`}
                className="block font-medium text-slate-700"
              >
                Permitted Min Angle (deg, blank if unknown)
              </label>
              <input
                id={`rx-rom-min-${wristCase.id}`}
                type="number"
                step="1"
                value={formState.permitted_rom_min_deg}
                onChange={(e) =>
                  setFormState((prev) => ({ ...prev, permitted_rom_min_deg: e.target.value }))
                }
                placeholder="Unknown"
                className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5"
              />
            </div>

            <div>
              <label
                htmlFor={`rx-rom-max-${wristCase.id}`}
                className="block font-medium text-slate-700"
              >
                Permitted Max Angle (deg, blank if unknown)
              </label>
              <input
                id={`rx-rom-max-${wristCase.id}`}
                type="number"
                step="1"
                value={formState.permitted_rom_max_deg}
                onChange={(e) =>
                  setFormState((prev) => ({ ...prev, permitted_rom_max_deg: e.target.value }))
                }
                placeholder="Unknown"
                className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5"
              />
            </div>

            <div>
              <label
                htmlFor={`rx-review-${wristCase.id}`}
                className="block font-medium text-slate-700"
              >
                Doctor Review / Follow-Up Date
              </label>
              <input
                id={`rx-review-${wristCase.id}`}
                type="date"
                value={formState.review_date}
                onChange={(e) => setFormState((prev) => ({ ...prev, review_date: e.target.value }))}
                className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5"
              />
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor={`rx-cond-${wristCase.id}`}
                className="block font-medium text-slate-700"
              >
                Start Condition / Immobilization Status
              </label>
              <input
                id={`rx-cond-${wristCase.id}`}
                type="text"
                value={formState.start_condition}
                onChange={(e) =>
                  setFormState((prev) => ({ ...prev, start_condition: e.target.value }))
                }
                placeholder="e.g., After cast removal or cleared immediately"
                className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5"
              />
            </div>

            <div>
              <label
                htmlFor={`rx-rest-${wristCase.id}`}
                className="block font-medium text-slate-700"
              >
                Restrictions / Loading Precautions
              </label>
              <input
                id={`rx-rest-${wristCase.id}`}
                type="text"
                value={formState.restrictions}
                onChange={(e) =>
                  setFormState((prev) => ({ ...prev, restrictions: e.target.value }))
                }
                placeholder="e.g., Gentle active motion only; no lifting > 1 kg"
                className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5"
              />
            </div>

            <div className="sm:col-span-2">
              <label
                htmlFor={`rx-stop-${wristCase.id}`}
                className="block font-medium text-slate-700"
              >
                Stop Instructions *
              </label>
              <input
                id={`rx-stop-${wristCase.id}`}
                type="text"
                value={formState.stop_instructions}
                onChange={(e) =>
                  setFormState((prev) => ({ ...prev, stop_instructions: e.target.value }))
                }
                placeholder="e.g., Stop immediately if sharp pain, tingling, or numbness occurs"
                className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5"
              />
            </div>
          </div>

          <div className="space-y-2 rounded border border-slate-200 bg-slate-50 p-3">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-slate-900">Explicitly Prescribed Exercises</span>
              <button
                type="button"
                onClick={() =>
                  setFormState((prev) => ({
                    ...prev,
                    exercises: [
                      ...prev.exercises,
                      {
                        raw_name: "",
                        catalog_exercise_id: "",
                        sets: "",
                        reps_per_set: "",
                        hold_seconds: "",
                        frequency_per_day: "",
                        target_rom_deg: "",
                        notes: "",
                      },
                    ],
                  }))
                }
                className="rounded border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
              >
                + Add Exercise
              </button>
            </div>

            {formState.exercises.map((row, idx) => (
              <div
                key={idx}
                className="grid gap-2 rounded border border-slate-200 bg-white p-2.5 sm:grid-cols-6"
              >
                <div className="sm:col-span-2">
                  <label className="block text-[11px] text-slate-600">Prescribed Name *</label>
                  <input
                    type="text"
                    value={row.raw_name}
                    onChange={(e) =>
                      setFormState((prev) => ({
                        ...prev,
                        exercises: prev.exercises.map((item, i) =>
                          i === idx ? { ...item, raw_name: e.target.value } : item,
                        ),
                      }))
                    }
                    placeholder="Active Wrist Flexion & Extension"
                    className="mt-0.5 w-full rounded border border-slate-300 px-2 py-1"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-[11px] text-slate-600">
                    Catalog Exercise (Deterministic Map)
                  </label>
                  <select
                    value={row.catalog_exercise_id}
                    onChange={(e) => {
                      const nextId = e.target.value;
                      const matched = catalogQuery.data?.find((ex) => ex.id === nextId);
                      setFormState((prev) => ({
                        ...prev,
                        exercises: prev.exercises.map((item, i) =>
                          i === idx
                            ? {
                                ...item,
                                catalog_exercise_id: nextId,
                                raw_name: item.raw_name.trim()
                                  ? item.raw_name
                                  : (matched?.name ?? ""),
                              }
                            : item,
                        ),
                      }));
                    }}
                    className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1"
                  >
                    <option value="">Auto-map from written name</option>
                    {catalogQuery.data?.map((ex) => (
                      <option key={ex.id} value={ex.id}>
                        {ex.name} ({ex.tracking_support_status})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] text-slate-600">Sets *</label>
                  <input
                    type="number"
                    min={1}
                    max={20}
                    value={row.sets}
                    onChange={(e) =>
                      setFormState((prev) => ({
                        ...prev,
                        exercises: prev.exercises.map((item, i) =>
                          i === idx ? { ...item, sets: e.target.value } : item,
                        ),
                      }))
                    }
                    className="mt-0.5 w-full rounded border border-slate-300 px-2 py-1"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-600">Reps/Set *</label>
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={row.reps_per_set}
                    onChange={(e) =>
                      setFormState((prev) => ({
                        ...prev,
                        exercises: prev.exercises.map((item, i) =>
                          i === idx ? { ...item, reps_per_set: e.target.value } : item,
                        ),
                      }))
                    }
                    className="mt-0.5 w-full rounded border border-slate-300 px-2 py-1"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-600">Freq/Day *</label>
                  <input
                    type="number"
                    min={1}
                    max={10}
                    value={row.frequency_per_day}
                    onChange={(e) =>
                      setFormState((prev) => ({
                        ...prev,
                        exercises: prev.exercises.map((item, i) =>
                          i === idx ? { ...item, frequency_per_day: e.target.value } : item,
                        ),
                      }))
                    }
                    className="mt-0.5 w-full rounded border border-slate-300 px-2 py-1"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-600">Hold (s)</label>
                  <input
                    type="number"
                    min={0}
                    max={120}
                    value={row.hold_seconds}
                    onChange={(e) =>
                      setFormState((prev) => ({
                        ...prev,
                        exercises: prev.exercises.map((item, i) =>
                          i === idx ? { ...item, hold_seconds: e.target.value } : item,
                        ),
                      }))
                    }
                    className="mt-0.5 w-full rounded border border-slate-300 px-2 py-1"
                  />
                </div>
              </div>
            ))}
          </div>

          {replacementReview && (
            <div
              role="region"
              aria-label="Plan replacement review"
              className={`space-y-2 rounded border p-3 ${
                replacementReview.paused_due_to_contraindication
                  ? "border-rose-300 bg-rose-50 text-rose-950"
                  : replacementReview.requires_confirmation
                    ? "border-amber-300 bg-amber-50 text-amber-950"
                    : "border-slate-300 bg-slate-50 text-slate-800"
              }`}
            >
              <p className="font-semibold">
                {replacementReview.paused_due_to_contraindication
                  ? "Existing Plan Automatically Paused (Movement Prohibited)"
                  : replacementReview.requires_confirmation
                    ? "Confirm Replacement of Existing Exercise Plan"
                    : "Existing Exercise Plan Preserved"}
              </p>
              <p>{replacementReview.message}</p>
              {replacementReview.summary_differences.length > 0 && (
                <ul className="list-disc space-y-0.5 pl-5 text-[11px]">
                  {replacementReview.summary_differences.map((diff) => (
                    <li key={diff}>{diff}</li>
                  ))}
                </ul>
              )}
              {replacementReview.requires_confirmation &&
                replacementReview.existing_plan_status === "paused" && (
                  <label className="mt-1 flex items-center gap-2 font-medium text-slate-900">
                    <input
                      type="checkbox"
                      checked={confirmReplacePaused}
                      onChange={(e) => setConfirmReplacePaused(e.target.checked)}
                    />
                    Confirm replacing the paused plan v{replacementReview.existing_plan_version}
                  </label>
                )}
              {replacementReview.requires_confirmation &&
                replacementReview.existing_plan_status !== "paused" && (
                  <label className="mt-1 flex items-center gap-2 font-medium text-slate-900">
                    <input
                      type="checkbox"
                      checked={confirmReplaceExisting}
                      onChange={(e) => setConfirmReplaceExisting(e.target.checked)}
                    />
                    Confirm replacing existing {replacementReview.existing_plan_status} plan v
                    {replacementReview.existing_plan_version}
                  </label>
                )}
            </div>
          )}

          {saveError && (
            <p role="alert" className="rounded bg-rose-50 p-2.5 text-rose-800">
              {saveError}
            </p>
          )}
          {saveMessage && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded bg-emerald-50 p-2.5 text-emerald-900">
              <span>{saveMessage}</span>
              <Link to="/exercises" className="font-semibold underline">
                Open Your Exercise Plan
              </Link>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="text-[11px] text-slate-500">
              Confirmation prepares an application schedule from your reported instructions; it is
              not independent clinician verification.
            </span>
            <button
              type="submit"
              disabled={saveReviewMutation.isPending}
              className="rounded-md bg-teal-700 px-4 py-2 text-xs font-semibold text-white hover:bg-teal-800 disabled:opacity-50"
            >
              {saveReviewMutation.isPending
                ? "Saving..."
                : replacementReview?.requires_confirmation
                  ? "Confirm Replacement & Activate Schedule"
                  : "Save & Organize Schedule"}
            </button>
          </div>
        </form>
      )}

      {prescriptionsQuery.data && prescriptionsQuery.data.length > 0 && (
        <div className="space-y-2 text-xs">
          <h5 className="font-semibold text-slate-800">
            Recorded Prescriptions ({prescriptionsQuery.data.length})
          </h5>
          {prescriptionsQuery.data.map((rx) => {
            const badge = verificationBadgeLabel(rx);
            return (
              <div
                key={rx.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200 bg-white px-3 py-2.5"
              >
                <div className="space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-slate-900">
                      {rx.prescribing_professional ?? "Unspecified professional"}
                    </span>
                    <span
                      className={`rounded border px-2 py-0.5 text-[11px] font-medium ${badge.tone}`}
                    >
                      {badge.text}
                    </span>
                    {rx.plan_status && (
                      <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-slate-700">
                        Plan: {rx.plan_status}
                      </span>
                    )}
                  </div>
                  <p className="text-slate-600">
                    Rx Date: {rx.prescription_date ?? "Unknown"} · Side:{" "}
                    {rx.prescribed_side ?? "Unknown"} · Recorded{" "}
                    {formatLocalDateTime(rx.created_at)}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  {rx.document_url && (
                    <a
                      href={resolveApiUrl(rx.document_url)}
                      target="_blank"
                      rel="noreferrer"
                      className="font-medium text-teal-700 hover:underline"
                    >
                      View prescription
                    </a>
                  )}
                  {canEdit && (
                    <button
                      type="button"
                      onClick={() => {
                        setEditingPrescription(rx);
                        setFormState(toReviewFormState(rx, wristCase.affected_side));
                        setShowForm(true);
                        setSaveError(null);
                        setSaveMessage(null);
                        setReplacementReview(null);
                        setConfirmReplaceExisting(false);
                        setConfirmReplacePaused(false);
                      }}
                      className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-800 hover:bg-slate-50"
                    >
                      Review extracted instructions
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
