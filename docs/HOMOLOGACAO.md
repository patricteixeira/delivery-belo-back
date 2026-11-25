# Backend online para testes

Em 02/11/2026, na AWS de testes, o canal `meta` entregou uma saudação real no
número oficial de BH. A auditoria de 10/11 registrou `CANAL_WHATSAPP=falso` e
`GATEWAY_PIX=falso` na instalação protegida da conta AWS da Belô.
[Contrato](MENSAGENS.md) e [operação](https://github.com/patricteixeira/delivery-belo-docs/blob/main/docs/OPERACAO-WHATSAPP-META-BH.md).

`config.settings.homologacao` herda as proteções de produção e permite o gateway
falso ou o PagBank no ambiente `sandbox`. O roteiro de configuração e aceite
do sandbox está em [Pagamentos](PAGAMENTOS.md#integração-pagbank).
O perfil de produção exige um provedor compatível com o ambiente comercial.
Homologação exige chave de 50 caracteres, segredo de webhook de 32, hosts
explícitos e Redis para compartilhar os limites de tentativas entre processos.

`Dockerfile.homologacao` usa Gunicorn com um worker e duas threads, usuário sem
privilégios e apenas dependências de execução. O Dockerfile de desenvolvimento
continua separado. Banco, cache e fotos são configurados pelo ambiente.

O workflow **Imagem de homologação**, disparado manualmente na main, constrói,
verifica o perfil seguro e exporta imagem identificada pelo SHA e checksum. O
arquivo fica privado no GitHub por sete dias. Não compilar no computador do usuário.

## Checkout e confirmação simulada

O frontend oferece a finalização de BH no perfil `homologacao`. O simulador
continua restrito ao adaptador falso. Com PagBank, a aplicação depende da
conciliação do provedor para aprovar o pedido.

O checkout aceita `chave_checkout` (UUID) e `total_conferido`. A mesma chave e
conteúdo devolvem o pedido existente, inclusive em requisições simultâneas; outro
conteúdo com a mesma chave recebe 409. Mudança no total conferido recebe 400 e
desfaz pedido e cobrança. A migração pedidos/0004 guarda chave e assinatura.

`POST /api/unidades/bh/pedidos/{codigo_publico}/simular-pagamento/` só opera com
`AMBIENTE_HOMOLOGACAO=True` e gateway falso. Fora desse ambiente ou em outra
unidade responde 404. Aprova a cobrança falsa e passa pela mesma conciliação do
gateway: pedido confirmado, evento único, `aprovado_em` e lançamento financeiro.
Não movimenta dinheiro. Cobrança vencida/cancelada não é aprovada.

O token opaco do pedido autoriza essa ação de teste; checkout, painel e API de
simulação permanecem protegidos pela senha externa. A simulação não depende de
sessão administrativa. O webhook exato e os documentos públicos de privacidade/
exclusão possuem exceções específicas à senha, mantendo suas próprias validações.

Infraestrutura e instruções operacionais estão no repositório independente
`delivery-belo-docs`, em `infra/README.md`. Nenhum segredo integra os pacotes.
