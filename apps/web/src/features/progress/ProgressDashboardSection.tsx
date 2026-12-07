import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import {
  formatPatientErrorMessage,
  getCaseTrend,
  listCases,
  listCaseFlags,
  listCaseSessions,
  listExerciseCatalog,
  reviewClinicianFlag,
  triggerSessionInference,
  type ClinicianFlag,
} from "../../lib/api";
import { useAuth } from "../auth/AuthContext";
import { demoSessions, demoFlags } from "./demoProgress";

function flagBadgeStyle(severity: ClinicianFlag["severity"]): string {
  switch (severity) {
    case "attention":
      return "border-rose-300 bg-rose-50 text-rose-900";
    case "warning":
      return "border-amber-300 bg-amber-50 text-amber-900";
    default:
      return "border-teal-300 bg-teal-50 text-teal-900";
  }
}

function formatAdherence(ratio: number | null): string {
  if (ratio === null) {
    return "--";
  }
  return `${Math.round(ratio * 100)}%`;
}

export function ProgressDashboardSection() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [demoView, setDemoView] = useState(Boolean(user?.is_demo_account));
  const [selectedCaseId, setSelectedCaseId] = useState<string>("");
  const [selectedExerciseId, setSelectedExerciseId] = useState<string>("");
  const [selectedSide, setSelectedSide] = useState<string>("");
  const [chartViewMode, setChartViewMode] = useState<"chart" | "table">("chart");
  const [flagNotes, setFlagNotes] = useState<Record<string, string>>({});
  const [flagMsg, setFlagMsg] = useState<string | null>(null);
  const [flagErr, setFlagErr] = useState<string | null>(null);
  const [selectedSessionId, setSelectedSessionId] = useState<string>("");
  const [inferenceMsg, setInferenceMsg] = useState<string | null>(null);
  const [inferenceErr, setInferenceErr] = useState<string | null>(null);

  const casesQuery = useQuery({
    queryKey: ["cases"],
    queryFn: listCases,
    enabled: Boolean(user),
  });

  const catalogQuery = useQuery({
    queryKey: ["exercise-catalog"],
    queryFn: listExerciseCatalog,
    enabled: Boolean(user),
  });

  const effectiveCaseId =
    selectedCaseId || (casesQuery.data && casesQuery.data.length > 0 ? casesQuery.data[0].id : "");

  const trendQuery = useQuery({
    queryKey: ["case-trend", effectiveCaseId, selectedExerciseId, selectedSide],
    queryFn: () =>
      getCaseTrend(effectiveCaseId, {
        exerciseId: selectedExerciseId || undefined,
        affectedSide: selectedSide || undefined,
      }),
    enabled: Boolean(user && effectiveCaseId),
  });

  const sessionsQuery = useQuery({
    queryKey: ["case-sessions", effectiveCaseId],
    queryFn: () => listCaseSessions(effectiveCaseId),
    enabled: Boolean(user && effectiveCaseId),
    refetchInterval: (query) => {
      const items = query.state.data;
      if (!items) {
        return false;
      }
      return items.some(
        (s) => s.movement_model_status === "queued" || s.movement_model_status === "running",
      )
        ? 1000
        : false;
    },
  });

  const inferenceMutation = useMutation({
    mutationFn: (sessionId: string) => triggerSessionInference(sessionId),
    onSuccess: (job) => {
      setInferenceErr(null);
      setInferenceMsg(
        `Model inference job status: ${job.status}${job.error_message ? ` (${job.error_message})` : ""}`,
      );
      void queryClient.invalidateQueries({ queryKey: ["case-sessions", effectiveCaseId] });
      void queryClient.invalidateQueries({ queryKey: ["models-comparison"] });
    },
    onError: (err) => {
      setInferenceMsg(null);
      setInferenceErr(err instanceof Error ? err.message : "Failed to run model inference.");
    },
  });

  const flagsQuery = useQuery({
    queryKey: ["case-flags", effectiveCaseId],
    queryFn: () => listCaseFlags(effectiveCaseId),
    enabled: Boolean(user && effectiveCaseId),
  });

  const flagReviewMutation = useMutation({
    mutationFn: ({ flagId, status }: { flagId: string; status: "acknowledged" | "resolved" }) =>
      reviewClinicianFlag(flagId, {
        status,
        clinician_notes: flagNotes[flagId]?.trim() || null,
      }),
    onSuccess: (updated) => {
      setFlagErr(null);
      setFlagMsg(`Updated flag '${updated.title}' to ${updated.status}. Prescription unchanged.`);
      void queryClient.invalidateQueries({ queryKey: ["case-flags", effectiveCaseId] });
      void queryClient.invalidateQueries({ queryKey: ["case-trend", effectiveCaseId] });
    },
    onError: (err) => {
      setFlagMsg(null);
      setFlagErr(err instanceof Error ? err.message : "Failed to update flag.");
    },
  });

  if (!user) {
    return null;
  }

  if (casesQuery.isLoading) {
    return <p className="text-sm text-slate-600">Loading accessible wrist cases...</p>;
  }

  if (!casesQuery.data || casesQuery.data.length === 0) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600 shadow-sm">
        No wrist cases available yet. Patients can create a case under X-rays; assigned clinicians
        see assigned cases here.
      </div>
    );
  }

  const trend = demoView
    ? {
        clinical_notice: "Demo data — synthetic sessions, not recorded exercise measurements.",
        outcome_forecasting_status: "unavailable",
        exercise_name: "Active Wrist Flexion & Extension",
        affected_side: "right",
        capture_protocol: "synthetic_demo",
        baseline_status: "insufficient_baseline_data",
        comparable_session_count: 0,
        excluded_session_count: 3,
        baseline_required_sessions: 3,
        baseline: null,
        latest_change: null,
      }
    : trendQuery.data;
  const displayedSessions = demoView ? demoSessions : sessionsQuery.data;
  const displayedFlags = demoView ? demoFlags : flagsQuery.data;
  const chartData = (demoView ? demoSessions : (trendQuery.data?.comparable_sessions ?? [])).map(
    (sess, idx) => ({
      label: `#${idx + 1} (${new Date(sess.started_at).toLocaleDateString()})`,
      romSpanDeg: sess.measured_rom_span_deg,
      romMaxDeg: sess.measured_rom_max_deg,
      romMinDeg: sess.measured_rom_min_deg,
      painScore: sess.patient_pain_score,
      adherencePct: sess.adherence_ratio !== null ? Math.round(sess.adherence_ratio * 100) : null,
    }),
  );

  return (
    <div className="space-y-6">
      {/* Scope & Protocol Compatibility Filters */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="grid gap-3 sm:grid-cols-3">
          <div>
            <label
              htmlFor="progress-case-select"
              className="block text-xs font-medium text-slate-700"
            >
              Wrist Case
            </label>
            <select
              id="progress-case-select"
              disabled={demoView}
              value={effectiveCaseId}
              onChange={(e) => setSelectedCaseId(e.target.value)}
              className="mt-1 h-9 w-full truncate rounded-md border border-slate-300 bg-white px-2.5 text-sm"
            >
              {casesQuery.data.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.title} ({c.affected_side})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label
              htmlFor="progress-ex-select"
              className="block text-xs font-medium text-slate-700"
            >
              Comparable Exercise Filter
            </label>
            <select
              id="progress-ex-select"
              disabled={demoView}
              value={selectedExerciseId}
              onChange={(e) => setSelectedExerciseId(e.target.value)}
              className="mt-1 h-9 w-full truncate rounded-md border border-slate-300 bg-white px-2.5 text-sm"
            >
              <option value="">Latest recorded exercise</option>
              {catalogQuery.data?.map((ex) => (
                <option key={ex.id} value={ex.id}>
                  {ex.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label
              htmlFor="progress-side-select"
              className="block text-xs font-medium text-slate-700"
            >
              Anatomical Side Filter
            </label>
            <select
              id="progress-side-select"
              disabled={demoView}
              value={selectedSide}
              onChange={(e) => setSelectedSide(e.target.value)}
              className="mt-1 h-9 w-full truncate rounded-md border border-slate-300 bg-white px-2.5 text-sm"
            >
              <option value="">Case / latest session side</option>
              <option value="left">Left wrist</option>
              <option value="right">Right wrist</option>
            </select>
          </div>
        </div>
      </section>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-teal-200 bg-teal-50 p-4 text-sm">
        <p>
          {demoView
            ? "Demo data · Three synthetic sessions and one illustrative review flag. Patient records are unchanged."
            : "Showing your recorded exercise data."}
        </p>
        <button
          type="button"
          aria-pressed={demoView}
          className="rounded border border-teal-700 bg-white px-3 py-2 text-teal-900"
          onClick={() => {
            setDemoView(!demoView);
            setSelectedSessionId("");
          }}
        >
          {demoView ? "Show my recorded data" : "Show presentation demo"}
        </button>
      </div>

      {trendQuery.isLoading && (
        <p className="text-sm text-slate-600">Loading comparable functional progress...</p>
      )}
      {trendQuery.error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"
        >
          {formatPatientErrorMessage(trendQuery.error, "Unable to load functional progress.")}
        </div>
      )}

      {trend && (
        <>
          {/* Clinical Boundary & Outcome Forecasting Notice */}
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-950">
            <p className="font-semibold">{trend.clinical_notice}</p>
            <p className="mt-1">
              Outcome forecasting status:{" "}
              <span className="font-mono font-semibold">{trend.outcome_forecasting_status}</span> ·
              Compatible scope:{" "}
              <span className="font-semibold">{trend.exercise_name ?? "Any"}</span> · Side:{" "}
              <span className="font-semibold">{trend.affected_side}</span> · Protocol:{" "}
              <span className="font-mono">{trend.capture_protocol}</span>
            </p>
          </div>

          {/* 3-Session Baseline & Measured Change Summary */}
          {!demoView && (
            <section className="grid gap-4 md:grid-cols-3">
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                <p className="text-xs font-medium text-slate-500">
                  Baseline Status (First 3 Valid)
                </p>
                <p className="mt-1 font-mono text-sm font-semibold text-slate-900">
                  {trend.baseline_status}
                </p>
                <p className="mt-1 text-xs text-slate-600">
                  Valid comparable sessions: {trend.comparable_session_count} /{" "}
                  {trend.baseline_required_sessions} required
                  {trend.excluded_session_count > 0 &&
                    ` (${trend.excluded_session_count} excluded)`}
                </p>
              </div>

              {trend.baseline_status === "insufficient_baseline_data" || !trend.baseline ? (
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-5 text-xs text-amber-950 shadow-sm md:col-span-2">
                  <p className="text-sm font-semibold">Insufficient Baseline Data</p>
                  <p className="mt-1">
                    At least {trend.baseline_required_sessions} valid comparable live-webcam
                    sessions (same exercise, side, and side-on protocol with sufficient tracking
                    completeness) are required before computing functional baseline change. Recorded
                    so far: <strong>{trend.comparable_session_count}</strong>.
                  </p>
                </div>
              ) : (
                <>
                  <div className="rounded-xl border border-slate-200 bg-white p-5 text-xs shadow-sm">
                    <p className="font-medium text-slate-500">Baseline Mean (First 3 Sessions)</p>
                    <p className="mt-1 text-lg font-semibold text-slate-900">
                      {trend.baseline.mean_rom_span_deg}° ROM span
                    </p>
                    <p className="mt-1 text-slate-600">
                      Mean Pain: {trend.baseline.mean_pain_score}/10 · Mean Adherence:{" "}
                      {formatAdherence(trend.baseline.mean_adherence_ratio)}
                    </p>
                  </div>

                  {trend.latest_change && (
                    <div className="rounded-xl border border-slate-200 bg-white p-5 text-xs shadow-sm">
                      <p className="font-medium text-slate-500">
                        Measured Functional Change vs Baseline
                      </p>
                      <p className="mt-1 text-lg font-semibold text-slate-900">
                        {trend.latest_change.rom_span_change_deg >= 0 ? "+" : ""}
                        {trend.latest_change.rom_span_change_deg}° ROM (±
                        {trend.latest_change.rom_uncertainty_deg}° uncertainty)
                      </p>
                      <p className="mt-1 font-mono text-slate-700">
                        {trend.latest_change.descriptive_rom_change} · Pain delta:{" "}
                        {trend.latest_change.pain_score_change >= 0 ? "+" : ""}
                        {trend.latest_change.pain_score_change}
                      </p>
                      <p className="mt-1 text-slate-500">
                        {trend.latest_change.change_rule_explanation}
                      </p>
                    </div>
                  )}
                </>
              )}
            </section>
          )}

          {/* Comparable Session Chart & Accessible Table */}
          <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold text-slate-900">
                ROM Excursion &amp; Pain Trend Across Comparable Sessions
                {demoView && " · Demo data"}
              </h3>
              {chartData.length > 0 && (
                <div className="inline-flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-xs">
                  <button
                    type="button"
                    onClick={() => setChartViewMode("chart")}
                    className={`rounded px-2.5 py-1 font-medium ${
                      chartViewMode === "chart"
                        ? "bg-teal-700 text-white"
                        : "text-slate-700 hover:bg-slate-200"
                    }`}
                  >
                    Trend Chart
                  </button>
                  <button
                    type="button"
                    onClick={() => setChartViewMode("table")}
                    className={`rounded px-2.5 py-1 font-medium ${
                      chartViewMode === "table"
                        ? "bg-teal-700 text-white"
                        : "text-slate-700 hover:bg-slate-200"
                    }`}
                  >
                    Data Table
                  </button>
                </div>
              )}
            </div>
            {chartData.length === 0 ? (
              <p className="mt-2 text-xs text-slate-600">
                No valid comparable live-webcam sessions recorded yet for this exercise and side.
              </p>
            ) : chartViewMode === "table" ? (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-slate-600">
                      <th className="py-2 pr-3">Session</th>
                      <th className="py-2 pr-3">ROM Span (deg)</th>
                      <th className="py-2 pr-3">Range Min–Max (deg)</th>
                      <th className="py-2 pr-3">Pain (0–10)</th>
                      <th className="py-2 pr-3">Plan Adherence</th>
                    </tr>
                  </thead>
                  <tbody>
                    {chartData.map((row) => (
                      <tr key={row.label} className="border-b border-slate-100">
                        <td className="py-2 pr-3 font-medium text-slate-900">{row.label}</td>
                        <td className="py-2 pr-3 font-mono text-slate-800">
                          {row.romSpanDeg !== null ? `${row.romSpanDeg}°` : "--"}
                        </td>
                        <td className="py-2 pr-3 font-mono text-slate-700">
                          {row.romMinDeg !== null && row.romMaxDeg !== null
                            ? `${row.romMinDeg}° to ${row.romMaxDeg}°`
                            : "--"}
                        </td>
                        <td className="py-2 pr-3 font-mono text-slate-800">
                          {row.painScore !== null ? `${row.painScore}/10` : "--"}
                        </td>
                        <td className="py-2 pr-3 font-mono text-slate-800">
                          {row.adherencePct !== null ? `${row.adherencePct}%` : "--"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="mt-4 h-64 w-full" data-testid="progress-trend-chart">
                <ResponsiveContainer width="100%" height={240}>
                  <LineChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="label" tick={{ fontSize: 11, fill: "#475569" }} />
                    <YAxis yAxisId="deg" tick={{ fontSize: 11, fill: "#475569" }} unit="°" />
                    <YAxis
                      yAxisId="pain"
                      orientation="right"
                      domain={[0, 10]}
                      tick={{ fontSize: 11, fill: "#475569" }}
                    />
                    <Tooltip />
                    <Legend />
                    <Line
                      yAxisId="deg"
                      type="monotone"
                      dataKey="romSpanDeg"
                      name="ROM Span (°)"
                      stroke="#0f766e"
                      strokeWidth={2}
                      dot={{ r: 4 }}
                    />
                    <Line
                      yAxisId="pain"
                      type="monotone"
                      dataKey="painScore"
                      name="Pain (0-10)"
                      stroke="#be123c"
                      strokeWidth={2}
                      dot={{ r: 4 }}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            )}
          </section>
        </>
      )}

      {/* Recorded Sessions Table (Comparable & Non-Comparable Shown Clearly) */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h3 className="text-base font-semibold text-slate-900">
          Completed &amp; Recorded Sessions ({displayedSessions?.length ?? 0})
          {demoView && " · Demo data"}
        </h3>
        {displayedSessions && displayedSessions.length === 0 ? (
          <p className="mt-2 text-xs text-slate-600">No exercise sessions recorded yet.</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-600">
                  <th className="py-2 pr-3">Date (Local)</th>
                  <th className="py-2 pr-3">Exercise / Side</th>
                  <th className="py-2 pr-3">Plan</th>
                  <th className="py-2 pr-3">Reps / Adherence</th>
                  <th className="py-2 pr-3">Measured ROM</th>
                  <th className="py-2 pr-3">Pain</th>
                  <th className="py-2 pr-3">Completeness / Comparability</th>
                </tr>
              </thead>
              <tbody>
                {displayedSessions?.map((sess) => (
                  <tr key={sess.id} className="border-b border-slate-100 align-top">
                    <td className="py-2 pr-3 text-slate-700">
                      {new Date(sess.started_at).toLocaleString()}
                    </td>
                    <td className="py-2 pr-3">
                      <div className="font-medium text-slate-900">{sess.exercise_name}</div>
                      <div className="text-slate-500">
                        {sess.affected_side} · {sess.input_source}
                      </div>
                    </td>
                    <td className="py-2 pr-3 font-mono text-slate-700">
                      v{sess.plan_version_number}
                    </td>
                    <td className="py-2 pr-3 text-slate-800">
                      <div>
                        <span className="font-semibold text-slate-900">
                          {sess.compliant_reps ?? sess.completed_reps} / {sess.prescribed_reps}
                        </span>{" "}
                        ({formatAdherence(sess.adherence_ratio)})
                      </div>
                      {((sess.out_of_range_reps ?? 0) > 0 || (sess.unverified_reps ?? 0) > 0) && (
                        <div className="mt-0.5 flex flex-wrap gap-x-2 gap-y-0.5 text-[11px] font-medium">
                          <span className="text-slate-600">{sess.completed_reps} detected</span>
                          {(sess.out_of_range_reps ?? 0) > 0 && (
                            <span className="text-rose-800">
                              {sess.out_of_range_reps} out of range
                            </span>
                          )}
                          {(sess.unverified_reps ?? 0) > 0 && (
                            <span className="text-amber-800">
                              {sess.unverified_reps} unverified
                            </span>
                          )}
                        </div>
                      )}
                    </td>
                    <td className="py-2 pr-3 text-slate-800">
                      {sess.measured_rom_span_deg !== null
                        ? `${sess.measured_rom_span_deg}° (${sess.measured_rom_min_deg}° to ${sess.measured_rom_max_deg}°)`
                        : "--"}
                    </td>
                    <td className="py-2 pr-3 text-slate-800">
                      {sess.patient_pain_score !== null ? `${sess.patient_pain_score}/10` : "--"}
                      {sess.stopped_early && (
                        <span className="ml-1 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                          Incomplete
                        </span>
                      )}
                      {sess.is_demo_session && (
                        <span className="ml-1 rounded bg-slate-200 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-800">
                          DEMO
                        </span>
                      )}
                    </td>
                    <td className="py-2 pr-3">
                      <span
                        className={`inline-block rounded px-2 py-0.5 font-mono text-[11px] font-semibold ${
                          sess.is_valid_comparable
                            ? "bg-emerald-100 text-emerald-900"
                            : "bg-amber-100 text-amber-900"
                        }`}
                      >
                        {sess.tracking_completeness_ratio !== null
                          ? `${Math.round(sess.tracking_completeness_ratio * 100)}%`
                          : "--"}{" "}
                        · {sess.is_valid_comparable ? "comparable" : "excluded"}
                      </span>
                      {sess.comparability_note && (
                        <p className="mt-1 text-slate-500">{sess.comparability_note}</p>
                      )}
                      <button
                        type="button"
                        disabled={demoView}
                        onClick={() => setSelectedSessionId(sess.id)}
                        className="mt-1 text-[11px] font-semibold text-teal-700 hover:underline"
                      >
                        {demoView
                          ? "Synthetic fixture — no recorded evidence"
                          : "Inspect 4-Layer Evidence"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* 4-Layer Session Evidence Breakdown */}
      {(() => {
        if (demoView) return null;
        const activeSession =
          sessionsQuery.data?.find((s) => s.id === selectedSessionId) ??
          sessionsQuery.data?.[0] ??
          null;
        if (!activeSession) {
          return null;
        }
        const preds = activeSession.model_predictions ?? [];
        const latestJob = activeSession.latest_inference_job ?? null;
        return (
          <section
            data-testid="four-layer-session-evidence"
            className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
              <div>
                <h3 className="text-base font-semibold text-slate-900">
                  4-Layer Session Separation — {activeSession.exercise_name} (
                  {new Date(activeSession.started_at).toLocaleString()})
                </h3>
                <p className="text-xs text-slate-500">
                  Rule-based measurements, ONNX model predictions, clinician judgments, and
                  longitudinal forecasts are strictly separated.
                </p>
              </div>
              <button
                type="button"
                disabled={inferenceMutation.isPending}
                onClick={() => inferenceMutation.mutate(activeSession.id)}
                className="rounded-md border border-teal-300 bg-teal-50 px-3 py-1.5 text-xs font-semibold text-teal-900 hover:bg-teal-100 disabled:opacity-50"
              >
                {inferenceMutation.isPending ? "Running..." : "Run ONNX Model Inference"}
              </button>
            </div>

            {inferenceMsg && (
              <p className="rounded bg-slate-50 p-2 text-xs text-slate-800">{inferenceMsg}</p>
            )}
            {inferenceErr && (
              <p role="alert" className="rounded bg-rose-50 p-2 text-xs text-rose-900">
                {inferenceErr}
              </p>
            )}

            <div className="grid gap-4 md:grid-cols-2">
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/40 p-3 text-xs">
                <p className="font-semibold text-emerald-950">1. Rule-Based Measured Movement</p>
                <p className="mt-1 text-slate-700">
                  Compliant Reps: {activeSession.compliant_reps ?? activeSession.completed_reps}/
                  {activeSession.prescribed_reps} ({formatAdherence(activeSession.adherence_ratio)})
                  {((activeSession.out_of_range_reps ?? 0) > 0 ||
                    (activeSession.unverified_reps ?? 0) > 0) &&
                    ` · ${activeSession.completed_reps} detected (` +
                      [
                        (activeSession.out_of_range_reps ?? 0) > 0
                          ? `${activeSession.out_of_range_reps} out of range`
                          : null,
                        (activeSession.unverified_reps ?? 0) > 0
                          ? `${activeSession.unverified_reps} unverified`
                          : null,
                      ]
                        .filter(Boolean)
                        .join(", ") +
                      ")"}
                  {" · "}ROM Span:{" "}
                  {activeSession.measured_rom_span_deg !== null
                    ? `${activeSession.measured_rom_span_deg}°`
                    : "unavailable"}{" "}
                  · Completeness:{" "}
                  {activeSession.tracking_completeness_ratio !== null
                    ? `${Math.round(activeSession.tracking_completeness_ratio * 100)}%`
                    : "unavailable"}
                </p>
                <p className="mt-1 font-mono text-[11px] text-slate-600">
                  Feature version: {activeSession.analysis_feature_version ?? "unavailable"}
                </p>
              </div>

              <div className="rounded-lg border border-teal-200 bg-teal-50/40 p-3 text-xs">
                <p className="font-semibold text-teal-950">
                  2. Sequence Model Predictions (ONNX Runtime)
                </p>
                <p className="mt-1 font-mono text-[11px] text-slate-700">
                  Status: {latestJob?.status ?? activeSession.movement_model_status}
                  {latestJob?.error_message ? ` — ${latestJob.error_message}` : ""}
                </p>
                {preds.length === 0 ? (
                  <p className="mt-1 text-slate-600">
                    Model predictions: unavailable (real trained ONNX registry required).
                  </p>
                ) : (
                  <ul className="mt-2 space-y-1">
                    {preds.map((p) => (
                      <li key={p.id} className="rounded bg-white px-2 py-1 text-slate-800">
                        <span className="font-mono font-semibold">{p.model_name}</span> (
                        {p.task_name}
                        ):{" "}
                        <span className="font-semibold">
                          {p.predicted_label ?? "unavailable"}
                        </span>{" "}
                        {p.max_score !== null && `(score ${p.max_score.toFixed(3)})`} ·{" "}
                        {p.latency_ms !== null ? `${p.latency_ms} ms` : "latency unavailable"}
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                <p className="font-semibold text-slate-900">3. Clinician Judgments &amp; Flags</p>
                <p className="mt-1 text-slate-700">
                  Prescribed under clinician-approved plan v{activeSession.plan_version_number} ·
                  Flags raised on this session: {activeSession.flags.length}. Clinicians approve all
                  exercise progression and diagnosis edits.
                </p>
              </div>

              <div className="rounded-lg border border-amber-200 bg-amber-50/70 p-3 text-xs">
                <p className="font-semibold text-amber-950">4. Future-Outcome Forecasts</p>
                <p className="mt-1 font-mono text-amber-900">status: unavailable</p>
                <p className="mt-1 text-amber-900">
                  Longitudinal patient follow-up labels and a defined prediction horizon are not
                  established. Functional metrics never predict fracture union.
                </p>
              </div>
            </div>
          </section>
        );
      })()}

      {/* Clinician Review Flags */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-base font-semibold text-slate-900">
              Clinician Review Flags ({displayedFlags?.length ?? 0})
            </h3>
            <p className="text-xs text-slate-500">
              Flags summarize quantitative session evidence against clinician-approved plan
              policies. They never diagnose complications or automatically change active plans.
            </p>
          </div>
        </div>

        {flagMsg && (
          <p className="mt-2 rounded bg-emerald-50 p-2 text-xs text-emerald-900">{flagMsg}</p>
        )}
        {flagErr && (
          <p role="alert" className="mt-2 rounded bg-rose-50 p-2 text-xs text-rose-900">
            {flagErr}
          </p>
        )}

        {displayedFlags && displayedFlags.length === 0 ? (
          <p className="mt-3 text-xs text-slate-600">No clinician review flags raised.</p>
        ) : (
          <div className="mt-3 space-y-3">
            {displayedFlags?.map((flag) => (
              <div
                key={flag.id}
                className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span
                      className={`rounded-full border px-2 py-0.5 font-mono text-[11px] font-semibold ${flagBadgeStyle(flag.severity)}`}
                    >
                      {flag.severity}
                    </span>
                    <span className="font-semibold text-slate-900">{flag.title}</span>
                  </div>
                  <span className="rounded bg-white px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-700">
                    {flag.status}
                  </span>
                </div>
                <p className="text-slate-700">{flag.evidence_summary}</p>
                <p className="font-mono text-[11px] text-slate-500">Policy: {flag.policy_rule}</p>

                {!demoView && user.role === "clinician" && flag.status === "open" && (
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <input
                      type="text"
                      placeholder="Clinician note (optional)"
                      value={flagNotes[flag.id] ?? ""}
                      onChange={(e) =>
                        setFlagNotes((prev) => ({ ...prev, [flag.id]: e.target.value }))
                      }
                      className="rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                    />
                    <button
                      type="button"
                      disabled={flagReviewMutation.isPending}
                      onClick={() =>
                        flagReviewMutation.mutate({ flagId: flag.id, status: "acknowledged" })
                      }
                      className="rounded bg-teal-700 px-2.5 py-1 text-xs font-medium text-white hover:bg-teal-800"
                    >
                      Acknowledge
                    </button>
                    <button
                      type="button"
                      disabled={flagReviewMutation.isPending}
                      onClick={() =>
                        flagReviewMutation.mutate({ flagId: flag.id, status: "resolved" })
                      }
                      className="rounded bg-emerald-700 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-800"
                    >
                      Resolve
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
