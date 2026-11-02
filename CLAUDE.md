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
e SP/Jardins). O cliente navega o cardápio no celular, monta o carrinho e paga
exclusivamente online antes de acompanhar o pedido por uma página
pública. A equipe opera
um **painel** (board de pedidos, cardápio, cupons, relatórios). O **WhatsApp** manda o
comprovante — é reforço, não o canal principal.

- **Volume oficial:** ≤ 130 pedidos/dia somando as duas unidades. Carga **não** dirige
  arquitetura neste porte — quando sentir tentação de complexidade "para escalar",
  releia este número.
- **Papel deste backend:** Django + DRF servindo uma API para o frontend Next.js.
  É a **única fonte de verdade** de preço, disponibilidade, validade e estado.

**Stack:** Python 3.13 · Django + Django REST Framework · Celery + Redis · PostgreSQL 16.
Homologação BH na AWS de testes; pagamento falso, sem cobrança. Render é uma
referência histórica de planejamento, não o ambiente implantado.

**Estado de WhatsApp em 02/11/2026:** `mensagens` usa Meta na homologação; uma
saudação real foi aceita. O vínculo do usuário do bot com a conta de mensagens
foi corrigido pela API, preservando o token permanente. Logo do perfil aplicada.
Avisos reais de pedidos e coexistência aguardam aceite próprio. Contratos em
[`docs/MENSAGENS.md`](docs/MENSAGENS.md) e operação em
[`../docs/OPERACAO-WHATSAPP-META-BH.md`](https://github.com/patricteixeira/delivery-belo-docs/blob/main/docs/OPERACAO-WHATSAPP-META-BH.md).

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
   exclusivo de desenvolvimento/teste/homologação; produção não inicia sem provedor real.
   Não há pagamento offline. (ADR-003, `docs/PAGAMENTOS.md`)

5. **Chamada a serviço externo (Meta, gateway, R2) só via adaptador** (`client.py`,
   `gateway.py`, `storage.py`). Se for escrita e puder demorar/falhar, é **task Celery
   com retry**. Meta ou gateway lentos viram atraso, nunca perda nem pedido travado.
   A criação síncrona do checkout falso é a exceção local da spec da Fase 5: pedido e
   cobrança são gravados juntos. A integração real exige idempotência e compensação de
   efeitos externos antes de substituir esse caminho (`docs/PAGAMENTOS.md`).

6. **Webhook valida, enfileira e responde `200`.** Falha de assinatura é recusada;
   fila indisponível recebe `503` para nova tentativa. A view não toca no banco
   de domínio. Todo handler de webhook é **idempotente** (carrega com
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
config/        settings por ambiente, URLs e interfaces ASGI/WSGI
unidades/      Unidade, vínculos e manager com escopo (ADR-001)
contas/        Usuario, sessão, CSRF e autenticação da equipe
cardapio/      Categoria, Produto, GrupoAdicional, Adicional + consultas públicas
pedidos/       Domínio transacional, fila administrativa e mutações de estado
pagamentos/    Pix local, conciliação, webhook e estorno; provedor real pendente
execucao/      registro de falhas definitivas das tarefas Celery
clientes/      acesso recorrente por navegador e links pessoais com códigos opacos
mensagens/     Contato, recebimento, saudação e avisos; canais Meta/falso, sem templates
financeiro/    agregações de vendas e estornos sobre snapshots por unidade
```

Promoções/cupons e relatórios adicionais continuam como fronteiras planejadas;
não há apps `promocoes` ou `relatorios` neste checkout.

**Regra de ouro das dependências entre módulos:** `pedidos` chama task de `mensagens`
**explicitamente** (ex.: enfileirar comprovante dentro de `transaction.on_commit()`).
**Nunca via signals.** `mensagens` liga o contato ao pedido pelo código autorizado,
sem assumir as transições operacionais. `pagamentos` só pode transicionar `pedidos`
por um contrato explícito e rastreável com Ctrl+clique.

**Padrão interno de cada app de domínio** (sempre o mesmo):

```
<app>/
├── models.py         # só estrutura de dados; nada de regra
├── servicos.py       # TODA a regra de negócio vive aqui (ADR-004)
├── serializadores.py # tradução de/para JSON; finos
├── visoes.py         # tradução HTTP; finos, sem decisão de negócio
├── tarefas.py        # Celery; descoberta explícita por related_name
└── tests/            # transições, serviços, escopo, snapshot
```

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

### 5.3 Máquina de estados (orders)
Transições declaradas como dado; toda transição carrega com `select_for_update` (dois
cliques simultâneos no painel não geram transição dupla) e grava um `EventoPedido`.

```python
TRANSICOES_OPERACIONAIS = {
    ("confirmado", "em_preparo"),
    ("em_preparo", "pronto"),
    ("pronto", "concluido"),
}
# criado -> confirmado pertence ao contrato explícito de pagamentos.
# Cancelar estado pago aguarda a integração de estorno; não criar atalho manual.
```

### 5.4 Adaptador de serviço externo
`gateway.py`, `client.py`, `storage.py` expõem a interface que o **domínio** precisa; o
SDK/HTTP do fornecedor vive só lá dentro. Trocar de gateway = reescrever um arquivo.

### 5.5 Webhook (o padrão único de payments e messaging)
`(1)` verifica assinatura → `(2)` enfileira task → `(3)` responde `200`. Falha ao
enfileirar recebe `503`. A task deduplica o evento. Pagamentos reconsulta o gateway;
WhatsApp processa o payload assinado e preserva o `wa_id` original para responder.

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
  roda no PR e reler o próprio diff pega muito erro. Merge na `main` não implanta
  automaticamente esta homologação; imagens e publicação têm workflow próprio.
- **`main` sempre deployável.** Feature pela metade não quebra a `main` (esconda atrás de
  condição se preciso).
- **Commits pequenos**, mensagem dizendo o **porquê**.
- **Usuario customizado ANTES da primeira migração** — já atendido por
  `AUTH_USER_MODEL = "contas.Usuario"`.
- **Migração na homologação:** `infra/homologacao/publicar.sh` faz backup e migra
  antes de iniciar a versão; API, worker e beat devem usar imagens compatíveis.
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
- Rate limiting (DRF throttling, por IP): checkout ~10/min, `coupons/validate` ~20/min,
  login ~5/min.

---

## 10. Decisões ainda abertas (não bloqueiam, mas afetam)

- **Cardápio:** decisão encerrada. Cada unidade possui cardápio independente; não existe
  catálogo compartilhado nem entidade intermediária de produto por unidade.
- **P4 — encerrado por D-036:** um número por unidade. BH usa o número de pedidos;
  SP permanece sem bot. O webhook resolve `phone_number_id` por
  `Unidade.identificador_whatsapp`; não inferir a unidade pela grafia do telefone.
