export interface DatabaseHealth {
  status: "connected" | "unavailable";
  dialect: string;
}

export interface CapabilityStatus {
  xray_analysis: "available" | "unavailable";
  movement_analysis: "available" | "unavailable";
  outcome_forecasting: "available" | "unavailable";
}

export interface HealthResponse {
  status: "ok" | "degraded";
  service: string;
  version: string;
  environment: "development" | "production";
  timestamp_utc: string;
  database: DatabaseHealth;
  capabilities: CapabilityStatus;
  notice: string;
}

export type UserRole = "patient" | "clinician" | "admin";
export type AffectedSide = "left" | "right" | "bilateral" | "unknown";

export interface UserPublic {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  timezone?: string;
  is_demo_account?: boolean;
  demo_expires_at?: string | null;
  is_active: boolean;
  created_at: string;
}

export interface ClinicianSummary {
  id: string;
  full_name: string;
}

export interface AuthSessionResponse {
  user: UserPublic;
  csrf_token: string;
  expires_at: string;
}

export type AnalysisJobStatus = "queued" | "running" | "completed" | "failed" | "unavailable";
export type AnalysisReviewStatus =
  "pending_clinician_review" | "confirmed" | "corrected" | "rejected";
export type AnatomicalRegion =
  | "distal_radius"
  | "distal_ulna"
  | "carpal"
  | "wrist_unspecified"
  | "proximal_radius"
  | "proximal_ulna"
  | "other"
  | "unknown";
export type ViewProjection = "pa" | "ap" | "lateral" | "oblique" | "other" | "unknown";
export type FractureStatus =
  "fracture_present" | "no_fracture" | "post_fracture_sequela" | "uncertain";

