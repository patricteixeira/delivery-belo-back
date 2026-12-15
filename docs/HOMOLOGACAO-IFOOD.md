# Belô Delivery · Homologação do Sob Demanda

**Ensaio de 14/12/2026** — O servidor local criou três pedidos no aplicativo
exclusivo de testes do iFood. A loja retornou `test=TEST` e os três pedidos
retornaram `isTest=true`. Foram usados pagamentos e WhatsApp simulados, banco
em memória, coordenadas fixas em Bujari e consultas periódicas pelo processo
de teste. O ensaio não acionou a impressora, o agendador da produção nem a
geocodificação da loja real. A homologação ainda depende do envio e da análise.

### Resultados e divergências

- O rastreio exibiu a previsão e a movimentação do entregador virtual.
  Na retomada após quatro consultas sem resposta, a API enviou `COLLECTED`
  e `DISPATCHED`. Foi preciso corrigir o mapeamento e reprocessar os eventos
  gravados. O pedido passou uma única vez para saída, sem criar nova corrida.
  Após a chegada ao destino, o evento `CONCLUDED` finalizou o pedido
  automaticamente. A consulta pública retornou `concluido` sem rastreio.
- Na segunda corrida, a gerência aceitou o novo endereço. Na terceira, recusou
  e o endereço original permaneceu. Nos dois casos o cancelamento da corrida
  foi confirmado, o rastreio sumiu e o pagamento simulado continuou aprovado.
  O campo `cancellationCode` precisou ser enviado como texto.
- A rota `validatePickupCode` devolveu HTTP 400. O suporte do iFood
  dispensou essa operação para o canal POS. O servidor passou
  a conferir o código digitado com `delivery.pickupCode` dos detalhes
  do pedido, verificando loja, pedido e responsável pela entrega. A conferência
  não registra a retirada. A saída continua dependendo de um evento do iFood.

## Gravações de 14/12/2026

O suporte exigiu os cinco cenários, inclusive o de origem iFood. Os horários
abaixo são de Brasília. A demonstração usou um painel técnico local conectado
à loja virtual de teste e as operações do sistema. O pagamento foi simulado.

| Vídeo | Horário | Evidência |
| --- | --- | --- |
| 1 | 22h11–22h12 | Consultas com intervalo de 30 segundos, confirmação por evento e repetição local sem duplicar registros. |
| 2 | 22h13–22h14 | Pedido gerado no portal com entrega da loja, confirmação, cotação, `requestDriver` e `REQUEST_DRIVER_SUCCESS`. |
| 3 | 22h11 | Cotação, criação pelo canal POS e detalhes com código de coleta de teste. |
| 4 | 22h12–22h16 | Aceite e recusa em pedidos distintos. Houve uma pausa na captura durante o vídeo 2. |
| 5 | 22h16–22h17 | Consulta de motivos, seleção, solicitação e confirmação por `CANCELLED`. |

A cotação e a solicitação para pedidos originados no aplicativo iFood são
exclusivas de testes, com verificação de `isTest`, loja, canal e modalidade.
O objetivo de produção é atender o cardápio próprio da Belô. A execução
dos testes não habilita a loja real.

## Como repetir o ensaio na loja de teste

1. Usar o aplicativo Belô Delivery em desenvolvimento e conferir no portal
   a identificação da loja de teste em Bujari (AC). Usar apenas dados fictícios.
   O endereço gerado anteriormente ficava fora da cobertura. Usar um destino
   próximo da loja e conferir o endereço e as coordenadas antes de cotar.
2. No ambiente isolado, usar a configuração de [localização](LOCALIZACAO-IFOOD.md)
   e aplicar as migrações até `0014_operacoes_entrega_ifood`. Conferir permissões
   de Shipping, Events e consulta de detalhes de Order. Guardar o segredo
   do aplicativo somente no ambiente protegido. Não reutilizar a loja de produção.
