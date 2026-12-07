import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { AppProviders, AppRoutes } from "../src/app/App";
import { WristTrackerPanel } from "../src/features/exercises/WristTrackerPanel";
import * as mediapipeLoader from "../src/tracking/mediapipeLoader";
import { HAND_INDICES, POSE_INDICES, type LandmarkPoint } from "../src/tracking";

function jsonResponse(payload: unknown, status = 200, statusText = "OK"): Response {
  return new Response(JSON.stringify(payload), {
    status,
    statusText,
    headers: { "Content-Type": "application/json" },
  });
}

const HEALTH_OK = {
  status: "ok",
  service: "Wrist Fracture Rehabilitation Research API",
  version: "0.1.0",
  environment: "development",
  timestamp_utc: "2026-12-04T00:00:00Z",
  database: { status: "connected", dialect: "sqlite" },
  capabilities: {
    xray_analysis: "unavailable",
    movement_analysis: "unavailable",
    outcome_forecasting: "unavailable",
  },
  notice: "Research prototype only; clinical validation is not established.",
};

function setupFetchMock(options?: {
  healthResponse?: Response | Error;
  meResponse?: Response;
  cases?: unknown[];
  clinicians?: unknown[];
  analyses?: unknown[];
  annotations?: unknown[];
  exercises?: unknown[];
  plans?: unknown[];
  todayExercises?: unknown[];
  trend?: unknown;
  sessions?: unknown[];
  flags?: unknown[];
  modelsComparison?: unknown;
}) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";

    if (url.endsWith("/api/v1/health")) {
      if (options?.healthResponse instanceof Error) {
        throw options.healthResponse;
      }
      return options?.healthResponse ?? jsonResponse(HEALTH_OK);
    }
    if (url.endsWith("/api/v1/auth/me")) {
      return options?.meResponse ?? jsonResponse({ detail: "Authentication required." }, 401);
    }
    if (url.endsWith("/api/v1/auth/logout")) {
      return jsonResponse({ status: "logged_out" });
    }
    if (url.endsWith("/api/v1/cases")) {
      return jsonResponse(options?.cases ?? []);
    }
    if (url.endsWith("/api/v1/clinicians")) {
      return jsonResponse(options?.clinicians ?? []);
    }
    if (url.includes("/api/v1/scans/") && url.endsWith("/analyses")) {
      return jsonResponse(options?.analyses ?? []);
    }
    if (url.includes("/api/v1/scans/") && url.endsWith("/annotations")) {
      return jsonResponse(options?.annotations ?? []);
    }
    if (url.endsWith("/api/v1/exercises")) {
      return jsonResponse(
        options?.exercises ?? [
          {
            id: "ex-flex",
            slug: "wrist_flexion_extension",
            name: "Active Wrist Flexion & Extension",
            anatomical_region: "wrist",
            description: "Controlled sagittal wrist flexion and extension.",
            instructions: "Move slowly within clinician-approved ROM.",
            camera_positioning: "Side-on sagittal view showing forearm and hand.",
            tracking_support_status: "supported",
            source: "Rehab protocol reference",
            clinical_review_status: "Clinician dosage required per case",
          },
          {
            id: "ex-dev",
            slug: "wrist_radial_ulnar_deviation",
            name: "Wrist Radial & Ulnar Deviation",
            anatomical_region: "wrist",
            description: "Side-to-side wrist movement.",
            instructions: "Only perform if prescribed.",
            camera_positioning: "Frontal overhead placement.",
            tracking_support_status: "unavailable",
            source: "Rehab protocol reference",
            clinical_review_status: "Clinician dosage required; tracking not supported yet",
          },
        ],
      );
    }
    if (url.includes("/api/v1/cases/") && url.endsWith("/plans")) {
      return jsonResponse(options?.plans ?? []);
    }
    if (url.includes("/api/v1/cases/") && url.endsWith("/prescriptions")) {
      return jsonResponse([]);
    }
    if (url.includes("/api/v1/today-exercises")) {
      return jsonResponse(options?.todayExercises ?? []);
    }
    if (url.includes("/api/v1/cases/") && url.includes("/trend")) {
      return jsonResponse(
        options?.trend ?? {
          case_id: "case-1",
          case_title: "Wrist Case",
          exercise_id: null,
          exercise_name: null,
          affected_side: "unknown",
          capture_protocol: "side_on_sagittal_v1",
          total_completed_sessions: 0,
          comparable_session_count: 0,
          excluded_session_count: 0,
          baseline_required_sessions: 3,
          baseline_status: "insufficient_baseline_data",
          baseline: null,
          latest_change: null,
          comparable_sessions: [],
          excluded_sessions: [],
          open_flags_count: 0,
          clinical_notice:
            "Measured ROM, adherence, and pain track functional rehabilitation only.",
          outcome_forecasting_status: "unavailable",
        },
      );
    }
    if (url.includes("/api/v1/cases/") && url.endsWith("/sessions")) {
      return jsonResponse(options?.sessions ?? []);
    }
    if (url.includes("/api/v1/cases/") && url.endsWith("/flags")) {
      return jsonResponse(options?.flags ?? []);
    }
    if (url.endsWith("/api/v1/models/comparison")) {
      return jsonResponse(
        options?.modelsComparison ?? {
          movement_pipeline_status: "blocked",
          movement_serving_status: "unavailable",
          movement_serving_reason: "No trained ONNX movement registry present.",
          blocked_reason: "Movement dataset manifest not found.",
          pipeline_version: null,
          preprocessing_version: null,
          evaluation_protocol: null,
          seed: null,
          dataset_summary: null,
          tasks: {},
          xray_baseline: {
            status: "unavailable",
            localization_status: "unavailable",
            limitations: [],
          },
          outcome_forecasting: {
            status: "unavailable",
            reason: "Longitudinal follow-up labels missing.",
          },
          separation_notice:
            "Rule-based movement, model predictions, clinician judgments, and forecasts remain separate.",
        },
      );
    }
    return jsonResponse({ detail: "Not found" }, 404, "Not Found");
  });
}

