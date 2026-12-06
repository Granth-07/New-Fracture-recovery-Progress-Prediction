from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.timezone import DEFAULT_TIMEZONE
from app.models.case import AuditEvent, ScanAnalysis, WristCase
from app.models.plan import Exercise, ExercisePlan, PlanExercise, RehabilitationPrescription
from app.models.user import User
from app.schemas.plan import (
    EducationalResourceItem,
    PrescribedExerciseEntryInput,
    PrescribedExerciseEntryResponse,
    PrescriptionResponse,
    PrescriptionReviewRequest,
    PrescriptionSourceReference,
    PrescriptionSummary,
)
from app.services.plans import _next_plan_version, ensure_exercise_catalog, load_plan_or_404
from app.services.storage import ExtractedDocumentPage

CATALOG_MAPPING_VERSION = "wrist_catalog_map_v1"

_STRENGTHENING_TERMS = (
    "dumbbell",
    "resistance band",
    "theraband",
    "weighted",
    "weight bearing",
    "weight-bearing",
    "weights",
    "strengthen",
    "grip strength",
    "putty",
    "wrist curl",
    "progressive loading",
)

_CONDITIONAL_BLOCKER_PATTERNS = (
    r"\bafter cast removal\b",
    r"\buntil cast removal\b",
    r"\bonce cast is removed\b",
    r"\bafter pin removal\b",
    r"\bpending .*follow[- ]?up\b",
    r"\bafter .*follow[- ]?up\b",
    r"\bonly after .*clearance\b",
    r"\bawait .*clearance\b",
    r"\bwait until\b",
    r"\bnot cleared\b",
)

_IMMOBILIZATION_BLOCKER_PATTERNS = (
    r"\bstrict immobilization\b",
    r"\bimmobilized in (a )?(cast|splint)\b",
    r"\bdo not move (the )?wrist\b",
    r"\bno wrist (movement|motion)\b",
    r"\bkeep immobilized\b",
    r"\bavoid all wrist motion\b",
)

_RADIOLOGY_INDICATORS = (
    "radiograph",
    "x-ray report",
    "radiology report",
    "impression:",
    "x-ray findings",
    "cortical disruption",
    "dorsal angulation",
    "intra-articular extension",
)


@dataclass(frozen=True)
class MappingResult:
    catalog_exercise_id: str | None
    exercise_slug: str | None
    exercise_name: str | None
    tracking_support_status: str | None
    mapping_status: str  # mapped | ambiguous | unmapped_excluded
    mapping_reason: str


def map_prescribed_exercise_name(
    raw_name: str,
    catalog_by_slug: dict[str, Exercise],
    requested_catalog_id: str | None = None,
) -> MappingResult:
    """Deterministically map a prescribed exercise name to the catalog using wrist_catalog_map_v1.

    Strengthening/loaded regimens and unknown descriptions are never mapped or substituted.
    """
    cleaned = raw_name.strip()
    norm = re.sub(r"[^a-z0-9\s]+", " ", cleaned.lower())
    norm = re.sub(r"\s+", " ", norm).strip()

    for term in _STRENGTHENING_TERMS:
        if term in norm:
            return MappingResult(
                catalog_exercise_id=None,
                exercise_slug=None,
                exercise_name=None,
                tracking_support_status=None,
                mapping_status="unmapped_excluded",
                mapping_reason=(
                    f"Strengthening or loaded instruction ('{term}') is excluded from automated "
                    "mapping in wrist_catalog_map_v1."
                ),
            )

    matched_slug: str | None = None
    reason = ""

    if ("flexion" in norm and "extension" in norm) and (
        "wrist" in norm or "sagittal" in norm or "aarom" in norm or "active" in norm
    ):
        matched_slug = "wrist_flexion_extension"
        reason = "Matched wrist flexion/extension pattern in wrist_catalog_map_v1."
    elif "radial" in norm and "ulnar" in norm:
        matched_slug = "wrist_radial_ulnar_deviation"
        reason = "Matched wrist radial/ulnar deviation pattern in wrist_catalog_map_v1."
    elif "pronation" in norm and "supination" in norm:
        matched_slug = "wrist_pronation_supination"
        reason = "Matched forearm pronation/supination pattern in wrist_catalog_map_v1."
    elif "tendon" in norm and "glid" in norm:
        matched_slug = "tendon_gliding_gentle"
        reason = "Matched gentle tendon gliding pattern in wrist_catalog_map_v1."
    elif requested_catalog_id:
        explicit_ex = next(
            (ex for ex in catalog_by_slug.values() if ex.id == requested_catalog_id),
            None,
        )
        if explicit_ex is not None and not norm:
            matched_slug = explicit_ex.slug
            reason = "Selected directly from supported catalog during patient review."
        elif explicit_ex is not None and explicit_ex.slug in {
            "wrist_flexion_extension",
            "wrist_radial_ulnar_deviation",
            "wrist_pronation_supination",
            "tendon_gliding_gentle",
        }:
            # Allow reviewed selection when raw_name mentions compatible core terms,
            # while still rejecting unrelated/contradictory text.
            core_tokens = {
                "wrist_flexion_extension": ("flexion", "extension", "wrist"),
                "wrist_radial_ulnar_deviation": ("radial", "ulnar", "deviation"),
                "wrist_pronation_supination": ("pronation", "supination", "forearm"),
                "tendon_gliding_gentle": ("tendon", "glid", "finger"),
            }[explicit_ex.slug]
            if any(tok in norm for tok in core_tokens):
                matched_slug = explicit_ex.slug
                reason = "Confirmed against catalog selection during review."

    if matched_slug and matched_slug in catalog_by_slug:
        ex = catalog_by_slug[matched_slug]
        return MappingResult(
            catalog_exercise_id=ex.id,
            exercise_slug=ex.slug,
            exercise_name=ex.name,
            tracking_support_status=ex.tracking_support_status,
            mapping_status="mapped",
            mapping_reason=reason,
        )

    return MappingResult(
        catalog_exercise_id=None,
        exercise_slug=None,
        exercise_name=None,
        tracking_support_status=None,
        mapping_status="unmapped_excluded",
        mapping_reason=(
            "Exercise name did not deterministically match a wrist catalog entry in "
            f"{CATALOG_MAPPING_VERSION}; automated substitution is disabled."
        ),
    )


