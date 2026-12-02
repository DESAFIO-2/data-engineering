"""Resolvedor territorial CEP -> UBS (DF) independente de HTTP, alinhado à SPEC-10."""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

import requests

from rag.locations.units import (
    PublicUnitsRelease,
    TerritorialVocab,
    load_territorial_vocab,
    normalize_token,
)

logger = logging.getLogger("rag.locations.cep")

_CEP_FORMAT_RE = re.compile(r"^\s*(?:\d{8}|\d{5}-\d{3}|\d{2}\.\d{3}-\d{3})\s*$")
_PARENTESE_RE = re.compile(r"\(([^)]+)\)")

_SESDF_WFS_URL = "https://infomapas.saude.df.gov.br/proxy_geoserver/wfs"
_BRASILAPI_URL = "https://brasilapi.com.br/api/cep/v2/{cep}"
_VIACEP_URL = "https://viacep.com.br/ws/{cep}/json/"

ResolutionStatus = Literal[
    "resolved",
    "out_of_df",
    "invalid_cep",
    "not_found",
    "service_unavailable",
]
CoordPrecision = Literal["cep_exato", "ra_centroide", "indisponivel"]


class CepNaoEncontradoError(LookupError):
    """CEP não encontrado nos provedores consultados."""


class CepServicoIndisponivelError(RuntimeError):
    """Provedores externos de CEP indisponíveis."""


@dataclass(frozen=True)
class ReferenceUbsInfo:
    """UBS de referência territorial oficial obtida da camada `dgie:ubs_sesdf_area`."""

    cnes: str
    name: str
    address: str
    cep: str | None
    phone: str | None
    regiao_administrativa: str | None
    horario_atendimento: str | None
    sala_vacinacao: str | None
    coleta_laboratorio: str | None
    google_maps_url: str | None = None
    distance_km: float | None = None


@dataclass(frozen=True)
class CepRawAddress:
    """Resposta normalizada de provedor de CEP (com referência oficial opcional)."""

    cep_digits: str
    uf: str
    cidade: str
    bairro: str = ""
    logradouro: str = ""
    regiao_administrativa_oficial: str | None = None
    regiao_saude: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    fonte: str = "sesdf_geoserver"
    ubs_referencia: ReferenceUbsInfo | None = None


class CepProviderPort(Protocol):
    """Porta de consulta de CEP (permite injeção de adaptador/mock offline)."""

    def lookup(self, cep_digits: str) -> CepRawAddress: ...


@dataclass(frozen=True)
class SuggestedUbs:
    """Unidade Básica de Saúde sugerida para confirmação do cidadão."""

    cnes: str
    name: str
    address: str
    neighborhood_or_ra: str
    ra_canonica: str | None
    subarea: str | None
    cep: str | None
    phone: str | None
    latitude: float | None
    longitude: float | None
    google_maps_url: str
    distance_km: float | None
    coord_verified: bool
    is_reference: bool = False


@dataclass(frozen=True)
class CepResolutionResult:
    """Resultado completo da resolução CEP -> UBS (SPEC-10)."""

    status: ResolutionStatus
    cep: str | None
    cep_digits: str | None
    uf: str | None = None
    cidade: str | None = None
    bairro: str = ""
    logradouro: str = ""
    regiao_administrativa: str | None = None
    subarea: str | None = None
    regiao_saude: str | None = None
    atendido_no_df: bool = False
    latitude: float | None = None
    longitude: float | None = None
    precisao_coordenada: CoordPrecision = "indisponivel"
    fonte: str | None = None
    aviso: str | None = None
    disclaimer: str = (
        "Referência territorial obtida da camada oficial da SES-DF quando disponível; "
        "não comprova estoque de medicamentos nem garante atendimento individual sem acolhimento."
    )
    ubs_referencia: ReferenceUbsInfo | None = None
    ubs_proximas: tuple[SuggestedUbs, ...] = ()


