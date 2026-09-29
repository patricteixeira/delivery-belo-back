# Aceite e impressão automáticos

Solicitado em 28/09/2026. `Unidade.aceite_automatico` e `impressao_automatica` começam
como `True`, inclusive nas unidades existentes após a migração. Somente pagamento
confirmado libera o preparo. A configuração vigente é consultada no servidor; não
depende de painel aberto. Confirmação e aceite automático têm eventos separados, sem
atribuir a uma pessoa uma ação automática. Repetições da conciliação são idempotentes.

`GET/PATCH /api/administracao/unidades/{unidade}/configuracao-producao/` expõe os dois
booleanos. Atendentes consultam; gerente/administrador alteram. Sessão, CSRF, vínculo
ativo e isolamento por unidade são obrigatórios. Mudanças de BH possuem auditoria
antes/depois. Configurações valem para confirmações futuras; não reprocessam o passado.

Com aceite manual, pagamento termina em `confirmado`, e o operador faz a transição a
`em_preparo`. Nos dois modos, iniciar preparo cria uma única `ComandaImpressao`, se
a impressão automática estiver habilitada. Dados vêm dos snapshots do pedido.

## Fila da Epson

- `POST /api/administracao/unidades/{unidade}/impressao/reservar/`: `{estacao: UUID}`.
  Resposta 200 com `id`, `reserva` e `pedido`; 204 quando não há comanda. Uma estação
  por unidade, reservada por dois minutos e renovada a cada consulta. Concorrente: 409.
- `POST /api/administracao/unidades/{unidade}/impressao/{id}/enviar/`:
  `{estacao: UUID, reserva: UUID}`. Consome a autorização uma vez e registra o evento
  `impressao_solicitada`. Repetição, outra estação, reserva vencida ou pedido que deixou
  o preparo: 409. A consulta e o envio são transacionais e usam travas no PostgreSQL.
- Reserva abandonada pode ser recuperada. Comanda com autorização já consumida não é
  reenviada automaticamente após recarregar ou reiniciar o serviço. Falha ambígua exige
  conferir papel/spooler antes da reimpressão manual, pois o navegador não comprova
  saída física. Polling vazio não gera registros administrativos de alteração.

Migrações: `unidades/0005_unidade_aceite_automatico_and_more` e
`pedidos/0005_comandaimpressao_estacaoimpressao`. Não criam comandas retroativas.
Na cozinha, usar `/administracao/bh/cozinha` em Chrome dedicado com `--kiosk-printing`,
driver Epson e destino de 80 mm. Ver [runbook do frontend](../../belocafe-frontend/docs/IMPRESSAO.md).

TDD: a suíte inicial manteve os 395 testes existentes e falhou nos 12 comportamentos
novos. Cobertura posterior inclui os dois modos, configuração atualizada no pagamento,
concorrência real entre estações, idempotência, CSRF/permissões, expiração e auditoria.
