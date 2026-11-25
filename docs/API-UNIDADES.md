# API pública das unidades

Este documento descreve os contratos públicos das unidades: a listagem das casas ativas
e a configuração de atendimento de uma delas. Nenhuma rota exige autenticação e ambas
só consideram unidades ativas.

## Listar as unidades ativas

```http
GET /api/unidades/
```

Resposta `200`:

```json
{
  "unidades": [
    {
      "nome": "Belô Café Savassi",
      "slug": "bh",
      "endereco": {
        "cep": "30130-174",
        "logradouro": "Rua Sergipe",
        "numero": "1329",
        "bairro": "Savassi",
        "cidade": "Belo Horizonte",
        "complemento": ""
      },
      "horarios_funcionamento": [
        {"dia_semana": 0, "abre": "08:00", "fecha": "22:00"}
      ],
      "aberto_agora": true
    }
  ]
}
```

As unidades vêm ordenadas por nome. A rota carrega o que uma página de entrada precisa
para apresentar todas as casas sem uma requisição por unidade. Unidade inativa não
aparece, e a listagem devolve `{"unidades": []}` quando não há nenhuma ativa.

## Expediente e estado operacional

`horarios_funcionamento` contém **no máximo um intervalo por dia da semana**:

- `dia_semana` é inteiro de 0 a 6 na convenção `date.weekday()` do Python — 0 é segunda,
  6 é domingo;
- `abre` e `fecha` usam `HH:MM` em 24 horas, com zero à esquerda;
- `fecha` é estritamente posterior a `abre`; não existe intervalo que atravesse a
  meia-noite;
- dia ausente da lista significa fechado naquele dia.

`aberto_agora` é derivado no servidor a partir desse expediente e do fuso da própria
unidade. O intervalo é **fechado na abertura e aberto no fechamento**: às 08:00 em ponto
a casa está aberta; às 22:00 em ponto já está fechada.

**Expediente vazio significa fechada.** É o padrão seguro: uma unidade recém-criada não
começa aceitando pedidos antes de alguém definir quando ela abre.

Não existe pausa manual. Durante o expediente, a unidade sempre aceita pedidos.

## Consultar informações de atendimento

```http
GET /api/unidades/{slug_unidade}/informacoes/
```

Resposta `200`:

```json
{
  "nome": "Belô Café Savassi",
  "slug": "bh",
  "endereco": {
    "cep": "30130-174",
    "logradouro": "Rua Sergipe",
    "numero": "1329",
    "bairro": "Savassi",
    "cidade": "Belo Horizonte",
    "complemento": ""
  },
  "horarios_funcionamento": [
    {"dia_semana": 0, "abre": "08:00", "fecha": "22:00"}
  ],
  "aberto_agora": true,
  "atendimento": {
    "aceita_retirada": true,
    "aceita_entrega": true,
    "tempo_estimado_retirada_min": 15,
    "tempo_estimado_entrega_min": 45
  },
  "frete": {
    "modo": "por_faixa",
    "valor": "0.00",
    "faixas": [
      {"ate_subtotal": "50.00", "valor": "8.00"},
      {"ate_subtotal": "100.00", "valor": "4.00"}
    ]
  }
}
```

## Modos de frete

- `fixo`: `valor` representa a taxa configurada;
- `por_faixa`: `faixas` contém os limites de subtotal e seus valores;
- `gratis`: não há cobrança de frete.

Valores monetários próprios são strings decimais com duas casas. A API informa a
configuração vigente para exibição. O checkout recalcula e registra o frete
aplicado ao pedido.

## Configuração pública do PagBank

Quando o backend usa PagBank, a resposta de informações inclui
`pagamento.provedor` com valor `pagbank`, `pagamento.chave_publica_cartao` para
o SDK do navegador e o booleano `pagamento.sandbox`. O adaptador falso omite
`pagamento`. As credenciais privadas permanecem no backend.
[Integração de pagamentos](PAGAMENTOS.md#integração-pagbank)

## Dados deliberadamente omitidos

A resposta não expõe:

- `identificador_whatsapp`;
- estado interno de ativação;
- fuso horário operacional — o cliente recebe `aberto_agora`, que é o resultado do
  cálculo, nunca os insumos dele;
- datas de criação e atualização;
- vínculos ou usuários da equipe.

## Recurso não encontrado

Unidade inexistente ou inativa recebe HTTP `404` com o envelope comum:

```json
{
  "erro": {
    "codigo": "NAO_ENCONTRADO",
    "mensagem": "Recurso não encontrado."
  }
}
```

A resposta uniforme não revela se o slug existiu anteriormente ou apenas está inativo.

## Endereço

`endereco` usa a mesma forma de `Pedido.endereco`, para não existir uma segunda
convenção de endereço no domínio: `cep`, `logradouro`, `numero`, `bairro` e `cidade` são
obrigatórios quando o endereço é informado, e `complemento` é opcional.

Um objeto vazio (`{}`) significa endereço não informado e é uma resposta válida.
