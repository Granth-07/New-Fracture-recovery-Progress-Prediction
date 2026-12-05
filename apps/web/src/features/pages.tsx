import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";

import { EmptyStateCard } from "../components/EmptyStateCard";
import { HealthStatusCard } from "../components/HealthStatusCard";
import { getCase, listCases } from "../lib/api";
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
  const casesQuery = useQuery({
    queryKey: ["cases"],
    queryFn: listCases,
    enabled: Boolean(user),
  });

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-xl font-semibold text-slate-900">Patient &amp; Research Dashboard</h2>
        <p className="mt-2 text-sm text-slate-600">
          {user
            ? `Signed in as ${user.full_name} (${user.role}). Manage wrist rehabilitation cases and private X-ray uploads under X-rays or Clinician Review.`
            : "Sign in as a patient, clinician, or administrator—or register a new patient account—to create wrist cases and upload private X-ray images."}
        </p>
      </div>

      {!isLoading && !user && <AuthPanel />}

      <HealthStatusCard />

      <div className="grid gap-4 md:grid-cols-2">
        {user ? (
          <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <h2 className="text-lg font-semibold text-slate-900">Accessible Wrist Cases</h2>
            {casesQuery.isLoading ? (
              <p className="mt-2 text-sm text-slate-600">Loading cases...</p>
            ) : casesQuery.data && casesQuery.data.length > 0 ? (
              <ul className="mt-3 space-y-2 text-sm">
                {casesQuery.data.map((item) => (
                  <li
                    key={item.id}
                    className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2"
                  >
                    <span className="font-medium text-slate-900">{item.title}</span>
                    <span className="text-xs text-slate-600">
                      {item.scans.length} scan(s) · {item.affected_side}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-sm text-slate-600">
                No wrist cases found for your account yet.
              </p>
            )}
          </section>
        ) : (
          <EmptyStateCard
            title="Active Wrist Case"
            statusLabel="Empty — Sign In Required"
            description="Sign in or register as a patient above to create a wrist case and upload private JPEG/PNG X-ray images."
            requirements={[
              "Authenticated session (HttpOnly cookie + CSRF protection)",
              "Patient-created wrist case with optional clinician assignment",
              "Clinician confirmation of diagnosis, side, and restrictions",
            ]}
          />
        )}

        <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-lg font-semibold text-slate-900">Research Model Comparison</h2>
            <Link to="/models" className="text-xs font-semibold text-sky-700 hover:underline">
              Open /models
            </Link>
          </div>
          <p className="text-sm text-slate-600">
            View ST-GCN, BiLSTM, Temporal Transformer, feature baseline, and exploratory X-ray
            comparison metrics read directly from generated evaluation reports in{" "}
            <span className="font-mono">ml/reports/</span>.
          </p>
        </div>
      </div>
    </div>
  );
}

export function XraysPage() {
  const { user, isLoading } = useAuth();

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold text-slate-900">
            Doctor-Provided X-Ray Upload &amp; Experimental Analysis
          </h2>
          <span className="inline-flex items-center rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-800">
            AI Localization: unavailable
          </span>
        </div>
        <p className="mt-2 text-sm text-slate-600">
          Private JPEG/PNG X-ray uploads are stored outside the web root with authenticated access
          only. Open any uploaded scan to run supported experimental classification (or view honest
          unavailability), inspect calibrated scores/uncertainty, and review clinician-entered
          annotations. Model results never activate exercises or clear patients.
        </p>
      </div>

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
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
          Authentication is required to view X-ray results and clinician annotations.
        </div>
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
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
          Authentication is required to view wrist case details.
        </div>
        <AuthPanel />
      </div>
    );
  }

  if (caseQuery.isLoading) {
    return <p className="text-sm text-slate-600">Loading wrist case...</p>;
  }

  if (caseQuery.error) {
    return (
      <div
        role="alert"
        className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-900"
      >
        <h2 className="text-base font-semibold">Unable to Open Wrist Case</h2>
        <p className="mt-1">{caseQuery.error.message}</p>
      </div>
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
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold text-slate-900">
            Wrist Rehabilitation Exercises &amp; Approved Plans
          </h2>
          <span className="inline-flex items-center rounded-full border border-emerald-300 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-900">
            Webcam Tracking: Wrist Flexion/Extension
          </span>
        </div>
        <p className="mt-2 text-sm text-slate-600">
          Review today&apos;s clinician-approved exercises and perform supported wrist
          flexion/extension sessions with side-on MediaPipe tracking or recorded-video replay.
        </p>
      </div>

      {!isLoading && !user && <AuthPanel />}
      {user && <TodayExercisesSection />}
    </div>
  );
}

export function ProgressPage() {
  const { user, isLoading } = useAuth();

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold text-slate-900">
            Functional Rehabilitation Progress &amp; Review Flags
          </h2>
          <span className="inline-flex items-center rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-800">
            Outcome Forecasting: unavailable
          </span>
        </div>
        <p className="mt-2 text-sm text-slate-600">
          Review real completed sessions, compatible ROM trajectories, adherence against the
          prescribed plan, patient-reported pain, tracking quality, and clinician policy flags.
          Movement measures wrist function only and never predicts bone union or healing time.
        </p>
      </div>

      {!isLoading && !user && <AuthPanel />}
      {user && <ProgressDashboardSection />}
    </div>
  );
}

export function ModelsPage() {
  const { user, isLoading } = useAuth();

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">
          Research Model Comparison &amp; Evaluation Evidence
        </h2>
        <p className="mt-1 text-sm text-slate-600">
          All reported metrics are read directly from script-generated evaluation files in{" "}
          <span className="font-mono">ml/reports/</span> and observed ONNX Runtime latencies.
          Missing models or undefined metrics remain explicitly unavailable.
        </p>
      </div>

      {!isLoading && !user && <AuthPanel />}
      {user && <ModelComparisonSection />}
    </div>
  );
}

export function ClinicianReviewPage() {
  const { user, isLoading } = useAuth();

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Clinician Case &amp; Plan Review</h2>
        <p className="mt-1 text-sm text-slate-600">
          Assigned clinicians confirm diagnosis, affected side, immobilization details, and movement
          restrictions. Versioned exercise plan approval is deferred to Phase 5.
        </p>
      </div>

      {!isLoading && !user && <AuthPanel />}
      {user && <ClinicianReviewSection />}
    </div>
  );
}
