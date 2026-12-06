import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router-dom";
import { z } from "zod";

import {
  assignClinician,
  listCases,
  listCaseFlags,
  listClinicians,
  provisionClinician,
  resolveApiUrl,
  reviewClinicianFlag,
  submitClinicianReview,
  type CaseResponse,
} from "../../lib/api";
import { useAuth } from "../auth/AuthContext";
import { ClinicianPlanEditor } from "./ClinicianPlanEditor";

const reviewSchema = z.object({
  affected_side: z.enum(["left", "right", "bilateral", "unknown"]),
  injury_date: z.string().optional(),
  clinician_confirmed_diagnosis: z.string().max(2000).optional(),
  treatment_immobilization: z.string().max(2000).optional(),
  restrictions: z.string().max(2000).optional(),
});

type ReviewValues = z.infer<typeof reviewSchema>;

const provisionSchema = z.object({
  full_name: z.string().trim().min(2, "Full name must be at least 2 characters."),
  email: z.string().email("Enter a valid email address."),
  password: z.string().min(8, "Password must be at least 8 characters."),
});

type ProvisionValues = z.infer<typeof provisionSchema>;

function ClinicianCaseReviewCard({ wristCase }: { wristCase: CaseResponse }) {
  const queryClient = useQueryClient();
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const form = useForm<ReviewValues>({
    resolver: zodResolver(reviewSchema),
    defaultValues: {
      affected_side: wristCase.affected_side,
      injury_date: wristCase.injury_date ?? "",
      clinician_confirmed_diagnosis: wristCase.clinician_confirmed_diagnosis ?? "",
      treatment_immobilization: wristCase.treatment_immobilization ?? "",
      restrictions: wristCase.restrictions ?? "",
    },
  });

  const mutation = useMutation({
    mutationFn: (values: ReviewValues) =>
      submitClinicianReview(wristCase.id, {
        affected_side: values.affected_side,
        injury_date: values.injury_date ? values.injury_date : null,
        clinician_confirmed_diagnosis: values.clinician_confirmed_diagnosis?.trim() || null,
        treatment_immobilization: values.treatment_immobilization?.trim() || null,
        restrictions: values.restrictions?.trim() || null,
      }),
    onSuccess: () => {
      setErrorMessage(null);
      setStatusMessage("Clinician-confirmed case details saved.");
      void queryClient.invalidateQueries({ queryKey: ["cases"] });
      void queryClient.invalidateQueries({ queryKey: ["case", wristCase.id] });
    },
    onError: (err) => {
      setStatusMessage(null);
      setErrorMessage(err instanceof Error ? err.message : "Failed to save clinician review.");
    },
  });

  const flagsQuery = useQuery({
    queryKey: ["case-flags", wristCase.id],
    queryFn: () => listCaseFlags(wristCase.id),
  });

  const flagMutation = useMutation({
    mutationFn: ({ flagId, status }: { flagId: string; status: "acknowledged" | "resolved" }) =>
      reviewClinicianFlag(flagId, { status }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["case-flags", wristCase.id] });
    },
  });

  const onSubmit = form.handleSubmit(async (values) => {
    await mutation.mutateAsync(values);
  });

  return (
    <article className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-200 pb-3">
        <div>
          <h3 className="text-lg font-semibold text-slate-900">{wristCase.title}</h3>
          <p className="text-xs text-slate-500">
            Patient: <span className="font-medium text-slate-700">{wristCase.patient_name}</span> ·
            Case ID: <span className="font-mono">{wristCase.id}</span>
          </p>
        </div>
        {wristCase.diagnosis_confirmed_at && (
          <span className="rounded-full bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-800">
            Confirmed (UTC): {wristCase.diagnosis_confirmed_at}
          </span>
        )}
      </div>

      {wristCase.scans.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2">
          {wristCase.scans.map((scan) => (
            <div key={scan.id} className="rounded-lg border border-slate-200 bg-slate-50 p-2">
              <img
                src={resolveApiUrl(scan.derivative_url)}
                alt={`Private scan ${scan.original_filename}`}
                className="h-44 w-full rounded bg-slate-900 object-contain"
              />
              <p className="mt-2 text-xs text-slate-700">
                {scan.original_filename} · AI status: {scan.analysis_status}
              </p>
              <Link
                to={`/scans/${scan.id}`}
                className="mt-1 inline-block text-xs font-semibold text-teal-700 hover:underline"
              >
                Open X-ray results, annotation &amp; review
              </Link>
            </div>
          ))}
        </div>
      )}

      <form onSubmit={onSubmit} className="grid gap-4 sm:grid-cols-2">
        <div>
          <label
            htmlFor={`rev-side-${wristCase.id}`}
            className="block text-sm font-medium text-slate-700"
          >
            Confirmed Affected Side
          </label>
          <select
            id={`rev-side-${wristCase.id}`}
            {...form.register("affected_side")}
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
            htmlFor={`rev-date-${wristCase.id}`}
            className="block text-sm font-medium text-slate-700"
          >
            Confirmed Injury Date
          </label>
          <input
            id={`rev-date-${wristCase.id}`}
            type="date"
            {...form.register("injury_date")}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
        </div>

        <div className="sm:col-span-2">
          <label
            htmlFor={`rev-diag-${wristCase.id}`}
            className="block text-sm font-medium text-slate-700"
          >
            Clinician-Confirmed Diagnosis
          </label>
          <textarea
            id={`rev-diag-${wristCase.id}`}
            rows={2}
            placeholder="Clinician-entered diagnosis (never labeled as AI detection)"
            {...form.register("clinician_confirmed_diagnosis")}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
        </div>

        <div>
          <label
            htmlFor={`rev-treat-${wristCase.id}`}
            className="block text-sm font-medium text-slate-700"
          >
            Treatment / Immobilization Details
          </label>
          <textarea
            id={`rev-treat-${wristCase.id}`}
            rows={2}
            placeholder="e.g., Volar splint, non-operative follow-up"
            {...form.register("treatment_immobilization")}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
        </div>

        <div>
          <label
            htmlFor={`rev-rest-${wristCase.id}`}
            className="block text-sm font-medium text-slate-700"
          >
            Movement Restrictions
          </label>
          <textarea
            id={`rev-rest-${wristCase.id}`}
            rows={2}
            placeholder="e.g., Avoid weight-bearing; gentle active ROM only"
            {...form.register("restrictions")}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
        </div>

        {errorMessage && (
          <p role="alert" className="text-xs font-medium text-rose-700 sm:col-span-2">
            {errorMessage}
          </p>
        )}
        {statusMessage && (
          <p className="text-xs font-medium text-emerald-700 sm:col-span-2">{statusMessage}</p>
        )}

        <div className="sm:col-span-2">
          <button
            type="submit"
            disabled={mutation.isPending}
            className="rounded-md bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50"
          >
            {mutation.isPending ? "Saving..." : "Save Clinician Confirmation"}
          </button>
        </div>
      </form>

      <ClinicianPlanEditor caseId={wristCase.id} />

      <div className="space-y-2 border-t border-slate-200 pt-4">
        <div className="flex items-center justify-between gap-2">
          <h4 className="text-sm font-semibold text-slate-900">
            Session Review Flags ({flagsQuery.data?.length ?? 0})
          </h4>
          <Link to="/progress" className="text-xs font-semibold text-teal-700 hover:underline">
            Open Full Progress Charts
          </Link>
        </div>
        {flagsQuery.data && flagsQuery.data.length === 0 ? (
          <p className="text-xs text-slate-500">No session review flags raised for this case.</p>
        ) : (
          flagsQuery.data?.map((flag) => (
            <div
              key={flag.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-xs"
            >
              <div>
                <p className="font-semibold text-slate-900">
                  [{flag.severity}] {flag.title}{" "}
                  <span className="font-mono text-slate-600">({flag.status})</span>
                </p>
                <p className="text-slate-600">{flag.evidence_summary}</p>
              </div>
              {flag.status === "open" && (
                <div className="flex gap-1.5">
                  <button
                    type="button"
                    onClick={() => flagMutation.mutate({ flagId: flag.id, status: "acknowledged" })}
                    className="rounded bg-teal-700 px-2 py-1 text-white hover:bg-teal-800"
                  >
                    Acknowledge
                  </button>
                  <button
                    type="button"
                    onClick={() => flagMutation.mutate({ flagId: flag.id, status: "resolved" })}
                    className="rounded bg-emerald-700 px-2 py-1 text-white hover:bg-emerald-800"
                  >
                    Resolve
                  </button>
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </article>
  );
}

function AdminCaseAssignmentRow({
  wristCase,
  clinicians,
}: {
  wristCase: CaseResponse;
  clinicians: { id: string; full_name: string }[];
}) {
  const queryClient = useQueryClient();
  const [selectedClinician, setSelectedClinician] = useState(
    wristCase.assigned_clinician?.id ?? "",
  );
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const assignMutation = useMutation({
    mutationFn: (clinicianId: string) => assignClinician(wristCase.id, clinicianId),
    onSuccess: (updated) => {
      setStatusMsg(
        `Assigned ${updated.assigned_clinician?.full_name ?? "clinician"} to ${updated.title}.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["cases"] });
    },
    onError: (err) => {
      setStatusMsg(err instanceof Error ? err.message : "Assignment failed.");
    },
  });

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
      <div className="min-w-0">
        <p className="text-sm font-semibold text-slate-900">{wristCase.title}</p>
        <p className="text-xs text-slate-600">
          Patient: {wristCase.patient_name} · Current clinician:{" "}
          {wristCase.assigned_clinician ? wristCase.assigned_clinician.full_name : "Unassigned"}
        </p>
        {statusMsg && <p className="mt-1 text-xs font-medium text-emerald-700">{statusMsg}</p>}
      </div>
      <div className="flex items-center gap-2">
        <select
          aria-label={`Assign clinician for ${wristCase.title}`}
          value={selectedClinician}
          onChange={(e) => setSelectedClinician(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
        >
          <option value="">Select clinician...</option>
          {clinicians.map((clinician) => (
            <option key={clinician.id} value={clinician.id}>
              {clinician.full_name}
            </option>
          ))}
        </select>
        <button
          type="button"
          disabled={!selectedClinician || assignMutation.isPending}
          onClick={() => assignMutation.mutate(selectedClinician)}
          className="rounded-md bg-teal-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50"
        >
          {assignMutation.isPending ? "Assigning..." : "Assign"}
        </button>
      </div>
    </div>
  );
}

function AdminProvisionClinicianPanel() {
  const queryClient = useQueryClient();
  const [resultMsg, setResultMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const casesQuery = useQuery({
    queryKey: ["cases"],
    queryFn: listCases,
  });

  const cliniciansQuery = useQuery({
    queryKey: ["clinicians"],
    queryFn: listClinicians,
  });

  const form = useForm<ProvisionValues>({
    resolver: zodResolver(provisionSchema),
    defaultValues: { full_name: "", email: "", password: "" },
  });

  const mutation = useMutation({
    mutationFn: provisionClinician,
    onSuccess: (created) => {
      setErrorMsg(null);
      setResultMsg(`Provisioned clinician account: ${created.full_name} (${created.email}).`);
      form.reset();
      void queryClient.invalidateQueries({ queryKey: ["clinicians"] });
    },
    onError: (err) => {
      setResultMsg(null);
      setErrorMsg(err instanceof Error ? err.message : "Failed to provision clinician.");
    },
  });

  const onSubmit = form.handleSubmit(async (values) => {
    await mutation.mutateAsync(values);
  });

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">
          Administrator Clinician Provisioning
        </h2>
        <p className="mt-1 text-xs text-slate-500">
          Only administrators can create clinician accounts. Public registration creates patient
          accounts only.
        </p>

        {errorMsg && (
          <div role="alert" className="mt-3 rounded-lg bg-rose-50 p-3 text-sm text-rose-800">
            {errorMsg}
          </div>
        )}
        {resultMsg && (
          <div className="mt-3 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">
            {resultMsg}
          </div>
        )}

        <form onSubmit={onSubmit} className="mt-4 grid gap-4 sm:grid-cols-3">
          <div>
            <label htmlFor="prov-name" className="block text-sm font-medium text-slate-700">
              Clinician Full Name
            </label>
            <input
              id="prov-name"
              type="text"
              {...form.register("full_name")}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            {form.formState.errors.full_name && (
              <p className="mt-1 text-xs text-rose-700">
                {form.formState.errors.full_name.message}
              </p>
            )}
          </div>
          <div>
            <label htmlFor="prov-email" className="block text-sm font-medium text-slate-700">
              Email
            </label>
            <input
              id="prov-email"
              type="email"
              {...form.register("email")}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            {form.formState.errors.email && (
              <p className="mt-1 text-xs text-rose-700">{form.formState.errors.email.message}</p>
            )}
          </div>
          <div>
            <label htmlFor="prov-password" className="block text-sm font-medium text-slate-700">
              Initial Password
            </label>
            <input
              id="prov-password"
              type="password"
              {...form.register("password")}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            {form.formState.errors.password && (
              <p className="mt-1 text-xs text-rose-700">{form.formState.errors.password.message}</p>
            )}
          </div>
          <div className="sm:col-span-3">
            <button
              type="submit"
              disabled={mutation.isPending}
              className="rounded-md bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50"
            >
              {mutation.isPending ? "Creating..." : "Provision Clinician Account"}
            </button>
          </div>
        </form>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">
          Administrator Case-to-Clinician Assignment
        </h2>
        <p className="mt-1 text-xs text-slate-500">
          Assign provisioned clinicians to patient cases. Patients and unassigned clinicians cannot
          assign cases.
        </p>

        <div className="mt-4 space-y-3">
          {casesQuery.isLoading && <p className="text-sm text-slate-600">Loading cases...</p>}
          {casesQuery.data && casesQuery.data.length === 0 && (
            <p className="text-sm text-slate-600">No patient cases available to assign yet.</p>
          )}
          {casesQuery.data?.map((wristCase) => (
            <AdminCaseAssignmentRow
              key={wristCase.id}
              wristCase={wristCase}
              clinicians={cliniciansQuery.data ?? []}
            />
          ))}
        </div>
      </section>
    </div>
  );
}

export function ClinicianReviewSection() {
  const { user } = useAuth();
  const casesQuery = useQuery({
    queryKey: ["cases"],
    queryFn: listCases,
    enabled: user?.role === "clinician",
  });

  if (!user) {
    return null;
  }

  if (user.role === "admin") {
    return <AdminProvisionClinicianPanel />;
  }

  if (user.role !== "clinician") {
    return (
      <section className="rounded-xl border border-amber-200 bg-amber-50 p-6 text-sm text-amber-950">
        <h2 className="text-base font-semibold">Clinician Authorization Required</h2>
        <p className="mt-1">
          Your account role is <span className="font-mono font-semibold">{user.role}</span>.
          Clinician case review and diagnosis confirmation require an administrator-provisioned
          clinician account assigned to the case.
        </p>
      </section>
    );
  }

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Assigned Wrist Cases</h2>
        <p className="mt-1 text-xs text-slate-500">
          Only cases explicitly assigned to your clinician account appear below. Confirm or correct
          diagnosis, affected side, immobilization details, and restrictions.
        </p>
        <p className="mt-3 text-sm text-slate-700">
          To make exercises available to the patient, open the case below, complete and save its
          exercise plan, then choose Approve &amp; Activate when appropriate. Approve Plan alone
          leaves the plan awaiting activation. Future-dated plans appear on their scheduled start
          date. Patients cannot approve their own plans.
        </p>
      </div>

      {casesQuery.isLoading && <p className="text-sm text-slate-600">Loading assigned cases...</p>}
      {casesQuery.error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm">
          {casesQuery.error.message}
        </div>
      )}
      {casesQuery.data && casesQuery.data.length === 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600 shadow-sm">
          No wrist cases are currently assigned to you.
        </div>
      )}
      {casesQuery.data?.map((wristCase) => (
        <ClinicianCaseReviewCard key={wristCase.id} wristCase={wristCase} />
      ))}
    </div>
  );
}