def _parse_date_str(token: str) -> date | None:
    token = token.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(token, fmt).date()
        except ValueError:
            continue
    return None


def extract_prescription_fields_from_pages(
    pages: tuple[ExtractedDocumentPage, ...],
    catalog_by_slug: dict[str, Exercise],
) -> dict:
    """Parse untrusted document text deterministically, preserving page/snippet provenance.

    Does not invent missing values or treat X-ray findings as movement clearance.
    """
    full_text = "\n".join(f"[Page {p.page_number}]\n{p.text}" for p in pages).strip()
    lower_full = full_text.lower()

    source_refs: list[dict] = []
    prescribing_professional: str | None = None
    prescription_date: date | None = None
    start_date: date | None = None
    end_date: date | None = None
    review_date: date | None = None
    prescribed_side: str | None = None
    found_sides: set[str] = set()
    permitted_min: float | None = None
    permitted_max: float | None = None
    restrictions: str | None = None
    stop_instructions: str | None = None
    start_condition: str | None = None
    immobilization_status: str | None = None
    extracted_exercises: list[dict] = []
    notes_list: list[str] = []

    def add_ref(field: str, value: str, page: int, snippet: str) -> None:
        source_refs.append(
            {
                "field": field,
                "extracted_value": value[:200],
                "page": page,
                "line_snippet": snippet[:220],
            }
        )

    for page in pages:
        for raw_line in page.text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            low = line.lower()

            if prescribing_professional is None:
                m_doc = re.search(
                    r"(?:prescribing\s+(?:doctor|clinician|physician|therapist|professional)|prescribed\s+by|doctor|physician|clinician|therapist)\s*:\s*(.+)$",
                    line,
                    flags=re.IGNORECASE,
                )
                if m_doc:
                    val = m_doc.group(1).strip(" .")
                    if val:
                        prescribing_professional = val[:150]
                        add_ref(
                            "prescribing_professional",
                            prescribing_professional,
                            page.page_number,
                            line,
                        )

            if prescription_date is None:
                m_pdate = re.search(
                    r"(?:prescription\s*date|date\s*of\s*prescription|date)\s*:\s*(\d{4}-\d{2}-\d{2}|\d{2}[/-]\d{2}[/-]\d{4})",
                    line,
                    flags=re.IGNORECASE,
                )
                if m_pdate:
                    parsed = _parse_date_str(m_pdate.group(1))
                    if parsed:
                        prescription_date = parsed
                        add_ref("prescription_date", parsed.isoformat(), page.page_number, line)

            if start_date is None:
                m_sdate = re.search(
                    r"(?:start\s*date|effective\s*start)\s*:\s*(\d{4}-\d{2}-\d{2}|\d{2}[/-]\d{2}[/-]\d{4})",
                    line,
                    flags=re.IGNORECASE,
                )
                if m_sdate:
                    parsed = _parse_date_str(m_sdate.group(1))
                    if parsed:
                        start_date = parsed
                        add_ref("start_date", parsed.isoformat(), page.page_number, line)

            if end_date is None:
                m_edate = re.search(
                    r"(?:end\s*date|effective\s*end|until)\s*:\s*(\d{4}-\d{2}-\d{2}|\d{2}[/-]\d{2}[/-]\d{4})",
                    line,
                    flags=re.IGNORECASE,
                )
                if m_edate:
                    parsed = _parse_date_str(m_edate.group(1))
                    if parsed:
                        end_date = parsed
                        add_ref("end_date", parsed.isoformat(), page.page_number, line)

            if review_date is None:
                m_rdate = re.search(
                    r"(?:review\s*date|follow[- ]?up\s*date)\s*:\s*"
                    r"(\d{4}-\d{2}-\d{2}|\d{2}[/-]\d{2}[/-]\d{4})",
                    line,
                    flags=re.IGNORECASE,
                )
                if m_rdate:
                    parsed = _parse_date_str(m_rdate.group(1))
                    if parsed:
                        review_date = parsed
                        add_ref("review_date", parsed.isoformat(), page.page_number, line)

            if re.search(r"\bleft\s+wrist\b|\bside\s*:\s*left\b", low):
                found_sides.add("left")
                add_ref("prescribed_side", "left", page.page_number, line)
            if re.search(r"\bright\s+wrist\b|\bside\s*:\s*right\b", low):
                found_sides.add("right")
                add_ref("prescribed_side", "right", page.page_number, line)
            if re.search(r"\bbilateral\s+wrist|\bside\s*:\s*bilateral\b", low):
                found_sides.add("bilateral")
                add_ref("prescribed_side", "bilateral", page.page_number, line)

            if permitted_min is None and permitted_max is None:
                m_rom = re.search(
                    r"(?:permitted\s*rom|rom\s*range|range\s*of\s*motion|rom)\s*:\s*([+-]?\d+(?:\.\d+)?)\s*(?:deg|°)?\s*(?:to|\.\.)\s*([+-]?\d+(?:\.\d+)?)",
                    line,
                    flags=re.IGNORECASE,
                )
                if m_rom:
                    v1 = float(m_rom.group(1))
                    v2 = float(m_rom.group(2))
                    permitted_min, permitted_max = (min(v1, v2), max(v1, v2))
                    add_ref(
                        "permitted_rom",
                        f"{permitted_min} to {permitted_max} deg",
                        page.page_number,
                        line,
                    )

            if restrictions is None:
                m_rest = re.search(
                    r"(?:restrictions|precautions|loading\s*restrictions)\s*:\s*(.+)$",
                    line,
                    flags=re.IGNORECASE,
                )
                if m_rest:
                    restrictions = m_rest.group(1).strip()
                    add_ref("restrictions", restrictions, page.page_number, line)

            if stop_instructions is None:
                m_stop = re.search(
                    r"(?:stop\s*instructions|stop\s*if)\s*:\s*(.+)$",
                    line,
                    flags=re.IGNORECASE,
                )
                if m_stop:
                    stop_instructions = m_stop.group(1).strip()
                    add_ref("stop_instructions", stop_instructions, page.page_number, line)

            if immobilization_status is None:
                m_immob = re.search(
                    r"(?:immobilization|splint|cast)\s*:\s*(.+)$",
                    line,
                    flags=re.IGNORECASE,
                )
                if m_immob:
                    immobilization_status = m_immob.group(1).strip()
                    add_ref("immobilization_status", immobilization_status, page.page_number, line)

            for pat in _CONDITIONAL_BLOCKER_PATTERNS:
                if re.search(pat, low):
                    start_condition = line
                    add_ref("start_condition", line, page.page_number, line)
                    break

            for pat in _IMMOBILIZATION_BLOCKER_PATTERNS:
                if re.search(pat, low):
                    immobilization_status = line
                    add_ref("immobilization_status", line, page.page_number, line)
                    break

            # Exercise line parsing: explicit exercise prefix or known movement mention + dosage
            is_ex_line = bool(
                re.match(r"^(?:exercise\s*\d*\s*:|-\s*|\*\s*|\d+[.)]\s*)", low)
                or any(
                    kw in low
                    for kw in (
                        "flexion",
                        "radial",
                        "pronation",
                        "tendon",
                        "dumbbell",
                        "resistance",
                        "strengthen",
                    )
                )
            )
            if (
                is_ex_line
                and ":" not in low.split(" ")[0].rstrip(":")
                or low.startswith("exercise")
            ):
                cleaned_ex = re.sub(
                    r"^(?:exercise\s*\d*\s*:|-\s*|\*\s*|\d+[.)]\s*)", "", line, flags=re.IGNORECASE
                ).strip()
                # Extract name segment before dosage delimiters
                name_part = re.split(
                    r"[:;|]|\b\d+\s*sets?\b|\b\d+\s*reps?\b",
                    cleaned_ex,
                    maxsplit=1,
                    flags=re.IGNORECASE,
                )[0].strip(" -")
                if len(name_part) >= 4 and not any(
                    pref in name_part.lower()
                    for pref in (
                        "restriction",
                        "stop",
                        "date",
                        "doctor",
                        "physician",
                        "impression",
                        "findings",
                        "radiograph",
                        "diagnosis",
                        "immobilization",
                    )
                ):
                    m_sets = re.search(r"(\d+)\s*sets?", cleaned_ex, flags=re.IGNORECASE)
                    m_reps = re.search(
                        r"(\d+)\s*(?:reps?|repetitions?)", cleaned_ex, flags=re.IGNORECASE
                    )
                    m_hold = re.search(
                        r"hold\s*(\d+)\s*(?:s|sec|seconds?)", cleaned_ex, flags=re.IGNORECASE
                    )
                    m_freq = re.search(
                        r"(\d+)\s*(?:x|times)\s*(?:/|per\s*)day", cleaned_ex, flags=re.IGNORECASE
                    )
                    freq_val = (
                        int(m_freq.group(1))
                        if m_freq
                        else (1 if "once daily" in low else (2 if "twice daily" in low else None))
                    )
                    mapping = map_prescribed_exercise_name(name_part, catalog_by_slug)
                    extracted_exercises.append(
                        {
                            "raw_name": name_part[:200],
                            "catalog_exercise_id": mapping.catalog_exercise_id,
                            "exercise_slug": mapping.exercise_slug,
                            "exercise_name": mapping.exercise_name,
                            "tracking_support_status": mapping.tracking_support_status,
                            "mapping_status": mapping.mapping_status,
                            "mapping_reason": mapping.mapping_reason,
                            "sets": int(m_sets.group(1)) if m_sets else None,
                            "reps_per_set": int(m_reps.group(1)) if m_reps else None,
                            "hold_seconds": int(m_hold.group(1)) if m_hold else None,
                            "frequency_per_day": freq_val,
                            "target_rom_deg": None,
                            "notes": None,
                        }
                    )
                    add_ref("exercise", name_part, page.page_number, line)

    if len(found_sides) > 1:
        prescribed_side = "unknown"
        notes_list.append("Conflicting wrist side mentions found in uploaded document.")
    elif len(found_sides) == 1:
        prescribed_side = next(iter(found_sides))

    has_radiology_markers = any(ind in lower_full for ind in _RADIOLOGY_INDICATORS)
    has_rehab_directive = bool(extracted_exercises) or any(
        kw in lower_full
        for kw in ("exercise", "physiotherapy", "rehab", "reps", "sets", "permitted rom")
    )

    if immobilization_status and any(
        re.search(pat, immobilization_status.lower()) for pat in _IMMOBILIZATION_BLOCKER_PATTERNS
    ):
        clearance_status = "immobilized_no_movement"
        doc_classification = "rehabilitation_prescription"
    elif start_condition:
        clearance_status = "conditional_unmet"
        doc_classification = "rehabilitation_prescription"
    elif has_radiology_markers and not extracted_exercises:
        clearance_status = "unclear"
        doc_classification = "xray_report_only"
    elif extracted_exercises and (
        "cleared" in lower_full
        or "begin" in lower_full
        or "start" in lower_full
        or start_date is not None
    ):
        clearance_status = "cleared_to_start"
        doc_classification = "rehabilitation_prescription"
    elif has_rehab_directive:
        clearance_status = "unclear"
        doc_classification = "rehabilitation_prescription"
    else:
        clearance_status = "unclear"
        doc_classification = "unclear"

    return {
        "raw_extracted_text": full_text[:20000] if full_text else None,
        "document_classification": doc_classification,
        "prescribing_professional": prescribing_professional,
        "prescription_date": prescription_date.isoformat() if prescription_date else None,
        "prescribed_side": prescribed_side,
        "clearance_status": clearance_status,
        "start_date": start_date.isoformat() if start_date else None,
        "end_date": end_date.isoformat() if end_date else None,
        "review_date": review_date.isoformat() if review_date else None,
        "start_condition": start_condition,
        "immobilization_status": immobilization_status,
        "permitted_rom_min_deg": permitted_min,
        "permitted_rom_max_deg": permitted_max,
        "restrictions": restrictions,
        "stop_instructions": stop_instructions,
        "exercises": extracted_exercises,
        "source_references": source_refs,
        "notes": notes_list,
    }


