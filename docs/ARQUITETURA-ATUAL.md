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

Os settings são separados por ambiente. `producao.py` exige segredo e hosts por
variáveis de ambiente e ativa HTTPS, HSTS e cookies seguros. O admin do Django está
disponível em `/admin/` para operação interna autenticada.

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
- `GerenciadorComEscopoDeUnidade`: porta obrigatória para consultas isoladas;
- `servicos.py`: resolução reutilizável de unidade pública ativa;
- `serializadores.py` e `visoes.py`: contrato público de atendimento.

O vínculo entre um usuário e uma unidade é único no banco.

`GET /api/unidades/{slug_unidade}/informacoes/` devolve modos de atendimento, frete e
tempos estimados. Identificador de WhatsApp, ativação interna, timestamps e dados da
equipe não atravessam essa fronteira. O contrato está em
[`API-UNIDADES.md`](API-UNIDADES.md).

### `cardapio`

Define:

- `Categoria`: seção editorial ordenada do cardápio;
- `Produto`: item com descrição, preço, imagem, disponibilidade e ordem;
- `GrupoAdicional`: regra de seleção mínima e máxima ligada a um produto;
- `Adicional`: opção com acréscimo monetário ligada a um grupo;
- `servicos.py`: portas de criação e consultas públicas que aplicam as invariantes;
- `serializadores.py`: contratos de saída do cardápio público;
- `visoes.py`: tradução fina entre HTTP e os serviços de domínio.

Todas as entidades pertencem diretamente a uma unidade. As relações internas são
validadas para impedir que categoria, produto, grupo ou adicional atravessem a fronteira
da unidade. Preços negativos e limites de escolha incoerentes também são recusados pela
aplicação e por constraints do banco.

Não existe catálogo compartilhado nem entidade intermediária de produto por unidade.

### API pública do cardápio

As rotas implementadas são:

- `GET /api/unidades/{slug_unidade}/cardapio/`;
- `GET /api/unidades/{slug_unidade}/produtos/{produto_id}/`.

Os serviços exigem unidade ativa e constroem consultas já isoladas. Categorias vazias,
itens inativos ou indisponíveis, adicionais indisponíveis e produtos com grupos
obrigatórios inviáveis não atravessam a fronteira pública. O contrato de resposta está
em [`API-CARDAPIO.md`](API-CARDAPIO.md).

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
    UNIDADE ||--o{ PRODUTO : possui
    UNIDADE ||--o{ GRUPO_ADICIONAL : possui
    UNIDADE ||--o{ ADICIONAL : possui
    CATEGORIA ||--o{ PRODUTO : organiza
    PRODUTO ||--o{ GRUPO_ADICIONAL : configura
    GRUPO_ADICIONAL ||--o{ ADICIONAL : oferece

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
    PRODUTO {
        bigint id PK
        bigint unidade_id FK
        bigint categoria_id FK
        string nome
        decimal preco
        smallint ordem
        boolean ativo
        boolean disponivel
    }
    GRUPO_ADICIONAL {
        bigint id PK
        bigint unidade_id FK
        bigint produto_id FK
        string nome
        smallint minimo_escolhas
        smallint maximo_escolhas
    }
    ADICIONAL {
        bigint id PK
        bigint unidade_id FK
        bigint grupo_id FK
        string nome
        decimal acrescimo_preco
        boolean disponivel
    }
```

## Fronteiras atuais

- Pagamento não está modelado nem integrado.
- O arquivo original do cardápio de BH foi preservado como referência; itens ambíguos
  aguardam confirmação antes da carga, sem inferência de conteúdo.
- Pedidos, painel, mensagens, promoções e relatórios pertencem a incrementos futuros.
- Infraestrutura externa e publicação permanecem adiadas.
