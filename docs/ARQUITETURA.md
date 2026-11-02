# Arquitetura — belocafe-backend

Documento de desenho recebido para o backend completo. Ele inclui fases futuras e não
representa, sozinho, o estado atual da implementação.

> **Precedência:** decisões vigentes estão em [`DECISOES.md`](DECISOES.md) e o código
> existente está descrito em [`ARQUITETURA-ATUAL.md`](ARQUITETURA-ATUAL.md). Em caso de
> conflito, esses dois documentos prevalecem. Pagamento está modelado e integrado
> com gateway falso na homologação; provedor real permanece pendente. Os nomes em
> inglês e políticas de purga deste desenho são conceituais, não contratos do código.
> WhatsApp ativo e limites do aceite de 02/11/2026: [MENSAGENS.md](MENSAGENS.md).

> Para as **regras que se autoexecutam**, veja `../CLAUDE.md`.
> Para **segurança**, `SEGURANCA.md`. Para **deploy/operação**, `DEPLOY.md`.

---

## 1. Visão geral

Três canais de entrada consomem a mesma API DRF e, por baixo, as mesmas regras
(`servicos.py`):

- **Cardápio público** (Next.js `/[unit]`) → leitura de catálogo + checkout.
- **Painel autenticado** (Next.js `/admin`) → operação (board), cardápio, cupons,
  relatórios.
- **Bot WhatsApp** (webhook Meta) → saudação + comprovante (reforço).

Princípios que atravessam tudo:

- **Multi-tenancy por linha** (`unit_id` + manager com escopo) — ADR-001.
- **Regra de negócio na camada de serviços** — ADR-004.
- **Pedido é imutável** (snapshot) — ADR-002.
- **`Order` e `Payment` são máquinas separadas**, conectadas só por um contrato de 3
  chamadas — ADR-003.
- **Dinheiro é `Decimal`; o servidor recalcula tudo.** Frontend nunca decide valor.

---

## 2. Modelo de dados (ERD)

### 2.1 Entidades

**Fundação**
- **`Unidade`** — unidade física. `nome`, `slug` (usado na URL pública),
  `identificador_whatsapp` (⚠️ P4), `ativo`, `fuso_horario`
  (`America/Sao_Paulo`), e a
  **configuração de entrega**: `aceita_retirada`, `aceita_entrega`, `modo_frete`
  (`fixo`/`por_faixa`/`gratis`), `valor_frete` (Decimal), `faixas_frete` (JSON — lista de
  `{ate_subtotal, valor}`), `tempo_estimado_retirada_min`, `tempo_estimado_entrega_min`.
  Tudo editável pelo painel.
- **`Usuario` + `VinculoUsuarioUnidade`** — equipe e vínculo N:N com unidade(s).
  Papéis: `admin_geral`, `gerente_unidade`, `atendente`. **Não há cadastro de cliente
  final.**

**Catálogo**
- **`Categoria`** — `unidade_id`, `nome`, `ordem`, `ativo`.
- **`Produto`** — pertence a uma categoria e, por consequência, a uma única unidade.
  Possui `nome`, `descricao`, `preco` (Decimal), `chave_foto`, `ativo` e
  `disponivel`.
- **Não existe catálogo compartilhado nem `ProdutoUnidade`.** Categorias, produtos,
  preços, disponibilidade e adicionais são independentes por unidade.
- **`GrupoAdicional`** — grupo de opções de um produto. `produto_id`, `nome`,
  `minimo_selecoes`, `maximo_selecoes`. **Uma estrutura cobre variações E adicionais:**
  tamanho = `minimo=1,maximo=1`;
  extras = `min=0,max=N`.
- **`Adicional`** — `grupo_id`, `nome`, `acrescimo_preco` (Decimal), `disponivel`.

