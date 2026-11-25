# Domínio de pedidos

Este documento descreve a camada transacional implementada em `pedidos`. Ela já é capaz
de validar e persistir um pedido íntegro e sustenta o checkout e acompanhamento
publicados na homologação BH. O contrato de pagamentos suporta o adaptador
simulado e a integração PagBank.

## Fronteira desta entrega

O domínio atual implementa:

- pedido isolado por unidade;
- itens e adicionais como snapshots de nome e preço;
- recálculo de subtotal, frete e total exclusivamente no servidor;
- retirada e entrega conforme a configuração da unidade;
- endereço obrigatório apenas para entrega;
- telefone normalizado para E.164;
- numeração amigável, sequencial por unidade e dia local;
- código público aleatório, sem revelar o identificador do banco;
- primeiro evento da linha do tempo;
- transições operacionais com lock, autorização por unidade e evento de auditoria;
- cancelamento de pedido ainda não confirmado, com motivo obrigatório;
- histórico somente para consulta no Django Admin.

Contratos posteriores completam a fronteira inicial descrita aqui:

- [pagamentos](PAGAMENTOS.md): Pix e cartão PagBank, simulação, conciliação, webhook e devoluções;
- [homologação](HOMOLOGACAO.md): checkout e confirmação simulada de BH;
- [acompanhamento](ACOMPANHAMENTO-PUBLICO.md): consulta mínima por código opaco;
- [mensagens](MENSAGENS.md): vínculo ao WhatsApp, saída para entrega e desfazer.

Cupons ficam fora do fluxo atual. A confirmação do pedido vem da conciliação.
O aceite comercial do PagBank e dos avisos da Meta continua pendente.

## Serviço de criação

`pedidos.servicos.criar_pedido` recebe a unidade, o tipo de atendimento, os dados do
cliente e uma lista de `ItemSolicitado`. A função não aceita subtotal, frete, desconto
nem total calculados pelo navegador.

Dentro de uma única transação, o serviço:

1. exige uma unidade ativa;
2. valida se retirada ou entrega está habilitada;
3. normaliza nome, telefone, endereço e observações;
4. relê cada produto no cardápio público da própria unidade;
5. valida disponibilidade, pertencimento e limites dos grupos de adicionais;
6. recalcula todos os valores com `Decimal`;
7. bloqueia e incrementa a sequência da unidade naquele dia;
8. persiste o pedido, seus snapshots e o evento `pedido_criado`.

Qualquer erro desfaz a transação inteira. Produto de outra unidade, adicional duplicado,
grupo obrigatório incompleto ou quantidade inválida não deixam pedido parcial.

## Valores e snapshots

Para cada item:

```text
valor unitário = preço vigente do produto + acréscimos selecionados
subtotal do item = valor unitário × quantidade
```

Para o pedido:

```text
total = subtotal - desconto + taxa de entrega
```

O desconto permanece `0.00` até o domínio de promoções existir. A mesma equação é uma
constraint do PostgreSQL. Valores negativos e quantidade menor que um também são
recusados pelo banco.

`ItemPedido` copia `nome_snapshot` e `preco_unitario_snapshot`.
`AdicionalItemPedido` copia `nome_snapshot` e `acrescimo_preco_snapshot`. O pedido copia
a taxa de entrega e o tempo estimado. Alterar ou remover futuramente o item do cardápio
não reescreve o histórico comercial.

## Frete e atendimento

- retirada: taxa `0.00` e estimativa própria de retirada;
- entrega grátis: taxa `0.00`;
- entrega com valor fixo: usa `Unidade.valor_frete`;
- entrega por faixa: ordena as faixas por `ate_subtotal` e usa a primeira cujo limite
  seja maior ou igual ao subtotal recalculado.

Um frete fixo negativo ou uma configuração por faixa vazia, malformada, negativa ou sem
cobertura para o subtotal é recusado com `ConfiguracaoFreteInvalida`. O serviço não
inventa um valor silencioso.

Entrega exige `cep`, `logradouro`, `numero`, `bairro` e `cidade`. `complemento` é
opcional. Retirada sempre grava um objeto de endereço vazio.

## Numeração e rastreabilidade

