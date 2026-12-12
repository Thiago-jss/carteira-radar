# MCP local do Portfolio Radar

O MCP expõe duas consultas agregadas do snapshot validado. Ele não treina modelos, não roda inferência, não consulta o MLflow ao vivo e não oferece acesso a carteiras individuais. É um processo separado do painel, iniciado pelo cliente via `stdio` (sem porta e sem rede no contêiner). A ferramenta devolve dados estruturados; não usa sampling nem solicita LLMs.

## Executar

Prepare um snapshot com o comando batch do [README](../README.md). O MCP usa `./artifacts` por padrão; `RADAR_SNAPSHOT_DIR` pode apontar para um diretório local autorizado. O bind é somente leitura e o contêiner é não privilegiado.

```sh
docker compose --profile mcp build mcp
```

Configure o cliente, por exemplo o Hermes, com o diretório real do projeto:

```yaml
mcp_servers:
  portfolio_radar:
    command: docker
    args: [compose, --profile, mcp, run, --rm, --no-deps, -T, mcp]
    cwd: /caminho/absoluto/carteira-radar
    timeout: 30
    supports_parallel_tool_calls: false
```

Inicie uma nova sessão MCP depois de publicar outro `CURRENT` se quiser consultá-lo: assim como a API HTTP, o processo fixa o primeiro snapshot carregado com sucesso. Se a API e o MCP estiverem ativos durante a atualização, compare `run_id` antes de interpretar diferenças.

| Ferramenta | Entrada | Saída |
| --- | --- | --- |
| `get_benchmark_summary` | `{}` | Run do snapshot, procedência, protocolo, estado, modelo escolhido, recortes temporais e métricas de teste agregadas por modelo. `synthetic` identifica uma fixture, mesmo quando há métricas. `insufficient_data` não vira um benchmark válido. |
| `get_snapshot_coverage` | `{"month":"2026-06"}` | Total de linhas publicadas, com e sem escore, `coverage = scored / total` e corte por coorte. Cobertura não é qualidade do modelo. `unscored` não significa risco baixo e não tem probabilidade. |

`invalid_input` significa argumento fora do contrato; `month_not_found`, mês válido ausente; `snapshot_unavailable`, arquivos ou relatório incompatíveis. Mês ausente não é uma cobertura zero. Uma consulta por processo; `busy` e `timeout` limitam a interação (a leitura síncrona iniciada ainda pode concluir).

O MCP projeta campos fixos dos arquivos verificados e não devolve manifesto ou registros brutos. O processo precisa ler o snapshot que inclui registros individuais: montagem somente leitura impede escrita, não isola a leitura diante de comprometimento do processo. Não monte diretórios de terceiros. O corpus real da CVM continua local, e o benchmark continua retrospectivo — não é validação prospectiva nem recomendação de investimento.

## Verificar sem compartilhar dados

```sh
uv run --locked --extra mcp pytest -q tests/test_mcp.py
```

A suíte usa um subprocesso real do SDK com snapshot sintético e verifica as duas tools, os schemas e erros. Nenhuma instalação no perfil Hermes pessoal é feita pelo repositório.