def normalizar_cep(cep: str) -> str:
    """Valida formato brasileiro e retorna exatamente os 8 dígitos."""
    if not isinstance(cep, str) or not _CEP_FORMAT_RE.fullmatch(cep):
        raise ValueError("CEP inválido. Informe 8 números.")
    digits = re.sub(r"\D", "", cep)
    if len(digits) != 8 or digits == "00000000":
        raise ValueError("CEP inválido. Informe 8 números.")
    return digits


def formatar_cep(cep_digits: str) -> str:
    """Formata 8 dígitos como `XXXXX-XXX`."""
    return f"{cep_digits[:5]}-{cep_digits[5:]}"


def _format_optional_cep(raw: Any) -> str | None:
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) == 8 and digits != "00000000":
        return formatar_cep(digits)
    return None


def coordenada_valida_cep_df(
    lat: float | None,
    lng: float | None,
    vocab: TerritorialVocab | None = None,
) -> bool:
    """Retorna True só se a coordenada estiver no DF e não for o centroide genérico de Brasília."""
    if lat is None or lng is None:
        return False
    if not (math.isfinite(lat) and math.isfinite(lng)):
        return False
    ref = vocab or load_territorial_vocab()
    lat_min, lat_max, lng_min, lng_max = ref.df_bounds
    if not (lat_min <= lat <= lat_max and lng_min <= lng <= lng_max):
        return False
    g_lat, g_lng, tol = ref.generic_centroid
    if abs(lat - g_lat) < tol and abs(lng - g_lng) < tol:
        return False
    return True