**Pedido (núcleo transacional)**
- **`Order`** — `unit_id`, `numero` (`BH-042`), `codigo_publico` (token aleatório),
  `status`, `tipo_entrega` (`retirada`/`entrega`), `cliente_nome`, `cliente_telefone`,
  `endereco` (JSON: cep, logradouro, numero, complemento, bairro, cidade), `observacoes`,
  `subtotal`, `desconto`, `taxa_entrega` (**snapshot** do frete), `total`,
  `cupom_codigo_snapshot`, `tempo_estimado_min` (snapshot), `criado_em`.
  **Invariante:** `total = subtotal − desconto + taxa_entrega`.
- **`OrderItem`** — **SNAPSHOT.** `order_id`, `product_id` (rastreio, nunca preço),
  `nome_snapshot`, `preco_snapshot`, `quantidade`, `observacao`.
- **`OrderItemAddOn`** — **SNAPSHOT.** `order_item_id`, `nome_snapshot`,
  `preco_delta_snapshot`.
- **`OrderEvent`** — timeline/auditoria. `order_id`, `tipo`, `de_status`, `para_status`,
  `ator`, `criado_em`. Registra também eventos sem transição (ex.:
  `estorno_pos_conclusao`).
- **`OrderSequence`** — gerador da numeração amigável. `unit_id`, `data`, `ultimo`.
  Unicidade `(unit, data)`. Dentro da transação do checkout: `select_for_update` na linha
  do dia, incrementa `ultimo`, monta `{slug}-{ultimo:03d}`.

**Pagamento e promoção**
- Pagamento é exclusivamente online. `Pagamento` e o gateway falso estão
  implementados; [PAGAMENTOS.md](PAGAMENTOS.md) descreve o contrato atual.
  Não há pagamento na retirada, entrega ou confirmação manual. Provedor real pendente.
- **`Coupon`** — `codigo`, `tipo` (`percentual`/`valor`), `valor`, `unit_id`, `valido_de`,
  `valido_ate`, `valor_minimo` (nullable), `limite_usos` (nullable = ilimitado),
  `um_por_telefone` (bool), `ativo`.

**Messaging**

Referência conceitual original abaixo. O código atual usa `Contato`,
`MensagemRecebida`, `MensagemEnviada` e `CodigoVinculo`; ver [MENSAGENS.md](MENSAGENS.md).
Não presumir a purga periódica sugerida abaixo como funcionalidade implementada.

- **`Contact`** — registro mínimo de conversa. `telefone` (E.164), `unit_id`,
  `primeiro_contato_em`, `ultima_interacao_em`. Unicidade `(telefone, unit)`. Sustenta
  "é primeiro contato?" e "estou dentro da janela de 24h?".
- **`ProcessedMessage`** — dedup de webhook Meta. `message_id` (único), `recebido_em`.
  Purga registros com > 30 dias. (Tabela em vez de chave Redis: sobrevive a restart do
  Redis, é auditável, e o volume é desprezível para o Postgres.)

**Infraestrutura de execução**
- **`DeadTask`** — tasks que esgotaram os retries. `task_name`, `payload` (JSON), `erro`,
  `tentativas`, `criado_em`, `reprocessado_em` (nullable). Caixa de reprocesso manual.

### 2.2 Diagrama

```mermaid
erDiagram
  UNIDADE ||--o{ CATEGORIA : tem
  UNIDADE ||--o{ PEDIDO : recebe
  UNIDADE ||--o{ CUPOM : define
  UNIDADE ||--o{ VINCULO_USUARIO_UNIDADE : vincula
  UNIDADE ||--o{ SEQUENCIA_PEDIDO : numera
  UNIDADE ||--o{ CONTATO : conversa
  USUARIO ||--o{ VINCULO_USUARIO_UNIDADE : pertence
  CATEGORIA ||--o{ PRODUTO : agrupa
  PRODUTO ||--o{ GRUPO_ADICIONAL : possui
  GRUPO_ADICIONAL ||--o{ ADICIONAL : contem
  PEDIDO ||--|{ ITEM_PEDIDO : contem
  PEDIDO ||--o{ EVENTO_PEDIDO : registra
  PEDIDO }o--o| CUPOM : aplica
  ITEM_PEDIDO ||--o{ ADICIONAL_ITEM_PEDIDO : snapshot
```