def evaluate_prescription_readiness(
    case: WristCase,
    *,
    document_classification: str,
    prescribing_professional: str | None,
    prescription_date: date | None,
    prescribed_side: str | None,
    clearance_status: str,
    start_date: date | None,
    end_date: date | None,
    review_date: date | None,
    start_condition: str | None,
    immobilization_status: str | None,
    permitted_rom_min_deg: float | None,
    permitted_rom_max_deg: float | None,
    restrictions: str | None,
    stop_instructions: str | None,
    exercises: list[dict],
) -> list[str]:
    """Return a list of clarification/blocking reasons. Empty list => ready to organize."""
    reasons: list[str] = []

    if document_classification == "xray_report_only":
        reasons.append(
            "Uploaded document appears to be an X-ray or diagnostic fracture report without a "
            "rehabilitation exercise prescription. An X-ray report alone cannot authorize movement."
        )

    if not prescribing_professional:
        reasons.append("Prescribing professional (doctor or therapist name) is missing.")
    if prescription_date is None:
        reasons.append("Prescription date is missing.")

    if clearance_status == "immobilized_no_movement":
        reasons.append(
            "Prescription indicates wrist immobilization / no movement. Exercises remain locked "
            "until your prescribing doctor clears active motion."
        )
    elif clearance_status == "conditional_unmet":
        cond_detail = f" ({start_condition})" if start_condition else ""
        reasons.append(
            f"Prescription contains an unmet start condition{cond_detail}. Obtain and record "
            "updated clearance before starting."
        )
    elif clearance_status != "cleared_to_start":
        reasons.append(
            "Clearance to begin active exercises is unclear. Confirm start clearance or enter "
            "doctor's start conditions."
        )

    # Check contradicting immobilization text even if clearance was selected
    combined_restriction_text = " ".join(
        filter(None, [restrictions or "", immobilization_status or ""])
    ).lower()
    for pat in _IMMOBILIZATION_BLOCKER_PATTERNS:
        if re.search(pat, combined_restriction_text):
            reasons.append(
                "Recorded restrictions/immobilization prohibit wrist movement, conflicting with "
                "starting active exercises."
            )
            break

    if not prescribed_side or prescribed_side == "unknown":
        reasons.append("Affected wrist side in prescription is missing or unclear.")
    elif (
        case.affected_side in {"left", "right"}
        and prescribed_side in {"left", "right"}
        and case.affected_side != prescribed_side
    ):
        reasons.append(
            f"Side conflict: prescription specifies '{prescribed_side}' wrist, while the wrist "
            f"case specifies '{case.affected_side}'."
        )

    if start_date is None:
        reasons.append("Effective start date is missing.")
    else:
        if end_date is not None and end_date < start_date:
            reasons.append("Date conflict: effective end date cannot be earlier than start date.")
        if prescription_date is not None and start_date < prescription_date:
            reasons.append(
                "Date conflict: effective start date cannot precede the prescription date."
            )
        if review_date is not None and review_date < start_date:
            reasons.append("Date conflict: review date cannot precede effective start date.")

    if not stop_instructions:
        reasons.append("Stop instructions (when to stop and contact your doctor) are missing.")

    if (
        permitted_rom_min_deg is not None
        and permitted_rom_max_deg is not None
        and permitted_rom_min_deg >= permitted_rom_max_deg
    ):
        reasons.append(
            "Permitted ROM bounds conflict: minimum angle must be strictly less than maximum angle."
        )

    if not exercises:
        reasons.append("At least one explicitly prescribed wrist exercise is required.")
    else:
        for idx, item in enumerate(exercises, start=1):
            raw_label = item.get("raw_name") or f"Item #{idx}"
            if item.get("mapping_status") != "mapped" or not item.get("catalog_exercise_id"):
                reasons.append(
                    f"Exercise '{raw_label}' cannot be deterministically mapped: "
                    f"{item.get('mapping_reason', 'Requires clarification.')}"
                )
            if not item.get("sets") or int(item["sets"]) < 1:
                reasons.append(f"Prescribed sets are missing for '{raw_label}'.")
            if not item.get("reps_per_set") or int(item["reps_per_set"]) < 1:
                reasons.append(f"Prescribed repetitions per set are missing for '{raw_label}'.")
            if not item.get("frequency_per_day") or int(item["frequency_per_day"]) < 1:
                reasons.append(f"Prescribed daily frequency is missing for '{raw_label}'.")
            target_rom = item.get("target_rom_deg")
            if (
                target_rom is not None
                and permitted_rom_max_deg is not None
                and target_rom > permitted_rom_max_deg
            ):
                reasons.append(
                    f"Target ROM ({target_rom}°) for '{raw_label}' exceeds permitted maximum ROM "
                    f"({permitted_rom_max_deg}°)."
                )

    return reasons


