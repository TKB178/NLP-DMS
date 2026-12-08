# AGENTS.md

- **Python:** run everything with `.venv\Scripts\python.exe`. The system Python lacks the project's packages.
- **Shipping:** work lands on `master`, and pushing `master` redeploys receipt-dms.streamlit.app. `git push` runs the full test suite through `.githooks/pre-push` (about 2 minutes), so give the push a 5-minute timeout. Enable the hook on a fresh clone with `git config core.hooksPath .githooks`.
- **Shared checkout:** other sessions may be editing this folder at the same time. Stage and commit only the files you changed, by name.
- **Scores in docs:** `README.md` and the report quote numbers from `results/metrics_*.json` by hand. After re-running `scripts/evaluate*.py`, run `tests/test_docs_match_results.py`: each failure names a stale copy to update.
- **Report:** `docs/BMDS2123 NLP 202609 - Report.docx`. To check its layout, run `scripts/render_report.ps1`; its header lists the options (page PNGs, refreshing the PDF).
