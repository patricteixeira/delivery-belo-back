# belocafe-backend

API do sistema de pedidos do Belô Café. Este repositório contém o backend Django e é
desenvolvido de forma independente do frontend.

## Estado atual

A fundação executável está pronta:

- ambiente local reproduzível com Docker Compose;
- Django, Django REST Framework, PostgreSQL e Redis;
- endpoint de saúde com verificação real do banco;
- modelo próprio `contas.Usuario`;
- unidades com configurações próprias de retirada, entrega e frete;
- vínculo de usuários com unidades e papéis operacionais;
- primeira entidade do cardápio (`cardapio.Categoria`);
- isolamento estrutural de consultas por unidade;
- lint, formatação, limite de complexidade ciclomática e testes automatizados.

Pagamento não faz parte desta etapa. Quando for implementado, será exclusivamente
online. Não existe pagamento na retirada, na entrega ou confirmação manual.

## Decisões de domínio

- Cada unidade possui seu próprio cardápio. Categorias, produtos, preços,
  disponibilidade e adicionais não são compartilhados.
- Dados operacionais exigem unidade explícita na consulta.
- Não existe cadastro de cliente final nesta fase da arquitetura; dados do comprador
  pertencerão ao pedido.
- Código e contratos próprios usam português brasileiro claro. Convenções impostas
  pelo ecossistema permanecem no formato original quando necessário.
- Código de aplicação é desenvolvido com TDD: Red, Green, Refactor.

As decisões vigentes estão em [`docs/DECISOES.md`](docs/DECISOES.md).

## Stack fixada

- Python 3.13
- Django 5.2.16 LTS
- Django REST Framework 3.17.1
- PostgreSQL 16
- Redis 7
- pytest e pytest-django
- Ruff para lint, formatação e complexidade ciclomática

O Python da aplicação roda no contêiner. Não é necessário instalar dependências Python
no Windows.

## Início rápido

Pré-requisito: Docker Desktop com Docker Compose.

```bash
docker compose up -d banco redis
docker compose run --rm api python manage.py migrate
docker compose up api
```

A API fica disponível em `http://localhost:8000`.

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

## Desenvolvimento por TDD

Para cada comportamento:

1. escreva o teste e confirme que ele falha pelo motivo esperado;
2. escreva apenas o código necessário para fazê-lo passar;
3. refatore mantendo a suíte verde;
4. atualize a documentação afetada.

Comandos de validação:

```bash
docker compose run --rm api pytest
docker compose run --rm api ruff check .
docker compose run --rm api ruff format --check .
docker compose run --rm api python manage.py makemigrations --check --dry-run
docker compose run --rm api python manage.py check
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
cardapio/               Categoria e próximas entidades de cardápio
config/                 URLs, ASGI/WSGI e settings por ambiente
contas/                 Usuario próprio
unidades/               Unidade, vínculos, papéis e escopo estrutural
tests/                  Testes de comportamento e arquitetura
docs/                   Decisões, arquitetura atual e referências recebidas
compose.yaml            Ambiente local
Dockerfile              Imagem da API
requirements.txt        Dependências fixadas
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
| `DATABASE_URL` | conexão PostgreSQL |
| `REDIS_URL` | conexão Redis para uso futuro de filas e cache |

## Documentação

| Documento | Conteúdo |
|---|---|
| [`AGENTS.md`](AGENTS.md) | regras de trabalho deste repositório |
| [`docs/DECISOES.md`](docs/DECISOES.md) | decisões vigentes e precedência documental |
| [`docs/ARQUITETURA-ATUAL.md`](docs/ARQUITETURA-ATUAL.md) | arquitetura que já existe no código |
| [`docs/DESENVOLVIMENTO.md`](docs/DESENVOLVIMENTO.md) | fluxo local, TDD, migrações e qualidade |
| [`docs/ARQUITETURA.md`](docs/ARQUITETURA.md) | desenho original recebido; contém fases futuras |
| [`docs/SEGURANCA.md`](docs/SEGURANCA.md) | requisitos de segurança e itens futuros |
| [`docs/DEPLOY.md`](docs/DEPLOY.md) | referência futura; infraestrutura externa foi adiada |

## Próximos incrementos

1. completar o cardápio independente por unidade;
2. expor leitura pública do cardápio;
3. construir pedidos e seus snapshots financeiros;
4. construir painel e autenticação operacional;
5. integrar serviços externos somente nas fases específicas.

Integração de pagamento permanece fora desses incrementos iniciais.
