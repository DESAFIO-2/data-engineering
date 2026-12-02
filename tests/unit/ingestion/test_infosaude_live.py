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


def test_query_body_positive_only_and_restart_tokens() -> None:
    import pytest as _pytest

    from ingestion.infosaude_live import CEAF, UBS, query_body

    body = query_body(UBS, 20000, positive_only=True, restart_tokens=[["tok-1"]])
    command = body["queries"][0]["Query"]["Commands"][0]["SemanticQueryDataShapeCommand"]
    where = command["Query"]["Where"]
    assert any(
        cond.get("Condition", {}).get("Comparison", {}).get("ComparisonKind") == 1
        and cond["Condition"]["Comparison"]["Right"]["Literal"]["Value"] == "0L"
        for cond in where
    )
    window = command["Binding"]["DataReduction"]["Primary"]["Window"]
    assert window["Count"] == 20000
    assert window["RestartTokens"] == [["tok-1"]]
    with _pytest.raises(ValueError, match="positive_only"):
        query_body(CEAF, 100, positive_only=True)


def test_fetch_all_paginates_with_restart_tokens() -> None:
    from types import SimpleNamespace

    import pytest as _pytest

    from ingestion.infosaude_live import InfoSaudeLiveClient, Panel

    panel = Panel("k", 1, "d", "e", ("i_cod_produto", "i_qtd_rede"), "u")
    seen_tokens: list[Any] = []
    pages = [
        {
            "results": [
                {
                    "result": {
                        "data": {
                            "dsr": {
                                "DS": [
                                    {
                                        "IC": False,
                                        "RT": [["tok-2"]],
                                        "PH": [
                                            {
                                                "DM0": [
                                                    {
                                                        "S": [
                                                            {"N": "G0", "T": 1},
                                                            {"N": "M0", "T": 3},
                                                        ],
                                                        "C": ["90226", 10],
                                                    }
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
        },
        {
            "results": [
                {
                    "result": {
                        "data": {
                            "dsr": {
                                "DS": [
                                    {
                                        "IC": True,
                                        "PH": [
                                            {
                                                "DM0": [
                                                    {
                                                        "S": [
                                                            {"N": "G0", "T": 1},
                                                            {"N": "M0", "T": 3},
                                                        ],
                                                        "C": ["90224", 0],
                                                    }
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
        },
    ]

    class FakeSession:
        def post(self, url: str, json: dict[str, Any], **kwargs: Any) -> Any:
            cmd = json["queries"][0]["Query"]["Commands"][0]["SemanticQueryDataShapeCommand"]
            window = cmd["Binding"]["DataReduction"]["Primary"]["Window"]
            seen_tokens.append(window.get("RestartTokens"))
            payload = pages[len(seen_tokens) - 1]
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: payload)

    rows = InfoSaudeLiveClient(session=FakeSession()).fetch_all(panel, page_size=1)  # type: ignore[arg-type]
    assert seen_tokens == [None, [["tok-2"]]]
    assert rows == [
        {"i_cod_produto": "90226", "i_qtd_rede": 10},
        {"i_cod_produto": "90224", "i_qtd_rede": 0},
    ]

    repeated = [pages[0], pages[0]]

    class LoopSession:
        def __init__(self) -> None:
            self.idx = 0

        def post(self, url: str, json: dict[str, Any], **kwargs: Any) -> Any:
            payload = repeated[min(self.idx, 1)]
            self.idx += 1
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: payload)

    with _pytest.raises(ValueError, match="RestartTokens inválido"):
        InfoSaudeLiveClient(session=LoopSession()).fetch_all(panel, page_size=1)  # type: ignore[arg-type]


def test_fetch_ubs_panel_metadata() -> None:
    from types import SimpleNamespace

    from ingestion.infosaude_live import InfoSaudeLiveClient

    payload = {
        "results": [
            {
                "result": {
                    "data": {
                        "dsr": {
                            "DS": [
                                {
                                    "PH": [
                                        {
                                            "DM0": [
                                                {
                                                    "S": [
                                                        {"N": "MinData", "T": 7},
                                                        {"N": "MaxData", "T": 7},
                                                        {"N": "TotRede", "T": 3},
                                                    ],
                                                    "C": [1796141770947, 1796141770947, 50668508],
                                                }
                                            ]
                                        }
                                    ]
                                }
                            ]
                        }
                    }
                }
            }
        ]
    }

    class MetaSession:
        def post(self, url: str, json: dict[str, Any], **kwargs: Any) -> Any:
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: payload)

    meta = InfoSaudeLiveClient(session=MetaSession()).fetch_ubs_panel_metadata()  # type: ignore[arg-type]
    assert meta["data_extracao_ms"] == 1796141770947
    assert meta["tot_rede"] == 50668508
    assert str(meta["data_extracao_utc"]).startswith("2026-12-01T16:16:10")


def test_sync_snapshot_include_all_positive_ubs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    import ingestion.infosaude_live as live_mod

    class FakeClient:
        def fetch(self, panel: Any, **kwargs: Any) -> list[dict[str, Any]]:
            if panel.entity == live_mod.CEAF.entity:
                return [{"cod_produto2": "1", "desc_produto": "ITEM CEAF"}]
            return [{"cnes": "1", "nome_fanta": "UBS 1"}]

        def fetch_ubs_positive_stock(self) -> list[dict[str, Any]]:
            return [{"i_cod_produto": "90226", "i_qtd_rede": 10}]

        def fetch_ubs_panel_metadata(self) -> dict[str, Any]:
            return {"data_extracao_utc": "2026-12-01T16:16:10.947000+00:00"}

        def fetch_ceaf_panel_metadata(self) -> dict[str, Any]:
            return {"last_refresh_utc": "2026-12-01T19:37:26.703000+00:00"}

    monkeypatch.setattr(live_mod, "InfoSaudeLiveClient", FakeClient)
    out = tmp_path / "snapshot.json"
    snap = live_mod.sync_snapshot(out, (), include_all_positive_ubs=True)
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert snap["ubs_stock"] == [{"i_cod_produto": "90226", "i_qtd_rede": 10}]
    assert saved["ubs_panel_metadata"]["data_extracao_utc"].startswith("2026-12-01T16:16:10")
    assert saved["ceaf_panel_metadata"]["last_refresh_utc"].startswith("2026-12-01T19:37:26")


def test_stock_reply_matches_farmacia_without_accent_and_uses_panel_date() -> None:
    from rag.legacy.live import stock_reply_for_product

    snapshot = {
        "sources": {"ubs": "https://info.saude.df.gov.br/painel-ubs/"},
        "locations": [],
        "ubs_stock": [
            {
                "i_cod_produto": "90226",
                "i_desc_produto": "METFORMINA 850 MG",
                "i_desc_local_estoque": "FARMACIA - UBS 1 SAMAMBAIA",
                "i_desc_radf": "Samambaia",
                "cnes": "2645513",
                "i_qtd_rede": 12,
                "data_extracao": 1796141770947,
            },
            {
                "i_cod_produto": "90226",
                "i_desc_produto": "METFORMINA 850 MG",
                "i_desc_local_estoque": "ALMOXARIFADO - UBS 1 SAMAMBAIA",
                "i_desc_radf": "Samambaia",
                "cnes": "2645513",
                "i_qtd_rede": 99,
                "data_extracao": 1796141770947,
            },
            {
                "i_cod_produto": "90224",
                "i_desc_produto": "METFORMINA 500 MG",
                "i_desc_local_estoque": "FARMACIA - UBS 1 PLANALTINA",
                "i_desc_radf": "Planaltina",
                "cnes": "1001",
                "i_qtd_rede": 0,
                "data_extracao": None,
            },
        ],
    }
    pos = stock_reply_for_product(
        "Samambaia", snapshot, ("90226", "METFORMINA 850 MG"), "Samambaia"
    )
    assert "FARMACIA - UBS 1 SAMAMBAIA" in pos
    assert "ALMOXARIFADO" not in pos
    assert "em 1 farmácias" in pos

    dated_zero = stock_reply_for_product(
        "Planaltina",
        snapshot,
        ("90224", "METFORMINA 500 MG"),
        "Planaltina",
        panel_extracted_at="2026-12-01T16:16:10.947000+00:00",
    )
    assert "Não há saldo positivo datado no painel UBS em Planaltina" in dated_zero
    assert "01/12/2026 13:16 BRT" in dated_zero

    undated_zero = stock_reply_for_product(
        "Planaltina", snapshot, ("90224", "METFORMINA 500 MG"), "Planaltina"
    )
    assert "não informa data de extração" in undated_zero
