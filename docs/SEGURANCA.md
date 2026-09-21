# Segurança — belocafe-backend

Este documento reúne, num só lugar, tudo que protege o sistema e os dados dos clientes.
Boa parte já está embutida nas regras de `../CLAUDE.md`; aqui está o **porquê** e o
**como configurar** cada item, mais o checklist de go-live.

> Princípio central: **o backend é a única autoridade.** Preço, disponibilidade, validade,
> estado e valor de frete são decididos aqui e em nenhum outro lugar. Tudo que vem do
> frontend é entrada não confiável até o servidor validar.

> Itens de produção e integrações externas neste documento são requisitos futuros. A
> etapa atual usa o ambiente local e integra pagamentos somente com adaptador falso.
> A inicialização em produção é bloqueada; controles e limites em `PAGAMENTOS.md`.

Os achados S01 (credencial pública do PostgreSQL) e S02 (segredo público do webhook)
receberam correções no ambiente local em 6 de setembro de 2026. O procedimento de
instalação, rotação do volume existente e as evidências estão em
[`SEGREDOS-LOCAIS.md`](SEGREDOS-LOCAIS.md). O relatório da auditoria anterior permanece
como registro do código e ambiente avaliados naquela data.

Em 21/09/2026, a revisão das 30 rotas próprias da API corrigiu o contorno de limites
por `X-Forwarded-For`, limitou o volume do checkout e atualizou Django e pip.
Escopo, evidências, limitações e pendências de produção estão na
[`auditoria de setembro`](AUDITORIA-SEGURANCA-2026-09-21.md), que prevalece sobre
exemplos de integrações futuras deste documento. O CI agora executa `pip-audit`
sobre as dependências instaladas, incluindo transitivas e ferramentas.

---

## 1. Modelo de ameaças (o que pode dar errado)

| Ameaça | Onde | Defesa |
|--------|------|--------|
| Cliente adultera preço/total no checkout | `POST /orders` | Servidor **recalcula** subtotal, desconto e frete; valor do cliente é só conferência |
| Vazamento de dados entre unidades | qualquer query | Manager com escopo (ADR-001); `sem_escopo()` só em relatório/admin |
| Enumeração de pedidos de terceiros | acompanhamento público | `codigo_publico` é token aleatório, nunca o id; 404 genérico |
| Webhook forjado (falso "pago") | `/webhooks/payment` | Verificação de assinatura + reconsulta ao gateway |
| Webhook processado duas vezes | `/webhooks/*` | Idempotência (`select_for_update`, no-op se estado já mudou; dedup por `message_id`) |
| Força bruta de cupons | `coupons/validate` | Rate limiting (~20/min por IP) |
| Força bruta de login | `/api/autenticacao/entrar/` | Rate limiting (5/min por IP) + hash de senha |
| Upload malicioso/gigante | upload de foto | Validação de tipo e tamanho no backend antes do R2 |
| Segredo vazado | git/logs | Tudo em env var; rotação imediata se vazar; nada logado |
| Retenção indevida de dado pessoal | LGPD | Coleta mínima + anonimização (ADR-007) |

---

## 2. Autenticação e sessão (ADR-005)

Painel usa **sessão + cookies do próprio Django** — menos formas de errar do que JWT
manual. Frontend e backend vivem sob o **mesmo domínio raiz**
(`app.belocafe.com.br` na Vercel, `api.belocafe.com.br` no Render) para o cookie funcionar.

Configuração já implementada:

```python
SESSION_COOKIE_SECURE = True      # só trafega via HTTPS
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_HTTPONLY = True    # JS não lê o cookie de sessão
CSRF_COOKIE_HTTPONLY = False      # frontend lê e envia em X-CSRFToken
```

O desenvolvimento local autoriza explicitamente `localhost:3000` e
`127.0.0.1:3000` em CORS e CSRF, com credenciais habilitadas e sem curingas. Testes
provam o preflight, a mutação protegida e a ausência de cabeçalho para uma origem não
permitida. Domínios finais continuam abertos e produção não recebe fallback local: as
allowlists reais serão definidas com a infraestrutura externa.

No frontend, todo fetch autenticado usa `credentials: "include"` e envia o header
`X-CSRFToken` (lido do cookie `csrftoken`). Reserve meio dia para acertar isso na primeira
vez — é chato, e é normal ser chato.

- **Senhas:** hash padrão do Django. Confira que ninguém "inventou moda". Senha provisória
  é trocada no primeiro login.
- **`GET /api/autenticacao/sessao/`** devolve usuário + unidades + papel; o frontend monta o painel a
  partir disso, mas **a autorização é sempre reverificada no backend** a cada rota.

---

## 3. Autorização por unidade

- A permission class `AcessoUnidadeAdministrativa` valida o vínculo
  `VinculoUsuarioUnidade` nas rotas administrativas de uma unidade. O comparativo
  financeiro global verifica no serviço os vínculos `admin_geral` de cada unidade.
  Sem vínculo →
  `403 SEM_PERMISSAO`.
- `admin_geral` pode operar todas as unidades em que possui vínculo ativo;
  `gerente_unidade` e `atendente` também ficam restritos aos próprios vínculos.
