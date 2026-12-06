import hashlib
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePath
from uuid import uuid4

from fastapi import UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import Settings

ALLOWED_EXTENSIONS: dict[str, str] = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
}

DICOM_EXTENSIONS = {".dcm", ".dicom"}


class ScanStorageError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class StoredScanResult:
    scan_id: str
    display_filename: str
    original_rel_path: str
    derivative_rel_path: str
    mime_type: str
    file_size_bytes: int
    width_px: int
    height_px: int
    sha256_hex: str


def resolve_safe_storage_path(storage_root: Path, rel_path: str) -> Path:
    """Resolve a relative storage path and block traversal outside storage_root."""
    root = storage_root.resolve()
    candidate = (root / rel_path).resolve()
    if not candidate.is_relative_to(root):
        raise ScanStorageError(
            "INVALID_STORAGE_PATH",
            "Resolved storage path escapes private storage root.",
            status_code=400,
        )
    return candidate


async def read_upload_bounded(upload_file: UploadFile, max_bytes: int) -> bytes:
    """Read an uploaded file in chunks while strictly enforcing max_bytes."""
    chunks: list[bytes] = []
    total = 0
    chunk_size = 64 * 1024
    while True:
        chunk = await upload_file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ScanStorageError(
                "FILE_TOO_LARGE",
                f"Uploaded image exceeds maximum allowed size of {max_bytes} bytes.",
                status_code=413,
            )
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise ScanStorageError("EMPTY_FILE", "Uploaded file is empty.", status_code=400)
    return data


def sanitize_display_filename(raw_name: str | None, fallback_ext: str) -> str:
    if not raw_name:
        return f"scan.{fallback_ext}"
    basename = PurePath(raw_name.replace("\\", "/")).name
    cleaned = "".join(ch for ch in basename if ch.isalnum() or ch in {".", "-", "_"}).strip(".")
    if not cleaned:
        return f"scan.{fallback_ext}"
    return cleaned[:120]


def validate_and_store_scan(
    raw_bytes: bytes,
    raw_filename: str | None,
    settings: Settings,
) -> StoredScanResult:
    """Decode, validate, sanitize, and persist an X-ray scan and its display derivative."""
    if len(raw_bytes) == 0:
        raise ScanStorageError("EMPTY_FILE", "Uploaded file is empty.", status_code=400)
    if len(raw_bytes) > settings.max_scan_upload_bytes:
        raise ScanStorageError(
            "FILE_TOO_LARGE",
            f"Uploaded image exceeds max size ({settings.max_scan_upload_bytes} bytes).",
            status_code=413,
        )

    ext = PurePath(raw_filename or "").suffix.lower()
    is_dicom_magic = len(raw_bytes) >= 132 and raw_bytes[128:132] == b"DICM"
    if ext in DICOM_EXTENSIONS or is_dicom_magic:
        raise ScanStorageError(
            "DICOM_NOT_SUPPORTED",
            "DICOM files are not supported yet. Please upload a validated JPEG or PNG image.",
            status_code=415,
        )

    if ext and ext not in ALLOWED_EXTENSIONS:
        raise ScanStorageError(
            "UNSUPPORTED_FILE_EXTENSION",
            "Only JPEG (.jpg, .jpeg) and PNG (.png) files are supported.",
            status_code=415,
        )

    Image.MAX_IMAGE_PIXELS = settings.max_scan_pixels

    try:
        with Image.open(BytesIO(raw_bytes)) as probe_img:
            detected_format = probe_img.format
            if detected_format not in {"JPEG", "PNG"}:
                raise ScanStorageError(
                    "INVALID_IMAGE_FORMAT",
                    "Uploaded content is not a valid JPEG or PNG image.",
                    status_code=415,
                )
            if ext and ALLOWED_EXTENSIONS.get(ext) != detected_format:
                raise ScanStorageError(
                    "MISLEADING_FILE_EXTENSION",
                    "File extension does not match actual decoded image format.",
                    status_code=400,
                )
            probe_img.verify()
    except ScanStorageError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ScanStorageError(
            "INVALID_IMAGE_CONTENT",
            "Uploaded file could not be decoded as a valid JPEG or PNG image.",
            status_code=400,
        ) from exc

    try:
        with Image.open(BytesIO(raw_bytes)) as decoded_img:
            decoded_img.load()
            transposed = ImageOps.exif_transpose(decoded_img)
            width, height = transposed.size
            if (
                width < settings.min_scan_dimension_px
                or height < settings.min_scan_dimension_px
                or width > settings.max_scan_dimension_px
                or height > settings.max_scan_dimension_px
                or width * height > settings.max_scan_pixels
            ):
                raise ScanStorageError(
                    "INVALID_IMAGE_DIMENSIONS",
                    (
                        f"Image dimensions ({width}x{height}px) must be between "
                        f"{settings.min_scan_dimension_px}px and "
                        f"{settings.max_scan_dimension_px}px per side."
                    ),
                    status_code=400,
                )

            # Re-encode derivative without EXIF or ancillary metadata chunks
            derivative_mode = "L" if transposed.mode == "L" else "RGB"
            derivative = transposed.convert(derivative_mode)
            max_side = settings.display_derivative_max_px
            if max(width, height) > max_side:
                derivative.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            clean_derivative = Image.new(derivative.mode, derivative.size)
            clean_derivative.paste(derivative)

            scan_id = str(uuid4())
            orig_ext = "jpg" if detected_format == "JPEG" else "png"
            mime_type = "image/jpeg" if detected_format == "JPEG" else "image/png"
            orig_rel = f"originals/{scan_id}.{orig_ext}"
            deriv_rel = f"derivatives/{scan_id}.png"

            storage_root = settings.storage_root
            orig_abs = resolve_safe_storage_path(storage_root, orig_rel)
            deriv_abs = resolve_safe_storage_path(storage_root, deriv_rel)
            orig_abs.parent.mkdir(parents=True, exist_ok=True)
            deriv_abs.parent.mkdir(parents=True, exist_ok=True)

            orig_abs.write_bytes(raw_bytes)
            clean_derivative.save(deriv_abs, format="PNG", optimize=True)
    except ScanStorageError:
        raise
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ScanStorageError(
            "IMAGE_PROCESSING_FAILED",
            "Failed to decode and sanitize the uploaded image.",
            status_code=400,
        ) from exc

    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    display_filename = sanitize_display_filename(raw_filename, orig_ext)

    return StoredScanResult(
        scan_id=scan_id,
        display_filename=display_filename,
        original_rel_path=orig_rel,
        derivative_rel_path=deriv_rel,
        mime_type=mime_type,
        file_size_bytes=len(raw_bytes),
        width_px=width,
        height_px=height,
        sha256_hex=sha256_hex,
    )