`ProcessedMessage` e `DeadTask` são tabelas de apoio autocontidas — sem relação com o
núcleo.

### 2.3 Decisão encerrada: cardápios independentes

Cada unidade tem categorias, produtos, preços, disponibilidade e adicionais próprios.
As entidades do cardápio carregam `unidade_id` diretamente ou o alcançam por uma relação
obrigatória. Não existe entidade intermediária para compartilhar produto entre unidades.

---

## 3. Máquinas de estado

**Princípio (ADR-003):** `Order` e `Payment` têm estados próprios e separados. Conectam-se
só pelo contrato de conciliação (§4). Nunca um estado de pagamento dentro do pedido.

### 3.1 Order

```
                  ┌─────────────────────────────────────────────┐
                  ▼                                             │
   criado ──▶ confirmado ──▶ em_preparo ──▶ pronto ──▶ concluido
     │            │              │
     ▼            ▼              ▼
  cancelado ◀─────┴──────────────┘
```

| De | Para | Quem dispara | Condição |
|----|------|--------------|----------|
| — | `criado` | sistema | checkout finalizado |
| `criado` | `confirmado` | confirmação online futura | o provedor online confirmar o pagamento; não existe confirmação manual |
| `criado` | `cancelado` | cliente, sistema (timeout) ou gerente | cliente desiste, **ou** todos os `Payment` expiraram (chamada 3) |
| `confirmado` | `em_preparo` | gerente/atendente | cozinha começou |
| `em_preparo` | `pronto` | gerente/atendente | pedido finalizado |
| `pronto` | `concluido` | gerente/atendente | entregue/retirado |
| `confirmado`/`em_preparo` | `cancelado` | gerente | com motivo; **se já pago, dispara estorno** |

**Não existe `aguardando_pagamento`.** "Aguardando pagamento" é `Order=criado` +
`Payment=pendente`. Manter isso fora do pedido é o que evita os estados combinatórios.

**Estorno pós-conclusão:** estornar um pedido já `concluido` **não transiciona o pedido**
(`concluido` é terminal). O gerente aciona `payments.solicitar_estorno(payment_id)`
direto; o `Payment` vai `aprovado → estornado`; um `OrderEvent` do tipo
`estorno_pos_conclusao` registra o fato. Por isso o **faturamento filtra
`Payment.aprovado`**, não só `Order.concluido`.

### 3.2 Payment

```
   pendente ──▶ aprovado ──▶ estornado
     │
     ├──▶ expirado
     └──▶ recusado
```

| De | Para | Quem dispara | Condição |
|----|------|--------------|----------|
| — | `pendente` | sistema | cobrança Pix criada no gateway |
| `pendente` | `aprovado` | webhook assinado **ou** polling servidor→gateway | gateway confirmou |
| `pendente` | `expirado` | sistema (timeout) | TTL do Pix estourou |
| `pendente` | `recusado` | gateway | falha informada pelo gateway |
| `aprovado` | `estornado` | gerente | único caminho de saída de `aprovado` |

**Idempotência (inegociável):** uma transição de `pendente` só acontece se o `Payment`
ainda estiver `pendente` (carregado com `select_for_update`). Webhook duplicado encontra o
`Payment` já não-pendente → no-op.

**Regeneração:** Pix expirado não é beco sem saída — `POST /api/orders/{codigo}/payments`
cria **outro** `Payment` `pendente` para o mesmo pedido (por isso Order↔Payment é 1:N).

---

## 4. Contrato de conciliação Order ↔ Payment

Exatamente **três chamadas de serviço explícitas** — nada de signals, nada de um módulo
lendo o estado do outro direto. **Quem decide a transição do pedido é sempre `orders`.**