- Fila de pedidos aceita os três papéis. Configuração de entrega e gestão do cardápio
  exigem `admin_geral` ou `gerente_unidade`.
- **Nunca filtre unidade "na mão" numa view.** É exatamente o bug silencioso que o
  manager com escopo (ADR-001) existe para impedir. Toda query operacional passa por
  `.por_unidade(unit)`.
- Teste automatizado obrigatório: **gerente de BH não vê pedido de SP** (com dois
  usuários).
- A fila retorna dados pessoais e financeiros do pedido com `Cache-Control: no-store`.
  Itens e adicionais vêm de snapshots, sem reler relações atuais do cardápio.
- Todas as rotas administrativas usam `no-store`; mutações exigem CSRF. Relações de
  cardápio são reconsultadas na unidade da URL, e ids de outra unidade recebem o mesmo
  `404 NAO_ENCONTRADO` de um id inexistente.

---

## 4. Integridade do dinheiro

- **Servidor recalcula tudo no checkout.** `criar_pedido` revalida cada item contra o
  catálogo no momento do pedido (existe? disponível nesta unidade? adicionais pertencem ao
  produto? seleções respeitam min/max?) e **recalcula** preços via `preco_vigente` +
  `preco_delta`. O total do frontend nunca é gravado.
- **`Decimal` sempre** (`DecimalField(max_digits=8, decimal_places=2)`). Float para
  dinheiro é bug.
- **Snapshot (ADR-002):** o pedido guarda cópia de nome/preço/frete/cupom. Mudar o
  catálogo não reescreve o histórico. Teste: muda o preço no catálogo, o pedido antigo
  permanece.
