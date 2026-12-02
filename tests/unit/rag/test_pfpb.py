"""Contratos PFPB, revisão humana, atualização e filtros vetoriais sem rede."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from rag.pfpb.data import (
    Release,
    apply_decision,
    content_hash,
    dataset_hash,
    extract_workbook,
    map_url,
    maps_url_valid,
    normalize_phone,
    normalize_record,
    publish,
    read,
    write,
    write_jsonl,
)
from rag.pfpb.search import IndexUnavailableError, VectorIndex, build_index, search_pfpb
from scripts.eval.eval_pfpb_matrix import evaluate, freeze
from scripts.ingest.pfpb_pipeline import panel, save_decisions


def record(
    name: str = "Drogaria Teste", address: str = "Q 1 Lote 2", bairro: str = "Asa Sul"
) -> dict[str, Any]:
    aliases = {
        "version": "fixture-v1",
        "aliases": {"asa sul": {"ra": "Plano Piloto", "subarea": "Asa Sul"}},
    }
    source = {
        "source_url": "https://example.org/fixture",
        "source_file_sha256": "fixture",
        "source_declared_updated_at": "2026-06-01",
        "source_collected_at_utc": "2026-11-30",
    }
    return normalize_record(
        {"id": "00447821001142", "name": name, "address": address},
        {"original_neighborhood": bairro, "sheet": "Fixture", "row": 14},
        aliases,
        source,
    )


def decision(row: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    return (
        dict(
            status="approved",
            reviewer="Synthetic test reviewer",
            rationale="Fixture only",
            reviewed_at_utc="2026-11-30",
            content_sha256=row["content_sha256"],
        )
        | kwargs
    )


def approved(tmp_path: Path, rows: list[dict[str, Any]] | None = None) -> Release:
    rows = rows or [record(), record("Drogaria Outra", "Q 2 Lote 1")]
    write_jsonl(tmp_path / "curation/candidates.jsonl", rows)
    write(
        tmp_path / "curation/decisoes-revisao.json",
        {r["establishment_id"]: decision(r) for r in rows},
    )
    write(
        tmp_path / "curation/batch.json",
        {"source": rows[0]["source"], "canonical_dataset_sha256": dataset_hash(rows)},
    )
    publish(tmp_path / "curation", tmp_path / "release")
    return Release.load(tmp_path / "release")


def test_canonical_hash_ignores_row_order_and_collection_time() -> None:
    a, b = record(), record(address="Q 2")
    changed = a | {
        "source_row": 99,
        "source": {"retrieved_at": "tomorrow"},
        "review_status": "approved",
    }
    assert content_hash(a) == content_hash(changed)
    assert dataset_hash([a, b]) == dataset_hash([b, changed])
    assert content_hash(a) != content_hash(a | {"address": "Q 9"})


def test_unknown_ra_and_missing_cep() -> None:
    row = record(bairro="SETOR COMERCIAL")
    assert row["ra_canonica"] is None and row["cep_digits"] is None
    assert "unmapped_ra" in row["inconsistencies"]
    assert record()["ra_canonica"] == "Plano Piloto"


def test_coordinates_precision_separate_from_verification() -> None:
    row = record() | {
        "latitude": -15.8,
        "longitude": -47.9,
        "coord_source": "fixture",
        "coord_precision": "geocoded_cep",
        "coord_verified": True,
    }
    assert "query=-15.8" not in map_url(row)
    row["coord_precision"] = "geocoded_address"
    assert "query=-15.8" in map_url(row)


def test_gate_pending_and_invalidated_hash(tmp_path: Path) -> None:
    row = record()
    write_jsonl(tmp_path / "curation/candidates.jsonl", [row])
    write(tmp_path / "curation/decisoes-revisao.json", {})
    with pytest.raises(ValueError, match="pendências"):
        publish(tmp_path / "curation", tmp_path / "release")
    with pytest.raises(ValueError, match="mudou"):
        apply_decision(row | {"content_sha256": "changed"}, decision(row))
    assert not (tmp_path / "release").exists()


def test_human_correction_preserves_official_and_changes_hash() -> None:
    row = record()
    result = apply_decision(row, decision(row, status="corrected", corrections={"address": "Q 20"}))
    assert result["official"] == row["official"]
    assert result["content_sha256"] != row["content_sha256"]


def test_missing_from_source_requires_explicit_decision() -> None:
    row = record() | {"change_type": "missing_from_source"}
    with pytest.raises(ValueError, match="missing_action"):
        apply_decision(row, decision(row))
    kept = apply_decision(row, decision(row, missing_action="keep_with_caveat"))
    assert kept["source_caveat"] == "missing_from_latest_source"


def test_release_immutable_and_tamper_rejected(tmp_path: Path) -> None:
    release = approved(tmp_path)
    with pytest.raises(ValueError, match="existente"):
        publish(tmp_path / "curation", tmp_path / "release")
    (release.folder / "chunks.jsonl").write_text("{}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Hash"):
        Release.load(release.folder)


def test_count_and_pagination_do_not_truncate(tmp_path: Path) -> None:
    release = approved(tmp_path, [record(address=f"Q {n}") for n in range(12)])
    count = search_pfpb("", release, mode="count", filters={"ra_canonica": "Plano Piloto"})
    assert count["total_filtered"] == 12 and count["records"] == []
    first = search_pfpb("", release, mode="listing")
    assert len(first["records"]) == 5 and first["next_offset"] == 5
    assert len(search_pfpb("", release, mode="listing", offset=10)["records"]) == 2


class FakeIndex:
    def __init__(self, release: Release) -> None:
        self.fingerprint = release.manifest["release_fingerprint"]
        self.received: set[str] = set()

    def rank(self, question: str, eligible: set[str], limit: int) -> list[tuple[str, float]]:
        self.received = eligible
        return [(key, 0.99) for key in sorted(eligible)]


def test_filter_before_vector_selection(tmp_path: Path) -> None:
    release = approved(tmp_path, [record(), record(address="Q 20", bairro="GENÉRICO")])
    index = FakeIndex(release)
    result = search_pfpb(
        "teste", release, strategy="hybrid", index=index, filters={"ra_canonica": "Plano Piloto"}
    )
    expected = {release.records[0]["establishment_id"]}
    assert index.received == expected
    assert {r["establishment_id"] for r in result["records"]} == expected


def test_missing_vector_no_fallback_and_empty_filters(tmp_path: Path) -> None:
    release = approved(tmp_path)
    with pytest.raises(IndexUnavailableError):
        search_pfpb("teste", release, strategy="vector")
    result = search_pfpb("teste", release, filters={"cep_digits": "70000000"})
    assert result["status"] == "no_results"
    assert search_pfpb("zzzxxyy", release)["status"] == "no_results"


def test_no_claim_stock_or_nearest(tmp_path: Path) -> None:
    release = approved(tmp_path)
    assert search_pfpb("estoque losartana", release)["status"] == "unavailable_info"
    assert search_pfpb("mais próxima", release, mode="nearby")["status"] == "missing_location"
    assert (
        search_pfpb(
            "mais próxima", release, mode="nearby", filters={"ra_canonica": "Plano Piloto"}
        )["status"]
        == "unavailable_info"
    )


def test_panel_safe_payload_and_import_validation(tmp_path: Path) -> None:
    row = record(name="</script><script>alert(1)</script>")
    write_jsonl(tmp_path / "candidates.jsonl", [row])
    write(tmp_path / "decisoes-revisao.json", {})
    write(tmp_path / "batch.json", {})
    assert "\\u003c/script>" in panel(tmp_path).read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        save_decisions(
            tmp_path, {row["establishment_id"]: decision(row, corrections={"active": True})}
        )


def test_freeze_requires_review_and_no_group_leak(tmp_path: Path) -> None:
    case = {
        "case_id": "dev",
        "question": "teste",
        "mode": "ranked",
        "filters": {},
        "expected_status": "matched",
        "expected_ids": [],
        "group": "one",
        "review_status": "pending",
    }
    write_jsonl(tmp_path / "dev.jsonl", [case])
    write_jsonl(tmp_path / "test.jsonl", [case | {"case_id": "test"}])
    with pytest.raises(ValueError, match="aprovado"):
        freeze(
            tmp_path / "dev.jsonl",
            tmp_path / "test.jsonl",
            tmp_path / "protocol.json",
            "tester",
            {},
        )
    case["review_status"] = "approved"
    write_jsonl(tmp_path / "dev.jsonl", [case])
    write_jsonl(tmp_path / "test.jsonl", [case | {"case_id": "test"}])
    with pytest.raises(ValueError, match="Grupos"):
        freeze(
            tmp_path / "dev.jsonl",
            tmp_path / "test.jsonl",
            tmp_path / "protocol.json",
            "tester",
            {},
        )


def test_benchmark_failure_counts_not_discarded(tmp_path: Path) -> None:
    release = approved(tmp_path)
    cases = [
        {
            "case_id": "bad",
            "question": "teste",
            "mode": "ranked",
            "filters": {},
            "expected_status": "matched",
            "expected_ids": [release.records[0]["establishment_id"]],
        }
    ]
    result = evaluate(cases, release, "vector", None, {"limit": 5})
    assert result["metrics"]["failures"] == 1 and result["metrics"]["Hit@1"] == 0


class FixtureEmbeddings:
    def __init__(self) -> None:
        self.calls = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        return [[1.0, 0.0, 0.0] for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return [1.0, 0.0, 0.0]


def test_real_chroma_filter_and_embedding_cache(tmp_path: Path) -> None:
    release = approved(tmp_path)
    embeddings = FixtureEmbeddings()
    path = build_index(release, tmp_path / "vectors", "fixture-only", embeddings)
    index = VectorIndex(release, path, "fixture-only", embeddings)
    selected = {release.records[0]["establishment_id"]}
    assert [key for key, _ in index.rank("fixture", selected, 5)] == list(selected)
    calls = embeddings.calls
    build_index(release, tmp_path / "vectors", "fixture-only", embeddings)
    assert embeddings.calls == calls
    metadata = read(path / "index.json")
    assert metadata["reused_chunks"] == 2


def test_chat_catalog_not_misrouted_and_missing_release(monkeypatch: Any) -> None:
    import rag.pfpb.chat as chat

    assert not chat.location_intent("Quais medicamentos constam na Farmácia Popular?")
    assert chat.location_intent("Quais farmácias populares existem em Taguatinga?")
    monkeypatch.setattr(chat, "_env", lambda: {})
    assert chat.reply("Losartana consta na Farmácia Popular?", {}) is None
    answer = chat.reply("Onde fica a Farmácia Popular?", {})
    assert answer is not None and "não habilitado" in answer


def test_chat_entrypoint_routes_pfpb_before_ubs_location(monkeypatch: Any) -> None:
    import rag.consolidated.chat as conversation
    import rag.pfpb.chat as chat

    monkeypatch.setattr(chat, "_env", lambda: {})
    monkeypatch.setattr(conversation, "matches_prompt_injection", lambda _: False)
    monkeypatch.setattr(conversation, "matches_clinical_guardrail", lambda *args: False)
    answer = conversation.ask(
        "Onde fica Farmácia Popular no CEP 70000-000?",
        cast(Any, None),
        [],
        {},
        cast(Any, None),
        {},
        generate=False,
    )
    assert "não habilitado" in answer and "UBS de referência" not in answer


def test_chat_subarea_and_ra_without_records(tmp_path: Path, monkeypatch: Any) -> None:
    import rag.pfpb.chat as chat

    release = approved(tmp_path, [record(), record(address="Q 9", bairro="GENÉRICO")])
    monkeypatch.setattr(chat, "_env", lambda: {"APP_PFPB_RELEASE_DIR": str(release.folder)})
    answer = chat.reply("Quantas farmácias populares existem na Asa Sul?", {})
    assert answer is not None and "encontrados: 1" in answer
    answer = chat.reply("Quais farmácias populares existem em Arapoanga?", {})
    assert answer is not None and "Nenhum cadastro" in answer


def local_package(folder: Path, rows: list[dict[str, Any]]) -> Path:
    """Fixture do contrato do parser externo; não é planilha oficial nem Gold real."""
    import hashlib

    local = folder / "local"
    local.mkdir(parents=True, exist_ok=True)
    (local / "raw").mkdir(exist_ok=True)
    (local / "cache").mkdir(exist_ok=True)
    (local / "pipeline.py").write_text(
        'import json\ndef workbook(path):\n return json.loads(path.read_text(encoding="utf-8"))\n',
        encoding="utf-8",
    )
    sheet = [
        {
            "sheet": "Fixture",
            "rows": [
                {"row": 11, "cells": {"B": "Data da atualização: 01 de junho de 2026"}},
                {
                    "row": 13,
                    "cells": {
                        "B": "UF",
                        "D": "MUNICÍPIO",
                        "E": "CNPJ",
                        "F": "FARMÁCIA",
                        "G": "ENDEREÇO",
                        "H": "BAIRRO",
                    },
                },
                *[
                    {
                        "row": 14 + i,
                        "cells": {
                            "B": "DF",
                            "D": "BRASILIA",
                            "E": r["cnpj_digits"],
                            "F": r["name"],
                            "G": r["address"],
                            "H": r["bairro_original"],
                        },
                    }
                    for i, r in enumerate(rows)
                ],
            ],
        }
    ]
    write(local / "raw/primary.xlsx", sheet)
    binary = hashlib.sha256((local / "raw/primary.xlsx").read_bytes()).hexdigest()
    write(
        local / "raw/primary.xlsx.http.json",
        {
            "sha256": binary,
            "url": "https://example.org",
            "retrieved_at": "2026-11-30",
            "headers": {},
        },
    )
    write(
        local / "df_pfpb_pharmacies_candidato.json",
        [{"id": r["cnpj_digits"], "name": r["name"], "address": r["address"]} for r in rows],
    )
    write(
        local / "cache/record_audit.json",
        [
            {"sheet": "Fixture", "row": 14 + i, "original_neighborhood": r["bairro_original"]}
            for i, r in enumerate(rows)
        ],
    )
    return local


def test_prepare_update_diff_continuity_and_provenance(tmp_path: Path) -> None:
    from rag.pfpb.data import jsonl, prepare
    from scripts.ingest.pfpb_pipeline import ALIASES

    local = local_package(tmp_path, [record()])
    curation = tmp_path / "curation"
    prepare(local, curation, ALIASES)
    rows = jsonl(curation / "candidates.jsonl")
    write(curation / "decisoes-revisao.json", {r["establishment_id"]: decision(r) for r in rows})
    publish(curation, tmp_path / "release")
    assert prepare(local, curation, ALIASES, tmp_path / "release")["event"] == "unchanged"
    # Mudar somente bytes preserva hash canônico e aprovação.
    p = local / "raw/primary.xlsx"
    p.write_text(p.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    import hashlib

    meta = read(local / "raw/primary.xlsx.http.json")
    meta["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    write(local / "raw/primary.xlsx.http.json", meta)
    assert (
        prepare(local, curation, ALIASES, tmp_path / "release")["event"] == "xlsx_formatting_only"
    )
    assert len(read(curation / "decisoes-revisao.json")) == 1
    # Nova data declarada é metadado; não é mera formatação.
    sheet = read(p)
    sheet[0]["rows"][0]["cells"]["B"] = "Data da atualização: 02 de junho de 2026"
    write(p, sheet)
    meta["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    write(local / "raw/primary.xlsx.http.json", meta)
    assert prepare(local, curation, ALIASES, tmp_path / "release")["event"] == "provenance_updated"
    local_package(tmp_path, [record(address="Q 99")])
    sheet = read(p)
    sheet[0]["rows"][0]["cells"]["B"] = "Data da atualização: 03 de junho de 2026"
    write(p, sheet)
    meta["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    write(local / "raw/primary.xlsx.http.json", meta)
    assert prepare(local, curation, ALIASES, tmp_path / "release")["event"] == "data_changed"
    rows = jsonl(curation / "candidates.jsonl")
    assert {r["change_type"] for r in rows} == {"modified"}
    assert len(read(curation / "differences.json")["missing_records"]) == 0
    assert len(read(curation / "differences.json")["previous_address_records"]) == 1
    assert rows[0]["possible_previous_ids"]
    assert read(curation / "decisoes-revisao.json") == {}


def test_prepare_failed_source_preserves_candidate(tmp_path: Path) -> None:
    from rag.pfpb.data import prepare
    from scripts.ingest.pfpb_pipeline import ALIASES

    local = local_package(tmp_path, [record()])
    prepare(local, tmp_path / "curation", ALIASES)
    before = (tmp_path / "curation/candidates.jsonl").read_bytes()
    (local / "raw/primary.xlsx").write_text("corrupted", encoding="utf-8")
    with pytest.raises(ValueError, match="Hash"):
        prepare(local, tmp_path / "curation", ALIASES)
    assert (tmp_path / "curation/candidates.jsonl").read_bytes() == before


def test_october_header_mapping_without_fixed_columns() -> None:
    book = [
        {
            "sheet": "Planilha1",
            "rows": [
                {"row": 3, "cells": {"A": "Data : 02/10/2026"}},
                {
                    "row": 4,
                    "cells": {
                        "C": "CNPJ",
                        "X": "Razão Social",
                        "D": "Endereço",
                        "Z": "Bairro",
                        "J": "Município",
                        "F": "UF",
                    },
                },
                {
                    "row": 5,
                    "cells": {
                        "C": "00.447.821/0011-42",
                        "X": "Drogaria",
                        "D": "Q 1",
                        "Z": "Asa Sul",
                        "J": "Brasília",
                        "F": "DF",
                    },
                },
                {
                    "row": 6,
                    "cells": {
                        "C": "00.447.821/0011-42",
                        "X": "Outra UF",
                        "D": "Rua 1",
                        "Z": "Centro",
                        "J": "Goiânia",
                        "F": "GO",
                    },
                },
            ],
        }
    ]
    date, rows = extract_workbook(book)
    assert date == "2026-10-02" and len(rows) == 1
    assert rows[0]["cnpj_digits"] == "00447821001142"
    assert rows[0]["sheet_name"] == "Planilha1" and rows[0]["source_row"] == 5
    assert rows[0]["column_mapping"]["name"] == "X"


@pytest.mark.parametrize(
    "raw,formatted",
    [
        (None, None),
        ("", None),
        ("(61) 99999-1234", "(61) 99999-1234"),
        ("+55 (61) 3333-1234", "(61) 3333-1234"),
        ("5561999991234", "(61) 99999-1234"),
    ],
)
def test_manual_phone_normalization(raw: Any, formatted: str | None) -> None:
    assert normalize_phone(raw) == formatted


@pytest.mark.parametrize(
    "raw",
    ["99999-1234", "(00) 99999-1234", "+1 202 555 0100", "(61) 89999-1234", "61 ramal 33331234"],
)
def test_invalid_phone(raw: str) -> None:
    with pytest.raises(ValueError, match="Telefone"):
        normalize_phone(raw)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.google.com/maps/place/Farmacia",
        "https://maps.app.goo.gl/abc",
        "https://maps.google.com/?q=Brasilia",
        "https://www.google.com.br/maps/search/?api=1&query=DF",
    ],
)
def test_valid_maps_domains(url: str) -> None:
    assert maps_url_valid(url)


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "http://www.google.com/maps/",
        "https://www.google.com.attacker.test/maps/",
        "https://www.google.com/search?q=x",
        "https://attacker.test/maps/",
        "https://name@www.google.com/maps/",
    ],
)
def test_invalid_maps_domains(url: str) -> None:
    assert not maps_url_valid(url)
    row = record()
    with pytest.raises(ValueError, match="Maps"):
        apply_decision(row, decision(row, status="corrected", corrections={"google_maps_url": url}))


def test_maps_manual_persist_and_explicit_regeneration(tmp_path: Path) -> None:
    row = record()
    manual = "https://maps.app.goo.gl/exemploPublico"
    correction = decision(
        row,
        status="corrected",
        corrections={
            "google_maps_url": manual,
            "phone": "+55 61 999991234",
            "name": "Nome revisado",
        },
    )
    result = apply_decision(row, correction)
    assert result["google_maps_url"] == manual and result["google_maps_url_kind"] == "manual"
    assert result["phone"] == "(61) 99999-1234" and not result["coord_verified"]
    assert result["latitude"] is None
    write_jsonl(tmp_path / "candidates.jsonl", [row])
    save_decisions(tmp_path, {row["establishment_id"]: correction})
    result2 = apply_decision(row, read(tmp_path / "decisoes-revisao.json")[row["establishment_id"]])
    assert result2["google_maps_url"] == manual
    # Um cadastro com link manual não o perde ao corrigir outro campo.
    next_result = apply_decision(
        result, decision(result, status="corrected", corrections={"address": "Q 100"})
    )
    assert next_result["google_maps_url"] == manual
    generated = apply_decision(
        result,
        decision(
            result,
            status="corrected",
            corrections={"google_maps_url_kind": "generated_search", "name": "Nome novo"},
        ),
    )
    assert generated["google_maps_url"] == map_url(generated)
    assert "Nome%20novo" in generated["google_maps_url"]


def test_generated_maps_tracks_address_correction() -> None:
    row = record()
    result = apply_decision(
        row, decision(row, status="corrected", corrections={"address": "Q 99/SN"})
    )
    assert result["google_maps_url"] != row["google_maps_url"]
    assert "Q%2099%2FSN" in result["google_maps_url"]


def test_source_date_regression_preserves_october_curation(tmp_path: Path) -> None:
    import hashlib

    from rag.pfpb.data import prepare
    from scripts.ingest.pfpb_pipeline import ALIASES

    local = local_package(tmp_path, [record()])
    path = local / "raw/primary.xlsx"
    book = read(path)
    book[0]["rows"][0]["cells"]["B"] = "Data : 02/10/2026"
    write(path, book)
    meta = read(local / "raw/primary.xlsx.http.json")
    meta.update(
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        url=None,
        source_kind="user_provided_file",
        source_filename="outubro.xlsx",
    )
    write(local / "raw/primary.xlsx.http.json", meta)
    curation = tmp_path / "curation"
    prepare(local, curation, ALIASES)
    before = (curation / "candidates.jsonl").read_bytes()
    local_package(tmp_path, [record()])
    with pytest.raises(ValueError, match="Regressão"):
        prepare(local, curation, ALIASES)
    assert (curation / "candidates.jsonl").read_bytes() == before
    assert read(curation / "batch.json")["source"]["source_url"] is None


def test_preconfigured_reviewer_does_not_sign_decisions(tmp_path: Path) -> None:
    row = record()
    write_jsonl(tmp_path / "candidates.jsonl", [row])
    write(tmp_path / "decisoes-revisao.json", {})
    write(tmp_path / "batch.json", {})
    content = panel(tmp_path).read_text(encoding="utf-8")
    assert '"default_reviewer": "Jhiovana"' in content
    assert 'id="editMapsUrl"' in content and 'id="editPhone"' in content
    assert read(tmp_path / "decisoes-revisao.json") == {}


@pytest.mark.skipif(__import__("os").name != "nt", reason="Repetição exclusiva do Windows")
def test_publication_retries_transient_windows_rename(tmp_path: Path, monkeypatch: Any) -> None:
    original = Path.rename
    attempts = []

    def rename(path: Path, target: Any) -> Path:
        if path.name == "release":
            attempts.append(target)
            if len(attempts) == 1:
                raise PermissionError("Synthetic transient lock")
        return original(path, target)

    monkeypatch.setattr(Path, "rename", rename)
    release = approved(tmp_path)
    assert len(attempts) == 2 and len(release.records) == 2


def test_source_url_confirmation_keeps_content_and_reviews(tmp_path: Path) -> None:
    from rag.pfpb.data import jsonl, prepare
    from scripts.ingest.pfpb_pipeline import ALIASES

    local = local_package(tmp_path, [record()])
    output = tmp_path / "curation"
    prepare(local, output, ALIASES)
    rows = jsonl(output / "candidates.jsonl")
    save_decisions(output, {rows[0]["establishment_id"]: decision(rows[0])})
    before = read(output / "batch.json")["canonical_dataset_sha256"]
    metadata = read(local / "raw/primary.xlsx.http.json")
    metadata.update(
        url="https://www.gov.br/saude/download",
        source_page_url="https://www.gov.br/saude/publicacao/view",
        source_kind="official_download",
    )
    write(local / "raw/primary.xlsx.http.json", metadata)
    report = prepare(local, output, ALIASES)
    assert report["event"] == "provenance_updated"
    assert report["canonical_dataset_sha256"] == before
    assert len(read(output / "decisoes-revisao.json")) == 1


def test_review_suggestion_actions_and_no_mutation() -> None:
    from rag.pfpb.data import digest
    from rag.pfpb.suggestions import suggest_review

    aliases = {"version": "fixture", "aliases": {}}
    row = record()
    before = digest(row)
    assert suggest_review(row, aliases)["action"] == "approved"
    assert digest(row) == before and row["review_status"] == "pending"
    test_row = record(name="DATASUS CADASTRADA PARA TESTES HOMOLOGACAO")
    suggestion = suggest_review(test_row, aliases)
    assert suggestion["action"] == "rejected" and suggestion["evidence"][0]["field"] == "name"
    assert suggest_review(record(address=""), aliases)["action"] == "suspended"
    invalid = record() | {"cnpj_digits": "00000000000000"}
    assert suggest_review(invalid, aliases)["action"] == "rejected"


def test_review_suggestion_ra_needs_unique_evidence() -> None:
    from rag.pfpb.suggestions import suggest_review

    aliases = {
        "version": "fixture",
        "aliases": {"taguatinga": {"ra": "Taguatinga"}, "gama": {"ra": "Gama"}},
    }
    row = record(bairro="SETOR COMERCIAL", address="Quadra 1 Taguatinga")
    suggestion = suggest_review(row, aliases)
    assert suggestion["action"] == "corrected"
    assert suggestion["corrections"]["ra_canonica"] == "Taguatinga"
    assert suggestion["evidence"][0]["field"] == "address"
    assert (
        apply_decision(
            row, decision(row, status="corrected", corrections=suggestion["corrections"])
        )["ra_canonica"]
        == "Taguatinga"
    )
    ambiguous = record(bairro="SETOR COMERCIAL", address="Rodovia Gama Taguatinga")
    suggestion = suggest_review(ambiguous, aliases)
    assert not suggestion["corrections"] and "manter null" in suggestion["rationale"]


def test_review_suggestion_never_invents_contacts_coordinates() -> None:
    from rag.pfpb.suggestions import suggest_review

    row = record(bairro="QUADRA 1", address="Quadra 1")
    suggestion = suggest_review(row, {"version": "fixture", "aliases": {}})
    assert not (
        {"phone", "cep_digits", "latitude", "longitude", "coord_verified"}
        & suggestion["corrections"].keys()
    )
    assert suggestion["action"] == "approved"


def test_panel_suggestions_leave_signed_decision_untouched(tmp_path: Path) -> None:
    import json
    import re

    row = record()
    write_jsonl(tmp_path / "candidates.jsonl", [row])
    ledger = {row["establishment_id"]: decision(row, reviewer="Existing reviewer")}
    write(tmp_path / "decisoes-revisao.json", ledger)
    write(tmp_path / "batch.json", {})
    html = panel(tmp_path).read_text(encoding="utf-8")
    payload = re.search(r'<script id="payload" type="application/json">(.*?)</script>', html, re.S)
    assert payload is not None
    state = json.loads(payload[1])
    assert state["suggestions"][row["establishment_id"]]["action"] == "approved"
    assert read(tmp_path / "decisoes-revisao.json") == ledger
    assert 'id="applySuggestion"' not in html and 'id="saveDraftDecision"' not in html
    assert 'dec?.status || suggestion?.action' not in html
    assert 'id="suggestedAction"' in html
    assert 'dec?.rationale ?? suggestion?.rationale' not in html


def test_rules_reply_degrades_gracefully_without_complementary_module(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from rag.pfpb.chat import reply

    monkeypatch.setenv("APP_PFPB_COMPLEMENTARY_RELEASE_DIR", str(tmp_path / "missing"))
    answer = reply("Quais documentos preciso para a Farmácia Popular?", {})
    assert answer is not None and "não está disponível" in answer
