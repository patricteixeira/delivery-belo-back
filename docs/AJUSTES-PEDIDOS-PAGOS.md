# Cozinha e ajustes de pedidos pagos — 05/10/2026

Todos os papéis operacionais com vínculo ativo consultam
`GET /api/administracao/unidades/{slug}/disponibilidade-cardapio/` e alteram somente
`{"disponivel": false|true}` em
`PATCH /api/administracao/unidades/{slug}/produtos/{id}/disponibilidade/`.
Sessão, CSRF e escopo são obrigatórios. CRUD de preços/cadastros continua da gestão.
Desde 21/10/2026, a cozinha também pode marcar `pronto`. Atendimento pode
registrar saída e concluir a entrega.

Em BH, `cardapio/0005` oculta `Entrada`, `PRATOS`, `SOBREMESA` e `Drinks clássicos`.
A base JSON registra `ativo: false`; semeadura respeita essa flag. Produtos, opções,
fotos e snapshots são preservados. A implantação não reaplica todo o catálogo.

## Ajustar uma linha paga

`POST /api/administracao/unidades/{slug}/pedidos/{pedido_id}/itens/{item_id}/ajustar/`
exige gestão ativa, pagamento aprovado e pedido confirmado, em preparo ou pronto:

```json
{
  "tipo": "troca",
  "chave": "00000000-0000-4000-8000-000000000123",
  "motivo": "Produto acabou; troca combinada por telefone",
  "contato_confirmado": true,
  "produto_id": 123,
  "adicionais_ids": []
}
```

Para devolver, usar `tipo: "devolucao"`, sem substituto. Contato/acordo é humano;
o sistema não envia mensagens. A mesma chave e conteúdo repetem o resultado existente;
outro conteúdo recebe 409. Item de outro pedido/unidade recebe 404. Não há ajuste
após conclusão, em item já retirado ou sem pagamento aprovado.

Troca valida produto/opções disponíveis, conserva a quantidade e exige **mesmo total
da linha**, incluindo adicionais. Diferença de preço recebe 400, sem cobrança implícita.
O snapshot original fica imutável; o ajuste congela o substituto separadamente.
A projeção administrativa/histórico mostra a composição atual e `item.ajuste` com
tipo, nome_original, motivo, devolucao_estado, valor_devolucao e dados_simulados.
Sem ajuste, o campo não aparece. Valores originais do pedido permanecem preservados.

## Devolução pelo provedor

`DevolucaoPix` é persistida pendente antes do enfileiramento. O servidor calcula
linha menos desconto proporcional, arredondado a centavos. Mantém frete quando restam
itens. Retirar a última linha cancela o pedido e devolve todo saldo restante,
incluindo frete e acerto de arredondamento. Retira toda a quantidade da linha.

O worker trava pedido, pagamento e devolução, chama `GatewayPix.devolver_pix` com
UUID persistido e registra concluída **somente após confirmação**. Timeout preserva
pendência; repetição usa a mesma chave. Há retries e varredura do beat a cada cinco
minutos para recuperar solicitações antigas/broker indisponível. Falha persistente
exige investigar worker, provedor e tarefas mortas.

O adaptador deve retornar referência apenas quando a devolução estiver confirmada.
Provedor que responde processamento pendente exige consulta/webhook antes desse
retorno. Solicitação aceita não é confirmação. Integração real permanece pendente.

`Pagamento.valor_devolvido` acumula confirmações; devolução integral marca estornado.
Estorno legado, exclusivo da administração em BH, aguarda devoluções pendentes e pede
apenas o saldo restante. A gerência recebe só a autorização específica por item,
sem acesso ao relatório ou estorno irrestrito. Autoria e antes/depois são auditados.

Financeiro usa `valor - valor_devolvido` para aprovados. `devolucoes_parciais` permite
reconciliar subtotal − descontos + frete − devoluções; `valor_estornado` soma totais
e parciais sem dupla subtração. Produtos/categorias retratam a compra original.

## Impressão e implantação

Após aceite, ajuste reencaminha comanda com revisão incrementada, composição atual,
aviso de substituição/não preparar e cancelamento se todos forem retirados. Troca
de pedido pronto reabre preparo. Correção pendente bloqueia pronto/conclusão; disparo
não inicia preparo novamente. Comanda enviada sem registro do disparo impede ajuste:
aguardar ou recuperar pela gestão após conferir Epson/spooler.

O [protocolo da estação](PRODUCAO-AUTOMATICA.md) permanece. Registro comprova disparo
do navegador, sem provar papel físico. Impressão automática desligada é exceção
explícita e não cria fila de correção. Antes do aceite não há preparo a corrigir.

Backup antes de migrar `cardapio/0005`, `pedidos/0007`, `pagamentos/0003` e `0004`;
atualizar API, worker, beat e frontend juntos. Homologação usa gateway falso,
`dados_simulados: true`, sem transferência. Produção continua bloqueada sem provedor
real. A escolha do responsável é Pix automático **após integrar o provedor real**.
