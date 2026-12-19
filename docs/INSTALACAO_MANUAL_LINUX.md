# Elo v0.5.1 — instalação manual (Linux)

> **Estado:** roteiro de execução local baseado na configuração e nos fluxos homologados da versão independente. A instalação limpa da v0.5.1 foi homologada em 19/12/2026, utilizando Docker Compose e PostgreSQL 17.

## 1. Ambiente e pré-requisitos

- Linux com terminal Bash, Python 3 e curl.
- Docker Engine em execução e plugin Docker Compose v2.
- Acesso às imagens e dependências públicas para a primeira preparação.
- Cópia autorizada do código, sem arquivos privados.

Verifique o ambiente:

```bash
docker info
docker compose version
python3 --version
```

Os comandos deste documento são executados na raiz do Elo. Não é necessário acessar serviços corporativos. Não execute os comandos de Bash diretamente no CMD ou PowerShell. Outros ambientes não foram homologados integralmente.

## 2. Configuração local

Para uma instalação **nova**, o comando a seguir cria `.env` a partir do modelo, gera três segredos hexadecimais independentes e não imprime seus valores. O arquivo é criado com permissões restritas e o procedimento se recusa a sobrescrever um arquivo existente.

```bash
python3 - <<'PY'
import os
from pathlib import Path
from secrets import token_hex

template = Path(".env.example").read_text(encoding="utf-8")
keys = ("SYNC_API_KEY", "ELO_DB_PASSWORD", "ELO_TEST_DB_PASSWORD")
lines = template.splitlines()
for key in keys:
    marker = key + "="
    matches = [i for i, line in enumerate(lines) if line == marker]
    if len(matches) != 1:
        raise SystemExit("Modelo inválido: " + key)
    lines[matches[0]] = marker + token_hex(32)
try:
    fd = os.open(".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    raise SystemExit(".env já existe; nenhuma alteração realizada.")
with os.fdopen(fd, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
print("Configuração local criada.")
PY
```

Não execute essa geração sobre instalações existentes. Nunca versione, compartilhe ou publique o `.env`. As senhas hexadecimais são apropriadas para a interpolação usada nas URLs do banco deste projeto.

| Variável | Finalidade | Padrão do modelo |
| --- | --- | --- |
| SYNC_API_KEY | Chave Bearer do consumidor | Gerada localmente |
| ELO_DB_PASSWORD | Senha PostgreSQL da aplicação | Gerada localmente |
| ELO_TEST_DB_PASSWORD | Senha PostgreSQL de testes | Gerada localmente |
| ELO_DATABASE_URL | DSN para execução fora do Compose | Banco local |
| ELO_LOJA | Loja do catálogo | 1 |
| SYNC_INTERVAL_SECONDS | Intervalo do agendador (60 a 86400) | 300 |
| SYNC_MAX_EANS | Limite de itens no lote (1 a 1000000) | 10000 |
| SYNC_RUN_ON_START | Executar ciclo ao iniciar, quando habilitado | false |
| SYNC_ENABLE_SCHEDULED | Habilitar coleta agendada | false |
| SYNC_PORT | Porta HTTP (1 a 65535) | 9071 |

Fora do Compose, `SYNC_EANS_FILE` permite indicar um arquivo alternativo de EANs e `SYNC_HOST` define a interface de escuta (padrão 127.0.0.1). O Compose configura seu próprio DSN e escuta dentro do contêiner, publicando a API no loopback do host.

## 3. Inicialização local

```bash
docker compose up -d --build --wait
docker compose ps
curl -fsS http://127.0.0.1:9071/health
curl -fsS http://127.0.0.1:9071/ready
docker compose exec coletor elo diagnosticar
```

Resultado esperado: serviços saudáveis, acesso HTTP 200 e diagnóstico da loja 1. Ajuste a URL se mudar `SYNC_PORT`.

O PostgreSQL utiliza volume persistente gerenciado pelo Compose. Um nome de projeto diferente pode criar outro ambiente e outro volume. Não reutilize bancos de outras instalações.

## 4. Demonstração

Carregue o arquivo local de configuração que você gerou, sem mostrar os segredos:

```bash
set -a
. ./.env
set +a
```

Consulta autenticada:

```bash
curl -fsS -H "Authorization: Bearer ${SYNC_API_KEY}" \
  "http://127.0.0.1:${SYNC_PORT:-9071}/consulta?ean=0000000042001"
```

O preço esperado é 12,40. Imediatamente depois, solicite a reutilização:

```bash
curl -fsS -H "Authorization: Bearer ${SYNC_API_KEY}" \
  "http://127.0.0.1:${SYNC_PORT:-9071}/consulta?ean=0000000042001&idade_maxima_segundos=60"
```

Se elegível, a resposta indica `reutilizado: true`. A janela não garante reutilização se os demais critérios falharem.

