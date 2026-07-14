# CLAUDE.md — belocafe-backend

> Este arquivo é lido no início de toda sessão (sua ou assistida por IA). Ele é a
> **constituição** do backend: regras que não se negociam, o mapa dos módulos e os
> padrões de código. Se algo aqui conflitar com uma ideia "mais esperta", a regra
> vence — ela existe porque reverter o erro correspondente é caro ou impossível.
>
> Referência profunda: `docs/ARQUITETURA.md`, `docs/SEGURANCA.md`, `docs/DEPLOY.md`.

---

## 1. O que é este projeto

Plataforma de pedidos do **Belô Café** — cafeteria com **duas unidades** (BH/Savassi
e SP/Jardins). O cliente navega o cardápio no celular, monta o carrinho, paga por
**Pix** (ou "na retirada") e acompanha o pedido por uma página pública. A equipe opera
um **painel** (board de pedidos, cardápio, cupons, relatórios). O **WhatsApp** manda o
comprovante — é reforço, não o canal principal.

- **Volume oficial:** ≤ 130 pedidos/dia somando as duas unidades. Carga **não** dirige
  arquitetura neste porte — quando sentir tentação de complexidade "para escalar",
  releia este número.
- **Papel deste backend:** Django + DRF servindo uma API para o frontend Next.js.
  É a **única fonte de verdade** de preço, disponibilidade, validade e estado.

**Stack:** Python 3.12+ · Django + Django REST Framework · Celery + Redis · PostgreSQL 16
· deploy no Render (plano pago — a instância free hiberna e mata os webhooks).

---

## 2. As 8 regras de ouro (inegociáveis)

Cada regra materializa um risco caro de reverter. O número do ADR aponta para o
"porquê" em `docs/ARQUITETURA.md`.

1. **Regra de negócio SÓ em `services.py`.** Views e serializers apenas traduzem HTTP.
   Nenhum `if` de decisão de negócio em view. (ADR-004)

2. **Todo dado operacional passa pelo manager com escopo de unidade.**
   `Model.objects.all()` sem unidade é bug. O caminho sem escopo tem nome gritante
   (`sem_escopo()`) e só se usa em relatório comparativo ou admin. (ADR-001)

3. **`OrderItem` e `OrderItemAddOn` SEMPRE copiam nome e preço (snapshot).** Nunca leia
   preço do catálogo para exibir/faturar um pedido. Vale também para `taxa_entrega` e
   `cupom_codigo_snapshot` no `Order`. (ADR-002)

4. **`Payment` nunca transiciona `Order` diretamente.** Só através do contrato de
   conciliação — as **três** chamadas explícitas de `payments → orders`. Nada de
   signals, nada de um módulo lendo o estado do outro. (ADR-003, §4 do design)

5. **Chamada a serviço externo (Meta, gateway, R2) só via adaptador** (`client.py`,
   `gateway.py`, `storage.py`). Se for escrita e puder demorar/falhar, é **task Celery
   com retry**. Meta ou gateway lentos viram atraso, nunca perda nem pedido travado.

6. **Webhook responde `200` imediatamente e enfileira.** A view do webhook não toca no
   banco de domínio. Todo handler de webhook é **idempotente** (carrega com
   `select_for_update`, no-op se o estado já mudou).

7. **Toda transição de estado tem teste. Todo service público tem teste.** Sem exceção —
   é aqui que mora o projeto inteiro.

8. **Segredos só em variáveis de ambiente.** Nenhum token, senha ou `SECRET_KEY` no
   código ou no git. Se um segredo vazar no histórico, considere-o comprometido e gere
   outro. (ver `docs/SEGURANCA.md`)

---

## 3. Dinheiro (a regra que não cabe em "quase certo")

- **Todo campo monetário é `Decimal`** → `DecimalField(max_digits=8, decimal_places=2)`.
  **Float para dinheiro é bug, não opção.** Isso inclui preços, deltas de adicionais,
  frete, desconto e totais.
- **O servidor recalcula tudo no checkout.** O total que vem do frontend serve, no
  máximo, para conferência/log — **jamais** para gravar. Preço vem de
  `catalog.services.preco_vigente`; frete, do config da unidade; desconto, de
  `promotions.services.aplicar` — sempre recalculado na hora H.
