# MedRelay GitHub Release Checklist (`v1.0-rc1`)

## Pre-Publication Checklist

- [x] README reviewed ([README.md](../README.md))
- [x] Repository structure documented ([docs/repository_guide.md](repository_guide.md))
- [x] `.gitignore` reviewed (excludes `.venv/`, `.env`, `db.sqlite3`, `staticfiles/`, `forecasting/artifacts/`, `*.joblib`, `files.zip`)
- [x] Secret scan performed (`162` source/config/doc files scanned; `0` secret hits)
- [x] Synthetic data retained and documented (`data/seed/`, `as_of = 2026-12-07`, `seed = 42`)
- [x] Setup instructions reproduced (`pip check`, `migrate`, `import_medrelay_data`, `collectstatic`, `runserver`)
- [x] Tests passed (`30/30` tests across `core`, `forecasting`, `redistribution`, `procurement`)
- [x] Reconciliation verified (`600/600` pairs, `0` mismatches)
- [x] Architecture diagrams checked ([docs/diagrams.md](diagrams.md))
- [ ] Screenshots captured manually (follow [docs/screenshot_guide.md](screenshot_guide.md))
- [ ] License decision made by repository owner (see options below)
- [ ] GitHub repository visibility reviewed (Public vs. Private)
- [x] Release notes reviewed ([docs/v1.0-rc1-release-notes.md](v1.0-rc1-release-notes.md))
- [x] PostgreSQL verification status disclosed (pending live PostgreSQL instance)
- [x] Live AI verification status disclosed (pending live Groq/Gemini API key; mocked tests + deterministic fallback verified)

---

## Choosing a License (Owner Decision Required)
No `LICENSE` file has been created automatically. Choose one before publishing:
- **MIT License**: Permissive, short, widely used for student portfolios and hackathons; allows reuse with attribution.
- **Apache License 2.0**: Permissive with explicit patent grant and notice preservation; common for enterprise/healthcare open-source tooling.
- **GPLv3**: Copyleft; requires derivative works to remain open source under the same license.
- **No License (All Rights Reserved)**: Default copyright; others can view the portfolio repo on GitHub without redistribution rights.

---

## Manual Steps to Initialize & Push to GitHub

1. Capture screenshots manually using [docs/screenshot_guide.md](screenshot_guide.md) (optional: add to `docs/screenshots/`).
2. Add your chosen `LICENSE` file (or use GitHub's "Add a license" UI).
3. Initialize Git, review staged files, and commit:
   ```powershell
   git init
   git branch -M main
   git status
   git add .
   git commit -m "Release v1.0-rc1: MedRelay Medicine Supply-Chain Intelligence Platform"
   ```
4. Create the GitHub repository, link `origin`, and push:
   ```powershell
   git remote add origin https://github.com/<your-username>/MedRelay.git
   git push -u origin main
   ```
5. Optionally tag `v1.0-rc1` on GitHub Releases using [docs/v1.0-rc1-release-notes.md](v1.0-rc1-release-notes.md).
