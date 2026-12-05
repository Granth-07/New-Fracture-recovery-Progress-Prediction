import hashlib
import json
import time
from pathlib import Path

import onnx
from fastapi.testclient import TestClient
from onnx import TensorProto, helper

from app.core.config import Settings
from app.core.security import hash_password
from app.main import create_app
from app.models.user import User
from tests.test_phase2_auth_cases_scans import make_png_bytes, migrate_db


def _create_tiny_valid_onnx_bundle(bundle_dir: Path, bias_values: list[float]) -> Path:
    """Create a genuine minimal ONNX graph (input 1x3x224x224 -> logits 1x4) for backend tests."""
    bundle_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = bundle_dir / "tiny_xray.onnx"

    # GlobalAveragePool -> Flatten -> Gemm (zero weight + bias_values)
    x_info = helper.make_tensor_value_info("input", TensorProto.FLOAT, ["batch_size", 3, 224, 224])
    y_info = helper.make_tensor_value_info("logits", TensorProto.FLOAT, ["batch_size", 4])

    zero_w = helper.make_tensor("zero_w", TensorProto.FLOAT, [3, 4], [0.0] * 12)
    bias_tensor = helper.make_tensor("bias_val", TensorProto.FLOAT, [4], bias_values)

    n1 = helper.make_node("GlobalAveragePool", inputs=["input"], outputs=["pooled"])
    n2 = helper.make_node("Flatten", inputs=["pooled"], outputs=["flat"], axis=1)
    n3 = helper.make_node("Gemm", inputs=["flat", "zero_w", "bias_val"], outputs=["logits"])

    graph = helper.make_graph(
        [n1, n2, n3],
        "tiny_xray_test",
        [x_info],
        [y_info],
        initializer=[zero_w, bias_tensor],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 18)])
    onnx.checker.check_model(model)
    onnx.save(model, str(onnx_path))

    sha = hashlib.sha256(onnx_path.read_bytes()).hexdigest()
    manifest = {
        "model_id": "test_xray_classifier",
        "model_version": "0.1.0-test",
        "architecture": "tiny_onnx_test",
        "task_name": "exploratory_multi_bone_fracture_category_classification",
        "preprocessing_version": "xray_rgb_pad_resize_224_v1",
        "input_size": 224,
        "imagenet_mean": [0.485, 0.456, 0.406],
        "imagenet_std": [0.229, 0.224, 0.225],
        "class_names": ["distal_fracture", "non_fracture", "post_fracture", "proximal_fracture"],
        "temperature": 1.0,
        "abstain_min_max_score": 0.55,
        "abstain_max_normalized_entropy": 0.85,
        "onnx_filename": "tiny_xray.onnx",
        "onnx_sha256": sha,
        "limitations": ["Test limitation disclosure"],
    }
    manifest_path = bundle_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path


def _seed_user(app, email: str, full_name: str, password: str, role: str) -> str:
    with app.state.db_session_factory() as db:
        u = User(
            email=email.lower(),
            full_name=full_name,
            password_hash=hash_password(password),
            role=role,
            is_active=True,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        return u.id


def _make_settings(tmp_path: Path, manifest_path: Path, enabled: bool = True) -> Settings:
    db_path = tmp_path / "phase4.db"
    storage_path = tmp_path / "private_storage"
    return Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{db_path.as_posix()}",
        PRIVATE_STORAGE_DIR=str(storage_path),
        XRAY_MODEL_ENABLED=enabled,
        XRAY_MODEL_MANIFEST_PATH=str(manifest_path),
    )


def test_missing_model_returns_unavailable_truthfully(tmp_path: Path) -> None:
    missing_manifest = tmp_path / "does_not_exist" / "manifest.json"
    settings = _make_settings(tmp_path, missing_manifest, enabled=True)
    migrate_db(settings)
    app = create_app(settings)

    with TestClient(app) as client:
        health = client.get("/api/v1/health").json()
        assert health["capabilities"]["xray_analysis"] == "unavailable"

        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "p_unavail@example.com",
                "full_name": "Patient Unavailable",
                "password": "StrongPassword1!",
            },
        )
        csrf = reg.json()["csrf_token"]
        case_id = client.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": csrf},
            json={"title": "Unavailable Model Case"},
        ).json()["id"]
        scan_id = client.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": csrf},
            files={"file": ("wrist.png", make_png_bytes(128, 128), "image/png")},
        ).json()["id"]

        trig = client.post(
            f"/api/v1/scans/{scan_id}/analyses",
            headers={"X-CSRF-Token": csrf},
        )
        assert trig.status_code == 202
        body = trig.json()
        assert body["status"] == "unavailable"
        assert body["localization_status"] == "unavailable"
        assert body["predicted_label"] is None
        assert body["error_message"]