describe("Wrist Fracture Rehabilitation App (Phase 1 & 2)", () => {
  it("renders role-aware patient navigation, patient dashboard without DB internals, and honest diagnostics at /diagnostics", async () => {
    setupFetchMock();

    render(
      <AppProviders>
        <MemoryRouter initialEntries={["/"]}>
          <AppRoutes />
        </MemoryRouter>
      </AppProviders>,
    );

    expect(screen.getByRole("link", { name: "Dashboard" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "X-rays & Prescriptions" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Exercises" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Progress" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Research" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Diagnostics" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Clinician Review" })).not.toBeInTheDocument();
    expect(screen.queryByText("connected (sqlite)")).not.toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Register Patient" })).toBeInTheDocument();

    // Navigate to secondary developer diagnostics view for raw health/DB dialect telemetry
    await userEvent.click(screen.getByRole("link", { name: "Diagnostics" }));
    await waitFor(() => {
      expect(screen.getByText("Connected (ok)")).toBeInTheDocument();
    });
    expect(screen.getByText("connected (sqlite)")).toBeInTheDocument();
    expect(screen.getAllByText("unavailable").length).toBeGreaterThanOrEqual(3);
  });

  it("displays known HTTP status and error detail when diagnostics health endpoint fails", async () => {
    setupFetchMock({
      healthResponse: jsonResponse(
        { detail: "Database check timed out" },
        503,
        "Service Unavailable",
      ),
    });

    render(
      <AppProviders>
        <MemoryRouter initialEntries={["/diagnostics"]}>
          <AppRoutes />
        </MemoryRouter>
      </AppProviders>,
    );

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("HTTP 503");
    expect(alert).toHaveTextContent("Database check timed out");
  });

  it("displays clear network error on diagnostics and concise service notice on patient dashboard when API unreachable", async () => {
    setupFetchMock({
      healthResponse: new TypeError("Failed to fetch"),
    });

    render(
      <AppProviders>
        <MemoryRouter initialEntries={["/"]}>
          <AppRoutes />
        </MemoryRouter>
      </AppProviders>,
    );

    const patientAlert = await screen.findByRole("alert");
    expect(patientAlert).toHaveTextContent("Service Temporarily Unavailable");
    expect(patientAlert).not.toHaveTextContent("connected (sqlite)");

    await userEvent.click(screen.getByRole("link", { name: "Diagnostics" }));
    const diagAlert = await screen.findByRole("alert");
    expect(diagAlert).toHaveTextContent("Unable to reach API");
    expect(diagAlert).toHaveTextContent("/api/v1/health");
  });

  it("shows patient cases with unknown defaults, clears UI on logout, and blocks direct /clinician-review access", async () => {
    setupFetchMock({
      meResponse: jsonResponse({
        user: {
          id: "p-1",
          email: "patient@example.com",
          full_name: "Patient One",
          role: "patient",
          is_active: true,
          created_at: "2026-12-04T00:00:00Z",
        },
        csrf_token: "csrf-123",
        expires_at: "2026-12-05T00:00:00Z",
      }),
      cases: [
        {
          id: "case-1",
          patient_id: "p-1",
          patient_name: "Patient One",
          title: "Right Wrist Injury",
          affected_side: "unknown",
          injury_date: null,
          patient_reported_context: null,
          clinician_confirmed_diagnosis: null,
          treatment_immobilization: null,
          restrictions: null,
          diagnosis_confirmed_by_id: null,
          diagnosis_confirmed_at: null,
          assigned_clinician: null,
          scans: [],
          created_at: "2026-12-04T00:00:00Z",
          updated_at: "2026-12-04T00:00:00Z",
        },
      ],
    });
    const user = userEvent.setup();

    render(
      <AppProviders>
        <MemoryRouter initialEntries={["/clinician-review"]}>
          <AppRoutes />
        </MemoryRouter>
      </AppProviders>,
    );

    // Patient visiting /clinician-review directly still hits role authorization guard
    await waitFor(() => {
      expect(screen.getByText("Clinician Authorization Required")).toBeInTheDocument();
    });

    await user.click(screen.getByRole("link", { name: "X-rays & Prescriptions" }));
    await waitFor(() => {
      expect(screen.getByText("Right Wrist Injury")).toBeInTheDocument();
    });
    expect(screen.getByText("Not recorded")).toBeInTheDocument();
    expect(screen.getByText("Patient-first self-managed case")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => {
      expect(screen.queryByText("Right Wrist Injury")).not.toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "Register Patient" })).toBeInTheDocument();
  });

  it("allows assigned clinician to view assigned case in Clinician Review", async () => {
    setupFetchMock({
      meResponse: jsonResponse({
        user: {
          id: "c-1",
          email: "dr@example.com",
          full_name: "Dr. Clinician",
          role: "clinician",
          is_active: true,
          created_at: "2026-12-04T00:00:00Z",
        },
        csrf_token: "csrf-456",
        expires_at: "2026-12-05T00:00:00Z",
      }),
      cases: [
        {
          id: "case-99",
          patient_id: "p-1",
          patient_name: "Patient One",
          title: "Assigned Wrist Follow-up",
          affected_side: "left",
          injury_date: null,
          patient_reported_context: null,
          clinician_confirmed_diagnosis: null,
          treatment_immobilization: null,
          restrictions: null,
          diagnosis_confirmed_by_id: null,
          diagnosis_confirmed_at: null,
          assigned_clinician: { id: "c-1", full_name: "Dr. Clinician" },
          scans: [],
          created_at: "2026-12-04T00:00:00Z",
          updated_at: "2026-12-04T00:00:00Z",
        },
      ],
    });

    render(
      <AppProviders>
        <MemoryRouter initialEntries={["/clinician-review"]}>
          <AppRoutes />
        </MemoryRouter>
      </AppProviders>,
    );

    await waitFor(() => {
      expect(screen.getByText("Assigned Wrist Follow-up")).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "Save Clinician Confirmation" })).toBeInTheDocument();
  });

  it("renders experimental X-ray results, unavailable localization, and clinician annotations on /scans/:scanId", async () => {
    setupFetchMock({
      meResponse: jsonResponse({
        user: {
          id: "c-1",
          email: "dr@example.com",
          full_name: "Dr. Clinician",
          role: "clinician",
          is_active: true,
          created_at: "2026-12-04T00:00:00Z",
        },
        csrf_token: "csrf-789",
        expires_at: "2026-12-05T00:00:00Z",
      }),
      cases: [
        {
          id: "case-99",
          patient_id: "p-1",
          patient_name: "Patient One",
          title: "Assigned Wrist Follow-up",
          affected_side: "left",
          injury_date: null,
          patient_reported_context: null,
          clinician_confirmed_diagnosis: null,
          treatment_immobilization: null,
          restrictions: null,
          diagnosis_confirmed_by_id: null,
          diagnosis_confirmed_at: null,
          assigned_clinician: { id: "c-1", full_name: "Dr. Clinician" },
          scans: [
            {
              id: "scan-55",
              case_id: "case-99",
              original_filename: "wrist.png",
              mime_type: "image/png",
              file_size_bytes: 2048,
              width_px: 256,
              height_px: 256,
              captured_date: null,
              notes: null,
              analysis_status: "completed",
              created_at: "2026-12-04T00:00:00Z",
              derivative_url: "/api/v1/scans/scan-55/file?variant=derivative",
              original_url: "/api/v1/scans/scan-55/file?variant=original",
            },
          ],
          created_at: "2026-12-04T00:00:00Z",
          updated_at: "2026-12-04T00:00:00Z",
        },
      ],
      analyses: [
        {
          id: "an-1",
          scan_id: "scan-55",
          case_id: "case-99",
          status: "completed",
          task_name: "exploratory_multi_bone_fracture_category_classification",
          model_id: "orthofrac_resnet18",
          model_version: "0.1.0",
          preprocessing_version: "xray_rgb_pad_resize_224_v1",
          localization_status: "unavailable",
          predicted_label: "uncertain",
          class_scores: {
            distal_fracture: 0.42,
            non_fracture: 0.38,
            post_fracture: 0.12,
            proximal_fracture: 0.08,
          },
          max_score: 0.42,
          normalized_entropy: 0.87,
          is_uncertain: true,
          uncertainty_reason: "max calibrated score below threshold",
          limitations: ["Subject-independent evaluation cannot be established."],
          error_message: null,
          review_status: "pending_clinician_review",
          reviewed_by_id: null,
          reviewed_at: null,
          clinician_override_label: null,
          clinician_review_notes: null,
          created_at: "2026-12-04T00:00:00Z",
          started_at: "2026-12-04T00:00:01Z",
          completed_at: "2026-12-04T00:00:02Z",
        },
      ],
      annotations: [
        {
          id: "ann-1",
          scan_id: "scan-55",
          case_id: "case-99",
          reviewer_id: "c-1",
          reviewer_name: "Dr. Clinician",
          reviewer_role: "clinician",
          annotation_source: "clinician_entered",
          coordinate_convention: "top_left_pixel_xy",
          image_width_px: 256,
          image_height_px: 256,
          anatomical_region: "distal_radius",
          view_projection: "pa",
          anatomical_side: "left",
          fracture_status: "fracture_present",
          region_label: "distal_radius_line",
          bbox_x_min: 40,
          bbox_y_min: 50,
          bbox_x_max: 140,
          bbox_y_max: 160,
          notes: "Clinician ROI",
          created_at: "2026-12-04T00:00:03Z",
        },
      ],
    });

    render(
      <AppProviders>
        <MemoryRouter initialEntries={["/scans/scan-55"]}>
          <AppRoutes />
        </MemoryRouter>
      </AppProviders>,
    );

    await waitFor(() => {
      expect(screen.getByText(/X-Ray Results & Educational Notes/)).toBeInTheDocument();
    });
    expect(screen.getByText("AI Localization: unavailable")).toBeInTheDocument();
    expect(await screen.findByText("uncertain (abstained)")).toBeInTheDocument();
    expect(await screen.findByText("Clinician-Entered (Dr. Clinician)")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Save Clinician Analysis Review" }),
    ).toBeInTheDocument();
  });

  it("renders Today's Exercises honest paused, awaiting-approval, and active plan states", async () => {
    setupFetchMock({
      meResponse: jsonResponse({
        user: {
          id: "p-1",
          email: "patient@example.com",
          full_name: "Test Patient",
          role: "patient",
          is_active: true,
          created_at: "2026-12-04T00:00:00Z",
        },
        csrf_token: "csrf-patient",
        expires_at: "2026-12-05T00:00:00Z",
      }),
      todayExercises: [
        {
          case_id: "case-paused",
          case_title: "Paused Wrist Case",
          affected_side: "left",
          as_of_date: "2026-12-04",
          availability: "paused",
          message: "Clinician paused the plan due to swelling.",
          plan: {
            id: "plan-1",
            case_id: "case-paused",
            version_number: 1,
            status: "paused",
            created_by_id: "c-1",
            clinician_id: "c-1",
            clinician_name: "Dr. Clinician",
            approved_by_id: "c-1",
            approved_at: "2026-12-03T10:00:00Z",
            activated_at: "2026-12-03T10:05:00Z",
            effective_start_date: "2026-12-03",
            effective_end_date: "2026-12-17",
            review_date: "2026-12-10",
            permitted_rom_min_deg: -20,
            permitted_rom_max_deg: 25,
            restrictions: "Active-assisted only",
            stop_instructions: "Stop if pain increases.",
            clinical_notes: null,
            status_reason: "Increased wrist swelling",
            supersedes_plan_id: null,
            exercises: [],
            created_at: "2026-12-03T10:00:00Z",
            updated_at: "2026-12-04T08:00:00Z",
          },
          exercises: [],
        },
        {
          case_id: "case-active",
          case_title: "Active Wrist Case",
          affected_side: "right",
          as_of_date: "2026-12-04",
          availability: "active",
          message: "Active clinician-approved plan (version 2) is in effect.",
          plan: {
            id: "plan-2",
            case_id: "case-active",
            version_number: 2,
            status: "active",
            created_by_id: "c-1",
            clinician_id: "c-1",
            clinician_name: "Dr. Clinician",
            approved_by_id: "c-1",
            approved_at: "2026-12-04T09:00:00Z",
            activated_at: "2026-12-04T09:00:00Z",
            effective_start_date: "2026-12-04",
            effective_end_date: "2026-12-18",
            review_date: "2026-12-11",
            permitted_rom_min_deg: -30,
            permitted_rom_max_deg: 35,
            restrictions: "Gentle sagittal flexion/extension only.",
            stop_instructions: "Stop if numbness occurs.",
            clinical_notes: null,
            status_reason: null,
            supersedes_plan_id: null,
            exercises: [],
            created_at: "2026-12-04T09:00:00Z",
            updated_at: "2026-12-04T09:00:00Z",
          },
          exercises: [
            {
              id: "pe-1",
              exercise_id: "ex-flex",
              exercise_slug: "wrist_flexion_extension",
              exercise_name: "Active Wrist Flexion & Extension",
              tracking_support_status: "supported",
              instructions: "Move slowly within clinician-approved ROM.",
              camera_positioning: "Side-on sagittal view showing forearm and hand.",
              sort_order: 0,
              sets: 3,
              reps_per_set: 10,
              hold_seconds: 2,
              frequency_per_day: 2,
              target_rom_deg: 30,
              clinician_notes: "Comfort range only",
            },
          ],
        },
      ],
    });

    render(
      <AppProviders>
        <MemoryRouter initialEntries={["/exercises"]}>
          <AppRoutes />
        </MemoryRouter>
      </AppProviders>,
    );

    expect(await screen.findByText("Paused Wrist Case")).toBeInTheDocument();
    expect(await screen.findByText("Paused")).toBeInTheDocument();
    expect(screen.queryByText(/Stop if numbness occurs\./)).not.toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Wrist case"), "case-active");
    expect(screen.queryByText("Paused")).not.toBeInTheDocument();
    expect(await screen.findByText(/Stop if numbness occurs\./)).toBeInTheDocument();
    expect(await screen.findByText(/3 set\(s\) × 10 reps/)).toBeInTheDocument();
    expect(screen.getByText(/Wrist Exercise Catalog/)).toBeInTheDocument();
  });

  it("renders clinician plan editor and version controls for assigned cases", async () => {
    setupFetchMock({
      meResponse: jsonResponse({
        user: {
          id: "c-1",
          email: "clinician@example.com",
          full_name: "Dr. Clinician",
          role: "clinician",
          is_active: true,
          created_at: "2026-12-04T00:00:00Z",
        },
        csrf_token: "csrf-clin",
        expires_at: "2026-12-05T00:00:00Z",
      }),
      cases: [
        {
          id: "case-10",
          patient_id: "p-1",
          patient_name: "Test Patient",
          title: "Distal Radius Test Case",
          affected_side: "left",
          injury_date: null,
          patient_reported_context: null,
          clinician_confirmed_diagnosis: "Distal radius fracture",
          treatment_immobilization: "Volar splint",
          restrictions: "No load",
          diagnosis_confirmed_by_id: "c-1",
          diagnosis_confirmed_at: "2026-12-04T00:00:00Z",
          assigned_clinician: {
            id: "c-1",
            full_name: "Dr. Clinician",
            email: "clinician@example.com",
          },
          scans: [],
          created_at: "2026-12-04T00:00:00Z",
          updated_at: "2026-12-04T00:00:00Z",
        },
      ],
      plans: [],
    });

    render(
      <AppProviders>
        <MemoryRouter initialEntries={["/clinician-review"]}>
          <AppRoutes />
        </MemoryRouter>
      </AppProviders>,
    );

    expect(await screen.findByText("Create New Versioned Exercise Plan Draft")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Create Plan Draft" })).toBeInTheDocument();
  });

  it("opens WristTrackerPanel with ?debug=1 telemetry and preserves anatomical side on preview mirror toggle", async () => {
    setupFetchMock({
      meResponse: jsonResponse({
        user: {
          id: "p-1",
          email: "patient@example.com",
          full_name: "Test Patient",
          role: "patient",
          is_active: true,
          created_at: "2026-12-04T00:00:00Z",
        },
        csrf_token: "csrf-patient",
        expires_at: "2026-12-05T00:00:00Z",
      }),
      todayExercises: [
        {
          case_id: "case-active",
          case_title: "Active Right Wrist Case",
          affected_side: "right",
          as_of_date: "2026-12-04",
          availability: "active",
          message: "Active clinician-approved plan (version 1) is in effect.",
          plan: {
            id: "plan-1",
            case_id: "case-active",
            version_number: 1,
            status: "active",
            created_by_id: "c-1",
            clinician_id: "c-1",
            clinician_name: "Dr. Clinician",
            approved_by_id: "c-1",
            approved_at: "2026-12-04T09:00:00Z",
            activated_at: "2026-12-04T09:00:00Z",
            effective_start_date: "2026-12-04",
            effective_end_date: "2026-12-18",
            review_date: "2026-12-11",
            permitted_rom_min_deg: -25,
            permitted_rom_max_deg: 30,
            restrictions: "Gentle active motion only.",
            stop_instructions: "Stop if pain spikes.",
            clinical_notes: null,
            status_reason: null,
            supersedes_plan_id: null,
            exercises: [],
            created_at: "2026-12-04T09:00:00Z",
            updated_at: "2026-12-04T09:00:00Z",
          },
          exercises: [
            {
              id: "pe-1",
              exercise_id: "ex-flex",
              exercise_slug: "wrist_flexion_extension",
              exercise_name: "Active Wrist Flexion & Extension",
              tracking_support_status: "supported",
              instructions: "Move slowly within clinician-approved ROM.",
              camera_positioning: "Side-on sagittal view.",
              sort_order: 0,
              sets: 2,
              reps_per_set: 5,
              hold_seconds: 1,
              frequency_per_day: 2,
              target_rom_deg: 25,
              clinician_notes: null,
            },
          ],
        },
      ],
    });
    const user = userEvent.setup();

    render(
      <AppProviders>
        <MemoryRouter initialEntries={["/exercises?debug=1"]}>
          <AppRoutes />
        </MemoryRouter>
      </AppProviders>,
    );

    const startBtn = await screen.findByRole("button", { name: "Start Webcam Session" });
    await user.click(startBtn);

    expect(
      await screen.findByText(
        /Side-On Wrist Flexion \/ Extension Tracker — Active Right Wrist Case/,
      ),
    ).toBeInTheDocument();
    expect(screen.getByTestId("tracker-debug-panel")).toBeInTheDocument();
    expect(screen.getByText(/raw_angle:/)).toBeInTheDocument();
    expect(screen.getByText(/smoothed_angle:/)).toBeInTheDocument();
    expect(screen.getByText(/^fps:/)).toBeInTheDocument();
    expect(screen.getByText(/camera_fps:/)).toBeInTheDocument();
    expect(screen.getByText(/processing_fps:/)).toBeInTheDocument();
    expect(screen.getByTestId("framing-guidance-panel")).toBeInTheDocument();
    expect(screen.getByText(/10 total reps/)).toBeInTheDocument();

    const sideSelect = screen.getByLabelText("Anatomical Side (Required)") as HTMLSelectElement;
    expect(sideSelect.value).toBe("right");
    const viewport = screen.getByTestId("tracker-viewport");
    expect(viewport.className).toContain("-scale-x-100");

    await user.click(screen.getByLabelText(/Mirror Preview/));
    expect(viewport.className).not.toContain("-scale-x-100");
    expect(sideSelect.value).toBe("right");

    // Attempting webcam start in jsdom without mediaDevices surfaces honest error
    await user.click(screen.getByRole("button", { name: "Start Webcam" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /Browser camera access .* is unavailable/,
    );
  });

  it("renders Progress Dashboard insufficient baseline state vs established baseline, change, and clinician flags", async () => {
    const sampleCase = {
      id: "case-77",
      patient_id: "p-1",
      patient_name: "Test Patient",
      title: "Right Wrist Recovery",
      affected_side: "right",
      injury_date: null,
      patient_reported_context: null,
      clinician_confirmed_diagnosis: "Distal radius fracture",
      treatment_immobilization: "Volar splint",
      restrictions: "Active flexion/extension only.",
      diagnosis_confirmed_by_id: "c-1",
      diagnosis_confirmed_at: "2026-12-01T00:00:00Z",
      assigned_clinician: { id: "c-1", full_name: "Dr. Clinician" },
      scans: [],
      created_at: "2026-12-01T00:00:00Z",
      updated_at: "2026-12-01T00:00:00Z",
    };

    const sessionBase = {
      case_id: "case-77",
      patient_id: "p-1",
      plan_id: "plan-1",
      plan_version_number: 1,
      plan_exercise_id: "pe-1",
      exercise_id: "ex-flex",
      exercise_slug: "wrist_flexion_extension",
      exercise_name: "Active Wrist Flexion & Extension",
      affected_side: "right",
      capture_protocol: "side_on_sagittal_v1",
      preprocessing_version: "wrist_sagittal_iso_v1",
      input_source: "live_webcam",
      status: "completed",
      completed_at: "2026-12-04T09:00:00Z",
      duration_seconds: 30,
      frame_count: 60,
      valid_frame_count: 58,
      dropped_frame_count: 2,
      tracking_completeness_ratio: 0.9667,
      tracking_quality_score: 0.92,
      is_valid_comparable: true,
      comparability_note: "Compatible live webcam session.",
      calibration_neutral_deg: 2.0,
      calibration_std_deg: 1.0,
      completed_reps: 10,
      prescribed_reps: 10,
      adherence_ratio: 1.0,
      measured_rom_min_deg: -25,
      measured_rom_max_deg: 35,
      measured_rom_span_deg: 60,
      patient_pain_score: 2,
      patient_pain_notes: null,
      stopped_early: false,
      stop_reason: null,
      analysis_status: "completed",
      analysis_feature_version: "wrist_features_v1",
      movement_model_status: "unavailable",
      analyzed_at: "2026-12-04T09:00:01Z",
      rep_events: [],
      flags: [],
      created_at: "2026-12-04T09:00:00Z",
      updated_at: "2026-12-04T09:00:01Z",
    };

    setupFetchMock({
      meResponse: jsonResponse({
        user: {
          id: "p-1",
          email: "patient@example.com",
          full_name: "Test Patient",
          role: "patient",
          is_active: true,
          created_at: "2026-12-04T00:00:00Z",
        },
        csrf_token: "csrf-p",
        expires_at: "2026-12-05T00:00:00Z",
      }),
      cases: [sampleCase],
      sessions: [
        { ...sessionBase, id: "s1", started_at: "2026-12-01T09:00:00Z" },
        { ...sessionBase, id: "s2", started_at: "2026-12-02T09:00:00Z" },
        { ...sessionBase, id: "s3", started_at: "2026-12-03T09:00:00Z" },
        {
          ...sessionBase,
          id: "s4",
          started_at: "2026-12-04T09:00:00Z",
          completed_reps: 6,
          compliant_reps: 3,
          out_of_range_reps: 2,
          unverified_reps: 1,
          prescribed_reps: 10,
          adherence_ratio: 0.3,
          measured_rom_span_deg: 72,
          patient_pain_score: 7,
        },
      ],
      trend: {
        case_id: "case-77",
        case_title: "Right Wrist Recovery",
        exercise_id: "ex-flex",
        exercise_name: "Active Wrist Flexion & Extension",
        affected_side: "right",
        capture_protocol: "side_on_sagittal_v1",
        total_completed_sessions: 4,
        comparable_session_count: 4,
        excluded_session_count: 0,
        baseline_required_sessions: 3,
        baseline_status: "established",
        baseline: {
          session_ids: ["s1", "s2", "s3"],
          session_count: 3,
          mean_rom_span_deg: 60.0,
          mean_rom_min_deg: -25.0,
          mean_rom_max_deg: 35.0,
          mean_pain_score: 2.0,
          mean_adherence_ratio: 1.0,
        },
        latest_change: {
          latest_session_id: "s4",
          rom_span_change_deg: 12.0,
          pain_score_change: 5.0,
          adherence_ratio_change: 0.0,
          rom_uncertainty_deg: 5.0,
          descriptive_rom_change: "measured_rom_increase",
          change_rule_explanation:
            "Descriptive ROM change compares latest valid session to 3-session baseline.",
        },
        comparable_sessions: [
          { ...sessionBase, id: "s1", started_at: "2026-12-01T09:00:00Z" },
          { ...sessionBase, id: "s2", started_at: "2026-12-02T09:00:00Z" },
          { ...sessionBase, id: "s3", started_at: "2026-12-03T09:00:00Z" },
          {
            ...sessionBase,
            id: "s4",
            started_at: "2026-12-04T09:00:00Z",
            measured_rom_span_deg: 72,
            patient_pain_score: 7,
          },
        ],
        excluded_sessions: [],
        open_flags_count: 1,
        clinical_notice:
          "Measured ROM, adherence, and pain track functional rehabilitation only. Never indicates bone union.",
        outcome_forecasting_status: "unavailable",
      },
      flags: [
        {
          id: "flag-1",
          case_id: "case-77",
          session_id: "s4",
          flag_code: "high_pain_reported",
          severity: "attention",
          title: "Patient reported pain 7/10",
          evidence_summary: "Session pain score 7/10 met policy threshold 6/10.",
          policy_rule: "plan_v1.flag_pain_threshold >= 6",
          status: "open",
          reviewed_by_id: null,
          reviewed_at: null,
          clinician_notes: null,
          created_at: "2026-12-04T09:00:01Z",
        },
      ],
    });

    render(
      <AppProviders>
        <MemoryRouter initialEntries={["/progress"]}>
          <AppRoutes />
        </MemoryRouter>
      </AppProviders>,
    );

    expect(await screen.findByText("established")).toBeInTheDocument();
    expect(await screen.findByText(/60° ROM span/)).toBeInTheDocument();
    expect(await screen.findByText(/\+12° ROM \(±5° uncertainty\)/)).toBeInTheDocument();
    expect(await screen.findByText("Patient reported pain 7/10")).toBeInTheDocument();
    expect(screen.getByText(/plan_v1\.flag_pain_threshold >= 6/)).toBeInTheDocument();
    expect(screen.getByText("6 detected")).toBeInTheDocument();
    expect(screen.getByText("2 out of range")).toBeInTheDocument();
    expect(screen.getByText("1 unverified")).toBeInTheDocument();
    expect(screen.getByTestId("progress-trend-chart")).toBeInTheDocument();
    expect(screen.getByTestId("four-layer-session-evidence")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show presentation demo" }));
    expect(screen.getByText("Completed & Recorded Sessions (3) · Demo data")).toBeInTheDocument();
    expect(screen.getByText("Demo: repetition target not completed")).toBeInTheDocument();
    expect(screen.queryByTestId("four-layer-session-evidence")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Run ONNX Model Inference" }),
    ).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Data Table" }));
    expect(screen.getByText("34°")).toBeInTheDocument();
    expect(screen.getByText("48°")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show my recorded data" }));
    expect(screen.getByText("Patient reported pain 7/10")).toBeInTheDocument();
    expect(screen.queryByText("Demo: repetition target not completed")).not.toBeInTheDocument();
  });

  it("renders /models comparison metrics accurately and displays unavailable instead of 0 for missing metrics", async () => {
    setupFetchMock({
      meResponse: jsonResponse({
        user: {
          id: "c-1",
          email: "clinician@example.com",
          full_name: "Dr. Clinician",
          role: "clinician",
          is_active: true,
          created_at: "2026-12-04T00:00:00Z",
        },
        csrf_token: "csrf-c",
        expires_at: "2026-12-05T00:00:00Z",
      }),
      modelsComparison: {
        movement_pipeline_status: "evaluated",
        movement_serving_status: "available",
        movement_serving_reason: null,
        blocked_reason: null,
        pipeline_version: "movement_research_v1",
        preprocessing_version: "hand21_sideon_v1",
        evaluation_protocol: "grouped_kfold",
        seed: 42,
        dataset_summary: { unique_subjects: 6, window_count: 24 },
        tasks: {
          exercise_recognition: {
            task_name: "exercise_recognition",
            status: "evaluated",
            reason: null,
            classes: ["wrist_flexion_extension", "wrist_radial_ulnar_deviation"],
            num_folds: 3,
            models: [
              {
                model_name: "stgcn",
                task_name: "exercise_recognition",
                sample_count: 24,
                subject_count: 6,
                accuracy: 0.9167,
                balanced_accuracy: 0.9167,
                macro_f1: 0.915,
                weighted_f1: 0.915,
                ece: 0.042,
                macro_f1_ci95: [0.82, 1.0],
                macro_ovr_auc: null,
                confusion_matrix: [
                  [11, 1],
                  [1, 11],
                ],
                per_class: {},
                onnx_parity_max_abs_diff: 1.2e-5,
                onnx_parity_passed: true,
                observed_mean_latency_ms: 1.42,
                observed_prediction_count: 3,
                limitations: ["Evaluated on synthetic test cohort."],
              },
            ],
          },
        },
        xray_baseline: {
          status: "evaluated",
          model_id: "orthofrac_resnet18",
          task_name: "exploratory_4class_orthofrac_xr",
          localization_status: "unavailable",
          preprocessing_version: "xray_rgb_pad_resize_224_v1",
          subject_independent: false,
          test_accuracy: 0.6667,
          test_macro_f1: 0.6489,
          test_ece: 0.0921,
          sample_counts: { train: 1043, val: 225, test: 225 },
          limitations: ["Exploratory multi-bone classification only."],
        },
        outcome_forecasting: {
          status: "unavailable",
          reason: "Longitudinal clinical follow-up labels unavailable.",
        },
        separation_notice:
          "Rule-based movement, model predictions, clinician judgments, and forecasts remain separate.",
      },
    });

    render(
      <AppProviders>
        <MemoryRouter initialEntries={["/models"]}>
          <AppRoutes />
        </MemoryRouter>
      </AppProviders>,
    );

    expect(await screen.findByText(/Research Overview & Model Comparison/)).toBeInTheDocument();
    expect(await screen.findByTestId("model-chart-exercise_recognition")).toBeInTheDocument();
    expect(await screen.findByText("stgcn")).toBeInTheDocument();
    expect(screen.getByText(/1\.42 ms \(n=3\)/)).toBeInTheDocument();
    expect(screen.getByText(/AUC: unavailable/)).toBeInTheDocument();
    expect(screen.getByText(/orthofrac_resnet18/)).toBeInTheDocument();
  });

  it("handles prolonged setup, preserves dropout evidence, pauses at buffer limit, and supports incomplete save or restart", async () => {
    const buildSideOnFrame = (angleDeg: number | null) => {
      if (angleDeg === null) {
        return {
          poseResult: { landmarks: [] },
          handResult: { landmarks: [] },
        };
      }
      const rad = (angleDeg * Math.PI) / 180;
      const elbow = { x: 0.25, y: 0.5, visibility: 0.99 };
      const wrist = { x: 0.49, y: 0.5, visibility: 0.99 };
      const mcp = { x: wrist.x + 0.14 * Math.cos(rad), y: wrist.y + 0.14 * Math.sin(rad) };
      const pose: LandmarkPoint[] = Array.from({ length: 33 }, () => ({
        x: 0,
        y: 0,
        visibility: 0,
      }));
      pose[POSE_INDICES.RIGHT_ELBOW] = elbow;
      pose[POSE_INDICES.RIGHT_WRIST] = wrist;
      const hand: LandmarkPoint[] = Array.from({ length: 21 }, () => ({ x: 0, y: 0 }));
      hand[HAND_INDICES.WRIST] = wrist;
      hand[HAND_INDICES.INDEX_MCP] = { x: mcp.x, y: mcp.y - 0.01 };
      hand[HAND_INDICES.MIDDLE_MCP] = mcp;
      hand[HAND_INDICES.RING_MCP] = { x: mcp.x, y: mcp.y + 0.01 };
      hand[HAND_INDICES.PINKY_MCP] = { x: mcp.x, y: mcp.y + 0.02 };
      return {
        poseResult: { landmarks: [pose] },
        handResult: { landmarks: [hand] },
      };
    };

    const syntheticFrames = [
      // 8 bad setup frames (elbow/hand missing) — must NOT enter sequence buffer
      ...Array.from({ length: 8 }, () => buildSideOnFrame(null)),
      // 24 calibration frames — still in setup_calibrating (buffer must remain 0)
      ...Array.from({ length: 24 }, () => buildSideOnFrame(0)),
      // Frame #25 completes calibration -> ready_neutral (active recording begins here at t=0)
      buildSideOnFrame(0),
      // 1 clean flexion-extension cycle (~18 frames)
      ...Array.from({ length: 4 }, () => buildSideOnFrame(22)),
      ...Array.from({ length: 5 }, () => buildSideOnFrame(0)),
      ...Array.from({ length: 4 }, () => buildSideOnFrame(-22)),
      ...Array.from({ length: 5 }, () => buildSideOnFrame(0)),
      // 5 dropout frames during active recording — MUST be preserved with valid_mask=false
      ...Array.from({ length: 5 }, () => buildSideOnFrame(null)),
      // Trailing frames until maxSequenceFrames=30 reached
      ...Array.from({ length: 10 }, () => buildSideOnFrame(0)),
    ];

    let frameCursor = 0;
    const trackStopSpy = vi.fn();
    const getUserMediaMock = vi.fn(async () => ({
      getTracks: () => [{ stop: trackStopSpy }],
    }));
    const originalMediaDevices = navigator.mediaDevices;
    Object.defineProperty(navigator, "mediaDevices", {
      value: { getUserMedia: getUserMediaMock },
      configurable: true,
    });
    const playSpy = vi
      .spyOn(HTMLMediaElement.prototype, "play")
      .mockResolvedValue(undefined as unknown as void);
    const loadSpy = vi
      .spyOn(HTMLMediaElement.prototype, "load")
      .mockImplementation(() => undefined);
    const pauseSpy = vi
      .spyOn(HTMLMediaElement.prototype, "pause")
      .mockImplementation(() => undefined);

    const pendingRafs: Array<{ id: number; cb: FrameRequestCallback }> = [];
    let rafSeq = 0;
    const rafSpy = vi.spyOn(window, "requestAnimationFrame").mockImplementation((cb) => {
      rafSeq += 1;
      pendingRafs.push({ id: rafSeq, cb });
      return rafSeq;
    });
    const cancelRafSpy = vi.spyOn(window, "cancelAnimationFrame").mockImplementation((id) => {
      const idx = pendingRafs.findIndex((item) => item.id === id);
      if (idx >= 0) {
        pendingRafs.splice(idx, 1);
      }
    });

    let fakeNow = 1000;
    const perfSpy = vi.spyOn(performance, "now").mockImplementation(() => fakeNow);

    const landmarkerSpy = vi.spyOn(mediapipeLoader, "createWristLandmarkers").mockResolvedValue({
      delegate: "CPU",
      handLandmarker: {
        detectForVideo: () =>
          syntheticFrames[Math.min(frameCursor, syntheticFrames.length - 1)].handResult as never,
      } as never,
      poseLandmarker: {
        detectForVideo: () =>
          syntheticFrames[Math.min(frameCursor, syntheticFrames.length - 1)].poseResult as never,
      } as never,
      close: vi.fn(),
    });

    const captured: {
      sequenceBody: {
        timestamps_ms: number[];
        valid_mask: boolean[];
      } | null;
      completeBody: {
        completed_reps: number;
        stopped_early: boolean;
        stop_reason: string | null;
        rep_events: unknown[];
      } | null;
    } = {
      sequenceBody: null,
      completeBody: null,
    };

    const sessionStub = {
      id: "sess-incomplete-1",
      case_id: "case-1",
      patient_id: "p-1",
      plan_id: "plan-1",
      plan_version_number: 1,
      plan_exercise_id: "pe-1",
      exercise_id: "ex-flex",
      exercise_slug: "wrist_flexion_extension",
      exercise_name: "Active Wrist Flexion & Extension",
      affected_side: "right",
      capture_protocol: "side_on_sagittal_v1",
      preprocessing_version: "wrist_sagittal_iso_v1",
      input_source: "live_webcam",
      status: "completed",
      started_at: "2026-12-06T00:00:00Z",
      completed_at: "2026-12-06T00:00:10Z",
      duration_seconds: 10,
      frame_count: 30,
      valid_frame_count: 25,
      dropped_frame_count: 5,
      tracking_completeness_ratio: 0.8333,
      tracking_quality_score: 0.9,
      is_valid_comparable: true,
      comparability_note: "Compatible live webcam session.",
      calibration_neutral_deg: 0,
      calibration_std_deg: 0,
      completed_reps: 1,
      prescribed_reps: 10,
      adherence_ratio: 0.1,
      measured_rom_min_deg: -22,
      measured_rom_max_deg: 22,
      measured_rom_span_deg: 44,
      patient_pain_score: 0,
      patient_pain_notes: null,
      stopped_early: true,
      stop_reason: "Recording buffer limit (30 frames) reached; saved incomplete session",
      analysis_status: "completed",
      analysis_feature_version: "wrist_features_v1",
      movement_model_status: "unavailable",
      analyzed_at: "2026-12-06T00:00:10Z",
      rep_events: [],
      flags: [],
      created_at: "2026-12-06T00:00:00Z",
      updated_at: "2026-12-06T00:00:10Z",
    };

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v1/sessions") && method === "POST") {
        return jsonResponse(sessionStub, 201, "Created");
      }
      if (url.endsWith("/sequence") && method === "POST") {
        captured.sequenceBody = JSON.parse(String(init?.body)) as {
          timestamps_ms: number[];
          valid_mask: boolean[];
        };
        return jsonResponse(sessionStub);
      }
      if (url.endsWith("/complete") && method === "POST") {
        captured.completeBody = JSON.parse(String(init?.body)) as {
          completed_reps: number;
          stopped_early: boolean;
          stop_reason: string | null;
          rep_events: unknown[];
        };
        return jsonResponse(sessionStub);
      }
      if (url.endsWith("/analyze") && method === "POST") {
        return jsonResponse(sessionStub);
      }
      return jsonResponse({ detail: "Unexpected" }, 404, "Not Found");
    });

    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      const user = userEvent.setup();
      const { container } = render(
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={["/exercises?debug=1"]}>
            <WristTrackerPanel
              caseId="case-1"
              planId="plan-1"
              planVersionNumber={1}
              planExerciseId="pe-1"
              exerciseId="ex-flex"
              caseTitle="Synthetic Test Case"
              initialAffectedSide="right"
              targetTotalReps={10}
              permittedRomMinDeg={-30}
              permittedRomMaxDeg={30}
              maxSequenceFrames={30}
            />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      await user.click(screen.getByRole("button", { name: "Start Webcam" }));
      await waitFor(() => expect(pendingRafs.length).toBeGreaterThan(0));

      const videoEl = container.querySelector("video") as HTMLVideoElement;
      Object.defineProperty(videoEl, "readyState", { value: 4, configurable: true });
      Object.defineProperty(videoEl, "videoWidth", { value: 640, configurable: true });
      Object.defineProperty(videoEl, "videoHeight", { value: 480, configurable: true });
      Object.defineProperty(videoEl, "paused", { value: false, configurable: true });
      Object.defineProperty(videoEl, "ended", { value: false, configurable: true });

      const stepOneFrame = async (idx: number) => {
        frameCursor = idx;
        fakeNow += 40;
        Object.defineProperty(videoEl, "currentTime", {
          value: (idx + 1) * 0.04,
          configurable: true,
        });
        const nextRaf = pendingRafs.shift();
        if (nextRaf) {
          await act(async () => {
            nextRaf.cb(fakeNow);
          });
        }
      };

      // Feed 32 prolonged-setup frames (8 invalid + 24 calibrating)
      for (let i = 0; i < 32; i += 1) {
        await stepOneFrame(i);
      }
      expect(screen.getByText("captured_frames: 0/30")).toBeInTheDocument();
      expect(screen.getByText("calibrating (24/25)")).toBeInTheDocument();

      // Advance remaining frames through calibration -> 1 rep -> 5 dropouts -> hit 30-frame limit
      for (let i = 32; i < syntheticFrames.length && pendingRafs.length > 0; i += 1) {
        await stepOneFrame(i);
      }

      // Assert buffer limit cleanly paused camera, stopped further recording, and preserved rep
      expect(await screen.findByTestId("buffer-limit-banner")).toBeInTheDocument();
      expect(trackStopSpy).toHaveBeenCalled();
      expect(screen.getByText("captured_frames: 30/30")).toBeInTheDocument();

      // Click Save as Incomplete Session and verify payload & dropout preservation
      await user.click(screen.getByRole("button", { name: "Save as Incomplete Session" }));
      await waitFor(() => expect(captured.completeBody).not.toBeNull());

      expect(captured.sequenceBody?.timestamps_ms).toHaveLength(30);
      expect(captured.sequenceBody?.timestamps_ms[0]).toBe(0);
      expect(captured.sequenceBody?.valid_mask.filter((v) => !v)).toHaveLength(5);
      expect(captured.completeBody?.stopped_early).toBe(true);
      expect(captured.completeBody?.completed_reps).toBe(1);
      expect(captured.completeBody?.rep_events).toHaveLength(1);
    } finally {
      Object.defineProperty(navigator, "mediaDevices", {
        value: originalMediaDevices,
        configurable: true,
      });
      playSpy.mockRestore();
      loadSpy.mockRestore();
      pauseSpy.mockRestore();
      rafSpy.mockRestore();
      cancelRafSpy.mockRestore();
      perfSpy.mockRestore();
      landmarkerSpy.mockRestore();
      fetchMock.mockRestore();
    }
  });

  it("enforces instruction priority without conflicting guidance during -74.7 deg ROM excursion and preserves incomplete paused data", async () => {
    const makeFrame = (angleDeg: number | null) => {
      if (angleDeg === null) {
        return { poseResult: { landmarks: [] }, handResult: { landmarks: [] } };
      }
      const rad = (angleDeg * Math.PI) / 180;
      const elbow = { x: 0.25, y: 0.5, visibility: 0.98 };
      const wrist = { x: 0.49, y: 0.5, visibility: 0.98 };
      const mcp = { x: 0.49 + 0.14 * Math.cos(rad), y: 0.5 + 0.14 * Math.sin(rad) };
      const pose: LandmarkPoint[] = Array.from({ length: 33 }, () => ({
        x: 0,
        y: 0,
        visibility: 0,
      }));
      pose[POSE_INDICES.RIGHT_ELBOW] = elbow;
      pose[POSE_INDICES.RIGHT_WRIST] = wrist;
      const hand: LandmarkPoint[] = Array.from({ length: 21 }, () => ({ x: 0, y: 0 }));
      hand[HAND_INDICES.WRIST] = wrist;
      hand[HAND_INDICES.INDEX_MCP] = { x: mcp.x, y: mcp.y - 0.01 };
      hand[HAND_INDICES.MIDDLE_MCP] = mcp;
      hand[HAND_INDICES.RING_MCP] = { x: mcp.x, y: mcp.y + 0.01 };
      hand[HAND_INDICES.PINKY_MCP] = { x: mcp.x, y: mcp.y + 0.02 };
      return { poseResult: { landmarks: [pose] }, handResult: { landmarks: [hand] } };
    };

    const frames = [
      // 25 calibration frames -> ready_neutral
      ...Array.from({ length: 25 }, () => makeFrame(0)),
      // Half 1 (+30 deg), then cross boundary out-of-range (-74.7 deg)
      ...Array.from({ length: 5 }, () => makeFrame(30)),
      ...Array.from({ length: 3 }, () => makeFrame(0)),
      ...Array.from({ length: 8 }, () => makeFrame(-74.7)),
    ];
    const finishCycleFrames = [
      ...Array.from({ length: 6 }, () => makeFrame(0)),
      ...Array.from({ length: 3 }, () => makeFrame(0)),
    ];
    const allFrames = [...frames, ...finishCycleFrames];

    let frameCursor = 0;
    const trackStopSpy = vi.fn();
    const originalMediaDevices = navigator.mediaDevices;
    Object.defineProperty(navigator, "mediaDevices", {
      value: {
        getUserMedia: vi.fn(async () => ({
          getTracks: () => [{ stop: trackStopSpy }],
        })),
      },
      configurable: true,
    });
    const playSpy = vi
      .spyOn(HTMLMediaElement.prototype, "play")
      .mockResolvedValue(undefined as unknown as void);
    const loadSpy = vi
      .spyOn(HTMLMediaElement.prototype, "load")
      .mockImplementation(() => undefined);
    const pauseSpy = vi
      .spyOn(HTMLMediaElement.prototype, "pause")
      .mockImplementation(() => undefined);

    const pendingRafs: Array<{ id: number; cb: FrameRequestCallback }> = [];
    let rafSeq = 0;
    const rafSpy = vi.spyOn(window, "requestAnimationFrame").mockImplementation((cb) => {
      rafSeq += 1;
      pendingRafs.push({ id: rafSeq, cb });
      return rafSeq;
    });
    const cancelRafSpy = vi.spyOn(window, "cancelAnimationFrame").mockImplementation((id) => {
      const idx = pendingRafs.findIndex((item) => item.id === id);
      if (idx >= 0) pendingRafs.splice(idx, 1);
    });

    let fakeNow = 5000;
    const perfSpy = vi.spyOn(performance, "now").mockImplementation(() => fakeNow);
    const landmarkerSpy = vi.spyOn(mediapipeLoader, "createWristLandmarkers").mockResolvedValue({
      delegate: "CPU",
      handLandmarker: {
        detectForVideo: () =>
          allFrames[Math.min(frameCursor, allFrames.length - 1)].handResult as never,
      } as never,
      poseLandmarker: {
        detectForVideo: () =>
          allFrames[Math.min(frameCursor, allFrames.length - 1)].poseResult as never,
      } as never,
      close: vi.fn(),
    });

    const capturedCompleteBox: { body: Record<string, unknown> | null } = { body: null };
    const sessionStub = {
      id: "sess-priority-1",
      case_id: "case-1",
      patient_id: "p-1",
      plan_id: "plan-1",
      plan_version_number: 3,
      plan_exercise_id: "pe-1",
      exercise_id: "ex-flex",
      exercise_slug: "wrist_flexion_extension",
      exercise_name: "Active Wrist Flexion & Extension",
      affected_side: "right",
      capture_protocol: "side_on_sagittal_v1",
      preprocessing_version: "wrist_sagittal_iso_v1",
      input_source: "live_webcam",
      status: "completed",
      started_at: "2026-12-06T00:00:00Z",
      completed_at: "2026-12-06T00:00:10Z",
      duration_seconds: 10,
      frame_count: allFrames.length - 25,
      valid_frame_count: allFrames.length - 25,
      dropped_frame_count: 0,
      tracking_completeness_ratio: 1,
      tracking_quality_score: 0.95,
      is_valid_comparable: true,
      comparability_note: null,
      calibration_neutral_deg: 0,
      calibration_std_deg: 0,
      completed_reps: 1,
      compliant_reps: 0,
      out_of_range_reps: 1,
      prescribed_reps: 10,
      adherence_ratio: 0,
      measured_rom_min_deg: -74.7,
      measured_rom_max_deg: 30,
      measured_rom_span_deg: 104.7,
      patient_pain_score: 0,
      patient_pain_notes: null,
      stopped_early: true,
      stop_reason: "Paused",
      analysis_status: "completed",
      analysis_feature_version: "wrist_features_v1",
      movement_model_status: "unavailable",
      analyzed_at: "2026-12-06T00:00:10Z",
      rep_events: [],
      flags: [],
      created_at: "2026-12-06T00:00:00Z",
      updated_at: "2026-12-06T00:00:10Z",
    };

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v1/sessions") && method === "POST") {
        return jsonResponse(sessionStub, 201, "Created");
      }
      if (url.endsWith("/complete") && method === "POST") {
        capturedCompleteBox.body = JSON.parse(String(init?.body)) as Record<string, unknown>;
        return jsonResponse(sessionStub);
      }
      return jsonResponse(sessionStub);
    });

    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      const user = userEvent.setup();
      const { container } = render(
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={["/exercises"]}>
            <WristTrackerPanel
              caseId="case-1"
              planId="plan-1"
              planVersionNumber={3}
              planExerciseId="pe-1"
              exerciseId="ex-flex"
              caseTitle="Priority Check Case"
              initialAffectedSide="right"
              targetTotalReps={10}
              permittedRomMinDeg={-45}
              permittedRomMaxDeg={45}
            />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      await user.click(screen.getByRole("button", { name: "Start Webcam" }));
      await waitFor(() => expect(pendingRafs.length).toBeGreaterThan(0));

      const videoEl = container.querySelector("video") as HTMLVideoElement;
      Object.defineProperty(videoEl, "readyState", { value: 4, configurable: true });
      Object.defineProperty(videoEl, "videoWidth", { value: 640, configurable: true });
      Object.defineProperty(videoEl, "videoHeight", { value: 480, configurable: true });
      Object.defineProperty(videoEl, "paused", { value: false, configurable: true });
      Object.defineProperty(videoEl, "ended", { value: false, configurable: true });

      const stepFrame = async (idx: number) => {
        frameCursor = idx;
        fakeNow += 40;
        Object.defineProperty(videoEl, "currentTime", {
          value: (idx + 1) * 0.04,
          configurable: true,
        });
        const nextRaf = pendingRafs.shift();
        if (nextRaf) {
          await act(async () => {
            nextRaf.cb(fakeNow);
          });
        }
      };

      for (let i = 0; i < frames.length; i += 1) {
        await stepFrame(i);
      }

      // While in -74.7 deg excursion, ONLY the out-of-range warning shows; no conflicting continuation cue!
      const banner = await screen.findByTestId("tracker-priority-instruction");
      expect(banner).toHaveTextContent(/Motion exceeded clinician-permitted ROM/);
      expect(container).not.toHaveTextContent(/perform slow controlled repetitions/i);

      // Finish returning to neutral so cycle 1 commits as flagged out-of-range
      for (let i = frames.length; i < allFrames.length; i += 1) {
        await stepFrame(i);
      }
      expect(screen.getByTestId("compliant-rep-count")).toHaveTextContent("0 / 10");
      expect(screen.getByTestId("total-detected-cycles")).toHaveTextContent(
        "Total detected cycles: 1",
      );
      expect(screen.getByTestId("total-detected-cycles")).toHaveTextContent("1 out of range");

      // Pause cleanly and save incomplete session -> preserves 1 detected rep with within_clinician_rom: false
      await user.click(screen.getByRole("button", { name: "Pause Tracking" }));
      expect(trackStopSpy).toHaveBeenCalled();
      expect(await screen.findByTestId("manual-pause-banner")).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Save as Incomplete Session" }));
      await waitFor(() => expect(capturedCompleteBox.body).not.toBeNull());
      expect(capturedCompleteBox.body?.stopped_early).toBe(true);
      expect(capturedCompleteBox.body?.completed_reps).toBe(1);
      const savedEvents = capturedCompleteBox.body?.rep_events as Array<{
        within_clinician_rom: boolean;
      }>;
      expect(savedEvents).toHaveLength(1);
      expect(savedEvents[0].within_clinician_rom).toBe(false);
    } finally {
      Object.defineProperty(navigator, "mediaDevices", {
        value: originalMediaDevices,
        configurable: true,
      });
      playSpy.mockRestore();
      loadSpy.mockRestore();
      pauseSpy.mockRestore();
      rafSpy.mockRestore();
      cancelRafSpy.mockRestore();
      perfSpy.mockRestore();
      landmarkerSpy.mockRestore();
      fetchMock.mockRestore();
    }
  });

  it("verifies synthetic save request/response flow and Progress UI persistence separately from physical runs", async () => {
    const persistedSessions: Array<Record<string, unknown>> = [];
    let latestSequence: Record<string, unknown> | null = null;

    const baseCase = {
      id: "synthetic-case-1",
      patient_id: "p-synth",
      patient_name: "Synthetic Fixture Patient",
      title: "Synthetic VerificationFixture Case",
      affected_side: "right",
      injury_date: null,
      patient_reported_context: "Labeled synthetic verification fixture.",
      clinician_confirmed_diagnosis: "Distal radius fracture",
      treatment_immobilization: "Removable splint",
      restrictions: "Active flexion/extension within bounds.",
      diagnosis_confirmed_by_id: "c-1",
      diagnosis_confirmed_at: "2026-12-06T00:00:00Z",
      assigned_clinician: { id: "c-1", full_name: "Dr. Clinician" },
      scans: [],
      created_at: "2026-12-06T00:00:00Z",
      updated_at: "2026-12-06T00:00:00Z",
    };

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.endsWith("/api/v1/health")) {
        return jsonResponse(HEALTH_OK);
      }
      if (url.endsWith("/api/v1/auth/me")) {
        return jsonResponse({
          user: {
            id: "p-synth",
            email: "synth@example.com",
            full_name: "Synthetic Fixture Patient",
            role: "patient",
            timezone: "Asia/Kolkata",
            is_active: true,
            created_at: "2026-12-06T00:00:00Z",
          },
          csrf_token: "csrf-synth",
          expires_at: "2026-12-07T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/cases")) {
        return jsonResponse([baseCase]);
      }
      if (url.endsWith("/api/v1/exercises")) {
        return jsonResponse([
          {
            id: "ex-flex",
            slug: "wrist_flexion_extension",
            name: "Active Wrist Flexion & Extension",
            anatomical_region: "wrist",
            description: "Controlled sagittal wrist flexion and extension.",
            instructions: "Slow flexion and extension.",
            camera_positioning: "Side-on profile",
            tracking_support_status: "supported",
            source: "Rehab protocol reference",
            clinical_review_status: "Clinician dosage required per case",
          },
        ]);
      }
      if (url.endsWith("/api/v1/today-exercises")) {
        return jsonResponse([
          {
            case_id: "synthetic-case-1",
            case_title: "Synthetic VerificationFixture Case",
            affected_side: "right",
            schedule_date: "2026-12-06",
            schedule_timezone: "Asia/Kolkata",
            availability: "active",
            reason: "Active plan in Asia/Kolkata schedule.",
            plan: {
              id: "plan-synth",
              case_id: "synthetic-case-1",
              version_number: 1,
              status: "active",
              created_by_id: "c-1",
              clinician_id: "c-1",
              clinician_name: "Dr. Clinician",
              approved_by_id: "c-1",
              approved_at: "2026-12-06T00:00:00Z",
              activated_at: "2026-12-06T00:00:00Z",
              effective_start_date: "2026-12-06",
              effective_end_date: "2026-12-20",
              review_date: "2026-12-13",
              schedule_timezone: "Asia/Kolkata",
              permitted_rom_min_deg: -35,
              permitted_rom_max_deg: 35,
              restrictions: "Gentle active flexion/extension",
              stop_instructions: "Stop if pain spikes",
              clinical_notes: null,
              status_reason: null,
              supersedes_plan_id: null,
              exercises: [],
              created_at: "2026-12-06T00:00:00Z",
              updated_at: "2026-12-06T00:00:00Z",
            },
            exercises: [
              {
                id: "pe-synth",
                exercise_id: "ex-flex",
                exercise_slug: "wrist_flexion_extension",
                exercise_name: "Active Wrist Flexion & Extension",
                tracking_support_status: "supported",
                instructions: "Slow flexion and extension.",
                camera_positioning: "Side-on profile",
                sort_order: 0,
                sets: 1,
                reps_per_set: 1,
                hold_seconds: 1,
                frequency_per_day: 1,
                target_rom_deg: 30,
                clinician_notes: null,
              },
            ],
          },
        ]);
      }
      if (url.endsWith("/api/v1/sessions") && method === "POST") {
        const record = {
          id: "sess-synth-1",
          case_id: "synthetic-case-1",
          patient_id: "p-synth",
          plan_id: "plan-synth",
          plan_version_number: 1,
          plan_exercise_id: "pe-synth",
          exercise_id: "ex-flex",
          exercise_slug: "wrist_flexion_extension",
          exercise_name: "Active Wrist Flexion & Extension",
          affected_side: "right",
          capture_protocol: "side_on_sagittal_v1",
          preprocessing_version: "wrist_sagittal_iso_v1",
          input_source: "live_webcam",
          status: "in_progress",
          started_at: "2026-12-06T12:00:00Z",
          completed_at: null,
          duration_seconds: null,
          frame_count: 0,
          valid_frame_count: 0,
          dropped_frame_count: 0,
          tracking_completeness_ratio: null,
          tracking_quality_score: null,
          is_valid_comparable: false,
          comparability_note: null,
          calibration_neutral_deg: null,
          calibration_std_deg: null,
          completed_reps: 0,
          prescribed_reps: 1,
          adherence_ratio: 0,
          measured_rom_min_deg: null,
          measured_rom_max_deg: null,
          measured_rom_span_deg: null,
          patient_pain_score: null,
          patient_pain_notes: null,
          stopped_early: false,
          stop_reason: null,
          analysis_status: "pending",
          analysis_feature_version: null,
          movement_model_status: "unavailable",
          analyzed_at: null,
          rep_events: [],
          flags: [],
          created_at: "2026-12-06T12:00:00Z",
          updated_at: "2026-12-06T12:00:00Z",
        };
        persistedSessions.push(record);
        return jsonResponse(record, 201, "Created");
      }
      if (url.includes("/api/v1/sessions/sess-synth-1/sequence") && method === "POST") {
        latestSequence = JSON.parse(String(init?.body)) as Record<string, unknown>;
        const mask = (latestSequence.valid_mask as boolean[]) ?? [];
        persistedSessions[0].frame_count = mask.length;
        persistedSessions[0].valid_frame_count = mask.filter(Boolean).length;
        persistedSessions[0].dropped_frame_count = mask.filter((v) => !v).length;
        persistedSessions[0].tracking_completeness_ratio =
          mask.length > 0 ? Number((mask.filter(Boolean).length / mask.length).toFixed(4)) : 0;
        return jsonResponse(persistedSessions[0]);
      }
      if (url.includes("/api/v1/sessions/sess-synth-1/complete") && method === "POST") {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
        Object.assign(persistedSessions[0], {
          status: "completed",
          completed_at: "2026-12-06T12:00:12Z",
          completed_reps: body.completed_reps,
          measured_rom_min_deg: body.measured_rom_min_deg,
          measured_rom_max_deg: body.measured_rom_max_deg,
          measured_rom_span_deg: 44,
          adherence_ratio: Number(body.completed_reps),
          patient_pain_score: body.patient_pain_score,
          stopped_early: body.stopped_early,
          is_valid_comparable: true,
        });
        return jsonResponse(persistedSessions[0]);
      }
      if (url.includes("/api/v1/sessions/sess-synth-1/analyze") && method === "POST") {
        persistedSessions[0].analysis_status = "completed";
        return jsonResponse(persistedSessions[0]);
      }
      if (url.includes("/api/v1/cases/synthetic-case-1/sessions")) {
        return jsonResponse(persistedSessions);
      }
      if (url.includes("/api/v1/cases/synthetic-case-1/flags")) {
        return jsonResponse([]);
      }
      if (url.includes("/api/v1/cases/synthetic-case-1/trend")) {
        return jsonResponse({
          case_id: "synthetic-case-1",
          case_title: "Synthetic VerificationFixture Case",
          exercise_id: "ex-flex",
          exercise_name: "Active Wrist Flexion & Extension",
          affected_side: "right",
          capture_protocol: "side_on_sagittal_v1",
          total_completed_sessions: persistedSessions.length,
          comparable_session_count: persistedSessions.length,
          excluded_session_count: 0,
          baseline_required_sessions: 3,
          baseline_status: "insufficient_baseline_data",
          baseline: null,
          latest_change: null,
          comparable_sessions: persistedSessions,
          excluded_sessions: [],
          open_flags_count: 0,
          clinical_notice: "Functional rehabilitation only; synthetic fixture test.",
          outcome_forecasting_status: "unavailable",
        });
      }
      return jsonResponse({ detail: "Not found" }, 404, "Not Found");
    });

    try {
      const user = userEvent.setup();
      render(
        <AppProviders>
          <MemoryRouter initialEntries={["/exercises"]}>
            <AppRoutes />
          </MemoryRouter>
        </AppProviders>,
      );

      // Submit an explicitly stopped-early check-in / session through the real UI workflow
      await user.click(await screen.findByRole("button", { name: "Start Webcam Session" }));
      await user.click(await screen.findByLabelText(/Session stopped early due to pain/));
      await user.type(
        screen.getByLabelText(/Symptom \/ Stop Notes/),
        "Synthetic E2E fixture verification check",
      );
      await user.click(screen.getByRole("button", { name: "Save Completed Session" }));

      expect(await screen.findByText(/Session saved \(0\/1 reps/)).toBeInTheDocument();
      expect(persistedSessions).toHaveLength(1);
      expect(persistedSessions[0].stopped_early).toBe(true);
      expect(persistedSessions[0].analysis_status).toBe("completed");
      expect(latestSequence).toBeNull(); // stopped early check-in cleanly omitted empty sequence

      await user.click(screen.getByRole("link", { name: "Open Functional Progress Dashboard" }));
      expect(await screen.findByText(/insufficient_baseline_data/)).toBeInTheDocument();
      expect(await screen.findByTestId("four-layer-session-evidence")).toBeInTheDocument();
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("shows concise patient-friendly error without internal URLs or CORS text on upload failure, preserves file for retry, and succeeds with FormData boundary intact", async () => {
    const sampleCase = {
      id: "case-upload-1",
      patient_id: "p-1",
      patient_name: "Patient One",
      title: "Wrist Upload Test Case",
      affected_side: "right",
      injury_date: null,
      patient_reported_context: null,
      clinician_confirmed_diagnosis: null,
      treatment_immobilization: null,
      restrictions: null,
      diagnosis_confirmed_by_id: null,
      diagnosis_confirmed_at: null,
      assigned_clinician: null,
      scans: [] as Array<Record<string, unknown>>,
      created_at: "2026-12-06T00:00:00Z",
      updated_at: "2026-12-06T00:00:00Z",
    };

    let uploadAttempt = 0;
    let capturedContentType: string | null = "unexpected";
    let capturedCsrf: string | null = null;
    let capturedBodyIsFormData = false;

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.endsWith("/api/v1/auth/me")) {
        return jsonResponse({
          user: {
            id: "p-1",
            email: "patient@example.com",
            full_name: "Patient One",
            role: "patient",
            is_active: true,
            created_at: "2026-12-06T00:00:00Z",
          },
          csrf_token: "csrf-upload-token",
          expires_at: "2026-12-07T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/cases") && method === "GET") {
        return jsonResponse([{ ...sampleCase, scans: [...sampleCase.scans] }]);
      }
      if (url.endsWith("/api/v1/cases/case-upload-1/plans")) {
        return jsonResponse([]);
      }
      if (url.endsWith("/api/v1/cases/case-upload-1/scans") && method === "POST") {
        uploadAttempt += 1;
        const headers = new Headers(init?.headers);
        capturedContentType = headers.get("Content-Type");
        capturedCsrf = headers.get("X-CSRF-Token");
        capturedBodyIsFormData = init?.body instanceof FormData;

        if (uploadAttempt === 1) {
          throw new TypeError("Failed to fetch");
        }
        const scan = {
          id: "scan-retry-1",
          case_id: "case-upload-1",
          original_filename: "synthetic_retry.jpg",
          mime_type: "image/jpeg",
          file_size_bytes: 2048,
          width_px: 256,
          height_px: 256,
          captured_date: null,
          notes: "Retry test",
          analysis_status: "unavailable",
          created_at: "2026-12-06T00:00:05Z",
          derivative_url: "/api/v1/scans/scan-retry-1/file?variant=derivative",
          original_url: "/api/v1/scans/scan-retry-1/file?variant=original",
        };
        sampleCase.scans.push(scan);
        return jsonResponse(scan, 201, "Created");
      }
      return jsonResponse({ detail: "Not found" }, 404, "Not Found");
    });

    try {
      const user = userEvent.setup();
      render(
        <AppProviders>
          <MemoryRouter initialEntries={["/xrays"]}>
            <AppRoutes />
          </MemoryRouter>
        </AppProviders>,
      );

      await screen.findByText("Wrist Upload Test Case");
      const fileInput = screen.getByLabelText("X-ray Image (JPEG/PNG)") as HTMLInputElement;
      const syntheticJpeg = new File(
        [new Uint8Array([0xff, 0xd8, 0xff, 0xe0])],
        "synthetic_retry.jpg",
        {
          type: "image/jpeg",
        },
      );
      await user.upload(fileInput, syntheticJpeg);
      expect(fileInput.files?.[0]?.name).toBe("synthetic_retry.jpg");

      // First upload attempt fails with network TypeError("Failed to fetch")
      await user.click(screen.getByRole("button", { name: "Upload Private X-Ray" }));
      const alert = await screen.findByRole("alert");
      expect(alert).toHaveTextContent(/Could not reach the rehabilitation service/i);
      expect(alert).toHaveTextContent(/Selected file kept ready for retry:\s*synthetic_retry\.jpg/);
      expect(alert).not.toHaveTextContent(/127\.0\.0\.1:8000/);
      expect(alert).not.toHaveTextContent(/CORS/i);
      expect(fileInput.files?.[0]?.name).toBe("synthetic_retry.jpg");

      // Retry without re-selecting file -> succeeds with FormData and X-CSRF-Token
      await user.click(screen.getByRole("button", { name: "Upload Private X-Ray" }));
      expect(
        await screen.findByText(/Uploaded synthetic_retry\.jpg \(256x256px\)\./),
      ).toBeInTheDocument();
      expect(capturedBodyIsFormData).toBe(true);
      expect(capturedContentType).toBeNull();
      expect(capturedCsrf).toBe("csrf-upload-token");
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("supports patient-first prescription upload, editable review, ready_from_prescription with unknown ROM, and isolated demo start", async () => {
    const sampleCase = {
      id: "case-rx-ui",
      patient_id: "p-1",
      patient_name: "Patient One",
      title: "Right Wrist Case",
      affected_side: "right",
      injury_date: null,
      patient_reported_context: null,
      clinician_confirmed_diagnosis: null,
      treatment_immobilization: null,
      restrictions: null,
      diagnosis_confirmed_by_id: null,
      diagnosis_confirmed_at: null,
      assigned_clinician: null,
      scans: [],
      created_at: "2026-12-06T00:00:00Z",
      updated_at: "2026-12-06T00:00:00Z",
    };

    const recordedPrescriptions: unknown[] = [];
    let currentPlan: Record<string, unknown> | null = null;
    let demoStarted = false;

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.endsWith("/api/v1/health")) {
        return jsonResponse(HEALTH_OK);
      }
      if (url.endsWith("/api/v1/auth/me")) {
        return jsonResponse({
          user: {
            id: "p-1",
            email: "patient@example.com",
            full_name: "Patient One",
            role: "patient",
            timezone: "UTC",
            is_demo_account: false,
            is_active: true,
            created_at: "2026-12-06T00:00:00Z",
          },
          csrf_token: "csrf-rx",
          expires_at: "2026-12-07T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/cases")) {
        return jsonResponse([sampleCase]);
      }
      if (url.endsWith("/api/v1/exercises")) {
        return jsonResponse([
          {
            id: "ex-flex",
            slug: "wrist_flexion_extension",
            name: "Active Wrist Flexion & Extension",
            anatomical_region: "wrist",
            description: "Controlled sagittal wrist flexion and extension.",
            instructions: "Move smoothly within comfort.",
            camera_positioning: "Side-on profile.",
            tracking_support_status: "supported",
            source: "Catalog",
            clinical_review_status: "template",
          },
        ]);
      }
      if (url.endsWith("/api/v1/cases/case-rx-ui/plans")) {
        return jsonResponse(currentPlan ? [currentPlan] : []);
      }
      if (url.endsWith("/api/v1/cases/case-rx-ui/prescriptions") && method === "GET") {
        return jsonResponse(recordedPrescriptions);
      }
      if (url.endsWith("/api/v1/cases/case-rx-ui/prescriptions") && method === "POST") {
        const rx = {
          id: "rx-manual-1",
          case_id: "case-rx-ui",
          uploaded_by_id: "p-1",
          source_kind: "manual_entry",
          source_verification_status: "patient_reported",
          original_filename: null,
          mime_type: null,
          file_size_bytes: null,
          document_url: null,
          extraction_status: "manual_entry",
          document_classification: "manual_entry",
          raw_extracted_text: null,
          original_extracted_fields: {},
          source_references: [],
          extraction_notes: null,
          prescribing_professional: "Dr. Ortho Rehab",
          prescription_date: "2026-12-01",
          prescribed_side: "right",
          clearance_status: "cleared_to_start",
          start_date: "2026-12-02",
          end_date: "2026-12-30",
          review_date: null,
          start_condition: null,
          immobilization_status: null,
          permitted_rom_min_deg: null,
          permitted_rom_max_deg: null,
          restrictions: "Pain-free gentle motion only.",
          stop_instructions: "Stop if sharp pain occurs.",
          exercises: [
            {
              raw_name: "Active Wrist Flexion & Extension",
              catalog_exercise_id: "ex-flex",
              exercise_slug: "wrist_flexion_extension",
              exercise_name: "Active Wrist Flexion & Extension",
              tracking_support_status: "supported",
              mapping_status: "mapped",
              mapping_reason: "Matched wrist flexion/extension pattern in wrist_catalog_map_v1.",
              sets: 1,
              reps_per_set: 5,
              hold_seconds: 0,
              frequency_per_day: 2,
              target_rom_deg: null,
              notes: null,
            },
          ],
          clarification_needed_reasons: [],
          catalog_mapping_version: "wrist_catalog_map_v1",
          reviewed_by_user_id: "p-1",
          reviewed_by_name: "Patient One",
          reviewed_at: "2026-12-06T00:05:00Z",
          is_demo_sample: false,
          plan_id: "plan-rx-1",
          plan_status: "ready_from_prescription",
          created_at: "2026-12-06T00:05:00Z",
          updated_at: "2026-12-06T00:05:00Z",
        };
        currentPlan = {
          id: "plan-rx-1",
          case_id: "case-rx-ui",
          version_number: 1,
          status: "ready_from_prescription",
          plan_source: "recorded_prescription",
          prescription_id: "rx-manual-1",
          source_verification_status: "patient_reported",
          prescription_date: "2026-12-01",
          reviewed_by_user_id: "p-1",
          reviewed_at: "2026-12-06T00:05:00Z",
          catalog_mapping_version: "wrist_catalog_map_v1",
          clarification_reasons: [],
          created_by_id: "p-1",
          clinician_id: null,
          clinician_name: null,
          approved_by_id: null,
          approved_at: null,
          activated_at: "2026-12-06T00:05:00Z",
          effective_start_date: "2026-12-02",
          effective_end_date: "2026-12-30",
          review_date: null,
          schedule_timezone: "UTC",
          permitted_rom_min_deg: null,
          permitted_rom_max_deg: null,
          restrictions: "Pain-free gentle motion only.",
          stop_instructions: "Stop if sharp pain occurs.",
          clinical_notes:
            "Prepared from recorded instructions attributed to Dr. Ortho Rehab (2026-12-01).",
          status_reason: null,
          supersedes_plan_id: null,
          exercises: [
            {
              id: "pe-rx-1",
              exercise_id: "ex-flex",
              exercise_slug: "wrist_flexion_extension",
              exercise_name: "Active Wrist Flexion & Extension",
              tracking_support_status: "supported",
              instructions: "Move smoothly within comfort.",
              camera_positioning: "Side-on profile.",
              sort_order: 0,
              sets: 1,
              reps_per_set: 5,
              hold_seconds: 0,
              frequency_per_day: 2,
              target_rom_deg: null,
              clinician_notes: null,
            },
          ],
          created_at: "2026-12-06T00:05:00Z",
          updated_at: "2026-12-06T00:05:00Z",
        };
        recordedPrescriptions.unshift(rx);
        return jsonResponse({ prescription: rx, plan: currentPlan }, 201, "Created");
      }
      if (url.endsWith("/api/v1/today-exercises")) {
        return jsonResponse([
          {
            case_id: "case-rx-ui",
            case_title: "Right Wrist Case",
            affected_side: "right",
            as_of_date: "2026-12-06",
            schedule_timezone: "UTC",
            availability: currentPlan ? "ready_from_prescription" : "no_active_plan",
            patient_workflow_state: currentPlan ? "ready_from_prescription" : "instructions_needed",
            message: currentPlan
              ? "Prepared from the instructions you provided (plan v1)."
              : "Add your doctor's rehabilitation instructions or prescription to organize your exercises.",
            clarification_reasons: [],
            prescription:
              recordedPrescriptions.length > 0
                ? {
                    id: "rx-manual-1",
                    source_kind: "manual_entry",
                    source_verification_status: "patient_reported",
                    prescribing_professional: "Dr. Ortho Rehab",
                    prescription_date: "2026-12-01",
                    prescribed_side: "right",
                    clearance_status: "cleared_to_start",
                    document_classification: "manual_entry",
                    original_filename: null,
                    document_url: null,
                    reviewed_by_name: "Patient One",
                    reviewed_at: "2026-12-06T00:05:00Z",
                    catalog_mapping_version: "wrist_catalog_map_v1",
                    is_demo_sample: false,
                  }
                : null,
            educational_context: [],
            plan: currentPlan,
            exercises: currentPlan ? (currentPlan.exercises as unknown[]) : [],
          },
        ]);
      }
      if (url.endsWith("/api/v1/demo/start") && method === "POST") {
        demoStarted = true;
        return jsonResponse({
          user_id: "demo-1",
          email: "demo.sample@rehab.local",
          full_name: "Demo Patient (Synthetic Sample)",
          role: "patient",
          timezone: "UTC",
          is_demo_account: true,
          csrf_token: "csrf-demo",
          expires_at: "2026-12-07T00:00:00Z",
          case_id: "demo-case-1",
          prescription_id: "demo-rx-1",
          plan_id: "demo-plan-1",
        });
      }
      return jsonResponse({ detail: "Not found" }, 404, "Not Found");
    });

    try {
      const user = userEvent.setup();
      render(
        <AppProviders>
          <MemoryRouter initialEntries={["/exercises"]}>
            <AppRoutes />
          </MemoryRouter>
        </AppProviders>,
      );

      // Initially instructions_needed — never tells patient to ask administrator
      expect(await screen.findByText("Your exercise plan")).toBeInTheDocument();
      expect(await screen.findByText("Instructions needed")).toBeInTheDocument();
      expect(screen.queryByText(/Ask the platform administrator/)).not.toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: "Start Webcam Session" }),
      ).not.toBeInTheDocument();

      // Navigate to X-rays & Prescriptions and record manual doctor instructions without ROM bounds
      await user.click(screen.getByRole("link", { name: "X-rays & Prescriptions" }));
      await user.click(await screen.findByRole("button", { name: "Add doctor's instructions" }));
      await user.click(screen.getByRole("button", { name: "Save & Organize Schedule" }));

      expect(
        await screen.findByText(
          /Prepared exercise schedule v1 from your recorded doctor's instructions/,
        ),
      ).toBeInTheDocument();

      // Open Exercises and verify source provenance, Unknown ROM display, and unlocked Start control
      await user.click(screen.getByRole("link", { name: "Exercises" }));
      expect(await screen.findByText("Ready from recorded prescription")).toBeInTheDocument();
      expect(screen.getByText(/Prepared from the instructions you provided/)).toBeInTheDocument();
      expect(screen.getByText(/Unknown \(not specified in prescription\)/)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Start Webcam Session" })).toBeInTheDocument();
      expect(demoStarted).toBe(false);
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("renders demo privacy warnings, extraction polarity, revision history, and replacement confirmation UI", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.endsWith("/api/v1/health")) {
        return jsonResponse(HEALTH_OK);
      }
      if (url.endsWith("/api/v1/auth/me")) {
        return jsonResponse({
          user: {
            id: "demo-visitor-1",
            email: "demo.a1b2c3d4e5f6@demo.local",
            full_name: "Demo Visitor A1B2C3 (Isolated Synthetic)",
            role: "patient",
            is_demo_account: true,
            is_active: true,
            created_at: "2026-12-06T00:00:00Z",
          },
          csrf_token: "csrf-demo-iso",
          expires_at: "2026-12-07T04:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/exercises")) {
        return jsonResponse([
          {
            id: "ex-flex",
            slug: "wrist_flexion_extension",
            name: "Active Wrist Flexion & Extension",
            anatomical_region: "wrist",
            description: "Gentle movement.",
            instructions: "Move smoothly.",
            camera_positioning: "Side-on",
            tracking_support_status: "supported",
            source: "Rehab catalog",
            clinical_review_status: "Needs Rx",
          },
        ]);
      }
      if (url.endsWith("/api/v1/cases")) {
        return jsonResponse([
          {
            id: "case-iso-1",
            patient_id: "demo-visitor-1",
            patient_name: "Demo Visitor",
            title: "Sample Right Wrist Case",
            affected_side: "right",
            injury_date: null,
            patient_reported_context: null,
            clinician_confirmed_diagnosis: null,
            treatment_immobilization: null,
            restrictions: null,
            diagnosis_confirmed_by_id: null,
            diagnosis_confirmed_at: null,
            assigned_clinician: null,
            scans: [],
            created_at: "2026-12-06T00:00:00Z",
            updated_at: "2026-12-06T00:00:00Z",
          },
        ]);
      }
      if (url.includes("/api/v1/cases/case-iso-1/prescriptions") && method === "GET") {
        return jsonResponse([
          {
            id: "rx-iso-1",
            case_id: "case-iso-1",
            uploaded_by_id: "demo-visitor-1",
            source_kind: "uploaded_document",
            source_verification_status: "synthetic_demo",
            original_filename: "sample_rx.txt",
            mime_type: "text/plain",
            file_size_bytes: 120,
            document_url: "/api/v1/prescriptions/rx-iso-1/document",
            extraction_status: "extracted_text",
            document_classification: "rehabilitation_prescription",
            raw_extracted_text: "Not yet cleared to begin.",
            original_extracted_fields: {
              clearance_status: "conditional_unmet",
              prescribed_side: "right",
            },
            source_references: [
              {
                field: "clearance_signal",
                extracted_value: "Do not start wrist exercises",
                page: 1,
                line_snippet: "Do not start wrist exercises",
                polarity: "negated",
              },
            ],
            revisions: [
              {
                id: "rev-1",
                prescription_id: "rx-iso-1",
                revision_number: 1,
                event_type: "extracted_initial",
                changed_by_user_id: "demo-visitor-1",
                changed_by_name: "Demo Visitor",
                changed_by_role: "patient",
                source_verification_status: "synthetic_demo",
                changed_fields: ["clearance_status"],
                reviewed_snapshot: { clearance_status: "conditional_unmet" },
                created_at: "2026-12-06T00:00:00Z",
              },
            ],
            extraction_notes: "Conditional / negated statement found.",
            prescribing_professional: "Dr. Demo",
            prescription_date: "2026-12-01",
            prescribed_side: "right",
            clearance_status: "conditional_unmet",
            start_date: "2026-12-02",
            end_date: null,
            review_date: null,
            start_condition: "After reassessment",
            immobilization_status: null,
            permitted_rom_min_deg: -40,
            permitted_rom_max_deg: 40,
            restrictions: null,
            stop_instructions: "Stop on pain.",
            exercises: [
              {
                raw_name: "Active Wrist Flexion & Extension",
                catalog_exercise_id: "ex-flex",
                exercise_slug: "wrist_flexion_extension",
                exercise_name: "Active Wrist Flexion & Extension",
                tracking_support_status: "supported",
                mapping_status: "mapped",
                mapping_reason: "Matched",
                sets: 1,
                reps_per_set: 5,
                hold_seconds: 0,
                frequency_per_day: 1,
                target_rom_deg: 35,
                notes: null,
              },
            ],
            clarification_needed_reasons: ["Unmet condition"],
            catalog_mapping_version: "wrist_catalog_map_v1",
            reviewed_by_user_id: "demo-visitor-1",
            reviewed_by_name: "Demo Visitor",
            reviewed_at: "2026-12-06T00:00:00Z",
            is_demo_sample: true,
            plan_id: "plan-v2",
            plan_status: "needs_clarification",
            created_at: "2026-12-06T00:00:00Z",
            updated_at: "2026-12-06T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/prescriptions/rx-iso-1/review") && method === "PATCH") {
        const body = JSON.parse(String(init?.body ?? "{}"));
        const confirmed = Boolean(body.confirm_replace_existing);
        return jsonResponse({
          prescription: {
            id: "rx-iso-1",
            case_id: "case-iso-1",
            uploaded_by_id: "demo-visitor-1",
            source_kind: "uploaded_and_reviewed",
            source_verification_status: "synthetic_demo",
            original_filename: "sample_rx.txt",
            mime_type: "text/plain",
            file_size_bytes: 120,
            document_url: "/api/v1/prescriptions/rx-iso-1/document",
            extraction_status: "extracted_text",
            document_classification: "rehabilitation_prescription",
            raw_extracted_text: "Not yet cleared to begin.",
            original_extracted_fields: {
              clearance_status: "conditional_unmet",
              prescribed_side: "right",
            },
            source_references: [
              {
                field: "clearance_signal",
                extracted_value: "Do not start wrist exercises",
                page: 1,
                line_snippet: "Do not start wrist exercises",
                polarity: "negated",
              },
            ],
            revisions: [
              {
                id: "rev-1",
                prescription_id: "rx-iso-1",
                revision_number: 1,
                event_type: "extracted_initial",
                changed_by_user_id: "demo-visitor-1",
                changed_by_name: "Demo Visitor",
                changed_by_role: "patient",
                source_verification_status: "synthetic_demo",
                changed_fields: ["clearance_status"],
                reviewed_snapshot: { clearance_status: "conditional_unmet" },
                created_at: "2026-12-06T00:00:00Z",
              },
              {
                id: "rev-2",
                prescription_id: "rx-iso-1",
                revision_number: 2,
                event_type: "patient_review",
                changed_by_user_id: "demo-visitor-1",
                changed_by_name: "Demo Visitor",
                changed_by_role: "patient",
                source_verification_status: "synthetic_demo",
                changed_fields: ["clearance_status"],
                reviewed_snapshot: { clearance_status: "cleared_to_start" },
                created_at: "2026-12-06T00:01:00Z",
              },
            ],
            extraction_notes: "Reviewed.",
            prescribing_professional: "Dr. Demo",
            prescription_date: "2026-12-01",
            prescribed_side: "right",
            clearance_status: "cleared_to_start",
            start_date: "2026-12-02",
            end_date: null,
            review_date: null,
            start_condition: null,
            immobilization_status: null,
            permitted_rom_min_deg: -40,
            permitted_rom_max_deg: 40,
            restrictions: null,
            stop_instructions: "Stop on pain.",
            exercises: [],
            clarification_needed_reasons: [],
            catalog_mapping_version: "wrist_catalog_map_v1",
            reviewed_by_user_id: "demo-visitor-1",
            reviewed_by_name: "Demo Visitor",
            reviewed_at: "2026-12-06T00:01:00Z",
            is_demo_sample: true,
            plan_id: confirmed ? "plan-v3" : "plan-v2",
            plan_status: confirmed ? "ready_from_prescription" : "needs_clarification",
            created_at: "2026-12-06T00:00:00Z",
            updated_at: "2026-12-06T00:01:00Z",
          },
          plan: {
            id: confirmed ? "plan-v3" : "plan-v2",
            case_id: "case-iso-1",
            version_number: confirmed ? 3 : 2,
            status: confirmed ? "ready_from_prescription" : "needs_clarification",
            plan_source: "demo_prescription",
            exercises: [],
            created_by_id: "demo-visitor-1",
            clinician_id: null,
            clinician_name: null,
            approved_by_id: null,
            approved_at: null,
            activated_at: null,
            effective_start_date: "2026-12-02",
            effective_end_date: null,
            review_date: null,
            permitted_rom_min_deg: -40,
            permitted_rom_max_deg: 40,
            restrictions: null,
            stop_instructions: "Stop on pain.",
            clinical_notes: null,
            status_reason: null,
            supersedes_plan_id: null,
            created_at: "2026-12-06T00:01:00Z",
            updated_at: "2026-12-06T00:01:00Z",
          },
          replacement_review: confirmed
            ? null
            : {
                requires_confirmation: true,
                existing_plan_id: "plan-v1",
                existing_plan_version: 1,
                existing_plan_status: "ready_from_prescription",
                existing_plan_source: "demo_prescription",
                existing_status_reason: null,
                paused_due_to_contraindication: false,
                message: "Confirm replacement of plan v1.",
                summary_differences: ["Schedule window changed."],
              },
        });
      }
      if (url.endsWith("/api/v1/today-exercises")) {
        return jsonResponse([
          {
            case_id: "case-iso-1",
            case_title: "Sample Right Wrist Case",
            affected_side: "right",
            as_of_date: "2026-12-06",
            schedule_timezone: "UTC",
            availability: "ready_from_prescription",
            patient_workflow_state: "ready_from_prescription",
            message: "Prepared from non-clinical sample prescription (plan v1).",
            clarification_reasons: [],
            pending_clarification_plan: {
              id: "plan-v2",
              case_id: "case-iso-1",
              version_number: 2,
              status: "needs_clarification",
              exercises: [],
              created_by_id: "demo-visitor-1",
              clinician_id: null,
              clinician_name: null,
              approved_by_id: null,
              approved_at: null,
              activated_at: null,
              effective_start_date: null,
              effective_end_date: null,
              review_date: null,
              permitted_rom_min_deg: null,
              permitted_rom_max_deg: null,
              restrictions: null,
              stop_instructions: null,
              clinical_notes: null,
              status_reason: null,
              supersedes_plan_id: null,
              created_at: "2026-12-06T00:00:00Z",
              updated_at: "2026-12-06T00:00:00Z",
            },
            pending_clarification_reasons: ["Unmet condition"],
            educational_context: [],
            plan: {
              id: "plan-v1",
              case_id: "case-iso-1",
              version_number: 1,
              status: "ready_from_prescription",
              plan_source: "demo_prescription",
              source_verification_status: "synthetic_demo",
              exercises: [],
              created_by_id: "demo-visitor-1",
              clinician_id: null,
              clinician_name: null,
              approved_by_id: null,
              approved_at: null,
              activated_at: "2026-12-06T00:00:00Z",
              effective_start_date: "2026-12-01",
              effective_end_date: null,
              review_date: null,
              permitted_rom_min_deg: -40,
              permitted_rom_max_deg: 40,
              restrictions: null,
              stop_instructions: "Stop on pain.",
              clinical_notes: null,
              status_reason: null,
              supersedes_plan_id: null,
              created_at: "2026-12-06T00:00:00Z",
              updated_at: "2026-12-06T00:00:00Z",
            },
            exercises: [],
          },
        ]);
      }
      return jsonResponse([]);
    });

    try {
      const user = userEvent.setup();
      render(
        <AppProviders>
          <MemoryRouter initialEntries={["/exercises"]}>
            <AppRoutes />
          </MemoryRouter>
        </AppProviders>,
      );

      expect(
        await screen.findByText(
          /Do not upload personal X-rays or private medical documents in demo mode/,
        ),
      ).toBeInTheDocument();
      expect(
        await screen.findByText(/Newer prescription upload v2 is waiting for clarification/),
      ).toBeInTheDocument();

      await user.click(screen.getByRole("link", { name: "X-rays & Prescriptions" }));
      await user.click(
        await screen.findByRole("button", { name: "Review extracted instructions" }),
      );

      expect(await screen.findByText("negated")).toBeInTheDocument();
      expect(screen.getByText(/Provenance & Append-Only Revision History/)).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Save & Organize Schedule" }));
      expect(
        await screen.findByRole("region", { name: "Plan replacement review" }),
      ).toBeInTheDocument();
      await user.click(
        screen.getByLabelText(/Confirm replacing existing ready_from_prescription plan v1/),
      );
      await user.click(
        screen.getByRole("button", { name: "Confirm Replacement & Activate Schedule" }),
      );
      expect(await screen.findByText(/Prepared exercise schedule v3/)).toBeInTheDocument();
    } finally {
      fetchSpy.mockRestore();
    }
  });
});
