# Elo — Registro de Consolidação v0.5.1

**Estado:** versão independente tecnicamente consolidada e funcionalmente homologada, aguardando revisão final de publicação.

**Data da homologação:** 19/12/2026.

## 1. Objetivo da versão

Disponibilizar a arquitetura de aquisição, validação, sincronização e consulta do Elo de forma independente, utilizando dados sintéticos e uma configuração local reproduzível.

## 2. Implementações consolidadas

- Pacote Python `elo`, com comando de operação instalado.
- Cliente com transporte injetável e origem simulada como padrão.
- Catálogo e lista de EANs distribuídos com o pacote.
- Sessão, autorização de loja, expiração e retentativas simuladas.
- Consulta individual, coleta periódica e coleta em lote.
- API REST, histórico, status, saúde e prontidão.
- Persistência PostgreSQL, atomicidade, idempotência e controle de concorrência.
- Reutilização de consultas e avaliação de atualidade.
- Ambiente Docker Compose e perfil de testes separado.

## 3. Arquitetura

```text
API HTTP / CLI / Agendador
         │
Consulta e coleta
         │
Cliente → Transporte simulado
         │
Validação e publicação
         │
PostgreSQL
```

O simulador opera no mesmo processo. O HTTP real da homologação refere-se à interface do Elo, não a um ERP externo.

## 4. Ambiente de homologação

- Linux.
- Python 3.13 em contêiner.
- PostgreSQL 17.
- Docker Compose.
- API HTTP acessível localmente pela porta 9071.
- Banco de testes separado do banco da aplicação.
- Catálogo sintético independente de serviços externos.

## 5. Resultados dos testes automatizados

A suíte completa foi reexecutada após a consolidação documental e a preparação da versão independente.

| Indicador | Resultado |
| --- | ---: |
| Testes executados | 138 |
| Testes aprovados | 138 |
| Testes reprovados | 0 |
| Testes ignorados | 0 |
| Tempo de execução | 39,065 segundos |

A suíte contempla validação de dados, contratos da API, autenticação, tratamento de falhas, cache, atualidade, concorrência, persistência, atomicidade e histórico versionado.

## 6. Homologação funcional

| Verificação | Resultado |
| --- | --- |
| Build limpo da imagem Docker | Aprovado |
| Inicialização com novo volume PostgreSQL | Aprovada |
| Instalação do pacote Python | Aprovada |
| Saúde e prontidão | Aprovadas |
| Diagnóstico | Autenticação e autorização simuladas |
| Consulta individual | Produto sintético com preço 12,40 |
| Coleta em lote | Três produtos consultados |
| Idempotência | Repetição sem novas alterações |
| API pelo host | Consulta autenticada aprovada |
| Cache controlado | Reutilização confirmada |
| Paginação de produtos | Primeira página e cursor confirmados |
| Histórico | Três registros versionados |
| Persistência | Preservada após recriação dos contêineres |
| Agendamento | Validado na homologação anterior |

### 6.1. Idempotência

A consulta individual inicial registrou o primeiro produto.

A primeira coleta em lote consultou três produtos e registrou duas novas alterações, totalizando três produtos monitorados e versão 3.

A segunda coleta consultou os mesmos três produtos, sem gerar novas alterações.

A versão permaneceu em 3.

### 6.2. Cache controlado

A consulta efetiva retornou o produto com origem `Simulada`.

Uma segunda consulta, autorizando a reutilização por até 60 segundos, retornou:

- Origem: `Elo`.
- Reutilizado: `true`.
- Preço preservado.
- Horário da consulta original preservado.
- Nenhuma nova alteração comercial.

### 6.3. Persistência

Os contêineres da aplicação e do PostgreSQL foram removidos e recriados, preservando o volume de dados.

Após a recriação, foram confirmados:

- Três produtos monitorados.
- Última versão igual a 3.
- Registro da última execução preservado.
- Serviços saudáveis.

## 7. Teste de desempenho controlado

Cenário de cache autorizado, utilizando PostgreSQL e atraso artificial de 100 ms na origem simulada.

| Indicador | Resultado |
| --- | ---: |
| Requisições | 20 |
| Respostas HTTP 200 | 20 |
| Chamadas de produto à origem | 1 |
| Acertos de cache | 19 |
| Taxa de acerto do cache | 95% |
| Latência p50 | 40,42 ms |
| Latência p95 | 164,31 ms |
| Latência máxima | 174,97 ms |
| Vazão | 60,62 req/s |
| Tempo total | 329,92 ms |

Os resultados representam exclusivamente o cenário controlado executado. Não constituem garantia de desempenho em produção.

O mecanismo de cache já fazia parte da arquitetura anterior e foi preservado na versão independente.

## 8. Limitações

- Catálogo padrão estático e uma loja autorizada.
- A origem de demonstração não realiza transporte HTTP externo real.
- Configuração voltada ao ambiente local.
- Não há homologação integral de todas as versões Python e plataformas suportadas nominalmente.
- O consumo de recursos e os controles para exposição em rede pública precisam de revisão própria.

## 9. Evolução futura

A configuração de uma pipeline de integração contínua (CI) será tratada em uma evolução independente, fora do escopo da consolidação da v0.5.1.

## 10. Checklist da candidata à publicação

- [ ] Confirmar autorização sobre o código, contratos e regras de negócio.
- [ ] Revisar a candidata sem credenciais, dados privados ou artefatos gerados.
- [x] Verificar a configuração e instalação limpa em ambiente separado.
- [x] Reexecutar a suíte completa com PostgreSQL de testes.
- [x] Verificar API local, coleta, cache, histórico e persistência após reinicialização.
- [x] Registrar resultados finais da homologação funcional.
- [ ] Definir condições de distribuição e licença.
- [ ] Revisar o conteúdo exato antes do primeiro commit público.

Não alterar o estado para publicação concluída sem evidência e aprovação.

## 11. Referências

- [README](../../../README.md)
- [Arquitetura e segurança](../../ARQUITETURA_E_SEGURANCA.md)
- [Instalação manual](../../INSTALACAO_MANUAL_LINUX.md)
- [Referência da API](../../API.md)
- [Changelog](../../../CHANGELOG.md)
