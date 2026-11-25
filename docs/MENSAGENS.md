# Bot de WhatsApp de BH

Design: [`../../docs/superpowers/specs/2026-10-21-bot-whatsapp-bh-design.md`](https://github.com/patricteixeira/delivery-belo-docs/blob/main/docs/superpowers/specs/2026-10-21-bot-whatsapp-bh-design.md).
Decisões D-036 e D-037 do workspace.

**Teste de 02/11/2026:** canal Meta na AWS de testes, com Pix falso. Uma
mensagem real e sua saudação foram confirmadas no servidor e no aparelho do
responsável. Logo original aplicada ao perfil do número, sem mudar o código do bot.
IDs, correção de acesso, foto, migração e evidências estão na
[operação](https://github.com/patricteixeira/delivery-belo-docs/blob/main/docs/OPERACAO-WHATSAPP-META-BH.md).
A instalação auditada em 10/11 na AWS da Belô usava canal simulado.

## O que o bot faz

| Gatilho | Mensagem | Onde |
|---|---|---|
| Cada mensagem distinta do cliente, sem código de vínculo | saudação do horário + link pessoal; casa fechada diz quando reabre, inclusive em retomadas | `servicos._saudar` |
| Código do botão "Receber no WhatsApp" | liga o pedido ao número; comprovante se já pago, senão "aviso por aqui" | `servicos._tratar_codigo_de_vinculo` |
| Pagamento aprovado de pedido com contato | comprovante e resumo com previsão | `servicos.enviar_mensagens_pagamento` |
| Pronto (retirada) ou saída para entrega | aviso depois de 10 s, se não desfeito | `servicos.enviar_aviso_estado` |
| Conclusão de pedido vinculado | confirmação de entrega ou retirada com o número do pedido | `servicos.enviar_aviso_estado` |

Desde o primeiro contato, a saudação pode dizer “Boa tarde, Lívia!”. O bot usa
o primeiro nome do perfil informado pela Meta para o mesmo remetente da mensagem.
Quando o evento vem sem um nome utilizável, envia a saudação padrão e o cardápio.
O nome compõe a saudação e seu registro de envio. O cadastro do contato continua
identificado pelo número e pela unidade.

O aviso de conclusão é enfileirado após a gravação da entrega ou retirada pela
equipe. Reprocessar o mesmo evento preserva o aviso já registrado. O envio usa a
janela de atendimento de 24 h, assim como os outros textos livres.

**Revisão de 03/11/2026:** não há espera de seis horas ou termos obrigatórios.
`oi boa noite fazer pedido`, `fazer pedido`, abreviações, emoji, áudio e texto livre
recebem o cardápio. Isso é retorno padrão, não interpretação de dúvidas de produtos
ou confirmação de pagamento pelo texto do cliente. A confirmação vem do sistema de
pagamentos; comprovante, detalhes, pronto e saída foram preservados. A página de
acompanhamento continua disponível como consulta opcional.

O acolhimento usa: "Que bom ter você por aqui. Nosso cardápio está aqui, pra você
escolher com calma o que mais gostar". Não explica ao cliente que o link reconhece
seu número. Códigos de vínculo têm prioridade e não recebem saudação adicional;
ecos da equipe e o mesmo identificador reentregue não geram outra resposta.

Dúvidas específicas continuam sob responsabilidade da equipe. O atendimento humano no mesmo número requer
WhatsApp Business em coexistência, ainda sem aceite real. O código reconhece
ecos da equipe como atividade; isso não comprova a integração do aplicativo do celular.

## Regras que não mudam sem decisão

- **Janela de 24 h:** texto livre só até 24 h depois da última mensagem do cliente.
  Fora dela a mensagem é registrada como `fora_da_janela` e não sai (sem templates).
- **Idempotência:** cada `MensagemEnviada` tem uma `chave` única; reentrega da Meta
  (por `identificador`) e retries deduplicam efeitos já registrados. Timeout após
  aceitação externa pode deixar resultado incerto; não há garantia absoluta de
  envio único se a Meta aceitou e a confirmação local se perdeu.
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
| `CANAL_WHATSAPP` | vazio (bot desligado); o gerador da homologação define `falso` | homologação também permite `meta`; produção recusa `falso` |
| `SEGREDO_WEBHOOK_WHATSAPP` | vazio | sem ele, nenhuma assinatura vale; obrigatório no canal real |
| `TOKEN_VERIFICACAO_WHATSAPP` | vazio | verificação do webhook pela Meta |
| `TOKEN_ACESSO_WHATSAPP` | vazio | autorização para enviar pela Cloud API; nunca registrar em logs |
| `IDENTIFICADOR_NUMERO_WHATSAPP` | vazio | Phone Number ID usado para enviar; deve coincidir com o identificador da unidade de BH |
| `VERSAO_API_WHATSAPP` | vazio | versão do exemplo da Meta, no formato `vXX.X`; configurada explicitamente |
| `ORIGEM_SITE_PUBLICO` | `http://localhost:3000`; homologação usa `https://$DOMINIO` | links das mensagens |
| `Unidade.numero_whatsapp` | `+5531990971329` em BH (`semear_unidades`) | botão `wa.me` |
| `Unidade.identificador_whatsapp` | vazio | `phone_number_id` da Meta, resolve a unidade no webhook |

## Testar sem a Meta

Painel de BH → **Simulador do WhatsApp** (gestão, homologação ou desenvolvimento):
escreva como cliente e veja as respostas. O canal falso guarda o texto real em
cache por um dia, para os links aparecerem clicáveis. Exige `CANAL_WHATSAPP=falso`.
O link administrativo pode aparecer conforme o ambiente do frontend, mas o backend
retorna 404 se o canal for Meta; não usar o simulador como teste da Cloud API.

## Canal real — ativo e saudação aceita em 02/11/2026

`CANAL_WHATSAPP=meta` usa HTTPS para `graph.facebook.com`, com prazo de dez segundos,
Bearer token no cabeçalho e sem seguir redirecionamentos. O identificador devolvido
pela Meta comprova a aceitação do envio pela API, não a entrega no aparelho. Erros
de entrega recebidos pelo webhook são registrados com o código da Meta, sem copiar
telefone, texto ou mensagem de erro privada. Falhas transitórias seguem as novas
tentativas do Celery. Um timeout depois de a Meta aceitar o envio pode deixar o
resultado incerto; a chave local não garante envio único nesse caso externo.

O contato mantém o `wa_id` original recebido da Meta para responder exatamente ao
mesmo destinatário. O telefone normalizado permanece sendo usado no domínio. A
janela de 24 h é conferida pelo horário atual, inclusive em reentregas antigas.
Falhas ao agendar avisos ficam em `TarefaMorta` para reprocessamento manual.

A homologação aceita o canal `meta` com credenciais completas. O provedor de
pagamento é configurado separadamente. O aplicativo recusa iniciar com
configuração real incompleta.

Para ativar a Meta em uma instalação de homologação:

1. Preencher o arquivo privado de credenciais da operação e validar token, Phone
   Number ID, WABA e a assinatura do aplicativo na conta WhatsApp.
2. Publicar backend e frontend compatíveis com D-036/D-037, com backup e migrações.
   A migração `mensagens/0003` adiciona o identificador original do destinatário e a
   `mensagens/0004` registra o tipo de aviso de conclusão.
3. Preencher `Unidade.identificador_whatsapp` de BH com o mesmo Phone Number ID
   configurado no adaptador; conferir o número de pedidos e a origem pública.
4. Configurar o App Secret real em `SEGREDO_WEBHOOK_WHATSAPP`; preservar o token de
   verificação que já foi cadastrado na Meta.
5. Com o backend saudável, ativar `WEBHOOK_WHATSAPP_ATIVO=true` no `proxy.env` e
   recriar somente o proxy. O padrão é `false`, com eventos retornando 503.
6. Conferir a assinatura `messages` na Meta e enviar uma mensagem real do aparelho
   do responsável. Acompanhar os registros de recebimento e processamento, a resposta
   da API e a entrega no aparelho. Testes locais usam respostas simuladas da Meta.
7. Validar os ecos da coexistência (`smb_message_echoes` / `message_echoes`) com a
   equipe antes de considerar o atendimento humano no mesmo número homologado.

## Autorização e diagnóstico

Um token válido com escopos não garante acesso à conta. O erro 10 de Paid Message
Account foi resolvido atribuindo efetivamente o usuário do bot à conta de mensagens.
Usar o ID de `GET /me` no escopo do aplicativo em `assigned_users`; o ID global da
interface foi recusado. A credencial administrativa temporária só fez a atribuição;
o token permanente original continuou no servidor.

Correlacionar HTTP no Caddy, enfileiramento, worker, banco e retorno da Meta. Um
envio que falha pode desfazer a transação e deixar a contagem do banco zerada.
Callback validado por GET, dois tiques no WhatsApp e HTTP 200 de um evento
sintético não equivalem a uma conversa real completa. Não registrar corpos,
telefones, tokens, assinaturas ou URLs com códigos nos logs de diagnóstico.

## Foto e limites do aceite

Foto de perfil pertence ao número na Meta, não ao Django nem ao ícone do aplicativo.
Foi atualizada pelo upload retomável e `whatsapp_business_profile`; arquivo original
e procedimento estão na referência operacional. Handles e URLs assinadas são privados.

Aceite concluído: uma saudação recebida em 02/11. Pendentes: vínculo pelo aparelho
da compra, avisos reais de pagamento, pronto, saída e conclusão e coexistência
no ambiente que vai operar as vendas.
O teste não liberou pagamento comercial, que continua dependendo do gateway real.
