# Elo v0.5.1 — referência da API REST

## 1. Interface e autenticação

Endereço de referência: `http://127.0.0.1:9071`. A porta é configurável em `SYNC_PORT`.

Todas as rotas implementadas pelo contrato abaixo usam GET. Embora seja uma consulta na perspectiva do consumidor, `/consulta` tem efeito de persistência; não é uma operação estritamente somente leitura.

As rotas de dados exigem `Authorization: Bearer <SYNC_API_KEY>`. Saúde e prontidão não exigem autenticação.

| Rota | Autenticação | Responsabilidade |
| --- | --- | --- |
| `/health` | Não | Saúde do servidor HTTP |
| `/ready` | Não | Prontidão do banco |
| `/consulta` | Sim | Consultar, validar e publicar um produto |
| `/status` | Sim | Estado da sincronização |
| `/produtos` | Sim | Listagem paginada dos produtos |
| `/historico` | Sim | Histórico incremental de alterações |

## 2. Saúde e prontidão

### GET /health

HTTP 200:

```json
{
  "servico": "elo",
  "status": "running"
}
```

Indica disponibilidade do servidor HTTP, não do banco.

### GET /ready

HTTP 200:

```json
{
  "servico": "elo",
  "status": "ready",
  "versao": "0.5.1",
  "postgresql": "OK"
}
```

Retorna HTTP 503, com `BANCO_INDISPONIVEL`, se a verificação do banco falhar. Não consulta a origem.

## 3. Consulta individual

### GET /consulta

| Parâmetro | Obrigatório | Regra |
| --- | --- | --- |
| ean | Sim | Identificador textual válido; preservar zeros iniciais |
| idade_maxima_segundos | Não | Inteiro de 0 a 60, padrão 0 |

EAN ausente, vazio ou informado mais de uma vez resulta em 422. Um valor inválido também resulta em 422.

Exemplo:

```http
GET /consulta?ean=0000000042001
Authorization: Bearer <SYNC_API_KEY>
```

Campos principais de uma resposta bem-sucedida:

| Campo | Significado |
| --- | --- |
| status | OK |
| loja | Identificador da loja |
| consultado_em | Horário da consulta ou da conferência reutilizada |
| alterado | Indica alteração de estado publicada |
| produto | Objeto normalizado do produto |
| origem | Simulada para aquisição ou Elo para reutilização |
| reutilizado | Booleano verdadeiro, presente no resultado reutilizado |

O produto demonstrativo possui EAN `0000000042001`, descrição sintética e preço `"12.40"`. Valores monetários são tratados com precisão decimal; não devem ser interpretados como ponto flutuante para operações que exigem precisão comercial.

Para solicitar reutilização:

```http
GET /consulta?ean=0000000042001&idade_maxima_segundos=60
```

A janela é uma condição necessária, não garantia de acerto. O servidor verifica a última consulta elegível, o estado persistido e as regras de atualidade. Com agendamento ativo, a reutilização fica desabilitada.

## 4. Estado da sincronização

### GET /status

Retorna informações da loja configurada. Entre os campos disponíveis estão:

- `ultima_versao`: última versão de alteração.
- `produtos_monitorados`: quantidade de produtos persistidos.
- `ultima_execucao`: execução mais recente.
- `ultima_coleta_bem_sucedida`: última execução bem-sucedida.

Em um banco ainda sem publicações, versões e contagens começam em zero e dados de execuções inexistentes são nulos.

## 5. Listagem de produtos

### GET /produtos

| Parâmetro | Limite / valor | Padrão |
| --- | --- | --- |
| limite | Inteiro de 1 a 500 | 100 |
| apos_ean | Cursor textual válido ou vazio | Vazio |
| limite_atualidade_segundos | Inteiro de 1 a 86400, se informado | Ausente |

```http
GET /produtos?limite=1
```

O corpo contém uma lista `produtos`, o próximo cursor `proximo_ean` e o indicador `tem_mais`.

Para avançar, utilize o valor retornado pelo servidor em `apos_ean`. Preserve zeros iniciais; não converta o cursor em número. Quando `tem_mais` for falso, a página final foi alcançada.

