from scripts import rag_answerability_scan as scan


def test_scan_excludes_degraded_and_mismatched_scores(monkeypatch, capsys, tmp_path):
    async def ingest(*args, **kwargs):
        return None

    async def retrieve(*args, query, **kwargs):
        degraded = query == "lexical fallback"
        mismatched = query == "mixed dimensions"
        hit = {"score": 1.0, "vector_score": 0.0 if degraded or mismatched else 0.63, "file_name": "simulated.md"}
        return [hit], {"degraded": degraded, "dim_mismatch_chunks": int(mismatched)}

    monkeypatch.setattr(scan, "ingest_document", ingest)
    monkeypatch.setattr(scan, "retrieve_knowledge", retrieve)
    dataset = tmp_path / "simulated.json"
    dataset.write_text('''{
      "data_origin": "simulated", "documents": [{"id": "simulated", "title": "Simulated", "text": "Fixture",
        "queries": {"exact": ["healthy positive", "lexical fallback"], "paraphrase": [],
                    "cross_language": [], "unanswerable": ["healthy negative", "mixed dimensions"]}}]
    }''', encoding="utf-8")
    monkeypatch.setattr(scan, "DATASET", dataset)

    assert scan.main() == 1
    output = capsys.readouterr().out
    assert "degraded runs: 1 | dim mismatch: 1" in output
    assert "answerable cases: 1 | unanswerable cases: 1" in output
    assert "excluded 1 answerable and 1 unanswerable" in output
    assert "min=0.000" not in output
    assert "best utility point" not in output