def build_educational_context_for_case(
    db: Session, case: WristCase
) -> list[EducationalResourceItem]:
    """Provide strictly educational reading organized by imaging context, never prescriptions."""
    analyses = db.scalars(
        select(ScanAnalysis)
        .where(ScanAnalysis.case_id == case.id, ScanAnalysis.status == "completed")
        .order_by(ScanAnalysis.created_at.desc())
    ).all()
    latest_label = analyses[0].predicted_label if analyses else None

    items = [
        EducationalResourceItem(
            topic="Imaging findings vs. movement clearance",
            summary=(
                "An X-ray or radiology summary shows bone alignment context at one point in time. "
                "Webcam tracking measures wrist motion (function), not bone union or healing."
            ),
            source_basis="Application educational reference",
            disclaimer="Educational information only — does not prescribe exercises or ROM limits.",
        )
    ]

    basis_parts: list[str] = []
    if case.clinician_confirmed_diagnosis:
        basis_parts.append(f"Recorded diagnosis context: {case.clinician_confirmed_diagnosis}")
    if latest_label:
        basis_parts.append(f"Experimental X-ray category output: {latest_label} (unvalidated)")

    if latest_label or case.clinician_confirmed_diagnosis:
        items.append(
            EducationalResourceItem(
                topic="Questions to confirm with your treating doctor or physiotherapist",
                summary=(
                    "Ask which specific wrist movements are allowed right now, when cast or splint "
                    "immobilization ends, how many sets and repetitions to perform per day, and "
                    "what symptoms require stopping immediately."
                ),
                source_basis=" · ".join(basis_parts),
                disclaimer=(
                    "Educational checklist only — exercises require your doctor's instructions."
                ),
            )
        )
    return items


