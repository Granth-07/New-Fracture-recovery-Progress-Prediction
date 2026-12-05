from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import json
import os
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.core.config import Settings

API_ROOT = Path(__file__).resolve().parents[2]


def settings_to_subprocess_dict(settings: Settings) -> dict[str, Any]:
    """Serialize Settings using Pydantic validation aliases so subprocesses mirror exact config."""
    return {
        "APP_ENV": settings.app_env,
        "PRIVATE_STORAGE_DIR": settings.private_storage_dir,
        "XRAY_MODEL_ENABLED": settings.xray_model_enabled,
        "XRAY_MODEL_MANIFEST_PATH": settings.xray_model_manifest_path,
        "MOVEMENT_MODEL_ENABLED": settings.movement_model_enabled,
        "MOVEMENT_MODEL_REGISTRY_PATH": settings.movement_model_registry_path,
        "MOVEMENT_REPORTS_DIR": settings.movement_reports_dir,
    }


class InferenceTimeoutError(TimeoutError):
    """Raised when an isolated inference child process exceeds its hard deadline."""

    def __init__(self, message: str, *, pid: int | None = None) -> None:
        super().__init__(message)
        self.pid = pid


class InferenceSubprocessError(RuntimeError):
    """Raised when an isolated inference child process fails before returning output."""


