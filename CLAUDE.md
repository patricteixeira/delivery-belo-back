# CLAUDE.md — belocafe-backend

> Este arquivo é lido no início de toda sessão (sua ou assistida por IA). Ele é a
> **constituição** do backend: regras que não se negociam, o mapa dos módulos e os
> padrões de código. Se algo aqui conflitar com uma ideia "mais esperta", a regra
> vence — ela existe porque reverter o erro correspondente é caro ou impossível.
>
> Precedência: instrução do responsável → `../docs/DECISOES.md` (workspace) →
> `docs/DECISOES.md` → este arquivo.
>
> Referência profunda: `docs/ARQUITETURA-ATUAL.md` (o que existe),
> `docs/ARQUITETURA.md` (desenho original e ADRs), `docs/SEGURANCA.md`,
> `docs/PAGAMENTOS.md`, `docs/PRODUCAO-AUTOMATICA.md`, `docs/HOMOLOGACAO.md`.
> `docs/DEPLOY.md` descreve o plano original no Render, que não é o ambiente atual.

---

## 1. O que é este projeto

Plataforma de pedidos do **Belô Café** — cafeteria com **duas unidades** (BH/Savassi
e SP/Jardins). O cliente navega o cardápio no celular, monta o carrinho, paga
exclusivamente online por Pix e acompanha o pedido por uma página pública. A equipe
opera um **painel** (fila e cozinha, cardápio, disponibilidade, financeiro, histórico,
auditoria).

**Estado atual (out/2026):**

- A implantação se concentra em **BH** (D-028). SP mantém dados e isolamento, mas
  funcionalidades novas (checkout, fotos, acompanhamento, cliente recorrente) são só
  de `bh`.
- O checkout Pix existe com `GatewayPixFalso`. **Não há provedor real**; produção não
  inicia sem ele. A homologação de BH (`config.settings.homologacao`,
  `AMBIENTE_HOMOLOGACAO = True`) permite confirmação simulada pela conciliação
  normal, sem cobrança (D-031).
- Fluxo da cozinha: pagamento aprovado → aceite automático → comanda impressa → preparo
  (D-034). Ver §5.3.
- WhatsApp **não existe** ainda: não há bot nem envio automático; o link pessoal do
  cliente é enviado manualmente pela equipe (D-032).

- **Volume oficial:** ≤ 130 pedidos/dia somando as duas unidades. Carga **não** dirige
  arquitetura neste porte — quando sentir tentação de complexidade "para escalar",
  releia este número.
- **Papel deste backend:** Django + DRF servindo uma API para o frontend Next.js.
  É a **única fonte de verdade** de preço, disponibilidade, validade e estado.

**Stack:** Python 3.13 · Django 5.2 LTS + Django REST Framework · Celery + Redis 7 ·
PostgreSQL 16.

**Ambientes:** desenvolvimento local em Docker Compose; **homologação de BH na AWS**
(EC2 em `sa-east-1`, Compose com Gunicorn, Celery, beat e Caddy), definida em
`../infra/`. A infraestrutura de **produção ainda não foi decidida**. Não presuma
Render, Vercel nem domínios finais.

---

## 2. As 8 regras de ouro (inegociáveis)

Cada regra materializa um risco caro de reverter. O número do ADR aponta para o
"porquê" em `docs/ARQUITETURA.md`.

1. **Regra de negócio SÓ em `servicos.py`.** Views e serializers apenas traduzem HTTP.
   Nenhum `if` de decisão de negócio em view. (ADR-004)

2. **Todo dado operacional passa pelo manager com escopo de unidade.**
   `Model.objects.all()` sem unidade é bug. O caminho sem escopo tem nome gritante
   (`sem_escopo()`) é reservado a relatório comparativo, admin e às fronteiras
   explicitamente documentadas da Fase 5: varredura global e resolução de unidade
   por token/identificador do gateway. Após resolver a unidade, o serviço volta ao
   escopo dela. (ADR-001, `docs/PAGAMENTOS.md`)