**Chamada 1 — pagamento aprovado → confirma pedido**
```python
orders.confirmar_pagamento(order_id, payment_id)
```
Disparada quando `Payment` vai `pendente → aprovado`. `orders` valida (pedido ainda
`criado`? **o valor do Payment bate com o total do pedido?**) e faz `criado → confirmado`.

**Chamada 2 — pedido cancelado depois de pago → solicita estorno**
```python
payments.solicitar_estorno(payment_id)
```
Disparada quando um `Order` pago vai para `cancelado` (ou o gerente estorna um pedido
`concluido`). `payments` faz `aprovado → estornado` e aciona o gateway.

**Chamada 3 — todos os Pix do pedido expiraram → cancela pedido**
```python
orders.cancelar_por_pagamento_expirado(order_id)
```
Disparada pela task periódica de expiração ao detectar um `Order` em `criado` sem nenhum
`Payment` `pendente` nem `aprovado`. `orders` valida (ainda `criado`?) e faz
`criado → cancelado` com ator `sistema`.

Esses são os **únicos** pontos de contato entre os dois domínios.

---

## 5. Contratos de API (resumo)

Autenticação do painel: **sessão + cookies** (ADR-005). Toda rota
`/api/administracao/...` valida o vínculo `VinculoUsuarioUnidade`. Detalhes de
CSRF/cookies em `SEGURANCA.md`.

**Autenticação**

| Método | Rota | Faz |
|--------|------|-----|
| GET | `/api/autenticacao/csrf/` | configura o cookie CSRF antes do login |
| POST | `/api/autenticacao/entrar/` | cria sessão; devolve usuário + unidades + papel |
| POST | `/api/autenticacao/sair/` | encerra sessão |
| GET | `/api/autenticacao/sessao/` | usuário logado + unidades + papel |

**Público (cardápio)**

| Método | Rota | Faz |
|--------|------|-----|
| GET | `/api/unidades/{slug_unidade}/informacoes/` | modos aceitos, frete e tempos estimados (exibir antes do checkout) |
| GET | `/api/unidades/{slug_unidade}/cardapio/` | categorias + produtos disponíveis, preço vigente resolvido |
| GET | `/api/unidades/{slug_unidade}/produtos/{produto_id}/` | produto com grupos de adicionais |
| POST | `/api/{unit}/coupons/validate` | valida cupom contra o carrinho |
| POST | `/api/{unit}/orders` | checkout — cria pedido (+ Pix se `metodo=pix`); **servidor recalcula tudo** |
| GET | `/api/orders/{codigo_publico}` | acompanhamento público (sem login) |
| GET | `/api/orders/{codigo_publico}/payment` | status do Pix vigente (polling) |
| POST | `/api/orders/{codigo_publico}/payments` | gera novo Pix para pedido `criado` cujo Pix expirou |

**Painel (autenticado)**

| Método | Rota | Faz |
|--------|------|-----|
| GET | `/api/administracao/unidades/{slug}/pedidos/?estado=` | fila do board (polling) |
| PATCH | `/api/administracao/unidades/{slug}/pedidos/{id}/estado/` | transição de estado |
| CRUD | `/api/administracao/unidades/{slug}/produtos/`, `/categorias/`, `/grupos-adicionais/`, `/adicionais/` | gestão do cardápio |
| POST | `/api/administracao/unidades/{slug}/produtos/{id}/foto/` | upload futuro de foto |
| CRUD | `/api/administracao/unidades/{slug}/cupons/` | promoções futuras |
| GET/PATCH | `/api/administracao/unidades/{slug}/configuracao-entrega/` | frete, atendimento e tempos |
| GET | `/api/administracao/unidades/{slug}/relatorios/...` | agregações futuras |

**Webhooks**

| Método | Rota | Faz |
|--------|------|-----|
| POST | `/webhooks/payment` | evento do gateway (verifica assinatura, 200, enfileira) |
| GET+POST | `/webhooks/whatsapp` | verificação (`hub.challenge`) + recepção (200, enfileira) |

