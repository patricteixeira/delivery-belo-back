# Bot de WhatsApp de BH

Design: [`../../docs/superpowers/specs/2026-10-21-bot-whatsapp-bh-design.md`](../../docs/superpowers/specs/2026-10-21-bot-whatsapp-bh-design.md).
Decisões D-036 e D-037 do workspace.

## O que o bot faz

| Gatilho | Mensagem | Onde |
|---|---|---|
| Primeira mensagem de uma conversa (6 h sem atividade) | saudação do horário + link pessoal; casa fechada diz quando reabre | `servicos._saudar` |
| Mensagem com a casa fechada, conversa em andamento | um aviso por período fechado | `servicos._avisar_casa_fechada` |
| Código do botão "Receber no WhatsApp" | liga o pedido ao número; comprovante se já pago, senão "aviso por aqui" | `servicos._tratar_codigo_de_vinculo` |
| Pagamento aprovado de pedido com contato | comprovante e resumo com previsão | `servicos.enviar_mensagens_pagamento` |
| Pronto (retirada) ou saída para entrega | aviso depois de 10 s, se não desfeito | `servicos.enviar_aviso_estado` |

Todo o resto fica para a equipe, no mesmo chat (aplicativo WhatsApp Business em
coexistência). Mensagens da equipe chegam como eco e contam como atividade.

## Regras que não mudam sem decisão

- **Janela de 24 h:** texto livre só até 24 h depois da última mensagem do cliente.
  Fora dela a mensagem é registrada como `fora_da_janela` e não sai (sem templates).
- **Idempotência:** cada `MensagemEnviada` tem uma `chave` única; reentrega da Meta
  (por `identificador`) e retry de tarefa não repetem mensagem.
- **Segredos:** o código do link pessoal e o código de vínculo ficam só como hash. O
  histórico (`MensagemEnviada.texto`) guarda o link mascarado (`#cliente=…`).
- **Identidade:** o número vem do WhatsApp, nunca do formulário. O link do bot liga
  ao contato os pedidos feitos até 24 h depois de aberto; o código de vínculo só
  pode ser pedido pelo aparelho da compra (cookie `belo_pedidos_bh`, assinado).
- **Sem signals:** `pedidos` chama `mensagens.agendamento` em `transaction.on_commit`.

## Rotas

| Método e rota | Uso |
|---|---|
| `POST /api/unidades/bh/pedidos/<codigo_publico>/whatsapp/` | código de vínculo; exige CSRF e o cookie do aparelho; 201 `{url}` |
| `GET\|POST /api/webhooks/whatsapp/` | verificação (`hub.challenge`) e mensagens da Meta (`X-Hub-Signature-256`) |
| `GET\|POST /api/administracao/unidades/bh/whatsapp-simulado/mensagens/` | simulador; gestão de BH; só com `CANAL_WHATSAPP=falso` |
| `POST /api/administracao/unidades/bh/pedidos/<id>/desfazer-transicao/` | desfaz pronto/saída em até 10 s |

## Configuração

| Variável | Padrão | Observação |
|---|---|---|
| `CANAL_WHATSAPP` | vazio (bot desligado); `falso` em desenvolvimento, teste e homologação | produção recusa `falso` |
| `SEGREDO_WEBHOOK_WHATSAPP` | vazio | sem ele, nenhuma assinatura vale; obrigatório no canal real |
| `TOKEN_VERIFICACAO_WHATSAPP` | vazio | verificação do webhook pela Meta |
| `ORIGEM_SITE_PUBLICO` | `http://localhost:3000`; homologação usa `https://$DOMINIO` | links das mensagens |
| `Unidade.numero_whatsapp` | `+5531990971329` em BH (`semear_unidades`) | botão `wa.me` |
| `Unidade.identificador_whatsapp` | vazio | `phone_number_id` da Meta, resolve a unidade no webhook |

## Testar sem a Meta

Painel de BH → **Simulador do WhatsApp** (gestão, homologação ou desenvolvimento):
escreva como cliente e veja as respostas. O canal falso guarda o texto real em
cache por um dia, para os links aparecerem clicáveis.

## Falta para o vínculo real

1. Implementar o canal Cloud API (`mensagens/canal.py`) e registrá-lo em `CANAIS`.
2. Confirmar na documentação da Meta os campos de eco da coexistência
   (`smb_message_echoes` / `message_echoes`) usados em `mensagens/meta.py`.
3. Liberar no Caddy da homologação o webhook, hoje atrás da senha de testes.
4. Preencher `identificador_whatsapp` de BH e os segredos.

`CLAUDE.md` ainda não descreve `mensagens/`: a reescrita dele está na PR
delivery-belo-back#17; atualizar o mapa de módulos e o P4 depois do merge.
