"""Application settings.

All values are overridable via environment variables with the REDACTOR_ prefix,
e.g. REDACTOR_SPACY_MODEL=en_core_web_lg.
"""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from redactor.parts.store import setting_changes

PROOF_BACKENDS_DEFAULT = (
    "dxpdf",
    "libreoffice",
    "chromium-html",
    "weasyprint-html",
    "pandoc-xelatex",
    "native",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="REDACTOR_")

    # Deterministic detection
    spacy_model: str = "en_core_web_md"
    korean_spacy_model: str = "ko_core_news_sm"
    # Supplementary multilingual NER for non-English person/org names (B-010).
    # Optional: with the model absent, detection is English-only (graceful).
    # Install with: python -m spacy download xx_ent_wiki_sm
    multilingual_ner: bool = True
    multilingual_model: str = "xx_ent_wiki_sm"
    # Optional Deep Scan detectors. They are used only if the packages are
    # installed locally; absence is a graceful no-op. Presidio stays opt-in:
    # measured on the labeled corpus it drops enhanced precision 0.84 -> 0.65
    # (real FPs) for zero offset-level recall gain.
    presidio_enabled: bool = False
    presidio_language: str = "en"
    presidio_score_threshold: float = 0.55
    gliner_enabled: bool = False
    # Smaller default for Thorough cold-start; override with
    # REDACTOR_GLINER_MODEL=urchade/gliner_multi_pii-v1 for the larger PII set.
    # Loaded only when REDACTOR_GLINER_ENABLED=true (see docs/DETECTION.md).
    gliner_model: str = "urchade/gliner_small-v2.1"
    gliner_profile: Literal["general", "entities"] = "general"
    # Higher than GLiNER's library default: thorough mode already expands
    # recall; a low threshold floods the review list with person FPs
    # (measured corpus precision 0.99 -> 0.92 at 0.45).
    gliner_score_threshold: float = Field(default=0.60, ge=0, le=1)

    # Scanned-page detection: pages with fewer extractable characters than this
    # are flagged as scanned/image-only and block export until W-OCR lands.
    scanned_page_min_chars: int = 24

    # Session storage
    sessions_dir: Path = Path(".redactor-sessions")
    max_upload_bytes: int = 200 * 1024 * 1024

    # Pseudonym vault: machine-global on purpose (sessions_dir is cwd-relative,
    # which would silo fakes per project — same original must map to the same
    # fake everywhere on this machine).
    pseudonyms_path: Path = Path.home() / ".config" / "blackbar" / "pseudonyms.json"

    # Named redaction policies: one JSON file per policy (strategies per
    # category + a hash salt). Machine-global like the vault, so an export
    # from any session resolves the same policy by name.
    policies_dir: Path = Path.home() / ".config" / "blackbar" / "policies"

    # PDF proof chain. dxpdf first for DOCX (no LibreOffice.app). LibreOffice
    # remains for PPTX/XLSX layout and .doc/.hwp. HWPX draws through dxpdf. HTML/TeX engines then
    # native text. Word is omitted: AppleScript timed out on macOS.
    # Override: REDACTOR_PROOF_BACKENDS=dxpdf,native
    proof_backends: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: list(PROOF_BACKENDS_DEFAULT)
    )
    # When true, insert Pages AppleScript before native. Word stays omitted.
    proof_gui: bool = False
    # App-backed converters can trigger macOS Crash Reporter sheets even when
    # their parent handles failure. Keep these opt-in, including Python.app
    # runtimes used by dxpdf and WeasyPrint.
    proof_app_converters: bool = False
    chromium_bin: str = ""

    @field_validator("proof_backends", mode="before")
    @classmethod
    def _split_proof_backends(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @field_validator("ocr_backend", mode="before")
    @classmethod
    def _normalize_ocr_backend(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        backend = value.strip().lower()
        if backend not in {"tesseract", "paddle"}:
            raise ValueError("ocr_backend must be 'tesseract' or 'paddle'")
        return backend

    # LibreOffice headless conversion for formats dxpdf cannot read.
    soffice_bin: str = "soffice"
    soffice_timeout_seconds: float = 120.0
    # Ignored by convert: one-shot --convert-to is the only path. Kept so
    # REDACTOR_SOFFICE_LISTENER=true does not revive the two-process abort.
    soffice_listener: bool = False

    # OCR for scanned pages. With tesseract absent or ocr_enabled
    # False, scanned pages behave as before: blocked until acknowledged.
    ocr_enabled: bool = True
    # tesseract (default CPU) or paddle (optional detect+recognize backend).
    ocr_backend: str = "tesseract"
    tesseract_bin: str = "tesseract"
    # PaddleOCR device string, e.g. "cpu" or "gpu". Ignored by tesseract.
    ocr_paddle_device: str = "cpu"
    # Inference engine for PaddleOCR 3.x. onnxruntime is the CPU default so
    # `pip install 'blackbar[ocr-paddle]'` is runnable without paddlepaddle.
    # This is not a quality-triggered fallback to Tesseract.
    ocr_paddle_engine: str = "onnxruntime"
    # "auto" uses Tesseract OSD per page, then selects an installed language
    # model. Paddle still depends on that OSD path when language is auto;
    # explicit-language Paddle (kor/eng) does not. An explicit value remains
    # an operator override.
    ocr_lang: str = "auto"
    # Fail closed before detection when OCR output is mostly guesswork.
    # Calibrated on Tesseract TSV confidence. Reused for Paddle after 0..1
    # normalization; not evidence that it rejects fluent-but-wrong Paddle rec.
    ocr_min_median_confidence: float = 0.50
    ocr_dpi: int = 300
    ocr_contrast_stretch: bool = True
    ocr_timeout_seconds: float = 60.0  # per page
    # Parallel OCR for multi-page scans.
    # spaCy stays under service._detection_lock; do not raise this blindly.
    ocr_max_workers: int = 4

    # Server
    host: str = "127.0.0.1"
    # IANA 23054–23271 is unassigned, and this stays under the Linux ephemeral range.
    port: int = 23175
    app_token_file: Path | None = None


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    return settings.model_copy(update=setting_changes(settings.model_fields_set))
