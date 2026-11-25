# Acompanhamento público por unidade

Implementado em 21/09/2026 para a tela de acompanhamento de BH.

`GET /api/unidades/{slug_unidade}/pedidos/{codigo_publico}/` oferece a mesma projeção
restrita de `GET /api/pedidos/{codigo_publico}/`, acrescentando conferência da unidade
na consulta do token. O contrato anterior permanece compatível. Não há migração.

O código aleatório é a credencial de leitura. Número sequencial ou identificador
interno não substituem o token. Unidade divergente, código inexistente e id interno
recebem o mesmo `404 NAO_ENCONTRADO`, com `Cache-Control: no-store`. A consulta é
anônima, ignora sessão administrativa e não permite mutações.

A resposta contém `codigo_publico`, `numero`, `estado`, `tipo_entrega`, `subtotal`,
`taxa_entrega`, `total`, `tempo_estimado_min`, `whatsapp_vinculado` e
`pagamento` (ou `null`). O acompanhamento apresenta o estado e o Pix Copia e Cola
com validade quando disponível. Criação e conciliação seguem
[PAGAMENTOS.md](PAGAMENTOS.md).

**Atualização de 02/11/2026:** o contrato também expõe `whatsapp_vinculado`; a tela
oferece vínculo autorizado pelo aparelho da compra. O estado `saiu_para_entrega`
completa o fluxo de entrega, totalizando sete estados. A homologação oferece a
confirmação simulada do Pix, sem cobrança real. O bot já respondeu uma saudação
real; avisos de pedidos e vínculo ainda precisam de aceite. [Contrato](MENSAGENS.md).

Nome, telefone, endereço, itens com observações privadas, ator e identificadores
internos não são publicados. Quem possui o link pode consultar o pedido; os logs de
produção devem ocultar esse código, inclusive no frontend e no proxy.

Fechar ou desativar a casa impede novos pedidos conforme as regras existentes, mas
não impede acompanhar um pedido já criado. O código não habilita publicação de SP:
o frontend implementa a página somente para BH.

Testes iniciais cobriram os seis estados então existentes, projeção pública, ausência de cache, isolamento entre
unidades, casa desativada e rejeição de escrita. As regras de pagamento e criação não
foram alteradas.