def _normalize_exercise_inputs(
    entries: list[PrescribedExerciseEntryInput],
    catalog_by_slug: dict[str, Exercise],
) -> list[dict]:
    normalized: list[dict] = []
    for entry in entries:
        mapping = map_prescribed_exercise_name(
            entry.raw_name,
            catalog_by_slug,
            requested_catalog_id=entry.catalog_exercise_id,
        )
        normalized.append(
            {
                "raw_name": entry.raw_name,
                "catalog_exercise_id": mapping.catalog_exercise_id,
                "exercise_slug": mapping.exercise_slug,
                "exercise_name": mapping.exercise_name,
                "tracking_support_status": mapping.tracking_support_status,
                "mapping_status": mapping.mapping_status,
                "mapping_reason": mapping.mapping_reason,
                "sets": entry.sets,
                "reps_per_set": entry.reps_per_set,
                "hold_seconds": entry.hold_seconds,
                "frequency_per_day": entry.frequency_per_day,
                "target_rom_deg": entry.target_rom_deg,
                "notes": entry.notes,
            }
        )
    return normalized


def serialize_prescription(db: Session, rx: RehabilitationPrescription) -> PrescriptionResponse:
    orig = json.loads(rx.original_extracted_json) if rx.original_extracted_json else None
    refs_raw = json.loads(rx.source_references_json) if rx.source_references_json else []
    exs_raw = json.loads(rx.prescribed_exercises_json) if rx.prescribed_exercises_json else []
    reasons = (
        json.loads(rx.clarification_needed_reasons_json)
        if rx.clarification_needed_reasons_json
        else []
    )

    linked_plan = db.scalar(
        select(ExercisePlan)
        .where(ExercisePlan.prescription_id == rx.id)
        .order_by(ExercisePlan.version_number.desc())
    )

    doc_url = f"/api/v1/prescriptions/{rx.id}/document" if rx.document_rel_path else None
    return PrescriptionResponse(
        id=rx.id,
        case_id=rx.case_id,
        uploaded_by_id=rx.uploaded_by_id,
        source_kind=rx.source_kind,
        source_verification_status=rx.source_verification_status,  # type: ignore[arg-type]
        original_filename=rx.original_filename,
        mime_type=rx.mime_type,
        file_size_bytes=rx.file_size_bytes,
        document_url=doc_url,
        extraction_status=rx.extraction_status,
        document_classification=rx.document_classification,  # type: ignore[arg-type]
        raw_extracted_text=rx.raw_extracted_text,
        original_extracted_fields=orig,
        source_references=[PrescriptionSourceReference.model_validate(r) for r in refs_raw],
        extraction_notes=rx.extraction_notes,
        prescribing_professional=rx.prescribing_professional,
        prescription_date=rx.prescription_date,
        prescribed_side=rx.prescribed_side,
        clearance_status=rx.clearance_status,  # type: ignore[arg-type]
        start_date=rx.start_date,
        end_date=rx.end_date,
        review_date=rx.review_date,
        start_condition=rx.start_condition,
        immobilization_status=rx.immobilization_status,
        permitted_rom_min_deg=rx.permitted_rom_min_deg,
        permitted_rom_max_deg=rx.permitted_rom_max_deg,
        restrictions=rx.restrictions,
        stop_instructions=rx.stop_instructions,
        exercises=[PrescribedExerciseEntryResponse.model_validate(e) for e in exs_raw],
        clarification_needed_reasons=[str(x) for x in reasons],
        catalog_mapping_version=rx.catalog_mapping_version,
        reviewed_by_user_id=rx.reviewed_by_user_id,
        reviewed_by_name=rx.reviewed_by_name,
        reviewed_at=rx.reviewed_at,
        is_demo_sample=rx.is_demo_sample,
        plan_id=linked_plan.id if linked_plan else None,
        plan_status=linked_plan.status if linked_plan else None,  # type: ignore[arg-type]
        created_at=rx.created_at,
        updated_at=rx.updated_at,
    )