def extrair_ra_e_subarea(
    bairro: str,
    cep_digits: str,
    vocab: TerritorialVocab | None = None,
) -> tuple[str | None, str | None]:
    """Extrai `(ra_canonica, subarea)` a partir do bairro e, em fallback, do prefixo de CEP."""
    ref = vocab or load_territorial_vocab()
    norm_bairro = normalize_token(bairro)
    match_par = _PARENTESE_RE.search(bairro or "")
    candidates = (
        [norm_bairro, normalize_token(match_par.group(1))] if match_par else [norm_bairro]
    )

    # 1. Correspondência exata nos aliases revisionáveis.
    for cand in candidates:
        if cand in ref.aliases:
            return ref.aliases[cand]

    # 2. Correspondência por substring mais longa nos aliases.
    sorted_keys = sorted(ref.aliases.keys(), key=len, reverse=True)
    for cand in candidates:
        if not cand:
            continue
        for key in sorted_keys:
            if len(key) >= 4 and re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", cand):
                return ref.aliases[key]

    # 3. Fallback determinístico por prefixo de 3 dígitos de CEP no DF.
    if len(cep_digits) == 8:
        prefix = int(cep_digits[:3])
        for faixa, ra, subarea in ref.cep_prefix_fallbacks:
            if prefix in faixa:
                return ra, subarea

    return None, None


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_earth = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    return 2.0 * r_earth * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def _parse_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _clean_prop_str(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


class HttpCepProvider:
    """Consulta GeoServer SES-DF (`CEPS_2024` + `ubs_sesdf_area`) com fallback `BrasilAPI`/`ViaCEP`.

    Mantém cache LRU em memória com TTL e nunca registra CEP, endereço ou coordenadas em logs.
    """

    def __init__(
        self,
        *,
        timeout_seconds: float = 5.0,
        cache_ttl_seconds: float = 86_400.0,
        cache_max_entries: int = 1024,
        session: requests.Session | None = None,
        clock: Callable[[], float] = time.monotonic,
        enable_sesdf_wfs: bool = True,
    ) -> None:
        self._timeout = timeout_seconds
        self._cache_ttl = cache_ttl_seconds
        self._cache_max = cache_max_entries
        self._session = session or requests.Session()
        self._clock = clock
        self._enable_sesdf_wfs = enable_sesdf_wfs
        self._lock = threading.Lock()
        self._cache: OrderedDict[str, tuple[float, CepRawAddress]] = OrderedDict()

    def _get_cached(self, cep_digits: str) -> CepRawAddress | None:
        now = self._clock()
        with self._lock:
            entry = self._cache.get(cep_digits)
            if entry is None:
                return None
            expires_at, val = entry
            if now >= expires_at:
                del self._cache[cep_digits]
                return None
            self._cache.move_to_end(cep_digits)
            return val

    def _put_cached(self, cep_digits: str, value: CepRawAddress) -> None:
        expires_at = self._clock() + self._cache_ttl
        with self._lock:
            self._cache[cep_digits] = (expires_at, value)
            self._cache.move_to_end(cep_digits)
            while len(self._cache) > self._cache_max:
                self._cache.popitem(last=False)

    def _query_sesdf_area_by_point(self, lat: float, lng: float) -> ReferenceUbsInfo | None:
        try:
            resp = self._session.get(
                _SESDF_WFS_URL,
                params={
                    "service": "WFS",
                    "version": "1.0.0",
                    "request": "GetFeature",
                    "typeName": "dgie:ubs_sesdf_area",
                    "outputFormat": "application/json",
                    "CQL_FILTER": f"INTERSECTS(geom, POINT({lng} {lat}))",
                    "propertyName": (
                        "cnes,ubs,endereco,cep,telefone,horario_de,"
                        "regiao_adm,sala_de_va,coleta_mat"
                    ),
                },
                timeout=self._timeout,
                allow_redirects=False,
                headers={"Accept": "application/json", "User-Agent": "RemedIA-Dados/1.0"},
            )
        except requests.RequestException:
            logger.info("cep provider=sesdf_wfs_area status=network_error")
            return None

        if resp.status_code != 200:
            logger.info("cep provider=sesdf_wfs_area status=%s", resp.status_code)
            return None

        try:
            data = resp.json()
        except ValueError:
            logger.info("cep provider=sesdf_wfs_area status=invalid_json")
            return None

        features = data.get("features") if isinstance(data, dict) else None
        if not isinstance(features, list) or not features:
            return None

        props = features[0].get("properties")
        if not isinstance(props, dict) or not props.get("ubs"):
            return None

        cnes_raw = str(props.get("cnes") or "").strip()
        cnes = cnes_raw.zfill(7) if cnes_raw.isdigit() else cnes_raw
        return ReferenceUbsInfo(
            cnes=cnes,
            name=str(props.get("ubs") or "").strip(),
            address=str(props.get("endereco") or "").strip(),
            cep=_format_optional_cep(props.get("cep")),
            phone=_clean_prop_str(props.get("telefone")),
            regiao_administrativa=_clean_prop_str(props.get("regiao_adm")),
            horario_atendimento=_clean_prop_str(props.get("horario_de")),
            sala_vacinacao=_clean_prop_str(props.get("sala_de_va")),
            coleta_laboratorio=_clean_prop_str(props.get("coleta_mat")),
        )

    def _query_sesdf_wfs(self, cep_digits: str) -> tuple[CepRawAddress | None, bool]:
        """Retorna `(endereco_ou_None, servidor_disponivel)` a partir do GeoServer SES-DF."""
        if not self._enable_sesdf_wfs:
            return None, False
        # Somente CEPs do DF (70000-000 a 73699-999) pertencem à camada do DF.
        prefix = int(cep_digits[:3])
        if not 700 <= prefix <= 736:
            return None, True

        try:
            resp = self._session.get(
                _SESDF_WFS_URL,
                params={
                    "service": "WFS",
                    "version": "1.1.0",
                    "request": "GetFeature",
                    "typeName": "mapas_df:CEPS_2024",
                    "outputFormat": "application/json",
                    "CQL_FILTER": f"CEP={int(cep_digits)}",
                },
                timeout=self._timeout,
                allow_redirects=False,
                headers={"Accept": "application/json", "User-Agent": "RemedIA-Dados/1.0"},
            )
        except requests.RequestException:
            logger.info("cep provider=sesdf_wfs status=network_error")
            return None, False

        if resp.status_code != 200:
            logger.info("cep provider=sesdf_wfs status=%s", resp.status_code)
            return None, False

        try:
            data = resp.json()
        except ValueError:
            logger.info("cep provider=sesdf_wfs status=invalid_json")
            return None, False

        features = data.get("features") if isinstance(data, dict) else None
        if not isinstance(features, list) or not features:
            logger.info("cep provider=sesdf_wfs status=miss")
            return None, True

        props = features[0].get("properties")
        if not isinstance(props, dict):
            return None, True

        lat = _parse_float(props.get("Y_FINAL"))
        lng = _parse_float(props.get("X_FINAL"))
        ra_oficial = _clean_prop_str(props.get("Região_Ad"))
        regiao_saude = _clean_prop_str(props.get("Região_de"))
        logradouro = str(props.get("LOG") or props.get("LOG_NO") or "").strip()

        ubs_ref = (
            self._query_sesdf_area_by_point(lat, lng)
            if lat is not None and lng is not None
            else None
        )

        logger.info("cep provider=sesdf_wfs status=hit ref=%s", bool(ubs_ref))
        return (
            CepRawAddress(
                cep_digits=cep_digits,
                uf="DF",
                cidade="Brasília",
                bairro=ra_oficial or "",
                logradouro=logradouro,
                regiao_administrativa_oficial=ra_oficial,
                regiao_saude=regiao_saude,
                latitude=lat,
                longitude=lng,
                fonte="sesdf_geoserver",
                ubs_referencia=ubs_ref,
            ),
            True,
        )

    def _query_brasilapi(self, cep_digits: str) -> tuple[CepRawAddress | None, bool]:
        try:
            resp = self._session.get(
                _BRASILAPI_URL.format(cep=cep_digits),
                timeout=self._timeout,
                allow_redirects=False,
                headers={"Accept": "application/json", "User-Agent": "RemedIA-Dados/1.0"},
            )
        except requests.RequestException:
            logger.info("cep provider=brasilapi status=network_error")
            return None, False

        if resp.status_code == 404:
            logger.info("cep provider=brasilapi status=404")
            return None, True
        if resp.status_code != 200:
            logger.info("cep provider=brasilapi status=%s", resp.status_code)
            return None, False

        try:
            data = resp.json()
        except ValueError:
            logger.info("cep provider=brasilapi status=invalid_json")
            return None, False

        if not isinstance(data, dict) or not data.get("state"):
            return None, False

        loc = data.get("location")
        coords = loc.get("coordinates") if isinstance(loc, dict) else {}
        lat = _parse_float(coords.get("latitude") if isinstance(coords, dict) else None)
        lng = _parse_float(coords.get("longitude") if isinstance(coords, dict) else None)

        return (
            CepRawAddress(
                cep_digits=cep_digits,
                uf=str(data.get("state") or ""),
                cidade=str(data.get("city") or ""),
                bairro=str(data.get("neighborhood") or ""),
                logradouro=str(data.get("street") or ""),
                latitude=lat,
                longitude=lng,
                fonte="brasilapi",
            ),
            False,
        )

    def _query_viacep(self, cep_digits: str) -> tuple[CepRawAddress | None, bool]:
        try:
            resp = self._session.get(
                _VIACEP_URL.format(cep=cep_digits),
                timeout=self._timeout,
                allow_redirects=False,
                headers={"Accept": "application/json", "User-Agent": "RemedIA-Dados/1.0"},
            )
        except requests.RequestException:
            logger.info("cep provider=viacep status=network_error")
            return None, False

        if resp.status_code in {400, 404}:
            logger.info("cep provider=viacep status=%s", resp.status_code)
            return None, True
        if resp.status_code != 200:
            logger.info("cep provider=viacep status=%s", resp.status_code)
            return None, False

        try:
            data = resp.json()
        except ValueError:
            logger.info("cep provider=viacep status=invalid_json")
            return None, False

        if not isinstance(data, dict):
            return None, False
        if data.get("erro") in {True, "true"}:
            logger.info("cep provider=viacep status=not_found")
            return None, True
        if not data.get("uf"):
            return None, False

        return (
            CepRawAddress(
                cep_digits=cep_digits,
                uf=str(data.get("uf") or ""),
                cidade=str(data.get("localidade") or ""),
                bairro=str(data.get("bairro") or ""),
                logradouro=str(data.get("logradouro") or ""),
                latitude=None,
                longitude=None,
                fonte="viacep",
            ),
            False,
        )

    def lookup(self, cep_digits: str) -> CepRawAddress:
        cached = self._get_cached(cep_digits)
        if cached is not None:
            return cached

        sesdf_res, _ = self._query_sesdf_wfs(cep_digits)
        if sesdf_res is not None:
            self._put_cached(cep_digits, sesdf_res)
            return sesdf_res

        brasil_res, brasil_404 = self._query_brasilapi(cep_digits)
        if brasil_res is not None:
            self._put_cached(cep_digits, brasil_res)
            return brasil_res

        viacep_res, viacep_404 = self._query_viacep(cep_digits)
        if viacep_res is not None:
            self._put_cached(cep_digits, viacep_res)
            return viacep_res

        if brasil_404 or viacep_404:
            raise CepNaoEncontradoError("CEP não encontrado.")
        raise CepServicoIndisponivelError("Serviços externos de consulta de CEP indisponíveis.")


def _ra_centroid(
    ra: str | None,
    subarea: str | None,
    ubs_units: list[dict[str, Any]],
    vocab: TerritorialVocab,
) -> tuple[float, float] | None:
    if ra and subarea and (ra, subarea) in vocab.subarea_centroids:
        return vocab.subarea_centroids[(ra, subarea)]
    if ra and subarea:
        pts = [
            (u["latitude"], u["longitude"])
            for u in ubs_units
            if u.get("ra_canonica") == ra
            and u.get("subarea") == subarea
            and u.get("latitude") is not None
            and u.get("longitude") is not None
        ]
        if pts:
            return (
                round(sum(p[0] for p in pts) / len(pts), 5),
                round(sum(p[1] for p in pts) / len(pts), 5),
            )
    if ra and ra in vocab.ra_centroids:
        return vocab.ra_centroids[ra]
    if ra:
        pts = [
            (u["latitude"], u["longitude"])
            for u in ubs_units
            if u.get("ra_canonica") == ra
            and u.get("latitude") is not None
            and u.get("longitude") is not None
        ]
        if pts:
            return (
                round(sum(p[0] for p in pts) / len(pts), 5),
                round(sum(p[1] for p in pts) / len(pts), 5),
            )
    return None


def _to_suggested(
    unit: dict[str, Any],
    distance_km: float | None,
    *,
    is_reference: bool = False,
) -> SuggestedUbs:
    return SuggestedUbs(
        cnes=str(unit["cnes"]),
        name=str(unit["name"]),
        address=str(unit["address"]),
        neighborhood_or_ra=str(unit["neighborhood_or_ra"]),
        ra_canonica=unit.get("ra_canonica"),
        subarea=unit.get("subarea"),
        cep=unit.get("cep"),
        phone=unit.get("phone"),
        latitude=unit.get("latitude"),
        longitude=unit.get("longitude"),
        google_maps_url=str(unit["google_maps_url"]),
        distance_km=distance_km,
        coord_verified=bool(unit.get("coord_verified")),
        is_reference=is_reference,
    )


def _enrich_reference_ubs(
    ref_ubs: ReferenceUbsInfo | None,
    ubs_by_cnes: dict[str, dict[str, Any]],
    *,
    ref_lat: float | None,
    ref_lng: float | None,
    precisao: CoordPrecision,
) -> ReferenceUbsInfo | None:
    if ref_ubs is None:
        return None
    local = ubs_by_cnes.get(ref_ubs.cnes)
    maps_url = str(local["google_maps_url"]) if local else None
    dist_km: float | None = None
    if (
        precisao == "cep_exato"
        and local is not None
        and ref_lat is not None
        and ref_lng is not None
        and local.get("latitude") is not None
        and local.get("longitude") is not None
    ):
        dist_km = round(
            _haversine_km(ref_lat, ref_lng, float(local["latitude"]), float(local["longitude"])),
            2,
        )
    return ReferenceUbsInfo(
        cnes=ref_ubs.cnes,
        name=ref_ubs.name,
        address=ref_ubs.address,
        cep=ref_ubs.cep or (local.get("cep") if local else None),
        phone=ref_ubs.phone or (local.get("phone") if local else None),
        regiao_administrativa=ref_ubs.regiao_administrativa,
        horario_atendimento=ref_ubs.horario_atendimento,
        sala_vacinacao=ref_ubs.sala_vacinacao,
        coleta_laboratorio=ref_ubs.coleta_laboratorio,
        google_maps_url=maps_url,
        distance_km=dist_km,
    )


def resolve_cep_to_ubs(
    cep: str,
    *,
    provider: CepProviderPort,
    release: PublicUnitsRelease,
    vocab: TerritorialVocab | None = None,
    limite: int = 3,
) -> CepResolutionResult:
    """Resolve um CEP para a UBS de referência oficial (quando disponível) e 2-3 UBS próximas."""
    if not 1 <= limite <= 10:
        raise ValueError("limite deve estar entre 1 e 10.")

    ref_vocab = vocab or load_territorial_vocab()
    try:
        cep_digits = normalizar_cep(cep)
    except ValueError as exc:
        return CepResolutionResult(
            status="invalid_cep",
            cep=None,
            cep_digits=None,
            aviso=str(exc),
        )

    cep_fmt = formatar_cep(cep_digits)
    try:
        raw = provider.lookup(cep_digits)
    except CepNaoEncontradoError:
        return CepResolutionResult(
            status="not_found",
            cep=cep_fmt,
            cep_digits=cep_digits,
            aviso="CEP não encontrado nas bases oficiais.",
        )
    except CepServicoIndisponivelError:
        return CepResolutionResult(
            status="service_unavailable",
            cep=cep_fmt,
            cep_digits=cep_digits,
            aviso=(
                "Serviço de consulta de CEP temporariamente indisponível. "
                "Você pode consultar o Busca Saúde UBS (info.saude.df.gov.br/busca-saude-ubs/) "
                "ou escolher sua Região Administrativa manualmente."
            ),
        )

    uf = raw.uf.strip().upper()
    if uf != "DF":
        return CepResolutionResult(
            status="out_of_df",
            cep=cep_fmt,
            cep_digits=cep_digits,
            uf=uf,
            cidade=raw.cidade,
            bairro=raw.bairro,
            logradouro=raw.logradouro,
            atendido_no_df=False,
            precisao_coordenada="indisponivel",
            fonte=raw.fonte,
            aviso=(
                "O RemedIA atende atualmente apenas unidades públicas do Distrito Federal (DF). "
                "Você ainda pode selecionar uma UBS de referência no DF manualmente."
            ),
        )

    ra_src = raw.regiao_administrativa_oficial or raw.bairro
    ra, subarea = extrair_ra_e_subarea(ra_src, cep_digits, vocab=ref_vocab)
    if ra is None and raw.regiao_administrativa_oficial:
        ra = raw.regiao_administrativa_oficial

    ubs_units = [u for u in release.units if u.get("unit_category") == "UBS"]
    ubs_by_cnes = {str(u["cnes"]): u for u in ubs_units}

    if coordenada_valida_cep_df(raw.latitude, raw.longitude, vocab=ref_vocab):
        ref_lat, ref_lng = raw.latitude, raw.longitude
        precisao: CoordPrecision = "cep_exato"
        aviso: str | None = None
    else:
        centroide = _ra_centroid(ra, subarea, ubs_units, ref_vocab)
        if centroide is not None:
            ref_lat, ref_lng = centroide
            precisao = "ra_centroide"
            aviso = (
                "Coordenada aproximada pela região do CEP. "
                "Confirme se a UBS sugerida atende a sua quadra."
            )
        else:
            ref_lat, ref_lng = None, None
            precisao = "indisponivel"
            aviso = "Não foi possível estimar coordenadas para este CEP; selecione uma UBS do DF."

    ubs_ref = _enrich_reference_ubs(
        raw.ubs_referencia,
        ubs_by_cnes,
        ref_lat=ref_lat,
        ref_lng=ref_lng,
        precisao=precisao,
    )

    def _score_and_sort(pool: list[dict[str, Any]]) -> list[tuple[dict[str, Any], float | None]]:
        ranked: list[tuple[tuple[int, int, float, str], dict[str, Any], float | None]] = []
        for u in pool:
            sub_penalty = 0 if (subarea and u.get("subarea") == subarea) else 1
            ra_penalty = 0 if (ra and u.get("ra_canonica") == ra) else 1
            u_lat = u.get("latitude")
            u_lng = u.get("longitude")
            dist_val: float | None = None
            dist_sort = float("inf")
            if (
                ref_lat is not None
                and ref_lng is not None
                and u_lat is not None
                and u_lng is not None
            ):
                dist_val = round(_haversine_km(ref_lat, ref_lng, float(u_lat), float(u_lng)), 2)
                dist_sort = dist_val
            ranked.append(
                (
                    (ra_penalty, sub_penalty, dist_sort, str(u["name"])),
                    u,
                    dist_val if precisao == "cep_exato" else None,
                )
            )
        ranked.sort(key=lambda item: item[0])
        return [(u, dist) for _, u, dist in ranked]

    selected: list[SuggestedUbs] = []
    seen_cnes: set[str] = set()

    # Se a camada oficial da SES-DF apontou a UBS de referência, ela é a única retornada.
    if ubs_ref is not None:
        seen_cnes.add(ubs_ref.cnes)
        local_ref = ubs_by_cnes.get(ubs_ref.cnes)
        if local_ref is not None:
            selected.append(
                _to_suggested(local_ref, ubs_ref.distance_km, is_reference=True)
            )
        else:
            selected.append(
                SuggestedUbs(
                    cnes=ubs_ref.cnes,
                    name=ubs_ref.name,
                    address=ubs_ref.address,
                    neighborhood_or_ra=ubs_ref.regiao_administrativa or "",
                    ra_canonica=ra,
                    subarea=subarea,
                    cep=ubs_ref.cep,
                    phone=ubs_ref.phone,
                    latitude=None,
                    longitude=None,
                    google_maps_url="",
                    distance_km=ubs_ref.distance_km,
                    coord_verified=False,
                    is_reference=True,
                )
            )
    elif precisao == "cep_exato":
        # Fallback com coordenada real do CEP sem polígono: prioriza proximidade no DF.
        for unit, dist in _score_and_sort(ubs_units):
            if len(selected) >= limite:
                break
            if unit["cnes"] not in seen_cnes:
                seen_cnes.add(unit["cnes"])
                selected.append(_to_suggested(unit, dist))
    else:
        in_ra = [u for u in ubs_units if ra and u.get("ra_canonica") == ra]
        for unit, dist in _score_and_sort(in_ra):
            if len(selected) >= limite:
                break
            if unit["cnes"] not in seen_cnes:
                seen_cnes.add(unit["cnes"])
                selected.append(_to_suggested(unit, dist))

        if len(selected) < limite:
            for unit, dist in _score_and_sort(ubs_units):
                if len(selected) >= limite:
                    break
                if unit["cnes"] not in seen_cnes:
                    seen_cnes.add(unit["cnes"])
                    selected.append(_to_suggested(unit, dist))

    return CepResolutionResult(
        status="resolved",
        cep=cep_fmt,
        cep_digits=cep_digits,
        uf=uf,
        cidade=raw.cidade,
        bairro=raw.bairro,
        logradouro=raw.logradouro,
        regiao_administrativa=ra,
        subarea=subarea,
        regiao_saude=raw.regiao_saude,
        atendido_no_df=True,
        latitude=ref_lat,
        longitude=ref_lng,
        precisao_coordenada=precisao,
        fonte=raw.fonte,
        aviso=aviso,
        ubs_referencia=ubs_ref,
        ubs_proximas=tuple(selected[:limite]),
    )


DEFAULT_UNITS_RELEASE_DIR = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "releases"
    / "unidades-sus-df-v1-aprovado-2026-12-01"
)


