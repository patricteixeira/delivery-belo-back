# Arquitetura atual do backend

Este documento descreve somente o que existe no código. O desenho amplo recebido está
em [`ARQUITETURA.md`](ARQUITETURA.md) e não deve ser confundido com funcionalidade já
implementada.

## Visão geral

O backend é uma aplicação Django modular. PostgreSQL armazena os dados transacionais e
Redis já compõe o ambiente local, embora filas e cache ainda não tenham consumidores.

```mermaid
flowchart LR
    Cliente["Cliente HTTP"] --> API["Django e DRF"]
    API --> Saude["Saúde"]
    API --> Contas["Contas"]
    API --> Unidades["Unidades"]
    API --> Cardapio["Cardápio"]
    Saude --> PostgreSQL[("PostgreSQL 16")]
    Contas --> PostgreSQL
    Unidades --> PostgreSQL
    Cardapio --> PostgreSQL
    Redis[("Redis 7 — reservado")]
```

## Módulos

### `config`

Concentra configuração do Django, URL raiz e interfaces ASGI/WSGI. A rota
`GET /api/saude/` consulta o PostgreSQL com `SELECT 1`. Ela responde `200` quando a
aplicação está saudável e `503` quando o banco está indisponível.

### `contas`

Define `Usuario`, baseado no contrato de autenticação do Django. O modelo próprio foi
criado antes da primeira migração do projeto e está configurado por
`AUTH_USER_MODEL = "contas.Usuario"`.

### `unidades`

Define:

- `Unidade`: identidade, ativação, fuso horário e configuração de atendimento;
- `VinculoUsuarioUnidade`: relação entre equipe e unidade;
- `PapelUsuarioUnidade`: `admin_geral`, `gerente_unidade` e `atendente`;
- `ModeloComEscopoDeUnidade`: base abstrata para dados operacionais;
- `GerenciadorComEscopoDeUnidade`: porta obrigatória para consultas isoladas.

O vínculo entre um usuário e uma unidade é único no banco.

### `cardapio`

Define `Categoria`, primeira entidade do cardápio. A categoria pertence diretamente a
uma unidade. O mesmo nome pode existir em unidades diferentes; dentro da mesma unidade,
o nome é único.

Não existe catálogo compartilhado nem entidade intermediária de produto por unidade.

## Isolamento estrutural

Dados operacionais armazenam `unidade_id`. O gerenciador padrão não fornece um conjunto
global: chamar `objetos.all()` lança `ConsultaSemEscopoDeUnidade`.

Os caminhos permitidos são:

- `objetos.por_unidade(unidade)` para operação normal;
- `objetos.sem_escopo()` para usos globais deliberados e auditáveis.

O mecanismo já possui teste com duas unidades e categorias distintas.

## Modelo implementado

```mermaid
erDiagram
    USUARIO ||--o{ VINCULO_USUARIO_UNIDADE : possui
    UNIDADE ||--o{ VINCULO_USUARIO_UNIDADE : recebe
    UNIDADE ||--o{ CATEGORIA : possui

    USUARIO {
        bigint id PK
        string username
    }
    UNIDADE {
        bigint id PK
        string nome
        string slug UK
        boolean ativo
        string fuso_horario
        string identificador_whatsapp
        boolean aceita_retirada
        boolean aceita_entrega
        string modo_frete
        decimal valor_frete
        json faixas_frete
        smallint tempo_estimado_retirada_min
        smallint tempo_estimado_entrega_min
    }
    VINCULO_USUARIO_UNIDADE {
        bigint usuario_id FK
        bigint unidade_id FK
        string papel
        boolean ativo
    }
    CATEGORIA {
        bigint id PK
        bigint unidade_id FK
        string nome
        smallint ordem
        boolean ativo
    }
```

## Fronteiras atuais

- Pagamento não está modelado nem integrado.
- Não há endpoint público de cardápio ainda.
- Produtos, grupos de adicionais e adicionais ainda não existem.
- Pedidos, painel, mensagens, promoções e relatórios pertencem a incrementos futuros.
- Infraestrutura externa e publicação permanecem adiadas.
