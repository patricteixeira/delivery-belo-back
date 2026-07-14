# belocafe-backend

> **Decisões vigentes:** consulte [`docs/DECISOES.md`](docs/DECISOES.md) antes dos
> documentos de desenho recebidos. Cardápios são independentes por unidade e a
> integração de pagamento está adiada.

API do **Belô Café** — plataforma de pedidos da cafeteria (unidades BH e SP). Backend
Django + DRF que serve o cardápio, processa checkout, integra Pix (Mercado Pago) e
WhatsApp (Meta), e alimenta o painel operacional.

É a **única fonte de verdade** de preço, disponibilidade, validade e estado. O frontend
([`belocafe-frontend`](../belocafe-frontend)) só exibe e coleta.

---

## Stack

- **Python 3.12+** · **Django** + **Django REST Framework**
- **Celery** + **Redis** (tasks, webhooks, periódicas)
- **PostgreSQL 16**
- Deploy: **Render** (plano pago) · imagens no **Cloudflare R2**

---

## Início rápido (local)

Pré-requisitos: Python 3.12+, Docker + Docker Compose.

```bash
# 1. Postgres 16 + Redis 7 iguais aos de produção
docker compose up -d

# 2. Ambiente Python
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 3. Configuração
cp .env.example .env        # preencha os valores locais

# 4. Banco + usuário + dados de demonstração
python manage.py migrate
python manage.py createsuperuser
python manage.py seed_demo   # 2 unidades, categorias, produtos com adicionais

# 5. Servidor
python manage.py runserver
```

Confira: `GET http://localhost:8000/api/health` → `{"status": "ok", "db": true}`.

Para receber webhooks localmente (Fases 5 e 6): `ngrok http 8000`.

### Qualidade

```bash
ruff check .        # lint + format
pytest              # testes (transições, services, escopo, snapshot)
```

`pre-commit` roda o `ruff` a cada commit. A CI roda `ruff` + `pytest` em todo push/PR —
**não faça merge com CI vermelha.**

---

## Estrutura

```
config/        settings (base/dev/prod), urls, celery.py, wsgi/asgi
tenancy/       Unit, TimeStampedModel, manager com escopo (ADR-001)
accounts/      User customizado, UserUnit, papéis, auth do painel
catalog/       Category, Product, ProductUnit, AddOnGroup, AddOn
orders/        Order, OrderItem/AddOn (snapshot), OrderEvent, OrderSequence
payments/      Payment, gateway.py (adaptador), webhook, conciliação
messaging/     Contact, ProcessedMessage, client.py (Meta), webhook
promotions/    Coupon, aplicar()
reports/       agregações sobre snapshots (sem modelos próprios)
```

Cada app de domínio: `models.py`, `services.py` (**toda** a regra de negócio — ADR-004),
`serializers.py`, `views.py` (finos), `tasks.py`, `tests/`.

---

## Documentação

| Documento | Para quê |
|-----------|----------|
| [`AGENTS.md`](AGENTS.md) | Regras de trabalho e TDD obrigatório |
| [`docs/DECISOES.md`](docs/DECISOES.md) | Decisões vigentes que prevalecem sobre hipóteses anteriores |
| [`CLAUDE.md`](CLAUDE.md) | **Comece aqui.** Regras que se autoexecutam, padrões, fronteiras de escopo |
| [`docs/ARQUITETURA.md`](docs/ARQUITETURA.md) | ERD, máquinas de estado, conciliação, ADRs, webhooks |
| [`docs/SEGURANCA.md`](docs/SEGURANCA.md) | Auth, segredos, webhooks, LGPD, checklist de go-live |
| [`docs/DEPLOY.md`](docs/DEPLOY.md) | Render, env vars, worker/beat, monitoramento, restore |

Os documentos de origem do projeto (Proposta, Plano de Construção, System Design, Plano de
Ação) ficam em `docs/` como referência do "porquê" de cada decisão.

---

## Princípios inegociáveis (resumo)

1. Regra de negócio só em `services.py` (ADR-004).
2. Todo dado operacional passa pelo manager com escopo de unidade (ADR-001).
3. Pedido é imutável: snapshot de nome/preço/frete/cupom (ADR-002).
4. `Payment` nunca transiciona `Order` direto — só o contrato de 3 chamadas (ADR-003).
5. Serviço externo só via adaptador; escrita via task Celery com retry.
6. Webhook: `200` imediato + fila + idempotência.
7. Dinheiro é `Decimal`; o servidor recalcula tudo. Frontend nunca decide valor.
8. Segredo só em env var.

Detalhes e o "porquê" em [`CLAUDE.md`](CLAUDE.md) e [`docs/ARQUITETURA.md`](docs/ARQUITETURA.md).
