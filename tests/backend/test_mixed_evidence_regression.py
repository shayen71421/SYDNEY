from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import get_db
from app.main import app
from app.models.database import Base, Evidence, Gene, Paper, Variant


def test_mixed_evidence_detail_agreement_and_provenance():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine)

    def override_get_db():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestSession() as session:
            gene = Gene(symbol="MIXED_TEST", full_name="Mixed Evidence Test Gene")
            session.add(gene)
            session.flush()
            variant = Variant(
                gene_id=gene.id,
                protein_change="p.Arg1His",
                variant_type="snv",
                clinical_significance="Pathogenic",
                review_status="reviewed by expert panel",
                why_matters="Persisted mixed-evidence explanation.",
            )
            session.add(variant)
            session.flush()
            variant_id = variant.id

            records = [
                ("ClinVar", "pathogenic"),
                ("PubMed", "pathogenic"),
                ("PubMed", "pathogenic"),
                *[("PubMed", None) for _ in range(5)],
            ]
            for index, (source, classification) in enumerate(records):
                paper = Paper(
                    pmid=f"MIXED{index}",
                    title=f"{source} evidence record {index}",
                    abstract="Evidence record for mixed stance regression.",
                    year=2022,
                    study_type="Cohort Study",
                    keywords=["variant"],
                )
                session.add(paper)
                session.flush()
                session.add(
                    Evidence(
                        variant_id=variant_id,
                        paper_id=paper.id,
                        evidence_type="literature",
                        source=source,
                        classification=classification,
                        key_findings=paper.abstract,
                    )
                )
            session.commit()

        with TestClient(app) as client:
            detail = client.get(f"/api/v1/variants/{variant_id}")
            assert detail.status_code == 200
            assert detail.json()["why_matters"] == (
                "Persisted mixed-evidence explanation."
            )

            report = client.get(f"/api/v1/variants/{variant_id}/report")
            assert report.status_code == 200
            assert report.json()["study_agreement"] == 1.0

            provenance = client.get(
                f"/api/v1/variants/{variant_id}/evidence-provenance"
            )
            assert provenance.status_code == 200
            percentages = [
                paper["contribution_pct"]
                for paper in provenance.json()["papers"]
            ]
            assert len(percentages) == 8
            assert abs(sum(percentages) - 100.0) < 0.1
    finally:
        app.dependency_overrides.pop(get_db, None)
        test_engine.dispose()