3. **`ItemPedido` e `AdicionalItemPedido` SEMPRE copiam nome e preço (snapshot).** Nunca leia
   preço do catálogo para exibir/faturar um pedido. Vale também para `taxa_entrega` e
   `cupom_codigo_snapshot` no `Pedido`. (ADR-002)

4. **Pagamento não transiciona `Pedido` diretamente.** A Fase 5 usa contrato explícito
   entre os módulos para confirmar e cancelar por expiração. O adaptador atual é falso,
   exclusivo de desenvolvimento, teste e homologação de BH (confirmação simulada pela
   mesma conciliação, D-031); produção não inicia sem provedor real.
   Não há pagamento offline. (ADR-003, `docs/PAGAMENTOS.md`)

5. **Chamada a serviço externo (gateway Pix e, no futuro, Meta e armazenamento) só via
   adaptador** (`pagamentos/gateway.py` hoje). Se for escrita e puder demorar/falhar,
   é **task Celery com retry**. Meta ou gateway lentos viram atraso, nunca perda nem pedido travado.
   A criação síncrona do checkout falso é a exceção local da spec da Fase 5: pedido e
   cobrança são gravados juntos. A integração real exige idempotência e compensação de
   efeitos externos antes de substituir esse caminho (`docs/PAGAMENTOS.md`).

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
  `Produto.preco` após a revalidação em `cardapio.servicos.obter_produto_publico`;
  frete, da configuração da unidade; desconto, futuramente, de
  `promocoes.servicos.aplicar` — sempre recalculado na hora H.
- **Invariante do pedido:** `total = subtotal − desconto + taxa_entrega`. Escreva um
  teste que a verifique.

---

## 4. Mapa dos módulos e suas fronteiras

```
config/        settings por ambiente (desenvolvimento, teste, homologacao, producao),
               URLs, envelope de erro, Celery
unidades/      Unidade, vínculos, expediente/endereço e manager com escopo (ADR-001);
               dados versionados em unidades/dados/ + `manage.py semear_unidades`
contas/        Usuario, sessão, CSRF e autenticação da equipe
cardapio/      Categoria, Produto, GrupoAdicional, Adicional, fotos e disponibilidade;
               dados versionados em cardapio/dados/ + `manage.py semear_cardapio`
pedidos/       Domínio transacional, fila, cozinha (aceite/comanda/impressão),
               ajustes de pedido pago e rotas públicas (checkout, acompanhamento)
pagamentos/    Pix, conciliação, webhook, estorno e devolução; só gateway falso
clientes/      cliente recorrente de BH: AcessoCliente (cookie opaco e link de uso único)
auditoria/     EventoAuditoria imutável, gravado por middleware nas rotas administrativas
financeiro/    agregações sobre pagamentos/snapshots, sem modelos próprios
execucao/      registro de falhas definitivas das tarefas Celery (TarefaMorta)
```

`mensagens/` (WhatsApp/Meta), `promocoes/` (cupons) e `relatorios/` aparecem no
desenho original, mas **ainda não existem**. Não os crie sem decisão registrada.

**Regra de ouro das dependências entre módulos:** `pedidos` chamará task do futuro
`mensagens` **explicitamente** (ex.: enfileirar comprovante dentro de `transaction.on_commit()`).
**Nunca o contrário. Nunca via signals.** `pagamentos` só pode transicionar `pedidos`
por um contrato explícito e rastreável com Ctrl+clique.

**Padrão interno de cada app de domínio** (sempre o mesmo):

```
<app>/
├── models.py         # só estrutura de dados; nada de regra
├── servicos.py       # TODA a regra de negócio vive aqui (ADR-004)
├── serializadores.py # tradução de/para JSON; finos
├── visoes.py         # tradução HTTP; finos, sem decisão de negócio
└── tarefas.py        # Celery; descoberta explícita por related_name
```

Quando um app cresce, a regra se divide em `servicos_<assunto>.py` (ex.:
`pedidos/servicos_impressao.py`, `servicos_ajustes.py`) e as rotas públicas em
`visoes_publicas.py`/`urls_publicas.py`. **Os testes ficam em `tests/` na raiz do
repositório** (`tests/test_<assunto>.py`), não dentro dos apps.

