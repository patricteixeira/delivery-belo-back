# Financeiro administrativo

Implementado em 6 de setembro de 2026, sobre pedidos e pagamentos persistidos.
Não depende da escolha de um provedor real. O ambiente local continua simulado.

## Contrato HTTP

Leituras por sessão, sem cache HTTP (`no-store`):

- `GET /api/administracao/unidades/{slug_unidade}/relatorios/financeiro/`
- `GET /api/administracao/relatorios/financeiro/comparativo/`

Ambas exigem `inicio=AAAA-MM-DD&fim=AAAA-MM-DD`, com datas válidas, inclusivas,
de 1 a 366 dias. Fim em `9999-12-31` é inválido porque não permite construir o
limite exclusivo seguinte. Formato ou intervalo inválido retorna `400 VALIDACAO`.
Sem sessão: `401 NAO_AUTENTICADO`; sem vínculo autorizado: `403 SEM_PERMISSAO`;
unidade inexistente ou inativa: `404 NAO_ENCONTRADO`.

Na unidade, exige gerente ou administrador com vínculo ativo. O comparativo exige
`admin_geral` e inclui **somente** as unidades ativas em que o usuário tem esse
papel ativo. Um vínculo de administrador em BH não concede acesso implícito a SP.
Permissões são revalidadas em cada leitura. `is_staff` não substitui o vínculo.

O relatório da unidade retorna `unidade: {slug, nome}`, `periodo: {inicio, fim,
fuso_horario}`, `dados_simulados`, `resumo`, `dias`, `produtos` e `categorias`.
O comparativo retorna `periodo: {inicio, fim}`, `dados_simulados`, `resumo` consolidado
e `unidades: [{unidade: {slug, nome}, fuso_horario, resumo}]`.

`dados_simulados` indica que o ambiente está configurado com gateway falso. Não é
proveniência individual de cada transação; uma futura migração para um provedor real
deve separar dados de demonstração antes da operação em produção.

## Regras dos indicadores

| Campo do resumo | Definição |
| --- | --- |
| `faturamento_confirmado` | Soma de `Pagamento.valor` atualmente aprovado, com `aprovado_em` no período |
| `pedidos_validos` | Quantidade dessas vendas aprovadas |
| `ticket_medio` | Faturamento confirmado / pedidos válidos; zero se vazio; arredondamento decimal HALF_UP |
| `subtotal_itens` | Soma do subtotal congelado dos pedidos válidos |
| `descontos` | Soma dos descontos congelados desses pedidos |
| `taxas_entrega` | Soma dos fretes congelados desses pedidos |
| `valor_estornado` | Soma das vendas hoje estornadas que foram aprovadas no período |
| `pedidos_estornados` | Quantidade dessas vendas estornadas |

Dinheiro sai como string decimal com duas casas; contagens são inteiros.
O ticket consolidado divide o faturamento total pela quantidade total, sem tirar
média das médias das unidades. A composição é `subtotal_itens - descontos +
taxas_entrega = faturamento_confirmado`, preservando a igualdade entre cobrança e
total do pedido garantida pelo serviço de pagamentos.

O período usa a data de aprovação no fuso IANA da unidade, da meia-noite inicial
até a meia-noite posterior à data final, exclusiva. Não usa data de criação do
pedido, data operacional nem `atualizado_em`. Pagamentos sem data de aprovação,
pendentes, expirados e recusados não contam. O estado operacional do pedido não
define faturamento: um pedido concluído pode ter sido estornado depois.

**Estornos destas vendas** são os estornos da mesma seleção de vendas por aprovação,
não as saídas de caixa ocorridas nas datas escolhidas. Um estorno posterior revisa
o relatório do período original. O faturamento confirmado já o exclui; não se
subtrai o estorno novamente. O relatório não executa estorno; consome o estado
registrado pelo serviço existente. O domínio atual suporta estorno integral.

## Dias, produtos e categorias

`dias` inclui todas as datas do período, inclusive dias zerados. Cada entrada tem
`data` e os mesmos campos do resumo. Os produtos são os 20 primeiros grupos por
`nome_snapshot`, ordenados por quantidade decrescente e nome para desempate.
Categorias incluem todos os grupos por `categoria_nome_snapshot` na mesma ordem.
Cada grupo retorna `{nome, quantidade, valor_itens}`.

`valor_itens = (preco_unitario_snapshot + soma dos adicionais) * quantidade`.
Esses valores incluem adicionais e precedem desconto global e frete. Não existe
rateio inventado do desconto entre produtos. A subconsulta de adicionais evita
multiplicar quantidade e preço quando um item tem vários adicionais.

A seleção dos pedidos válidos é capturada na mesma consulta SQL que os totais
diários. Produtos e categorias usam os snapshots dessa seleção, evitando misturar
instantes se houver aprovação ou estorno durante a leitura. Os identificadores
internos dessa seleção não são expostos na resposta. Alterações posteriores entram
na próxima consulta, sem bloquear a operação de pedidos.

A migração `pedidos.0003_categoria_snapshot` adiciona o nome da categoria aos itens.
Pedidos novos congelam esse valor; pedidos antigos permanecem com string vazia,
exibida como **Categoria não registrada**. Não há retropreenchimento usando o
catálogo atual. Mudanças futuras do catálogo não reescrevem esses registros.

## Validação e limites

`pytest tests/test_financeiro.py tests/test_pedidos.py -q`: 32 testes passaram;
suíte completa: 262 passaram, dois testes de infraestrutura ignorados nesta execução.
Inclui cinco vendas para conferência manual: `50 - 5 + 8 + 20 = 73` confirmados,
`30` estornados; pendente `40`, expirado `60` e outra unidade não entram no total.
Também cobre fuso, intervalo, precisão, adicionais, isolamento e autorização.

O frontend possui aceite reproduzível contra este Django em
`scripts/verificar-financeiro-real.mjs`: usa sessão e unidades temporárias e confirma
a atualização dos indicadores depois de `solicitar_estorno`. Limpa os registros no
fim. Não valida um provedor externo, conciliação bancária, despesas, lucro, taxas
do provedor, repasses, estornos parciais ou uma operação em produção.

[Atualização 05/10/2026: devolucoes_parciais e faturamento após Pix confirmado](AJUSTES-PEDIDOS-PAGOS.md).