export interface ScanAnalysisResponse {
  id: string;
  scan_id: string;
  case_id: string;
  status: AnalysisJobStatus;
  task_name: string;
  model_id: string | null;
  model_version: string | null;
  preprocessing_version: string | null;
  localization_status: "unavailable";
  predicted_label: string | null;
  class_scores: Record<string, number> | null;
  max_score: number | null;
  normalized_entropy: number | null;
  is_uncertain: boolean;
  uncertainty_reason: string | null;
  limitations: string[];
  error_message: string | null;
  review_status: AnalysisReviewStatus;
  reviewed_by_id: string | null;
  reviewed_at: string | null;
  clinician_override_label: string | null;
  clinician_review_notes: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface ReviewAnalysisPayload {
  review_status: "confirmed" | "corrected" | "rejected";
  clinician_override_label?: string | null;
  clinician_review_notes?: string | null;
}

export interface ClinicianAnnotationResponse {
  id: string;
  scan_id: string;
  case_id: string;
  reviewer_id: string | null;
  reviewer_name: string;
  reviewer_role: string;
  annotation_source: "clinician_entered";
  coordinate_convention: "top_left_pixel_xy";
  image_width_px: number;
  image_height_px: number;
  anatomical_region: AnatomicalRegion;
  view_projection: ViewProjection;
  anatomical_side: AffectedSide;
  fracture_status: FractureStatus;
  region_label: string;
  bbox_x_min: number | null;
  bbox_y_min: number | null;
  bbox_x_max: number | null;
  bbox_y_max: number | null;
  notes: string | null;
  created_at: string;
}

export interface ClinicianAnnotationCreatePayload {
  anatomical_region: AnatomicalRegion;
  view_projection: ViewProjection;
  anatomical_side: AffectedSide;
  fracture_status: FractureStatus;
  region_label: string;
  bbox_x_min?: number | null;
  bbox_y_min?: number | null;
  bbox_x_max?: number | null;
  bbox_y_max?: number | null;
  notes?: string | null;
}

export type PlanStatus =
  | "draft"
  | "approved"
  | "active"
  | "needs_clarification"
  | "ready_from_prescription"
  | "paused"
  | "completed"
  | "superseded";
export type TodayAvailability =
  | "active"
  | "ready_from_prescription"
  | "needs_clarification"
  | "paused"
  | "expired"
  | "scheduled"
  | "awaiting_approval"
  | "awaiting_activation"
  | "no_active_plan";
export type PatientWorkflowState =
  | "instructions_needed"
  | "needs_clarification"
  | "ready_from_prescription"
  | "scheduled"
  | "paused"
  | "completed"
  | "superseded"
  | "clinician_active"
  | "clinician_pending";
export type PlanSource =
  "clinician_approved" | "recorded_prescription" | "demo_prescription" | "draft_template";
export type SourceVerificationStatus =
  "clinician_verified" | "patient_reported" | "synthetic_demo" | "unverified";
export type PrescriptionClearanceStatus =
  "cleared_to_start" | "conditional_unmet" | "immobilized_no_movement" | "unclear";
export type PrescriptionDocumentClassification =
  "rehabilitation_prescription" | "xray_report_only" | "unclear" | "manual_entry" | "demo_sample";

export type ExtractionPolarity =
  "affirmative" | "negated" | "conditional" | "historical" | "neutral";

export interface PrescriptionSourceReference {
  field: string;
  extracted_value: string;
  page: number | null;
  line_snippet: string;
  polarity?: ExtractionPolarity | null;
}

export interface PrescriptionRevisionResponse {
  id: string;
  prescription_id: string;
  revision_number: number;
  event_type: string;
  changed_by_user_id: string | null;
  changed_by_name: string | null;
  changed_by_role: string | null;
  source_verification_status: SourceVerificationStatus;
  changed_fields: string[];
  reviewed_snapshot: Record<string, unknown>;
  created_at: string;
}

export interface PlanReplacementReview {
  requires_confirmation: boolean;
  existing_plan_id: string | null;
  existing_plan_version: number | null;
  existing_plan_status: PlanStatus | null;
  existing_plan_source: PlanSource | null;
  existing_status_reason: string | null;
  paused_due_to_contraindication: boolean;
  message: string;
  summary_differences: string[];
}

export interface PrescribedExerciseEntryInput {
  raw_name: string;
  catalog_exercise_id?: string | null;
  sets?: number | null;
  reps_per_set?: number | null;
  hold_seconds?: number | null;
  frequency_per_day?: number | null;
  target_rom_deg?: number | null;
  notes?: string | null;
}

export interface PrescribedExerciseEntry {
  raw_name: string;
  catalog_exercise_id: string | null;
  exercise_slug: string | null;
  exercise_name: string | null;
  tracking_support_status: "supported" | "unavailable" | null;
  mapping_status: "mapped" | "ambiguous" | "unmapped_excluded";
  mapping_reason: string;
  sets: number | null;
  reps_per_set: number | null;
  hold_seconds: number | null;
  frequency_per_day: number | null;
  target_rom_deg: number | null;
  notes: string | null;
}

export interface PrescriptionReviewPayload {
  prescribing_professional?: string | null;
  prescription_date?: string | null;
  prescribed_side?: AffectedSide | null;
  clearance_status: PrescriptionClearanceStatus;
  start_date?: string | null;
  end_date?: string | null;
  review_date?: string | null;
  schedule_timezone?: string | null;
  start_condition?: string | null;
  immobilization_status?: string | null;
  permitted_rom_min_deg?: number | null;
  permitted_rom_max_deg?: number | null;
  restrictions?: string | null;
  stop_instructions?: string | null;
  exercises: PrescribedExerciseEntryInput[];
  organize_plan?: boolean;
  confirm_replace_existing?: boolean;
  confirm_replace_paused?: boolean;
}

export interface PrescriptionSummary {
  id: string;
  source_kind: string;
  source_verification_status: SourceVerificationStatus;
  prescribing_professional: string | null;
  prescription_date: string | null;
  prescribed_side: string | null;
  clearance_status: PrescriptionClearanceStatus;
  document_classification: PrescriptionDocumentClassification;
  original_filename: string | null;
  document_url: string | null;
  reviewed_by_name: string | null;
  reviewed_at: string | null;
  catalog_mapping_version: string;
  is_demo_sample: boolean;
}

export interface PrescriptionResponse {
  id: string;
  case_id: string;
  uploaded_by_id: string | null;
  source_kind: string;
  source_verification_status: SourceVerificationStatus;
  original_filename: string | null;
  mime_type: string | null;
  file_size_bytes: number | null;
  document_url: string | null;
  extraction_status: string;
  document_classification: PrescriptionDocumentClassification;
  raw_extracted_text: string | null;
  original_extracted_fields: Record<string, unknown> | null;
  source_references: PrescriptionSourceReference[];
  revisions?: PrescriptionRevisionResponse[];
  extraction_notes: string | null;
  prescribing_professional: string | null;
  prescription_date: string | null;
  prescribed_side: string | null;
  clearance_status: PrescriptionClearanceStatus;
  start_date: string | null;
  end_date: string | null;
  review_date: string | null;
  start_condition: string | null;
  immobilization_status: string | null;
  permitted_rom_min_deg: number | null;
  permitted_rom_max_deg: number | null;
  restrictions: string | null;
  stop_instructions: string | null;
  exercises: PrescribedExerciseEntry[];
  clarification_needed_reasons: string[];
  catalog_mapping_version: string;
  reviewed_by_user_id: string | null;
  reviewed_by_name: string | null;
  reviewed_at: string | null;
  is_demo_sample: boolean;
  plan_id: string | null;
  plan_status: PlanStatus | null;
  created_at: string;
  updated_at: string;
}

export interface PrescriptionWithPlanResponse {
  prescription: PrescriptionResponse;
  plan: ExercisePlan | null;
  replacement_review?: PlanReplacementReview | null;
}

export interface EducationalResourceItem {
  topic: string;
  summary: string;
  source_basis: string;
  disclaimer: string;
}

export interface DemoStartResponse {
  user_id: string;
  email: string;
  full_name: string;
  role: "patient";
  timezone: string;
  is_demo_account: boolean;
  csrf_token: string;
  expires_at: string;
  case_id: string;
  prescription_id: string;
  plan_id: string;
}

export interface ExerciseCatalogItem {
  id: string;
  slug: string;
  name: string;
  anatomical_region: string;
  description: string;
  instructions: string;
  camera_positioning: string;
  tracking_support_status: "supported" | "unavailable";
  source: string;
  clinical_review_status: string;
}

export interface PlanExerciseInput {
  exercise_id: string;
  sets: number;
  reps_per_set: number;
  hold_seconds: number;
  frequency_per_day: number;
  target_rom_deg?: number | null;
  clinician_notes?: string | null;
}

export interface PlanCreateOrUpdatePayload {
  effective_start_date?: string | null;
  effective_end_date?: string | null;
  review_date?: string | null;
  schedule_timezone?: string | null;
  permitted_rom_min_deg?: number | null;
  permitted_rom_max_deg?: number | null;
  restrictions?: string | null;
  stop_instructions?: string | null;
  clinical_notes?: string | null;
  exercises: PlanExerciseInput[];
}

export interface PlanExerciseItem {
  id: string;
  exercise_id: string;
  exercise_slug: string;
  exercise_name: string;
  tracking_support_status: "supported" | "unavailable";
  instructions: string;
  camera_positioning: string;
  sort_order: number;
  sets: number;
  reps_per_set: number;
  hold_seconds: number;
  frequency_per_day: number;
  target_rom_deg: number | null;
  clinician_notes: string | null;
}

export interface ExercisePlan {
  id: string;
  case_id: string;
  version_number: number;
  status: PlanStatus;
  plan_source?: PlanSource;
  prescription_id?: string | null;
  source_verification_status?: SourceVerificationStatus;
  prescription_date?: string | null;
  reviewed_by_user_id?: string | null;
  reviewed_at?: string | null;
  catalog_mapping_version?: string | null;
  clarification_reasons?: string[];
  created_by_id: string | null;
  clinician_id: string | null;
  clinician_name: string | null;
  approved_by_id: string | null;
  approved_at: string | null;
  activated_at: string | null;
  effective_start_date: string | null;
  effective_end_date: string | null;
  review_date: string | null;
  schedule_timezone?: string;
  permitted_rom_min_deg: number | null;
  permitted_rom_max_deg: number | null;
  restrictions: string | null;
  stop_instructions: string | null;
  clinical_notes: string | null;
  status_reason: string | null;
  flag_pain_threshold?: number;
  flag_completeness_min?: number;
  flag_rom_drop_deg?: number;
  supersedes_plan_id: string | null;
  exercises: PlanExerciseItem[];
  created_at: string;
  updated_at: string;
}

export interface TodayExercisesResponse {
  case_id: string;
  case_title: string;
  affected_side: string;
  as_of_date: string;
  schedule_timezone?: string;
  availability: TodayAvailability;
  patient_workflow_state?: PatientWorkflowState;
  message: string;
  clarification_reasons?: string[];
  pending_clarification_plan?: ExercisePlan | null;
  pending_clarification_reasons?: string[];
  prescription?: PrescriptionSummary | null;
  educational_context?: EducationalResourceItem[];
  plan: ExercisePlan | null;
  exercises: PlanExerciseItem[];
}

export interface ScanResponse {
  id: string;
  case_id: string;
  original_filename: string;
  mime_type: string;
  file_size_bytes: number;
  width_px: number;
  height_px: number;
  captured_date: string | null;
  notes: string | null;
  analysis_status: AnalysisJobStatus;
  created_at: string;
  derivative_url: string;
  original_url: string;
}

export interface CaseResponse {
  id: string;
  patient_id: string;
  patient_name: string;
  title: string;
  affected_side: AffectedSide;
  injury_date: string | null;
  patient_reported_context: string | null;
  clinician_confirmed_diagnosis: string | null;
  treatment_immobilization: string | null;
  restrictions: string | null;
  diagnosis_confirmed_by_id: string | null;
  diagnosis_confirmed_at: string | null;
  assigned_clinician: ClinicianSummary | null;
  scans: ScanResponse[];
  created_at: string;
  updated_at: string;
}

export interface RegisterPayload {
  email: string;
  full_name: string;
  password: string;
  timezone?: string;
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface ProvisionClinicianPayload {
  email: string;
  full_name: string;
  password: string;
}

export interface CreateCasePayload {
  title: string;
  affected_side: AffectedSide;
  injury_date?: string | null;
  patient_reported_context?: string | null;
}

export interface ClinicianReviewPayload {
  affected_side?: AffectedSide;
  injury_date?: string | null;
  clinician_confirmed_diagnosis?: string | null;
  treatment_immobilization?: string | null;
  restrictions?: string | null;
}

export class ApiConnectionError extends Error {
  readonly httpStatus: number | null;
  readonly statusText: string | null;
  readonly endpoint: string;
  readonly detailMessage: string | null;
  readonly userMessage: string;