---

## 5. Padrões de código (copie estes, não reinvente)

### 5.1 Manager com escopo (ADR-001)
Consultar dado operacional sem dizer a unidade deve ser **impossível**, não "lembrável".
O caminho padrão exige unidade; a válvula de escape (`sem_escopo`) é gritante e aparece
em code review.

```python
class GerenciadorComEscopoDeUnidade(models.Manager):
    def get_queryset(self):
        raise NotImplementedError(
            "Use .por_unidade(unidade) — consulta sem unidade é proibida (ADR-001)"
        )
    def por_unidade(self, unidade):
        return ConsultaComEscopoDeUnidade(self.model).filter(unidade=unidade)
    def sem_escopo(self):
        return ConsultaComEscopoDeUnidade(self.model)  # relatório / admin
```

### 5.2 Snapshot (ADR-002)
No momento do checkout, `criar_pedido` **copia** nome e preço para os campos `_snapshot`.
`ItemPedido.produto` é FK **só para rastreio** — nunca para ler preço depois.

### 5.3 Máquina de estados (pedidos)
Transições declaradas como dado em `pedidos/servicos.py`; toda transição carrega com
`select_for_update` (dois cliques simultâneos no painel não geram transição dupla) e
grava um `EventoPedido`.

```python
TRANSICOES_OPERACIONAIS = {
    ("confirmado", "em_preparo"),
    ("em_preparo", "pronto"),   # só gestão (admin_geral/gerente_unidade) — D-035
    ("pronto", "concluido"),
}
# criado -> confirmado pertence somente à conciliação do pagamento (pagamentos/).
# Cancelar estado pago depende de estorno; não criar atalho manual.
```

Entre `confirmado` e `em_preparo` está a **cozinha automática** (D-034,
`docs/PRODUCAO-AUTOMATICA.md`): o aceite (automático ou manual, conforme a unidade)
registra a `ComandaImpressao`, e só o registro do disparo pela estação
(`pedidos/servicos_impressao.py`) libera o preparo. Desligar impressão antes do aceite
é exceção explícita. Nenhum pedido não pago entra em produção.

### 5.4 Adaptador de serviço externo
`pagamentos/gateway.py` define o `Protocol` `GatewayPix` e o `GatewayPixFalso`
(desenvolvimento, teste e homologação). O SDK/HTTP do provedor real vai viver só lá
dentro. Trocar de gateway = escrever um adaptador novo.

### 5.5 Webhook (o padrão único de pagamentos e, no futuro, mensagens)
`(1)` verifica assinatura → `(2)` responde `200` na hora → `(3)` enfileira task com o id
do evento. A task é idempotente e **reconsulta o fornecedor** para confirmar o estado
real (nunca confia só no corpo do POST).

---

## 6. O que este backend NÃO faz (fronteira de escopo)

Antes de "seria legal se…", cheque: se está abaixo, é **fase futura** (orçamento novo),
não implemente sem alinhar.

- **Sem cadastro de cliente final.** Não existe tabela `Cliente`; o cliente vive nos
  campos do pedido (`cliente_nome`, `cliente_telefone`, `endereco`). O cliente
  recorrente (D-032) é só um `AcessoCliente` com token opaco apontando para um pedido
  anterior. Telefone digitado não prova identidade.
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
- **Permissão por papel:** gerência sem financeiro/estorno irrestrito; cozinha só
  disponibilidade e fila (D-033, D-035).
- **Auditoria:** mutação administrativa gera `EventoAuditoria` com antes/depois.
- **Cupom (quando `promocoes/` existir):** expirado, de outra unidade, abaixo do valor
  mínimo, limite atingido, repetição por telefone.

Rodar um arquivo/teste:
`docker compose run --rm api pytest tests/test_pedidos.py::nome_do_teste`
(o `pyproject.toml` força `config.settings.teste`). Gates locais: `sh verificar.sh`
com a API no ar. A estação é compartilhada: rode localmente só o recorte da mudança e
deixe a suíte completa para o CI.

