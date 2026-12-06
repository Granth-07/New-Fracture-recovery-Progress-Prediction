import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type MouseEvent } from "react";
import { Link } from "react-router-dom";

import {
  createScanAnnotation,
  formatPatientErrorMessage,
  listCases,
  listScanAnalyses,
  listScanAnnotations,
  resolveApiUrl,
  reviewScanAnalysis,
  triggerScanAnalysis,
  type AffectedSide,
  type AnatomicalRegion,
  type CaseResponse,
  type ClinicianAnnotationResponse,
  type FractureStatus,
  type ScanAnalysisResponse,
  type ScanResponse,
  type ViewProjection,
} from "../../lib/api";
import { useAuth } from "../auth/AuthContext";

function AnalysisReviewForm({ analysis }: { analysis: ScanAnalysisResponse }) {
  const queryClient = useQueryClient();
  const [reviewStatus, setReviewStatus] = useState<"confirmed" | "corrected" | "rejected">(
    analysis.review_status === "pending_clinician_review" ? "confirmed" : analysis.review_status,
  );
  const [overrideLabel, setOverrideLabel] = useState(analysis.clinician_override_label ?? "");
  const [notes, setNotes] = useState(analysis.clinician_review_notes ?? "");
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () =>
      reviewScanAnalysis(analysis.id, {
        review_status: reviewStatus,
        clinician_override_label:
          reviewStatus === "corrected" ? overrideLabel.trim() || null : null,
        clinician_review_notes: notes.trim() || null,
      }),
    onSuccess: () => {
      setErrMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["scan-analyses", analysis.scan_id] });
    },
    onError: (err) => {
      setErrMsg(err instanceof Error ? err.message : "Failed to save analysis review.");
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (reviewStatus === "corrected" && !overrideLabel.trim()) {
      setErrMsg("Provide a clinician label when marking an experimental finding as corrected.");
      return;
    }
    mutation.mutate();
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="mt-3 space-y-3 rounded-lg border border-slate-200 bg-white p-3"
    >
      <h5 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
        Clinician Review of Experimental Output
      </h5>
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label htmlFor={`rev-status-${analysis.id}`} className="block text-xs font-medium">
            Review Decision
          </label>
          <select
            id={`rev-status-${analysis.id}`}
            value={reviewStatus}
            onChange={(e) =>
              setReviewStatus(e.target.value as "confirmed" | "corrected" | "rejected")
            }
            className="mt-1 w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
          >
            <option value="confirmed">Confirm experimental finding</option>
            <option value="corrected">Correct experimental finding</option>
            <option value="rejected">Reject / clinically non-applicable</option>
          </select>
        </div>

        {reviewStatus === "corrected" && (
          <div>
            <label htmlFor={`rev-override-${analysis.id}`} className="block text-xs font-medium">
              Clinician Label Override
            </label>
            <input
              id={`rev-override-${analysis.id}`}
              type="text"
              value={overrideLabel}
              onChange={(e) => setOverrideLabel(e.target.value)}
              placeholder="e.g., distal_radius_fracture or no_fracture"
              className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-xs"
            />
          </div>
        )}
      </div>

      <div>
        <label htmlFor={`rev-notes-${analysis.id}`} className="block text-xs font-medium">
          Clinician Review Notes (optional)
        </label>
        <input
          id={`rev-notes-${analysis.id}`}
          type="text"
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          placeholder="Document clinical impression or uncertainty notes"
          className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-xs"
        />
      </div>

      {errMsg && (
        <p role="alert" className="text-xs text-rose-700">
          {errMsg}
        </p>
      )}

      <button
        type="submit"
        disabled={mutation.isPending}
        className="rounded bg-teal-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-50"
      >
        {mutation.isPending ? "Saving review..." : "Save Clinician Analysis Review"}
      </button>
    </form>
  );
}