**Envelope de erro:** `{"erro": {"codigo": "...", "mensagem": "..."}}`.

| HTTP | codigo | Quando |
|---|---|---|
| 400 | `VALIDACAO` | payload inválido; item indisponível no checkout (mensagem diz qual) |
| 401 | `NAO_AUTENTICADO` | sessão ausente/expirada no painel |
| 403 | `SEM_PERMISSAO` | usuário sem vínculo com a unidade do recurso |
| 404 | `NAO_ENCONTRADO` | slug/produto/`codigo_publico` inexistente (nunca revelar "quase existe") |
| 409 | `TRANSICAO_INVALIDA` | transição fora da máquina |
| 422 | `CUPOM_INVALIDO` | expirado/fora da janela/abaixo do mínimo/limite atingido |

---

## 6. Sequências de webhook

### 6.1 Gateway de pagamento

```
Gateway        Django (web)         Fila (Celery)              Domínio
   │── POST evento ─▶                     │                       │
   │                │─ verifica assinatura │                       │
   │◀──── 200 ──────│  (responde JÁ)       │                       │
   │                │─ enfileira task ────▶│─ carrega Payment      │
   │                │                      │  (select_for_update)  │
   │                │                      │─ se ≠ pendente: NO-OP  │  (idempotência)
   │                │                      │─ consulta gateway p/   │  (nunca só o POST)
   │                │                      │  confirmar status real │
   │                │                      │─ pendente → aprovado ─▶│─ orders.confirmar_pagamento()
   │                │                      │                       │─ Order: criado → confirmado
   │                │                      │─ enfileira comprovante▶│  (messaging)
```

**Rede de segurança (não opcional):** task periódica (beat, ~60s) consulta o gateway sobre
`Payment` `pendente` não expirados. O webhook é o caminho rápido; o polling é o que salva
quando o webhook se perde. **O pior cenário de UX é o cliente pagar e o pedido não
confirmar** — este passo o elimina.

**Expiração (mesma task):** `Payment` vencido → `expirado`. Se o `Order` ficou sem nenhum
`Payment` vivo → **chamada 3**. Tasks que esgotam retries caem em `DeadTask`.

### 6.2 Meta WhatsApp

```
Meta           Django (web)         Fila (Celery)
  │── GET verify ───▶                     │   (uma vez, no setup — ecoa hub.challenge)
  │── POST msg ─────▶                     │
  │◀──── 200 ───────│  (responde JÁ)       │
  │                 │─ enfileira task ────▶│─ dedup: INSERT em ProcessedMessage
  │                 │                      │  (message_id único; conflito = NO-OP)
  │                 │                      │─ roteia phone_number_id → unit (⚠️ P4)
  │                 │                      │─ upsert Contact; atualiza ultima_interacao_em
  │                 │                      │─ se Contact era novo: saudação + link do cardápio
```

**Regra da janela de 24h (envio):** ao enviar qualquer mensagem (ex.: comprovante), se
`ultima_interacao_em` está dentro de 24h → **texto livre**; senão → **template aprovado**.
Um cliente pode pedir pelo link sem nunca ter falado no WhatsApp — nesse caso não há
`Contact` e o comprovante **só** sai por template. Todo envio é task com retry.

---

## 7. ADRs (decisões arquiteturais)

### ADR-001 — Multi-tenancy por linha
Coluna `unit_id` + manager com escopo obrigatório. Schema/banco por tenant resolve um
problema que este projeto não tem (centenas de tenants desconfiados) e cobra o preço todo
dia (migrações ×N, deploy ×N, relatório comparativo vira projeto). O isolamento é
**estrutural no código** — impossível de esquecer, nunca filtro manual.

### ADR-002 — Snapshot de preço/nome/adicionais no pedido
`OrderItem`/`OrderItemAddOn` copiam nome e preço na compra (o pedido também copia
`taxa_entrega` e `cupom_codigo_snapshot`). O cardápio muda toda semana; pedidos são
imutáveis. **Irreversível** — não há migração que recupere o preço de um dia passado.
Custo de fazer certo: alguns campos. De consertar depois: impossível.