CI (GitHub Actions, `qualidade.yml`) roda `pip-audit`, `pre-commit` (ruff +
detect-secrets), `makemigrations --check`, `manage.py check` e `pytest` contra
Postgres em todo push/PR. **Não faça merge com CI vermelha.**

---

## 8. Como trabalhar aqui

- **Branch por tarefa** (`new/<assunto>`), **PR mesmo trabalhando solo** — a CI
  roda no PR e reler o próprio diff pega muito erro. Merge na `main` **não** publica
  nada: a homologação recebe uma imagem gerada manualmente pelo workflow "Imagem de
  homologação" (`Dockerfile.homologacao`) e entregue conforme `../infra/README.md`.
- **`main` sempre deployável.** Feature pela metade não quebra a `main` (esconda atrás de
  condição se preciso).
- **Commits pequenos**, mensagem dizendo o **porquê**.
- **Usuario customizado ANTES da primeira migração** — já atendido por
  `AUTH_USER_MODEL = "contas.Usuario"`.
- **Migração na homologação:** `infra/homologacao/publicar.sh` faz backup e migra ao
  trocar a imagem. Não há reversão automática de migração, então avalie a
  compatibilidade antes de publicar.
- Travou de verdade por 45 min? Escreva o problema em 5 linhas, consulte a doc oficial
  (Django/DRF são excelentes), registre a solução em `NOTES.md`.

---

## 9. Convenções rápidas

- Idioma do código: **português** nos identificadores de domínio (`criar_pedido`,
  `obter_produto_publico`, `transicionar_pedido`) — mantenha a consistência com o modelo.
- `codigo_publico` do pedido é **token aleatório** (`secrets.token_urlsafe(18)`), nunca o
  id do banco — o id na URL pública vaza pedidos de terceiros por enumeração.
- Numeração `BH-042`: sequencial por unidade/dia via `SequenciaPedido` +
  `select_for_update` dentro da transação. O "dia" é no `timezone` da unidade.
- Erros da API seguem o envelope `{"erro": {"codigo": "...", "mensagem": "..."}}` com
  códigos padronizados (`VALIDACAO`, `NAO_AUTENTICADO`, `SEM_PERMISSAO`,
  `NAO_ENCONTRADO`, `TRANSICAO_INVALIDA`, `CUPOM_INVALIDO`). Detalhes no design §5.
- Rate limiting (DRF throttling, por IP; `DEFAULT_THROTTLE_RATES` em
  `config/settings/base.py`): autenticação 5/min, checkout 10/min, cliente 20/min.
  `NUM_PROXIES=0` ignora `X-Forwarded-For`; só mude após validar a cadeia de proxies.
- Recurso exclusivo de BH ou da homologação é bloqueado no **servidor** (ex.:
  `settings.AMBIENTE_HOMOLOGACAO` e `slug_unidade == "bh"` em `pagamentos/servicos.py`),
  não só escondido no frontend.

---

## 10. Decisões ainda abertas (não bloqueiam, mas afetam)

- **Cardápio:** decisão encerrada. Cada unidade possui cardápio independente; não existe
  catálogo compartilhado nem entidade intermediária de produto por unidade.
- **Provedor Pix real.** Bloqueia produção, devolução Pix efetiva (D-035) e o fim da
  simulação. A integração exige idempotência e compensação de efeitos externos
  (`docs/PAGAMENTOS.md`, `docs/AJUSTES-PEDIDOS-PAGOS.md`).
- **Infraestrutura e domínios de produção.** Só a homologação de BH está definida.
- **Implantação de SP.** Fora desta etapa (D-028).
- **P4 — um número de WhatsApp por unidade × número único.** Afeta só o roteamento no
  futuro `mensagens/`. Um por unidade = roteamento trivial `phone_number_id → unidade`.

Ao fechar P4, atualize a documentação antes de iniciar o módulo de mensagens.
