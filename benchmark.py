#!/usr/bin/env python3
"""Benchmark suite for Sydney variant retrieval pipeline.

Usage:
    python benchmark.py                   # runs all tests
    python benchmark.py --variant R175H   # run specific variant
    python benchmark.py --verbose         # show details for each check
    python benchmark.py --record          # fetch and save external responses
    python benchmark.py --offline         # replay saved responses, no network
"""

import json
import sys
import os
import argparse
import atexit
import copy
import shutil
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

OFFLINE_MODE = "--offline" in sys.argv or os.environ.get("BENCHMARK_OFFLINE") == "1"
RECORD_MODE = "--record" in sys.argv
if OFFLINE_MODE and RECORD_MODE:
    raise SystemExit("--offline and --record cannot be used together")

TEMP_DATABASE_DIR = None
if OFFLINE_MODE or RECORD_MODE:
    TEMP_DATABASE_DIR = Path(tempfile.mkdtemp(prefix="sydney-benchmark-"))
    os.environ["DATABASE_URL"] = f"sqlite:///{TEMP_DATABASE_DIR / 'benchmark.db'}"
else:
    os.environ["DATABASE_URL"] = "sqlite:///./data/benchmark.db"
os.environ["GROQ_API_KEY"] = os.environ.get("GROQ_API_KEY", "")

from sqlalchemy.orm import Session
from app.models.database import engine, Base, Variant, Gene, Evidence, Paper, Report
from app.services.variant_service import VariantAnalysisService
from app.services.evidence_scoring import EvidenceScoringService
from app.services.confidence_engine import ConfidenceEngine
from app.services.acmg_service import ACMGService

Base.metadata.create_all(bind=engine)
from sqlalchemy.orm import sessionmaker
SessionLocal = sessionmaker(bind=engine)


def _cleanup_temporary_database():
    engine.dispose()
    if TEMP_DATABASE_DIR:
        shutil.rmtree(TEMP_DATABASE_DIR, ignore_errors=True)


atexit.register(_cleanup_temporary_database)

BENCHMARK_FIXTURES = REPO_ROOT / "benchmark_fixtures.json"
FIXTURE_VERSION = 1


PASS = "PASS"
FAIL = "FAIL"
BOLD = "\033[1m"
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
RESET = "\033[0m"


def color(s, c):
    return f"{c}{s}{RESET}"


def _load_fixture_file():
    if not BENCHMARK_FIXTURES.is_file():
        raise FileNotFoundError(
            f"Offline benchmark fixtures not found: {BENCHMARK_FIXTURES}"
        )
    with BENCHMARK_FIXTURES.open() as f:
        document = json.load(f)
    if document.get("version") != FIXTURE_VERSION:
        raise ValueError(
            f"Unsupported benchmark fixture version: {document.get('version')}"
        )
    if not isinstance(document.get("variants"), dict):
        raise ValueError("Fixture file must contain a 'variants' object")
    return document


def _save_fixture_file(document):
    temporary_path = BENCHMARK_FIXTURES.with_suffix(".json.tmp")
    temporary_path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
    temporary_path.replace(BENCHMARK_FIXTURES)


def _install_offline_responses(service, fixture, query):
    required = {"clinvar", "pubmed", "gnomad"}
    missing = required - fixture.keys()
    if missing:
        raise ValueError(
            f"Fixture for {query} is missing service responses: {sorted(missing)}"
        )

    service.clinvar.fetch_variant_data = (
        lambda *args, **kwargs: copy.deepcopy(fixture["clinvar"])
    )
    service.pubmed.search_papers = (
        lambda *args, **kwargs: copy.deepcopy(fixture["pubmed"])
    )
    service.gnomad.fetch_frequency = (
        lambda *args, **kwargs: copy.deepcopy(fixture["gnomad"])
    )


def _capture_service_response(name, method, responses):
    def capture(*args, **kwargs):
        response = method(*args, **kwargs)
        responses[name] = copy.deepcopy(response)
        return response

    return capture


