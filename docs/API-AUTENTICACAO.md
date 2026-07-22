# API de autenticação do painel

Esta API usa sessão e cookies nativos do Django. Não existe JWT, token persistido no
JavaScript ou credencial em `localStorage`.

## Sequência obrigatória no frontend

1. chamar `GET /api/autenticacao/csrf/` com `credentials: "include"`;
2. ler o cookie `csrftoken`;
3. enviar esse valor no cabeçalho `X-CSRFToken` ao chamar `POST /entrar/`;
4. após o login, ler novamente `csrftoken`, pois o Django rotaciona o token;
5. usar `credentials: "include"` em toda chamada autenticada;
6. enviar o CSRF rotacionado em `POST`, `PATCH`, `PUT` e `DELETE` autenticados.

O cookie de sessão é `HttpOnly` e não pode ser lido pelo JavaScript. O cookie CSRF é
deliberadamente legível para que o frontend monte o cabeçalho. Ambos usam
`SameSite=Lax`; em produção, sessão e CSRF também usam `Secure`.

Todas as respostas deste módulo usam `Cache-Control: no-store`.

## Integração entre frontend e API

No desenvolvimento, `http://localhost:3000` e `http://127.0.0.1:3000` formam a
allowlist inicial de CORS e de origens confiáveis para CSRF. A resposta inclui
`Access-Control-Allow-Credentials: true` somente quando a origem enviada está
autorizada; não se usa curinga com cookies.

As listas são configuráveis por `CORS_ALLOWED_ORIGINS` e
`CSRF_TRUSTED_ORIGINS`. Produção não herda as origens locais como fallback: os domínios
reais permanecem obrigatórios quando a infraestrutura for definida.

## Preparar CSRF

```http
GET /api/autenticacao/csrf/
```

Resposta `200`:

```json
{
  "estado": "csrf_configurado"
}
```

A resposta cria ou renova o cookie `csrftoken`. O valor não é duplicado no JSON.

## Entrar

```http
POST /api/autenticacao/entrar/
Content-Type: application/json
X-CSRFToken: valor-do-cookie
```

Payload:

```json
{
  "identificador": "maria",
  "senha": "senha-informada-pela-pessoa"
}
```

Nesta versão, `identificador` corresponde a `nome_usuario`. Login por e-mail não é
inferido silenciosamente.

Resposta `200`:

```json
{
  "usuario": {
    "id": 7,
    "nome_usuario": "maria",
    "nome_completo": "Maria Silva",
    "email": "maria@exemplo.com.br"
  },
  "unidades": [
    {
      "id": 1,
      "nome": "Belô Café BH",
      "slug": "bh",
      "papel": "gerente_unidade"
    }
  ]
}
```

Somente vínculos ativos com unidades ativas são retornados. O contexto serve para montar
o seletor do painel, mas cada endpoint administrativo permanece obrigado a revalidar a
autorização no backend.

Credencial incorreta, usuário inexistente ou usuário inativo produzem a mesma resposta
`401`, evitando enumeração de contas:

```json
{
  "erro": {
    "codigo": "CREDENCIAIS_INVALIDAS",
    "mensagem": "Credenciais inválidas."
  }
}
```

O login aceita até cinco tentativas por minuto por endereço IP. A sexta tentativa
responde `429 LIMITE_EXCEDIDO`. A política será ligada a cache compartilhado quando a
infraestrutura externa for construída.

## Consultar sessão

```http
GET /api/autenticacao/sessao/
```

Exige o cookie de sessão e devolve o mesmo contrato de usuário e unidades do login,
recalculado com os vínculos atuais. Sem sessão válida, responde:

```json
{
  "erro": {
    "codigo": "NAO_AUTENTICADO",
    "mensagem": "Autenticação necessária."
  }
}
```

## Sair

```http
POST /api/autenticacao/sair/
X-CSRFToken: valor-rotacionado-apos-login
```

Exige sessão e CSRF. A resposta bem-sucedida é `204` sem corpo e invalida a sessão.

## Erros

| HTTP | Código | Situação |
|---|---|---|
| `400` | `VALIDACAO` | payload ausente ou malformado |
| `401` | `CREDENCIAIS_INVALIDAS` | falha no login |
| `401` | `NAO_AUTENTICADO` | sessão ausente ou expirada |
| `403` | `CSRF_INVALIDO` | token ausente, antigo ou incorreto |
| `403` | `SEM_PERMISSAO` | sessão válida sem autorização para o recurso |
| `429` | `LIMITE_EXCEDIDO` | excesso de tentativas |

Falhas CSRF nunca devolvem a página HTML padrão do Django nem expõem o motivo técnico.
