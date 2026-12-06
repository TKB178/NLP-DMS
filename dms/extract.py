"""Turn a document file into plain text.

- .txt  -> read as is
- .pdf  -> the PDF's text layer; pages without one (scans) go through OCR
- images -> OCR, with words regrouped into lines

Two OCR engines, chosen with the DMS_OCR environment variable:
- "tesseract" (default when installed): Tesseract 5, classic LSTM OCR, fast on CPU
- "easyocr": deep-learning detector + recogniser (English + Malay), slow on CPU
"""

from __future__ import annotations

import os
import shutil
from functools import lru_cache
from pathlib import Path

import numpy as np

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
SUPPORTED_EXTS = IMAGE_EXTS | {".pdf", ".txt"}
TESSERACT_PATHS = [r"C:\Program Files\Tesseract-OCR\tesseract.exe", "/usr/bin/tesseract"]


def extract_text(path: str | Path, engine: str | None = None) -> str:
    return extract(path, engine)[0]


def extract(path: str | Path, engine: str | None = None) -> tuple[str, str]:
    """A file's text, and how it was read, e.g. "OCR (tesseract)" or "PDF text layer"."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".txt":
        return path.read_text(encoding="utf-8", errors="replace"), "Plain text file"
    if ext == ".pdf":
        return _pdf_text(path, engine)
    if ext in IMAGE_EXTS:
        engine = engine or ocr_engine()
        return ocr_image(str(path), engine), f"OCR ({engine})"
    raise ValueError(f"Unsupported file type: {path.name}")


def _pdf_text(path: Path, engine: str | None = None) -> tuple[str, str]:
    import pymupdf

    pages, ocr_pages = [], 0
    with pymupdf.open(path) as pdf:
        for page in pdf:
            text = page.get_text()
            if not text.strip():  # scanned page: no text layer, so OCR it
                engine = engine or ocr_engine()
                pix = page.get_pixmap(dpi=200)
                image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, pix.n)
                text = ocr_image(image, engine)
                ocr_pages += 1
            pages.append(text.strip())
    if not ocr_pages:
        method = "PDF text layer"
    elif ocr_pages == len(pages):
        method = f"Scanned PDF, OCR ({engine})"
    else:
        method = f"PDF text layer + OCR ({engine}) on {ocr_pages} page(s)"
    return "\n\n".join(pages), method


@lru_cache(maxsize=1)
def _reader():
    import easyocr

    return easyocr.Reader(["en", "ms"], gpu=False, verbose=False)


MAX_SIDE = 1800  # px; big scans (e.g. 4961x7016) are shrunk first, which is much faster on CPU


def _prepare(image, max_side: int = MAX_SIDE) -> np.ndarray:
    from PIL import Image

    img = Image.open(image) if isinstance(image, str) else Image.fromarray(image)
    img = img.convert("RGB")
    scale = max_side / max(img.size)
    if scale < 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    return np.asarray(img)


@lru_cache(maxsize=1)
def tesseract_cmd() -> str | None:
    return shutil.which("tesseract") or next((p for p in TESSERACT_PATHS if Path(p).exists()), None)


def ocr_engine() -> str:
    engine = os.environ.get("DMS_OCR", "").lower()
    if engine in {"tesseract", "easyocr"}:
        return engine
    return "tesseract" if tesseract_cmd() else "easyocr"


def ocr_image(image, engine: str | None = None) -> str:
    """OCR an image (file path or numpy array) and return its text line by line."""
    engine = engine or ocr_engine()
    if engine == "tesseract":
        return _tesseract(image)
    results = _reader().readtext(_prepare(image), detail=1, paragraph=False)
    return group_into_lines(results)


# Chosen on 100 dev receipts with scripts/tune_tesseract.py: psm 6 "one uniform block" beat
# psm 4 (mean field accuracy 0.720 vs 0.657); Otsu / adaptive binarisation made it worse
# (0.635 / 0.667) and enlarging small scans made no difference (0.718).
TESSERACT_CONFIG = "--oem 1 --psm 6"  # LSTM engine
TESSERACT_MAX_SIDE = 3000


def _tesseract(image) -> str:
    import pytesseract

    pytesseract.pytesseract.tesseract_cmd = tesseract_cmd()
    lines = pytesseract.image_to_string(_prepare(image, TESSERACT_MAX_SIDE), config=TESSERACT_CONFIG)
    return "\n".join(line.strip() for line in lines.splitlines() if line.strip())


def group_into_lines(results) -> str:
    """EasyOCR returns separate word boxes; put boxes at the same height on one line.

    Each result is (box, text, confidence) where box is four (x, y) corners.
    """
    boxes = []
    for box, text, _conf in results:
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        boxes.append((min(ys), max(ys), min(xs), text))
    boxes.sort(key=lambda b: (b[0] + b[1]) / 2)

    lines: list[dict] = []
    for top, bottom, left, text in boxes:
        centre = (top + bottom) / 2
        if lines and abs(centre - lines[-1]["centre"]) < (bottom - top) / 2:
            lines[-1]["words"].append((left, text))
        else:
            lines.append({"centre": centre, "words": [(left, text)]})
    return "\n".join(" ".join(t for _, t in sorted(line["words"])) for line in lines)
