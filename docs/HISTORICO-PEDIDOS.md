# Histórico administrativo de pedidos

Entrega de 6 de setembro de 2026, na branch `new/historico-pedidos`, baseada no
financeiro administrativo. As consultas são somente leitura e independentes do
polling da fila. Não modificam estado, pagamento ou catálogo.

## Acesso e privacidade

Exigem sessão válida, usuário ativo e vínculo ativo com unidade ativa. Os três
papéis operacionais (`atendente`, `gerente_unidade`, `admin_geral`) podem consultar
apenas suas unidades. O `slug_unidade` é obrigatório na rota. A permission class
revalida o vínculo em toda chamada; consultas usam `Pedido.objetos.por_unidade`.

Sem sessão: `401`; sem vínculo/papel: `403`; unidade ausente/inativa ou pedido de
outra unidade: `404`. Respostas administrativas recebem `Cache-Control: no-store`.
O identificador público do pedido e metadados de pagamento não são publicados.

## Lista

```http
GET /api/administracao/unidades/{slug_unidade}/pedidos/historico/?inicio=2026-09-01&fim=2026-09-06&pagina=1
```

- `inicio` e `fim`: datas obrigatórias, inclusivas, intervalo de 1 a 366 dias.
- O filtro usa **criado_em no fuso da unidade**, não `data_operacional` nem a data
  de aprovação usada pelo financeiro. São critérios diferentes de consulta.
- `estado`: opcional; aceita os seis estados do pedido. Ausente consulta todos.
- `numero`: opcional, até 32 caracteres, busca parcial sem distinguir maiúsculas.
  Espaços externos são removidos. A numeração reinicia por unidade/dia: o mesmo
  número pode identificar pedidos de dias diferentes, diferenciados por `id`.
- `pagina`: inteiro de 1 a 100000, padrão 1. São **20 registros por página**, sem
  tamanho configurável. Página inexistente e filtro inválido recebem `400 VALIDACAO`.
- Ordem: `criado_em` decrescente, depois `id` decrescente. Novas inclusões podem
  deslocar registros entre páginas; a consulta não congela o banco durante a navegação.

```json
{
  "unidade": {"id": 1, "slug": "bh", "nome": "Belô Café BH"},
  "pedidos": [{
    "id": 42, "numero": "BH-042", "estado": "cancelado", "tipo_entrega": "entrega",
    "cliente_nome": "Cliente de exemplo", "total": "33.00",
    "criado_em": "2026-09-01T15:00:00-03:00"
  }],
  "paginacao": {"pagina": 1, "por_pagina": 20, "total": 1, "paginas": 1}
}
```

A lista omite telefone, endereço, itens e eventos. Uma consulta vazia retorna
`pedidos: []`, `total: 0`, `pagina: 1` e `paginas: 1`.

## Detalhe

```http
GET /api/administracao/unidades/{slug_unidade}/pedidos/historico/{pedido_id}/
```

Devolve o contrato completo de `PedidoAdministrativoSerializer`, documentado em
[API-PEDIDOS-ADMINISTRATIVOS.md](API-PEDIDOS-ADMINISTRATIVOS.md), mais `eventos`:

```json
{
  "id": 1, "tipo": "pedido_cancelado", "de_estado": "criado",
  "para_estado": "cancelado", "motivo": "Cliente desistiu",
  "criado_em": "2026-09-01T15:10:00-03:00"
}
```

Os eventos seguem `criado_em` e `id`, em ordem crescente. `motivo` é vazio quando
ausente. O objeto livre `detalhes` e a identificação do ator não são expostos.
Nomes, adicionais, preços, observações e valores vêm dos registros congelados do
pedido, sem reconstrução a partir do catálogo atual. Estado do pedido não representa
estado bancário; reimpressão é responsabilidade do frontend e não exige mutação HTTP.

## Verificação

`tests/test_historico_pedidos.py` cobre sessão, papéis, revogação, unidade inativa,
isolamento, paginação, filtros, fuso, ano bissexto, snapshots e omissão de metadados.
O ciclo Red confirmou a ausência das rotas antes da implementação; os 27 testes
passaram, assim como a regressão conjunta com fila e transições (46 testes).

A suíte completa passou com **289 testes e 2 skips**; Ruff, formatação e
`makemigrations --check --dry-run` passaram, sem nova migração.
