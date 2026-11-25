# API administrativa de pedidos

Este documento descreve a fila operacional consumida pelo futuro painel e a mutação de
estado dos pedidos. As rotas usam sessão do Django, CSRF e escopo explícito de unidade.
Nenhuma delas cria pedido, confirma pagamento ou substitui a futura integração online.

## Autenticação e cache

Todas as rotas exigem uma sessão válida. Antes de `PATCH`, o frontend deve enviar o
cookie de sessão e o token CSRF atual no cabeçalho `X-CSRFToken`:

```http
Cookie: sessionid=...; csrftoken=...
X-CSRFToken: ...
```

O fluxo para obter e renovar esses cookies está em
[`API-AUTENTICACAO.md`](API-AUTENTICACAO.md). As respostas desta API recebem
`Cache-Control: no-store`, pois podem conter nome, telefone e endereço do cliente.

## Autorização por unidade

O `slug` da unidade faz parte da rota e nunca é inferido de um parâmetro global. A
permission class administrativa:

1. exige usuário autenticado e ativo;
2. resolve somente unidade ativa;
3. revalida no banco o vínculo ativo entre usuário e unidade;
4. aceita os papéis `admin_geral`, `gerente_unidade` e `atendente` para a fila;
5. disponibiliza à consulta uma unidade já autorizada.

Toda consulta de pedidos passa por `Pedido.objetos.por_unidade(unidade)`. Um vínculo
ausente ou inativo recebe `403 SEM_PERMISSAO`. Unidade inexistente ou inativa e pedido
de outra unidade recebem `404 NAO_ENCONTRADO`.

## Consultar a fila

```http
GET /api/administracao/unidades/{slug_unidade}/pedidos/
```

Sem filtro, a fila contém somente pedidos que demandam ação operacional:

```text
confirmado, em_preparo, pronto, saiu_para_entrega
```

Pedidos `criado`, `concluido` e `cancelado` não entram na fila padrão. A ordenação é
FIFO: primeiro `criado_em`, depois `id` como desempate.

### Filtrar por estado

Um estado operacional específico pode ser consultado:

```http
GET /api/administracao/unidades/bh/pedidos/?estado=criado
```

Valores aceitos:

- `criado`;
- `confirmado`;
- `em_preparo`;
- `pronto`;
- `saiu_para_entrega`.

Estado desconhecido, `concluido` ou `cancelado` recebe `400 VALIDACAO` com o campo
`estado` identificado. O [histórico paginado](HISTORICO-PEDIDOS.md) consulta todos os
estados em rota própria; ele não é carregado pelo polling do board.

### Resposta

```json
{
  "unidade": {
    "id": 1,
    "nome": "Belô Café BH",
    "slug": "bh"
  },
  "pedidos": [
    {
      "id": 42,
      "numero": "BH-042",
      "estado": "confirmado",
      "tipo_entrega": "entrega",
      "cliente": {
        "nome": "Maria Silva",
        "telefone": "+5531999999999"
      },
      "endereco": {
        "cep": "30110-000",
        "logradouro": "Rua da Bahia",
        "numero": "100",
        "complemento": "Sala 2",
        "bairro": "Centro",
        "cidade": "Belo Horizonte"
      },
      "observacoes": "Entregar na recepção",
      "valores": {
        "subtotal": "30.00",
        "desconto": "0.00",
        "taxa_entrega": "0.00",
        "total": "30.00"
      },
      "tempo_estimado_min": 20,
      "itens": [
        {
          "id": 81,
          "nome": "Pão de queijo recheado",
          "preco_unitario": "12.00",
          "quantidade": 2,
          "observacao": "Sem cebola",
          "adicionais": [
            {
              "id": 95,
              "nome": "Queijo extra",
              "acrescimo_preco": "3.00"
            }
          ]
        }
      ],
      "criado_em": "2026-07-14T12:30:00-03:00",
      "atualizado_em": "2026-07-14T12:31:00-03:00"
    }
  ]
}
```

Nomes e preços dos itens e adicionais vêm exclusivamente dos snapshots do pedido. A
fila nunca relê o cardápio atual para reconstruir uma venda já registrada.

## Alterar o estado

```http
PATCH /api/administracao/unidades/{slug_unidade}/pedidos/{pedido_id}/estado/
Content-Type: application/json
X-CSRFToken: ...
```

Exemplo:

```json
{
  "estado": "em_preparo"
}
```

As transições humanas aceitas são:

| Origem | Destino | Papéis |
|---|---|---|
| `confirmado` | `em_preparo` | atendente, gerente ou administrador |
| `em_preparo` | `pronto` | atendente, gerente ou administrador |
| `pronto` (retirada) | `concluido` | atendente, gerente ou administrador |
| `pronto` (entrega) | `saiu_para_entrega` | atendente, gerente ou administrador |
| `saiu_para_entrega` | `concluido` | atendente, gerente ou administrador |

A resposta `200` contém o mesmo contrato completo de pedido usado nos cartões da fila.
A alteração bloqueia a linha com `select_for_update` e registra um `EventoPedido` com
origem, destino e ator na mesma transação.

### Cancelar pedido criado

Gerente ou administrador pode cancelar apenas um pedido ainda `criado`:

```json
{
  "estado": "cancelado",
  "motivo": "Cliente desistiu"
}
```

O motivo é obrigatório, tem espaços externos removidos e entra nos detalhes do evento.
Atendente recebe `403 SEM_PERMISSAO`. Motivo vazio recebe `400 VALIDACAO`.

## Fronteira do pagamento online

O painel não aceita `criado -> confirmado`. A confirmação pertence à conciliação
do pagamento. O cancelamento por essa rota é limitado a `criado`. A devolução de
itens pagos segue o [contrato próprio](AJUSTES-PEDIDOS-PAGOS.md).

Essas tentativas recebem:

```json
{
  "erro": {
    "codigo": "TRANSICAO_INVALIDA",
    "mensagem": "Transição de estado não permitida."
  }
}
```

O status HTTP é `409` e nenhum estado ou evento é alterado.

## Erros

| HTTP | Código | Situação |
|---|---|---|
| `400` | `VALIDACAO` | filtro, estado, JSON ou motivo inválido |
| `401` | `NAO_AUTENTICADO` | sessão ausente ou expirada |
| `403` | `CSRF_INVALIDO` | mutação sem token CSRF válido |
| `403` | `SEM_PERMISSAO` | vínculo ausente/inativo ou papel insuficiente |
| `404` | `NAO_ENCONTRADO` | unidade indisponível ou pedido fora do escopo |
| `409` | `TRANSICAO_INVALIDA` | salto, repetição, confirmação manual ou cancelamento dependente de estorno |

Todos os erros seguem o envelope `{"erro": {"codigo": "...", "mensagem": "..."}}`.

[Ajustes pagos e comanda corrigida](AJUSTES-PEDIDOS-PAGOS.md).