def run_benchmark(variant_filter=None, verbose=False, offline=False, record=False):
    bm_path = Path(__file__).resolve().parent / "benchmark.json"
    with open(bm_path) as f:
        cases = json.load(f)

    fixture_document = None
    if offline:
        fixture_document = _load_fixture_file()
    elif record:
        if BENCHMARK_FIXTURES.is_file():
            fixture_document = _load_fixture_file()
        else:
            fixture_document = {"version": FIXTURE_VERSION, "variants": {}}

    results = {"pass": 0, "fail": 0, "total": 0, "checks": 0, "details": []}

    for case in cases:
        query = case["variant"]
        expected = case["expected"]

        if variant_filter and variant_filter.lower() not in query.lower():
            continue

        results["total"] += 1
        case_result = {"variant": query, "checks": [], "pass": True}
        db: Session = SessionLocal()

        try:
            service = VariantAnalysisService(db)
            fixture = (
                fixture_document["variants"].get(query)
                if fixture_document is not None
                else None
            )
            if offline:
                if fixture is None:
                    raise ValueError(f"No offline fixture exists for {query}")
                _install_offline_responses(service, fixture, query)
            elif record:
                # A recording run must refresh live service responses without
                # deleting or modifying the user's normal disk caches.
                for external_service in (
                    service.clinvar,
                    service.pubmed,
                    service.gnomad,
                ):
                    external_service._load_cache = lambda key: None
                service_responses = {
                    "clinvar": None,
                    "pubmed": [],
                    "gnomad": None,
                }
                service.clinvar.fetch_variant_data = _capture_service_response(
                    "clinvar",
                    service.clinvar.fetch_variant_data,
                    service_responses,
                )
                service.pubmed.search_papers = _capture_service_response(
                    "pubmed",
                    service.pubmed.search_papers,
                    service_responses,
                )
                service.gnomad.fetch_frequency = _capture_service_response(
                    "gnomad",
                    service.gnomad.fetch_frequency,
                    service_responses,
                )
            analysis = service.analyze_variant(query)
            if record:
                fixture_document["variants"][query] = service_responses
                _save_fixture_file(fixture_document)

            if not analysis:
                print(f"  {color('ERROR', RED)} Could not parse variant: {query}")
                case_result["pass"] = False
                case_result["checks"].append({"check": "parse", "status": FAIL, "detail": "Parsing failed"})
                results["fail"] += 1
                results["details"].append(case_result)
                continue

            variant = analysis["variant"]
            gene = analysis["gene"]

            scoring = EvidenceScoringService(db)
            scoring.score_evidence_for_variant(variant.id)

            engine = ConfidenceEngine(db)
            confidence = engine.calculate_confidence(variant.id)
            evidence_count = db.query(Evidence).filter(Evidence.variant_id == variant.id).count()

            checks = []

            min_p = expected["min_papers"]
            passed = evidence_count >= min_p
            checks.append({
                "check": f"papers >= {min_p}",
                "status": PASS if passed else FAIL,
                "got": evidence_count,
            })
            if not passed:
                case_result["pass"] = False

            cl = confidence["level"]
            passed_cl = cl in expected["confidence"]
            checks.append({
                "check": f"confidence in {expected['confidence']}",
                "status": PASS if passed_cl else FAIL,
                "got": cl,
            })
            if not passed_cl:
                case_result["pass"] = False

            cs = variant.clinical_significance
            ecs = expected["clinical_significance"]
            if ecs is None:
                passed_cs = cs is None or cs == ""
            else:
                passed_cs = (cs or "").lower() == ecs.lower()
            checks.append({
                "check": f"clinical_significance == '{ecs}'",
                "status": PASS if passed_cs else FAIL,
                "got": cs or "",
            })
            if not passed_cs:
                case_result["pass"] = False

            checks.append({
                "check": "confidence_score",
                "status": PASS,
                "got": f"{confidence['score']:.3f}",
            })
            checks.append({
                "check": "evidence_volume",
                "status": PASS,
                "got": confidence["evidence_volume"],
            })
            checks.append({
                "check": "evidence_quality",
                "status": PASS,
                "got": f"{confidence['evidence_quality']:.3f}",
            })

            acmg = ACMGService(db)
            acmg_result = acmg.classify(variant.id)
            eacmg = expected.get("acmg_classification", None)
            if eacmg:
                passed_acmg = acmg_result["classification"] in eacmg if isinstance(eacmg, list) else acmg_result["classification"] == eacmg
                checks.append({
                    "check": f"ACMG classification == {eacmg}",
                    "status": PASS if passed_acmg else FAIL,
                    "got": acmg_result["classification"],
                })
                if not passed_acmg:
                    case_result["pass"] = False
                checks.append({
                    "check": "ACMG criteria count",
                    "status": PASS,
                    "got": len(acmg_result["criteria"]),
                })

            case_result["checks"] = checks
            results["checks"] += len(checks)

            if case_result["pass"]:
                results["pass"] += 1
            else:
                results["fail"] += 1

            results["details"].append(case_result)

        except Exception as e:
            print(f"  {color('ERROR', RED)} Exception for {query}: {e}")
            case_result["pass"] = False
            case_result["checks"].append({"check": "exception", "status": FAIL, "detail": str(e)})
            results["fail"] += 1
            results["details"].append(case_result)
        finally:
            db.close()

    return results


