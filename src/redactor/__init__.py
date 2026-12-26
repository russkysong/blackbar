"""Blackbar: local-first document redaction (PDF/DOCX/PPTX/XLSX) with hybrid detection."""

import os as _os

__version__ = "0.2.0a1"

# Keep model libraries off the network. GLiNER's tokenizer (transformers) and
# PaddleOCR's model-host check both contact the Hugging Face Hub at load time,
# even when every file is already cached. These must be set before any of those
# libraries is imported, so they live here, in the first module every entry
# point loads. Set REDACTOR_ALLOW_MODEL_DOWNLOADS=1 only for a one-time model
# download (e.g. first PaddleOCR or GLiNER setup).
OFFLINE_ENV = {
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_DATASETS_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True",
}

if _os.environ.get("REDACTOR_ALLOW_MODEL_DOWNLOADS", "").strip().lower() not in {"1", "true", "yes"}:
    _os.environ.update(OFFLINE_ENV)