  constructor(
    message: string,
    options: {
      httpStatus?: number | null;
      statusText?: string | null;
      endpoint: string;
      detailMessage?: string | null;
      userMessage?: string;
    },
  ) {
    super(message);
    this.name = "ApiConnectionError";
    this.httpStatus = options.httpStatus ?? null;
    this.statusText = options.statusText ?? null;
    this.endpoint = options.endpoint;
    this.detailMessage = options.detailMessage ?? null;
    this.userMessage =
      options.userMessage ?? buildPatientErrorMessage(this.httpStatus, this.detailMessage);
  }
}

function buildPatientErrorMessage(httpStatus: number | null, detail: string | null): string {
  if (httpStatus === null) {
    return "Could not reach the rehabilitation service. Please verify the local service is running and try again.";
  }
  if (httpStatus === 401 || httpStatus === 403) {
    return detail
      ? `${detail} Please sign in again and retry.`
      : "Your session expired or could not be verified. Please sign in again and retry.";
  }
  if (httpStatus === 413) {
    return detail || "The selected file exceeds the maximum allowed upload size (10 MB).";
  }
  if (httpStatus >= 400 && httpStatus < 500) {
    return detail || "The request could not be completed. Check your input and try again.";
  }
  return "The service encountered an unexpected error. Please retry in a moment.";
}

export function formatPatientErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiConnectionError) {
    return error.userMessage;
  }
  if (error instanceof Error && error.message) {
    return error.message;
  }
  return fallback;
}

let inMemoryCsrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  inMemoryCsrfToken = token;
}

export function getCsrfToken(): string | null {
  return inMemoryCsrfToken;
}

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL;
  if (typeof configured === "string") {
    return configured.trim().replace(/\/+$/, "");
  }
  return "http://127.0.0.1:8000";
}

export function resolveApiUrl(path: string): string {
  if (path.startsWith("http://") || path.startsWith("https://")) {
    return path;
  }
  const normalized = path.startsWith("/") ? path : `/${path}`;
  return `${getApiBaseUrl()}${normalized}`;
}

async function extractErrorDetail(response: Response): Promise<string> {
  try {
    const text = await response.text();
    if (!text) {
      return "";
    }
    try {
      const parsed = JSON.parse(text) as { detail?: unknown; message?: unknown };
      if (typeof parsed.detail === "string") {
        return parsed.detail;
      }
      if (Array.isArray(parsed.detail) && parsed.detail.length > 0) {
        const first = parsed.detail[0] as { msg?: unknown };
        if (typeof first?.msg === "string") {
          return first.msg;
        }
      }
      if (typeof parsed.message === "string") {
        return parsed.message;
      }
      return text.slice(0, 160);
    } catch {
      return text.slice(0, 160);
    }
  } catch {
    return "";
  }
}

async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  requireCsrf = false,
): Promise<T> {
  const endpoint = resolveApiUrl(path);
  const headers = new Headers(options.headers);
  if (typeof FormData !== "undefined" && options.body instanceof FormData) {
    // Let the browser generate the multipart/form-data Content-Type boundary automatically.
    headers.delete("Content-Type");
  }
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }
  if (requireCsrf && inMemoryCsrfToken) {
    headers.set("X-CSRF-Token", inMemoryCsrfToken);
  }

  let response: Response;
  try {
    response = await fetch(endpoint, {
      ...options,
      headers,
      credentials: "include",
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    const detail = error instanceof Error ? error.message : "Network request failed";
    throw new ApiConnectionError(
      `Unable to reach API at ${endpoint} (${detail}). Confirm the FastAPI server is running and CORS allows this origin.`,
      { httpStatus: null, statusText: null, endpoint, detailMessage: detail },
    );
  }

  if (!response.ok) {
    const bodySummary = await extractErrorDetail(response);
    const statusLabel = response.statusText
      ? `HTTP ${response.status} ${response.statusText}`
      : `HTTP ${response.status}`;
    const detailSuffix = bodySummary ? ` — ${bodySummary}` : "";
    throw new ApiConnectionError(`${statusLabel} returned by ${endpoint}${detailSuffix}`, {
      httpStatus: response.status,
      statusText: response.statusText || null,
      endpoint,
      detailMessage: bodySummary || null,
    });
  }

  return (await response.json()) as T;
}

export async function fetchApiHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const endpoint = resolveApiUrl("/api/v1/health");
  const data = await apiRequest<unknown>("/api/v1/health", { method: "GET", signal });

  if (
    typeof data !== "object" ||
    data === null ||
    !("status" in data) ||
    !("database" in data) ||
    !("capabilities" in data)
  ) {
    throw new ApiConnectionError(`Unexpected health payload format from ${endpoint}.`, {
      httpStatus: 200,
      statusText: "OK",
      endpoint,
    });
  }

  return data as HealthResponse;
}

export async function fetchCurrentUser(): Promise<AuthSessionResponse | null> {
  try {
    const session = await apiRequest<AuthSessionResponse>("/api/v1/auth/me", { method: "GET" });
    setCsrfToken(session.csrf_token);
    return session;
  } catch (error) {
    if (error instanceof ApiConnectionError && error.httpStatus === 401) {
      setCsrfToken(null);
      return null;
    }
    throw error;
  }
}