def to_prescription_summary(rx: RehabilitationPrescription) -> PrescriptionSummary:
    return PrescriptionSummary(
        id=rx.id,
        source_kind=rx.source_kind,
        source_verification_status=rx.source_verification_status,  # type: ignore[arg-type]
        prescribing_professional=rx.prescribing_professional,
        prescription_date=rx.prescription_date,
        prescribed_side=rx.prescribed_side,
        clearance_status=rx.clearance_status,  # type: ignore[arg-type]
        document_classification=rx.document_classification,  # type: ignore[arg-type]
        original_filename=rx.original_filename,
        document_url=f"/api/v1/prescriptions/{rx.id}/document" if rx.document_rel_path else None,
        reviewed_by_name=rx.reviewed_by_name,
        reviewed_at=rx.reviewed_at,
        catalog_mapping_version=rx.catalog_mapping_version,
        is_demo_sample=rx.is_demo_sample,
    )


def organize_plan_from_prescription(
    db: Session,
    case: WristCase,
    rx: RehabilitationPrescription,
    actor: User,
    *,
    schedule_timezone: str | None = None,
) -> ExercisePlan:
    """Deterministically prepare a patient plan from reviewed prescription instructions.

    Never sets approved_by_id or falsely marks clinician verification.
    """
    catalog = ensure_exercise_catalog(db)
    catalog_by_id = {ex.id: ex for ex in catalog}
    exs_raw: list[dict] = json.loads(rx.prescribed_exercises_json or "[]")
    reasons: list[str] = json.loads(rx.clarification_needed_reasons_json or "[]")

    now = datetime.now(UTC)
    patient = db.get(User, case.patient_id)
    tz = schedule_timezone or (patient.timezone if patient else DEFAULT_TIMEZONE)

    plan_items: list[PlanExercise] = []
    for idx, entry in enumerate(exs_raw):
        cat_id = entry.get("catalog_exercise_id")
        if (
            entry.get("mapping_status") == "mapped"
            and isinstance(cat_id, str)
            and cat_id in catalog_by_id
            and entry.get("sets")
            and entry.get("reps_per_set")
        ):
            plan_items.append(
                PlanExercise(
                    exercise_id=cat_id,
                    sort_order=idx,
                    sets=int(entry["sets"]),
                    reps_per_set=int(entry["reps_per_set"]),
                    hold_seconds=int(entry.get("hold_seconds") or 0),
                    frequency_per_day=int(entry.get("frequency_per_day") or 1),
                    target_rom_deg=entry.get("target_rom_deg"),
                    clinician_notes=entry.get("notes"),
                )
            )

    is_ready = len(reasons) == 0 and len(plan_items) > 0
    new_status = "ready_from_prescription" if is_ready else "needs_clarification"
    plan_source = "demo_prescription" if rx.is_demo_sample else "recorded_prescription"
    verification_status = "synthetic_demo" if rx.is_demo_sample else "patient_reported"

    prior_plans = db.scalars(
        select(ExercisePlan).where(
            ExercisePlan.case_id == case.id,
            ExercisePlan.status.in_(
                ["active", "ready_from_prescription", "needs_clarification", "paused", "approved"]
            ),
        )
    ).all()
    next_ver = _next_plan_version(db, case.id)
    supersedes_id: str | None = None
    for prior in prior_plans:
        # Preserve an active clinician-approved plan if a clarification-only upload is incomplete.
        if prior.plan_source == "clinician_approved" and prior.status == "active" and not is_ready:
            continue
        prior.status = "superseded"
        prior.status_reason = f"Superseded by version {next_ver}."
        prior.updated_at = now
        if supersedes_id is None:
            supersedes_id = prior.id

    clinical_note = (
        "Synthetic non-clinical sample prescription for isolated demo."
        if rx.is_demo_sample
        else (
            "Prepared from recorded instructions attributed to "
            f"{rx.prescribing_professional or 'prescribing doctor'}"
            f"{f' ({rx.prescription_date.isoformat()})' if rx.prescription_date else ''}. "
            "Not verified by an in-app clinician."
        )
    )

    plan = ExercisePlan(
        case_id=case.id,
        version_number=next_ver,
        status=new_status,
        plan_source=plan_source,
        prescription_id=rx.id,
        source_verification_status=verification_status,
        prescription_date=rx.prescription_date,
        created_by_id=actor.id,
        clinician_id=None,
        approved_by_id=None,
        approved_at=None,
        activated_at=now if is_ready else None,
        reviewed_by_user_id=rx.reviewed_by_user_id or actor.id,
        reviewed_at=rx.reviewed_at or now,
        catalog_mapping_version=rx.catalog_mapping_version,
        clarification_reasons_json=json.dumps(reasons),
        effective_start_date=rx.start_date,
        effective_end_date=rx.end_date,
        review_date=rx.review_date,
        schedule_timezone=tz,
        permitted_rom_min_deg=rx.permitted_rom_min_deg,
        permitted_rom_max_deg=rx.permitted_rom_max_deg,
        restrictions=rx.restrictions or rx.immobilization_status,
        stop_instructions=rx.stop_instructions,
        clinical_notes=clinical_note,
        supersedes_plan_id=supersedes_id,
        items=plan_items,
    )
    db.add(plan)
    db.flush()
    db.add(
        AuditEvent(
            actor_user_id=actor.id,
            action=f"plan.prepare_from_prescription.{new_status}",
            resource_type="exercise_plan",
            resource_id=plan.id,
        )
    )
    db.commit()
    db.expire_all()
    return load_plan_or_404(db, plan.id)


