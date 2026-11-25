# Arquitetura atual do backend

Este documento descreve somente o que existe no código. O desenho amplo recebido está
em [`ARQUITETURA.md`](ARQUITETURA.md) e não deve ser confundido com funcionalidade já
implementada.

## Visão geral

O backend é uma aplicação Django modular. PostgreSQL armazena os dados transacionais e
Redis é o broker do Celery para conciliação de pagamentos, expiração, estorno e WhatsApp.
O módulo `pagamentos` e o contrato público local estão detalhados em
[`PAGAMENTOS.md`](PAGAMENTOS.md), incluindo a ordem dos bloqueios, a auditoria e
os adaptadores falso e PagBank. `execucao` registra tarefas que esgotam os retries.
Em 02/11/2026, a Meta entregou uma saudação na AWS de testes. A instalação na conta
da Belô foi auditada em 10/11 com ambos os adaptadores simulados.
[Contrato do bot](MENSAGENS.md) e [operação](https://github.com/patricteixeira/delivery-belo-docs/blob/main/docs/OPERACAO-WHATSAPP-META-BH.md).

```mermaid
flowchart LR
    Cliente["Cliente HTTP"] --> API["Django e DRF"]
    API --> Saude["Saúde"]
    API --> Contas["Contas"]
    API --> Unidades["Unidades"]
    API --> Cardapio["Cardápio"]
    API --> Pedidos["Pedidos — domínio e API administrativa"]
    API --> Clientes["Clientes — acesso recorrente"]
    API --> Financeiro["Financeiro — agregações"]
    API --> Pagamentos["Pagamentos — PagBank ou simulador"]
    API --> Mensagens["Mensagens — webhook e bot"]
    Saude --> PostgreSQL[("PostgreSQL 16")]
    Contas --> PostgreSQL
    Unidades --> PostgreSQL
    Cardapio --> PostgreSQL
    Pedidos --> PostgreSQL
    Clientes --> PostgreSQL
    Financeiro --> PostgreSQL
    Pagamentos --> PostgreSQL
    Mensagens --> PostgreSQL
    Pagamentos --> Redis[("Redis 7 — broker Celery")]
    Mensagens --> Redis
    Redis --> Worker["Worker / beat"]
    Worker --> Meta["Meta Cloud API"]
```

## Módulos

### `config`

Concentra configuração do Django, URL raiz e interfaces ASGI/WSGI. A rota
`GET /api/saude/` consulta o PostgreSQL com `SELECT 1`. Ela responde `200` quando a
aplicação está saudável e `503` quando o banco está indisponível.

Os settings são separados por ambiente. `producao.py` exige segredo e hosts por
variáveis de ambiente e ativa HTTPS, HSTS e cookies seguros. O admin do Django está
disponível em `/admin/` para operação interna autenticada.

`config.excecoes` normaliza erros do DRF no envelope da API. `config.csrf` substitui a
página HTML de falha CSRF por uma resposta JSON genérica, sem revelar detalhes técnicos.

### `contas`

Define `Usuario`, baseado no contrato de autenticação do Django. O modelo próprio foi
criado antes da primeira migração do projeto e está configurado por
`AUTH_USER_MODEL = "contas.Usuario"`.

Também concentra:

- `autenticacao.py`: autenticação de sessão que diferencia ausência de sessão (`401`)
  de falta de permissão (`403`);
- `servicos.py`: entrada, saída e construção do contexto atual do usuário;
- `serializadores.py`: contratos explícitos de credenciais, usuário e unidades;
- `visoes.py`: bootstrap CSRF e as três operações de sessão;
- `urls.py`: rotas em português sob `/api/autenticacao/`.

O login rotaciona a chave da sessão e o token CSRF, limita tentativas por IP e responde
de forma idêntica para usuário inexistente, senha incorreta ou conta inativa. Apenas
vínculos ativos com unidades ativas entram no contexto. Respostas de autenticação usam
`no-store`. Consulte [`API-AUTENTICACAO.md`](API-AUTENTICACAO.md).

### `unidades`

Define:

- `Unidade`: identidade, ativação, fuso horário e configuração de atendimento;
- `VinculoUsuarioUnidade`: relação entre equipe e unidade;
- `PapelUsuarioUnidade`: `admin_geral`, `gerente_unidade` e `atendente`;
- `ModeloComEscopoDeUnidade`: base abstrata para dados operacionais;
- `GerenciadorComEscopoDeUnidade`: porta obrigatória para consultas isoladas;
- `servicos.py`: resolução pública e administrativa, autorização por papel e validação
  da configuração de entrega;
- `permissoes.py`: vínculo ativo e papéis aceitos declarados por cada view;
- `serializadores.py` e `visoes.py`: contratos público e administrativo de atendimento.

O vínculo entre um usuário e uma unidade é único no banco.

`GET /api/unidades/` lista as casas ativas com endereço, expediente e `aberto_agora`,
ordenadas por nome, para que uma página de entrada apresente todas numa requisição só.

`GET /api/unidades/{slug_unidade}/informacoes/` devolve modos de atendimento, frete,
tempos estimados, endereço, expediente e `aberto_agora`. Identificador de WhatsApp,
ativação interna, timestamps, fuso horário e dados da equipe não atravessam essa
fronteira. O contrato está em [`API-UNIDADES.md`](API-UNIDADES.md).

`aberto_agora` é derivado no servidor por `unidades.servicos.calcular_aberto_agora`, a
partir do expediente e do fuso da própria unidade. O cálculo pertence ao servidor porque
o navegador de quem compra pode estar em qualquer lugar; por isso o fuso não é publicado.
Expediente vazio significa fechada, e não existe pausa manual.

Gerentes e administradores editam endereço e expediente por
`GET/PATCH /api/administracao/unidades/{slug_unidade}/perfil-publico/`, contrato
documentado em
[`API-PERFIL-PUBLICO-ADMINISTRATIVO.md`](API-PERFIL-PUBLICO-ADMINISTRATIVO.md). A rota é
separada da configuração de entrega porque horário e endereço não são configuração de
frete.

Gerentes e administradores também consultam e alteram a configuração viva por
`GET/PATCH /api/administracao/unidades/{slug_unidade}/configuracao-entrega/`. O serviço
valida coerência entre modo, valor e faixas antes de persistir. Pedidos já criados
mantêm os snapshots de frete e estimativa. Consulte
[`API-CONFIGURACAO-ENTREGA-ADMINISTRATIVA.md`](API-CONFIGURACAO-ENTREGA-ADMINISTRATIVA.md).

### `cardapio`

Define:

- `Categoria`: seção editorial ordenada do cardápio;
- `Produto`: item com descrição, preço, imagem, disponibilidade e ordem;
- `GrupoAdicional`: regra de seleção mínima e máxima ligada a um produto;
- `Adicional`: opção com acréscimo monetário ligada a um grupo;
- `servicos.py`: portas de criação, consultas públicas e gestão administrativa que
  aplicam as invariantes;
- `serializadores.py`: contratos público e administrativo do cardápio;
- `visoes.py`: tradução fina entre HTTP e os serviços de domínio;
- `urls_administrativas.py`: leitura integral e CRUD por unidade para o painel.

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

### API administrativa do cardápio

`GET /api/administracao/unidades/{slug_unidade}/cardapio/` devolve inclusive recursos
inativos e indisponíveis. Categorias, produtos, grupos e adicionais possuem coleções
`GET/POST` e detalhes `GET/PATCH/DELETE`. Relações são resolvidas dentro do escopo da
unidade; disponibilidade de produtos e adicionais pode ser alternada por `PATCH`
parcial. Consulte [`API-CARDAPIO-ADMINISTRATIVO.md`](API-CARDAPIO-ADMINISTRATIVO.md).

### `pedidos`

Define:

- `Pedido`: cabeçalho, cliente, atendimento, valores e snapshots de frete/estimativa;
- `ItemPedido`: snapshot do produto, quantidade e observação;
- `AdicionalItemPedido`: snapshot de cada opção escolhida;
- `EventoPedido`: linha do tempo auditável;
- `SequenciaPedido`: contador diário protegido por lock por unidade;
- `servicos.py`: criação transacional, fila FIFO, máquina de estados e autorização;
- `permissoes.py`: vínculo ativo com a unidade em toda rota administrativa;
- `serializadores.py`: cartões operacionais baseados somente em snapshots;
- `visoes.py` e `urls.py`: fila e mutação de estado sob `/api/administracao/`.

O serviço relê o produto no cardápio público da unidade no instante da criação, valida
os grupos de adicionais e persiste todos os snapshots em uma transação. O banco protege
valores não negativos, quantidade positiva, estados e tipos válidos, unicidade da
sequência e a equação `total = subtotal - desconto + taxa_entrega`.

O fluxo de retirada passa por `confirmado -> em_preparo -> pronto -> concluido`;
entrega inclui `saiu_para_entrega` antes de concluir. Aceite e impressão automáticos
têm contratos próprios e impedem antecipar o preparo. As transições bloqueiam a
linha, exigem autorização compatível e
gravam um evento na mesma transação. A confirmação de `criado` continua reservada ao
pagamento online, disponível por conciliação com gateway falso na homologação.
Cancelamento humano pelo painel só alcança pedido `criado` e exige gerente ou
administrador com motivo; a ligação desse endpoint ao contrato assíncrono de estorno
continua posterior.

A API administrativa publica a fila padrão de pedidos `confirmado`, `em_preparo` e
`pronto` e `saiu_para_entrega` em ordem FIFO, com filtro opcional por estado operacional. Os cartões incluem
itens e adicionais de snapshot, evitando releitura do cardápio e requisições por item.
A mutação HTTP reaproveita os serviços transacionais já testados e exige sessão, CSRF e
escopo de unidade. Respostas usam `no-store` por conterem dados pessoais.

Checkout e acompanhamento públicos estão implementados, com códigos opacos e
projeção mínima de dados. O Django Admin permite
consulta, mas bloqueia criação, alteração e exclusão dos registros transacionais. Os
contratos estão em [`DOMINIO-PEDIDOS.md`](DOMINIO-PEDIDOS.md) e
[`API-PEDIDOS-ADMINISTRATIVOS.md`](API-PEDIDOS-ADMINISTRATIVOS.md).

### `pagamentos`, `execucao` e `financeiro`

Pagamento, conciliação e tarefas usam contratos explícitos com `pedidos`. O
PagBank processa Pix e cartão e a homologação aceita o sandbox ou o adaptador
falso. `execucao.TarefaMorta` guarda falhas definitivas.
`financeiro` consulta snapshots com permissão por unidade e trata estornos
separadamente. Ver [pagamentos](PAGAMENTOS.md), [homologação](HOMOLOGACAO.md) e
[financeiro](FINANCEIRO.md).

### `clientes` e `mensagens`

`clientes` oferece acesso opaco por cookie e link de uso único para reaproveitar
os dados no mesmo navegador; não cria conta com senha. `mensagens` guarda contato,
recebimento e envio, preserva o `wa_id` original e processa o webhook fora da view,
no worker. Saudação e avisos são determinísticos, com janela de 24 horas e sem
templates. Códigos de vínculo exigem o aparelho da compra. O canal pode ser falso
ou Meta; o simulador administrativo recusa Meta com 404. Ver [MENSAGENS.md](MENSAGENS.md).

## Isolamento estrutural

Dados operacionais armazenam `unidade_id`. O gerenciador padrão não fornece um conjunto
global: chamar `objetos.all()` lança `ConsultaSemEscopoDeUnidade`.

Os caminhos permitidos são:

- `objetos.por_unidade(unidade)` para operação normal;
- `objetos.sem_escopo()` para usos globais deliberados e auditáveis.

O mecanismo possui testes com duas unidades para catálogo público, gestão de cardápio,
configuração de entrega e pedidos.

## Modelo implementado

O diagrama abaixo representa o núcleo inicial de unidades, cardápio e pedidos;
não é o inventário completo de tabelas. Pagamentos, acesso recorrente e mensagens
têm contratos nos documentos específicos acima.

```mermaid
erDiagram
    USUARIO ||--o{ VINCULO_USUARIO_UNIDADE : possui
    UNIDADE ||--o{ VINCULO_USUARIO_UNIDADE : recebe
    UNIDADE ||--o{ CATEGORIA : possui
    UNIDADE ||--o{ PRODUTO : possui
    UNIDADE ||--o{ GRUPO_ADICIONAL : possui
    UNIDADE ||--o{ ADICIONAL : possui
    UNIDADE ||--o{ PEDIDO : recebe
    UNIDADE ||--o{ SEQUENCIA_PEDIDO : numera
    CATEGORIA ||--o{ PRODUTO : organiza
    PRODUTO ||--o{ GRUPO_ADICIONAL : configura
    GRUPO_ADICIONAL ||--o{ ADICIONAL : oferece
    PEDIDO ||--|{ ITEM_PEDIDO : contem
    PEDIDO ||--o{ EVENTO_PEDIDO : registra
    ITEM_PEDIDO ||--o{ ADICIONAL_ITEM_PEDIDO : inclui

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
    PEDIDO {
        bigint id PK
        bigint unidade_id FK
        string numero
        date data_operacional
        string codigo_publico UK
        string estado
        string tipo_entrega
        string cliente_nome
        string cliente_telefone
        json endereco
        decimal subtotal
        decimal desconto
        decimal taxa_entrega
        decimal total
        smallint tempo_estimado_min
    }
    ITEM_PEDIDO {
        bigint id PK
        bigint pedido_id FK
        bigint produto_id FK
        string nome_snapshot
        decimal preco_unitario_snapshot
        smallint quantidade
    }
    ADICIONAL_ITEM_PEDIDO {
        bigint id PK
        bigint item_id FK
        bigint adicional_id FK
        string nome_snapshot
        decimal acrescimo_preco_snapshot
    }
    EVENTO_PEDIDO {
        bigint id PK
        bigint pedido_id FK
        string tipo
        string de_estado
        string para_estado
    }
    SEQUENCIA_PEDIDO {
        bigint id PK
        bigint unidade_id FK
        date data
        integer ultimo_numero
    }
```

## Fronteiras atuais

- Checkout BH tem integração PagBank. Sandbox, aceite do provedor e liberação do
  checkout no perfil comercial são etapas de lançamento.
- Autenticação, fila administrativa e mutações de pedidos estão implementadas com
  sessão, CSRF e autorização por unidade.
- Checkout de BH e acompanhamento por token estão publicados na homologação.
- Cardápio BH, fotos e administração estão publicados; não reescrever histórico
  financeiro a partir do catálogo atual.
- A Meta entregou uma saudação real em teste anterior. Vínculo, avisos e coexistência
  ainda precisam de aceite na instalação de destino.
- A instalação auditada na AWS da Belô usa o perfil de homologação. Aceites de
  pagamentos, WhatsApp e Epson têm provas distintas.
