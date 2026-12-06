from io import BytesIO
from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient
from PIL import Image

from alembic import command
from app.core.config import Settings
from app.main import create_app


def make_settings(tmp_path: Path) -> Settings:
    db_path = tmp_path / "rx_flow.db"
    storage_path = tmp_path / "private_storage"
    return Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{db_path.as_posix()}",
        PRIVATE_STORAGE_DIR=str(storage_path),
    )


def migrate_db(settings: Settings) -> None:
    api_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(api_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(api_dir / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", settings.database_url)
    import os

    prev = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = settings.database_url
    try:
        command.upgrade(alembic_cfg, "head")
    finally:
        if prev is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev


def register_patient(
    client: TestClient, email: str, full_name: str, password: str
) -> tuple[str, str]:
    res = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": full_name, "password": password, "timezone": "UTC"},
    )
    assert res.status_code == 201
    data = res.json()
    return data["user"]["id"], data["csrf_token"]


def login(client: TestClient, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    return res.json()["csrf_token"]


def make_test_png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("L", (128, 128), color=180).save(buf, format="PNG")
    return buf.getvalue()


def test_xray_only_and_report_only_do_not_unlock_exercises(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    migrate_db(settings)
    app = create_app(settings)

    with TestClient(app) as p1, TestClient(app) as p2:
        _, csrf1 = register_patient(p1, "p1.rx@test.local", "Patient One", "Pass12345!")
        register_patient(p2, "p2.rx@test.local", "Patient Two", "Pass12345!")

        c_res = p1.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": csrf1},
            json={"title": "Right Wrist Fracture Case", "affected_side": "right"},
        )
        assert c_res.status_code == 201
        case_id = c_res.json()["id"]

        # 1. Uploading an X-ray scan alone never fabricates a prescription or unlocks exercises
        scan_res = p1.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": csrf1},
            files={"file": ("wrist.png", make_test_png_bytes(), "image/png")},
        )
        assert scan_res.status_code == 201

        today_before = p1.get(f"/api/v1/cases/{case_id}/today-exercises").json()
        assert today_before["availability"] == "no_active_plan"
        assert today_before["patient_workflow_state"] == "instructions_needed"
        assert today_before["exercises"] == []
        assert len(today_before["educational_context"]) >= 1

        # 2. Uploading a radiology report alone is classified xray_report_only and stays blocked
        xray_report_text = (
            b"RADIOLOGY REPORT\n"
            b"Doctor: Dr. Radiologist\n"
            b"Date: 2026-12-01\n"
            b"Impression: Minimally displaced distal radius fracture of the right wrist.\n"
            b"Findings: Dorsal angulation 4 degrees.\n"
        )
        up_rep = p1.post(
            f"/api/v1/cases/{case_id}/prescriptions/upload",
            headers={"X-CSRF-Token": csrf1},
            files={"file": ("radiology_report.txt", xray_report_text, "text/plain")},
        )
        assert up_rep.status_code == 201
        rep_body = up_rep.json()
        assert rep_body["document_classification"] == "xray_report_only"
        assert any(
            "X-ray or diagnostic fracture report" in r
            for r in rep_body["clarification_needed_reasons"]
        )

        # Attempting to force clearance on a radiology-report-only file stays needs_clarification
        flex_ex = next(
            e for e in p1.get("/api/v1/exercises").json() if e["slug"] == "wrist_flexion_extension"
        )
        rev_rep = p1.patch(
            f"/api/v1/prescriptions/{rep_body['id']}/review",
            headers={"X-CSRF-Token": csrf1},
            json={
                "prescribing_professional": "Dr. Radiologist",
                "prescription_date": "2026-12-01",
                "prescribed_side": "right",
                "clearance_status": "cleared_to_start",
                "start_date": "2026-12-02",
                "stop_instructions": "Stop on pain.",
                "exercises": [
                    {
                        "raw_name": "Active Wrist Flexion & Extension",
                        "catalog_exercise_id": flex_ex["id"],
                        "sets": 1,
                        "reps_per_set": 10,
                        "frequency_per_day": 1,
                    }
                ],
            },
        )
        assert rev_rep.status_code == 200
        assert rev_rep.json()["plan"]["status"] == "needs_clarification"

        # Private document download is authenticated and isolated from other patients
        doc_ok = p1.get(rep_body["document_url"])
        assert doc_ok.status_code == 200
        assert doc_ok.headers["cache-control"] == "private, no-store"
        assert p2.get(rep_body["document_url"]).status_code == 403


def test_prescription_conflicts_missing_info_and_security_boundaries(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    migrate_db(settings)
    app = create_app(settings)

    with TestClient(app) as p1:
        _, csrf1 = register_patient(p1, "conflict@test.local", "Conflict Patient", "Pass12345!")
        case_id = p1.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": csrf1},
            json={"title": "Right Wrist Conflict Case", "affected_side": "right"},
        ).json()["id"]

        flex_ex = next(
            e for e in p1.get("/api/v1/exercises").json() if e["slug"] == "wrist_flexion_extension"
        )

        # 1. Conflicting side (left vs case right), conflicting dates (start < prescription), and
        # unmapped strengthening exercise
        bad_rx = p1.post(
            f"/api/v1/cases/{case_id}/prescriptions",
            headers={"X-CSRF-Token": csrf1},
            json={
                "prescribing_professional": "Dr. Ortho",
                "prescription_date": "2026-12-05",
                "prescribed_side": "left",
                "clearance_status": "cleared_to_start",
                "start_date": "2026-12-03",
                "end_date": "2026-12-01",
                "restrictions": "Keep wrist immobilized in cast at all times.",
                "stop_instructions": "Stop on pain.",
                "exercises": [
                    {
                        "raw_name": "Heavy Dumbbell Wrist Curls",
                        "sets": 2,
                        "reps_per_set": 10,
                        "frequency_per_day": 1,
                    }
                ],
            },
        )
        assert bad_rx.status_code == 201
        plan = bad_rx.json()["plan"]
        reasons = bad_rx.json()["prescription"]["clarification_needed_reasons"]
        assert plan["status"] == "needs_clarification"
        assert any("Side conflict" in r for r in reasons)
        assert any("Date conflict" in r for r in reasons)
        assert any("immobilization" in r.lower() for r in reasons)
        assert any("Heavy Dumbbell Wrist Curls" in r for r in reasons)

        # Cannot start session from needs_clarification plan
        bad_sess = p1.post(
            "/api/v1/sessions",
            headers={"X-CSRF-Token": csrf1},
            json={
                "case_id": case_id,
                "plan_id": plan["id"],
                "plan_exercise_id": flex_ex["id"],
                "affected_side": "right",
            },
        )
        assert bad_sess.status_code == 409

        # 2. Patient cannot forge status="active" / approved_by_id or apply demo sample to real case
        forge = p1.post(
            f"/api/v1/cases/{case_id}/prescriptions",
            headers={"X-CSRF-Token": csrf1},
            json={"status": "active", "approved_by_id": "fake-doc"},
        )
        assert forge.status_code == 422

        assert (
            p1.post(
                f"/api/v1/cases/{case_id}/prescriptions/demo-sample",
                headers={"X-CSRF-Token": csrf1},
            ).status_code
            == 403
        )
        assert (
            p1.post(
                f"/api/v1/plans/{plan['id']}/approve",
                headers={"X-CSRF-Token": csrf1},
                json={"activate_immediately": True},
            ).status_code
            == 403
        )


def test_complete_prescription_plan_unknown_rom_sessions_progress_and_demo(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    migrate_db(settings)
    app = create_app(settings)

    with TestClient(app) as p1:
        _, csrf1 = register_patient(p1, "complete.rx@test.local", "Patient Complete", "Pass12345!")
        case_id = p1.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": csrf1},
            json={"title": "Right Wrist Recovery", "affected_side": "right"},
        ).json()["id"]

        # Upload a complete plain-text rehab prescription WITHOUT numeric ROM bounds
        rx_text = (
            b"Prescribing Doctor: Dr. A. Sharma (Orthopedics)\n"
            b"Prescription Date: 2025-01-01\n"
            b"Affected Side: Right wrist\n"
            b"Start Date: 2025-01-02\n"
            b"Cleared to start gentle active range of motion.\n"
            b"Restrictions: Active range of motion only within tolerance; no lifting > 1 kg.\n"
            b"Stop Instructions: Stop immediately if sharp pain, tingling, or swelling increases.\n"
            b"- Active Wrist Flexion & Extension: 1 set, 3 reps, hold 1s, 2x/day\n"
        )

        up_res = p1.post(
            f"/api/v1/cases/{case_id}/prescriptions/upload",
            headers={"X-CSRF-Token": csrf1},
            files={"file": ("rehab_rx.txt", rx_text, "text/plain")},
        )
        assert up_res.status_code == 201
        rx = up_res.json()
        assert rx["document_classification"] == "rehabilitation_prescription"
        assert rx["prescribing_professional"] == "Dr. A. Sharma (Orthopedics)"
        assert rx["prescription_date"] == "2025-01-01"
        assert rx["prescribed_side"] == "right"
        assert rx["clearance_status"] == "cleared_to_start"
        assert rx["permitted_rom_min_deg"] is None
        assert rx["permitted_rom_max_deg"] is None
        assert len(rx["source_references"]) >= 4
        assert rx["exercises"][0]["exercise_slug"] == "wrist_flexion_extension"

        # Review & confirm extracted details -> organizes plan as ready_from_prescription
        rev = p1.patch(
            f"/api/v1/prescriptions/{rx['id']}/review",
            headers={"X-CSRF-Token": csrf1},
            json={
                "prescribing_professional": rx["prescribing_professional"],
                "prescription_date": rx["prescription_date"],
                "prescribed_side": "right",
                "clearance_status": "cleared_to_start",
                "start_date": "2025-01-02",
                "end_date": "2030-12-31",
                "permitted_rom_min_deg": None,
                "permitted_rom_max_deg": None,
                "restrictions": rx["restrictions"],
                "stop_instructions": rx["stop_instructions"],
                "exercises": [
                    {
                        "raw_name": rx["exercises"][0]["raw_name"],
                        "catalog_exercise_id": rx["exercises"][0]["catalog_exercise_id"],
                        "sets": 1,
                        "reps_per_set": 3,
                        "hold_seconds": 1,
                        "frequency_per_day": 2,
                    }
                ],
            },
        )
        assert rev.status_code == 200
        plan = rev.json()["plan"]
        assert plan["status"] == "ready_from_prescription"
        assert plan["plan_source"] == "recorded_prescription"
        assert plan["source_verification_status"] == "patient_reported"
        assert plan["approved_by_id"] is None
        assert plan["catalog_mapping_version"] == "wrist_catalog_map_v1"

        # Today exercises unlocks without in-app clinician login
        today = p1.get(f"/api/v1/cases/{case_id}/today-exercises").json()
        assert today["availability"] == "ready_from_prescription"
        assert today["patient_workflow_state"] == "ready_from_prescription"
        assert "Prepared from the instructions you provided" in today["message"]
        assert len(today["exercises"]) == 1

        # Create & complete a session when permitted ROM bounds are UNKNOWN:
        # reps must stay 'unverified' (never falsely verified_within_rom) and appear in Progress
        plan_item = today["exercises"][0]
        sess = p1.post(
            "/api/v1/sessions",
            headers={"X-CSRF-Token": csrf1},
            json={
                "case_id": case_id,
                "plan_id": plan["id"],
                "plan_version_number": plan["version_number"],
                "plan_exercise_id": plan_item["id"],
                "affected_side": "right",
                "idempotency_key": "rx-sess-1",
            },
        )
        assert sess.status_code == 201
        sid = sess.json()["id"]
        assert sess.json()["is_demo_session"] is False

        comp = p1.post(
            f"/api/v1/sessions/{sid}/complete",
            headers={"X-CSRF-Token": csrf1},
            json={
                "completed_reps": 3,
                "measured_rom_min_deg": -25.0,
                "measured_rom_max_deg": 30.0,
                "patient_pain_score": 2,
                "stopped_early": True,
                "stop_reason": "Completed unknown-ROM prescription test check.",
                "rep_events": [
                    {
                        "rep_index": i + 1,
                        "started_ms": i * 1000,
                        "ended_ms": (i + 1) * 1000,
                        "peak_flexion_deg": 28.0,
                        "peak_extension_deg": -24.0,
                        "within_clinician_rom": True,
                    }
                    for i in range(3)
                ],
            },
        )
        assert comp.status_code == 200
        comp_body = comp.json()
        assert comp_body["completed_reps"] == 3
        assert comp_body["compliant_reps"] == 0
        assert comp_body["unverified_reps"] == 3
        assert comp_body["out_of_range_reps"] == 0

        # Owning patient can pause & resume their own prescription-organized plan
        paused = p1.post(
            f"/api/v1/plans/{plan['id']}/pause",
            headers={"X-CSRF-Token": csrf1},
            json={"reason": "Resting today"},
        )
        assert paused.status_code == 200
        assert paused.json()["status"] == "paused"

        resumed = p1.post(f"/api/v1/plans/{plan['id']}/resume", headers={"X-CSRF-Token": csrf1})
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "ready_from_prescription"

        # Trend/Progress returns saved session cleanly
        trend = p1.get(f"/api/v1/cases/{case_id}/trend").json()
        assert trend["total_completed_sessions"] == 1

    # Isolated Demo Mode runs in separate demo account & marks demo sessions cleanly
    with TestClient(app) as demo_client:
        demo_res = demo_client.post("/api/v1/demo/start")
        assert demo_res.status_code == 200
        demo_data = demo_res.json()
        assert demo_data["is_demo_account"] is True
        demo_csrf = demo_data["csrf_token"]

        demo_today = demo_client.get(f"/api/v1/cases/{demo_data['case_id']}/today-exercises").json()
        assert demo_today["availability"] == "ready_from_prescription"
        assert demo_today["prescription"]["is_demo_sample"] is True

        demo_sess = demo_client.post(
            "/api/v1/sessions",
            headers={"X-CSRF-Token": demo_csrf},
            json={
                "case_id": demo_data["case_id"],
                "plan_id": demo_data["plan_id"],
                "plan_exercise_id": demo_today["exercises"][0]["id"],
                "affected_side": "right",
                "idempotency_key": "demo-sess-1",
            },
        )
        assert demo_sess.status_code == 201
        assert demo_sess.json()["is_demo_session"] is True


def test_demo_sessions_are_isolated_and_expire(tmp_path: Path) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from app.core.db import build_engine, build_session_factory
    from app.models.case import WristCase
    from app.models.user import User

    settings = make_settings(tmp_path)
    migrate_db(settings)
    app = create_app(settings)

    with TestClient(app) as d1, TestClient(app) as d2:
        r1 = d1.post("/api/v1/demo/start")
        r2 = d2.post("/api/v1/demo/start")
        assert r1.status_code == 200 and r2.status_code == 200
        d1_data = r1.json()
        d2_data = r2.json()

        assert d1_data["user_id"] != d2_data["user_id"]
        assert d1_data["email"] != d2_data["email"]
        assert d1_data["case_id"] != d2_data["case_id"]
        assert d1_data["prescription_id"] != d2_data["prescription_id"]
        assert d1_data["plan_id"] != d2_data["plan_id"]

        # d1 uploads a synthetic document into its own isolated demo workspace
        up1 = d1.post(
            f"/api/v1/cases/{d1_data['case_id']}/prescriptions/upload",
            headers={"X-CSRF-Token": d1_data["csrf_token"]},
            files={
                "file": ("demo_1_doc.txt", b"Doctor: Dr. Demo\nCleared to start\n", "text/plain")
            },
        )
        assert up1.status_code == 201
        rx1 = up1.json()

        # d2 cannot read, download, edit, or delete d1's workspace records
        assert d2.get(f"/api/v1/cases/{d1_data['case_id']}/prescriptions").status_code == 403
        assert d2.get(rx1["document_url"]).status_code == 403
        assert (
            d2.patch(
                f"/api/v1/prescriptions/{rx1['id']}/review",
                headers={"X-CSRF-Token": d2_data["csrf_token"]},
                json={"clearance_status": "unclear", "exercises": []},
            ).status_code
            == 403
        )
        assert (
            d2.delete(
                f"/api/v1/cases/{d1_data['case_id']}",
                headers={"X-CSRF-Token": d2_data["csrf_token"]},
            ).status_code
            == 403
        )

        # Expire d1 workspace and verify access is rejected AND cleanup removes user + private files
        engine = build_engine(settings.database_url)
        sf = build_session_factory(engine)
        with sf() as db:
            user1 = db.get(User, d1_data["user_id"])
            assert user1 is not None
            user1.demo_expires_at = datetime.now(UTC) - timedelta(minutes=10)
            db.commit()

        assert d1.get(f"/api/v1/cases/{d1_data['case_id']}/today-exercises").status_code == 401

        storage_files_before = list((tmp_path / "private_storage").rglob("*"))
        assert any(p.is_file() for p in storage_files_before)

        # Starting a new demo workspace automatically cleans up expired d1 workspace and files
        with TestClient(app) as d3:
            r3 = d3.post("/api/v1/demo/start")
            assert r3.status_code == 200

        with sf() as db:
            assert db.get(User, d1_data["user_id"]) is None
            assert db.get(WristCase, d1_data["case_id"]) is None
            assert db.scalar(select(User).where(User.id == d2_data["user_id"])) is not None
        engine.dispose()

        storage_files_after = [p for p in (tmp_path / "private_storage").rglob("*") if p.is_file()]
        assert len(storage_files_after) == 0


def test_clearance_extraction_negated_conditional_conflicts_and_mentions(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    migrate_db(settings)
    app = create_app(settings)

    with TestClient(app) as p1:
        _, csrf1 = register_patient(p1, "extract.cases@test.local", "Extract Patient", "Pass12345!")
        case_id = p1.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": csrf1},
            json={"title": "Extraction Guard Case", "affected_side": "right"},
        ).json()["id"]

        cases = [
            (
                "negated.txt",
                (
                    b"Doctor: Dr. Ortho\nPrescription Date: 2026-12-01\nSide: Right wrist\n"
                    b"Do not start wrist exercises.\n"
                    b"- Active Wrist Flexion & Extension: 2 sets, 10 reps, 1x/day\n"
                ),
                {"immobilized_no_movement"},
                "negated",
            ),
            (
                "not_yet.txt",
                (
                    b"Doctor: Dr. Ortho\nPrescription Date: 2026-12-01\nSide: Right wrist\n"
                    b"Not yet cleared to begin.\n"
                    b"- Active Wrist Flexion & Extension: 2 sets, 10 reps, 1x/day\n"
                ),
                {"conditional_unmet", "unclear"},
                "conditional",
            ),
            (
                "reassess.txt",
                (
                    b"Doctor: Dr. Ortho\nPrescription Date: 2026-12-01\nSide: Right wrist\n"
                    b"Start only after reassessment.\n"
                    b"- Active Wrist Flexion & Extension: 2 sets, 10 reps, 1x/day\n"
                ),
                {"conditional_unmet"},
                "conditional",
            ),
            (
                "date_only_not_cleared.txt",
                (
                    b"Doctor: Dr. Ortho\nPrescription Date: 2026-12-01\nSide: Right wrist\n"
                    b"Start Date: 2026-12-02\n"
                    b"- Active Wrist Flexion & Extension: 2 sets, 10 reps, 1x/day\n"
                ),
                {"unclear"},
                None,
            ),
        ]
        for fname, content, expected_statuses, expected_polarity in cases:
            res = p1.post(
                f"/api/v1/cases/{case_id}/prescriptions/upload",
                headers={"X-CSRF-Token": csrf1},
                files={"file": (fname, content, "text/plain")},
            )
            assert res.status_code == 201
            body = res.json()
            assert body["clearance_status"] in expected_statuses, fname
            assert body["clearance_status"] != "cleared_to_start", fname
            assert len(body["clarification_needed_reasons"]) >= 1, fname
            if expected_polarity:
                assert any(
                    ref.get("polarity") == expected_polarity for ref in body["source_references"]
                ), fname

        # Conflicting instructions across pages via multi-page PDF upload (parsed by pypdf)
        def build_two_page_pdf(page1_lines: list[str], page2_lines: list[str]) -> bytes:
            def stream_for(lines: list[str]) -> bytes:
                ops = ["BT", "/F1 12 Tf", "72 720 Td"]
                for i, line in enumerate(lines):
                    safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                    if i > 0:
                        ops.append("0 -18 Td")
                    ops.append(f"({safe}) Tj")
                ops.append("ET")
                return "\n".join(ops).encode("latin1")

            s1 = stream_for(page1_lines)
            s2 = stream_for(page2_lines)
            objs = [
                b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
                b"2 0 obj << /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >> endobj\n",
                (
                    b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    b"/Resources << /Font << /F1 7 0 R >> >> /Contents 4 0 R >> endobj\n"
                ),
                (
                    f"4 0 obj << /Length {len(s1)} >> stream\n".encode("ascii")
                    + s1
                    + b"\nendstream endobj\n"
                ),
                (
                    b"5 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    b"/Resources << /Font << /F1 7 0 R >> >> /Contents 6 0 R >> endobj\n"
                ),
                (
                    f"6 0 obj << /Length {len(s2)} >> stream\n".encode("ascii")
                    + s2
                    + b"\nendstream endobj\n"
                ),
                b"7 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
            ]
            out = bytearray(b"%PDF-1.4\n")
            offsets = [0]
            for obj in objs:
                offsets.append(len(out))
                out.extend(obj)
            xref_pos = len(out)
            out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
            out.extend(b"0000000000 65535 f \n")
            for off in offsets[1:]:
                out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
            out.extend(
                (
                    f"trailer << /Size {len(offsets)} /Root 1 0 R >>\n"
                    f"startxref\n{xref_pos}\n%%EOF\n"
                ).encode("ascii")
            )
            return bytes(out)

        pdf_bytes = build_two_page_pdf(
            [
                "Doctor: Dr. Ortho",
                "Prescription Date: 2026-12-01",
                "Side: Right wrist",
                "Cleared to start active wrist exercises.",
                "- Active Wrist Flexion & Extension: 2 sets, 10 reps, 1x/day",
            ],
            [
                "Addendum: Do not start wrist exercises until orthopedic reassessment.",
            ],
        )

        conflict_res = p1.post(
            f"/api/v1/cases/{case_id}/prescriptions/upload",
            headers={"X-CSRF-Token": csrf1},
            files={"file": ("cross_page_conflict.pdf", pdf_bytes, "application/pdf")},
        )
        assert conflict_res.status_code == 201
        conflict_body = conflict_res.json()
        assert conflict_body["clearance_status"] == "unclear"
        assert "Conflicting clearance instructions" in (conflict_body["extraction_notes"] or "")
        pages_seen = {
            ref["page"]
            for ref in conflict_body["source_references"]
            if ref.get("polarity") != "neutral"
        }
        assert {1, 2}.issubset(pages_seen)

        # Report mentioning exercises without prescribing them
        mention_txt = (
            b"Clinic Follow-up Summary\nDoctor: Dr. Ortho\nDate: 2026-12-01\n"
            b"Discussed wrist flexion and extension exercises for future rehab visit. "
            b"Not prescribed today.\n"
        )
        mention_res = p1.post(
            f"/api/v1/cases/{case_id}/prescriptions/upload",
            headers={"X-CSRF-Token": csrf1},
            files={"file": ("clinic_note.txt", mention_txt, "text/plain")},
        )
        assert mention_res.status_code == 201
        mention_body = mention_res.json()
        assert mention_body["clearance_status"] != "cleared_to_start"
        assert mention_body["exercises"] == []
        assert any(ref["field"] == "exercise_mention" for ref in mention_body["source_references"])


def test_plan_replacement_safety_and_append_only_provenance(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    migrate_db(settings)
    app = create_app(settings)

    with TestClient(app) as p1:
        _, csrf1 = register_patient(p1, "replace.rx@test.local", "Replace Patient", "Pass12345!")
        case_id = p1.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": csrf1},
            json={"title": "Right Wrist Replacement Safety", "affected_side": "right"},
        ).json()["id"]
        flex_ex = next(
            e for e in p1.get("/api/v1/exercises").json() if e["slug"] == "wrist_flexion_extension"
        )

        # 1. Create ready plan v1
        ready_payload = {
            "prescribing_professional": "Dr. A. Sharma",
            "prescription_date": "2025-01-01",
            "prescribed_side": "right",
            "clearance_status": "cleared_to_start",
            "start_date": "2025-01-02",
            "end_date": "2030-12-31",
            "permitted_rom_min_deg": -35.0,
            "permitted_rom_max_deg": 35.0,
            "restrictions": "Gentle AROM",
            "stop_instructions": "Stop if sharp pain",
            "exercises": [
                {
                    "raw_name": "Active Wrist Flexion & Extension",
                    "catalog_exercise_id": flex_ex["id"],
                    "sets": 2,
                    "reps_per_set": 8,
                    "frequency_per_day": 2,
                }
            ],
        }
        v1_res = p1.post(
            f"/api/v1/cases/{case_id}/prescriptions",
            headers={"X-CSRF-Token": csrf1},
            json=ready_payload,
        )
        assert v1_res.status_code == 201
        v1_plan = v1_res.json()["plan"]
        assert v1_plan["status"] == "ready_from_prescription"

        # 2. Incomplete prescription does NOT supersede v1
        incomplete_res = p1.post(
            f"/api/v1/cases/{case_id}/prescriptions",
            headers={"X-CSRF-Token": csrf1},
            json={
                "prescribing_professional": "Dr. A. Sharma",
                "prescription_date": "2025-01-10",
                "prescribed_side": "right",
                "clearance_status": "unclear",
                "exercises": [],
            },
        )
        assert incomplete_res.status_code == 201
        inc_body = incomplete_res.json()
        assert inc_body["plan"]["status"] == "needs_clarification"
        assert inc_body["replacement_review"]["requires_confirmation"] is False
        assert inc_body["replacement_review"]["existing_plan_id"] == v1_plan["id"]

        today_after_inc = p1.get(f"/api/v1/cases/{case_id}/today-exercises").json()
        assert today_after_inc["plan"]["id"] == v1_plan["id"]
        assert today_after_inc["plan"]["status"] == "ready_from_prescription"
        assert today_after_inc["pending_clarification_plan"]["id"] == inc_body["plan"]["id"]
        assert len(today_after_inc["pending_clarification_reasons"]) >= 1

        # 3. Complete replacement WITHOUT confirmation stays pending confirmation and preserves v1
        replace_payload = {
            **ready_payload,
            "prescription_date": "2025-02-01",
            "start_date": "2025-02-02",
            "exercises": [
                {
                    "raw_name": "Active Wrist Flexion & Extension",
                    "catalog_exercise_id": flex_ex["id"],
                    "sets": 3,
                    "reps_per_set": 10,
                    "frequency_per_day": 2,
                }
            ],
        }
        unconfirmed_res = p1.post(
            f"/api/v1/cases/{case_id}/prescriptions",
            headers={"X-CSRF-Token": csrf1},
            json=replace_payload,
        )
        assert unconfirmed_res.status_code == 201
        unc_body = unconfirmed_res.json()
        assert unc_body["replacement_review"]["requires_confirmation"] is True
        assert unc_body["plan"]["status"] == "needs_clarification"
        assert (
            p1.get(f"/api/v1/cases/{case_id}/today-exercises").json()["plan"]["id"] == v1_plan["id"]
        )

        # 4. Confirm replacement -> v3 supersedes v1 AND records append-only revision history
        rx_rep_id = unc_body["prescription"]["id"]
        confirmed_res = p1.patch(
            f"/api/v1/prescriptions/{rx_rep_id}/review",
            headers={"X-CSRF-Token": csrf1},
            json={**replace_payload, "confirm_replace_existing": True},
        )
        assert confirmed_res.status_code == 200
        conf_body = confirmed_res.json()
        assert conf_body["replacement_review"] is None
        assert conf_body["plan"]["status"] == "ready_from_prescription"
        assert len(conf_body["prescription"]["revisions"]) == 2
        assert conf_body["prescription"]["revisions"][0]["revision_number"] == 1
        assert conf_body["prescription"]["revisions"][1]["revision_number"] == 2
        assert (
            conf_body["prescription"]["revisions"][1]["source_verification_status"]
            == "patient_reported"
        )
        assert (
            conf_body["prescription"]["original_extracted_fields"]["prescription_date"]
            == "2025-02-01"
        )

        # 5. Contraindication / immobilization automatically pauses the active/ready plan
        stop_res = p1.post(
            f"/api/v1/cases/{case_id}/prescriptions",
            headers={"X-CSRF-Token": csrf1},
            json={
                "prescribing_professional": "Dr. A. Sharma",
                "prescription_date": "2025-02-10",
                "prescribed_side": "right",
                "clearance_status": "immobilized_no_movement",
                "immobilization_status": "Do not move wrist; strict immobilization in splint.",
                "stop_instructions": "Keep immobilized.",
                "exercises": [],
            },
        )
        assert stop_res.status_code == 201
        stop_body = stop_res.json()
        assert stop_body["replacement_review"]["paused_due_to_contraindication"] is True
        today_paused = p1.get(f"/api/v1/cases/{case_id}/today-exercises").json()
        assert today_paused["availability"] == "paused"
        assert "prohibit wrist movement" in today_paused["message"]

        # 6. New ready Rx cannot silently resume/replace paused plan without confirm_replace_paused
        unconfirmed_resume = p1.post(
            f"/api/v1/cases/{case_id}/prescriptions",
            headers={"X-CSRF-Token": csrf1},
            json={**replace_payload, "confirm_replace_existing": True},
        )
        assert unconfirmed_resume.status_code == 201
        ur_body = unconfirmed_resume.json()
        assert ur_body["replacement_review"]["requires_confirmation"] is True
        assert ur_body["replacement_review"]["existing_plan_status"] == "paused"
        assert p1.get(f"/api/v1/cases/{case_id}/today-exercises").json()["availability"] == "paused"

        confirmed_resume = p1.patch(
            f"/api/v1/prescriptions/{ur_body['prescription']['id']}/review",
            headers={"X-CSRF-Token": csrf1},
            json={
                **replace_payload,
                "confirm_replace_existing": True,
                "confirm_replace_paused": True,
            },
        )
        assert confirmed_resume.status_code == 200
        assert confirmed_resume.json()["plan"]["status"] == "ready_from_prescription"
        assert (
            p1.get(f"/api/v1/cases/{case_id}/today-exercises").json()["availability"]
            == "ready_from_prescription"
        )