def print_report(results, verbose=False):
    print()
    print(f"{BOLD} Sydney Benchmark Results{RESET}")
    print(f"{'=' * 60}")

    for detail in results["details"]:
        variant = detail["variant"]
        status = color("PASS", GREEN) if detail["pass"] else color("FAIL", RED)
        print(f"\n  {status} {color(variant, BOLD)}")
        for c in detail["checks"]:
            s = color(c["status"], GREEN if c["status"] == PASS else RED)
            got = c.get("got", "")
            detail_str = f"  {s} {c['check']}"
            if got:
                detail_str += f"  →  {color(got, CYAN)}"
            if c.get("detail"):
                detail_str += f"  ({c['detail']})"
            if verbose or c["status"] == FAIL:
                print(detail_str)

    print()
    print(f"{'=' * 60}")
    total = results["pass"] + results["fail"]
    pct = (results["pass"] / total * 100) if total > 0 else 0
    print(f"  {color(results['pass'], GREEN)} passed  {color(results['fail'], RED)} failed  "
          f"({results['checks']} checks across {total} variants)")
    print(f"  Overall: {color(f'{pct:.0f}%', GREEN if pct >= 80 else YELLOW if pct >= 50 else RED)}")

    if results["fail"] > 0:
        print(f"\n  {color('FAILED variants:', RED)}")
        for d in results["details"]:
            if not d["pass"]:
                print(f"    {color(d['variant'], BOLD)}")
        print()
        sys.exit(1)
    else:
        print(f"  {color('All benchmarks passed.', GREEN)}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sydney Benchmark Suite")
    parser.add_argument("--variant", help="Run only variants matching this string (case-insensitive)")
    parser.add_argument("--verbose", "-v", action="store_true", help="Show all check details")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Replay benchmark_fixtures.json without external network calls",
    )
    parser.add_argument(
        "--record",
        action="store_true",
        help="Fetch live service responses and save them to benchmark_fixtures.json",
    )
    args = parser.parse_args()
    offline = args.offline or OFFLINE_MODE
    record = args.record or RECORD_MODE
    if offline and record:
        parser.error("--offline and --record cannot be used together")

    mode_label = "offline fixture replay" if offline else "live recording" if record else "live"
    print(f"{BOLD}Running Sydney benchmark suite ({mode_label})...{RESET}")
    print(
        "  Database: isolated temporary SQLite database"
        if offline or record
        else "  Database: sqlite:///./data/benchmark.db"
    )
    results = run_benchmark(
        variant_filter=args.variant,
        verbose=args.verbose,
        offline=offline,
        record=record,
    )
    print_report(results, verbose=args.verbose)
