# Operação e limites

O treinamento em lote lê arquivos públicos de uma origem fixa, grava em diretórios novos e troca `CURRENT` só depois de validar conteúdo e checksums. O processo HTTP abre e fixa o snapshot ao primeiro acesso; depois de gerar outra versão, reinicie o serviço. Se não houver snapshot íntegro, a API responde `503`. Não há treinamento acionado por HTTP, upload de arquivos, chaves para baixar os dados ou integração com corretora.

A API e o Angular são servidos na mesma origem, em `127.0.0.1:8084`. O contêiner usa usuário não privilegiado e monta os resultados somente para leitura. O serviço confia no diretório local de resultados; checksums detectam corrupção acidental, não adulteração por alguém com acesso de escrita ao manifesto. Não aponte para artefatos de terceiros. O runtime lê JSON validado e não desserializa pickle. A configuração opcional usa `RADAR_ARTIFACTS` e `RADAR_FRONTEND`: ambos caminhos locais, nenhum segredo.

## Diagnóstico

| Sintoma | Ação |
| --- | --- |
| CVM indisponível | Consulte o erro do comando batch e preserve o `CURRENT` anterior. Não publique uma coleta parcial. |
| `503` ao abrir o painel | Confira permissões de leitura, `artifacts/CURRENT`, arquivos do run e checksums. No Compose: `docker compose logs dashboard`. |
| Dado retrospectivo diferente após novo download | Compare hashes das fontes. Uma reapresentação pode mudar a base histórica. Não sobrescreva um experimento antigo para fingir equivalência. |
| Carteira sem probabilidade | Consulte o motivo de cobertura. Ausência de sinal não equivale a risco baixo. |

`data/raw/`, `artifacts/`, bancos SQLite, MLflow local e qualquer `.env` entram no ignore do Git e não são copiados para a imagem. Apenas código, testes, documentação, um resumo agregado do benchmark e capturas aprovadas são publicados. A CI usa uma fixture sintética, não afirma qualidade da previsão.

## Métricas locais

```sh
curl -fsS http://127.0.0.1:8084/metrics
```

O endpoint expõe o formato Prometheus, sem coletor ou SaaS obrigatório. Continua disponível se a API responder `503` por snapshot ausente, inválido ou ilegível. Um scrape não tenta carregar o snapshot. O Compose limita a exposição a loopback; não encaminhe `/metrics` publicamente sem controle de acesso.

| Série | O que mede |
| --- | --- |
| `radar_snapshot_loads_total{outcome}` | Tentativas reais de carga em disco, com `success` ou `failure`. Leitura em cache não incrementa. Falha não é armazenada em cache: uma requisição posterior pode tentar de novo. |
| `radar_snapshot_load_duration_seconds` | Histograma de carga, incluindo leitura, checksums, validação e preparação dos índices. Não mede treino nem inferência. |
| `radar_api_requests_total{route,status_class}` | Respostas das rotas de API e readiness, com template da rota e classe HTTP. Uma chamada para entidade A e outra para B usam a mesma série. |
| `radar_api_request_duration_seconds{route}` | Tempo de processamento da chamada antes da transmissão do corpo; inclui carga do snapshot se ainda não estiver pronto. Não mede a latência observada no navegador. |
| `radar_snapshot_rows{status,cohort}` | Linhas entidade-competência publicadas no snapshot do processo, por coorte e status; disponível após a primeira carga válida. Não é contagem de entidades únicas nem qualidade preditiva. |

O contador e o histograma são por processo e reiniciam com ele. Confira a identidade do snapshot em `/health/ready` (`run_id`); o ID não vira label. `snapshot_load_failed` informa somente um motivo fixo (`missing`, `invalid_pointer`, `integrity`, `schema` ou `io`), sem CNPJ, nomes, query strings, paths ou exceções brutas. Métricas do serving não substituem os experimentos do MLflow nem as métricas de avaliação documentadas em [modelo](modelo.md).
