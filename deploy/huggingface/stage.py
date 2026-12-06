"""Assemble the Hugging Face Space folder in build/hf-space/ (gitignored).

    .venv\\Scripts\\python deploy\\huggingface\\stage.py
    hf upload <user>/receipt-dms build\\hf-space . --repo-type space

Copies only what the Streamlit app needs: the code, the two lookup files, the
evaluation results, the sample receipts and the fine-tuned DistilBERT model. The
report, the datasets and the Thermal UI stay out.
"""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
OUT = ROOT / "build" / "hf-space"

FILES = ["app.py", "requirements.txt", ".streamlit/config.toml",
         "data/merchants.txt", "data/postcodes.csv"]
FOLDERS = ["dms", "results", "data/samples", "models/distilbert-sroie"]
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc")


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    for name in FILES:
        (OUT / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, OUT / name)
    for name in FOLDERS:
        if not (ROOT / name).is_dir():
            raise SystemExit(f"Missing {name}: run scripts/make_samples.py or the DistilBERT training first.")
        shutil.copytree(ROOT / name, OUT / name, ignore=IGNORE)
    shutil.copy2(HERE / "Dockerfile", OUT / "Dockerfile")
    shutil.copy2(HERE / "SPACE_README.md", OUT / "README.md")  # the Space card needs README.md
    size = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"Staged {OUT} ({size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
