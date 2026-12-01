# Avaliação PFPB

Modo: real_provider_exploratory_dev. Release: 11a6446e3e6cefc4aa35c9ed84f854ae39db218dce8247a4c4803d1815b36e6b.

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
  "latency_p50_ms": 40.14579999784473,
  "latency_p95_ms": 97.94530001818202,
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
  "status_accuracy": 0.717391304347826,
  "abstention_accuracy": 0.7857142857142857,
  "structured_accuracy": 1.0,
  "leaks": 0,
  "failures": 0,
  "latency_p50_ms": 433.3487499970943,
  "latency_p95_ms": 635.8413999842014,
  "mean_context_tokens_estimated": 467.4130434782609
}
```

## hybrid

```json
{
  "Hit@1": 0.9090909090909091,
  "Hit@3": 0.9545454545454546,
  "MRR@5": 0.9318181818181818,
  "Recall@5": 0.9545454545454546,
  "filter_accuracy": 1.0,
  "status_accuracy": 0.9130434782608695,
  "abstention_accuracy": 0.7142857142857143,
  "structured_accuracy": 1.0,
  "leaks": 0,
  "failures": 0,
  "latency_p50_ms": 405.98764999595005,
  "latency_p95_ms": 616.392399999313,
  "mean_context_tokens_estimated": 736.0
}
```

Não há promoção automática de estratégia. Interpretar métricas por tipo de consulta e tamanho da amostra.