# Elo v0.5.1 — arquitetura e fronteiras de segurança

**Estado:** arquitetura independente, baseada na implementação e na homologação registrada da v0.5.1. Esta documentação descreve os controles observados, não uma certificação de segurança.

## 1. Responsabilidades

```text
Consumidores HTTP → API REST → Autenticação Bearer
                                   │
                ┌──────────────────┴─────────────────────┐
                ▼                                        ▼
         /consulta                                /produtos, /historico, /status
         Controle de admissão                            │
                │                                        │
                ▼                                        │
         Serviço de consulta ← CLI                       │
                │                                        │
                ├── Cliente → Transporte simulado        │
                └── Validação                            │
                        │                                │
Agendador → Coletor ─────┘                                │
             │                                           │
             └────────────────→ Store ←──────────────────┘
                                 │
                              PostgreSQL
```

A coleta e a consulta utilizam os mesmos tipos de cliente, validação e persistência. Isso não significa que todos os fluxos compartilhem uma única instância: o servidor HTTP mantém o cliente de consulta reutilizável, enquanto a coleta pode criar seu próprio cliente.

| Componente | Arquivo | Papel |
| --- | --- | --- |
| Configuração | `config.py` | Validar variáveis de ambiente e parâmetros locais |
| HTTP | `server.py` | Autenticar, admitir, encaminhar e formatar respostas |
| Consulta | `query_service.py` | Orquestrar aquisição, validação e publicação individual |
| Coleta | `collector.py` | Ler a lista e publicar um lote validado |
| Cliente | `client.py` | Gerenciar sessão e recuperação de falhas |
| Origem local | `simulator.py` | Simular respostas e autorização sobre o catálogo |
| Domínio | `validation.py` | Validar e normalizar dados comerciais |
| Atualidade | `freshness.py`, `data_age.py`, `pack_validity.py` | Avaliar reutilização, idade e vigência |
| Admissão | `consultation_gate.py` | Limitar e serializar consultas HTTP |
| Persistência | `storage.py` | Controlar transações e expor consultas |
| Operação | `cli.py` | Operar a aplicação e iniciar o agendador |

## 2. Origem de dados e contrato de integração

O transporte padrão funciona dentro do processo, utilizando um catálogo JSON incluído no pacote. O cliente não realiza uma chamada HTTP externa nem possui fallback para uma origem remota.

O protocolo de demonstração possui três operações internas:

| Operação | Responsabilidade |
| --- | --- |
| `POST session` | Verificar uma credencial efêmera e emitir ticket |
| `GET shops` | Informar a loja autorizada pela sessão |
| `GET item/<loja>/<ean>` | Consultar um produto após validar sessão e loja |

Essas operações são chamadas ao transporte injetável, não rotas públicas da API do Elo. Cada instância da origem mantém seu próprio estado de sessão e de falhas transitórias.

O ticket possui validade de 120 segundos. O cliente renova uma sessão expirada e pode tentar renová-la uma vez após uma rejeição 401. Erros transitórios 429 e 503 admitem até duas retentativas adicionais, com esperas de um e dois segundos por chamada. As retentativas são limitadas; não há tentativas indefinidas.

## 3. Publicação e persistência

```text
Aquisição → Validação integral → Início da transação de publicação
                                         │
                                  Lock por loja
                                         │
                                  Comparar estado
                                  ├── Novo ou alterado
                                  │    ├── products
                                  │    └── changes
                                  └── Igual
                                       └── Atualizar última conferência
                                         │
                                   Registrar execução
                                         │
                                      Commit
```

| Tabela | Responsabilidade |
| --- | --- |
| `products` | Estado atual por loja e EAN |
| `changes` | Histórico incremental de estados novos ou alterados |
| `runs` | Registros de execuções, contagens e falhas |

A publicação utiliza uma transação PostgreSQL. O bloqueio `pg_advisory_xact_lock` organiza publicações da mesma loja, evitando que duas transações comparem e registrem simultaneamente o mesmo estado anterior. O contexto de conexão conclui a transação com commit em caso de sucesso ou rollback quando há exceção.