export async function registerPatient(payload: RegisterPayload): Promise<AuthSessionResponse> {
  const session = await apiRequest<AuthSessionResponse>("/api/v1/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  setCsrfToken(session.csrf_token);
  return session;
}

export async function loginUser(payload: LoginPayload): Promise<AuthSessionResponse> {
  const session = await apiRequest<AuthSessionResponse>("/api/v1/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  setCsrfToken(session.csrf_token);
  return session;
}

export async function logoutUser(): Promise<void> {
  try {
    await apiRequest<{ status: string }>("/api/v1/auth/logout", { method: "POST" }, true);
  } finally {
    setCsrfToken(null);
  }
}

export async function listClinicians(): Promise<ClinicianSummary[]> {
  return apiRequest<ClinicianSummary[]>("/api/v1/clinicians", { method: "GET" });
}

export async function provisionClinician(payload: ProvisionClinicianPayload): Promise<UserPublic> {
  return apiRequest<UserPublic>(
    "/api/v1/admin/clinicians",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    true,
  );
}

export async function listCases(): Promise<CaseResponse[]> {
  return apiRequest<CaseResponse[]>("/api/v1/cases", { method: "GET" });
}

export async function getCase(caseId: string): Promise<CaseResponse> {
  return apiRequest<CaseResponse>(`/api/v1/cases/${caseId}`, { method: "GET" });
}

export async function createCase(payload: CreateCasePayload): Promise<CaseResponse> {
  return apiRequest<CaseResponse>(
    "/api/v1/cases",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    true,
  );
}

export async function assignClinician(caseId: string, clinicianId: string): Promise<CaseResponse> {
  return apiRequest<CaseResponse>(
    `/api/v1/cases/${caseId}/assignment`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clinician_id: clinicianId }),
    },
    true,
  );
}

export async function submitClinicianReview(
  caseId: string,
  payload: ClinicianReviewPayload,
): Promise<CaseResponse> {
  return apiRequest<CaseResponse>(
    `/api/v1/cases/${caseId}/clinician-review`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    true,
  );
}

export async function uploadCaseScan(
  caseId: string,
  params: { file: File; capturedDate?: string; notes?: string },
): Promise<ScanResponse> {
  const formData = new FormData();
  formData.append("file", params.file);
  if (params.capturedDate) {
    formData.append("captured_date", params.capturedDate);
  }
  if (params.notes) {
    formData.append("notes", params.notes);
  }
  return apiRequest<ScanResponse>(
    `/api/v1/cases/${caseId}/scans`,
    {
      method: "POST",
      body: formData,
    },
    true,
  );
}

export async function triggerScanAnalysis(scanId: string): Promise<ScanAnalysisResponse> {
  return apiRequest<ScanAnalysisResponse>(
    `/api/v1/scans/${scanId}/analyses`,
    { method: "POST" },
    true,
  );
}

export async function listScanAnalyses(scanId: string): Promise<ScanAnalysisResponse[]> {
  return apiRequest<ScanAnalysisResponse[]>(`/api/v1/scans/${scanId}/analyses`, {
    method: "GET",
  });
}

export async function reviewScanAnalysis(
  analysisId: string,
  payload: ReviewAnalysisPayload,
): Promise<ScanAnalysisResponse> {
  return apiRequest<ScanAnalysisResponse>(
    `/api/v1/analyses/${analysisId}/review`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    true,
  );
}

export async function listScanAnnotations(scanId: string): Promise<ClinicianAnnotationResponse[]> {
  return apiRequest<ClinicianAnnotationResponse[]>(`/api/v1/scans/${scanId}/annotations`, {
    method: "GET",
  });
}

export async function createScanAnnotation(
  scanId: string,
  payload: ClinicianAnnotationCreatePayload,
): Promise<ClinicianAnnotationResponse> {
  return apiRequest<ClinicianAnnotationResponse>(
    `/api/v1/scans/${scanId}/annotations`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    true,
  );
}

export async function listExerciseCatalog(): Promise<ExerciseCatalogItem[]> {
  return apiRequest<ExerciseCatalogItem[]>("/api/v1/exercises", { method: "GET" });
}

export async function listCasePlans(caseId: string): Promise<ExercisePlan[]> {
  return apiRequest<ExercisePlan[]>(`/api/v1/cases/${caseId}/plans`, { method: "GET" });
}

export async function createCasePlanDraft(
  caseId: string,
  payload: PlanCreateOrUpdatePayload,
): Promise<ExercisePlan> {
  return apiRequest<ExercisePlan>(
    `/api/v1/cases/${caseId}/plans`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    true,
  );
}

export async function prepareCasePlanDraft(caseId: string): Promise<ExercisePlan> {
  return apiRequest<ExercisePlan>(
    `/api/v1/cases/${caseId}/plans/prepare-draft`,
    { method: "POST" },
    true,
  );
}

