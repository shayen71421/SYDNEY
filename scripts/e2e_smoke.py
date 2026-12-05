#!/usr/bin/env python3
"""Start Sydney's production servers and smoke-test the full stack over HTTP."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
DB_PATH = BACKEND / "test_e2e.db"
BACKEND_URL = "http://127.0.0.1:8000"
FRONTEND_URL = "http://127.0.0.1:3000"
READY_TIMEOUT_SECONDS = 60


def backend_python() -> str:
    """Use the project's venv locally, or the configured Python in CI."""
    candidates = (
        BACKEND / "venv" / "bin" / "python",
        ROOT / "venv" / "bin" / "python",
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def ensure_port_available(port: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        # Permit rebinding after a prior clean run left a socket in TIME_WAIT;
        # an active listener still prevents this bind.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError as exc:
            raise RuntimeError(
                f"Port {port} is already in use; stop its server before running the smoke test."
            ) from exc


def http_get(url: str, timeout: float = 3.0) -> tuple[int, bytes]:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Sydney-E2E-Smoke/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as response:
        return response.code, response.read()


def log_tail(path: Path) -> str:
    try:
        return "\n".join(path.read_text(errors="replace").splitlines()[-30:])
    except OSError:
        return "(server log unavailable)"


def wait_for_http(
    process: subprocess.Popen,
    url: str,
    log_path: Path,
    description: str,
) -> bytes:
    deadline = time.monotonic() + READY_TIMEOUT_SECONDS
    last_error = "no response received"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"{description} exited with code {process.returncode} before becoming ready.\n"
                f"{log_tail(log_path)}"
            )
        try:
            status, body = http_get(url)
            if status == 200:
                return body
            last_error = f"HTTP {status}"
        except (OSError, TimeoutError, urllib.error.URLError) as exc:
            last_error = str(exc)
        time.sleep(0.5)

    raise RuntimeError(
        f"{description} did not become ready at {url} ({last_error}).\n"
        f"{log_tail(log_path)}"
    )


def seed_smoke_variant(python_executable: str, env: dict[str, str]) -> int:
    """Seed deterministic data directly, avoiding network-dependent search APIs."""
    seed_script = """
from sqlalchemy.orm import sessionmaker
from app.models.database import engine, Evidence, Gene, Paper, Variant

session = sessionmaker(bind=engine)()
gene = Gene(
    symbol="E2E",
    full_name="End-to-End Smoke Gene",
    chromosome="17",
    description="Smoke-test fixture",
)
session.add(gene)
session.flush()
variant = Variant(
    gene_id=gene.id,
    protein_change="p.Arg175His",
    variant_type="snv",
    clinical_significance="Pathogenic",
    clinvar_id="E2E000001",
    review_status="reviewed by expert panel",
    why_matters="Persisted explanation from the end-to-end fixture.",
    gnomad_af=0.00001,
    gnomad_data={"homozygote_count": 0},
)
session.add(variant)
session.flush()

records = [
    ("ClinVar", "pathogenic"),
    ("PubMed", "pathogenic"),
    ("PubMed", "pathogenic"),
    ("PubMed", None),
]
for index, (source, classification) in enumerate(records):
    paper = Paper(
        pmid=f"E2E{index:04d}",
        title=f"{source} E2E evidence {index}",
        abstract="Smoke-test evidence for the Sydney biomedical variant platform.",
        authors="Sydney Test",
        journal="E2E Test Journal",
        year=2024,
        study_type="Cohort Study",
        keywords=["E2E", "variant"],
    )
    session.add(paper)
    session.flush()
    session.add(Evidence(
        variant_id=variant.id,
        paper_id=paper.id,
        evidence_type="literature",
        source=source,
        classification=classification,
        key_findings=paper.abstract,
    ))

session.commit()
print(variant.id)
session.close()
"""
    result = subprocess.run(
        [python_executable, "-c", seed_script],
        cwd=BACKEND,
        env=env,
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    for line in reversed(result.stdout.splitlines()):
        try:
            return int(line.strip())
        except ValueError:
            continue
    raise RuntimeError(f"Could not read seeded variant ID: {result.stdout}")


def terminate_process(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGTERM)
        else:
            process.terminate()
        process.wait(timeout=10)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        if process.poll() is None:
            if os.name == "posix":
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                process.kill()
            process.wait(timeout=5)


def remove_test_database() -> None:
    for path in (DB_PATH, Path(f"{DB_PATH}-shm"), Path(f"{DB_PATH}-wal")):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def main() -> int:
    processes: list[subprocess.Popen] = []
    log_handles = []
    remove_test_database()

    try:
        ensure_port_available(8000)
        ensure_port_available(3000)

        backend_env = os.environ.copy()
        backend_env.update(
            {
                "DATABASE_URL": "sqlite:///./test_e2e.db",
                "GROQ_API_KEY": "ci_dummy_key",
                "DEBUG": "false",
                "PYTHONPATH": str(BACKEND),
            }
        )
        frontend_env = os.environ.copy()
        frontend_env.update(
            {
                "NEXT_PUBLIC_API_URL": BACKEND_URL,
                "NODE_ENV": "production",
            }
        )

        with tempfile.TemporaryDirectory(prefix="sydney-e2e-") as log_dir:
            backend_log_path = Path(log_dir) / "backend.log"
            frontend_log_path = Path(log_dir) / "frontend.log"
            backend_log = backend_log_path.open("w")
            frontend_log = frontend_log_path.open("w")
            log_handles.extend((backend_log, frontend_log))

            api_process = subprocess.Popen(
                [
                    backend_python(),
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8000",
                ],
                cwd=BACKEND,
                env=backend_env,
                stdout=backend_log,
                stderr=subprocess.STDOUT,
                start_new_session=(os.name == "posix"),
            )
            processes.append(api_process)
            wait_for_http(
                api_process,
                f"{BACKEND_URL}/api/v1/health",
                backend_log_path,
                "FastAPI backend",
            )
            docs_status, _ = http_get(f"{BACKEND_URL}/docs")
            assert docs_status == 200, f"FastAPI docs returned HTTP {docs_status}"

            variant_id = seed_smoke_variant(backend_python(), backend_env)

            web_process = subprocess.Popen(
                ["npm", "run", "start", "--", "-p", "3000"],
                cwd=FRONTEND,
                env=frontend_env,
                stdout=frontend_log,
                stderr=subprocess.STDOUT,
                start_new_session=(os.name == "posix"),
            )
            processes.append(web_process)
            home_html = wait_for_http(
                web_process,
                f"{FRONTEND_URL}/",
                frontend_log_path,
                "Next.js frontend",
            )
            variant_status, variant_html = http_get(
                f"{FRONTEND_URL}/variants/{variant_id}"
            )
            assert variant_status == 200, (
                f"Frontend variant route returned HTTP {variant_status}"
            )

            detail_status, detail_body = http_get(
                f"{BACKEND_URL}/api/v1/variants/{variant_id}"
            )
            assert detail_status == 200, (
                f"Variant endpoint returned HTTP {detail_status}"
            )
            detail = json.loads(detail_body)
            assert detail["why_matters"], (
                "Persisted why_matters missing from variant response"
            )

            report_status, report_body = http_get(
                f"{BACKEND_URL}/api/v1/variants/{variant_id}/report"
            )
            assert report_status == 200, (
                f"Report endpoint returned HTTP {report_status}"
            )
            report = json.loads(report_body)
            assert report["confidence_level"] in {"High", "Moderate", "Low"}
            assert 0.0 <= report["confidence_score"] <= 1.0
            assert report["study_agreement"] == 1.0

            acmg_status, acmg_body = http_get(
                f"{BACKEND_URL}/api/v1/variants/{variant_id}/acmg"
            )
            assert acmg_status == 200, f"ACMG endpoint returned HTTP {acmg_status}"
            acmg = json.loads(acmg_body)
            assert isinstance(acmg.get("classification"), str)
            assert isinstance(acmg.get("criteria"), list)

            provenance_status, provenance_body = http_get(
                f"{BACKEND_URL}/api/v1/variants/{variant_id}/evidence-provenance"
            )
            assert provenance_status == 200, (
                f"Evidence provenance endpoint returned HTTP {provenance_status}"
            )
            provenance = json.loads(provenance_body)
            contributions = [
                paper["contribution_pct"] for paper in provenance["papers"]
            ]
            assert contributions, "Smoke fixture should produce evidence contributions"
            contribution_sum = sum(contributions)
            assert abs(contribution_sum - 100.0) < 0.1, (
                f"Per-paper contributions sum to {contribution_sum:.4f}%, not 100%"
            )

            for route, body in (
                ("/", home_html),
                (f"/variants/{variant_id}", variant_html),
            ):
                text = body.decode("utf-8", errors="replace")
                assert "Internal Server Error" not in text, (
                    f"Server error in rendered {route}"
                )
                assert "Application error" not in text, (
                    f"SSR error in rendered {route}"
                )

            print(
                f"E2E smoke passed: variant {variant_id}; API, confidence, ACMG, "
                "normalized provenance, home page, and variant page verified."
            )
        return 0
    except Exception as exc:
        print(f"E2E smoke failed: {exc}", file=sys.stderr)
        raise
    finally:
        for process in reversed(processes):
            terminate_process(process)
        for log_handle in log_handles:
            log_handle.close()
        remove_test_database()


if __name__ == "__main__":
    raise SystemExit(main())