- **Confirmação de pagamento só por fonte confiável:** webhook **assinado** ou consulta
  servidor→gateway. **Jamais** confirme por sinal do frontend ("meu polling viu
  aprovado"). O valor do `Payment` é conferido contra o total do pedido em
  `confirmar_pagamento` (§4 do design).

---

## 5. Segurança de webhooks

Padrão único (payment e whatsapp):

1. **Verifica a assinatura/token** antes de qualquer coisa.
   - Gateway (Mercado Pago): valida o header `x-signature` conforme a doc. Assinatura
     inválida → `403`, nada enfileirado.
   - Meta: o `GET` de verificação ecoa `hub.challenge` **apenas** se `hub.verify_token`
     bater com o seu segredo.
2. **Responde `200` imediatamente** e enfileira. A view não toca no banco de domínio (se
   demorar, a Meta/gateway reenvia e você processa duas vezes).
3. **Task idempotente:** carrega com `select_for_update`; se o estado já mudou → no-op.
   Meta usa dedup por `message_id` (`ProcessedMessage`, unicidade no banco).
4. **Reconsulta o fornecedor** para confirmar o estado real — nunca confie só no corpo do
   POST.

Teste obrigatório: **assinatura inválida → 403, nada enfileirado**; **evento duplicado →
um só efeito**.

---

## 6. Rate limiting

Throttling do DRF, por IP (controle de uso; não substitui proteção contra ataques
na infraestrutura):

| Rota | Limite | Por quê |
|------|--------|---------|
| `POST /api/pedidos/` e `POST /api/pedidos/{codigo}/pagamentos/` | 10/min, compartilhado | limita criação de pedidos e regeneração de Pix |
| `POST /api/autenticacao/entrar/` | 5/min | limita tentativas de autenticação |

`NUM_PROXIES=0` é o padrão: somente `REMOTE_ADDR` identifica o cliente, ignorando
`X-Forwarded-For` arbitrário. Atrás de proxy, configure a quantidade exata de proxies
confiáveis e garanta que a borda normalize/acrescente o IP real e que não haja acesso
direto ao servidor. Nunca altere esse número por tentativa. Os testes também cobrem
um proxy que acrescenta o IP real após um prefixo forjado.

O cache atual é local ao processo e a contagem do DRF não é atômica. Antes de publicar
com múltiplos workers, validar cache compartilhado e limites na borda, inclusive para
`/admin/login/`. Nenhuma proteção externa ou resistência a ataque distribuído foi
validada nesta etapa. Referência: [throttling do DRF](https://www.django-rest-framework.org/api-guide/throttling/).

---

## 7. Acompanhamento público sem vazar dados

- `codigo_publico` é um **token aleatório** (`secrets.token_urlsafe(18)`), **nunca** o id
  sequencial. O id na URL permitiria enumerar pedidos de terceiros.
- `404 NAO_ENCONTRADO` é genérico — **nunca revele** se um código "quase existe".
- A página pública devolve só o necessário (status, itens snapshot, total, tempo
  estimado). Sem dados internos, sem PII além do que o próprio cliente informou.

---

## 8. Validação de entrada

- **Upload de foto:** o frontend manda para o Django, que **valida tipo e tamanho**
  (jpg/png/webp, ≤ 5MB) **antes** de subir ao R2. Um upload de 40MB sem limite derruba o
  request.
- **Checkout:** validação semântica no service (item disponível, min/max, cupom válido) —
  erros voltam como `400 VALIDACAO` com mensagem acionável ("Produto X ficou
  indisponível") para o cliente ajustar o carrinho.
- O contrato de entrada aceita até 200 linhas de itens, 100 IDs de adicionais por
  linha e 2.000 caracteres em cada observação. Excesso retorna `400 VALIDACAO` antes
  de consultar o catálogo. A quantidade de unidades de um produto conserva o limite
  anterior; estes são limites técnicos do payload, não alterações de preços ou receitas.
- Confie no ORM para evitar SQL injection; nunca monte SQL cru com input do usuário.

---

## 9. LGPD — dados pessoais (ADR-007)

- **Coleta mínima** no checkout: nome, telefone, endereço — **nada além**. Não existe
  cadastro de cliente; o dado vive no pedido e no `Contact`.
- **Anonimização:** job mensal substitui `cliente_nome`/`cliente_telefone`/`endereco` por
  marcador irreversível em pedidos > 12 meses, **preservando** os snapshots financeiros
  (itens, valores, unidade, datas). Relatórios históricos continuam corretos.
- **Solicitação de titular:** busca por telefone no admin →
  - *exportar* (consulta) — atende direito de acesso;
  - *anonimizar imediatamente* (exclusão) — mantém o registro financeiro.
- **Anonimização é destrutiva por design:** o job só roda com **backup íntegro
  verificado**; a exclusão manual exige confirmação explícita no admin.
- **Política de privacidade PUBLICADA no site** (redação é do jurídico da cliente) — sem
  ela, **não faça go-live de captura de dados**. Cobre com antecedência.
- Entregue à cliente um **material orientativo de LGPD** documentando o procedimento de
  exclusão de dados de um titular.

---

## 10. Configuração de produção (settings)

```python
DEBUG = False
SECRET_KEY = env("SECRET_KEY")          # exclusiva de produção, NUNCA a de dev
ALLOWED_HOSTS = ["api.belocafe.com.br"] # restrito

SECURE_SSL_REDIRECT = True              # força HTTPS
SECURE_HSTS_SECONDS = 31536000          # HSTS
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")  # atrás do proxy do Render
```

- **Tudo que é segredo/ambiente vem de env var** via `django-environ`: `SECRET_KEY`,
  `DATABASE_URL`, `REDIS_URL`, credenciais do gateway, token da Meta, credenciais do R2.
- **`.env` no `.gitignore` desde o primeiro commit.** Versione um `.env.example` **sem
  valores reais**.
- **Se um segredo vazar no git:** considere-o comprometido e gere outro imediatamente.
  Remover do histórico não basta — quem clonou já tem.

---

## 11. Backups e restauração

- **Backups automáticos do Postgres ativos** (o Render faz).
- **Backup não testado não é backup.** Faça **um restore de verdade** antes do go-live
  (baixe um backup, suba num banco local, confira os dados) e **repita mensalmente**.
- Antes de qualquer operação destrutiva (anonimização, migração pesada), confirme que há
  backup íntegro e recente.

---

## 12. Dependências e monitoramento

- **Dependabot** (GitHub) ligado desde a Fase 0 — patches de segurança chegam como PR.
- **Atualização mensal** de dependências com patch de segurança.
- **Sentry** capturando erros nos dois lados; **zero erro não-resolvido** no dia do
  go-live.
- **UptimeRobot** monitorando `/api/saude/` e o frontend, alertando seu e-mail **e** o da
  cliente.

---

## 13. Checklist de segurança para go-live

**Configuração**
- [ ] `DEBUG=False`; `SECRET_KEY` de produção exclusiva; `ALLOWED_HOSTS` restrito
- [ ] HTTPS forçado (`SECURE_SSL_REDIRECT`, HSTS); cookies `Secure` + `HttpOnly` + `SameSite=Lax`
- [ ] Todas as credenciais em env var; **nenhum segredo no git** (confira o histórico!)
- [ ] Tokens de **PRODUÇÃO**: gateway (não sandbox) e Meta (System User, sem expiração)
- [ ] Webhooks apontando para os domínios finais; assinatura verificada dos dois lados
- [ ] CORS/CSRF restritos ao domínio da Vercel; `CORS_ALLOW_CREDENTIALS=True`
- [ ] Rate limiting ativo em checkout, `coupons/validate` e login

**Dados e LGPD**
- [ ] Backups ativos + **um restore testado**
- [ ] Senhas com hash (padrão do Django)
- [ ] Coleta mínima no checkout (nome, telefone, endereço — nada além)
- [ ] Job de anonimização (ADR-007) e ação de exportar/anonimizar por telefone no admin
- [ ] Material de LGPD entregue; **política de privacidade publicada no site**

**Prova de fogo (rode em produção com dados controlados)**
- [ ] Rota admin sem login → 403
- [ ] Gerente de BH tentando URL de pedido de SP → 404/403
- [ ] Payload de checkout com preço adulterado → servidor grava o valor certo
- [ ] Webhook com assinatura inválida → 403, nada processado
- [ ] Webhook duplicado (reenviado na mão) → um só efeito