function ClinicianAnnotationForm({
  scan,
  draftBox,
  onClearBox,
}: {
  scan: ScanResponse;
  draftBox: { xMin: number; yMin: number; xMax: number; yMax: number } | null;
  onClearBox: () => void;
}) {
  const queryClient = useQueryClient();
  const [anatomicalRegion, setAnatomicalRegion] = useState<AnatomicalRegion>("distal_radius");
  const [viewProjection, setViewProjection] = useState<ViewProjection>("unknown");
  const [anatomicalSide, setAnatomicalSide] = useState<AffectedSide>("unknown");
  const [fractureStatus, setFractureStatus] = useState<FractureStatus>("fracture_present");
  const [regionLabel, setRegionLabel] = useState("distal_radius_region");
  const [notes, setNotes] = useState("");
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [okMsg, setOkMsg] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () =>
      createScanAnnotation(scan.id, {
        anatomical_region: anatomicalRegion,
        view_projection: viewProjection,
        anatomical_side: anatomicalSide,
        fracture_status: fractureStatus,
        region_label: regionLabel.trim() || "wrist_region",
        bbox_x_min: draftBox ? draftBox.xMin : null,
        bbox_y_min: draftBox ? draftBox.yMin : null,
        bbox_x_max: draftBox ? draftBox.xMax : null,
        bbox_y_max: draftBox ? draftBox.yMax : null,
        notes: notes.trim() || null,
      }),
    onSuccess: () => {
      setErrMsg(null);
      setOkMsg("Clinician-entered annotation saved.");
      setNotes("");
      onClearBox();
      void queryClient.invalidateQueries({ queryKey: ["scan-annotations", scan.id] });
    },
    onError: (err) => {
      setOkMsg(null);
      setErrMsg(err instanceof Error ? err.message : "Failed to save clinician annotation.");
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    mutation.mutate();
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-base font-semibold text-slate-900">
            Clinician-Entered Annotation Form
          </h3>
          <p className="text-xs text-slate-500">
            Click two opposite corners on the X-ray preview above to set an optional bounding box in
            source image pixel coordinates ({scan.width_px}×{scan.height_px}px). Stored as{" "}
            <span className="font-semibold">clinician-entered</span>, never as AI detection.
          </p>
        </div>
        {draftBox && (
          <button
            type="button"
            onClick={onClearBox}
            className="rounded border border-slate-300 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50"
          >
            Clear Box
          </button>
        )}
      </div>

      {draftBox && (
        <p className="rounded bg-teal-50 px-3 py-2 font-mono text-xs text-teal-900">
          Selected clinician box (top_left_pixel_xy): x=[{draftBox.xMin}, {draftBox.xMax}], y=[
          {draftBox.yMin}, {draftBox.yMax}]
        </p>
      )}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <label htmlFor="ann-region" className="block text-xs font-medium text-slate-700">
            Anatomical Region
          </label>
          <select
            id="ann-region"
            value={anatomicalRegion}
            onChange={(e) => setAnatomicalRegion(e.target.value as AnatomicalRegion)}
            className="mt-1 w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
          >
            <option value="distal_radius">Distal radius</option>
            <option value="distal_ulna">Distal ulna</option>
            <option value="carpal">Carpal</option>
            <option value="wrist_unspecified">Wrist (unspecified)</option>
            <option value="proximal_radius">Proximal radius</option>
            <option value="proximal_ulna">Proximal ulna</option>
            <option value="other">Other</option>
            <option value="unknown">Unknown</option>
          </select>
        </div>

        <div>
          <label htmlFor="ann-view" className="block text-xs font-medium text-slate-700">
            Radiographic View
          </label>
          <select
            id="ann-view"
            value={viewProjection}
            onChange={(e) => setViewProjection(e.target.value as ViewProjection)}
            className="mt-1 w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
          >
            <option value="unknown">Unknown</option>
            <option value="pa">PA</option>
            <option value="ap">AP</option>
            <option value="lateral">Lateral</option>
            <option value="oblique">Oblique</option>
            <option value="other">Other</option>
          </select>
        </div>

        <div>
          <label htmlFor="ann-side" className="block text-xs font-medium text-slate-700">
            Anatomical Side
          </label>
          <select
            id="ann-side"
            value={anatomicalSide}
            onChange={(e) => setAnatomicalSide(e.target.value as AffectedSide)}
            className="mt-1 w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
          >
            <option value="unknown">Unknown</option>
            <option value="left">Left</option>
            <option value="right">Right</option>
            <option value="bilateral">Bilateral</option>
          </select>
        </div>

        <div>
          <label htmlFor="ann-status" className="block text-xs font-medium text-slate-700">
            Fracture Status
          </label>
          <select
            id="ann-status"
            value={fractureStatus}
            onChange={(e) => setFractureStatus(e.target.value as FractureStatus)}
            className="mt-1 w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
          >
            <option value="fracture_present">Fracture present</option>
            <option value="no_fracture">No fracture</option>
            <option value="post_fracture_sequela">Post-fracture sequela</option>
            <option value="uncertain">Uncertain</option>
          </select>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label htmlFor="ann-label" className="block text-xs font-medium text-slate-700">
            Region Label
          </label>
          <input
            id="ann-label"
            type="text"
            value={regionLabel}
            onChange={(e) => setRegionLabel(e.target.value)}
            className="mt-1 w-full rounded border border-slate-300 px-3 py-1.5 text-sm"
          />
        </div>
        <div>
          <label htmlFor="ann-notes" className="block text-xs font-medium text-slate-700">
            Clinician Notes (optional)
          </label>
          <input
            id="ann-notes"
            type="text"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Optional anatomical/radiographic observation"
            className="mt-1 w-full rounded border border-slate-300 px-3 py-1.5 text-sm"
          />
        </div>
      </div>

      {errMsg && (
        <p role="alert" className="text-xs font-medium text-rose-700">
          {errMsg}
        </p>
      )}
      {okMsg && <p className="text-xs font-medium text-emerald-700">{okMsg}</p>}

      <button
        type="submit"
        disabled={mutation.isPending}
        className="rounded-lg bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50"
      >
        {mutation.isPending ? "Saving..." : "Save Clinician-Entered Annotation"}
      </button>
    </form>
  );
}

