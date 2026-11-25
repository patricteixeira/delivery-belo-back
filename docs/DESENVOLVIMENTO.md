# Desenvolvimento do backend

## Ambiente local

Todo o ambiente roda em Docker Compose. A API usa Python 3.13, o banco usa PostgreSQL 16
e o serviço Redis usa a versão 7.

```bash
python scripts/preparar_ambiente_local.py
docker compose up -d --wait banco redis
docker compose run --rm --build provisionar
docker compose run --rm api python manage.py migrate
docker compose up -d api worker beat
```

O volume `dados_postgres` preserva o banco entre reinicializações dos contêineres.

O worker precisa ser reiniciado após alterar seu código. A configuração do pytest força
`config.settings.teste` mesmo dentro da API, para que tarefas de teste não sejam enviadas
ao Redis do desenvolvimento. Operação e limites em [`PAGAMENTOS.md`](PAGAMENTOS.md).

O frontend local pode consumir a API diretamente de `http://localhost:3000` ou
`http://127.0.0.1:3000`. O Compose publica essas duas origens nas allowlists de CORS e
CSRF; o navegador deve usar a mesma família de host para frontend e API, evitando
misturar `localhost` e `127.0.0.1` durante o teste de cookies. Outras origens locais
exigem ajuste explícito em `CORS_ALLOWED_ORIGINS` e `CSRF_TRUSTED_ORIGINS`.

As dependências comuns de execução ficam em `requirements/base.txt`. Ferramentas de
teste e qualidade ficam em `requirements/desenvolvimento.txt`; `requirements.txt`
aponta para esse conjunto por compatibilidade com ferramentas locais. A imagem de
desenvolvimento também inclui Git, necessário para o pre-commit; uma imagem construída
com `ARQUIVO_REQUIREMENTS=requirements/base.txt` não instala essa ferramenta.

## TDD obrigatório

O ciclo de cada comportamento é:

1. **Red:** escrever um teste de comportamento e observar a falha esperada;
2. **Green:** implementar o mínimo necessário para passar;
3. **Refactor:** melhorar nomes e estrutura com toda a suíte verde.

Uma correção de bug começa pelo teste que reproduz o erro. Testes devem verificar
contratos observáveis e invariantes, sem acoplar-se a detalhes internos desnecessários.

## Comandos

Executar toda a suíte:

```bash
docker compose run --rm -e DJANGO_SETTINGS_MODULE=config.settings.teste api pytest
```

Executar um arquivo ou teste específico:

```bash
docker compose run --rm -e DJANGO_SETTINGS_MODULE=config.settings.teste api \
  pytest tests/test_unidades.py
docker compose run --rm -e DJANGO_SETTINGS_MODULE=config.settings.teste api \
  pytest tests/test_saude.py::test_informa_que_aplicacao_e_banco_estao_saudaveis
```

Validar qualidade e configuração:

```bash
docker compose run --rm api ruff check .
docker compose run --rm api ruff format --check .
docker compose run --rm api python manage.py makemigrations --check --dry-run
docker compose run --rm api python manage.py check
```

Executar todos os ganchos de qualidade e segurança:

```bash
docker compose run --rm api pre-commit run --all-files
```

Para quem utiliza um ambiente Python local, o gancho também pode ser instalado no Git:

```bash
pre-commit install
```

## Migrações

Depois de um teste falho exigir mudança persistente:

```bash
docker compose run --rm api python manage.py makemigrations
docker compose run --rm api python manage.py migrate
```

Migrações geradas são versionadas. Antes do commit, `makemigrations --check --dry-run`
deve informar que não há mudanças pendentes.

## Linguagem e legibilidade

- Domínio, módulos, classes, funções, variáveis, campos, payloads e rotas próprias usam
  português brasileiro claro.
- Identificadores usam ASCII, sem acentos ou cedilha.
- Comentários, mensagens e documentação usam acentuação correta em UTF-8.
- Termos impostos por Python, Django, DRF, SQL e protocolos externos permanecem no
  formato convencional quando a tradução prejudicar a integração.
- Comentários explicam decisões e restrições; não repetem literalmente o código.

## Qualidade

Ruff aplica lint e formatação. A regra `C901` limita a complexidade ciclomática a 10.
Arquivos de migração têm exceções somente para características do código gerado pelo
Django; o código de aplicação continua sujeito à análise completa configurada.

O `detect-secrets` compara o repositório com `.secrets.baseline`. O baseline registra
somente falsos positivos revisados e nunca autoriza um segredo real. A CI repete
pre-commit, verificação de migrações, checks do Django e toda a suíte contra PostgreSQL.

## Configuração de produção

O módulo `config.settings.producao` não possui fallback para `SECRET_KEY` nem para
`ALLOWED_HOSTS`. As allowlists de CORS e CSRF também começam vazias em produção. A
validação de deploy pode ser executada com valores efêmeros de teste; credenciais reais
permanecem exclusivamente no ambiente da plataforma de produção.

## Definição de concluído

Um incremento está pronto quando:

- o teste falhou antes da implementação pelo motivo correto;
- toda a suíte passa;
- lint, formatação, migrações e `manage.py check` passam;
- nomes e contratos permanecem coerentes em português;
- não há segredo versionado;
- README e documentação afetada foram atualizados;
- o commit representa uma unidade funcional validada.