export async function updatePlanDraft(
  planId: string,
  payload: PlanCreateOrUpdatePayload,
): Promise<ExercisePlan> {
  return apiRequest<ExercisePlan>(
    `/api/v1/plans/${planId}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    true,
  );
}

export async function approvePlan(
  planId: string,
  activateImmediately = false,
): Promise<ExercisePlan> {
  return apiRequest<ExercisePlan>(
    `/api/v1/plans/${planId}/approve`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ activate_immediately: activateImmediately }),
    },
    true,
  );
}

export async function transitionPlan(
  planId: string,
  action: "activate" | "pause" | "resume" | "complete" | "supersede",
  reason?: string,
): Promise<ExercisePlan> {
  return apiRequest<ExercisePlan>(
    `/api/v1/plans/${planId}/${action}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: action === "activate" ? undefined : JSON.stringify({ reason: reason || null }),
    },
    true,
  );
}

export async function getTodayExercises(): Promise<TodayExercisesResponse[]> {
  return apiRequest<TodayExercisesResponse[]>("/api/v1/today-exercises", { method: "GET" });
}

export async function listCasePrescriptions(caseId: string): Promise<PrescriptionResponse[]> {
  return apiRequest<PrescriptionResponse[]>(`/api/v1/cases/${caseId}/prescriptions`, {
    method: "GET",
  });
}

export async function uploadCasePrescription(
  caseId: string,
  file: File,
): Promise<PrescriptionResponse> {
  const formData = new FormData();
  formData.append("file", file);
  return apiRequest<PrescriptionResponse>(
    `/api/v1/cases/${caseId}/prescriptions/upload`,
    {
      method: "POST",
      body: formData,
    },
    true,
  );
}

export async function createManualPrescription(
  caseId: string,
  payload: PrescriptionReviewPayload,
): Promise<PrescriptionWithPlanResponse> {
  return apiRequest<PrescriptionWithPlanResponse>(
    `/api/v1/cases/${caseId}/prescriptions`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    true,
  );
}

export async function reviewUploadedPrescription(
  prescriptionId: string,
  payload: PrescriptionReviewPayload,
): Promise<PrescriptionWithPlanResponse> {
  return apiRequest<PrescriptionWithPlanResponse>(
    `/api/v1/prescriptions/${prescriptionId}/review`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    true,
  );
}

export async function startIsolatedDemo(): Promise<AuthSessionResponse & { case_id: string }> {
  const demo = await apiRequest<DemoStartResponse>("/api/v1/demo/start", { method: "POST" });
  setCsrfToken(demo.csrf_token);
  return {
    user: {
      id: demo.user_id,
      email: demo.email,
      full_name: demo.full_name,
      role: demo.role,
      timezone: demo.timezone,
      is_demo_account: demo.is_demo_account,
      is_active: true,
      created_at: new Date().toISOString(),
    },
    csrf_token: demo.csrf_token,
    expires_at: demo.expires_at,
    case_id: demo.case_id,
  };
}

export type RepComplianceStatus = "verified_within_rom" | "verified_outside_rom" | "unverified";

export interface RepEventRecord {
  id: string;
  rep_index: number;
  started_ms: number;
  ended_ms: number;
  duration_ms: number;
  peak_flexion_deg: number | null;
  peak_extension_deg: number | null;
  rom_span_deg: number | null;
  within_clinician_rom: boolean;
  compliance_status?: RepComplianceStatus;
}

export interface ClinicianFlag {
  id: string;
  case_id: string;
  session_id: string;
  flag_code: string;
  severity: "info" | "warning" | "attention";
  title: string;
  evidence_summary: string;
  policy_rule: string;
  status: "open" | "acknowledged" | "resolved";
  reviewed_by_id: string | null;
  reviewed_at: string | null;
  clinician_notes: string | null;
  created_at: string;
}

export interface ExerciseSessionRecord {
  id: string;
  case_id: string;
  patient_id: string;
  plan_id: string;
  plan_version_number: number;
  plan_exercise_id: string;
  exercise_id: string;
  exercise_slug: string;
  exercise_name: string;
  affected_side: "left" | "right";
  capture_protocol: string;
  preprocessing_version: string;
  input_source: "live_webcam" | "recorded_replay";
  is_demo_session?: boolean;
  status: "in_progress" | "completed" | "aborted";
  started_at: string;
  completed_at: string | null;
  duration_seconds: number | null;
  frame_count: number;
  valid_frame_count: number;
  dropped_frame_count: number;
  tracking_completeness_ratio: number | null;
  tracking_quality_score: number | null;
  is_valid_comparable: boolean;
  comparability_note: string | null;
  calibration_neutral_deg: number | null;
  calibration_std_deg: number | null;
  completed_reps: number;
  compliant_reps?: number;
  out_of_range_reps?: number;
  unverified_reps?: number;
  prescribed_reps: number;
  adherence_ratio: number | null;
  measured_rom_min_deg: number | null;
  measured_rom_max_deg: number | null;
  measured_rom_span_deg: number | null;
  patient_pain_score: number | null;
  patient_pain_notes: string | null;
  stopped_early: boolean;
  stop_reason: string | null;
  analysis_status: string;
  analysis_feature_version: string | null;
  movement_model_status: string;
  analyzed_at: string | null;
  rep_events: RepEventRecord[];
  flags: ClinicianFlag[];
  latest_inference_job?: MovementInferenceJobRecord | null;
  model_predictions?: MovementModelPredictionRecord[];
  created_at: string;
  updated_at: string;
}