export function ScanResultsWorkspace({ scanId }: { scanId: string }) {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [cornerA, setCornerA] = useState<{ x: number; y: number } | null>(null);
  const [draftBox, setDraftBox] = useState<{
    xMin: number;
    yMin: number;
    xMax: number;
    yMax: number;
  } | null>(null);
  const [previewZoom, setPreviewZoom] = useState<1 | 1.5 | 2>(1);
  const [invertRadiograph, setInvertRadiograph] = useState(false);
  const [triggerError, setTriggerError] = useState<string | null>(null);

  const casesQuery = useQuery({
    queryKey: ["cases"],
    queryFn: listCases,
    enabled: Boolean(user),
  });

  const matchedCase: CaseResponse | undefined = casesQuery.data?.find((c) =>
    c.scans.some((s) => s.id === scanId),
  );
  const matchedScan: ScanResponse | undefined = matchedCase?.scans.find((s) => s.id === scanId);

  const analysesQuery = useQuery({
    queryKey: ["scan-analyses", scanId],
    queryFn: () => listScanAnalyses(scanId),
    enabled: Boolean(user && matchedScan),
    refetchInterval: (query) => {
      const items = query.state.data;
      if (items?.some((item) => item.status === "queued" || item.status === "running")) {
        return 1200;
      }
      return false;
    },
  });

  const annotationsQuery = useQuery({
    queryKey: ["scan-annotations", scanId],
    queryFn: () => listScanAnnotations(scanId),
    enabled: Boolean(user && matchedScan),
  });

  const triggerMutation = useMutation({
    mutationFn: () => triggerScanAnalysis(scanId),
    onSuccess: () => {
      setTriggerError(null);
      void queryClient.invalidateQueries({ queryKey: ["scan-analyses", scanId] });
      void queryClient.invalidateQueries({ queryKey: ["cases"] });
    },
    onError: (err) => {
      setTriggerError(formatPatientErrorMessage(err, "Failed to start X-ray analysis."));
    },
  });

  if (casesQuery.isLoading) {
    return <p className="text-sm text-slate-600">Loading scan record...</p>;
  }

  if (casesQuery.error) {
    return (
      <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm">
        {formatPatientErrorMessage(casesQuery.error, "Unable to load scan record.")}
      </div>
    );
  }

  if (!matchedCase || !matchedScan) {
    return (
      <div
        role="alert"
        className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-900"
      >
        Scan not found or you do not have permission to view this scan.
      </div>
    );
  }

  const isAssignedClinician = user?.role === "clinician";

  const handleImageClick = (event: MouseEvent<HTMLImageElement>) => {
    if (!isAssignedClinician) return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const relX = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
    const relY = Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height));
    const px = Math.round(relX * matchedScan.width_px);
    const py = Math.round(relY * matchedScan.height_px);

    if (!cornerA) {
      setCornerA({ x: px, y: py });
      setDraftBox(null);
    } else {
      const xMin = Math.min(cornerA.x, px);
      const xMax = Math.max(cornerA.x, px);
      const yMin = Math.min(cornerA.y, py);
      const yMax = Math.max(cornerA.y, py);
      setCornerA(null);
      if (xMax > xMin && yMax > yMin) {
        setDraftBox({ xMin, yMin, xMax, yMax });
      }
    }
  };

  const annotations = annotationsQuery.data ?? [];
  const analyses = analysesQuery.data ?? [];

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-xs text-slate-500">
              Case:{" "}
              <Link
                to={`/cases/${matchedCase.id}`}
                className="font-medium text-teal-700 hover:underline"
              >
                {matchedCase.title}
              </Link>
            </p>
            <h2 className="mt-1 text-xl font-semibold text-slate-900">
              X-Ray Results &amp; Educational Notes — {matchedScan.original_filename}
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              {matchedScan.width_px}×{matchedScan.height_px}px ·{" "}
              {Math.round(matchedScan.file_size_bytes / 1024)} KB · Scan Date:{" "}
              {matchedScan.captured_date ?? "Unknown"}
            </p>
            <p className="mt-2 rounded bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-950">
              Experimental image findings only — not a medical diagnosis and not a rehabilitation
              exercise prescription.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-md border border-amber-300 bg-amber-50 px-3 py-1 text-xs font-medium text-amber-900">
              AI Localization: unavailable
            </span>
            <span className="rounded-md border border-slate-300 bg-slate-100 px-3 py-1 text-xs font-medium text-slate-800">
              Wrist-Specific Classifier Validation: unestablished
            </span>
            <button
              type="button"
              disabled={triggerMutation.isPending}
              onClick={() => triggerMutation.mutate()}
              className="rounded-md bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50"
            >
              {triggerMutation.isPending ? "Queueing..." : "Run Experimental X-Ray Analysis"}
            </button>
          </div>
        </div>

        <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-950">
          Experimental research tool only. X-ray model findings cannot establish exact fracture
          location, cannot clear the patient, and cannot activate exercise plans without an assigned
          clinician.
        </p>

        {triggerError && (
          <p role="alert" className="mt-3 text-xs font-medium text-rose-700">
            {triggerError}
          </p>
        )}
      </div>

      {/* Image Preview + Clinician-Entered Box Overlay (never AI guessed boxes) */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-semibold text-slate-900">
              Authenticated X-Ray Preview &amp; Clinician-Entered Overlays
            </h3>
            {isAssignedClinician && (
              <p className="mt-0.5 text-xs text-slate-600">
                {cornerA
                  ? `First corner set (${cornerA.x}, ${cornerA.y}); click opposite corner...`
                  : "Clinician mode: click two corners on the image to draw a box."}
              </p>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            {([1, 1.5, 2] as const).map((z) => (
              <button
                key={z}
                type="button"
                onClick={() => setPreviewZoom(z)}
                className={`rounded border px-2.5 py-1 font-medium ${
                  previewZoom === z
                    ? "border-teal-700 bg-teal-50 text-teal-900"
                    : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                {z === 1 ? "100%" : `${Math.round(z * 100)}%`}
              </button>
            ))}
            <button
              type="button"
              onClick={() => setInvertRadiograph((v) => !v)}
              aria-pressed={invertRadiograph}
              className={`rounded border px-2.5 py-1 font-medium ${
                invertRadiograph
                  ? "border-teal-700 bg-teal-50 text-teal-900"
                  : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              Invert
            </button>
            <button
              type="button"
              onClick={() => {
                setPreviewZoom(1);
                setInvertRadiograph(false);
              }}
              className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50"
            >
              Reset
            </button>
          </div>
        </div>

        <div className="mt-4 flex justify-center overflow-auto rounded-lg border border-slate-300 bg-slate-950 p-3">
          <div
            className="relative inline-block origin-top-left transition-transform"
            style={{
              width: previewZoom === 1 ? "auto" : `${previewZoom * 100}%`,
            }}
          >
            <img
              src={resolveApiUrl(matchedScan.derivative_url)}
              alt={`Sanitized X-ray derivative ${matchedScan.original_filename}`}
              onClick={handleImageClick}
              style={{
                filter: invertRadiograph ? "invert(1)" : undefined,
              }}
              className={`max-h-[480px] w-auto select-none ${previewZoom > 1 ? "w-full max-h-none" : ""} ${isAssignedClinician ? "cursor-crosshair" : ""}`}
            />
            <svg
              viewBox={`0 0 ${matchedScan.width_px} ${matchedScan.height_px}`}
              className="pointer-events-none absolute inset-0 h-full w-full"
            >
              {annotations
                .filter(
                  (
                    a,
                  ): a is ClinicianAnnotationResponse & {
                    bbox_x_min: number;
                    bbox_y_min: number;
                    bbox_x_max: number;
                    bbox_y_max: number;
                  } =>
                    a.bbox_x_min !== null &&
                    a.bbox_y_min !== null &&
                    a.bbox_x_max !== null &&
                    a.bbox_y_max !== null,
                )
                .map((ann) => (
                  <g key={ann.id}>
                    <rect
                      x={ann.bbox_x_min}
                      y={ann.bbox_y_min}
                      width={ann.bbox_x_max - ann.bbox_x_min}
                      height={ann.bbox_y_max - ann.bbox_y_min}
                      fill="none"
                      stroke="#10b981"
                      strokeWidth={Math.max(2, matchedScan.width_px * 0.005)}
                    />
                  </g>
                ))}
              {draftBox && (
                <rect
                  x={draftBox.xMin}
                  y={draftBox.yMin}
                  width={draftBox.xMax - draftBox.xMin}
                  height={draftBox.yMax - draftBox.yMin}
                  fill="none"
                  stroke="#38bdf8"
                  strokeDasharray="6 4"
                  strokeWidth={Math.max(2, matchedScan.width_px * 0.005)}
                />
              )}
            </svg>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap gap-4 text-xs text-slate-600">
          <span>Green boxes: Clinician-entered annotations (never AI detection).</span>
          <span>AI fracture localization: unavailable.</span>
        </div>
      </section>

      {isAssignedClinician && (
        <ClinicianAnnotationForm
          scan={matchedScan}
          draftBox={draftBox}
          onClearBox={() => {
            setDraftBox(null);
            setCornerA(null);
          }}
        />
      )}

      {/* Experimental Analysis Jobs & Review History */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h3 className="text-base font-semibold text-slate-900">
          Experimental Classification History ({analyses.length})
        </h3>

        {analysesQuery.isLoading && (
          <p className="mt-2 text-sm text-slate-600">Loading analyses...</p>
        )}
        {analyses.length === 0 && !analysesQuery.isLoading && (
          <p className="mt-2 text-sm text-slate-600">
            No experimental analysis has been run for this scan yet.
          </p>
        )}

        <div className="mt-4 space-y-4">
          {analyses.map((analysis) => (
            <article
              key={analysis.id}
              className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded bg-slate-200 px-2 py-0.5 font-mono text-xs font-semibold text-slate-800">
                    Job: {analysis.status}
                  </span>
                  <span className="rounded bg-amber-100 px-2 py-0.5 font-mono text-xs font-semibold text-amber-900">
                    Localization: {analysis.localization_status}
                  </span>
                  <span className="rounded bg-teal-100 px-2 py-0.5 font-mono text-xs font-semibold text-teal-900">
                    Review: {analysis.review_status}
                  </span>
                </div>
                <span className="text-xs text-slate-500">
                  Created (UTC): <span className="font-mono">{analysis.created_at}</span>
                </span>
              </div>

              <div className="grid gap-2 text-xs text-slate-700 sm:grid-cols-3">
                <p>
                  Model:{" "}
                  <span className="font-mono">
                    {analysis.model_id ?? "unavailable"} (v{analysis.model_version ?? "-"})
                  </span>
                </p>
                <p>
                  Preprocessing:{" "}
                  <span className="font-mono">
                    {analysis.preprocessing_version ?? "unavailable"}
                  </span>
                </p>
                <p>
                  Task: <span className="font-mono">{analysis.task_name}</span>
                </p>
              </div>

              {analysis.error_message && (
                <div className="rounded border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
                  {analysis.error_message}
                </div>
              )}

              {analysis.status === "completed" && (
                <div className="space-y-3 rounded border border-slate-200 bg-white p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="font-semibold text-slate-900">
                      Experimental Output:{" "}
                      <span className="font-mono">
                        {analysis.is_uncertain ? "uncertain (abstained)" : analysis.predicted_label}
                      </span>
                    </p>
                    <p className="text-xs text-slate-600">
                      Normalized entropy:{" "}
                      <span className="font-mono">
                        {analysis.normalized_entropy?.toFixed(3) ?? "-"}
                      </span>
                    </p>
                  </div>

                  {analysis.is_uncertain && analysis.uncertainty_reason && (
                    <p className="rounded bg-amber-50 px-2.5 py-1.5 text-xs text-amber-900">
                      Abstention reason: {analysis.uncertainty_reason}
                    </p>
                  )}

                  {analysis.class_scores && (
                    <div>
                      <p className="text-xs font-medium text-slate-600">
                        Calibrated Model Scores (0.000–1.000, research only — not clinical
                        confidence or healing percentage):
                      </p>
                      <div className="mt-1.5 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                        {Object.entries(analysis.class_scores).map(([label, score]) => (
                          <div
                            key={label}
                            className="flex items-center justify-between rounded bg-slate-50 px-2.5 py-1.5 text-xs"
                          >
                            <span className="font-mono text-slate-700">{label}</span>
                            <span className="font-mono font-semibold text-slate-900">
                              {score.toFixed(3)}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {analysis.clinician_override_label && (
                    <p className="text-xs text-emerald-800">
                      Clinician Confirmed/Corrected Label:{" "}
                      <span className="font-mono font-semibold">
                        {analysis.clinician_override_label}
                      </span>
                    </p>
                  )}
                  {analysis.clinician_review_notes && (
                    <p className="text-xs text-slate-700">
                      Clinician Review Notes: {analysis.clinician_review_notes}
                    </p>
                  )}
                </div>
              )}

              {analysis.limitations.length > 0 && (
                <ul className="list-disc space-y-0.5 pl-5 text-xs text-slate-600">
                  {analysis.limitations.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              )}

              {isAssignedClinician && analysis.status === "completed" && (
                <AnalysisReviewForm analysis={analysis} />
              )}
            </article>
          ))}
        </div>
      </section>

      {/* Clinician-Entered Annotations History */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h3 className="text-base font-semibold text-slate-900">
          Clinician-Entered Annotations ({annotations.length})
        </h3>
        {annotations.length === 0 ? (
          <p className="mt-2 text-sm text-slate-600">
            No clinician-entered localization annotations recorded for this scan yet.
          </p>
        ) : (
          <div className="mt-3 space-y-2">
            {annotations.map((ann) => (
              <div
                key={ann.id}
                className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-950"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
                  <span>
                    {ann.region_label} ({ann.anatomical_region} · {ann.view_projection} ·{" "}
                    {ann.anatomical_side})
                  </span>
                  <span className="rounded bg-emerald-200 px-2 py-0.5 font-mono">
                    Clinician-Entered ({ann.reviewer_name})
                  </span>
                </div>
                <p className="mt-1">
                  Status: <span className="font-mono">{ann.fracture_status}</span>
                  {ann.bbox_x_min !== null &&
                    ` · Box (top_left_pixel_xy): [${ann.bbox_x_min}, ${ann.bbox_y_min}, ${ann.bbox_x_max}, ${ann.bbox_y_max}]`}
                </p>
                {ann.notes && <p className="mt-1">Notes: {ann.notes}</p>}
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
