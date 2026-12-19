# Elo

**Middleware de integração e sincronização de dados comerciais.**

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![API](https://img.shields.io/badge/API-REST-555555)
![Versão](https://img.shields.io/badge/Version-0.5.1-555555)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

O **Elo** é um serviço backend projetado para intermediar a comunicação entre fontes de dados comerciais e aplicações consumidoras.

Sua arquitetura centraliza a aquisição, validação, sincronização e persistência de informações, disponibilizando uma interface padronizada para integração entre sistemas.

## Sumário

- [Visão do projeto](#visão-do-projeto)
- [Funcionalidades](#funcionalidades)
- [Arquitetura](#arquitetura)
- [Diferenciais técnicos](#diferenciais-técnicos)
- [Contextos de utilização](#contextos-de-utilização)
- [Instalação e execução](#instalação-e-execução)
- [API REST](#api-rest)
- [Testes e desempenho](#testes-e-desempenho)
- [Documentação](#documentação)

## Visão do projeto

Aplicações que dependem de informações comerciais frequentemente precisam lidar com diferentes fontes de dados, mecanismos de autenticação, formatos de resposta e falhas de comunicação.

O Elo atua como uma camada intermediária responsável por concentrar essas integrações, processar os dados recebidos e disponibilizá-los de maneira consistente e rastreável.

Seu objetivo não é substituir um ERP, mas reduzir a dependência direta entre sistemas consumidores e suas fontes de dados.

Nesta versão, a origem comercial é simulada por um catálogo sintético, permitindo executar a aplicação de forma independente.

## Funcionalidades

- Consulta individual de produtos por EAN.
- Sincronização de produtos em lote.
- Coleta automatizada por agendamento.
- Validação e normalização de dados comerciais.
- API REST autenticada.
- Persistência transacional em PostgreSQL.
- Histórico versionado de alterações.
- Cache controlado e avaliação de atualidade.
- Gerenciamento de sessão e retentativas.
- Paginação baseada em cursores.
- Interface de linha de comando (CLI).
- Monitoramento de saúde, prontidão e execução.

## Arquitetura

```mermaid
flowchart LR
    A[Aplicações consumidoras] --> B[API REST]
    B --> E[Processamento]
    C[CLI] --> E
    D[Agendador] --> E
    E <--> F[Cliente de integração]
    F <--> G[Origem simulada]
    E --> H[Validação]
    H --> I[Persistência]
    B --> I
    I <--> J[(PostgreSQL)]
```

A arquitetura separa as responsabilidades de integração, processamento, persistência e disponibilização dos dados.

O transporte de integração é injetável, permitindo que os fluxos de processamento permaneçam independentes dos detalhes de comunicação com a origem.

A API HTTP e o PostgreSQL são componentes reais da aplicação. O catálogo, a autenticação da origem e seus cenários de falha são simulados.

## Diferenciais técnicos

| Conceito | Implementação |
| --- | --- |
| Atomicidade | Publicação transacional dos dados e histórico |
| Idempotência | Repetições sem alterações não geram versões redundantes |
| Concorrência | Controle de admissão e advisory locks no PostgreSQL |
| Cache | Reutilização opcional de consultas recentes e elegíveis |
| Resiliência | Gerenciamento de sessão e retentativas limitadas |
| Rastreabilidade | Histórico de alterações e registros de execução |
| Atualidade | Distinção entre última conferência e última alteração |
| Segurança | Autenticação Bearer e isolamento dos serviços |
| Testabilidade | Componentes injetáveis e testes de integração |

## Contextos de utilização

O Elo pode servir como base para diferentes aplicações que dependam do acesso a informações comerciais.

| Contexto | Possibilidade |
| --- | --- |
| Consulta de preços | Disponibilizar informações para aplicações consumidoras |
| Sincronização de catálogos | Centralizar a aquisição periódica de produtos |
| Integração entre sistemas | Reduzir o acoplamento com fontes externas |
| Acompanhamento comercial | Consultar alterações e avaliar a atualidade dos dados |

Esses contextos representam possibilidades de utilização da arquitetura, não integrações externas disponibilizadas nesta versão.

## Tecnologias

| Tecnologia | Finalidade |
| --- | --- |
| Python 3.13 | Desenvolvimento backend |
| http.server | Interface HTTP |
| PostgreSQL 17 | Persistência transacional |
| Psycopg 3 | Comunicação com o PostgreSQL |
| Docker e Docker Compose | Execução e isolamento dos serviços |
| unittest | Testes automatizados |
| setuptools | Empacotamento da aplicação |

## Instalação e execução

### Pré-requisitos

- Linux com Bash.
- Docker e Docker Compose.
- Python 3 para preparação da configuração local.

### 1. Configuração

Prepare o arquivo `.env` conforme o
[guia de instalação](docs/INSTALACAO_MANUAL_LINUX.md#2-configuração-local).

### 2. Inicialização

```bash
docker compose up -d --build --wait
docker compose ps
```

A API estará disponível localmente em:

`http://127.0.0.1:9071`

### 3. Verificação

```bash
curl -fsS http://127.0.0.1:9071/health
curl -fsS http://127.0.0.1:9071/ready
```

### 4. Comandos de operação

```bash
docker compose exec coletor elo diagnosticar
docker compose exec coletor elo consultar 0000000042001
docker compose exec coletor elo once
docker compose exec coletor elo status
```

## API REST

| Método | Endpoint | Finalidade |
| --- | --- | --- |
| GET | `/health` | Saúde da aplicação |
| GET | `/ready` | Prontidão do banco de dados |
| GET | `/consulta` | Consultar e publicar um produto |
| GET | `/status` | Estado da sincronização |
| GET | `/produtos` | Listagem de produtos persistidos |
| GET | `/historico` | Histórico incremental de alterações |

As rotas de dados exigem autenticação Bearer.

### Exemplo de consulta

```bash
set -a
source .env
set +a

curl -fsS \
  -H "Authorization: Bearer ${SYNC_API_KEY}" \
  "http://127.0.0.1:${SYNC_PORT:-9071}/consulta?ean=0000000042001"
```

Consulte a [referência da API](docs/API.md) para conhecer os parâmetros, contratos e códigos de resposta.

## Testes e desempenho

A versão v0.5.1 possui **138 testes automatizados aprovados**, abrangendo testes unitários, contratos HTTP, concorrência, cache e integração com PostgreSQL.

```bash
docker compose --profile test run --build --rm testes
docker compose --profile test stop postgres-test
```

Em um cenário controlado de 20 requisições, com atraso artificial de 100 ms na origem, o cache permitiu atender 19 consultas reutilizando os dados.

| Indicador | Resultado |
| --- | ---: |
| Requisições bem-sucedidas | 20/20 |
| Chamadas à origem | 1 |
| Taxa de acerto do cache | 95% |
| Latência p95 | 164,31 ms |
| Vazão | 60,62 req/s |

Os resultados são específicos do cenário executado e não representam capacidade garantida em produção.

## Estrutura do projeto

```text
Elo/
├── src/
│   └── elo/           # Núcleo da aplicação
│       ├── data/      # Catálogo sintético
│       ├── client.py
│       ├── simulator.py
│       ├── collector.py
│       ├── validation.py
│       ├── storage.py
│       ├── server.py
│       └── cli.py
├── tests/             # Testes automatizados
├── docs/              # Documentação técnica
├── .env.example
├── docker-compose.yml
├── Dockerfile
├── pyproject.toml
├── requirements.txt
├── CHANGELOG.md
├── CONTRIBUINDO.md
└── README.md
```

## Estado atual

A versão **v0.5.1** está funcionalmente homologada para execução local, com origem simulada, API REST e persistência PostgreSQL.

O catálogo padrão contempla dados sintéticos e uma loja autorizada. A comunicação com um ERP externo e a exposição pública do serviço não fazem parte desta versão.

## Documentação

| Documento | Conteúdo |
| --- | --- |
| [Arquitetura e segurança](docs/ARQUITETURA_E_SEGURANCA.md) | Componentes, decisões e controles |
| [Instalação Linux](docs/INSTALACAO_MANUAL_LINUX.md) | Configuração, execução e operação |
| [Referência da API](docs/API.md) | Endpoints e contratos |
| [Atualidade dos dados](docs/v0.5.0-atualidade.md) | Atualidade, vigência e cache |
| [Registro da v0.5.1](docs/releases/v0.5.1/REGISTRO_CONSOLIDACAO.md) | Resultados da homologação |
| [Changelog](CHANGELOG.md) | Histórico de versões |

## Contribuição

O [guia de contribuição](CONTRIBUINDO.md) apresenta as convenções de desenvolvimento, versionamento, testes e revisão.

## Licença

Este projeto está licenciado sob a licença MIT.
Consulte o arquivo [LICENSE](LICENSE) para mais informações.