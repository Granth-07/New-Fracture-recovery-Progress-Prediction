import type { ClinicianFlag } from "../../lib/api";

// Presentation fixtures only. Never submit these to session or inference APIs.
export const demoSessions = [
  { day: "2026-12-04", min: -18, max: 16, pain: 4, reps: 8 },
  { day: "2026-12-05", min: -22, max: 19, pain: 3, reps: 9 },
  { day: "2026-12-06", min: -25, max: 23, pain: 2, reps: 10 },
].map((value, index) => ({
  id: `presentation-session-${index + 1}`,
  started_at: `${value.day}T09:00:00+05:30`,
  exercise_name: "Active Wrist Flexion & Extension",
  affected_side: "right",
  input_source: "synthetic demo",
  plan_version_number: 1,
  completed_reps: value.reps,
  compliant_reps: value.reps,
  prescribed_reps: 10,
  out_of_range_reps: 0,
  unverified_reps: 0,
  adherence_ratio: value.reps / 10,
  measured_rom_min_deg: value.min,
  measured_rom_max_deg: value.max,
  measured_rom_span_deg: value.max - value.min,
  patient_pain_score: value.pain,
  stopped_early: value.reps < 10,
  is_demo_session: true,
  is_valid_comparable: false,
  tracking_completeness_ratio: null,
  comparability_note: "Illustrative session; no camera recording. Excluded from patient baseline.",
}));

export const demoFlags: ClinicianFlag[] = [
  {
    id: "presentation-flag-1",
    case_id: "presentation",
    session_id: demoSessions[0].id,
    flag_code: "demo_incomplete_target",
    severity: "info",
    title: "Demo: repetition target not completed",
    evidence_summary:
      "Illustrative session 1 contains 8 of 10 repetitions (80%). This demonstrates a review flag; no clinician review has occurred.",
    policy_rule: "Demonstration rule: completed repetitions below the example target",
    status: "open",
    reviewed_by_id: null,
    reviewed_at: null,
    clinician_notes: null,
    created_at: demoSessions[0].started_at,
  },
];
