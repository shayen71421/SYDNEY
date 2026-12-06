# Contributing to Sydney

Thanks for helping improve Sydney. Keep changes focused, evidence-grounded, and covered by tests where practical.

## Local development

Prerequisites: Python 3.12+, Node.js 20+, and an internet connection for live NCBI/gnomAD lookups.

```bash
cp backend/.env.example backend/.env
cd backend
python -m venv venv
source venv/bin/activate       # Windows: venv\Scripts\activate
pip install -r requirements.txt
pytest ../tests/backend -q
cd ..
python benchmark.py --offline
cd frontend
npm ci
npm run lint -- --max-warnings=0
npx tsc --noEmit
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 npm run build
cd ..
python scripts/e2e_smoke.py
```

`GROQ_API_KEY` is optional for core analysis. `NCBI_API_KEY` is optional and raises the NCBI request allowance. The offline benchmark uses committed fixtures and does not need external API access.

## Adding a supported gene

Follow the five-step **Adding New Genes** guide in the README: add gene metadata, register an alias if needed, map the PubMed disease term, update frontend validation, and add a clickable example. Add at least one representative variant for the gene to `benchmark.json` and update `benchmark_fixtures.json` by recording live responses, then verify it with `python benchmark.py --offline`.

## Pull request checklist

- [ ] Keep biomedical statements and generated fixtures traceable to source data.
- [ ] Add or update tests for behavior changes.
- [ ] `pytest` passes and `python benchmark.py --offline` reports all checks passing.
- [ ] Frontend lint has zero warnings; TypeScript and production build pass.
- [ ] `python scripts/e2e_smoke.py` passes.
- [ ] No `.env` files, API keys, local databases, or temporary artifacts are included.
- [ ] All GitHub Actions CI checks pass.
