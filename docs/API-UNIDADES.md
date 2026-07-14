# API pública das unidades

Este documento descreve o contrato público implementado para consultar a configuração
de atendimento de uma unidade. A rota não exige autenticação e só aceita unidades
ativas.

## Consultar informações de atendimento

```http
GET /api/unidades/{slug_unidade}/informacoes/
```

Resposta `200`:

```json
{
  "nome": "Belô Café BH",
  "slug": "bh",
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
configuração vigente para exibição; o futuro checkout continuará responsável por
recalcular e registrar o frete aplicado ao pedido.

## Dados deliberadamente omitidos

A resposta não expõe:

- `identificador_whatsapp`;
- estado interno de ativação;
- fuso horário operacional;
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
