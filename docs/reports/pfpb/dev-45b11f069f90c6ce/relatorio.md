# Avaliação PFPB

Modo: real_provider. Release: 11a6446e3e6cefc4aa35c9ed84f854ae39db218dce8247a4c4803d1815b36e6b.

Falhas contam no denominador. Parâmetros congelados; uma execução por caso, sem cache de consulta.
Tokens estimados por caracteres/4; custos monetários indisponíveis sem tabela de preços.

## lexical

```json
{
  "Hit@1": 0.9545454545454546,
  "Hit@3": 1.0,
  "MRR@5": 0.9696969696969697,
  "Recall@5": 1.0,
  "filter_accuracy": 1.0,
  "status_accuracy": 0.9130434782608695,
  "abstention_accuracy": 0.7142857142857143,
  "structured_accuracy": 1.0,
  "leaks": 0,
  "failures": 0,
  "latency_p50_ms": 5.972249986371025,
  "latency_p95_ms": 12.431199982529506,
  "mean_context_tokens_estimated": 736.0
}
```

## vector

```json
{
  "Hit@1": 0.4090909090909091,
  "Hit@3": 0.45454545454545453,
  "MRR@5": 0.4318181818181818,
  "Recall@5": 0.45454545454545453,
  "filter_accuracy": 1.0,
  "status_accuracy": 0.7608695652173914,
  "abstention_accuracy": 1.0,
  "structured_accuracy": 1.0,
  "leaks": 0,
  "failures": 0,
  "latency_p50_ms": 390.6017500121379,
  "latency_p95_ms": 569.2282999807503,
  "mean_context_tokens_estimated": 318.45652173913044
}
```

## hybrid

```json
{
  "Hit@1": 0.9545454545454546,
  "Hit@3": 0.9545454545454546,
  "MRR@5": 0.9636363636363636,
  "Recall@5": 1.0,
  "filter_accuracy": 1.0,
  "status_accuracy": 0.9130434782608695,
  "abstention_accuracy": 0.7142857142857143,
  "structured_accuracy": 1.0,
  "leaks": 0,
  "failures": 0,
  "latency_p50_ms": 387.20630000170786,
  "latency_p95_ms": 598.7610000011045,
  "mean_context_tokens_estimated": 735.8260869565217
}
```

Não há promoção automática de estratégia. Interpretar métricas por tipo de consulta e tamanho da amostra.