- **Invariante do pedido:** `total = subtotal − desconto + taxa_entrega`. Escreva um
  teste que a verifique.

---

## 4. Mapa dos módulos e suas fronteiras

```
config/        settings por ambiente (base/dev/prod), urls, celery.py, wsgi/asgi
tenancy/       Unit, TimeStampedModel, manager com escopo (ADR-001)
accounts/      User (customizado), UserUnit, papéis, auth do painel
catalog/       Category, Product, ProductUnit, AddOnGroup, AddOn + preco_vigente()
orders/        Order, OrderItem/AddOn (snapshot), OrderEvent, OrderSequence, máquina de estados
payments/      Payment, gateway.py (adaptador), webhook, conciliação, tasks
messaging/     Contact, ProcessedMessage, client.py (Meta), webhook, templates
promotions/    Coupon, aplicar()
reports/       agregações sobre snapshots (SEM modelos próprios)
```

**Regra de ouro das dependências entre módulos:** `orders` chama task de `messaging`
**explicitamente** (ex.: enfileirar comprovante dentro de `transaction.on_commit()`).
**Nunca o contrário. Nunca via signals.** Os únicos pontos de contato entre `orders` e
`payments` são as três chamadas do contrato de conciliação (§4 do design) — tudo
rastreável com Ctrl+clique.

**Padrão interno de cada app de domínio** (sempre o mesmo):

```
<app>/
├── models.py         # só estrutura de dados; nada de regra
├── services.py       # TODA a regra de negócio vive aqui (ADR-004)
├── serializers.py    # tradução de/para JSON; finos
├── views.py          # tradução HTTP; finos, sem decisão de negócio
├── tasks.py          # Celery, quando houver
└── tests/            # transições, services, escopo, snapshot
```

---

## 5. Padrões de código (copie estes, não reinvente)

### 5.1 Manager com escopo (ADR-001)
Consultar dado operacional sem dizer a unidade deve ser **impossível**, não "lembrável".
O caminho padrão exige unidade; a válvula de escape (`sem_escopo`) é gritante e aparece
em code review.

```python
class UnitScopedManager(models.Manager):
    def get_queryset(self):
        raise NotImplementedError(
            "Use .por_unidade(unit) — consulta sem unidade é proibida (ADR-001)"
        )
    def por_unidade(self, unit):
        return UnitScopedQuerySet(self.model).filter(unit=unit)
    def sem_escopo(self):
        return UnitScopedQuerySet(self.model)   # relatório comparativo / admin, só
```

### 5.2 Snapshot (ADR-002)
No momento do checkout, `criar_pedido` **copia** nome e preço para os campos `_snapshot`.
`OrderItem.product` é FK **só para rastreio** — nunca para ler preço depois.

### 5.3 Máquina de estados (orders)
Transições declaradas como dado; toda transição carrega com `select_for_update` (dois
cliques simultâneos no painel não geram transição dupla) e grava um `OrderEvent`.

```python
TRANSICOES = {
    ("criado", "confirmado"), ("criado", "cancelado"),
    ("confirmado", "em_preparo"), ("confirmado", "cancelado"),
    ("em_preparo", "pronto"), ("em_preparo", "cancelado"),
    ("pronto", "concluido"),
}
# NÃO existe estado "aguardando_pagamento": é Order=criado + Payment=pendente.
```

### 5.4 Adaptador de serviço externo
`gateway.py`, `client.py`, `storage.py` expõem a interface que o **domínio** precisa; o
SDK/HTTP do fornecedor vive só lá dentro. Trocar de gateway = reescrever um arquivo.

### 5.5 Webhook (o padrão único de payments e messaging)
`(1)` verifica assinatura → `(2)` responde `200` na hora → `(3)` enfileira task com o id
do evento. A task é idempotente e **reconsulta o fornecedor** para confirmar o estado
real (nunca confia só no corpo do POST).

---

## 6. O que este backend NÃO faz (fronteira de escopo)

Antes de "seria legal se…", cheque: se está abaixo, é **fase futura** (orçamento novo),
não implemente sem alinhar.

