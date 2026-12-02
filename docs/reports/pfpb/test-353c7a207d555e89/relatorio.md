# Avaliação PFPB

Modo: real_provider. Release: 11a6446e3e6cefc4aa35c9ed84f854ae39db218dce8247a4c4803d1815b36e6b.

Falhas contam no denominador. Parâmetros congelados; uma execução por caso, sem cache de consulta.
Tokens estimados por caracteres/4; custos monetários indisponíveis sem tabela de preços.

## lexical

```json
{
  "Hit@1": 1.0,
  "Hit@3": 1.0,
  "MRR@5": 1.0,
  "Recall@5": 1.0,
  "filter_accuracy": 1.0,
  "status_accuracy": 0.92,
  "abstention_accuracy": 0.6666666666666666,
  "structured_accuracy": 1.0,
  "leaks": 0,
  "failures": 0,
  "latency_p50_ms": 6.37309999729041,
  "latency_p95_ms": 12.486299994634464,
  "mean_context_tokens_estimated": 775.44
}
```

## vector

```json
{
  "Hit@1": 0.44,
  "Hit@3": 0.48,
  "MRR@5": 0.46,
  "Recall@5": 0.48,
  "filter_accuracy": 1.0,
  "status_accuracy": 0.74,
  "abstention_accuracy": 1.0,
  "structured_accuracy": 1.0,
  "leaks": 0,
  "failures": 0,
  "latency_p50_ms": 379.7534000041196,
  "latency_p95_ms": 588.4504999849014,
  "mean_context_tokens_estimated": 313.26
}
```

## hybrid

```json
{
  "Hit@1": 1.0,
  "Hit@3": 1.0,
  "MRR@5": 1.0,
  "Recall@5": 1.0,
  "filter_accuracy": 1.0,
  "status_accuracy": 0.92,
  "abstention_accuracy": 0.6666666666666666,
  "structured_accuracy": 1.0,
  "leaks": 0,
  "failures": 0,
  "latency_p50_ms": 371.0372500063386,
  "latency_p95_ms": 580.958800012013,
  "mean_context_tokens_estimated": 794.74
}
```

Não há promoção automática de estratégia. Interpretar métricas por tipo de consulta e tamanho da amostra.