O parâmetro `limite_atualidade_segundos` acrescenta uma avaliação por produto. A rota lê o estado persistido e não consulta a origem nem atualiza a última conferência. Veja [Critérios de atualidade](v0.5.0-atualidade.md).

Páginas sucessivas são requisições independentes. Não há promessa de snapshot imutável durante toda a navegação.

## 6. Histórico

### GET /historico

| Parâmetro | Limite / valor | Padrão |
| --- | --- | --- |
| limite | Inteiro de 1 a 500 | 100 |
| cursor | Inteiro de 0 a 9223372036854775807 | 0 |

```http
GET /historico?cursor=0&limite=100
```

Campos principais:

- `alteracoes`: estados registrados no histórico.
- `proximo_cursor`: posição a utilizar na próxima leitura.
- `ultima_versao`: última versão conhecida pela consulta.
- `tem_mais`: indicador de continuação.

Avance com `proximo_cursor`. A repetição de um estado comercial igual não cria uma nova alteração. Não trate as versões como uma sequência de todas as consultas.

## 7. Tratamento de erros

As respostas JSON de erro possuem os campos `status`, `codigo`, `mensagem`, `erro` e `status_origem`.

Exemplo HTTP 401:

```json
{
  "status": "ERRO",
  "codigo": "NAO_AUTORIZADO",
  "mensagem": "nao autorizado",
  "erro": "nao autorizado",
  "status_origem": null
}
```

`erro` repete a mensagem por compatibilidade. Utilize `codigo` para interpretar erros programaticamente. `status_origem` informa o código da origem quando disponível, que pode diferir do código HTTP enviado ao consumidor.

| HTTP | Código | Significado |
| --- | --- | --- |
| 401 | NAO_AUTORIZADO | Chave de consumidor ausente ou incorreta |
| 404 | ORIGEM_NAO_ENCONTRADO | Produto inexistente na origem |
| 404 | ROTA_NAO_ENCONTRADA | Caminho inexistente após autenticação |
| 409 | CONDICAO_COMERCIAL_AMBIGUA | Conflito comercial na origem |
| 422 | EAN_OBRIGATORIO | EAN ausente, vazio ou repetido |
| 422 | DADOS_INVALIDOS | EAN ou conteúdo inválido |
| 422 | PARAMETROS_INVALIDOS | Parâmetro inválido, repetido ou fora da faixa |
| 500 | FALHA_PERSISTENCIA | Erro de leitura/gravação local |
| 502 | FALHA_ORIGEM | Outra falha de comunicação ou autorização da origem |
| 503 | ORIGEM_INDISPONIVEL | Falha transitória da origem não recuperada |
| 503 | BANCO_INDISPONIVEL | Falha de disponibilidade do PostgreSQL |
| 503 | CONSULTA_OCUPADA | Capacidade ou tempo de espera de admissão excedido |

Números esperados como parâmetros inteiros aceitam apenas dígitos ASCII; parâmetros conhecidos repetidos são rejeitados. Uma rota desconhecida sem chave válida recebe 401 antes da verificação de existência.

## 8. Cabeçalhos e observabilidade

Nas respostas JSON controladas pelo servidor:

| Cabeçalho | Finalidade |
| --- | --- |
| X-Request-ID | Identificador da requisição |
| X-Response-Time-Ms | Tempo de processamento até a preparação da resposta, em milissegundos |
| X-Elo-Version | Versão do serviço |
| Content-Type | application/json; charset=utf-8 |
| Cache-Control | no-store |
| X-Content-Type-Options | nosniff |

A diretiva HTTP `no-store` não desabilita a reutilização interna controlada pelo Elo. A duração informada não representa necessariamente a latência total percebida pelo consumidor.

## 9. Notas de integração

- Preserve identificadores como texto e valores monetários com precisão decimal.
- Não trate o catálogo persistido como garantia automática de preço vigente.
- A origem simulada não disponibiliza endpoints HTTP externos.
- Não exponha credenciais, dados de resposta ou URL completa em logs públicos.
- Utilize a API local e os cenários sintéticos do [guia de instalação](INSTALACAO_MANUAL_LINUX.md).