export interface MovementModelPredictionRecord {
  id: string;
  job_id: string;
  task_name: string;
  model_name: string;
  model_version: string;
  preprocessing_version: string;
  onnx_sha256: string | null;
  status: "completed" | "failed" | "unavailable";
  predicted_label: string | null;
  class_scores: Record<string, number>;
  max_score: number | null;
  latency_ms: number | null;
  limitations: string[];
  error_message: string | null;
  created_at: string;
}

export interface MovementInferenceJobRecord {
  id: string;
  session_id: string;
  status: "queued" | "running" | "completed" | "failed" | "unavailable";
  registry_version: string | null;
  preprocessing_version: string | null;
  timeout_seconds: number;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  predictions: MovementModelPredictionRecord[];
}

export interface TrendBaselineSummary {
  session_ids: string[];
  session_count: number;
  mean_rom_span_deg: number;
  mean_rom_min_deg: number | null;
  mean_rom_max_deg: number | null;
  mean_pain_score: number;
  mean_adherence_ratio: number;
}

export interface TrendMeasurementChange {
  latest_session_id: string;
  rom_span_change_deg: number;
  pain_score_change: number;
  adherence_ratio_change: number;
  rom_uncertainty_deg: number;
  descriptive_rom_change:
    "within_measurement_uncertainty" | "measured_rom_increase" | "measured_rom_decrease";
  change_rule_explanation: string;
}

export interface CaseFunctionalTrendResponse {
  case_id: string;
  case_title: string;
  exercise_id: string | null;
  exercise_name: string | null;
  affected_side: string;
  capture_protocol: string;
  total_completed_sessions: number;
  comparable_session_count: number;
  excluded_session_count: number;
  baseline_required_sessions: number;
  baseline_status: "established" | "insufficient_baseline_data";
  baseline: TrendBaselineSummary | null;
  latest_change: TrendMeasurementChange | null;
  comparable_sessions: ExerciseSessionRecord[];
  excluded_sessions: ExerciseSessionRecord[];
  open_flags_count: number;
  clinical_notice: string;
  outcome_forecasting_status: "unavailable";
}

export interface CreateSessionPayload {
  case_id: string;
  plan_id: string;
  plan_version_number?: number;
  plan_exercise_id: string;
  exercise_id?: string;
  affected_side: "left" | "right";
  capture_protocol: "side_on_sagittal_v1";
  input_source: "live_webcam" | "recorded_replay";
  idempotency_key?: string;
}

export interface SequenceLandmarkPointPayload {
  x: number;
  y: number;
  z?: number;
  visibility?: number;
  presence?: number;
}

export interface UploadSequencePayload {
  capture_protocol: "side_on_sagittal_v1";
  preprocessing_version: "wrist_sagittal_iso_v1";
  angle_unit: "degrees";
  coordinate_convention: "isotropic_normalized_image_xy";
  frame_width_px: number;
  frame_height_px: number;
  input_mirrored: boolean;
  neutral_baseline_deg: number | null;
  timestamps_ms: number[];
  valid_mask: boolean[];
  pose_landmarks: Array<SequenceLandmarkPointPayload[] | null>;
  hand_landmarks_list: Array<SequenceLandmarkPointPayload[][]>;
}

export interface CompleteSessionPayload {
  completed_reps: number;
  measured_rom_min_deg: number | null;
  measured_rom_max_deg: number | null;
  calibration_neutral_deg: number | null;
  calibration_std_deg: number | null;
  patient_pain_score: number;
  patient_pain_notes: string | null;
  stopped_early: boolean;
  stop_reason: string | null;
  rep_events: Array<{
    rep_index: number;
    started_ms: number;
    ended_ms: number;
    peak_flexion_deg: number | null;
    peak_extension_deg: number | null;
    within_clinician_rom: boolean;
  }>;
}

export async function createExerciseSession(
  payload: CreateSessionPayload,
): Promise<ExerciseSessionRecord> {
  return apiRequest<ExerciseSessionRecord>(
    "/api/v1/sessions",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    true,
  );
}

export async function uploadSessionSequence(
  sessionId: string,
  payload: UploadSequencePayload,
): Promise<ExerciseSessionRecord> {
  return apiRequest<ExerciseSessionRecord>(
    `/api/v1/sessions/${sessionId}/sequence`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    true,
  );
}

export async function completeExerciseSession(
  sessionId: string,
  payload: CompleteSessionPayload,
): Promise<ExerciseSessionRecord> {
  return apiRequest<ExerciseSessionRecord>(
    `/api/v1/sessions/${sessionId}/complete`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    true,
  );
}

