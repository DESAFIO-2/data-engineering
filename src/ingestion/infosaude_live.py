"""Consulta pública dos painéis InfoSaúde-DF e descompressão do formato DSR."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import requests

from ingestion.base import build_retry_session

API = "https://wabi-brazil-south-api.analysis.windows.net/public/reports/querydata?synchronous=true"
CEAF_URL = (
    "https://info.saude.df.gov.br/saude-do-cidadao/"
    "painel-infosaude-farmacias-de-alto-custo/estoque-de-medicamentos/"
)
UBS_URL = "https://info.saude.df.gov.br/saude-do-cidadao/painel-infosaude-farmacias-das-ubs/"
LOCATIONS_URL = "https://info.saude.df.gov.br/saude-do-cidadao/"


@dataclass(frozen=True)
class Panel:
    key: str
    model_id: int
    dataset_id: str
    entity: str
    columns: tuple[str, ...]
    source_url: str


CEAF = Panel(
    "a665320c-1f2b-43cd-8380-6d39f535daf9",
    10730466,
    "424ade14-3f72-4830-a4dc-ab612ad877ee",
    "estoque_geral_ceaf",
    (
        "cod_produto2",
        "desc_produto",
        "unidade",
        "disp_estoque",
        "Origem do Abastecimento",
        "ultima_atualizacao",
    ),
    CEAF_URL,
)
LOCATIONS = Panel(
    "d77b9ba0-317a-4041-88a0-3241c35384ac",
    10722913,
    "c021e607-7580-407e-bbab-4312c5c14cd9",
    "Estabelecimentos",
    (
        "cnes",
        "nome_fanta",
        "logradouro",
        "numero",
        "complement",
        "bairro",
        "latitude",
        "longitude",
        "tipo_farmacia",
    ),
    LOCATIONS_URL,
)
UBS = Panel(
    "5ccba871-5230-4333-86f6-7fc3a29b5d5b",
    10723062,
    "ceb0186a-2546-4bfd-814e-5dad49b318cc",
    "st_stage_trak tab_sismateriais_epi",
    (
        "i_cod_produto",
        "i_desc_produto",
        "i_qtd_rede",
        "i_qtd_central",
        "data_extracao",
        "i_desc_local_estoque",
        "cnes",
        "i_desc_radf",
    ),
    UBS_URL,
)


def query_body(
    panel: Panel,
    limit: int,
    product_codes: tuple[str, ...] = (),
    product_name: str = "",
    *,
    positive_only: bool = False,
    restart_tokens: list[Any] | None = None,
) -> dict[str, Any]:
    source = {"SourceRef": {"Source": "e"}}
    specialized = panel.entity == CEAF.entity
    code_column = "cod_produto2" if specialized else "i_cod_produto"
    description_column = "desc_produto" if specialized else "i_desc_produto"
    query: dict[str, Any] = {
        "Version": 2,
        "From": [{"Name": "e", "Entity": panel.entity, "Type": 0}],
        "Select": [
            {"Column": {"Expression": source, "Property": column}, "Name": f"e.{column}"}
            for column in panel.columns
        ],
    }
    if product_codes:
        query["Where"] = [
            {
                "Condition": {
                    "In": {
                        "Expressions": [
                            {"Column": {"Expression": source, "Property": code_column}}
                        ],
                        "Values": [[{"Literal": {"Value": f"'{code}'"}}] for code in product_codes],
                    }
                }
            }
        ]
    if product_name:
        query.setdefault("Where", []).append(
            {
                "Condition": {
                    "Contains": {
                        "Left": {"Column": {"Expression": source, "Property": description_column}},
                        "Right": {
                            "Literal": {"Value": "'" + product_name.replace("'", "''") + "'"}
                        },
                    }
                }
            }
        )
    if positive_only:
        if specialized:
            raise ValueError("Filtro positive_only é exclusivo do painel UBS")
        query.setdefault("Where", []).append(
            {
                "Condition": {
                    "Comparison": {
                        "ComparisonKind": 1,
                        "Left": {"Measure": {"Expression": source, "Property": "tot rede"}},
                        "Right": {"Literal": {"Value": "0L"}},
                    }
                }
            }
        )
    window: dict[str, Any] = {"Count": limit}
    if restart_tokens:
        window["RestartTokens"] = restart_tokens
    shape = {
        "Query": query,
        "Binding": {
            "Primary": {"Groupings": [{"Projections": list(range(len(panel.columns)))}]},
            "DataReduction": {"DataVolume": 3, "Primary": {"Window": window}},
            "Version": 1,
        },
    }
    return {
        "version": "1.0.0",
        "queries": [
            {
                "Query": {"Commands": [{"SemanticQueryDataShapeCommand": shape}]},
                "QueryId": "",
                "ApplicationContext": {
                    "DatasetId": panel.dataset_id,
                    "Sources": [{"ReportId": panel.key}],
                },
            }
        ],
        "cancelQueries": [],
        "modelId": panel.model_id,
    }


def decode_dsr(payload: dict[str, Any], columns: tuple[str, ...]) -> list[dict[str, Any]]:
    """Expande máscaras de repetição/nulo e dicionários de texto do Power BI."""
    dsr = payload["results"][0]["result"]["data"]["dsr"]
    if "DataShapes" in dsr:
        raise ValueError(f"Consulta Power BI recusada: {dsr['DataShapes']}")
    dataset = dsr["DS"][0]
    compressed = dataset["PH"][0]["DM0"]
    if not compressed:
        return []
    shape = compressed[0]["S"]
    if len(shape) != len(columns):
        raise ValueError("Número de colunas DSR divergente do contrato")
    dictionaries = dataset.get("ValueDicts", {})
    previous: list[Any] = [None] * len(columns)
    output: list[dict[str, Any]] = []
    for row in compressed:
        values = iter(row.get("C", []))
        current: list[Any] = []
        for index, descriptor in enumerate(shape):
            bit = 1 << index
            if row.get("Ø", 0) & bit:
                value = None
            elif row.get("R", 0) & bit:
                value = previous[index]
            else:
                value = next(values)
                dictionary = dictionaries.get(descriptor.get("DN", ""), [])
                if (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and value < len(dictionary)
                ):
                    value = dictionary[value]
            current.append(value)
        if next(values, None) is not None:
            raise ValueError("Linha DSR contém valores além das colunas esperadas")
        output.append(dict(zip(columns, current, strict=True)))
        previous = current
    return output


def _epoch_ms_to_utc_iso(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return datetime.fromtimestamp(float(value) / 1000.0, tz=UTC).isoformat()


class InfoSaudeLiveClient:
    def __init__(self, session: requests.Session | None = None) -> None:
        self.session = session or build_retry_session()

    def _post_query(self, panel: Panel, body: dict[str, Any]) -> dict[str, Any]:
        response = self.session.post(
            API,
            json=body,
            headers={"X-PowerBI-ResourceKey": panel.key, "Accept": "application/json"},
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError(f"Resposta inesperada do painel {panel.entity}")
        return payload

    def fetch(
        self,
        panel: Panel,
        *,
        limit: int,
        product_codes: tuple[str, ...] = (),
        product_name: str = "",
        positive_only: bool = False,
        restart_tokens: list[Any] | None = None,
    ) -> list[dict[str, Any]]:
        body = query_body(
            panel,
            limit,
            product_codes,
            product_name,
            positive_only=positive_only,
            restart_tokens=restart_tokens,
        )
        rows = decode_dsr(self._post_query(panel, body), panel.columns)
        if len(rows) >= limit:
            raise ValueError(f"Consulta {panel.entity} atingiu o limite de {limit} linhas")
        return rows

    def fetch_all(
        self,
        panel: Panel,
        *,
        page_size: int = 20000,
        product_codes: tuple[str, ...] = (),
        product_name: str = "",
        positive_only: bool = False,
        max_pages: int = 20,
    ) -> list[dict[str, Any]]:
        """Pagina consulta Power BI usando DSR RestartTokens até concluir."""
        all_rows: list[dict[str, Any]] = []
        restart_tokens: list[Any] | None = None
        for _ in range(max_pages):
            body = query_body(
                panel,
                page_size,
                product_codes,
                product_name,
                positive_only=positive_only,
                restart_tokens=restart_tokens,
            )
            payload = self._post_query(panel, body)
            page_rows = decode_dsr(payload, panel.columns)
            all_rows.extend(page_rows)
            dataset = payload["results"][0]["result"]["data"]["dsr"]["DS"][0]
            next_tokens = dataset.get("RT")
            if not next_tokens:
                incomplete = dataset.get("IC") is False or (
                    len(page_rows) >= page_size and "IC" not in dataset
                )
                if incomplete:
                    raise ValueError(
                        f"Consulta {panel.entity} truncada em {len(page_rows)} linhas sem token"
                    )
                return all_rows
            if not isinstance(next_tokens, list) or next_tokens == restart_tokens:
                raise ValueError(f"RestartTokens inválido na paginação de {panel.entity}")
            restart_tokens = next_tokens
        raise ValueError(f"Consulta {panel.entity} excedeu o limite de {max_pages} páginas")

    def fetch_ubs_positive_stock(self, page_size: int = 20000) -> list[dict[str, Any]]:
        """Retorna todas as linhas UBS com estoque na rede maior que zero."""
        return self.fetch_all(UBS, page_size=page_size, positive_only=True)

    def fetch_ubs_panel_metadata(self) -> dict[str, Any]:
        """Consulta card global de data de extração e total da rede no painel UBS."""
        source = {"SourceRef": {"Source": "e"}}
        body: dict[str, Any] = {
            "version": "1.0.0",
            "queries": [
                {
                    "Query": {
                        "Commands": [
                            {
                                "SemanticQueryDataShapeCommand": {
                                    "Query": {
                                        "Version": 2,
                                        "From": [{"Name": "e", "Entity": UBS.entity, "Type": 0}],
                                        "Select": [
                                            {
                                                "Aggregation": {
                                                    "Expression": {
                                                        "Column": {
                                                            "Expression": source,
                                                            "Property": "data_extracao",
                                                        }
                                                    },
                                                    "Function": 3,
                                                },
                                                "Name": "min_data_extracao",
                                            },
                                            {
                                                "Aggregation": {
                                                    "Expression": {
                                                        "Column": {
                                                            "Expression": source,
                                                            "Property": "data_extracao",
                                                        }
                                                    },
                                                    "Function": 4,
                                                },
                                                "Name": "max_data_extracao",
                                            },
                                            {
                                                "Measure": {
                                                    "Expression": source,
                                                    "Property": "tot rede",
                                                },
                                                "Name": "tot_rede",
                                            },
                                        ],
                                    },
                                    "Binding": {
                                        "Primary": {"Groupings": [{"Projections": [0, 1, 2]}]},
                                        "DataReduction": {
                                            "DataVolume": 3,
                                            "Primary": {"Window": {"Count": 1}},
                                        },
                                        "Version": 1,
                                    },
                                }
                            }
                        ]
                    },
                    "QueryId": "",
                    "ApplicationContext": {
                        "DatasetId": UBS.dataset_id,
                        "Sources": [{"ReportId": UBS.key}],
                    },
                }
            ],
            "cancelQueries": [],
            "modelId": UBS.model_id,
        }
        rows = decode_dsr(
            self._post_query(UBS, body),
            ("min_data_extracao", "max_data_extracao", "tot_rede"),
        )
        if not rows:
            return {
                "data_extracao_ms": None,
                "min_data_extracao_utc": None,
                "data_extracao_utc": None,
                "tot_rede": None,
            }
        row = rows[0]
        max_ms = row.get("max_data_extracao")
        min_ms = row.get("min_data_extracao")
        chosen_ms = max_ms if max_ms is not None else min_ms
        return {
            "data_extracao_ms": chosen_ms,
            "min_data_extracao_utc": _epoch_ms_to_utc_iso(min_ms),
            "data_extracao_utc": _epoch_ms_to_utc_iso(chosen_ms),
            "tot_rede": row.get("tot_rede"),
        }

    def fetch_ceaf_panel_metadata(self) -> dict[str, Any]:
        """Consulta metadados de atualização do relatório público CEAF."""
        url = (
            "https://wabi-brazil-south-api.analysis.windows.net/public/reports/"
            f"{CEAF.key}/modelsAndExploration?preferReadOnlySession=true"
        )
        response = self.session.get(
            url,
            headers={"X-PowerBI-ResourceKey": CEAF.key, "Accept": "application/json"},
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
        models = payload.get("models", []) if isinstance(payload, dict) else []
        first = models[0] if models and isinstance(models[0], dict) else {}
        raw_epoch = first.get("lastRefreshTime")
        refresh_ms: int | None = None
        if (
            isinstance(raw_epoch, str)
            and raw_epoch.startswith("/Date(")
            and raw_epoch.endswith(")/")
        ):
            try:
                refresh_ms = int(raw_epoch[6:-2])
            except ValueError:
                refresh_ms = None
        return {
            "last_refresh_utc": _epoch_ms_to_utc_iso(refresh_ms),
            "last_refresh_local": first.get("LastRefreshTime"),
        }

    def discover_ubs_products(self, name: str) -> list[dict[str, Any]]:
        """Distinct product pairs, filtered server-side; refuse truncated catalogs."""
        if not name.strip():
            raise ValueError("Informe o nome do produto UBS")
        catalog = Panel(
            UBS.key,
            UBS.model_id,
            UBS.dataset_id,
            UBS.entity,
            ("i_cod_produto", "i_desc_produto"),
            UBS.source_url,
        )
        return self.fetch(catalog, limit=5000, product_name=name.upper())


def sync_snapshot(
    path: Path,
    product_codes: tuple[str, ...],
    *,
    include_all_positive_ubs: bool = False,
) -> dict[str, Any]:
    client = InfoSaudeLiveClient()
    ceaf = client.fetch(CEAF, limit=2000)
    locations = client.fetch(LOCATIONS, limit=1000)
    if include_all_positive_ubs:
        ubs = client.fetch_ubs_positive_stock()
    else:
        ubs = client.fetch(UBS, limit=5000, product_codes=product_codes)
    if not ceaf or not locations or not ubs:
        raise ValueError("Painel público retornou conjunto vazio; snapshot anterior preservado")
    if not include_all_positive_ubs and {str(row.get("i_cod_produto")) for row in ubs} != set(
        product_codes
    ):
        raise ValueError(
            "Painel UBS não retornou todos os códigos solicitados "
            f"({len(product_codes)}); snapshot anterior preservado"
        )
    ubs_metadata: dict[str, Any] | None = None
    ubs_meta_fn = getattr(client, "fetch_ubs_panel_metadata", None)
    if callable(ubs_meta_fn):
        try:
            ubs_metadata = ubs_meta_fn()
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
            ubs_metadata = None
    ceaf_metadata: dict[str, Any] | None = None
    ceaf_meta_fn = getattr(client, "fetch_ceaf_panel_metadata", None)
    if callable(ceaf_meta_fn):
        try:
            ceaf_metadata = ceaf_meta_fn()
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
            ceaf_metadata = None
    snapshot: dict[str, Any] = {
        "fetched_at_utc": datetime.now(UTC).isoformat(),
        "sources": {
            "ceaf": CEAF.source_url,
            "locations": LOCATIONS.source_url,
            "ubs": UBS.source_url,
        },
        "ceaf_stock": ceaf,
        "locations": locations,
        "ubs_stock": ubs,
    }
    if ubs_metadata is not None:
        snapshot["ubs_panel_metadata"] = ubs_metadata
    if ceaf_metadata is not None:
        snapshot["ceaf_panel_metadata"] = ceaf_metadata
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(snapshot, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)
    return snapshot
