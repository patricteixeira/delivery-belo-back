# API administrativa de configuração de entrega

Contrato autenticado usado pelo painel para consultar e alterar a configuração viva de
atendimento de uma unidade.

## Autorização

- sessão Django válida;
- vínculo ativo com a unidade ativa;
- papel `admin_geral` ou `gerente_unidade`;
- `PATCH` exige o token CSRF no header `X-CSRFToken`.

Pessoas com papel `atendente` não podem consultar nem alterar esta configuração. Todas
as respostas usam `Cache-Control: no-store`.

## Rota

```http
GET   /api/administracao/unidades/{slug_unidade}/configuracao-entrega/
PATCH /api/administracao/unidades/{slug_unidade}/configuracao-entrega/
```

## Representação

```json
{
  "aceita_retirada": true,
  "aceita_entrega": true,
  "modo_frete": "por_faixa",
  "valor_frete": "0.00",
  "faixas_frete": [
    {"ate_subtotal": "50.00", "valor": "8.00"},
    {"ate_subtotal": "100.00", "valor": "4.00"}
  ],
  "tempo_estimado_retirada_min": 20,
  "tempo_estimado_entrega_min": 50
}
```

O `PATCH` é parcial. Campos omitidos preservam o valor atual, mas o estado completo
resultante precisa continuar coerente.

## Regras de frete

| Modo | `valor_frete` | `faixas_frete` |
|---|---:|---|
| `fixo` | zero ou positivo | deve estar vazio |
| `gratis` | deve ser `0.00` | deve estar vazio |
| `por_faixa` | deve ser `0.00` | exige ao menos uma faixa |

Limites e valores de faixa são decimais não negativos. Limites repetidos são recusados;
faixas válidas são persistidas em ordem crescente de `ate_subtotal`. Tempos estimados
aceitam valores de 1 a 1440 minutos.

## Efeito nos pedidos

A configuração é usada somente ao calcular pedidos novos. `taxa_entrega` e
`tempo_estimado_min` já congelados em pedidos existentes não são reescritos.

## Erros

- `401 NAO_AUTENTICADO`: sessão ausente;
- `403 SEM_PERMISSAO`: vínculo ou papel insuficiente;
- `403 CSRF_INVALIDO`: token ausente ou inválido na mutação;
- `404 NAO_ENCONTRADO`: unidade ausente ou inativa;
- `400 VALIDACAO`: campo inválido ou combinação incoerente.

Identificador de WhatsApp, estado interno da unidade, vínculos e timestamps não fazem
parte deste contrato.
