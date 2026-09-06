# Segredos e provisionamento local

## Escopo

Correção dos achados S01 e S02 da auditoria local: senha pública do PostgreSQL usada
por uma conta administrativa e segredo público de assinatura do webhook. Esta
correção não implementa provedor de pagamentos real; produção continua bloqueada.

`SECRET_KEY`, `SEGREDO_WEBHOOK_PAGAMENTOS` e a senha da aplicação são obrigatórios.
O desenvolvimento recusa valores conhecidos de demonstração, vazios e segredos com
menos de 32 caracteres. O gerador usa `secrets.token_urlsafe(48)` para cada valor.
`config.settings.teste` é o único ambiente com segredos determinísticos.

## Primeira instalação

Com Python 3.13+ e Docker Desktop, execute na raiz deste repositório:

```sh
python scripts/preparar_ambiente_local.py
docker compose up -d --wait banco redis
docker compose run --rm --build provisionar
docker compose run --rm api python manage.py migrate --noinput
docker compose up -d --build api worker beat
```

O gerador usa somente a biblioteca padrão. Não copie `.env.example`: ele documenta
as variáveis e deixa segredos em branco, recusados na inicialização. Sem `.env`,
`docker compose config --quiet` e os comandos de inicialização falham explicitamente.
Reexecutar o gerador preserva uma configuração válida; `--rotacionar` troca os quatro
segredos, preservando as outras variáveis existentes.

O `.env` ignorado pelo Git contém as credenciais **da aplicação**. A senha
administrativa fica em `~/.belo-cafe/<identificador-do-projeto>/postgres_admin`, fora
do repositório. O arquivo é entregue como Docker secret apenas ao banco e ao serviço
de manutenção. Nem API, nem worker, nem beat recebem esse arquivo ou o socket do
PostgreSQL. `.env` e suas variantes também são excluídos do contexto de build.

O gerador aplica permissões 0600 aos arquivos e 0700 ao diretório novo quando o
sistema suporta modos POSIX; no Windows, a proteção depende também das ACLs herdadas
da pasta do usuário. Não compartilhe o `.env`, o diretório externo ou dumps do banco.
Uma mudança do caminho do projeto exige verificar o caminho externo configurado.

## Rotacao de uma instalacao existente

Faça a operação sem escrita concorrente de API, worker ou beat. Salve primeiro um
backup em diretório privado fora do repositório, usando `pg_dump -Fc` e `docker compose
cp`. O procedimento mantém o volume `dados_postgres`; **não use `down -v`**.

```sh
docker compose stop api worker beat
python scripts/preparar_ambiente_local.py --rotacionar
docker compose up -d --wait banco redis
docker compose run --rm --build provisionar
docker compose run --rm api python manage.py migrate --noinput
docker compose up -d --build api worker beat
```

Se o Compose novo ainda não conseguir ler uma configuração antiga, pare os três
contêineres da aplicação pelo Docker Desktop antes de gerar os segredos. Reinicie-os
somente depois do provisionamento bem-sucedido. Em caso de erro, mantenha-os parados,
corrija a causa e reexecute `provisionar`, sem gerar outra rodada de segredos.

O provisionamento usa o socket local administrativo do PostgreSQL, que mantém a
autenticação `trust` local da imagem oficial. Esse socket fica em um volume separado,
montado apenas no banco e no serviço de manutenção. O acesso TCP continua exigindo
senha. Quem controla o Docker já controla esse ambiente; este procedimento separa as
capacidades dos contêineres da aplicação, não protege contra o administrador do host.

A senha do bootstrap é alterada dentro do PostgreSQL: mudar somente o Compose não
altera um volume inicializado. O SQL recebe verificadores SCRAM-SHA-256 produzidos
pelo libpq, evitando senha em texto puro nas instruções SQL. API, worker e beat passam
a usar `belocafe_aplicacao`, com a mesma configuração compartilhada no Compose.

A conta da aplicação não pode criar bancos ou papéis, ler verificadores de senhas,
replicar ou contornar RLS. Ela possui os objetos da aplicação no schema `public` e
pode criar/alterar tabelas para as migrações Django. Objetos de extensões não são
transferidos. Vínculos anteriores da conta com outros papéis são revogados.

A rotação da chave Django invalida sessões existentes. Refaça o login no painel.
A assinatura antiga do webhook deixa de ser válida assim que os serviços reiniciam.
O produtor local do webhook deve ler o novo segredo do ambiente, sem copiá-lo para
código ou comandos versionados.

## Testes e verificação

O provisionamento cria `test_belocafe` com a aplicação como dona. O Compose define
`PYTEST_ADDOPTS=--reuse-db`, permitindo executar a suíte sem conceder `CREATEDB`.
Não use `--create-db` com a conta restrita. Para reconstruir apenas esse banco de
testes, pare os testes, remova `test_belocafe` pela conta administrativa e reexecute
`provisionar`; nunca remova `belocafe` ou o volume de dados para isso.

```sh
docker compose exec -T api python -m pytest -q
docker compose run --rm --no-deps -e PROVISIONAMENTO_DATABASE_URL=postgresql://belocafe@/belocafe?host=/var/run/postgresql provisionar python -m pytest tests/test_preparar_banco_local.py -q
docker compose exec -T api ruff check .
docker compose exec -T api ruff format --check .
docker compose exec -T api python manage.py check
docker compose exec -T api python manage.py makemigrations --check --dry-run
docker compose exec -T api python scripts/validar_pagamentos_locais.py
```

Os dois testes de provisionamento criam papéis e bancos temporários com nomes únicos
e os removem no `finally`. Exigem conexão administrativa e, por isso, são pulados no
contêiner normal da API. O CI os executa no PostgreSQL efêmero do job; seu `trust`
isolado não é configuração de desenvolvimento nem de produção.

### Evidência local em 6 de setembro de 2026

- Red confirmado: inicialização aceitou ausência/valores públicos; webhook assinado
  com o segredo antigo respondeu 200. O teste da conta administrativa também falhou
  antes da validação do usuário da conexão.
- Green: 244 testes na API com conta restrita; os dois testes de provisionamento
  passaram separadamente com PostgreSQL real, incluindo reexecução e revogação de
  privilégios antigos. Ruff e formatação passaram.
- Backup comparado após a rotação: 24 tabelas, 596 registros e 23 sequências idênticos
  ao estado anterior. O dump foi mantido fora do repositório.
- Autenticação TCP com a senha pública anterior recusada para `belocafe` e
  `belocafe_aplicacao`; conta da aplicação com todos os cinco privilégios elevados
  verificados como falsos.
- Webhook HTTP assinado com o segredo anterior retornou 401. O teste automatizado
  também confirmou que ele não enfileira tarefa.
- `/api/saude/` retornou 200, com banco acessível pela conta restrita. O segredo
  administrativo e o socket não estavam acessíveis no contêiner da API.
- API, worker e beat ativos com credenciais idênticas, sem montagens administrativas;
  imagem da API verificada sem `.env`. Django sem problemas e sem migrações pendentes.
- Prova real com HTTP, Redis e worker passou: checkout, webhook duplicado,
  confirmação, estorno, expiração, cancelamento e seis tentativas com registro de
  tarefa morta. As fixtures temporárias foram removidas ao final.

Referências de implementação:
[Docker Compose secrets](https://docs.docker.com/compose/how-tos/use-secrets/),
[libpq no Psycopg](https://www.psycopg.org/psycopg3/docs/api/pq.html) e
[propriedade de tabelas no PostgreSQL 16](https://www.postgresql.org/docs/16/sql-altertable.html).
