"""Testes unitários offline para release de unidades SUS-DF e resolvedor CEP -> UBS (SPEC-10)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
import requests

from rag.locations.cep_resolver import (
    CepRawAddress,
    HttpCepProvider,
    ReferenceUbsInfo,
    buscar_ubs_por_cep,
    coordenada_valida_cep_df,
    extrair_ra_e_subarea,
    normalizar_cep,
    resolve_cep_to_ubs,
)
from rag.locations.units import (
    PublicUnitsRelease,
    build_public_units_records,
    load_territorial_vocab,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
RELEASE_DIR = REPO_ROOT / "data" / "releases" / "unidades-sus-df-v1-aprovado-2026-12-01"


class _FakeProvider:
    def __init__(self, result: CepRawAddress | Exception) -> None:
        self._result = result

    def lookup(self, cep_digits: str) -> CepRawAddress:
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


class _FakeResponse:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeSession:
    def __init__(self, routes: dict[str, _FakeResponse | Exception]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        params = kwargs.get("params")
        self.calls.append((url, params))
        type_name = params.get("typeName") if isinstance(params, dict) else None
        key_text = f"{url}?typeName={type_name}" if type_name else url
        for prefix, outcome in self.routes.items():
            if prefix in key_text:
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome
        return _FakeResponse(404, {})


def test_release_unidades_sus_df_integro_e_deduplicado() -> None:
    release = PublicUnitsRelease.load(RELEASE_DIR)
    assert len(release.units) == 228
    assert release.manifest["counts"]["ceaf_merged"] == 3
    assert release.manifest["counts"]["with_ra_canonica"] == 228

    ubs = [u for u in release.units if u["unit_category"] == "UBS"]
    ceaf = [u for u in release.units if u["unit_category"] == "CEAF"]
    assert len(ubs) == 184
    assert len(ceaf) == 3
    assert {u["cnes"] for u in ceaf} == {"2816741", "6926967", "9317368"}
    assert sum(1 for u in ubs if u["coord_verified"]) == 180

    # Verifica que UBS 01 ASA SUL recebeu coordenadas e CEP/telefone do CNES.
    asa_sul_1 = next(u for u in ubs if u["cnes"] == "0010693")
    assert asa_sul_1["ra_canonica"] == "Plano Piloto"
    assert asa_sul_1["subarea"] == "Asa Sul"
    assert asa_sul_1["cep"] == "70380-580"
    assert asa_sul_1["coord_source"] == "cnes_datasus"


def test_release_detecta_corrupcao_de_hash(tmp_path: Path) -> None:
    for f in RELEASE_DIR.iterdir():
        (tmp_path / f.name).write_bytes(f.read_bytes())
    (tmp_path / "units.jsonl").write_text("{}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Integridade violada"):
        PublicUnitsRelease.load(tmp_path)


def test_normalizacao_e_validacao_cep() -> None:
    assert normalizar_cep("70040-010") == "70040010"
    assert normalizar_cep(" 70.040-010 ") == "70040010"
    assert normalizar_cep("72215010") == "72215010"

    for invalido in ("00000000", "70040", "70040-01A", "abcdefgh", ""):
        with pytest.raises(ValueError, match="CEP inválido"):
            normalizar_cep(invalido)


def test_descarta_centroide_generico_de_brasilia() -> None:
    vocab = load_territorial_vocab()
    assert coordenada_valida_cep_df(-15.77972, -47.92972, vocab) is False
    assert coordenada_valida_cep_df(-15.83697, -48.11062, vocab) is True
    assert coordenada_valida_cep_df(-23.55052, -46.63331, vocab) is False


def test_extrair_ra_e_subarea_df() -> None:
    vocab = load_territorial_vocab()
    assert extrair_ra_e_subarea("Ceilândia Sul (Ceilândia)", "72215010", vocab) == (
        "Ceilândia",
        "Sul",
    )
    assert extrair_ra_e_subarea("Asa Norte", "70040010", vocab) == ("Plano Piloto", "Asa Norte")
    assert extrair_ra_e_subarea("Setor Administrativo (Planaltina)", "73310100", vocab) == (
        "Planaltina",
        None,
    )
    assert extrair_ra_e_subarea("", "72405025", vocab) == ("Gama", None)


def test_resolve_ceilandia_com_centroide_generico_brasilapi() -> None:
    release = PublicUnitsRelease.load(RELEASE_DIR)
    provider = _FakeProvider(
        CepRawAddress(
            cep_digits="72215010",
            uf="DF",
            cidade="Brasília",
            bairro="Ceilândia Sul (Ceilândia)",
            logradouro="Quadra QNM 1",
            # Centroide genérico de Brasília que a BrasilAPI devolve para RAs diferentes:
            latitude=-15.77972,
            longitude=-47.92972,
            fonte="brasilapi",
        )
    )
    res = resolve_cep_to_ubs("72215-010", provider=provider, release=release, limite=3)
    assert res.status == "resolved"
    assert res.atendido_no_df is True
    assert res.regiao_administrativa == "Ceilândia"
    assert res.subarea == "Sul"
    assert res.precisao_coordenada == "ra_centroide"
    assert len(res.ubs_proximas) == 3
    assert all(u.ra_canonica == "Ceilândia" for u in res.ubs_proximas)
    assert all(u.distance_km is None for u in res.ubs_proximas)


def test_resolve_com_coordenada_granular_calcula_distancia() -> None:
    release = PublicUnitsRelease.load(RELEASE_DIR)
    provider = _FakeProvider(
        CepRawAddress(
            cep_digits="72155000",
            uf="DF",
            cidade="Brasília",
            bairro="Taguatinga Sul (Taguatinga)",
            logradouro="Setor D Sul",
            latitude=-15.8510,
            longitude=-48.0471,
            fonte="brasilapi",
        )
    )
    res = resolve_cep_to_ubs("72155000", provider=provider, release=release, limite=3)
    assert res.status == "resolved"
    assert res.precisao_coordenada == "cep_exato"
    assert res.ubs_proximas[0].cnes == "0010626"
    assert res.ubs_proximas[0].distance_km is not None
    assert res.ubs_proximas[0].distance_km < 0.2


def test_resolve_ra_sem_ubs_propria_completa_com_proximas() -> None:
    release = PublicUnitsRelease.load(RELEASE_DIR)
    provider = _FakeProvider(
        CepRawAddress(
            cep_digits="70673000",
            uf="DF",
            cidade="Brasília",
            bairro="Setor Sudoeste",
            logradouro="SQSW 100",
            fonte="viacep",
        )
    )
    res = resolve_cep_to_ubs("70673-000", provider=provider, release=release, limite=3)
    assert res.status == "resolved"
    assert res.regiao_administrativa == "Sudoeste/Octogonal"
    assert len(res.ubs_proximas) == 3
    assert {u.ra_canonica for u in res.ubs_proximas} <= {
        "Cruzeiro",
        "Plano Piloto",
        "SCIA/Estrutural",
    }


def test_resolve_estados_erro_e_fora_do_df() -> None:
    release = PublicUnitsRelease.load(RELEASE_DIR)

    invalido = resolve_cep_to_ubs("123", provider=_FakeProvider(ValueError()), release=release)
    assert invalido.status == "invalid_cep"

    sp = resolve_cep_to_ubs(
        "01310100",
        provider=_FakeProvider(
            CepRawAddress(cep_digits="01310100", uf="SP", cidade="São Paulo", bairro="Bela Vista")
        ),
        release=release,
    )
    assert sp.status == "out_of_df"
    assert sp.atendido_no_df is False
    assert sp.ubs_proximas == ()


def test_http_cep_provider_fallback_cache_e_privacidade_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    now = [100.0]
    session = _FakeSession(
        {
            "brasilapi.com.br": requests.Timeout("timeout"),
            "viacep.com.br": _FakeResponse(
                200,
                {
                    "cep": "73310-100",
                    "uf": "DF",
                    "localidade": "Brasília",
                    "bairro": "Setor Administrativo (Planaltina)",
                    "logradouro": "Setor Administrativo",
                },
            ),
        }
    )
    provider = HttpCepProvider(
        session=session,  # type: ignore[arg-type]
        cache_ttl_seconds=60.0,
        clock=lambda: now[0],
    )

    with caplog.at_level(logging.INFO, logger="rag.locations.cep"):
        first = provider.lookup("73310100")
        second = provider.lookup("73310100")
        assert first == second
        assert first.fonte == "viacep"
        assert len(session.calls) == 3

        # Expira TTL e refaz chamada.
        now[0] += 61.0
        provider.lookup("73310100")
        assert len(session.calls) == 6

    assert "73310100" not in caplog.text
    assert "Planaltina" not in caplog.text

    # 404 explícito vs 503 indisponível.
    not_found_provider = HttpCepProvider(
        session=_FakeSession(  # type: ignore[arg-type]
            {
                "brasilapi.com.br": _FakeResponse(404, {}),
                "viacep.com.br": _FakeResponse(200, {"erro": True}),
            }
        )
    )
    release = PublicUnitsRelease.load(RELEASE_DIR)
    nf = resolve_cep_to_ubs("79999999", provider=not_found_provider, release=release)
    assert nf.status == "not_found"

    down_provider = HttpCepProvider(
        session=_FakeSession(  # type: ignore[arg-type]
            {
                "brasilapi.com.br": _FakeResponse(503, {}),
                "viacep.com.br": requests.ConnectionError("down"),
            }
        )
    )
    down = resolve_cep_to_ubs("70040010", provider=down_provider, release=release)
    assert down.status == "service_unavailable"


def test_build_public_units_records_mescla_ceaf_e_corrige_encoding() -> None:
    raw: list[dict[str, Any]] = [
        {
            "cnes": "CEAF-GAMA",
            "name": "Farmácia do Gama",
            "address": "Praça 1",
            "neighborhood_or_ra": "Gama",
            "pharmacy_type": "Farmácias do Componente Especializado (Alto Custo - CEAF)",
            "latitude": -16.017,
            "longitude": -48.059,
            "covered_ras": ["Gama"],
        },
        {
            "cnes": "9317368",
            "name": "FARMACIA DE ALTO CUSTO GAMA",
            "address": "PRACA 1 LOTE UNICO",
            "neighborhood_or_ra": "GAMA LESTE",
            "pharmacy_type": "Farmácias do Componente Especializado",
            "latitude": None,
            "longitude": None,
        },
        {
            "cnes": "3144658",
            "name": "UBS 3 VEREDAS I BRAZLANDIA",
            "address": "QUADRA 3 LOTE 6 AREA ESPECIAL N\ufffd 2 SETOR VEREDAS I",
            "neighborhood_or_ra": "SETOR VEREDAS",
            "pharmacy_type": "Farmácias das Unidades Básicas de Saúde (UBS)",
            "latitude": -15.67,
            "longitude": -48.20,
        },
    ]
    records, stats = build_public_units_records(raw)
    assert stats["ceaf_merged"] == 1
    assert len(records) == 2
    ceaf = next(r for r in records if r["unit_category"] == "CEAF")
    assert ceaf["cnes"] == "9317368"
    assert ceaf["covered_ras"] == ["Gama"]
    ubs = next(r for r in records if r["cnes"] == "3144658")
    assert "Nº 2" in ubs["address"]
    assert ubs["ra_canonica"] == "Brazlândia"


def test_buscar_ubs_por_cep_retorna_resumo_pronto() -> None:
    provider = _FakeProvider(
        CepRawAddress(
            cep_digits="70040010",
            uf="DF",
            cidade="Brasília",
            bairro="Asa Norte",
            logradouro="Quadra SBN Quadra 1",
            fonte="brasilapi",
        )
    )
    resumo = buscar_ubs_por_cep("70040-010", limite=2, provider=provider)
    assert resumo["status"] == "resolved"
    assert resumo["endereco"]["logradouro"] == "Quadra SBN Quadra 1"
    assert resumo["regiao_administrativa"] == "Plano Piloto"
    assert resumo["subarea"] == "Asa Norte"
    assert resumo["ubs"] is None
    assert len(resumo["ubs_sugeridas"]) == 2
    assert all(u["ra"] == "Plano Piloto" for u in resumo["ubs_sugeridas"])


def test_http_cep_provider_sesdf_wfs_e_ubs_referencia_oficial(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session = _FakeSession(
        {
            "typeName=mapas_df:CEPS_2024": _FakeResponse(
                200,
                {
                    "features": [
                        {
                            "properties": {
                                "CEP": 72215010.0,
                                "Y_FINAL": -15.819668,
                                "X_FINAL": -48.10581,
                                "LOG": "Quadra QNM 1",
                                "Região_Ad": "Ceilândia",
                                "Região_de": "Oeste",
                            }
                        }
                    ]
                },
            ),
            "typeName=dgie:ubs_sesdf_area": _FakeResponse(
                200,
                {
                    "features": [
                        {
                            "properties": {
                                "cnes": "0010995",
                                "ubs": "UBS 3 CEILANDIA",
                                "endereco": "QNM 15 LOTE D AREA ESPECIAL",
                                "cep": "72215150",
                                "telefone": "61 2017 2074",
                                "horario_de": "De Segunda a Sexta das 07:00 às 22:00",
                                "regiao_adm": "CEILANDIA",
                                "sala_de_va": "SIM",
                                "coleta_mat": "SIM",
                            }
                        }
                    ]
                },
            ),
        }
    )
    provider = HttpCepProvider(session=session)  # type: ignore[arg-type]
    release = PublicUnitsRelease.load(RELEASE_DIR)

    with caplog.at_level(logging.INFO, logger="rag.locations.cep"):
        res = resolve_cep_to_ubs("72215-010", provider=provider, release=release, limite=3)

    assert res.status == "resolved"
    assert res.fonte == "sesdf_geoserver"
    assert res.precisao_coordenada == "cep_exato"
    assert res.regiao_administrativa == "Ceilândia"
    assert res.regiao_saude == "Oeste"
    assert res.ubs_referencia is not None
    assert res.ubs_referencia.cnes == "0010995"
    assert res.ubs_referencia.name == "UBS 3 CEILANDIA"
    assert res.ubs_referencia.horario_atendimento == "De Segunda a Sexta das 07:00 às 22:00"
    assert res.ubs_referencia.google_maps_url is not None
    assert res.ubs_proximas[0].cnes == "0010995"
    assert res.ubs_proximas[0].is_reference is True
    assert res.ubs_proximas[0].distance_km is not None
    assert len(res.ubs_proximas) == 1

    resumo = buscar_ubs_por_cep("72215-010", provider=provider)
    assert resumo["ubs"] is not None
    assert resumo["ubs"]["cnes"] == "0010995"
    assert resumo["ubs"]["nome"] == "UBS 3 CEILANDIA"
    assert resumo["ubs"]["oficial"] is True
    assert "ubs_sugeridas" not in resumo

    assert "72215010" not in caplog.text
    assert "-15.819668" not in caplog.text
    assert "QNM 1" not in caplog.text


def test_resolve_inclui_ubs_referencia_externa_mesmo_sem_match_local() -> None:
    release = PublicUnitsRelease.load(RELEASE_DIR)
    provider = _FakeProvider(
        CepRawAddress(
            cep_digits="70040010",
            uf="DF",
            cidade="Brasília",
            bairro="Plano Piloto",
            logradouro="Quadra SBN 1",
            regiao_administrativa_oficial="Plano Piloto",
            latitude=-15.789348,
            longitude=-47.879657,
            fonte="sesdf_geoserver",
            ubs_referencia=ReferenceUbsInfo(
                cnes="9999999",
                name="UBS NOVA TESTE",
                address="AREA ESPECIAL",
                cep="70040-000",
                phone="61 3000-0000",
                regiao_administrativa="PLANO PILOTO",
                horario_atendimento="07h-19h",
                sala_vacinacao="SIM",
                coleta_laboratorio="NÃO",
            ),
        )
    )
    res = resolve_cep_to_ubs("70040010", provider=provider, release=release, limite=3)
    assert res.ubs_proximas[0].cnes == "9999999"
    assert res.ubs_proximas[0].is_reference is True
    assert len(res.ubs_proximas) == 1