### Catálogo sintético

| EAN | Cenário |
| --- | --- |
| 0000000042001 | Preço 12,40 |
| 0000000042002 | Preço 3,07 |
| 0000000042003 | Produto inativo, preço nulo |
| 0000000042091 | Dado inválido; HTTP 422 |
| 0000000042092 | Conflito; HTTP 409 |
| 0000000042093 | Falhas 429 e 503 nas primeiras leituras da instância; recuperação |
| 0000000042094 | Falha 503 persistente |
| 0000000042099 | Produto ausente; HTTP 404 |

A lista padrão de coleta contém os três primeiros EANs. Os cenários de erro ficam fora do lote de demonstração.

```bash
docker compose exec coletor elo once
docker compose exec coletor elo once
docker compose exec coletor elo status
```

Em um banco novo, a primeira coleta completa publica os três produtos, descontando aqueles já inseridos por consulta individual. A segunda coleta com dados iguais deve registrar zero alterações.

```bash
curl -fsS -H "Authorization: Bearer ${SYNC_API_KEY}" \
  "http://127.0.0.1:${SYNC_PORT:-9071}/produtos?limite=1"
curl -fsS -H "Authorization: Bearer ${SYNC_API_KEY}" \
  "http://127.0.0.1:${SYNC_PORT:-9071}/historico?cursor=0&limite=100"
```

O histórico apresenta estados publicados, não cada leitura. Consulte [Referência da API](API.md) para os cursores.

## 5. Agendamento e operação

Para habilitar a rotina periódica, ajuste no seu `.env`:

```dotenv
SYNC_ENABLE_SCHEDULED=true
SYNC_RUN_ON_START=true
SYNC_INTERVAL_SECONDS=300
```

Aplique com `docker compose up -d coletor`. O primeiro ciclo é iniciado automaticamente e utiliza a lista de lote. Enquanto o agendamento estiver ativo, a reutilização HTTP de consultas permanece desabilitada.

| Comando | Finalidade |
| --- | --- |
| `docker compose ps` | Verificar serviços |
| `docker compose logs --tail=50 coletor` | Consultar os eventos recentes |
| `docker compose exec coletor elo diagnosticar` | Diagnóstico da origem |
| `docker compose exec coletor elo status` | Estado da sincronização |
| `docker compose stop` | Parada preservando contêineres e volumes |
| `docker compose down` | Encerramento e remoção dos contêineres sem remover volumes nomeados |

Não use `docker compose down -v` como parada normal. Não altere senhas de um volume PostgreSQL existente simplesmente trocando o arquivo de ambiente: a configuração do banco precisa corresponder aos dados inicializados. O arquivo de código não inclui o conteúdo do volume.

Após alterações no código Python ou nos arquivos copiados pela imagem, reconstrua com `docker compose up -d --build --wait`.

## 6. Testes automatizados

```bash
docker compose --profile test run --build --rm testes
docker compose --profile test stop postgres-test
```

O serviço temporário utiliza banco e usuário `elo_test`, separados da instância de demonstração. Os testes de integração criam schemas isolados. Revise o resultado do unittest, incluindo falhas, erros e testes ignorados. A ausência de `ELO_TEST_DATABASE_URL` na execução direta fora do Compose pode fazer testes PostgreSQL serem ignorados.

O código de saída da execução de testes deve ser 0 e nenhum teste necessário deve ser ignorado. Não considere uma execução incompleta como homologação.

## 7. Instalação como pacote Python (alternativa)

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
set -a
. ./.env
set +a
elo diagnosticar
```

O pacote inclui o catálogo e a lista padrão. O diagnóstico simula sessão e autorização sem abrir o banco, mas exige configuração válida. Para os demais comandos, disponibilize um PostgreSQL local específico e configure seu DSN em `ELO_DATABASE_URL`. O serviço PostgreSQL do Compose não publica sua porta no host.

Também é possível invocar `python -m elo.cli`. O comando `elo serve` inicia o servidor; não o execute simultaneamente na mesma porta já usada pelo Compose.

## 8. Diagnóstico

| Falha | Verificação |
| --- | --- |
| Compose não inicia | Docker em execução, segredos locais e porta disponível |
| /health não responde | Estado do coletor, porta e logs |
| /ready retorna 503 | Estado e credenciais do PostgreSQL |
| Consulta retorna 401 | Chave Bearer local e cabeçalho |
| Consulta retorna 502 | Sessão ou autorização da origem simulada |
| Consulta retorna 503 | Código de erro: banco, origem ou admissão |
| Cache não reutiliza | Agendamento, EAN, janela, recibo e regras de atualidade |
| Testes PostgreSQL ignorados | Perfil test e configuração do banco descartável |

Nunca envie o conteúdo do `.env`, a saída que expõe o Compose resolvido com segredos, ou relatórios contendo credenciais.
