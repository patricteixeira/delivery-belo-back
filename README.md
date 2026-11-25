# belocafe-backend

API do sistema de pedidos do Belô Café. Este repositório contém o backend Django e é
desenvolvido de forma independente do frontend.

## Estado atual

**07/11/2026 — atualização do catálogo BH:** dados e fotos do LiveMenu, com os
ajustes operacionais registrados em `procedencia.ajustes_bh_20261107`. A Salada
Belô Fresh voltou por solicitação do responsável. O catálogo contém 123 produtos
e 113 vínculos de foto. A fonte completa está em
`tests/fixtures/livemenu-bh-2026-11-06.json`.

**03/11/2026 — cardápio BH:** 32 produtos excluídos do catálogo versionado e do
cadastro online; BH passa a 119 produtos, SP conserva 164. Os 65 pedidos simulados
da homologação e seus registros vinculados foram apagados por solicitação do
responsável, após backup. Fila, histórico e financeiro foram conferidos zerados.
[Registro da operação](https://github.com/patricteixeira/delivery-belo-docs/blob/main/docs/RETIRADA-CARDAPIO-E-LIMPEZA-PEDIDOS-BH-2026-11-03.md).

**02/11/2026 — homologação BH:** checkout integrado ao frontend com Pix falso;
bot determinístico usando Meta, com uma mensagem real e sua saudação confirmadas
no servidor e no WhatsApp do responsável. Autorização efetiva da conta de mensagens
corrigida sem trocar o token permanente. A logo original foi aplicada ao perfil
do número pela API. Avisos reais dos pedidos e coexistência ainda precisam de
aceite. [Contrato do bot](docs/MENSAGENS.md), [ambiente](docs/HOMOLOGACAO.md) e
[operação transversal](https://github.com/patricteixeira/delivery-belo-docs/blob/main/docs/OPERACAO-WHATSAPP-META-BH.md).

**12/11/2026 — conclusão por WhatsApp:** pedidos vinculados recebem textos próprios
para retirada ou entrega quando a equipe conclui o pedido. A confirmação é
enfileirada após gravar a transição e segue a janela de atendimento de 24 h.
[Contrato do bot](docs/MENSAGENS.md).

Histórico paginado e detalhe de pedidos disponíveis por unidade, com filtro por
criação, estado e número: [contrato e testes](docs/HISTORICO-PEDIDOS.md).

A fundação executável e o núcleo transacional inicial estão prontos:

- ambiente local reproduzível com Docker Compose;
- Django, Django REST Framework, PostgreSQL e Redis;
- endpoint de saúde com verificação real do banco;
- modelo próprio `contas.Usuario`;
- unidades com configurações próprias de retirada, entrega e frete;
- vínculo de usuários com unidades e papéis operacionais;
- autenticação do painel por sessão, com bootstrap CSRF, login, consulta da sessão,
  logout e limite de tentativas;
- integração local do navegador com allowlist CORS/CSRF explícita para o frontend,
  credenciais habilitadas e origens não autorizadas sem cabeçalhos de acesso;
- domínio inicial do cardápio com `Categoria`, `Produto`, `GrupoAdicional` e
  `Adicional`;
- leitura pública do cardápio e do detalhe de produto, isolada por unidade;
- informações públicas de atendimento, frete e estimativas da unidade;
- listagem pública das unidades ativas, com endereço, expediente e estado operacional;
- expediente por dia da semana e `aberto_agora` derivado no fuso da própria unidade;
- configuração administrativa de retirada, entrega, frete e estimativas por unidade;
- gestão administrativa completa do cardápio, incluindo disponibilidade em um clique;
- domínio interno de pedidos com recálculo no servidor, snapshots financeiros,
  numeração diária por unidade, frete e primeiro evento de auditoria;
- máquina de estados operacional com lock transacional, autorização por vínculo e
  eventos para cada mudança;
- fila administrativa FIFO por unidade, com snapshots completos e filtro por estado;
- mutação administrativa protegida por sessão e CSRF, sem confirmação manual de
  pagamento e sem cancelamento que exigiria estorno;
- pedidos e histórico disponíveis no Django Admin somente para consulta, sem alteração
  manual de estado;
- relações entre unidades protegidas pelo serviço e pelos modelos, com preços e limites
  de seleção também garantidos por constraints do banco;
- administração interna para usuários, unidades e cardápio;
- isolamento estrutural de consultas por unidade;
- settings de produção com defaults seguros e segredos obrigatórios;
- lint, formatação, limite de complexidade ciclomática, testes automatizados,
  pre-commit, varredura de segredos e CI.

O checkout de BH integra Pix e cartão à vista pela API de Pedidos do PagBank.
A instalação auditada em 10/11 usava o adaptador falso. Faltam o aceite no sandbox,
a homologação com o PagBank e o teste comercial. O checkout do frontend ainda
depende do perfil de homologação. [Pagamentos](docs/PAGAMENTOS.md) ·
[Publicação e manutenção](docs/DEPLOY.md)

O financeiro administrativo foi implementado em 6 de setembro de 2026: indicadores
por período/unidade, evolução diária, produtos/categorias e comparativo por vínculo,
com estornos separados. Contrato e limites: [`docs/FINANCEIRO.md`](docs/FINANCEIRO.md).

## Decisões de domínio

- Cada unidade possui seu próprio cardápio. Categorias, produtos, preços,
  disponibilidade e adicionais não são compartilhados.
- Dados operacionais exigem unidade explícita na consulta.
- Não existe conta de cliente final com login; dados da compra pertencem ao pedido.
  `clientes` cuida do acesso recorrente pelo navegador e `mensagens.Contato` da
  identidade recebida do WhatsApp, com vínculos explícitos e limitados.
- Código e contratos próprios usam português brasileiro claro. Convenções impostas
  pelo ecossistema permanecem no formato original quando necessário.
- Código de aplicação é desenvolvido com TDD: Red, Green, Refactor.

As decisões vigentes estão em [`docs/DECISOES.md`](docs/DECISOES.md).

## Stack fixada

- Python 3.13
- Django 5.2 LTS e Django REST Framework, com versões fixadas em [requirements/base.txt](requirements/base.txt)
- PostgreSQL 16
- Redis 7
- pytest e pytest-django
- Ruff para lint, formatação e complexidade ciclomática
- pre-commit e detect-secrets para impedir regressões de qualidade e segredos

O Python da aplicação roda no contêiner. Não é necessário instalar dependências Python
no Windows.

## Início rápido

Pré-requisitos: Docker Desktop com Docker Compose e Python 3.13 ou superior no host
(somente biblioteca padrão para gerar os segredos; dependências da API ficam no Docker).

```bash
python scripts/preparar_ambiente_local.py
docker compose up -d --wait banco redis
docker compose run --rm --build provisionar
docker compose run --rm api python manage.py migrate
docker compose up -d api worker beat
```

A API fica disponível em `http://localhost:8000`, publicada apenas em `127.0.0.1`.
Instalações existentes devem seguir a
[rotação sem apagar o volume](docs/SEGREDOS-LOCAIS.md#rotacao-de-uma-instalacao-existente).

### Cardápio das casas

`cardapio/dados/cardapio_belo_cafe.json` guarda o catálogo de cada casa, baseado no
cardápio publicado, com nome, preço, descrição, ordem e grupos de adicionais. As
retiradas solicitadas para o delivery de BH estão registradas em
`procedencia.retirada_bh`; os demais itens conservam os dados da origem. O comando
aplica esse arquivo às unidades `bh` e `sp`:

```bash
docker compose exec api python manage.py semear_cardapio --simular   # mostra o que mudaria
docker compose exec api python manage.py semear_cardapio             # aplica
docker compose exec api python manage.py semear_cardapio --unidade bh
```

A semeadura **reconcilia**: o que está no arquivo passa a existir na unidade e o que
saiu dele é removido. Rodar duas vezes seguidas não muda nada. Pedidos antigos não se
perdem — `ItemPedido` guarda nome e preço em snapshot (ADR-002) e aponta para o produto
com `SET_NULL`.

As fotos vivem no frontend, em `public/cardapio/<unidade>/<produto>.webp`;
`Produto.chave_foto` guarda só a chave relativa (`bh/espresso.webp`).

### Perfil público das casas

`unidades/dados/casas_belo_cafe.json` guarda nome e endereço das casas. O endereço é o
publicado; o nome é a designação delas no projeto — Savassi e Jardins —, que não é o
bairro do endereço nem o rótulo do LiveMenu (D-023). O comando corrige as unidades
existentes:

```bash
docker compose exec api python manage.py semear_unidades --simular
docker compose exec api python manage.py semear_unidades
```

**Não toca no expediente**, que é operação da casa e vive no painel (D-019). O endereço
passa por `unidades.servicos.alterar_perfil_publico`, então a validação é a mesma da
API administrativa. Numa base nova, crie as unidades antes: o comando corrige, não cria.

### Verificação de saúde

```http
GET /api/saude/
```

Resposta saudável:

```json
{
  "estado": "ok",
  "banco_dados": true
}
```

Se o banco não responder, a rota devolve HTTP `503`:

```json
{
  "estado": "indisponivel",
  "banco_dados": false
}
```

### Cardápio público

```http
GET /api/unidades/{slug_unidade}/cardapio/
GET /api/unidades/{slug_unidade}/produtos/{produto_id}/
```

As rotas são públicas, mas retornam somente unidades, categorias, produtos e adicionais
publicáveis. O contrato completo está em
[`docs/API-CARDAPIO.md`](docs/API-CARDAPIO.md).

### Unidades públicas

```http
GET /api/unidades/
GET /api/unidades/{slug_unidade}/informacoes/
```

A listagem devolve as casas ativas com endereço, expediente e `aberto_agora`. O detalhe
acrescenta retirada, entrega, frete e tempos estimados, sem expor identificadores
operacionais nem o fuso horário. Consulte [`docs/API-UNIDADES.md`](docs/API-UNIDADES.md).

O estado operacional vem só do expediente: não existe pausa manual, e expediente vazio
significa fechada. A edição fica em
[`docs/API-PERFIL-PUBLICO-ADMINISTRATIVO.md`](docs/API-PERFIL-PUBLICO-ADMINISTRATIVO.md).

### Autenticação do painel

```http
GET  /api/autenticacao/csrf/
POST /api/autenticacao/entrar/
GET  /api/autenticacao/sessao/
POST /api/autenticacao/sair/
```

O painel usa sessão do Django e CSRF real. Não existe JWT ou token de autenticação no
armazenamento do navegador. O fluxo completo está em
[`docs/API-AUTENTICACAO.md`](docs/API-AUTENTICACAO.md).

### Fila administrativa de pedidos

```http
GET   /api/administracao/unidades/{slug_unidade}/pedidos/
PATCH /api/administracao/unidades/{slug_unidade}/pedidos/{pedido_id}/estado/
```

A fila padrão traz `confirmado`, `em_preparo` e `pronto` em ordem FIFO. Ambas as rotas
revalidam o vínculo com a unidade; a mutação exige CSRF e respeita a máquina de estados.
Consulte
[`docs/API-PEDIDOS-ADMINISTRATIVOS.md`](docs/API-PEDIDOS-ADMINISTRATIVOS.md).

### Configuração administrativa de entrega

```http
GET   /api/administracao/unidades/{slug_unidade}/configuracao-entrega/
PATCH /api/administracao/unidades/{slug_unidade}/configuracao-entrega/
```

Gerentes e administradores podem configurar modos de atendimento, frete fixo, grátis ou
por faixa e tempos estimados. O contrato completo está em
[`docs/API-CONFIGURACAO-ENTREGA-ADMINISTRATIVA.md`](docs/API-CONFIGURACAO-ENTREGA-ADMINISTRATIVA.md).

### Cardápio administrativo

```http
GET  /api/administracao/unidades/{slug_unidade}/cardapio/
CRUD /api/administracao/unidades/{slug_unidade}/categorias/
CRUD /api/administracao/unidades/{slug_unidade}/produtos/
CRUD /api/administracao/unidades/{slug_unidade}/grupos-adicionais/
CRUD /api/administracao/unidades/{slug_unidade}/adicionais/
```

Gerentes e administradores consultam inclusive itens ocultos, mantêm todas as relações
do cardápio e alternam disponibilidade com `PATCH` parcial. Consulte
[`docs/API-CARDAPIO-ADMINISTRATIVO.md`](docs/API-CARDAPIO-ADMINISTRATIVO.md).

## Desenvolvimento por TDD

Para cada comportamento:

1. escreva o teste e confirme que ele falha pelo motivo esperado;
2. escreva apenas o código necessário para fazê-lo passar;
3. refatore mantendo a suíte verde;
4. atualize a documentação afetada.

Comandos de validação:

```bash
docker compose run --rm -e DJANGO_SETTINGS_MODULE=config.settings.teste api pytest
docker compose run --rm api ruff check .
docker compose run --rm api ruff format --check .
docker compose run --rm api python manage.py makemigrations --check --dry-run
docker compose run --rm api python manage.py check
```

O mesmo conjunto básico de verificações pode ser executado antes de cada commit:

```bash
docker compose run --rm api pre-commit run --all-files
```

Para formatar o código:

```bash
docker compose run --rm api ruff format .
```

## Isolamento por unidade

Modelos operacionais herdam de `ModeloComEscopoDeUnidade`. A consulta normal exige uma
unidade:

```python
categorias = Categoria.objetos.por_unidade(unidade)
```

Isto é proibido e lança `ConsultaSemEscopoDeUnidade`:

```python
Categoria.objetos.all()
```

Consultas deliberadamente globais usam `sem_escopo()` e devem ficar restritas a
administração, relatórios comparativos, migrações de dados e testes controlados.

## Estrutura atual

```text
cardapio/               Domínio, serviços, serializadores e visões do cardápio
cardapio/dados/         Cardápio publicado das casas, copiado como dado versionado
cardapio/semeadura.py   Reconciliação do cardápio de uma unidade com esse arquivo
config/                 URLs, ASGI/WSGI e settings por ambiente
contas/                 Usuario, sessão, CSRF e contratos de autenticação
pedidos/                Núcleo transacional, snapshots, sequência e auditoria
unidades/               Unidade, vínculos, papéis e escopo estrutural
unidades/dados/         Perfil público das casas, copiado como dado versionado
unidades/semeadura.py   Correção de nome e endereço a partir desse arquivo
tests/                  Testes de comportamento e arquitetura
docs/                   Decisões, arquitetura atual e referências recebidas
.github/workflows/      Integração contínua
compose.yaml            Ambiente local
Dockerfile              Imagem da API
requirements/           Dependências de execução e desenvolvimento separadas
requirements.txt        Entrada compatível para o ambiente de desenvolvimento
pyproject.toml           pytest e Ruff
```

## Variáveis de ambiente

Use [`.env.example`](.env.example) como referência. Nunca versionar `.env`, tokens,
senhas reais ou chaves de produção.

| Variável | Finalidade |
|---|---|
| `DJANGO_SETTINGS_MODULE` | módulo de configuração do ambiente |
| `SECRET_KEY` | chave criptográfica do Django |
| `DEBUG` | diagnóstico detalhado apenas no desenvolvimento |
| `ALLOWED_HOSTS` | hosts aceitos pela aplicação |
| `CORS_ALLOWED_ORIGINS` | origens exatas autorizadas a consumir a API no navegador |
| `CSRF_TRUSTED_ORIGINS` | origens exatas aceitas nas mutações protegidas por CSRF |
| `DATABASE_URL` | conexão PostgreSQL |
| `POSTGRES_PASSWORD` | senha local da conta restrita `belocafe_aplicacao` |
| `ARQUIVO_SENHA_POSTGRES_ADMIN` | caminho externo do segredo administrativo local |
| `REDIS_URL` | conexão Redis usada pelo broker Celery |
| `GATEWAY_PIX` | `falso` exclusivamente em desenvolvimento/teste |
| `PIX_TTL_SEGUNDOS` | duração do Pix, padrão 1800 segundos |
| `SEGREDO_WEBHOOK_PAGAMENTOS` | segredo de assinatura do webhook |

Em produção, `SECRET_KEY` e `ALLOWED_HOSTS` são obrigatórios. As allowlists de CORS e
CSRF não recebem fallback local nesse ambiente e devem ser configuradas com as origens
reais. A configuração também ativa redirecionamento HTTPS, HSTS e cookies seguros.
Nenhum valor de produção deve ser copiado para arquivos versionados.

Desenvolvimento também exige segredos privados: o gerador cria valores aleatórios
por instalação e não os imprime. A senha administrativa fica fora do repositório e
dos contêineres da aplicação. Operação e testes de privilégios estão em
[`docs/SEGREDOS-LOCAIS.md`](docs/SEGREDOS-LOCAIS.md).

## Documentação

| Documento | Conteúdo |
|---|---|
| [`AGENTS.md`](AGENTS.md) | regras de trabalho deste repositório |
| [`docs/DECISOES.md`](docs/DECISOES.md) | decisões vigentes e precedência documental |
| [`docs/ARQUITETURA-ATUAL.md`](docs/ARQUITETURA-ATUAL.md) | arquitetura que já existe no código |
| [`docs/API-CARDAPIO.md`](docs/API-CARDAPIO.md) | contrato público de leitura do cardápio |
| [`docs/API-UNIDADES.md`](docs/API-UNIDADES.md) | contrato público de atendimento da unidade |
| [`docs/API-AUTENTICACAO.md`](docs/API-AUTENTICACAO.md) | sessão, CSRF, login e logout do painel |
| [`docs/API-PEDIDOS-ADMINISTRATIVOS.md`](docs/API-PEDIDOS-ADMINISTRATIVOS.md) | fila, autorização e transições do painel |
| [`docs/API-CONFIGURACAO-ENTREGA-ADMINISTRATIVA.md`](docs/API-CONFIGURACAO-ENTREGA-ADMINISTRATIVA.md) | atendimento, frete e estimativas no painel |
| [`docs/API-CARDAPIO-ADMINISTRATIVO.md`](docs/API-CARDAPIO-ADMINISTRATIVO.md) | leitura integral e CRUD do cardápio no painel |
| [`docs/DOMINIO-PEDIDOS.md`](docs/DOMINIO-PEDIDOS.md) | serviço transacional e invariantes dos pedidos |
| [`docs/PAGAMENTOS.md`](docs/PAGAMENTOS.md) | contrato Pix local, conciliação, webhook, tarefas e bloqueio de produção |
| [`docs/PRODUCAO-AUTOMATICA.md`](docs/PRODUCAO-AUTOMATICA.md) | preparo automático, aceite manual configurável e fila durável da cozinha |
| [`docs/DESENVOLVIMENTO.md`](docs/DESENVOLVIMENTO.md) | fluxo local, TDD, migrações e qualidade |
| [`docs/ARQUITETURA.md`](docs/ARQUITETURA.md) | desenho original recebido; contém fases futuras |
| [`docs/SEGURANCA.md`](docs/SEGURANCA.md) | requisitos de segurança e itens futuros |
| [`docs/DEPLOY.md`](docs/DEPLOY.md) | referência futura; infraestrutura externa foi adiada |
| [`docs/referencias/cardapios/CARDAPIO-BH.md`](docs/referencias/cardapios/CARDAPIO-BH.md) | fonte e pontos de observação do cardápio de BH |

## Próximos incrementos

1. conferir o histórico paginado já implementado com o uso da equipe da loja;
2. transcrever o cardápio de BH após resolver os pontos de observação com a
   proprietária;
3. definir checkout e serviços externos somente nas fases específicas.

O domínio de pagamento da Fase 5 está implementado localmente. A integração com
provedor real, o frontend de checkout e o cancelamento com estorno pelo painel
permanecem posteriores; veja `docs/PAGAMENTOS.md`.

## Atualização de BH em setembro de 2026

A conferência e as correções do LiveMenu estão em [ATUALIZACAO-LIVEMENU-BH.md](docs/ATUALIZACAO-LIVEMENU-BH.md). A carga é exclusiva de BH, com metadados, treze fotos atualizadas no frontend e proteção de venda avulsa.
