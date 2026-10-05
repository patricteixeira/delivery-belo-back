# API administrativa de cardápio

Contrato autenticado usado pelo painel para gerir o cardápio independente de cada
unidade. A API cobre categorias, produtos, grupos de adicionais e adicionais. Upload de
foto permanece uma entrega futura.

## Autorização e isolamento

- sessão Django válida;
- vínculo ativo com a unidade ativa;
- papel `admin_geral` ou `gerente_unidade`;
- `POST`, `PATCH` e `DELETE` exigem CSRF.

Todas as consultas passam por `por_unidade(unidade)`. Um id inexistente ou pertencente
a outra unidade recebe `404 NAO_ENCONTRADO`. As respostas usam
`Cache-Control: no-store`.

## Leitura integral para o painel

```http
GET /api/administracao/unidades/{slug_unidade}/cardapio/
```

A resposta contém a unidade e categorias ordenadas, com produtos, grupos e adicionais
aninhados. Ao contrário do cardápio público, esta leitura inclui recursos inativos e
temporariamente indisponíveis para que possam ser reativados no painel.

## CRUD por recurso

| Recurso | Coleção | Detalhe |
|---|---|---|
| Categorias | `/categorias/` | `/categorias/{id}/` |
| Produtos | `/produtos/` | `/produtos/{id}/` |
| Grupos de adicionais | `/grupos-adicionais/` | `/grupos-adicionais/{id}/` |
| Adicionais | `/adicionais/` | `/adicionais/{id}/` |

Todas as rotas são relativas a
`/api/administracao/unidades/{slug_unidade}`. Coleções aceitam `GET` e `POST`;
detalhes aceitam `GET`, `PATCH` e `DELETE`.

## Formatos

### Categoria

```json
{"id": 1, "nome": "Cafés", "ordem": 1, "ativo": true}
```

### Produto

```json
{
  "id": 10,
  "categoria_id": 1,
  "nome": "Espresso",
  "descricao": "Café curto.",
  "preco": "8.50",
  "chave_foto": "",
  "ordem": 1,
  "ativo": true,
  "disponivel": true
}
```

### Grupo de adicionais

```json
{
  "id": 20,
  "produto_id": 10,
  "nome": "Complementos",
  "minimo_selecoes": 0,
  "maximo_selecoes": 2
}
```

### Adicional

```json
{
  "id": 30,
  "grupo_id": 20,
  "nome": "Canela",
  "acrescimo_preco": "0.00",
  "disponivel": true
}
```

Relações são informadas pelos campos `categoria_id`, `produto_id` e `grupo_id`. O
recurso relacionado precisa pertencer à mesma unidade da rota.

## Edição rápida de disponibilidade

O `PATCH` é parcial. Assim, o painel pode alterar estoque temporário com um único campo:

```http
PATCH /api/administracao/unidades/bh/produtos/10/
Content-Type: application/json
X-CSRFToken: ...

{"disponivel": false}
```

O mesmo vale para adicionais. `ativo` representa publicação editorial; `disponivel`
representa indisponibilidade temporária.

## Remoção e histórico

Uma categoria ainda ligada a produtos recebe `409 RECURSO_EM_USO`. Produtos, grupos e
adicionais podem ser removidos conforme as proteções do banco. Pedidos existentes não
perdem nome nem preço porque usam snapshots; a relação técnica com produto/adicional é
anulável.

## Erros

- `400 VALIDACAO`: formato, preço, limite de seleção ou unicidade inválida;
- `401 NAO_AUTENTICADO`: sessão ausente;
- `403 SEM_PERMISSAO`: vínculo ou papel insuficiente;
- `403 CSRF_INVALIDO`: mutação sem CSRF válido;
- `404 NAO_ENCONTRADO`: unidade, recurso ou relação fora do escopo;
- `409 RECURSO_EM_USO`: remoção bloqueada por uma relação protegida.

O cardápio público continua filtrando categorias inativas, produtos inativos ou
indisponíveis, adicionais indisponíveis e grupos obrigatórios inviáveis.

[Atualização 05/10/2026: disponibilidade pela cozinha e categorias ocultas de BH](AJUSTES-PEDIDOS-PAGOS.md).
