import { displayText } from "../../lib/displayText";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router-dom";
import { z } from "zod";

import {
  createCase,
  formatPatientErrorMessage,
  listCasePlans,
  listCases,
  resolveApiUrl,
  uploadCaseScan,
  type AffectedSide,
  type CaseResponse,
} from "../../lib/api";
import { useAuth } from "../auth/AuthContext";
import { PrescriptionWorkflowPanel } from "../prescriptions/PrescriptionWorkflowPanel";

const createCaseSchema = z.object({
  title: z.string().trim().min(2, "Enter a short case title (at least 2 characters)."),
  affected_side: z.enum(["left", "right", "bilateral", "unknown"]),
  injury_date: z.string().optional(),
  patient_reported_context: z.string().max(2000).optional(),
});

type CreateCaseValues = z.infer<typeof createCaseSchema>;

function formatSide(side: AffectedSide): string {
  if (side === "unknown") return "Unknown";
  return side.charAt(0).toUpperCase() + side.slice(1);
}

export function CaseDetailsCard({
  wristCase,
  canUpload,
}: {
  wristCase: CaseResponse;
  canUpload: boolean;
}) {
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [capturedDate, setCapturedDate] = useState("");
  const [scanNotes, setScanNotes] = useState("");
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadSuccess, setUploadSuccess] = useState<string | null>(null);

  const plansQuery = useQuery({
    queryKey: ["case-plans", wristCase.id],
    queryFn: () => listCasePlans(wristCase.id),
  });

  const uploadMutation = useMutation({
    mutationFn: (file: File) =>
      uploadCaseScan(wristCase.id, {
        file,
        capturedDate: capturedDate || undefined,
        notes: scanNotes.trim() || undefined,
      }),
    onSuccess: (scan) => {
      setUploadError(null);
      setUploadSuccess(
        `Uploaded ${scan.original_filename} (${scan.width_px}x${scan.height_px}px).`,
      );
      setUploadFile(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
      setCapturedDate("");
      setScanNotes("");
      void queryClient.invalidateQueries({ queryKey: ["cases"] });
      void queryClient.invalidateQueries({ queryKey: ["case", wristCase.id] });
    },
    onError: (err) => {
      setUploadSuccess(null);
      // Preserve selected file, date, and notes so the patient can retry with one click.
      setUploadError(
        formatPatientErrorMessage(
          err,
          "Upload failed. Your selected image is still attached so you can retry.",
        ),
      );
    },
  });

  const handleUploadSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setUploadError(null);
    setUploadSuccess(null);
    if (!uploadFile) {
      setUploadError("Select a JPEG or PNG image before uploading.");
      return;
    }
    uploadMutation.mutate(uploadFile);
  };

  return (
    <article className="space-y-5 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-4">
        <div>
          <h3 className="text-lg font-semibold text-slate-900">{wristCase.title}</h3>
          <p className="text-xs text-slate-500">
            Case ID:{" "}
            <Link to={`/cases/${wristCase.id}`} className="font-mono text-teal-700 hover:underline">
              {wristCase.id}
            </Link>
          </p>
        </div>
        <span className="rounded-full border border-slate-300 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700">
          Side: {formatSide(wristCase.affected_side)}
        </span>
      </div>

      <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
        <div className="rounded-lg bg-slate-50 p-3">
          <dt className="text-xs font-medium text-slate-500">Injury Date</dt>
          <dd className="mt-1 font-medium text-slate-900">{wristCase.injury_date ?? "Unknown"}</dd>
        </div>
        <div className="rounded-lg bg-slate-50 p-3">
          <dt className="text-xs font-medium text-slate-500">Clinical Review Archive</dt>
          <dd className="mt-1 font-medium text-slate-900">
            {wristCase.assigned_clinician
              ? `${wristCase.assigned_clinician.full_name} (historical assignment)`
              : "Patient-first self-managed case"}
          </dd>
        </div>
        <div className="rounded-lg bg-slate-50 p-3">
          <dt className="text-xs font-medium text-slate-500">Clinician-Confirmed Diagnosis</dt>
          <dd className="mt-1 font-medium text-slate-900">
            {wristCase.clinician_confirmed_diagnosis ?? "Not recorded"}
          </dd>
        </div>
        <div className="rounded-lg bg-slate-50 p-3">
          <dt className="text-xs font-medium text-slate-500">Treatment / Immobilization</dt>
          <dd className="mt-1 font-medium text-slate-900">
            {wristCase.treatment_immobilization ?? "See prescription instructions"}
          </dd>
        </div>
        <div className="rounded-lg bg-slate-50 p-3 sm:col-span-2">
          <dt className="text-xs font-medium text-slate-500">Recorded Restrictions</dt>
          <dd className="mt-1 font-medium text-slate-900">
            {displayText(wristCase.restrictions ?? "See prescription instructions")}
          </dd>
        </div>
      </dl>

      {wristCase.patient_reported_context && (
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Patient-Reported Context
          </p>
          <p className="mt-1 text-slate-700">{displayText(wristCase.patient_reported_context)}</p>
        </div>
      )}

      {canUpload && (
        <form onSubmit={handleUploadSubmit} className="rounded-lg border border-slate-200 p-4">
          <h4 className="text-sm font-semibold text-slate-900">Upload Doctor-Provided X-Ray</h4>
          <p className="mt-1 text-xs text-slate-500">
            Accepted formats: JPEG or PNG up to 10 MB (DICOM is not supported yet). Stored
            privately; experimental classification can be triggered on each scan&apos;s review page.
          </p>

          <div className="mt-3 grid gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor={`scan-file-${wristCase.id}`} className="block text-xs font-medium">
                X-ray Image (JPEG/PNG)
              </label>
              <input
                ref={fileInputRef}
                id={`scan-file-${wristCase.id}`}
                type="file"
                accept=".jpg,.jpeg,.png,image/jpeg,image/png"
                onChange={(e) => {
                  setUploadFile(e.target.files?.[0] ?? null);
                  setUploadError(null);
                }}
                className="mt-1 block w-full text-xs text-slate-700"
              />
            </div>

            <div>
              <label htmlFor={`scan-date-${wristCase.id}`} className="block text-xs font-medium">
                Scan Date (if known)
              </label>
              <input
                id={`scan-date-${wristCase.id}`}
                type="date"
                value={capturedDate}
                onChange={(e) => setCapturedDate(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>

            <div>
              <label htmlFor={`scan-notes-${wristCase.id}`} className="block text-xs font-medium">
                Patient Notes (optional)
              </label>
              <input
                id={`scan-notes-${wristCase.id}`}
                type="text"
                value={scanNotes}
                onChange={(e) => setScanNotes(e.target.value)}
                placeholder="e.g., PA view from clinic visit"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
          </div>

          {uploadError && (
            <div
              role="alert"
              className="mt-3 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900"
            >
              <p className="font-medium">{uploadError}</p>
              {uploadFile && (
                <p className="mt-0.5 text-rose-800">
                  Selected file kept ready for retry:{" "}
                  <span className="font-medium">{uploadFile.name}</span>
                </p>
              )}
            </div>
          )}
          {uploadSuccess && (
            <p className="mt-3 text-xs font-medium text-emerald-700">{uploadSuccess}</p>
          )}

          <button
            type="submit"
            disabled={uploadMutation.isPending}
            className="mt-3 rounded-lg bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50"
          >
            {uploadMutation.isPending ? "Validating & Uploading..." : "Upload Private X-Ray"}
          </button>
        </form>
      )}

      <div>
        <h4 className="text-sm font-semibold text-slate-900">
          Private Uploaded X-Rays ({wristCase.scans.length})
        </h4>
        {wristCase.scans.length === 0 ? (
          <p className="mt-2 text-sm text-slate-500">No X-ray images uploaded for this case yet.</p>
        ) : (
          <div className="mt-3 grid gap-4 sm:grid-cols-2">
            {wristCase.scans.map((scan) => (
              <div
                key={scan.id}
                className="overflow-hidden rounded-lg border border-slate-200 bg-slate-50"
              >
                <div className="flex h-56 items-center justify-center bg-slate-900">
                  <img
                    src={resolveApiUrl(scan.derivative_url)}
                    alt={`Sanitized X-ray derivative ${scan.original_filename}`}
                    className="max-h-56 w-auto object-contain"
                  />
                </div>
                <div className="space-y-1 p-3 text-xs text-slate-700">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-semibold text-slate-900">
                      {scan.original_filename}
                    </span>
                    <span className="rounded bg-amber-100 px-2 py-0.5 font-mono text-[11px] font-semibold text-amber-900">
                      AI: {scan.analysis_status}
                    </span>
                  </div>
                  <p>
                    {scan.width_px}×{scan.height_px}px · {Math.round(scan.file_size_bytes / 1024)}{" "}
                    KB · {scan.mime_type}
                  </p>
                  <p>Scan Date: {scan.captured_date ?? "Unknown"}</p>
                  {scan.notes && <p>Notes: {scan.notes}</p>}
                  <div className="flex flex-wrap gap-3 pt-1">
                    <Link
                      to={`/scans/${scan.id}`}
                      className="font-semibold text-teal-700 hover:underline"
                    >
                      Open X-ray results &amp; review
                    </Link>
                    <a
                      href={resolveApiUrl(scan.derivative_url)}
                      target="_blank"
                      rel="noreferrer"
                      className="font-medium text-teal-700 hover:underline"
                    >
                      Open authenticated preview
                    </a>
                    <a
                      href={resolveApiUrl(scan.original_url)}
                      target="_blank"
                      rel="noreferrer"
                      className="font-medium text-slate-700 hover:underline"
                    >
                      Download authenticated original
                    </a>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <PrescriptionWorkflowPanel wristCase={wristCase} canEdit={canUpload} />

      <div>
        <h4 className="text-sm font-semibold text-slate-900">
          Exercise Plan Version History ({plansQuery.data?.length ?? 0})
        </h4>
        {plansQuery.data && plansQuery.data.length > 0 ? (
          <ul className="mt-2 space-y-2 text-xs">
            {plansQuery.data.map((plan) => (
              <li
                key={plan.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 bg-slate-50 px-3 py-2"
              >
                <span>
                  <strong className="text-slate-900">v{plan.version_number}</strong> ·{" "}
                  <span className="font-mono uppercase">{plan.status}</span>
                  {plan.plan_source === "clinician_approved" && plan.clinician_name
                    ? ` · ${plan.clinician_name}`
                    : plan.plan_source === "recorded_prescription"
                      ? " · Patient-reported prescription"
                      : plan.plan_source === "demo_prescription"
                        ? " · demo"
                        : ""}
                </span>
                <span className="text-slate-600">
                  {plan.effective_start_date ?? "Unset"} to {plan.effective_end_date ?? "Open"}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-xs text-slate-500">
            No exercise plans created for this case yet.
          </p>
        )}
      </div>
    </article>
  );
}

export function CaseAndScansSection() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [selectedCaseId, setSelectedCaseId] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const casesQuery = useQuery({
    queryKey: ["cases"],
    queryFn: listCases,
    enabled: Boolean(user),
  });

  const caseForm = useForm<CreateCaseValues>({
    resolver: zodResolver(createCaseSchema),
    defaultValues: {
      title: "",
      affected_side: "unknown",
      injury_date: "",
      patient_reported_context: "",
    },
  });

  const createCaseMutation = useMutation({
    mutationFn: createCase,
    onSuccess: () => {
      setFormError(null);
      caseForm.reset({
        title: "",
        affected_side: "unknown",
        injury_date: "",
        patient_reported_context: "",
      });
      void queryClient.invalidateQueries({ queryKey: ["cases"] });
    },
    onError: (err) => {
      setFormError(formatPatientErrorMessage(err, "Failed to create wrist case."));
    },
  });

  const onCreateCase = caseForm.handleSubmit(async (values) => {
    setFormError(null);
    await createCaseMutation.mutateAsync({
      title: values.title,
      affected_side: values.affected_side,
      injury_date: values.injury_date ? values.injury_date : null,
      patient_reported_context: values.patient_reported_context
        ? values.patient_reported_context
        : null,
    });
  });

  if (!user) {
    return null;
  }

  return (
    <div className="space-y-6">
      {user.role === "patient" && (
        <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <h2 className="text-lg font-semibold text-slate-900">Create Wrist Rehabilitation Case</h2>
          <p className="mt-1 text-xs text-slate-500">
            Leave injury date or affected side as unknown if not yet confirmed. Clinician
            assignment, diagnosis, and movement restrictions remain unknown until set through
            clinician/admin workflows.
          </p>

          {formError && (
            <div
              role="alert"
              className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800"
            >
              {formError}
            </div>
          )}

          <form onSubmit={onCreateCase} className="mt-4 grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="case-title" className="block text-sm font-medium text-slate-700">
                Case Title
              </label>
              <input
                id="case-title"
                type="text"
                placeholder="e.g., Wrist fracture follow-up"
                {...caseForm.register("title")}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              {caseForm.formState.errors.title && (
                <p className="mt-1 text-xs text-rose-700">
                  {caseForm.formState.errors.title.message}
                </p>
              )}
            </div>

            <div>
              <label htmlFor="case-side" className="block text-sm font-medium text-slate-700">
                Affected Side
              </label>
              <select
                id="case-side"
                {...caseForm.register("affected_side")}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              >
                <option value="unknown">Unknown</option>
                <option value="left">Left wrist</option>
                <option value="right">Right wrist</option>
                <option value="bilateral">Bilateral</option>
              </select>
            </div>

            <div>
              <label
                htmlFor="case-injury-date"
                className="block text-sm font-medium text-slate-700"
              >
                Injury Date (optional, leave blank if unknown)
              </label>
              <input
                id="case-injury-date"
                type="date"
                {...caseForm.register("injury_date")}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>

            <div className="sm:col-span-2">
              <label htmlFor="case-context" className="block text-sm font-medium text-slate-700">
                Patient-Reported Notes (optional)
              </label>
              <textarea
                id="case-context"
                rows={2}
                {...caseForm.register("patient_reported_context")}
                placeholder="Optional splint/cast context or clinic visit notes"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>

            <div className="sm:col-span-2">
              <button
                type="submit"
                disabled={caseForm.formState.isSubmitting}
                className="rounded-lg bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50"
              >
                {caseForm.formState.isSubmitting ? "Creating..." : "Create Wrist Case"}
              </button>
            </div>
          </form>
        </section>
      )}

      {casesQuery.isLoading && <p className="text-sm text-slate-600">Loading cases...</p>}
      {casesQuery.error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm">
          {formatPatientErrorMessage(casesQuery.error, "Unable to load wrist cases.")}
        </div>
      )}

      {casesQuery.data && casesQuery.data.length === 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600 shadow-sm">
          {user.role === "patient"
            ? "No wrist cases created yet. Use the form above to create a case and upload a doctor-provided X-ray."
            : "No wrist cases are currently assigned to your account."}
        </div>
      )}

      {casesQuery.data && casesQuery.data.length > 1 && (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <label htmlFor="records-case" className="text-sm font-medium">
            Wrist case
          </label>
          <select
            id="records-case"
            value={
              casesQuery.data.some((c) => c.id === selectedCaseId)
                ? selectedCaseId
                : casesQuery.data[0].id
            }
            onChange={(e) => setSelectedCaseId(e.target.value)}
            className="mt-2 block w-full rounded border border-slate-300 p-2"
          >
            {casesQuery.data.map((c) => (
              <option key={c.id} value={c.id}>
                {c.title} — {c.affected_side} wrist · {c.id.slice(0, 8)}
              </option>
            ))}
          </select>
        </div>
      )}
      {casesQuery.data
        ?.filter(
          (c) =>
            c.id ===
            (casesQuery.data.some((item) => item.id === selectedCaseId)
              ? selectedCaseId
              : casesQuery.data[0]?.id),
        )
        .map((wristCase) => (
          <CaseDetailsCard
            key={wristCase.id}
            wristCase={wristCase}
            canUpload={user.role === "patient" && wristCase.patient_id === user.id}
          />
        ))}
    </div>
  );
}