def test_background_onnx_analysis_review_annotations_and_auth_isolation(tmp_path: Path) -> None:
    # Bias produces confident class 0 (distal_fracture) above abstain threshold
    manifest_path = _create_tiny_valid_onnx_bundle(
        tmp_path / "model_bundle", bias_values=[3.0, 0.0, 0.0, 0.0]
    )
    settings = _make_settings(tmp_path, manifest_path, enabled=True)
    migrate_db(settings)
    app = create_app(settings)

    _seed_user(app, "admin@example.com", "Admin User", "AdminPass123!", "admin")
    clin_a_id = _seed_user(app, "dr.a@example.com", "Dr. Assigned", "ClinPass1!", "clinician")
    _seed_user(app, "dr.b@example.com", "Dr. Unassigned", "ClinPass2!", "clinician")

    with TestClient(app) as patient_client:
        health = patient_client.get("/api/v1/health").json()
        assert health["capabilities"]["xray_analysis"] == "available"

        reg = patient_client.post(
            "/api/v1/auth/register",
            json={
                "email": "p1@example.com",
                "full_name": "Patient One",
                "password": "StrongPassword1!",
            },
        )
        p_csrf = reg.json()["csrf_token"]
        case_id = patient_client.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": p_csrf},
            json={"title": "Wrist Case Four"},
        ).json()["id"]
        scan_id = patient_client.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": p_csrf},
            files={"file": ("xray.png", make_png_bytes(200, 160), "image/png")},
        ).json()["id"]

        # Trigger background analysis
        queued = patient_client.post(
            f"/api/v1/scans/{scan_id}/analyses",
            headers={"X-CSRF-Token": p_csrf},
        )
        assert queued.status_code == 202
        analysis_id = queued.json()["id"]
        assert queued.json()["status"] in {"queued", "running", "completed"}

        # Poll until completed
        completed_item = None
        for _ in range(40):
            hist = patient_client.get(f"/api/v1/scans/{scan_id}/analyses")
            assert hist.status_code == 200
            items = hist.json()
            if items and items[0]["status"] == "completed":
                completed_item = items[0]
                break
            time.sleep(0.05)

        assert completed_item is not None
        assert completed_item["model_id"] == "test_xray_classifier"
        assert completed_item["model_version"] == "0.1.0-test"
        assert completed_item["preprocessing_version"] == "xray_rgb_pad_resize_224_v1"
        assert completed_item["localization_status"] == "unavailable"
        assert completed_item["predicted_label"] == "distal_fracture"
        assert completed_item["is_uncertain"] is False
        assert completed_item["review_status"] == "pending_clinician_review"

        # Patient cannot review analysis or create clinician annotation
        assert (
            patient_client.patch(
                f"/api/v1/analyses/{analysis_id}/review",
                headers={"X-CSRF-Token": p_csrf},
                json={"review_status": "confirmed"},
            ).status_code
            == 403
        )
        assert (
            patient_client.post(
                f"/api/v1/scans/{scan_id}/annotations",
                headers={"X-CSRF-Token": p_csrf},
                json={
                    "anatomical_region": "distal_radius",
                    "view_projection": "pa",
                    "anatomical_side": "left",
                    "fracture_status": "fracture_present",
                    "region_label": "distal_radius",
                },
            ).status_code
            == 403
        )

    # Admin assigns Clinician A
    with TestClient(app) as admin_client:
        a_login = admin_client.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.com", "password": "AdminPass123!"},
        )
        a_csrf = a_login.json()["csrf_token"]
        assert (
            admin_client.post(
                f"/api/v1/cases/{case_id}/assignment",
                headers={"X-CSRF-Token": a_csrf},
                json={"clinician_id": clin_a_id},
            ).status_code
            == 200
        )

    # Unassigned Clinician B cannot trigger, view, review, or annotate
    with TestClient(app) as clin_b_client:
        b_login = clin_b_client.post(
            "/api/v1/auth/login",
            json={"email": "dr.b@example.com", "password": "ClinPass2!"},
        )
        b_csrf = b_login.json()["csrf_token"]
        assert clin_b_client.get(f"/api/v1/scans/{scan_id}/analyses").status_code == 403
        assert (
            clin_b_client.patch(
                f"/api/v1/analyses/{analysis_id}/review",
                headers={"X-CSRF-Token": b_csrf},
                json={"review_status": "confirmed"},
            ).status_code
            == 403
        )

    # Assigned Clinician A reviews analysis and adds clinician-entered box annotation
    with TestClient(app) as clin_a_client:
        c_login = clin_a_client.post(
            "/api/v1/auth/login",
            json={"email": "dr.a@example.com", "password": "ClinPass1!"},
        )
        c_csrf = c_login.json()["csrf_token"]

        rev = clin_a_client.patch(
            f"/api/v1/analyses/{analysis_id}/review",
            headers={"X-CSRF-Token": c_csrf},
            json={
                "review_status": "corrected",
                "clinician_override_label": "distal_radius_fracture",
                "clinician_review_notes": "Confirmed distal radius cortical break on review.",
            },
        )
        assert rev.status_code == 200
        assert rev.json()["review_status"] == "corrected"
        assert rev.json()["clinician_override_label"] == "distal_radius_fracture"

        # Out-of-bounds box is rejected
        bad_box = clin_a_client.post(
            f"/api/v1/scans/{scan_id}/annotations",
            headers={"X-CSRF-Token": c_csrf},
            json={
                "anatomical_region": "distal_radius",
                "view_projection": "pa",
                "anatomical_side": "left",
                "fracture_status": "fracture_present",
                "region_label": "distal_radius",
                "bbox_x_min": 10,
                "bbox_y_min": 10,
                "bbox_x_max": 250,
                "bbox_y_max": 120,
            },
        )
        assert bad_box.status_code == 422

        # Valid box persists with clinician_entered provenance
        good_ann = clin_a_client.post(
            f"/api/v1/scans/{scan_id}/annotations",
            headers={"X-CSRF-Token": c_csrf},
            json={
                "anatomical_region": "distal_radius",
                "view_projection": "pa",
                "anatomical_side": "left",
                "fracture_status": "fracture_present",
                "region_label": "distal_radius_line",
                "bbox_x_min": 40,
                "bbox_y_min": 30,
                "bbox_x_max": 140,
                "bbox_y_max": 110,
                "notes": "Clinician-entered distal radius ROI",
            },
        )
        assert good_ann.status_code == 201
        ann_data = good_ann.json()
        assert ann_data["annotation_source"] == "clinician_entered"
        assert ann_data["coordinate_convention"] == "top_left_pixel_xy"
        assert ann_data["image_width_px"] == 200
        assert ann_data["image_height_px"] == 160


