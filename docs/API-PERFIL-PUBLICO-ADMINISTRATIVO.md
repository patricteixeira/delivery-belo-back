# API administrativa do perfil público

Contrato autenticado usado pelo painel para consultar e alterar o que o público vê sobre
a casa: endereço e expediente.

## Autorização

- sessão Django válida;
- vínculo ativo com a unidade ativa;
- papel `admin_geral` ou `gerente_unidade`;
- `PATCH` exige o token CSRF no header `X-CSRFToken`.

Pessoas com papel `atendente` não podem consultar nem alterar este perfil. Todas as
respostas usam `Cache-Control: no-store`.

## Rota

```http
GET   /api/administracao/unidades/{slug_unidade}/perfil-publico/
PATCH /api/administracao/unidades/{slug_unidade}/perfil-publico/
```

Rota separada de `configuracao-entrega/` deliberadamente: horário e endereço não são
configuração de frete, e reunir tudo numa tela juntaria duas responsabilidades distintas.

## Representação

```json
{
  "endereco": {
    "cep": "30140-071",
    "logradouro": "Rua Antônio de Albuquerque",
    "numero": "123",
    "bairro": "Savassi",
    "cidade": "Belo Horizonte",
    "complemento": ""
  },
  "horarios_funcionamento": [
    {"dia_semana": 0, "abre": "08:00", "fecha": "22:00"},
    {"dia_semana": 1, "abre": "08:00", "fecha": "22:00"}
  ]
}
```

O `PATCH` é parcial: campo omitido preserva o valor atual.

## Regras do expediente

- `dia_semana` é inteiro de 0 a 6 na convenção `date.weekday()` do Python — 0 é segunda,
  6 é domingo;
- **no máximo um intervalo por dia**; dia repetido é recusado;
- `abre` e `fecha` usam `HH:MM` em 24 horas, com zero à esquerda;
- `fecha` deve ser estritamente posterior a `abre`. Não existe intervalo que atravesse a
  meia-noite, e a ausência dessa possibilidade é regra explícita, não consequência
  acidental do cálculo;
- o expediente é persistido ordenado por `dia_semana`;
- dia ausente da lista significa fechado naquele dia;
- lista vazia é aceita e significa que **a casa não aceita pedidos** até que alguém
  defina o expediente.

Não existe pausa manual: durante o expediente a unidade sempre aceita pedidos.

## Regras do endereço

`endereco` usa a mesma forma de `Pedido.endereco`. Quando informado, exige `cep`,
`logradouro`, `numero`, `bairro` e `cidade`, todos com conteúdo não vazio; `complemento`
é opcional e assume string vazia. Espaços nas bordas são removidos.

Um objeto vazio (`{}`) é aceito e significa endereço não informado.

## Efeito no contrato público

O expediente alimenta `aberto_agora` em `GET /api/unidades/` e em
`GET /api/unidades/{slug_unidade}/informacoes/`. O cálculo usa o fuso da própria unidade
e acontece no servidor; o fuso não é publicado.

## Erros

- `401 NAO_AUTENTICADO`: sessão ausente;
- `403 SEM_PERMISSAO`: vínculo ou papel insuficiente;
- `403 CSRF_INVALIDO`: token ausente ou inválido na mutação;
- `404 NAO_ENCONTRADO`: unidade ausente ou inativa;
- `400 VALIDACAO`: expediente ou endereço incoerente, com o campo afetado no detalhe.

Identificador de WhatsApp, estado interno da unidade, fuso horário, vínculos e timestamps
não fazem parte deste contrato.