export async function analyzeExerciseSession(sessionId: string): Promise<ExerciseSessionRecord> {
  return apiRequest<ExerciseSessionRecord>(
    `/api/v1/sessions/${sessionId}/analyze`,
    { method: "POST" },
    true,
  );
}

export async function listCaseSessions(caseId: string): Promise<ExerciseSessionRecord[]> {
  return apiRequest<ExerciseSessionRecord[]>(`/api/v1/cases/${caseId}/sessions`, {
    method: "GET",
  });
}

export async function getCaseTrend(
  caseId: string,
  params?: { exerciseId?: string; affectedSide?: string },
): Promise<CaseFunctionalTrendResponse> {
  const qs = new URLSearchParams();
  if (params?.exerciseId) {
    qs.set("exercise_id", params.exerciseId);
  }
  if (params?.affectedSide) {
    qs.set("affected_side", params.affectedSide);
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<CaseFunctionalTrendResponse>(`/api/v1/cases/${caseId}/trend${suffix}`, {
    method: "GET",
  });
}

export async function listCaseFlags(caseId: string): Promise<ClinicianFlag[]> {
  return apiRequest<ClinicianFlag[]>(`/api/v1/cases/${caseId}/flags`, { method: "GET" });
}

export async function reviewClinicianFlag(
  flagId: string,
  payload: { status: "acknowledged" | "resolved"; clinician_notes?: string | null },
): Promise<ClinicianFlag> {
  return apiRequest<ClinicianFlag>(
    `/api/v1/flags/${flagId}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    true,
  );
}

export async function triggerSessionInference(
  sessionId: string,
  idempotencyKey?: string,
): Promise<MovementInferenceJobRecord> {
  return apiRequest<MovementInferenceJobRecord>(
    `/api/v1/sessions/${sessionId}/inference`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(idempotencyKey ? { idempotency_key: idempotencyKey } : {}),
    },
    true,
  );
}

export async function listSessionInferenceJobs(
  sessionId: string,
): Promise<MovementInferenceJobRecord[]> {
  return apiRequest<MovementInferenceJobRecord[]>(`/api/v1/sessions/${sessionId}/inference`, {
    method: "GET",
  });
}

export interface ComparisonModelEntry {
  model_name: string;
  task_name: string;
  sample_count: number | null;
  subject_count: number | null;
  accuracy: number | null;
  balanced_accuracy: number | null;
  macro_f1: number | null;
  weighted_f1: number | null;
  ece: number | null;
  macro_f1_ci95: number[] | null;
  macro_ovr_auc: number | null;
  confusion_matrix: number[][] | null;
  per_class: Record<string, unknown> | null;
  onnx_parity_max_abs_diff: number | null;
  onnx_parity_passed: boolean | null;
  observed_mean_latency_ms: number | null;
  observed_prediction_count: number;
  limitations: string[];
}

export interface ComparisonTaskSummary {
  task_name: string;
  status: "evaluated" | "unavailable";
  reason: string | null;
  classes: string[];
  num_folds: number | null;
  models: ComparisonModelEntry[];
}

export interface XrayBaselineSummary {
  status: "evaluated" | "unavailable";
  model_id: string | null;
  task_name: string | null;
  localization_status: "unavailable";
  preprocessing_version: string | null;
  subject_independent: boolean | null;
  test_accuracy: number | null;
  test_macro_f1: number | null;
  test_ece: number | null;
  sample_counts: Record<string, number> | null;
  limitations: string[];
}

export interface ModelsComparisonResponse {
  movement_pipeline_status: "evaluated" | "blocked" | "unavailable";
  movement_serving_status: "available" | "unavailable";
  movement_serving_reason: string | null;
  blocked_reason: string | null;
  pipeline_version: string | null;
  preprocessing_version: string | null;
  evaluation_protocol: string | null;
  seed: number | null;
  dataset_summary: Record<string, unknown> | null;
  tasks: Record<string, ComparisonTaskSummary>;
  xray_baseline: XrayBaselineSummary;
  outcome_forecasting: {
    status: "unavailable";
    reason: string;
  };
  separation_notice: string;
}

export async function getModelsComparison(): Promise<ModelsComparisonResponse> {
  return apiRequest<ModelsComparisonResponse>("/api/v1/models/comparison", { method: "GET" });
}

export async function deleteCase(caseId: string): Promise<{ status: string; case_id: string }> {
  return apiRequest<{ status: string; case_id: string }>(
    `/api/v1/cases/${caseId}`,
    { method: "DELETE" },
    true,
  );
}

export async function deleteScan(scanId: string): Promise<{ status: string; scan_id: string }> {
  return apiRequest<{ status: string; scan_id: string }>(
    `/api/v1/scans/${scanId}`,
    { method: "DELETE" },
    true,
  );
}

export async function deleteSession(
  sessionId: string,
): Promise<{ status: string; session_id: string }> {
  return apiRequest<{ status: string; session_id: string }>(
    `/api/v1/sessions/${sessionId}`,
    { method: "DELETE" },
    true,
  );
}
