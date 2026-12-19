# Contribuindo com o Elo

Contribuições podem incluir correções, evolução funcional, testes, documentação e reorganizações técnicas. Antes de modificar a aplicação, leia o [README](README.md) e a [arquitetura](docs/ARQUITETURA_E_SEGURANCA.md).

## Branches

A convenção proposta para o versionamento pessoal segue o padrão adotado no Nodum. Ela não pressupõe que essas branches já existam.

| Branch | Finalidade |
| --- | --- |
| `main` | Versões revisadas e consolidadas |
| `dev` | Integração do desenvolvimento |
| `docs` | Documentação |
| `feature/<nome>` | Funcionalidades |
| `fix/<nome>` | Correções |
| `refactor/<nome>` | Reorganização técnica |

```text
feature/* ──┐
fix/* ──────┤
refactor/* ─┼──> dev ──> main
docs ───────┘
```

Crie branches de trabalho a partir da base aprovada pelo mantenedor. As alterações devem ser pequenas, revisáveis e associadas a um objetivo explícito.

## Commits

Adote o padrão Conventional Commits:

```text
tipo(escopo): descrição
```

| Tipo | Finalidade |
| --- | --- |
| feat | Nova funcionalidade |
| fix | Correção de comportamento |
| docs | Documentação |
| refactor | Reorganização sem alteração funcional |
| test | Testes |
| build | Build e dependências |
| ci | Integração contínua |
| chore | Manutenção |
| perf | Desempenho |

Exemplos:

```text
docs(api): documenta o contrato de consulta
test(cache): cobre invalidação por execução posterior
fix(storage): corrige tratamento de falha na publicação
```

## Fluxo de desenvolvimento

1. Defina o escopo e identifique os contratos afetados.
2. Implemente mudanças com dados sintéticos.
3. Adicione ou atualize testes para o comportamento relevante.
4. Execute a suíte local e revise falhas, erros e testes ignorados.
5. Atualize documentação e changelog quando necessário.
6. Submeta a alteração à revisão antes de integrá-la.

Não misture refatorações amplas com correções pontuais sem justificativa.

## Testes e qualidade

```bash
docker compose --profile test run --build --rm testes
```

Os testes de persistência devem utilizar o banco descartável de testes. Não execute testes contra dados ou volumes de outras aplicações.

Ao alterar contratos, preserve casos de autenticação, validação, conflitos, falhas transitórias, rollback, idempotência, cache, concorrência e paginação quando aplicáveis.

## Segurança e política de publicação

### Materiais permitidos

Código e documentação autorizados, modelos sem credenciais, testes e fixtures genuinamente sintéticos e instruções de execução independente.

### Materiais privados

Arquivos de ambiente preenchidos, credenciais, dados comerciais reais, configurações internas, logs operacionais, backups, dumps, caches e relatórios privados.

### Verificação antes de integrar ou publicar

- Revisar a árvore e a lista de arquivos selecionados para o Git.
- Verificar histórico e contexto de build, quando aplicável.
- Não adicionar dados privados em comentários, testes ou mensagens de commit.
- Não inventar resultados de testes nem capacidades não implementadas.
- Confirmar a autorização e as condições de distribuição.

O projeto não presume uma licença de código aberto. As permissões de distribuição e contribuição são definidas pelo mantenedor.