- **Sem cadastro de cliente final.** Não existe tabela `Cliente`; o cliente vive nos
  campos do pedido (`cliente_nome`, `cliente_telefone`, `endereco`).
- **Sem fidelidade/pontos, sem cálculo de frete por distância/bairro, sem múltiplos
  gateways, sem WebSocket.** (O board é polling — ADR-005.)
- **Sem antecipar tabelas que o ERD não pede.** Modele o que está na planta
  (`docs/ARQUITETURA.md`); o resto é YAGNI.

Quando surgir pedido novo, a resposta é: *"anoto para orçar como fase futura depois do
go-live"* — e registra no doc de acompanhamento.

---

## 7. Testes (o que sempre precisa existir)

- **Escopo:** produto/pedido de BH não aparece consultando SP (com dois usuários).
- **Snapshot:** cria pedido, muda o preço no catálogo, o pedido mantém o preço antigo.
- **Recálculo servidor:** payload de checkout com total adulterado → servidor grava o
  valor certo.
- **Máquina de estados:** cada transição válida passa; cada inválida levanta erro; evento
  gravado.
- **Idempotência de webhook:** evento duplicado → um só efeito (uma confirmação, um só
  comprovante enfileirado).
- **Rede de segurança:** webhook nunca chega → polling confirma sozinho.
- **Cupom:** expirado, de outra unidade, abaixo do valor mínimo, limite atingido,
  repetição por telefone.

CI (GitHub Actions) roda `ruff` + `pytest` com um Postgres de serviço em todo push/PR.
**Não faça merge com CI vermelha.**

---

## 8. Como trabalhar aqui

- **Branch por tarefa** (`fase3/maquina-estados`), **PR mesmo trabalhando solo** — a CI
  roda no PR e reler o próprio diff pega muito erro. Merge na `main` → deploy automático.
- **`main` sempre deployável.** Feature pela metade não quebra a `main` (esconda atrás de
  condição se preciso).
- **Commits pequenos**, mensagem dizendo o **porquê**.
- **User customizado ANTES da primeira migração** — se o banco já existe sem ele, é
  cirurgia. (`AUTH_USER_MODEL = "accounts.User"`)
- **Migração no deploy:** o Render roda `python manage.py migrate` no pré-deploy.
- Travou de verdade por 45 min? Escreva o problema em 5 linhas, consulte a doc oficial
  (Django/DRF são excelentes), registre a solução em `NOTES.md`.

---

## 9. Convenções rápidas

- Idioma do código: **português** nos identificadores de domínio (`criar_pedido`,
  `preco_vigente`, `transicionar_status`) — mantenha a consistência com o modelo.
- `codigo_publico` do pedido é **token aleatório** (`secrets.token_urlsafe(8)`), nunca o
  id do banco — o id na URL pública vaza pedidos de terceiros por enumeração.
- Numeração `BH-042`: sequencial por unidade/dia via `OrderSequence` +
  `select_for_update` dentro da transação. O "dia" é no `timezone` da unidade.
- Erros da API seguem o envelope `{"erro": {"codigo": "...", "mensagem": "..."}}` com
  códigos padronizados (`VALIDACAO`, `NAO_AUTENTICADO`, `SEM_PERMISSAO`,
  `NAO_ENCONTRADO`, `TRANSICAO_INVALIDA`, `CUPOM_INVALIDO`). Detalhes no design §5.
- Rate limiting (DRF throttling, por IP): checkout ~10/min, `coupons/validate` ~20/min,
  login ~5/min.

---

## 10. Decisões ainda abertas (não bloqueiam, mas afetam)

- **P5 — cardápio compartilhado × independente.** É a única decisão que bifurca o ERD.
  Padrão desenhado: **base compartilhada** (`ProductUnit`). Só mude se a cliente
  confirmar "cardápios totalmente diferentes". (`docs/ARQUITETURA.md` §P5)
- **P4 — um número de WhatsApp por unidade × número único.** Afeta só o roteamento em
  `messaging` (Fase 6). Um por unidade = roteamento trivial `phone_number_id → unit`.

Ao fechar cada uma, **atualize `docs/ARQUITETURA.md`** e remova o ⚠️.
