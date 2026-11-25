# Pagamentos — Fase 5

## Integração PagBank

O checkout da Belô usa a [API de Pedidos e Pagamentos](https://developer.pagbank.com.br/docs/pedidos-e-pagamentos-order)
para Pix Copia e Cola e cartão de crédito à vista. O navegador criptografa o
cartão com o SDK oficial. CPF e e-mail são usados na cobrança e os dados do
cartão ficam fora do banco. O pedido e seu identificador remoto são persistidos
antes do débito. A confirmação do pedido exige consulta ao PagBank, com conferência
da referência, método, moeda e valor integral. O webhook assinado acelera a
conciliação periódica. Se a resposta do cartão for inconclusiva, a tentativa
permanece pendente até o provedor responder.

| Variável | Valor ou origem |
| --- | --- |
| `GATEWAY_PIX` | `pagbank` |
| `PAGBANK_AMBIENTE` | `sandbox` em desenvolvimento e homologação, `producao` no ambiente comercial |
| `PAGBANK_TOKEN` | Token da conta correspondente, guardado no ambiente da API e do worker |
| `PAGBANK_URL_WEBHOOK` | URL HTTPS de `/api/webhooks/pagamentos/` |
| `PAGBANK_CHAVE_PUBLICA_CARTAO` | Chave pública do tipo `card`, usada pelo navegador |
| `PAGBANK_CHAVE_PUBLICA_WEBHOOK` | Chave pública do tipo `webhook` em Base64 DER, atualizada quando houver rotação |

Na homologação atrás do Caddy, configure `WEBHOOK_PAGBANK_ATIVO=true` no ambiente
do proxy para liberar o POST do PagBank. O Django valida `x-payload-signature`
antes de enfileirar o identificador do pedido no PagBank. O ambiente comercial exige as
credenciais de produção e a chave pública de verificação do webhook.
[Assinaturas](https://developer.pagbank.com.br/reference/validacao-de-autenticidade)
· [Chaves públicas](https://developer.pagbank.com.br/reference/consultar-chave-publica)

Para ativar, confirme a titularidade da conta empresarial, chave Pix ativa e
habilitação de vendas online. Depois de configurar a conta sandbox e aplicar as
migrações, confira um Pix pago, um cartão aprovado, um cartão recusado, o webhook
e os estornos antes de solicitar a
[homologação do PagBank](https://developer.pagbank.com.br/docs/solicitar-homologacao).
A etapa de aprovação usa credenciais de teste. Antes de receber pagamentos
comerciais, atualize a política de privacidade pública para refletir o envio
de CPF e e-mail ao PagBank. Mantenha os ambientes de teste e produção isolados.

Na instalação auditada em 10/11/2026, o adaptador em execução era o falso.
O roteiro de aceite do sandbox deve partir do checkout de BH e verificar Pix
aprovado e expirado, cartão aprovado e recusado, conciliação, reenvio de webhook
e devolução. O botão de finalizar e a rota `/bh/finalizar` ainda exigem
`NEXT_PUBLIC_AMBIENTE=homologacao` no frontend. A abertura comercial exige
adequar essa condição e testar o perfil comercial.

## Registro da fase com o provedor simulado

Implementação local de 4 de setembro de 2026, na branch `m11/pagamentos-fase-5`.
O único adaptador disponível é `GatewayPixFalso`. O checkout está integrado ao
frontend e publicado na homologação BH; não há cobrança real ou operação comercial.
Este documento atualiza as referências históricas
que ainda descrevem todo o módulo como futuro.

Em 02/11/2026, WhatsApp usa Meta e uma saudação real foi aceita. Isso não altera
`GATEWAY_PIX=falso` nem comprova entrega real dos avisos de pagamento.
[Contrato do bot](MENSAGENS.md).

## Domínio e conciliação

`Pagamento` pertence à mesma unidade do pedido e registra uma tentativa de Pix, com
valor `Decimal`, identificador único no gateway, vencimento e datas de aprovação e
estorno. Um pedido pode ter várias tentativas; o serviço permite somente uma pendente
ou aprovada de cada vez. Tentativas expiradas permanecem no histórico.

As transições são `pendente -> aprovado/expirado/recusado` e `aprovado -> estornado`.
Repetir a mesma operação é idempotente; tentar outra saída de um estado terminal pelo
serviço direto gera `TransicaoPagamentoInvalida`. Eventos de gateway recebidos depois
da transição são ignorados.

Criação e transições seguem a ordem de bloqueio **pedido, depois pagamento**. O pedido
é relido dentro da transação; uma instância desatualizada não autoriza nova cobrança.
`select_for_update(of=("self",))` limita o bloqueio à linha pretendida. Os testes de
concorrência usam conexões independentes e transações reais no PostgreSQL.

O contrato entre os domínios é explícito:

- `pedidos.servicos.confirmar_pagamento`: aceita somente pedido `criado` e valor igual
  ao total congelado, confirma e registra `pagamento_confirmado` com ator de sistema.
- `pagamentos.servicos.solicitar_estorno`: exige gerente ou administrador com usuário
  e vínculo ativos na unidade; só grava sucesso após o adaptador responder. A tarefa
  `executar_estorno(pagamento_id, ator_id)` executa esse contrato com retry.
- `pedidos.servicos.cancelar_por_pagamento_expirado`: cancela pedido `criado` depois
  que a conciliação, ainda sob o bloqueio, confirma que nenhuma cobrança está viva.

Estorno preserva `aprovado_em`, grava `estornado_em` e registra um evento no pedido.
Pedido `concluido` permanece concluído e recebe `estorno_pos_conclusao`. Nos outros
estados, o evento é `estorno_realizado`; o serviço de pagamento não muda o pedido.
O painel e seu endpoint de cancelamento continuam sem disparar estornos: o contrato
assíncrono está disponível para a integração administrativa posterior. Não interpretar
um estorno isolado como cancelamento operacional do pedido.

Pagamento divergente não confirma o pedido. O processamento registra uma única
ocorrência `pagamento_divergente` por cobrança e preserva o pagamento pendente para
investigação, sem tratar uma divergência permanente como indisponibilidade transitória.
O Django Admin de pagamentos permite apenas consulta.

## API pública local

| Método e rota | Resultado |
| --- | --- |
| `POST /api/pedidos/` | 201: pedido e primeira cobrança criados na mesma transação |
| `GET /api/pedidos/{codigo_publico}/` | 200: acompanhamento por token opaco |
| `GET /api/unidades/{slug_unidade}/pedidos/{codigo_publico}/` | 200: acompanhamento com conferência adicional da unidade |
| `POST /api/pedidos/{codigo_publico}/pagamentos/` | 201: nova tentativa para pedido ainda criado, sem cobrança viva |
| `POST /api/webhooks/pagamentos/` | 200: evento assinado aceito na fila |

Exemplo de entrada do checkout:

```json
{
  "slug_unidade": "bh",
  "tipo_entrega": "retirada",
  "cliente_nome": "Cliente de teste",
  "cliente_telefone": "31999990000",
  "itens": [{"produto_id": 1, "quantidade": 2, "adicionais_ids": []}]
}
```

`observacoes` e `observacao` de cada item são opcionais. Entrega exige `endereco`
com `cep`, `logradouro`, `numero`, `bairro` e `cidade`; `complemento` é opcional.
Os identificadores de produtos e adicionais precisam pertencer ao cardápio disponível
da unidade. O servidor revalida o expediente ao abrir o checkout, calcula preços,
adicionais e frete e congela os snapshots. Valores enviados pelo cliente não são fonte
de preço. Totais acima da precisão monetária do modelo são rejeitados antes de gravar.

A resposta do pedido contém exclusivamente `codigo_publico`, `numero`, `estado`,
`tipo_entrega`, `subtotal`, `taxa_entrega`, `total`, `tempo_estimado_min` e `pagamento`.
Este último contém `estado`, `valor`, `copia_e_cola` e `expira_em`. Nome, telefone,
endereço, observações, identificadores internos e identificador do gateway não são
publicados. As rotas de pedido recebem `Cache-Control: no-store`.
O acompanhamento por unidade e o consumo pela tela de BH estão descritos em
[ACOMPANHAMENTO-PUBLICO.md](ACOMPANHAMENTO-PUBLICO.md).

Checkout e regeneração compartilham limite de dez tentativas por minuto por IP.
As rotas são anônimas e não usam a sessão da equipe. No ambiente local, o cache padrão
do Django limita por processo; uma implantação com vários processos precisará de cache
compartilhado para esse limite, junto da integração real.

Erros usam `{"erro":{"codigo":"...","mensagem":"..."}}`: `VALIDACAO` (400),
`NAO_ENCONTRADO` (404), `TRANSICAO_INVALIDA` (409), `LIMITE_EXCEDIDO` (429) e
`PAGAMENTO_INDISPONIVEL` (503). Falha do adaptador na criação desfaz pedido, itens,
sequência e eventos dentro da transação local.

## Webhook e tarefas

O falso usa HMAC-SHA256 hexadecimal do corpo original, no cabeçalho `X-Assinatura`.
O JSON deve conter `identificador_gateway`. Outros campos, inclusive `estado`, não
determinam a transição. A view verifica assinatura, valida a entrada e enfileira somente
o identificador, sem consulta ao banco de domínio. Assinatura inválida retorna 401;
entrada inválida, 400; falha de transporte para a fila, 503 para permitir reenvio.

O worker reconsulta o gateway sob bloqueio antes de decidir. A expiração consulta o
provedor antes de cancelar, para recuperar pagamentos feitos cujo webhook não chegou.

| Tarefa | Frequência/entrada |
| --- | --- |
| `processar_evento_pagamento` | identificador recebido no webhook ou na varredura |
| `expirar_pagamentos_pendentes` | a cada 60 s: vencidos e tentativas encerradas de pedidos criados |
| `verificar_pagamentos_pendentes` | a cada 300 s: pendentes criados há mais de dois minutos |
| `executar_estorno` | pagamento e ator identificados por id, acionamento interno |

As varreduras enfileiram cada cobrança separadamente. Falha de uma não impede a
conciliação das demais. O Celery descobre módulos `tarefas.py` explicitamente.
São cinco retries com backoff e jitter, totalizando seis tentativas; falha definitiva
registra `execucao.TarefaMorta`. O payload contém os argumentos necessários ao reprocesso.
Não há botão ou comando automático de reprocesso nesta fase: investigar a causa e
reenfileirar a tarefa identificada, registrando `reprocessado_em` após o envio à fila.

A regeneração é possível enquanto o pedido continua `criado`. Depois que a varredura
o cancela, é necessário outro checkout; a regeneração não reabre pedido cancelado.

## Configuração e operação

| Configuração | Uso |
| --- | --- |
| `GATEWAY_PIX` | `falso` somente em desenvolvimento/teste |
| `PIX_TTL_SEGUNDOS` | duração da cobrança; padrão 1800 |
| `SEGREDO_WEBHOOK_PAGAMENTOS` | segredo do HMAC; obrigatório |
| `REDIS_URL` | broker; padrão local `redis://redis:6379/0` |

Desenvolvimento exige segredos privados por instalação e recusa valores públicos
anteriores, vazios ou com menos de 32 caracteres. Gere-os e provisione o banco conforme
[`SEGREDOS-LOCAIS.md`](SEGREDOS-LOCAIS.md). Somente o módulo de teste fixa segredos
determinísticos, o adaptador e a execução de tarefas no próprio processo. `pytest` força
`config.settings.teste`, mesmo quando iniciado dentro do container da API.

Produção não permite o falso. `PagamentosConfig.ready()` verifica a configuração na
inicialização. A fase original, com o simulador como único provedor, era bloqueada
em produção. A CI verifica esse bloqueio e verifica separadamente as flags de
segurança do Django.

```sh
python scripts/preparar_ambiente_local.py
docker compose up -d --wait banco redis
docker compose run --rm --build provisionar
docker compose up -d api
docker compose exec -T api python manage.py migrate --noinput
docker compose up -d worker beat
docker compose exec -T api python -m pytest -q
docker compose exec -T worker celery -A config inspect registered
docker compose exec -T api python scripts/validar_pagamentos_locais.py
```

O worker local usa duas execuções simultâneas; o beat guarda seu arquivo em `/tmp` do
container. É necessário reiniciar o worker após alterações no código, pois ele não usa
o autoreload da API.

O script de integração usa HTTP e filas reais locais. Cria uma unidade temporária
identificada por `qa-pix-`, testa confirmação, estorno, expiração e falha definitiva,
e remove somente os dados criados por ele. Não o execute contra provedor real.

A retomada atualizou Celery de 5.6.1 para 5.6.3 após reproduzir atraso indefinido de
retry no worker Django. A inicialização de `DjangoWorkerFixup` da versão antiga
instanciava outro `WorkController`; a correção está no
[PR upstream 10048](https://github.com/celery/celery/pull/10048).

O Django REST Framework foi atualizado para 3.17.2 para corrigir os dois alertas
moderados reportados pelo Dependabot na versão herdada. Um teste do checkout reproduziu
a aceitação de JSON acima de `DATA_UPLOAD_MAX_MEMORY_SIZE`; com a atualização, a
requisição é recusada antes de criar pedido. As correções de tamanho de corpo e
`AdminRenderer` constam nas
[notas oficiais do DRF](https://www.django-rest-framework.org/community/release-notes/#3172).

Antes do gateway real: definir autenticação e estados do provedor, idempotência de
criação e estorno, timeouts e reconciliação de pagamentos tardios. Uma transação do
PostgreSQL não desfaz efeitos num provedor externo: a criação síncrona com rollback
local desta fase precisa dessa revisão antes de qualquer cobrança real. Não há
implementação ou validação de sandbox, frontend de checkout, financeiro ou go-live.

## Evidência da retomada

Na rodada final local, a suíte passou em **226 testes**, com PostgreSQL e settings de
teste forçados pelo pytest. Concorrência foi exercitada em conexões independentes.
O script por HTTP/Redis/worker confirmou criação, webhook duplicado com efeito único,
estorno após conclusão, expiração e cancelamento, cinco retries e registro de falha
definitiva na sexta tentativa. As fixtures foram removidas e a inspeção do worker
mostrou quatro tarefas registradas e nenhum retry pendente.

Esses resultados demonstram comportamento automatizado e execução local do gateway
falso. Não representam homologação de pagamentos reais, aceite humano do site ou
implantação externa.

[Atualização 05/10/2026: devolução Pix por item, idempotência e confirmação pelo provedor](AJUSTES-PEDIDOS-PAGOS.md).
