import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";

import { HealthStatusCard } from "../components/HealthStatusCard";
import { NoticeBanner, PageHeader, StatusPill, SurfaceCard } from "../components/ui";
import { formatLocalDateTime, formatSideLabel } from "../lib/format";
import {
  fetchApiHealth,
  formatPatientErrorMessage,
  getCase,
  getCaseTrend,
  getTodayExercises,
  listCaseSessions,
  listCases,
} from "../lib/api";
import { useAuth } from "./auth/AuthContext";
import { AuthPanel } from "./auth/AuthPanel";
import { CaseAndScansSection, CaseDetailsCard } from "./cases/CaseAndScansSection";
import { ClinicianReviewSection } from "./clinician/ClinicianReviewSection";
import { TodayExercisesSection } from "./exercises/TodayExercisesSection";
import { ModelComparisonSection } from "./models/ModelComparisonSection";
import { ProgressDashboardSection } from "./progress/ProgressDashboardSection";
import { ScanResultsWorkspace } from "./scans/ScanResultsSection";

export function DashboardPage() {
  const { user, isLoading } = useAuth();

  const healthCheckQuery = useQuery({
    queryKey: ["patient-service-status"],
    queryFn: ({ signal }) => fetchApiHealth(signal),
    staleTime: 30_000,
    retry: false,
  });

  const casesQuery = useQuery({
    queryKey: ["cases"],
    queryFn: listCases,
    enabled: Boolean(user),
  });

  const todayQuery = useQuery({
    queryKey: ["today-exercises"],
    queryFn: getTodayExercises,
    enabled: user?.role === "patient",
  });

  const primaryCase = casesQuery.data?.[0] ?? null;

  const sessionsQuery = useQuery({
    queryKey: ["case-sessions", primaryCase?.id ?? "none"],
    queryFn: () => listCaseSessions(primaryCase!.id),
    enabled: Boolean(user && primaryCase?.id),
  });

  const trendQuery = useQuery({
    queryKey: ["case-trend", primaryCase?.id ?? "none", "", ""],
    queryFn: () => getCaseTrend(primaryCase!.id),
    enabled: Boolean(user && primaryCase?.id),
  });

  const firstName = user?.full_name.split(" ")[0] ?? "";
  const isClinicianOrAdmin = user?.role === "clinician" || user?.role === "admin";

  // Determine honest next clinical/patient step from real API state
  const primaryTodayEntry =
    todayQuery.data?.find((entry) => entry.availability === "active") ??
    todayQuery.data?.[0] ??
    null;

  const primaryAction = (() => {
    if (!user) return null;
    if (isClinicianOrAdmin) {
      return {
        label: "Open Clinician Review",
        to: "/clinician-review",
        hint: "Review assigned cases, confirm diagnoses, and manage versioned exercise plans.",
      };
    }
    if (!primaryCase) {
      return {
        label: "Create Wrist Case",
        to: "/xrays",
        hint: "Create a wrist rehabilitation case to upload a doctor-provided X-ray.",
      };
    }
    if (primaryCase.scans.length === 0) {
      return {
        label: "Upload X-Ray",
        to: "/xrays",
        hint: "Upload a JPEG or PNG radiograph so your assigned clinician can review your case.",
      };
    }
    if (primaryTodayEntry?.availability === "active" && primaryTodayEntry.exercises.length > 0) {
      return {
        label: "Begin Approved Exercises",
        to: "/exercises",
        hint: `Active plan v${primaryTodayEntry.plan?.version_number ?? "-"} is ready with ${primaryTodayEntry.exercises.length} prescribed exercise(s).`,
      };
    }
    return {
      label: "Await Clinician Review",
      to: "/exercises",
      hint:
        primaryTodayEntry?.message ??
        "Exercises remain locked until your assigned clinician reviews your case and activates a plan.",
    };
  })();

  const sortedSessions = [...(sessionsQuery.data ?? [])].sort(
    (a, b) => new Date(b.started_at).getTime() - new Date(a.started_at).getTime(),
  );
  const latestSession = sortedSessions[0] ?? null;
  const trend = trendQuery.data ?? null;

  return (
    <div className="space-y-6">
      <PageHeader
        title={user ? `Welcome back, ${firstName}` : "Wrist Rehabilitation Workspace"}
        subtitle={
          user
            ? isClinicianOrAdmin
              ? "Review assigned wrist cases, confirm imaging context, and approve safe exercise parameters."
              : "Track clinician-approved wrist exercises, follow X-ray review status, and review functional movement trends."
            : "Sign in or register a patient account to create a wrist case, upload radiographs, and begin clinician-guided rehabilitation."
        }
        badge={
          user && primaryCase ? (
            <StatusPill
              tone={primaryTodayEntry?.availability === "active" ? "success" : "neutral"}
              withIcon
            >
              {primaryTodayEntry?.availability === "active"
                ? `Plan v${primaryTodayEntry.plan?.version_number ?? ""} Active`
                : primaryCase.clinician_confirmed_diagnosis
                  ? "Clinician Reviewed"
                  : "Pending Review"}
            </StatusPill>
          ) : undefined
        }
        actions={
          primaryAction && (
            <Link
              to={primaryAction.to}
              className="inline-flex items-center whitespace-nowrap rounded-md bg-teal-700 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-teal-800"
            >
              {primaryAction.label}
            </Link>
          )
        }
      />

      {healthCheckQuery.isError && (
        <NoticeBanner tone="danger" role="alert" title="Service Temporarily Unavailable">
          The rehabilitation server could not be reached right now. Your saved records remain
          stored; please retry shortly or check{" "}
          <Link to="/diagnostics" className="font-semibold underline">
            System Diagnostics
          </Link>
          .
        </NoticeBanner>
      )}

      {!isLoading && !user && <AuthPanel />}

      {user && (
        <>
          {/* Next Step & Current Case Overview */}
          <div className="grid gap-5 lg:grid-cols-3">
            <SurfaceCard className="p-5 lg:col-span-2">
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-3">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">
                    {isClinicianOrAdmin ? "Assigned Wrist Cases" : "Current Case & Care Status"}
                  </h3>
                  <p className="mt-0.5 text-xs text-slate-500">
                    {primaryAction?.hint ?? "Overview of active clinical records."}
                  </p>
                </div>
                {primaryCase && (
                  <Link
                    to={`/cases/${primaryCase.id}`}
                    className="whitespace-nowrap text-xs font-medium text-teal-700 hover:underline"
                  >
                    Case details
                  </Link>
                )}
              </div>

              {casesQuery.isLoading ? (
                <p className="mt-4 text-sm text-slate-600">Loading cases...</p>
              ) : !casesQuery.data || casesQuery.data.length === 0 ? (
                <div className="mt-4 rounded-md border border-dashed border-slate-300 bg-slate-50 p-5 text-sm text-slate-600">
                  <p className="font-medium text-slate-900">
                    {isClinicianOrAdmin
                      ? "No cases currently assigned"
                      : "No wrist case created yet"}
                  </p>
                  <p className="mt-1 text-xs text-slate-600">
                    {isClinicianOrAdmin
                      ? "Cases assigned to your clinician account will appear here."
                      : "Start by creating a wrist case and attaching a doctor-provided JPEG or PNG X-ray."}
                  </p>
                  {!isClinicianOrAdmin && (
                    <Link
                      to="/xrays"
                      className="mt-3 inline-flex rounded-md bg-teal-700 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-teal-800"
                    >
                      Create Wrist Case
                    </Link>
                  )}
                </div>
              ) : (
                <ul className="mt-4 divide-y divide-slate-100">
                  {casesQuery.data.map((item) => (
                    <li
                      key={item.id}
                      className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0"
                    >
                      <div className="min-w-0">
                        <Link
                          to={`/cases/${item.id}`}
                          className="text-sm font-semibold text-slate-900 hover:text-teal-700"
                        >
                          {item.title}
                        </Link>
                        <p className="mt-0.5 text-xs text-slate-600">
                          Side: {formatSideLabel(item.affected_side)} · {item.scans.length} scan(s)
                          · Clinician:{" "}
                          {item.assigned_clinician
                            ? item.assigned_clinician.full_name
                            : "Unassigned"}
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusPill
                          tone={item.clinician_confirmed_diagnosis ? "success" : "warning"}
                        >
                          {item.clinician_confirmed_diagnosis
                            ? "Diagnosis Confirmed"
                            : "Review Pending"}
                        </StatusPill>
                        <Link
                          to={isClinicianOrAdmin ? "/clinician-review" : "/xrays"}
                          className="text-xs font-medium text-teal-700 hover:underline"
                        >
                          Open
                        </Link>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </SurfaceCard>

            {/* Pending Review / Flags Card */}
            <SurfaceCard className="p-5">
              <h3 className="text-sm font-semibold text-slate-900">Clinical Review &amp; Safety</h3>
              <div className="mt-3 space-y-3 text-xs text-slate-700">
                {primaryCase ? (
                  <>
                    <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                      <p className="font-medium text-slate-500">Confirmed Diagnosis</p>
                      <p className="mt-1 font-medium text-slate-900">
                        {primaryCase.clinician_confirmed_diagnosis ??
                          "Pending clinician confirmation"}
                      </p>
                    </div>
                    <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                      <p className="font-medium text-slate-500">Movement Restrictions</p>
                      <p className="mt-1 text-slate-800">
                        {primaryCase.restrictions ?? "Awaiting clinician review"}
                      </p>
                    </div>
                    {trend && trend.open_flags_count > 0 && (
                      <NoticeBanner tone="warning">
                        <strong>{trend.open_flags_count} open session review flag(s)</strong>{" "}
                        awaiting clinician review under{" "}
                        <Link to="/progress" className="font-semibold underline">
                          Progress
                        </Link>
                        .
                      </NoticeBanner>
                    )}
                  </>
                ) : (
                  <p className="text-xs text-slate-600">
                    Diagnosis, immobilization, and permitted ROM bounds remain unknown until
                    confirmed by an assigned clinician.
                  </p>
                )}
              </div>
            </SurfaceCard>
          </div>

          {/* Patient Action Cards: Approved Exercises, Latest Session & Progress Summary */}
          {!isClinicianOrAdmin && primaryCase && (
            <div className="grid gap-5 lg:grid-cols-3">
              {/* Today's Approved Exercises */}
              <SurfaceCard className="p-5">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Today&apos;s Approved Exercises
                  </h3>
                  <Link
                    to="/exercises"
                    className="text-xs font-medium text-teal-700 hover:underline"
                  >
                    View plan
                  </Link>
                </div>

                {todayQuery.isLoading ? (
                  <p className="mt-3 text-xs text-slate-600">Checking plan status...</p>
                ) : primaryTodayEntry?.availability === "active" &&
                  primaryTodayEntry.exercises.length > 0 ? (
                  <div className="mt-3 space-y-2.5">
                    {primaryTodayEntry.plan?.permitted_rom_min_deg !== null &&
                      primaryTodayEntry.plan?.permitted_rom_max_deg !== null && (
                        <p className="text-xs text-slate-600">
                          Permitted ROM:{" "}
                          <span className="font-mono font-semibold text-slate-900">
                            {primaryTodayEntry.plan?.permitted_rom_min_deg}° to{" "}
                            {primaryTodayEntry.plan?.permitted_rom_max_deg}°
                          </span>
                        </p>
                      )}
                    <ul className="space-y-2">
                      {primaryTodayEntry.exercises.map((ex) => (
                        <li
                          key={ex.id}
                          className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs"
                        >
                          <p className="font-semibold text-slate-900">{ex.exercise_name}</p>
                          <p className="mt-0.5 text-slate-600">
                            {ex.sets} set(s) × {ex.reps_per_set} reps · {ex.frequency_per_day}×/day
                          </p>
                        </li>
                      ))}
                    </ul>
                    <Link
                      to="/exercises"
                      className="inline-flex w-full justify-center rounded-md bg-teal-700 px-3 py-2 text-xs font-medium text-white hover:bg-teal-800"
                    >
                      Open Exercise Tracker
                    </Link>
                  </div>
                ) : (
                  <p className="mt-3 text-xs text-slate-600">
                    {primaryTodayEntry?.message ?? "No active exercise plan is approved for today."}
                  </p>
                )}
              </SurfaceCard>

              {/* Latest Saved Session (only populated if real data exists) */}
              <SurfaceCard className="p-5">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-slate-900">Latest Saved Session</h3>
                  <Link
                    to="/progress"
                    className="text-xs font-medium text-teal-700 hover:underline"
                  >
                    Session log
                  </Link>
                </div>

                {sessionsQuery.isLoading ? (
                  <p className="mt-3 text-xs text-slate-600">Loading sessions...</p>
                ) : latestSession ? (
                  <div className="mt-3 space-y-2 text-xs text-slate-700">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-slate-900">
                        {latestSession.exercise_name}
                      </span>
                      <StatusPill tone={latestSession.is_valid_comparable ? "success" : "warning"}>
                        {latestSession.is_valid_comparable ? "Comparable" : "Excluded"}
                      </StatusPill>
                    </div>
                    <p className="text-slate-500">
                      {formatLocalDateTime(latestSession.started_at)}
                    </p>
                    <dl className="grid grid-cols-2 gap-2 pt-1">
                      <div className="rounded bg-slate-50 p-2">
                        <dt className="text-[11px] text-slate-500">Compliant Reps</dt>
                        <dd className="font-mono font-semibold text-slate-900">
                          {latestSession.compliant_reps ?? latestSession.completed_reps} /{" "}
                          {latestSession.prescribed_reps}
                        </dd>
                        {((latestSession.out_of_range_reps ?? 0) > 0 ||
                          (latestSession.unverified_reps ?? 0) > 0) && (
                          <p className="mt-0.5 text-[10px] text-slate-600">
                            {latestSession.completed_reps} detected
                            {(latestSession.out_of_range_reps ?? 0) > 0
                              ? ` · ${latestSession.out_of_range_reps} out-of-range`
                              : ""}
                            {(latestSession.unverified_reps ?? 0) > 0
                              ? ` · ${latestSession.unverified_reps} unverified`
                              : ""}
                          </p>
                        )}
                      </div>
                      <div className="rounded bg-slate-50 p-2">
                        <dt className="text-[11px] text-slate-500">Measured ROM</dt>
                        <dd className="font-mono font-semibold text-slate-900">
                          {latestSession.measured_rom_span_deg !== null
                            ? `${latestSession.measured_rom_span_deg}°`
                            : "--"}
                        </dd>
                      </div>
                    </dl>
                  </div>
                ) : (
                  <div className="mt-3 space-y-2 text-xs text-slate-600">
                    <p>No completed or paused exercise sessions have been recorded yet.</p>
                    {primaryTodayEntry?.availability === "active" && (
                      <Link
                        to="/exercises"
                        className="inline-block font-medium text-teal-700 hover:underline"
                      >
                        Start your first tracked session
                      </Link>
                    )}
                  </div>
                )}
              </SurfaceCard>

              {/* Progress Summary */}
              <SurfaceCard className="p-5">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-slate-900">Progress Summary</h3>
                  <Link
                    to="/progress"
                    className="text-xs font-medium text-teal-700 hover:underline"
                  >
                    Full charts
                  </Link>
                </div>

                {trendQuery.isLoading ? (
                  <p className="mt-3 text-xs text-slate-600">Loading trend...</p>
                ) : trend && trend.baseline_status === "established" && trend.baseline ? (
                  <div className="mt-3 space-y-2 text-xs text-slate-700">
                    <p>
                      Baseline ROM span:{" "}
                      <span className="font-mono font-semibold text-slate-900">
                        {trend.baseline.mean_rom_span_deg}°
                      </span>{" "}
                      ({trend.baseline.session_count} sessions)
                    </p>
                    {trend.latest_change && (
                      <p>
                        Latest change:{" "}
                        <span className="font-mono font-semibold text-slate-900">
                          {trend.latest_change.rom_span_change_deg >= 0 ? "+" : ""}
                          {trend.latest_change.rom_span_change_deg}°
                        </span>{" "}
                        (±{trend.latest_change.rom_uncertainty_deg}° uncertainty)
                      </p>
                    )}
                    <p className="text-[11px] text-slate-500">
                      Valid comparable sessions: {trend.comparable_session_count}
                    </p>
                  </div>
                ) : (
                  <div className="mt-3 space-y-1.5 text-xs text-slate-600">
                    <p className="font-medium text-slate-800">Baseline not yet established</p>
                    <p>
                      Requires {trend?.baseline_required_sessions ?? 3} valid comparable sessions (
                      {trend?.comparable_session_count ?? 0} recorded so far).
                    </p>
                  </div>
                )}
              </SurfaceCard>
            </div>
          )}
        </>
      )}

      {/* Compact Clinical & Research Scope Notice */}
      <NoticeBanner tone="warning" title="Research Prototype Boundaries">
        Movement metrics assess wrist function and adherence only. They do not determine bone union,
        healing percentage, or readiness to discontinue immobilization. For model benchmarks and
        academic study details, open{" "}
        <Link to="/models" className="font-semibold underline">
          Research &amp; Models
        </Link>
        .
      </NoticeBanner>
    </div>
  );
}

export function XraysPage() {
  const { user, isLoading } = useAuth();

  return (
    <div className="space-y-6">
      <PageHeader
        title="Wrist Cases & X-Ray Uploads"
        subtitle="Create a wrist rehabilitation case, upload doctor-provided JPEG/PNG radiographs privately, and inspect experimental analysis or clinician-entered annotations."
        badge={<StatusPill tone="warning">AI Localization: unavailable</StatusPill>}
      />

      {!isLoading && !user && <AuthPanel />}
      {user && <CaseAndScansSection />}
    </div>
  );
}

export function ScanResultsPage() {
  const { scanId } = useParams<{ scanId: string }>();
  const { user, isLoading } = useAuth();

  if (isLoading) {
    return <p className="text-sm text-slate-600">Checking session...</p>;
  }
  if (!user) {
    return (
      <div className="space-y-6">
        <NoticeBanner tone="warning">
          Authentication is required to view X-ray results and clinician annotations.
        </NoticeBanner>
        <AuthPanel />
      </div>
    );
  }
  if (!scanId) {
    return null;
  }
  return <ScanResultsWorkspace scanId={scanId} />;
}

export function CaseDetailPage() {
  const { caseId } = useParams<{ caseId: string }>();
  const { user, isLoading } = useAuth();

  const caseQuery = useQuery({
    queryKey: ["case", caseId],
    queryFn: () => getCase(caseId!),
    enabled: Boolean(user && caseId),
    retry: false,
  });

  if (isLoading) {
    return <p className="text-sm text-slate-600">Checking session...</p>;
  }

  if (!user) {
    return (
      <div className="space-y-6">
        <NoticeBanner tone="warning">
          Authentication is required to view wrist case details.
        </NoticeBanner>
        <AuthPanel />
      </div>
    );
  }

  if (caseQuery.isLoading) {
    return <p className="text-sm text-slate-600">Loading wrist case...</p>;
  }

  if (caseQuery.error) {
    return (
      <NoticeBanner tone="danger" role="alert" title="Unable to Open Wrist Case">
        {formatPatientErrorMessage(caseQuery.error, "Unable to open this wrist case.")}
      </NoticeBanner>
    );
  }

  if (!caseQuery.data) {
    return null;
  }

  return (
    <CaseDetailsCard
      wristCase={caseQuery.data}
      canUpload={user.role === "patient" && caseQuery.data.patient_id === user.id}
    />
  );
}

export function ExercisesPage() {
  const { user, isLoading } = useAuth();

  return (
    <div className="space-y-6">
      <PageHeader
        title="Wrist Rehabilitation Exercises"
        subtitle="Perform clinician-approved exercises with side-on MediaPipe webcam tracking or recorded-video replay verification."
        badge={
          <StatusPill tone="success" withIcon>
            Supported: Wrist Flexion &amp; Extension
          </StatusPill>
        }
      />

      {!isLoading && !user && <AuthPanel />}
      {user && <TodayExercisesSection />}
    </div>
  );
}

export function ProgressPage() {
  const { user, isLoading } = useAuth();

  return (
    <div className="space-y-6">
      <PageHeader
        title="Functional Progress & Review Flags"
        subtitle="Inspect completed sessions, comparable ROM trends, plan-compliant adherence, pain check-ins, tracking quality, and clinician review flags."
        badge={<StatusPill tone="warning">Outcome Forecasting: unavailable</StatusPill>}
      />

      {!isLoading && !user && <AuthPanel />}
      {user && <ProgressDashboardSection />}
    </div>
  );
}

export function ModelsPage() {
  const { user, isLoading } = useAuth();

  return (
    <div className="space-y-6">
      <PageHeader
        title="Research Overview & Model Comparison"
        subtitle="Fracture Recovery Progress Prediction Using Spatio-Temporal Graph Convolutional Network, Bidirectional Long Short-Term Memory, and Transformer."
      />

      <SurfaceCard className="p-5 text-xs text-slate-700">
        <h3 className="text-sm font-semibold text-slate-900">
          Academic Scope &amp; Evidence Policy
        </h3>
        <p className="mt-1.5 leading-relaxed">
          Academic Project BCD705 · SIH 2026 PS 26200 (Initial anatomical scope: wrist fractures and
          wrist functional rehabilitation). All displayed metrics below are read directly from
          script-generated evaluation outputs in <span className="font-mono">ml/reports/</span> and
          measured ONNX Runtime latencies. Missing models or unestablished datasets remain{" "}
          <span className="font-mono font-semibold">unavailable</span>.
        </p>
      </SurfaceCard>

      {!isLoading && !user && <AuthPanel />}
      {user && <ModelComparisonSection />}
    </div>
  );
}

export function ClinicianReviewPage() {
  const { user, isLoading } = useAuth();

  return (
    <div className="space-y-6">
      <PageHeader
        title="Clinician Case & Plan Review"
        subtitle="Confirm affected wrist side, diagnosis, immobilization details, restrictions, versioned exercise plans, and patient review flags."
      />

      {!isLoading && !user && <AuthPanel />}
      {user && <ClinicianReviewSection />}
    </div>
  );
}

export function DiagnosticsPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="System & Developer Diagnostics"
        subtitle="Live backend health telemetry, database dialect, environment metadata, and capability readiness."
      />

      <HealthStatusCard />
    </div>
  );
}
