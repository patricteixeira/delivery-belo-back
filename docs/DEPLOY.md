# Deploy e Operação — belocafe-backend

Runbook de infraestrutura: quais serviços existem, como o backend sobe no Render, as
variáveis de ambiente, o worker/beat do Celery, monitoramento e o procedimento de
restore. Config de **segurança** de produção fica em `SEGURANCA.md`.

> **Status em 02/11/2026:** plano histórico de Render/Vercel, sem implantação por
> este roteiro. A homologação atual está na AWS de testes, com API, worker, beat,
> Next, PostgreSQL, Redis e Caddy; veja [HOMOLOGACAO.md](HOMOLOGACAO.md) e
> [infraestrutura atual](https://github.com/patricteixeira/delivery-belo-docs/blob/main/infra/README.md). Meta ativo, saudação real aceita,
> Pix falso. Conta definitiva e provedor real continuam pendentes. Custos e comandos
> abaixo são estimativas do plano original e exigem revisão antes de qualquer uso.

> Regra profissional: **os serviços recorrentes ficam em contas da CLIENTE** (e-mail e
> cartão dela), com você adicionado como colaborador. Você configura, mas não é dono —
> isso evita você pagar custos do negócio dela e ela ficar refém de contas suas.

---

## 1. Serviços e custos

| # | Serviço | Para quê | Conta | Custo estimado |
|---|---------|----------|-------|----------------|
| 1 | GitHub (org) | Código, CI/CD | Sua (org com ela como owner) | Grátis |
| 2 | Render | Web Django + Postgres + Redis + Worker | Cliente | **plano que NÃO hiberna** |
| 3 | Vercel | Frontend Next.js | Cliente | Grátis no início |
| 4 | Cloudflare | DNS, SSL, anti-DDoS, R2 (imagens) | Cliente | Grátis + R2 centavos/mês |
| 5 | Registro.br | Domínio `belocafe.com.br` | Cliente | ~R$ 40/ano |
| 6 | Sentry | Erros | Sua ou cliente | Grátis (dev) |
| 7 | UptimeRobot | Disponibilidade | Cliente | Grátis |
| 8 | Meta Business Manager | WhatsApp Cloud API | **Cliente (CNPJ)** | Grátis + custo/conversa |
| 9 | PagBank | Pix e cartão de crédito | **Cliente (CNPJ)** | Plano da conta |

**Estimativa do Render:** web (~US$7) + Postgres (~US$7) + Redis (~US$10 ou Upstash
grátis) + Worker Celery (~US$7) ≈ **US$ 20–35/mês**.

> ⚠️ **O plano free do Render hiberna após inatividade.** O cold start estoura o tempo de
> resposta dos webhooks da Meta e do gateway. Plano pago **não é otimização, é requisito
> funcional.** Não use free "só por enquanto".

---

## 2. Serviços no Render

Três (às vezes quatro) serviços a partir do mesmo repositório:

### 2.1 PostgreSQL 16 (gerenciado)
Crie o banco, copie a `DATABASE_URL` **interna**.

### 2.2 Web Service (Django)
- **Build:** `pip install -r requirements.txt` (+ `python manage.py collectstatic --noinput`)
- **Start:** `gunicorn config.wsgi --workers 2`
- **Pré-deploy:** `python manage.py migrate` — todo deploy migra sozinho.
- **Plano:** Starter (pago). **Não** free.
- **Health check:** aponte para `/api/saude/` (retorna `{"estado":"ok","banco_dados":true}` com um
  `SELECT 1` honesto).
- **Estáticos do admin:** `whitenoise` serve os estáticos em produção.

### 2.3 Background Worker (Celery)
- **Start:** `celery -A config worker -l info`
- Mesmo repositório, mesmas env vars.

### 2.4 Beat (tarefas periódicas)
- **Start:** `celery -A config beat -l info`
- Neste porte, pode rodar embutido no worker com `-B` (`celery -A config worker -B -l info`)
  para economizar um serviço. Se um problema de infra travar, simplifique assim em vez de
  heroísmo.

**Tasks periódicas essenciais** (via `django-celery-beat`):
- **Polling de segurança** (~60s): consulta o gateway sobre `Payment` `pendente` não
  expirados; confirma os que o webhook perdeu.
- **Expiração** (~60s): marca `Payment` vencidos como `expirado`; dispara a **chamada 3**
  (cancela pedido sem Pix vivo).
- **Anonimização** (mensal): ADR-007.
- **Purga** de `ProcessedMessage` > 30 dias.

**Config conservadora do Celery:** `task_acks_late=True`, `autoretry_for`,
`retry_backoff=True`, `max_retries=5`. Task que esgota retries cai em `DeadTask` para
reprocesso manual.

---

## 3. Variáveis de ambiente

Todas lidas via `django-environ`. Versione um `.env.example` **sem valores reais**;
`.env` no `.gitignore` desde o primeiro commit.

| Variável | Onde | Observação |
|----------|------|------------|
| `DJANGO_SETTINGS_MODULE` | web, worker | `config.settings.prod` |
| `SECRET_KEY` | web, worker | **exclusiva de produção**, nunca a de dev |
| `DATABASE_URL` | web, worker | da instância Postgres do Render |
| `REDIS_URL` / `CELERY_BROKER_URL` | web, worker | Render Redis ou Upstash |
| `ALLOWED_HOSTS` | web | `api.belocafe.com.br` |
| `CORS_ALLOWED_ORIGINS` | web | `https://app.belocafe.com.br` |
| `SENTRY_DSN` | web, worker | projeto do Sentry |
| Credenciais do PagBank | web, worker | Consulte [Pagamentos](PAGAMENTOS.md#integração-pagbank) |
| Token da Meta (System User, sem expiração) | worker | + `WHATSAPP_VERIFY_TOKEN` seu |
| Credenciais do R2 (S3-compatible) | web | endpoint + access/secret + bucket |

---

## 4. Cloudflare + domínio + R2

1. Cliente registra o domínio no **Registro.br**; delegue o DNS para a **Cloudflare**.
2. Registros: frontend → Vercel; `api.belocafe.com.br` → Render. SSL automático.
3. **R2 (imagens):** crie o bucket, gere token S3-compatible, habilite o domínio público
   (ou subdomínio via Cloudflare) com cache agressivo. Upload é **sempre via backend** (o
   Django valida tipo/tamanho e sobe ao R2).
4. Se o domínio demorar, siga com `.vercel.app`/`.onrender.com` — nada bloqueia o
   desenvolvimento (mas o cookie de sessão entre subdomínios exige os domínios finais —
   ver `SEGURANCA.md` §2).

---

## 5. Monitoramento

- **Sentry:** inicialize em `prod.py` com a DSN em env var. Teste uma vez com uma view
  `/api/boom` que levanta exceção; confirme o erro chegando; apague a view. **Zero erro
  não-resolvido** no go-live.
- **UptimeRobot:** monitora `/api/saude/` e o frontend, alertando seu e-mail **e** o da
  cliente.
- **Rotina semanal (1–2h):** Sentry (erros novos?), UptimeRobot (quedas?), `DeadTask`
  (reprocessar?), custo dos serviços, espaço do banco.

---

## 6. Backup e restore

- Backups automáticos do Postgres (Render) ativos.
- **Restore testado** antes do go-live e **mensalmente**: baixe um backup, suba num banco
  local, confira os dados. Backup não testado não é backup.
- Restore íntegro é **pré-condição** para rodar a anonimização (ADR-007).

---

## 7. Meta WhatsApp — burocracia com prazo (comece na semana 1)

A **verificação do negócio** no Meta Business Manager pode levar **semanas** e bloqueia
toda a Fase 6. **Inicie na primeira semana do projeto**, em paralelo com tudo.

1. Peça à cliente: CNPJ, razão social, endereço fiscal, site, e-mail corporativo,
   documento comprobatório.
2. Acesse/crie o **Business Manager** com o e-mail dela → Central de Segurança →
   **Iniciar verificação**.
3. Crie um app **Business** em developers.facebook.com, adicione o produto **WhatsApp** —
   isso dá um número de teste para você desenvolver todo o bot **antes** da verificação
   sair.
4. **Token permanente:** em produção, gere um **System User token sem expiração** (escopos
   `whatsapp_business_messaging` e `whatsapp_business_management`). O token do painel de
   teste expira em 24h — o bot morre silenciosamente amanhã se você usar esse.
5. **Templates:** submeta cedo (aprovação leva horas a dias). Categoria "utility"; textos
   simples aprovam mais rápido.

---

## 8. Webhooks em desenvolvimento local

Rode `ngrok http 8000` (ou Cloudflare Tunnel) e cadastre a URL do túnel no painel do
gateway (sandbox) e no app da Meta. Sem isso, você não recebe webhook na máquina local
nas Fases 5 e 6.

---

## 9. CI (GitHub Actions)

`.github/workflows/ci.yml`: em todo push/PR → instala dependências, roda `ruff` e
`pytest` com um **Postgres de serviço**. **Não faça merge com CI vermelha.** Deploy é
automático no merge para `main` (que deve estar sempre deployável).