class _Win32JobGuard:
    """Best-effort Windows Job Object ensuring the child process tree terminates atomically."""

    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

    def __init__(self) -> None:
        self._handle: int | None = None
        self._kernel32: Any = None
        if os.name != "nt":
            return
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k32.AssignProcessToJobObject.restype = wintypes.BOOL
            k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            k32.TerminateJobObject.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL
            handle = k32.CreateJobObjectW(None, None)
            if handle:
                self._configure_kill_on_close(k32, handle)
                self._kernel32 = k32
                self._handle = int(handle)
        except Exception:
            self._handle = None
            self._kernel32 = None

    @classmethod
    def _configure_kill_on_close(cls, k32: Any, handle: int) -> None:
        class _IoCounters(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class _BasicLimit(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _ExtendedLimit(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BasicLimit),
                ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        info = _ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = cls._JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        k32.SetInformationJobObject.restype = wintypes.BOOL
        k32.SetInformationJobObject(
            handle,
            cls._JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )

    def assign(self, proc: subprocess.Popen[bytes]) -> bool:
        if not self._handle or self._kernel32 is None:
            return False
        raw_handle = getattr(proc, "_handle", None)
        if not raw_handle:
            return False
        try:
            return bool(self._kernel32.AssignProcessToJobObject(self._handle, int(raw_handle)))
        except Exception:
            return False

    def terminate(self) -> bool:
        if not self._handle or self._kernel32 is None:
            return False
        try:
            return bool(self._kernel32.TerminateJobObject(self._handle, 1))
        except Exception:
            return False

    def close(self) -> None:
        if self._handle and self._kernel32 is not None:
            try:
                self._kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None


def _close_proc_pipes(proc: subprocess.Popen[bytes]) -> None:
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass


def _terminate_process_tree(
    proc: subprocess.Popen[bytes],
    *,
    win_job: _Win32JobGuard | None = None,
    win_job_assigned: bool = False,
) -> None:
    """Forcibly terminate a timed-out child process tree and reap its handles."""
    try:
        if os.name == "nt":
            killed_tree = win_job.terminate() if (win_job and win_job_assigned) else False
            try:
                proc.kill()
            except OSError:
                pass
            if not killed_tree:
                try:
                    subprocess.run(
                        ["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                        capture_output=True,
                        check=False,
                        timeout=1.5,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                proc.kill()
            except OSError:
                pass
    finally:
        if win_job is not None:
            win_job.close()
        _close_proc_pipes(proc)
        try:
            proc.wait(timeout=1.5)
        except Exception:
            pass


def run_subprocess_inference(
    payload: dict[str, Any],
    timeout_seconds: float,
    *,
    module_args: list[str] | None = None,
    on_spawn: Callable[[int], None] | None = None,
) -> dict[str, Any]:
    """Execute ONNX inference inside a disposable OS child process with hard kill on timeout."""
    cmd = [sys.executable, *(module_args or ["-m", "app.services.inference_subprocess"])]
    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    win_job = _Win32JobGuard() if os.name == "nt" else None

    proc = subprocess.Popen(
        cmd,
        cwd=str(API_ROOT),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=creationflags,
        start_new_session=(os.name != "nt"),
    )
    win_job_assigned = win_job.assign(proc) if win_job is not None else False
    if on_spawn is not None:
        on_spawn(proc.pid)

    raw_input = json.dumps(payload).encode("utf-8")
    try:
        stdout_bytes, stderr_bytes = proc.communicate(
            input=raw_input, timeout=max(0.02, float(timeout_seconds))
        )
    except subprocess.TimeoutExpired as exc:
        _terminate_process_tree(proc, win_job=win_job, win_job_assigned=win_job_assigned)
        raise InferenceTimeoutError(
            f"Inference timed out after {timeout_seconds} seconds.",
            pid=proc.pid,
        ) from exc
    finally:
        if win_job is not None:
            win_job.close()

    stdout_text = stdout_bytes.decode("utf-8", errors="replace").strip()
    stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0:
        detail = (
            stdout_text
            or stderr_text
            or f"Inference process exited with code {proc.returncode}"
        )
        try:
            parsed = json.loads(stdout_text)
            if isinstance(parsed, dict) and parsed.get("error"):
                if parsed.get("error_type") == "MovementSequenceError":
                    from app.services.movement_inference import MovementSequenceError

                    raise MovementSequenceError(str(parsed["error"]))
                raise InferenceSubprocessError(str(parsed["error"]))
        except json.JSONDecodeError:
            pass
        raise InferenceSubprocessError(detail[:500])

    if not stdout_text:
        raise InferenceSubprocessError("Inference subprocess produced empty output.")
    parsed_out = json.loads(stdout_text)
    if not isinstance(parsed_out, dict):
        raise InferenceSubprocessError("Inference subprocess produced invalid response payload.")
    return parsed_out


def _execute_stdin_command() -> int:
    try:
        payload = json.loads(sys.stdin.read())
        kind = payload["kind"]
        settings = Settings(**(payload.get("settings") or {}))

        if kind == "xray":
            from app.services.xray_inference import load_xray_model_bundle, run_xray_inference

            bundle, reason = load_xray_model_bundle(settings)
            if bundle is None:
                raise RuntimeError(reason or "Experimental X-ray model unavailable.")
            result = run_xray_inference(Path(payload["image_path"]), bundle)
            sys.stdout.write(
                json.dumps(
                    {
                        "model_id": result.model_id,
                        "model_version": result.model_version,
                        "preprocessing_version": result.preprocessing_version,
                        "task_name": result.task_name,
                        "predicted_label": result.predicted_label,
                        "class_scores": result.class_scores,
                        "max_score": result.max_score,
                        "normalized_entropy": result.normalized_entropy,
                        "is_uncertain": result.is_uncertain,
                        "uncertainty_reason": result.uncertainty_reason,
                        "limitations": result.limitations,
                    }
                )
            )
            return 0

        if kind == "movement":
            from app.services.movement_inference import (
                MovementSequenceError,
                load_movement_registry,
                run_movement_registry_inference,
            )

            try:
                registry, reason = load_movement_registry(settings)
                if registry is None:
                    raise RuntimeError(reason or "Movement ONNX models unavailable.")
                artifact = json.loads(Path(payload["artifact_path"]).read_text(encoding="utf-8"))
                outputs = run_movement_registry_inference(artifact, registry)
            except MovementSequenceError as exc:
                sys.stdout.write(
                    json.dumps({"error": str(exc), "error_type": "MovementSequenceError"})
                )
                return 1
            sys.stdout.write(
                json.dumps(
                    {
                        "predictions": [
                            {
                                "task_name": item.task_name,
                                "model_name": item.model_name,
                                "model_version": item.model_version,
                                "preprocessing_version": item.preprocessing_version,
                                "onnx_sha256": item.onnx_sha256,
                                "predicted_label": item.predicted_label,
                                "class_scores": item.class_scores,
                                "max_score": item.max_score,
                                "latency_ms": item.latency_ms,
                                "limitations": item.limitations,
                            }
                            for item in outputs
                        ]
                    }
                )
            )
            return 0

        raise ValueError(f"Unsupported inference subprocess kind: {kind}")
    except Exception as exc:
        sys.stdout.write(json.dumps({"error": str(exc), "error_type": type(exc).__name__}))
        return 1


if __name__ == "__main__":
    raise SystemExit(_execute_stdin_command())
