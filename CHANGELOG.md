# Changelog

## [1.0.0] - 2026-12-06

### Added

- AI-assisted biomedical variant intelligence for 14 cancer-predisposition genes.
- ClinVar VCV classification and history retrieval, PubMed evidence retrieval, and batched Groq study-type classification with deterministic PubMed stance tagging.
- gnomAD v4 allele-frequency and population data.
- Weighted confidence scoring with per-paper evidence provenance, ACMG-inferred criteria, and research-gap analysis.
- Interactive knowledge graph, publication trends, variant comparison, AI explanations, and downloadable PDF reports.
- Production-ready dark/light dashboard and variant-detail experience.

### Reliability and accuracy

- Added shared NCBI E-utilities rate-limit pacing, bounded retry/backoff for transient errors, and optional `NCBI_API_KEY` support.
- Added offline benchmark fixture recording/replay for deterministic CI: 17 variants and 114 checks.
- Calculate study agreement only from classified evidence, leaving unannotated PubMed records out of the denominator; normalize displayed per-paper provenance shares to 100%.
- Prevented PVS1/PM4 double-counting for in-frame indels and stopped inferring PP4 from publication volume alone.
- Persist and hydrate `why_matters` explanations across variant-page reloads.
- Fixed React hook ordering and TypeScript issues; cleared frontend unused-variable lint warnings.
- Added a full-stack production smoke test and GitHub Actions CI for backend, frontend, benchmark, and E2E checks.