`SequenciaPedido` é única por `(unidade, data)`. A linha é carregada com
`select_for_update` dentro da transação e gera números como `BH-001`. A data usa o fuso
horário da unidade quando não é fornecida explicitamente por um teste ou processo
controlado.

`codigo_publico` é um token aleatório gerado com `secrets.token_urlsafe`. Ele será a
credencial da futura consulta pública e nunca deve ser substituído pelo `id` sequencial.

`EventoPedido` inicia a linha do tempo com `pedido_criado` e destino `criado`. O Admin
não oferece atalho para alterar o estado manualmente.

## Máquina de estados operacional

`pedidos.servicos.transicionar_pedido` implementa somente as ações humanas que não
dependem do ciclo de pagamento:

```text
retirada: confirmado -> em_preparo -> pronto -> concluido
entrega: confirmado -> em_preparo -> pronto -> saiu_para_entrega -> concluido
```

Cada chamada exige usuário ativo e vínculo ativo com a unidade. `atendente`,
`gerente_unidade` e `admin_geral` podem avançar esse fluxo. O pedido é relido com
`select_for_update`, portanto uma segunda ação concorrente revalida o estado persistido
e não duplica o evento.

`criado -> confirmado` pertence à conciliação de pagamento. O painel recusa
essa transição manual.

`cancelar_pedido` permite que gerente ou administrador cancele um pedido ainda `criado`,
sempre com motivo. Pedidos em `confirmado`, `em_preparo`, `pronto` ou `concluido` não são
cancelados nesta fase, pois exigiriam conciliação e eventual estorno online. Esse caminho
será implementado junto do domínio de pagamentos.

Toda alteração grava `de_estado`, `para_estado`, ator e tipo do evento dentro da mesma
transação. O cancelamento também registra o motivo normalizado em `detalhes`.

## API administrativa

A camada HTTP expõe a fila e as mutações sem duplicar regras nas views:

```text
GET   /api/administracao/unidades/{slug_unidade}/pedidos/
PATCH /api/administracao/unidades/{slug_unidade}/pedidos/{pedido_id}/estado/
```

A fila padrão consulta `confirmado`, `em_preparo`, `pronto` e `saiu_para_entrega`,
em ordem FIFO. O
filtro aceita também `criado`, mas não transforma o polling em consulta histórica sem
paginação. Itens e adicionais são carregados com prefetch e serializados a partir dos
snapshots; o cardápio atual não participa da leitura.

A permission class resolve a unidade ativa e revalida o vínculo. A mutação exige sessão
e CSRF e delega a `alterar_estado_pedido`, que encaminha para `transicionar_pedido` ou
`cancelar_pedido`. As respostas contêm dados pessoais e, por isso, usam `no-store`.

O contrato JSON e os erros estão em
[`API-PEDIDOS-ADMINISTRATIVOS.md`](API-PEDIDOS-ADMINISTRATIVOS.md).

## Consulta por unidade

`Pedido` herda de `ModeloComEscopoDeUnidade`:

```python
pedidos = Pedido.objetos.por_unidade(unidade)
```

`Pedido.objetos.all()` é proibido. `sem_escopo()` fica restrito a caminhos deliberados,
como o Admin somente leitura, migrações e relatórios comparativos futuros.

## Testes de contrato

`tests/test_pedidos.py` cobre recálculo, snapshots, frete fixo e por faixa, retirada,
endereço obrigatório, seleção de adicionais, isolamento entre unidades, sequência,
rollback, constraint do total e imutabilidade operacional no Admin.

`tests/test_transicoes_pedido.py` cobre o fluxo operacional completo, permissões,
usuários e vínculos inativos, isolamento por unidade, confirmação manual proibida,
saltos e repetições inválidos, cancelamento com motivo e a fronteira de estorno futuro.

`tests/test_api_pedidos_administrativos.py` cobre sessão, CSRF, fila FIFO, filtros,
snapshots, cache, vínculo ativo, isolamento entre unidades, transições HTTP e
cancelamento por papel.

`consultar_historico_pedidos` consulta por criação no fuso da unidade, com filtros
e paginação; `consultar_pedido_historico` lê snapshots e eventos. Os serviços são
somente leitura e não alteram o contrato da fila. Regras e os 27 testes dedicados:
[HISTORICO-PEDIDOS.md](HISTORICO-PEDIDOS.md).
