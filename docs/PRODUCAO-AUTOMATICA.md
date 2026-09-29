# Aceite, impressão e preparo

Sequência padrão, corrigida conforme pedido de 29/09/2026:
**pagamento aprovado → aceite automático → impressão automática → preparo**.
`aceite_automatico` e `impressao_automatica` começam habilitados por unidade.

O pagamento confirma o pedido. O aceite registra `Pedido.aceito_em`, o evento
`aceite_automatico` e uma única `ComandaImpressao`, na mesma transação. O estado
permanece `confirmado` até o disparo da impressão. Sem estação, ele aguarda a comanda.
Repetir a conciliação não duplica aceite ou impressão. Nenhum pedido não pago é aceito.

`GET/PATCH /api/administracao/unidades/{unidade}/configuracao-producao/` expõe os dois
booleanos. Atendentes consultam; gerente/administração alteram. Sessão, CSRF, vínculo
ativo e isolamento são obrigatórios. Configuração e comandos de BH têm auditoria.
Alterações valem para próximos aceites; não reprocessam pedidos antigos.

Com aceite manual, `POST .../pedidos/{id}/aceitar/` registra `aceite_manual` e
encaminha a comanda. Ele também aguarda impressão antes do preparo. Repetir o aceite
pendente não duplica eventos. `PATCH .../estado/` não pode pular a comanda pendente.
Se a gestão desligar impressão automática antes do aceite, o preparo inicia após o
aceite, sem impressão: é uma opção explícita, fora do padrão solicitado. Desligar a
opção depois do aceite não libera uma comanda que já estava pendente.

## Protocolo da estação

Prefixo: `/api/administracao/unidades/{unidade}`. Todos os comandos exigem sessão e CSRF.

1. `POST .../impressao/reservar/`, `{estacao: UUID}`: 200 com `id`, `reserva` e snapshot
   do pedido aceito; 204 sem comanda. Uma estação por unidade, com reserva renovável
   de dois minutos. Outra estação recebe 409. Reserva não consumida pode ser recuperada.
2. `POST .../impressao/{id}/enviar/`, `{estacao, reserva}`: consome a autorização uma
   vez e registra `impressao_solicitada`. O pedido continua confirmado. Reserva
   inválida/vencida, envio repetido ou pedido que não aguarda impressão recebem 409.
3. A estação chama `window.print()` automaticamente, no perfil Chrome silencioso.
4. Depois de o comando retornar, `POST .../impressao/{id}/registrar-disparo/`,
   `{estacao, reserva}`, grava `disparada_em`, `impressao_disparada` e `preparo_iniciado`.
   Só então o estado muda para `em_preparo`. Repetir esse registro é seguro, inclusive
   após a reserva vencer ou o pedido ficar pronto. Não regride estado nem imprime novamente.

Travas PostgreSQL protegem autorização, pedido e registro. Um recibo com outra estação
ou reserva não libera preparo. Pedido cancelado antes do registro continua cancelado.
O navegador conserva somente os identificadores de registros pendentes em sessionStorage;
se a conexão cair depois de print, repete o registro, sem repetir a impressão.

Se a autorização foi consumida mas o disparo não ocorreu, a gestão confere Epson e
spooler e usa `POST .../pedidos/{id}/reenviar-comanda/`. Só é permitido após vencer a
reserva de dois minutos, com impressão automática ativa e pedido ainda aguardando.
Invalida a reserva anterior, registra `impressao_reagendada` e recoloca a comanda na
fila. Não libera preparo por si só. Atendente não pode rearmar esse envio.

O registro confirma **disparo**, não saída física do papel. Chrome comum pode exibir
diálogo; para nenhuma interação por pedido, preparar uma vez driver Epson, bobina de
80 mm e perfil `--kiosk-printing`. Ver [instalação e recuperação](../../belocafe-frontend/docs/IMPRESSAO.md).

Migrações: unidades/0005 e pedidos/0005–0006. Não criam comandas retroativas. A correção
teve testes vermelhos de sequência, aceite manual e recuperação antes do código.
