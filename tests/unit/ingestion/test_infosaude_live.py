from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from requests.adapters import HTTPAdapter

import ingestion.infosaude_live as live_source
import rag.cli as cli
from ingestion.infosaude_live import UBS, decode_dsr, query_body
from rag.core.config import Settings
from rag.legacy.live import PRODUCTS, live_reply
from rag.legacy.release import Release

RELEASE = Path(__file__).resolve().parents[3] / "data/releases/rag-lote-1-aprovado-2026-11-05"


def test_dsr_decodes_dictionaries_repeat_and_null() -> None:
    payload: dict[str, Any] = {
        "results": [
            {
                "result": {
                    "data": {
                        "dsr": {
                            "DS": [
                                {
                                    "ValueDicts": {"D0": ["A", "B"]},
                                    "PH": [
                                        {
                                            "DM0": [
                                                {"S": [{"DN": "D0"}, {}], "C": [0, 12]},
                                                {"C": [1], "R": 2},
                                                {"C": [7], "Ø": 1},
                                            ]
                                        }
                                    ],
                                }
                            ]
                        }
                    }
                }
            }
        ]
    }
    assert decode_dsr(payload, ("product", "amount")) == [
        {"product": "A", "amount": 12},
        {"product": "B", "amount": 12},
        {"product": None, "amount": 7},
    ]


def test_ubs_query_filters_only_approved_product_codes() -> None:
    payload = query_body(UBS, 5000, tuple(code for code, _ in PRODUCTS.values()))
    command = payload["queries"][0]["Query"]["Commands"][0]["SemanticQueryDataShapeCommand"]
    values = command["Query"]["Where"][0]["Condition"]["In"]["Values"]
    assert len(values) == 6
    assert {item[0]["Literal"]["Value"].strip("'") for item in values} == {
        code for code, _ in PRODUCTS.values()
    }


def test_stock_answer_uses_dated_record_and_unit_address() -> None:
    release = Release.load(RELEASE)
    snapshot = {
        "fetched_at_utc": datetime.now(UTC).isoformat(),
        "sources": {
            "ubs": "https://info.saude.df.gov.br/ubs",
            "locations": "https://info.saude.df.gov.br",
        },
        "ubs_stock": [
            {
                "i_cod_produto": "694",
                "i_desc_produto": "SINVASTATINA COMPRIMIDO 20 MG",
                "i_qtd_rede": 20,
                "data_extracao": int(datetime.now(UTC).timestamp() * 1000),
                "i_desc_local_estoque": "FARMÁCIA - UBS 1 - DCCP",
                "cnes": "263680",
                "i_desc_radf": "Plano Piloto",
            }
        ],
        "locations": [
            {
                "cnes": "0263680",
                "nome_fanta": "UBS 01 DCCP",
                "logradouro": "Rua Central",
                "numero": "1",
                "bairro": "Plano Piloto",
                "latitude": "-15.8",
                "longitude": "-47.9",
            }
        ],
    }
    answer = live_reply("Onde tem estoque de sinvastatina 20 mg comprimido?", release, snapshot)
    assert answer is not None
    assert "UBS 01 DCCP" in answer
    assert "Rua Central" in answer
    assert "Extração do painel" in answer
    assert "BRT" in answer
    assert "data não informada" not in answer
    assert "Fonte: https://info.saude.df.gov.br/ubs" in answer
    assert "maps/search" in answer


def test_stock_without_snapshot_does_not_claim_availability() -> None:
    release = Release.load(RELEASE)
    answer = live_reply("Sinvastatina 20 mg comprimido tem estoque?", release, None)
    assert answer is not None
    assert "não sincronizados" in answer


def test_natural_question_which_pharmacy_has_stock_routes_to_live_stock() -> None:
    release = Release.load(RELEASE)
    answer = live_reply("Qual farmácia tem glibenclamida 5 mg?", release, {})
    assert answer is not None
    assert "Formas disponíveis neste recorte: comprimido" in answer


def test_stock_question_starting_with_tem_does_not_fall_through_to_rag() -> None:
    release = Release.load(RELEASE)
    answer = live_reply("tem fluconazol cápsula em Planaltina?", release, {})
    assert answer is not None
    assert "Não localizado no recorte consultado" in answer


def test_sync_preserves_previous_snapshot_if_panel_is_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class IncompleteClient:
        def fetch(
            self, panel: Any, *, limit: int, product_codes: tuple[str, ...] = ()
        ) -> list[dict[str, Any]]:
            if panel is UBS:
                return [{"i_cod_produto": "694"}]
            return [{"sample": "data"}]

    path = tmp_path / "snapshot.json"
    path.write_text("previous snapshot", encoding="utf-8")
    monkeypatch.setattr(live_source, "InfoSaudeLiveClient", IncompleteClient)
    with pytest.raises(ValueError, match="códigos solicitados"):
        live_source.sync_snapshot(path, tuple(code for code, _ in PRODUCTS.values()))
    assert path.read_text(encoding="utf-8") == "previous snapshot"


@pytest.mark.parametrize("documental", [False, True])
def test_chat_syncs_before_accepting_questions_even_in_documental_mode(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    documental: bool,
) -> None:
    events: list[str] = []

    def fake_sync(path: Path, product_codes: tuple[str, ...]) -> dict[str, Any]:
        events.append("sync")
        assert len(product_codes) == 6
        return {"ceaf_stock": [], "ubs_stock": [], "locations": []}

    def fake_input(prompt: str) -> str:
        events.append("input")
        return "sair"

    monkeypatch.setattr(cli, "sync_snapshot", fake_sync)
    monkeypatch.setattr("builtins.input", fake_input)
    monkeypatch.setattr(
        cli,
        "get_settings",
        lambda: Settings(
            google_api_key="",
            rag_chat_model="test-model",
            rag_embedding_model="test-embedding",
            rag_release_dir=RELEASE,
            rag_vector_dir=Path("vectorstore"),
            rag_top_k=5,
        ),
    )
    argv = ["app.py", "chat"] + (["--documental"] if documental else [])
    monkeypatch.setattr("sys.argv", argv)

    assert cli.main() == 0
    assert events == ["sync", "input"]
    assert "InfoSaúde sincronizado" in capsys.readouterr().out


def test_legacy_chat_falls_back_to_catalog_if_vector_index_cannot_open(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    release = Release.load(RELEASE)
    monkeypatch.setattr(cli, "google_embeddings", lambda *args: object())

    def fail_open(*args: Any) -> Any:
        raise RuntimeError("offline")

    monkeypatch.setattr(cli, "open_index", fail_open)
    settings = type(
        "SettingsStub",
        (),
        {
            "rag_embedding_model": "test",
            "google_api_key": "unused",
            "rag_vector_dir": Path("unused"),
            "rag_top_k": 5,
        },
    )()
    reply = cli._ask(
        "Sinvastatina 20 mg comprimido consta na REME?",
        release,
        settings,
        {},
        generate=False,
        documental=True,
    )
    output = capsys.readouterr().out
    assert "Busca vetorial indisponível" in output
    assert "sinvastatina 20 mg (comprimido) consta" in reply
    assert "F03" in output


def test_infosaude_live_client_configures_retry_backoff_session() -> None:
    client = live_source.InfoSaudeLiveClient()
    adapter = client.session.get_adapter("https://wabi-brazil-south-api.analysis.windows.net")
    assert isinstance(adapter, HTTPAdapter)
    retry = adapter.max_retries
    assert retry.total == 4
    assert retry.backoff_factor == 0.5
    assert set(retry.status_forcelist) >= {429, 500, 502, 503, 504}
    assert "POST" in (retry.allowed_methods or set())
