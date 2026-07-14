# API pública do cardápio

Este documento descreve o contrato público implementado para leitura do cardápio. As
rotas não exigem autenticação e sempre aplicam o isolamento pela unidade indicada no
caminho.

## Regras de publicação

- somente unidades ativas podem ser consultadas;
- somente categorias ativas com ao menos um produto publicável são devolvidas;
- somente produtos ativos e disponíveis, pertencentes à unidade da rota, são devolvidos;
- produto com grupo obrigatório sem opções disponíveis suficientes não é publicado;
- grupos opcionais sem opções disponíveis são omitidos;
- somente adicionais disponíveis e pertencentes à unidade são devolvidos;
- recurso inexistente, inativo, indisponível ou de outra unidade recebe a mesma resposta
  `404`, sem revelar a causa interna;
- valores monetários são strings decimais com duas casas, nunca números de ponto
  flutuante.

Enquanto promoções não estiverem implementadas, `preco` representa diretamente o valor
persistido no produto. A chave de foto é devolvida como `chave_foto`; a resolução para
uma URL pública pertence à futura integração de armazenamento.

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
          "chave_foto": "cardapio/espresso.webp",
          "ordem": 1
        }
      ]
    }
  ]
}
```

Categorias e produtos respeitam a ordem editorial definida no banco.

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