### ADR-003 — Pedido e pagamento futuro como máquinas separadas
Quando a fase de pagamento online começar, os estados serão próprios e conectados por
contrato explícito. Formas offline e confirmação manual não existem. A separação evita
estados combinatórios e permite construir pedidos antes de escolher e integrar o
provedor online.

### ADR-004 — Regra de negócio em camada de serviços
Regras em `servicos.py`; views/serializers finos. Três canais (cardápio, painel, bot)
aplicam as mesmas regras; lógica em view fica soldada ao `request`. Vira verificação
automática no `CLAUDE.md`.

### ADR-005 — Painel Next.js autenticado + polling (não WebSocket)
Board atualiza por polling de 10–15s + alerta sonoro. 130 pedidos/dia = um pedido novo a
cada vários minutos no pico; "aparece em até 15s" vs "instantâneo" é indiferente para a
operação. WebSocket (Channels) adiciona servidor ASGI, camada no Redis e bugs de conexão
para uma pessoa manter. Migrar depois não toca o domínio.

### ADR-006 — Frete como configuração da unidade, com snapshot no pedido
O frete é config viva da `Unit` (`fixo`/`por_faixa`/`gratis`), calculado pelo servidor no
checkout e **copiado** para `Order.taxa_entrega`. A Proposta promete frete configurável
mas exclui cálculo por distância. O frontend nunca decide o frete; exibe o que
`GET /api/unidades/{slug_unidade}/informacoes/` informa e o servidor recalcula.

### ADR-007 — Retenção e anonimização de dados pessoais (LGPD)
Dados pessoais vivem só no pedido (`cliente_nome`, `cliente_telefone`, `endereco`) e no
`Contact`. Job mensal **anonimiza** esses campos em pedidos > 12 meses (marcador
irreversível), preservando os snapshots financeiros. Solicitações de titular: busca por
telefone no admin → exportar (consulta) ou anonimizar (exclusão), mantendo o registro
financeiro. Anonimização é destrutiva por design — só roda com backup íntegro verificado.

---

## 8. O que cada fase consome deste documento

| Fase | Artefato que implementa |
|------|-------------------------|
| Fase 0 — fundação | `Unidade`, `Usuario`/`VinculoUsuarioUnidade` e manager com escopo (ADR-001) |
| Fase 1 — cardápio | entidades independentes por unidade (§2.3) |
| Fase 2 — cardápio público | contratos de leitura (§5), incl. `GET /{unit}/info` |
| Fase 3 — orders | máquina de `Order` (§3.1) + snapshot (ADR-002) + `OrderSequence` + frete/observações |
| Fase 4 — painel | contratos do painel + transições + auth + tela de config de entrega |
| Fase 5 — payments | máquina de `Payment` (§3.2) + conciliação em 3 chamadas (§4) + webhook (§6.1) + `DeadTask` |
| Fase 6 — messaging | webhook Meta (§6.2) + `Contact` + `ProcessedMessage` + janela de 24h — **depende de P4** |
| Fase 7 — promotions | `Coupon` (valor mínimo, janela, limites) + aplicação no checkout |
| Fase 8 — reports | agregações sobre snapshots (faturamento filtra `Payment.aprovado`) + anonimização (ADR-007) |

---

## Premissas ainda abertas

| # | Premissa | Impacto |
|---|----------|---------|
| **P4** ⚠️ | Um número de WhatsApp por unidade × único | Só o roteamento em `messaging`. Um por unidade = `phone_number_id → unit` trivial. Número único = bot pergunta "BH ou SP?" e `Contact` vira único por telefone. |

Ao fechar a premissa restante: registre a resposta, remova o ⚠️ e ajuste este documento
**antes** de codar a fase correspondente. A antiga P5 foi encerrada: os cardápios são
independentes por unidade.