def create_manual_or_reviewed_prescription(
    db: Session,
    case: WristCase,
    actor: User,
    payload: PrescriptionReviewRequest,
    *,
    existing_rx: RehabilitationPrescription | None = None,
    is_demo_sample: bool = False,
) -> tuple[RehabilitationPrescription, ExercisePlan | None]:
    catalog = ensure_exercise_catalog(db)
    catalog_by_slug = {ex.slug: ex for ex in catalog}
    normalized_exs = _normalize_exercise_inputs(payload.exercises, catalog_by_slug)

    doc_class = (
        "demo_sample"
        if is_demo_sample
        else (existing_rx.document_classification if existing_rx is not None else "manual_entry")
    )
    # Keep xray_report_only classification when original document lacked rehab clearance.
    if (
        existing_rx is not None
        and existing_rx.document_classification == "xray_report_only"
        and payload.clearance_status == "cleared_to_start"
        and len(normalized_exs) > 0
        and any(e.get("mapping_status") == "mapped" for e in normalized_exs)
        and payload.prescribing_professional
        and payload.prescription_date is not None
    ):
        # Preserve original extracted snapshot in original_extracted_json while recording that
        # an uploaded radiology report alone cannot pass as rehab clearance unless an actual
        # prescription is entered separately — wait: keep xray_report_only blocked unless replaced
        # by an uploaded rehab prescription or explicit manual prescription! Wait: for review of an
        # xray_report_only upload, keep doc_class = "xray_report_only" so patient cannot simply tick
        # "cleared" on an X-ray report!
        pass

    reasons = evaluate_prescription_readiness(
        case,
        document_classification=doc_class,
        prescribing_professional=payload.prescribing_professional,
        prescription_date=payload.prescription_date,
        prescribed_side=payload.prescribed_side,
        clearance_status=payload.clearance_status,
        start_date=payload.start_date,
        end_date=payload.end_date,
        review_date=payload.review_date,
        start_condition=payload.start_condition,
        immobilization_status=payload.immobilization_status,
        permitted_rom_min_deg=payload.permitted_rom_min_deg,
        permitted_rom_max_deg=payload.permitted_rom_max_deg,
        restrictions=payload.restrictions,
        stop_instructions=payload.stop_instructions,
        exercises=normalized_exs,
    )

    now = datetime.now(UTC)
    if existing_rx is None:
        initial_snapshot = {
            "prescribing_professional": payload.prescribing_professional,
            "prescription_date": payload.prescription_date.isoformat()
            if payload.prescription_date
            else None,
            "prescribed_side": payload.prescribed_side,
            "clearance_status": payload.clearance_status,
            "start_date": payload.start_date.isoformat() if payload.start_date else None,
            "end_date": payload.end_date.isoformat() if payload.end_date else None,
            "review_date": payload.review_date.isoformat() if payload.review_date else None,
            "permitted_rom_min_deg": payload.permitted_rom_min_deg,
            "permitted_rom_max_deg": payload.permitted_rom_max_deg,
            "restrictions": payload.restrictions,
            "stop_instructions": payload.stop_instructions,
            "exercises": normalized_exs,
        }
        rx = RehabilitationPrescription(
            case_id=case.id,
            uploaded_by_id=actor.id,
            source_kind="demo_sample" if is_demo_sample else "manual_entry",
            source_verification_status="synthetic_demo" if is_demo_sample else "patient_reported",
            extraction_status="demo_sample" if is_demo_sample else "manual_entry",
            document_classification=doc_class,
            original_extracted_json=json.dumps(initial_snapshot),
            source_references_json="[]",
            prescribing_professional=payload.prescribing_professional,
            prescription_date=payload.prescription_date,
            prescribed_side=payload.prescribed_side,
            clearance_status=payload.clearance_status,
            start_date=payload.start_date,
            end_date=payload.end_date,
            review_date=payload.review_date,
            start_condition=payload.start_condition,
            immobilization_status=payload.immobilization_status,
            permitted_rom_min_deg=payload.permitted_rom_min_deg,
            permitted_rom_max_deg=payload.permitted_rom_max_deg,
            restrictions=payload.restrictions,
            stop_instructions=payload.stop_instructions,
            prescribed_exercises_json=json.dumps(normalized_exs),
            clarification_needed_reasons_json=json.dumps(reasons),
            catalog_mapping_version=CATALOG_MAPPING_VERSION,
            reviewed_by_user_id=actor.id,
            reviewed_by_name=actor.full_name,
            reviewed_at=now,
            is_demo_sample=is_demo_sample,
        )
        db.add(rx)
        db.flush()
    else:
        if existing_rx.case_id != case.id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Prescription not found for case."
            )
        rx = existing_rx
        if rx.document_rel_path:
            rx.source_kind = "uploaded_and_reviewed"
        rx.prescribing_professional = payload.prescribing_professional
        rx.prescription_date = payload.prescription_date
        rx.prescribed_side = payload.prescribed_side
        rx.clearance_status = payload.clearance_status
        rx.start_date = payload.start_date
        rx.end_date = payload.end_date
        rx.review_date = payload.review_date
        rx.start_condition = payload.start_condition
        rx.immobilization_status = payload.immobilization_status
        rx.permitted_rom_min_deg = payload.permitted_rom_min_deg
        rx.permitted_rom_max_deg = payload.permitted_rom_max_deg
        rx.restrictions = payload.restrictions
        rx.stop_instructions = payload.stop_instructions
        rx.prescribed_exercises_json = json.dumps(normalized_exs)
        rx.clarification_needed_reasons_json = json.dumps(reasons)
        rx.reviewed_by_user_id = actor.id
        rx.reviewed_by_name = actor.full_name
        rx.reviewed_at = now
        rx.updated_at = now

    db.add(
        AuditEvent(
            actor_user_id=actor.id,
            action="prescription.save_reviewed",
            resource_type="rehabilitation_prescription",
            resource_id=rx.id,
        )
    )
    db.commit()
    db.refresh(rx)

    plan: ExercisePlan | None = None
    if payload.organize_plan:
        plan = organize_plan_from_prescription(
            db, case, rx, actor, schedule_timezone=payload.schedule_timezone
        )
    return rx, plan
