# API pública do cardápio

Este documento descreve o contrato público implementado para leitura do cardápio. As
rotas não exigem autenticação e sempre aplicam o isolamento pela unidade indicada no
caminho.

## Regras de publicação

- somente unidades ativas podem ser consultadas;
- somente categorias ativas com ao menos um produto publicável são devolvidas;
- somente produtos ativos e disponíveis, pertencentes à unidade da rota, são devolvidos;
- produtos informativos podem aparecer com `venda_avulsa: false`; o serviço de pedidos
  rejeita sua compra independente;
- produto com grupo obrigatório sem opções disponíveis suficientes não é publicado;
- grupos opcionais sem opções disponíveis são omitidos;
- somente adicionais disponíveis e pertencentes à unidade são devolvidos;
- recurso inexistente, inativo, indisponível ou de outra unidade recebe a mesma resposta
  `404`, sem revelar a causa interna;
- valores monetários são strings decimais com duas casas, nunca números de ponto
  flutuante.

Enquanto promoções não estiverem implementadas, `preco` representa diretamente o valor
persistido no produto. A chave de foto é devolvida como `chave_foto`; a resolução para
uma URL pública é feita pelo frontend em `/cardapio/{chave_foto}`.

`preco_minimo` é o menor valor de uma montagem válida: preço-base mais as escolhas
mínimas obrigatórias entre adicionais disponíveis, calculado em decimal no servidor.
Grupos opcionais não aumentam esse mínimo. É `null` quando `venda_avulsa` é falsa;
o preço-base histórico não representa uma oferta nesses casos. O campo não substitui
o cálculo de preço do pedido com as opções efetivamente escolhidas.

`informacoes` contém textos editoriais opcionais, como seção, volume, país, região,
produtor, tipo do vinho, safra, uvas, teor alcoólico e destaques. `observacao_venda`
explica componentes do executivo e produtos sem opções ativas. A atualização de
09/09/2026 preenche esses dados somente em BH, preservando o catálogo de SP.

## Listar o cardápio

```http
GET /api/unidades/{slug_unidade}/cardapio/
```

Resposta `200`:

```json
{
  "unidade": {
    "nome": "Belô Café BH",
    "slug": "bh"
  },
  "categorias": [
    {
      "id": 1,
      "nome": "Cafés",
      "ordem": 1,
      "produtos": [
        {
          "id": 10,
          "nome": "Espresso",
          "descricao": "Café espresso.",
          "preco": "8.50",
          "preco_minimo": "8.50",
          "venda_avulsa": true,
          "informacoes": {},
          "chave_foto": "cardapio/espresso.webp",
          "ordem": 1
        }
      ]
    }
  ]
}
```

Categorias e produtos respeitam a ordem editorial definida no banco.

### Conferência completa do carrinho

`GET /api/unidades/{slug_unidade}/cardapio/?incluir_opcoes=1` inclui em cada produto
`grupos_adicionais`, no mesmo formato do detalhe abaixo: limites de seleção e
adicionais publicáveis com seus preços atuais. Sem o parâmetro, a resposta compacta
permanece igual. A consulta reaproveita os relacionamentos carregados em lote; não
faz uma consulta por produto ou adicional. O teste do contrato fixa cinco consultas
SQL para a listagem com opções e confirma a exclusão de adicionais indisponíveis.

O frontend de BH usa essa variante sem cache para identificar mudanças de preço,
opções removidas e montagens que deixaram de satisfazer os limites. Isso não substitui
a validação autoritativa do pedido no backend.

## Detalhar um produto

```http
GET /api/unidades/{slug_unidade}/produtos/{produto_id}/
```

Resposta `200`:

```json
{
  "id": 20,
  "nome": "Bowl",
  "descricao": "Bowl montado pelo cliente.",
  "preco": "24.00",
  "preco_minimo": "32.00",
  "venda_avulsa": true,
  "informacoes": {},
  "chave_foto": "",
  "categoria": {
    "id": 2,
    "nome": "Brunch"
  },
  "grupos_adicionais": [
    {
      "id": 5,
      "nome": "Escolha uma proteína",
      "minimo_selecoes": 1,
      "maximo_selecoes": 1,
      "adicionais": [
        {
          "id": 31,
          "nome": "Frango",
          "acrescimo_preco": "8.00"
        }
      ]
    }
  ]
}
```

## Recurso não encontrado

As duas rotas usam o mesmo envelope:

```json
{
  "erro": {
    "codigo": "NAO_ENCONTRADO",
    "mensagem": "Recurso não encontrado."
  }
}
```

O status HTTP é `404`. A resposta uniforme impede que identificadores de produtos de
outra unidade sejam usados para inferir dados não publicados.