def buscar_ubs_por_cep(
    cep: str,
    *,
    limite: int = 3,
    release_dir: Path | None = None,
    provider: CepProviderPort | None = None,
) -> dict[str, Any]:
    """Recebe um CEP e retorna endereço, RA, subárea e a UBS do território (ou fallback)."""
    release = PublicUnitsRelease.load(release_dir or DEFAULT_UNITS_RELEASE_DIR)
    resolved_provider = provider or HttpCepProvider()
    res = resolve_cep_to_ubs(
        cep,
        provider=resolved_provider,
        release=release,
        limite=limite,
    )
    payload: dict[str, Any] = {
        "status": res.status,
        "cep": res.cep,
        "endereco": {
            "logradouro": res.logradouro,
            "bairro": res.bairro,
            "cidade": res.cidade,
            "uf": res.uf,
            "fonte": res.fonte,
        },
        "regiao_administrativa": res.regiao_administrativa,
        "subarea": res.subarea,
        "regiao_saude": res.regiao_saude,
    }
    ref = res.ubs_referencia
    if ref is not None:
        payload["ubs"] = {
            "nome": ref.name,
            "cnes": ref.cnes,
            "endereco": ref.address,
            "ra": res.regiao_administrativa,
            "subarea": res.subarea,
            "cep": ref.cep,
            "telefone": ref.phone,
            "horario_atendimento": ref.horario_atendimento,
            "sala_vacinacao": ref.sala_vacinacao,
            "coleta_laboratorio": ref.coleta_laboratorio,
            "google_maps_url": ref.google_maps_url,
            "distancia_km": ref.distance_km,
            "oficial": True,
        }
    else:
        payload["ubs"] = None
        payload["ubs_sugeridas"] = [
            {
                "nome": u.name,
                "cnes": u.cnes,
                "endereco": u.address,
                "ra": u.ra_canonica,
                "subarea": u.subarea,
                "cep": u.cep,
                "telefone": u.phone,
                "google_maps_url": u.google_maps_url,
                "distancia_km": u.distance_km,
                "oficial": False,
            }
            for u in res.ubs_proximas
        ]
    payload["aviso"] = res.aviso
    return payload


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Consulta CEP e identifica a UBS no DF.")
    parser.add_argument("cep", nargs="?", help="CEP com 8 dígitos (com ou sem hífen)")
    parser.add_argument(
        "--limite",
        type=int,
        default=3,
        help="Quantidade de UBS sugeridas caso precise de fallback (1 a 10)",
    )
    args = parser.parse_args(argv)

    cep_input = args.cep if args.cep is not None else input("Digite o CEP: ")
    resultado = buscar_ubs_por_cep(cep_input, limite=args.limite)
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
