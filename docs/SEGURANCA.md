# Segurança — belocafe-backend

Este documento reúne, num só lugar, tudo que protege o sistema e os dados dos clientes.
Boa parte já está embutida nas regras de `../CLAUDE.md`; aqui está o **porquê** e o
**como configurar** cada item, mais o checklist de go-live.

> Princípio central: **o backend é a única autoridade.** Preço, disponibilidade, validade,
> estado e valor de frete são decididos aqui e em nenhum outro lugar. Tudo que vem do
> frontend é entrada não confiável até o servidor validar.

> Estado revisado em 02/11/2026: homologação AWS de testes com Pix falso e WhatsApp
> Meta ativo; uma saudação real foi aceita. Requisitos de produção e exemplos de
> Render/R2/Sentry abaixo não comprovam implantação desses serviços. A inicialização
> comercial é bloqueada; controles em [PAGAMENTOS.md](PAGAMENTOS.md),
> [HOMOLOGACAO.md](HOMOLOGACAO.md) e [MENSAGENS.md](MENSAGENS.md).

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
| Retenção indevida de dado pessoal | dados pessoais | Coleta mínima e procedimento manual publicado; anonimização automática pendente |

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
  financeiro global verifica no serviço os vínculos ativos de gestão de cada unidade.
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
- **Endereço de entrega.** CEP com oito dígitos, com ou sem hífen. Logradouro
  (200), número (30), bairro (100) e cidade (100) são obrigatórios. Complemento
  (200) é opcional. O serviço rejeita campos extras, tipos diferentes de texto
  e caracteres não imprimíveis antes de gravar o pedido ou a cobrança.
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

1. Validar assinatura antes de enfileirar. Meta usa `X-Hub-Signature-256` sobre o
   corpo bruto com o App Secret; inválida recebe **401**. Seu GET de cadastro exige
   modo/token e ecoa o desafio; esse GET não processa mensagens.
2. Enfileirar antes de responder **200**. Falha de fila recebe **503** para permitir
   nova tentativa. A view não altera o domínio.
3. Deduplicar no worker; WhatsApp usa `MensagemRecebida.identificador` e chaves
   locais de envio. Timeout após aceitação externa pode deixar resultado incerto.
4. O worker de pagamentos consulta o PagBank antes de confirmar a compra.
   Valide a assinatura do webhook sobre o corpo bruto antes de enfileirar.
   [Configuração e homologação](PAGAMENTOS.md#integração-pagbank).

No Caddy, o logger do webhook registra método, status e duração, sem IP, query,
cabeçalhos ou corpo. Correlacionar proxy, fila, worker e banco sem expor credenciais
ou mensagens privadas. Testes de assinatura inválida e evento duplicado são
separados da prova de recebimento/entrega no aparelho.

---

## 6. Rate limiting

Throttling do DRF, por IP (controle de uso; não substitui proteção contra ataques
na infraestrutura):

| Rota | Limite | Por quê |
|------|--------|---------|
| `POST /api/pedidos/` e `POST /api/pedidos/{codigo}/pagamentos/` | 10/min, compartilhado | limita criação de pedidos e regeneração de Pix |
| `POST /api/autenticacao/entrar/` | 5/min | limita tentativas de autenticação |
| `POST /admin/login/` | 5 por IP em janela fixa de 60 s | retorna 429 e `Retry-After` ao atingir o limite |

`NUM_PROXIES=0` é o padrão: somente `REMOTE_ADDR` identifica o cliente, ignorando
`X-Forwarded-For` arbitrário. Atrás de proxy, configure a quantidade exata de proxies
confiáveis e garanta que a borda normalize/acrescente o IP real e que não haja acesso
direto ao servidor. Nunca altere esse número por tentativa. Os testes também cobrem
um proxy que acrescenta o IP real após um prefixo forjado.

O Django Admin exige superusuário ativo, inclusive para quem já entrou pelo painel.
Na homologação, o Caddy também restringe `/admin/` pelo IP da conexão e o
contador de login usa o Redis compartilhado. O throttling do DRF continua
com contagem não atômica. Use cache compartilhado para rodar com vários workers.
[Throttling do DRF](https://www.django-rest-framework.org/api-guide/throttling/)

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

O checkout usa nome, telefone e endereço quando necessário à entrega. Dados ficam
nos snapshots do pedido; acesso recorrente usa cookie opaco e WhatsApp usa
`Contato`, textos e identificadores necessários ao atendimento. Não existe conta
de cliente com senha. Não gravar dados pessoais em localStorage/sessionStorage.

**Não implementado:** job mensal de anonimização após 12 meses e ações de exportar/
anonimizar por telefone no admin. Esses itens eram propostas do desenho original;
não descrevê-los como automação disponível nem executar exclusão ad hoc no banco.

A política e as instruções de exclusão foram aprovadas pelo responsável e publicadas
em 31/10/2026. O procedimento atual é manual, por `patricteixeiraa@gmail.com`, para
DOCERIA BELO HORIZONTE CAFETERIA LTDA, conforme o texto aprovado. Ver
[publicação e limites](https://github.com/patricteixeira/delivery-belo-docs/blob/main/docs/PUBLICACAO-DOCUMENTOS-META-2026-10-31.md).
Antes da operação comercial, os prazos e procedimentos ainda precisam de revisão
com a responsável. Esta documentação não equivale a uma avaliação jurídica.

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

- Na homologação AWS, backup de PostgreSQL, fotos e configuração usa os scripts
  operacionais e S3 privado. Conferir a execução e a restauração no
  [runbook da infraestrutura](https://github.com/patricteixeira/delivery-belo-docs/blob/main/infra/README.md); não presumir backups do Render.
- **Backup não testado não é backup.** Faça **um restore de verdade** antes do go-live
  (baixe um backup, suba num banco local, confira os dados) e **repita mensalmente**.
- Antes de qualquer operação destrutiva (anonimização, migração pesada), confirme que há
  backup íntegro e recente.

---

## 12. Dependências e monitoramento

- **Dependabot** (GitHub) ligado desde a Fase 0 — patches de segurança chegam como PR.
- **Atualização mensal** de dependências com patch de segurança.
- **Monitoramento comercial pendente:** Sentry e UptimeRobot são propostas, não
  serviços certificados por esta documentação. Na homologação, consultar saúde,
  serviços e logs mínimos via SSM, sem expor dados de mensagens.

---

## 13. Checklist de segurança para go-live

**Configuração**
- [ ] `DEBUG=False`; `SECRET_KEY` de produção exclusiva; `ALLOWED_HOSTS` restrito
- [ ] HTTPS forçado (`SECURE_SSL_REDIRECT`, HSTS); cookies `Secure` + `HttpOnly` + `SameSite=Lax`
- [ ] Todas as credenciais em env var; **nenhum segredo no git** (confira o histórico!)
- [ ] Tokens de **PRODUÇÃO**: gateway (não sandbox) e Meta (System User, sem expiração)
- [ ] Webhooks apontando para os domínios finais; assinatura verificada dos dois lados
- [ ] CORS/CSRF restritos às origens aprovadas da implantação; credenciais controladas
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
- [ ] Webhook WhatsApp com assinatura inválida → 401, nada enfileirado
- [ ] Webhook duplicado (reenviado na mão) → um só efeito