3. Com a unidade de teste configurada e os processos do Celery ativos, executar
   `python manage.py cotar_entrega_ifood LATITUDE LONGITUDE`. Essa consulta
   não chama entregador. Registrar preço, distância e prazo. Se a loja ou a
   simulação não estiverem confirmadas no portal, parar antes da criação.
4. Fazer um pedido sintético pelo cardápio de teste. Usar pagamento simulado
   e aceite automático nesse ambiente. Conferir que um pedido pago e em preparo
   origina apenas uma corrida e que uma retirada não origina corrida.
   Guardar o identificador retornado e conferir o rastreio na tela do cliente.
5. Acompanhar os cenários abaixo em corridas de teste distintas. Se o simulador
   não gerar algum evento, registrar a limitação e pedir orientação ao iFood.
   Não apresentar dados simulados localmente como evidência de chamada à API.

| Cenário | O que conferir |
| --- | --- |
| Coleta | Conferir o código nos detalhes do pedido. Testar erro e acerto. Aguardar a saída informada pelo iFood. |
| Entrega | Conferir a saída e a conclusão a partir dos eventos do iFood. Repetir um evento e conferir que a transição ocorre uma única vez. |
| Novo endereço | A gerência tem até 15 minutos para responder. Conferir separadamente aceite e recusa. O endereço só muda com a confirmação do iFood. |
| Cancelamento | Selecionar um motivo oferecido pelo iFood. Conferir recusa e confirmação em corridas distintas. O pagamento do cliente permanece separado da corrida. |
| Falha de comunicação | Se o envio ficar incerto, verificar o registro no iFood antes de qualquer nova tentativa. A consulta de eventos é uma tarefa independente a cada 30 segundos. |
| Cozinha | Confirmar em separado que a comanda sai uma única vez na impressora da unidade. |

## Evidências para o chamado

Registrar por cenário o horário com fuso, o identificador de teste, a operação,
o retorno HTTP observado, o evento recebido e o resultado no painel. Remover
segredos, cabeçalhos de autenticação, telefones, endereços reais, links pessoais
e códigos reais. Demonstrar o campo de coleta apenas em pedido virtual.
Não anexar uma cópia do ambiente ou dos logs brutos.

Os registros `ifood operacao=... resultado=... duracao_ms=...` medem chamadas
do sistema, incluindo as tentativas internas de leitura. Agrupar por operação
e período, indicando total, sucessos, falhas, respostas incertas e duração média.
A taxa de sucesso técnico é a quantidade de sucessos dividida pelo total, em
porcentagem. Um código recusado com resposta válida da API é um sucesso técnico
e uma recusa de negócio. Relatar ambos. Confirmar a retenção dos registros e o
recebimento dos alertas no ambiente de implantação. Um alerta no log local
não prova que alguém recebeu a notificação.

No [portal do desenvolvedor](https://developer.ifood.com.br/pt-BR/developer/tickets),
abrir uma solicitação de homologação para o aplicativo e a loja de teste.
Selecionar Shipping. Informar data, horário, fuso e client_id de teste.
Fornecer um link de leitura por vídeo. Anexar o JSON revisado da consulta
HTTP Requests do portal, filtrada por aplicativo e período das gravações.
Relacionar as limitações conforme os [critérios do módulo](https://developer.ifood.com.br/pt-BR/docs/food/guides/modules/shipping/homologacao).
Após aprovação, solicitar
[acesso à loja real](https://developer.ifood.com.br/en-US/docs/getting-started/first-steps/request-access)
e confirmar a autorização pela equipe da Belô antes de ligar o envio automático.

Referências do iFood · [Pedidos de canais próprios](https://developer.ifood.com.br/en-US/docs/food/guides/modules/shipping/outside)
· [Eventos](https://developer.ifood.com.br/en-US/docs/food/guides/modules/order/events)
· [Operações de coleta](https://developer.ifood.com.br/en-US/docs/food/guides/modules/order/endpoints).