PRESCRIPTION_DOCUMENT_EXTENSIONS: dict[str, str] = {
    ".pdf": "PDF",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".txt": "TEXT",
}


@dataclass(frozen=True)
class ExtractedDocumentPage:
    page_number: int
    text: str


@dataclass(frozen=True)
class StoredPrescriptionDocumentResult:
    prescription_id: str
    display_filename: str
    document_rel_path: str
    mime_type: str
    file_size_bytes: int
    sha256_hex: str
    extracted_pages: tuple[ExtractedDocumentPage, ...]
    extraction_note: str | None


def validate_and_store_prescription_document(
    raw_bytes: bytes,
    raw_filename: str | None,
    settings: Settings,
) -> StoredPrescriptionDocumentResult:
    """Validate, extract text locally, and store a prescription document privately."""
    if len(raw_bytes) == 0:
        raise ScanStorageError(
            "EMPTY_FILE", "Uploaded prescription file is empty.", status_code=400
        )
    if len(raw_bytes) > settings.max_scan_upload_bytes:
        raise ScanStorageError(
            "FILE_TOO_LARGE",
            (
                f"Uploaded prescription document exceeds max size "
                f"({settings.max_scan_upload_bytes} bytes)."
            ),
            status_code=413,
        )

    ext = PurePath(raw_filename or "").suffix.lower()
    is_dicom_magic = len(raw_bytes) >= 132 and raw_bytes[128:132] == b"DICM"
    if ext in DICOM_EXTENSIONS or is_dicom_magic:
        raise ScanStorageError(
            "DICOM_NOT_SUPPORTED",
            "DICOM files are not supported here. Upload a PDF, JPEG, PNG, or TXT prescription.",
            status_code=415,
        )

    if ext not in PRESCRIPTION_DOCUMENT_EXTENSIONS:
        raise ScanStorageError(
            "UNSUPPORTED_PRESCRIPTION_TYPE",
            (
                "Supported prescription document types are PDF (.pdf), JPEG (.jpg/.jpeg), "
                "PNG (.png), and TXT (.txt)."
            ),
            status_code=415,
        )

    expected_kind = PRESCRIPTION_DOCUMENT_EXTENSIONS[ext]
    extracted_pages: list[ExtractedDocumentPage] = []
    extraction_note: str | None = None
    stored_ext = ext.lstrip(".")
    mime_type = "application/octet-stream"

    if expected_kind == "PDF":
        if not raw_bytes.lstrip().startswith(b"%PDF-"):
            raise ScanStorageError(
                "INVALID_PDF_CONTENT",
                "File extension is .pdf but the file header is not a valid PDF.",
                status_code=400,
            )
        try:
            from pypdf import PdfReader

            reader = PdfReader(BytesIO(raw_bytes))
            if reader.is_encrypted:
                extraction_note = (
                    "PDF is password-protected; automated text extraction could not run. "
                    "Please enter or review the doctor's instructions manually."
                )
            else:
                if len(reader.pages) > 50:
                    raise ScanStorageError(
                        "PDF_TOO_MANY_PAGES",
                        "Prescription PDF exceeds maximum 50 pages.",
                        status_code=400,
                    )
                for idx, page in enumerate(reader.pages, start=1):
                    text = (page.extract_text() or "").strip()
                    if text:
                        extracted_pages.append(
                            ExtractedDocumentPage(page_number=idx, text=text[:6000])
                        )
                if not extracted_pages:
                    extraction_note = (
                        "No embedded text layer was found in this PDF (for example, a scanned "
                        "image PDF). Please transcribe your doctor's instructions manually below."
                    )
        except ScanStorageError:
            raise
        except Exception as exc:
            raise ScanStorageError(
                "INVALID_PDF_CONTENT",
                "Uploaded PDF could not be parsed cleanly.",
                status_code=400,
            ) from exc
        stored_ext = "pdf"
        mime_type = "application/pdf"
    elif expected_kind in {"JPEG", "PNG"}:
        Image.MAX_IMAGE_PIXELS = settings.max_scan_pixels
        try:
            with Image.open(BytesIO(raw_bytes)) as probe_img:
                detected_format = probe_img.format
                if detected_format not in {"JPEG", "PNG"}:
                    raise ScanStorageError(
                        "INVALID_IMAGE_FORMAT",
                        "Uploaded image is not a valid JPEG or PNG file.",
                        status_code=415,
                    )
                if detected_format != expected_kind:
                    raise ScanStorageError(
                        "MISLEADING_FILE_EXTENSION",
                        "File extension does not match actual image format.",
                        status_code=400,
                    )
                probe_img.verify()
            with Image.open(BytesIO(raw_bytes)) as decoded_img:
                decoded_img.load()
                w, h = decoded_img.size
                if w < settings.min_scan_dimension_px or h < settings.min_scan_dimension_px:
                    raise ScanStorageError(
                        "INVALID_IMAGE_DIMENSIONS",
                        "Uploaded prescription image is smaller than minimum dimensions.",
                        status_code=400,
                    )
        except ScanStorageError:
            raise
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ScanStorageError(
                "INVALID_IMAGE_CONTENT",
                "Uploaded file could not be decoded as a valid JPEG or PNG image.",
                status_code=400,
            ) from exc
        stored_ext = "jpg" if expected_kind == "JPEG" else "png"
        mime_type = "image/jpeg" if expected_kind == "JPEG" else "image/png"
        extraction_note = (
            "Image-based OCR is unavailable in local offline mode. Your image is stored privately; "
            "please transcribe and review the instructions below."
        )
    else:
        # TEXT (.txt)
        if b"\x00" in raw_bytes or raw_bytes.lstrip().startswith(b"%PDF-"):
            raise ScanStorageError(
                "INVALID_TEXT_CONTENT",
                "Uploaded .txt file contains invalid binary data.",
                status_code=400,
            )
        try:
            decoded_text = raw_bytes.decode("utf-8").strip()
        except UnicodeDecodeError as exc:
            raise ScanStorageError(
                "INVALID_TEXT_ENCODING",
                "Plain-text prescriptions must use valid UTF-8 encoding.",
                status_code=400,
            ) from exc
        if decoded_text:
            extracted_pages.append(ExtractedDocumentPage(page_number=1, text=decoded_text[:20000]))
        else:
            extraction_note = "Uploaded text file is empty; enter instructions manually."
        stored_ext = "txt"
        mime_type = "text/plain; charset=utf-8"

    prescription_id = str(uuid4())
    rel_path = f"prescriptions/{prescription_id}.{stored_ext}"
    abs_path = resolve_safe_storage_path(settings.storage_root, rel_path)
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_bytes(raw_bytes)

    return StoredPrescriptionDocumentResult(
        prescription_id=prescription_id,
        display_filename=sanitize_display_filename(raw_filename, stored_ext),
        document_rel_path=rel_path,
        mime_type=mime_type,
        file_size_bytes=len(raw_bytes),
        sha256_hex=hashlib.sha256(raw_bytes).hexdigest(),
        extracted_pages=tuple(extracted_pages),
        extraction_note=extraction_note,
    )