O histórico não é uma cópia de cada consulta: a repetição de um estado igual atualiza a última conferência, sem criar alteração redundante. Uma coleta em lote só publica após validar todos os itens. A falha pode ser registrada separadamente em `runs`.

O bloqueio organiza a fase de publicação no banco; não garante, por si só, a ordenação temporal de aquisições externas concorrentes. O catálogo padrão é estático. Uma origem mutável exigiria revisão específica da ordenação e de conflitos.

## 4. Concorrência e atualidade

O servidor utiliza `ThreadingHTTPServer`. O `ConsultationGate` admite até oito consultas HTTP, contando a operação em andamento, e mantém uma consulta de origem por vez em cada instância. A tentativa que não obtiver admissão pode receber HTTP 503; a espera pelo lock é limitada a cinco segundos. Não há promessa de FIFO nem um limite global de threads HTTP.

A serialização HTTP e o bloqueio PostgreSQL cumprem papéis distintos. O agendador e os comandos de CLI não passam pelo gate HTTP; as publicações chegam à camada transacional comum.

A reutilização depende de um recibo de execução, do mesmo EAN, de uma janela explícita de até 60 segundos e das regras do domínio. A execução agendada desabilita essa reutilização. O cache não promove automaticamente um estado antigo a preço vigente durante falhas.

Consulte [Critérios de atualidade](v0.5.0-atualidade.md).

## 5. Credenciais e fronteiras de acesso

| Credencial | Finalidade |
| --- | --- |
| `SYNC_API_KEY` | Autenticar consumidores das rotas de dados |
| `ELO_DB_PASSWORD` | Autenticar no banco da aplicação |
| `ELO_TEST_DB_PASSWORD` | Autenticar no banco descartável dos testes |
| Sessão do simulador | Autorizar a leitura da origem local; criada em memória |

A API valida o cabeçalho Bearer com `hmac.compare_digest`. As credenciais não são compartilhadas entre essas finalidades. A chave precisa ter comprimento mínimo de 32 caracteres; a geração segura do segredo permanece responsabilidade da instalação.

`/health` e `/ready` são públicas no contexto local. As demais rotas GET exigem a chave do consumidor. Não existe autenticação individual por usuário ou gestão de perfis nesta versão.

## 6. Fronteiras de rede e processo

- O Compose publica a porta HTTP exclusivamente no loopback do host.
- O PostgreSQL participa da rede interna e não tem porta publicada no host pelo Compose.
- A aplicação também participa de uma bridge local com mascaramento desabilitado para viabilizar a publicação da API.
- O transporte padrão trabalha em memória, independentemente de acesso à internet.
- O contêiner da aplicação executa com usuário não root, filesystem somente leitura, capabilities removidas e diretório temporário em tmpfs.
- O perfil de testes utiliza um PostgreSQL separado e armazenamento temporário.

Esses controles não constituem uma prova de isolamento absoluto de rede nem de adequação a ambientes hostis. A API utiliza HTTP local, sem TLS. Não publique a porta na internet com a configuração de demonstração.

## 7. Observabilidade e falhas

As respostas JSON GET da API incluem identificador de requisição, versão e duração de processamento em milissegundos. Os logs estruturados registram a rota identificada, status HTTP e códigos controlados de erro, sem a URL completa ou parâmetros.

`/health` verifica o servidor HTTP; `/ready` verifica o acesso ao PostgreSQL. Nenhum deles comprova a disponibilidade de um ERP externo. O comando `elo diagnosticar` exercita a sessão e a autorização simuladas, sem consultar o banco.

O contrato de erros é descrito na [referência da API](API.md).

## 8. Limites e regras de evolução

- Preservar a precisão monetária, a atomicidade e a semântica de histórico.
- Não confundir idade da informação, vigência comercial e elegibilidade de cache.
- Não expor operações administrativas apenas para facilitar uma demonstração.
- Utilizar exclusivamente dados sintéticos e dependências autorizadas.
- Registrar limitações e resultados de testes reais antes de declarar uma mudança homologada.
- Revisar autenticação, TLS, servidor HTTP, isolamento, consumo de recursos e estratégia de conexões antes de evoluir para uma implantação pública.
- Não inserir segredos, dados reais ou relatórios operacionais privados em código, documentação, testes, imagem ou histórico Git.