def test_uncertain_abstention_and_checksum_tamper_protection(tmp_path: Path) -> None:
    # Uniform logits -> max_score=0.25 < 0.55 -> must abstain as "uncertain"
    manifest_path = _create_tiny_valid_onnx_bundle(
        tmp_path / "model_uncertain", bias_values=[0.1, 0.0, 0.0, 0.0]
    )
    settings = _make_settings(tmp_path, manifest_path, enabled=True)
    migrate_db(settings)
    app = create_app(settings)

    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "uncertain@example.com",
                "full_name": "Patient Uncertain",
                "password": "StrongPassword1!",
            },
        )
        csrf = reg.json()["csrf_token"]
        case_id = client.post(
            "/api/v1/cases",
            headers={"X-CSRF-Token": csrf},
            json={"title": "Uncertain Case"},
        ).json()["id"]
        scan_id = client.post(
            f"/api/v1/cases/{case_id}/scans",
            headers={"X-CSRF-Token": csrf},
            files={"file": ("u.png", make_png_bytes(128, 128), "image/png")},
        ).json()["id"]

        client.post(f"/api/v1/scans/{scan_id}/analyses", headers={"X-CSRF-Token": csrf})
        result = None
        for _ in range(40):
            items = client.get(f"/api/v1/scans/{scan_id}/analyses").json()
            if items and items[0]["status"] == "completed":
                result = items[0]
                break
            time.sleep(0.05)

        assert result is not None
        assert result["is_uncertain"] is True
        assert result["predicted_label"] == "uncertain"
        assert result["uncertainty_reason"]

    # Tampering with ONNX bytes invalidates SHA-256 and switches health back to unavailable
    onnx_file = tmp_path / "model_uncertain" / "tiny_xray.onnx"
    onnx_file.write_bytes(onnx_file.read_bytes() + b"tamper")
    app2 = create_app(settings)
    with TestClient(app2) as client2:
        health_cap = client2.get("/api/v1/health").json()["capabilities"]
        assert health_cap["xray_analysis"] == "unavailable"
