# Auditoria e correções do backend — 21/09/2026

Base revisada: `116e5651117f286c880806e6a477cf7619820096` em
`patricteixeira/delivery-belo-back`. Revisão estática das 30 rotas próprias de API,
44 combinações de rota/método de negócio (sem contar HEAD/OPTIONS), serviços chamados,
serializadores, permissões, configurações, tarefas e registros do Django Admin.
O inventário foi conferido pelo resolver do Django, sem banco ou servidor ativo.

Esta é uma revisão de código e dependências, não um teste de invasão de produção.
Não houve acesso à infraestrutura externa nem ao gateway real, ainda inexistente.

## Achados e correções

### B01 — Contorno de limite pelo cabeçalho de IP — moderado, corrigido

Em `config/settings/base.py`, `REST_FRAMEWORK` não definia `NUM_PROXIES`. O padrão
do DRF usava todo o `X-Forwarded-For`, aceito do cliente. Com o mesmo `REMOTE_ADDR`,
variar o cabeçalho renovava a chave do limite nas rotas de login, checkout e Pix.

Reprodução: `tests/test_limites_requisicoes.py` fez seis solicitações no login e
onze em cada rota de pedidos, com CSRF válido onde exigido. Antes da correção, a
última solicitação continuava em 400/404, em vez de 429: três testes vermelhos.
Não foram usados logins reais ou criadas cobranças para reproduzir a falha.

Correção: `"NUM_PROXIES": env.int("NUM_PROXIES", default=0)` em
`config/settings/base.py:109`. As três rotas agora devolvem `429 LIMITE_EXCEDIDO`
mesmo com o cabeçalho variando. Um teste adicional cobre a configuração explícita
de um proxy: prefixos forjados não mudam o IP acrescentado pelo proxy, e outro
cliente legítimo conserva um limite independente.

Condição de exploração: aplicação recebendo o cabeçalho arbitrário ou proxy que
preserve o prefixo enviado pelo cliente. A topologia real de produção não foi
inspecionada. Cache local e limites não atômicos continuam sendo limitações do
DRF; a correção não é uma alegação de proteção completa contra força bruta/DDoS.
Fonte: [documentação oficial do DRF](https://www.django-rest-framework.org/api-guide/throttling/).

### B02 — Dependências com avisos conhecidos — corrigidas

O Dependabot retornava zero alertas abertos. Uma auditoria independente do ambiente
instalado com `pip-audit 2.10.1` encontrou avisos em dois pacotes:

- Django `5.2.16`: CVE-2026-15830, corrigida na série 5.2 em `5.2.17`. O caminho
  afetado usa GeoDjango/GEOS, que não está habilitado no projeto; não foi demonstrada
  exploração pelo Belô. O framework foi atualizado mesmo assim.
- pip `25.3`: cinco CVEs distintas relativas ao processamento/instalação de pacotes
  (CVE-2026-1703, CVE-2026-3219, CVE-2026-6357, CVE-2026-8643 e CVE-2026-13346).
  Trata-se da ferramenta do ambiente virtual, não de uma rota da aplicação. Foi
  atualizada para `26.2.1`; CI e Dockerfile também passam a instalar essa versão.

A resposta inicial tinha 11 registros, incluindo duplicatas: seis CVEs distintas,
não onze vulnerabilidades independentes. Após a atualização, `pip-audit` retornou
zero avisos e `pip check` não encontrou incompatibilidades. O CI passa a auditar
todo o ambiente instalado, abrangendo transitivas e ferramentas, sem ignorar CVEs.

Fonte do Django: [release de segurança 5.2.17](https://www.djangoproject.com/weblog/2026/aug/04/security-releases/).
Fontes do pip: [advisories do mantenedor](https://github.com/pypa/pip/security/advisories).

### B03 — Volume de checkout sem limite por coleção — endurecimento aplicado

`pedidos/serializadores_publicos.py` aceitava quantidade ilimitada de linhas e de
IDs de adicionais, e observações sem limite de caracteres. O limite global de corpo
HTTP já existia, mas não limitava a quantidade de consultas realizadas por
`pedidos/servicos.py:482`, que calcula cada linha individualmente.

Quatro testes confirmaram que entradas acima dos novos limites eram aceitas. Não
foi executado teste de carga nem demonstrada indisponibilidade real da aplicação.
A correção restringe o contrato a 200 linhas, 100 IDs de adicionais por linha e
2.000 caracteres por observação. O teste de fronteira continua aceitando os limites;
o teste HTTP comprova rejeição com 400 antes de qualquer acesso ao banco.

## Cobertura das rotas

Prefixo administrativo de unidade abaixo: `/api/administracao/unidades/{unidade}`.
Cada coleção/detalhe listado foi conferido, incluindo métodos herdados das bases.

| Rotas | Métodos | Controle conferido |
|---|---|---|
| `/api/saude/` | GET | Consulta fixa `SELECT 1`; resposta sem credenciais |
| `/api/autenticacao/csrf/`, `/entrar/`, `/sessao/`, `/sair/` | GET, POST, GET, POST | Sessão Django; CSRF no login e saída; sem enumeração na mensagem de credencial |
| `/api/unidades/` e `/{unidade}/informacoes/` | GET | Unidades ativas e campos públicos explícitos |
| `/api/unidades/{unidade}/cardapio/` e `/produtos/{id}/` | GET | Escopo, ativo/disponível e composição viável |
| `/api/pedidos/` | POST | Preço/frete no servidor, rollback, limites e unidade aberta |
| `/api/pedidos/{codigo}/` | GET | Token opaco de 18 bytes; sem nome, telefone ou endereço |
| `/api/pedidos/{codigo}/pagamentos/` | POST | Token opaco, estado relido sob lock e limite de tentativas |
| `/api/webhooks/pagamentos/` | POST | HMAC antes da fila, erro 401 sem enfileirar; 503 se fila falha |
| `configuracao-entrega/`, `perfil-publico/` | GET/PATCH em cada | Sessão, vínculo de gestão, CSRF e no-store |
| `cardapio/` | GET | Sessão e vínculo de gestão; no-store |
| `categorias/`, `produtos/`, `grupos-adicionais/`, `adicionais/` | GET/POST em cada | Sessão, gestão, CSRF e relações na mesma unidade |
| Detalhe `{id}/` das quatro coleções anteriores | GET/PATCH/DELETE em cada | Reconsulta com escopo; 404 para ID externo; CSRF e no-store |
| `pedidos/`, `pedidos/historico/`, `pedidos/historico/{id}/` | GET em cada | Sessão e vínculo operacional; snapshots e no-store |
| `pedidos/{id}/estado/` | PATCH | Vínculo revalidado, CSRF, transições e ator; sem confirmação manual |
| `relatorios/financeiro/` | GET | Gestão da unidade, período limitado e no-store |
| `/api/administracao/relatorios/financeiro/comparativo/` | GET | Sessão; serviço filtra cada vínculo admin_geral ativo |

Django Admin é uma fronteira global por permissões nativas de staff/superusuário,
separada do painel por unidade. Os registros de pedido/pagamento são somente leitura.
Não se deve conceder permissões globais de staff a atendentes por conveniência.
Os handlers gerados pelo framework não foram reimplementados nem enumerados nesta
contagem de 30 rotas próprias.

Para a saúde, GET é o contrato documentado; a função atual não restringe outros
métodos HTTP, que executam a mesma consulta fixa sem mutação de domínio.

## Proteções existentes confirmadas no código

- Autorização: `unidades/servicos.py:66` revalida usuário, vínculo, unidade e papel;
  `financeiro/servicos.py:176` limita o comparativo às unidades administradas.
- Dinheiro: `pedidos/servicos.py` reconsulta catálogo, confere adicionais, usa Decimal,
  preserva snapshots e recusa total fora da precisão. Não aceita preços do cliente.
- Cobrança: `pagamentos/servicos.py:42` bloqueia pedido antes de criar cobrança e
  impede tentativa viva duplicada. O rollback do checkout é transacional.
- Conciliação: `pagamentos/servicos.py:266` reconsulta o gateway, ignora estado do
  payload e usa ordem de locks pedido → pagamento. Há testes de concorrência.
- Estorno: `pagamentos/servicos.py:182` revalida gestor ativo da unidade no worker,
  persiste sucesso somente depois do adaptador e evita repetição do efeito interno.
- Configuração: produção não inicia com gateway falso; flags HTTPS/cookies são
  verificadas isoladamente pelos testes. Segredos reais vêm do ambiente.
- Exposição: serializers públicos e históricos usam campos explícitos; nenhum SQL
  dinâmico, eval/exec ou desserialização pickle foi encontrado no caminho das rotas.

## Validação realizada e limites

- Ciclo Red/Green: três falhas de throttle e quatro falhas de limites reproduzidas
  antes das mudanças. Depois, 15 testes focados passaram (10 novos e 5 de produção).
- Testes focados locais usaram SQLite apenas como configuração inerte; não há teste
  com banco marcado nesses dois arquivos novos. Não substituem testes PostgreSQL.
- Python local 3.14; GitHub Actions usa Python 3.13 e PostgreSQL 16 para a suíte
  completa, hooks/segredos, migrações, checks e auditoria de dependências.
- Não foram iniciados Docker, Redis, Postgres, servidor ou navegador local nesta etapa.
- A busca de caminhos `.env`, `*.pem` e `*.key` no histórico não encontrou commits;
  isso não é uma varredura exaustiva de todo segredo possível em todo o histórico.
  A detecção de segredos dos arquivos atuais é executada pelos hooks do projeto.

O resultado definitivo da suíte completa deve ser associado ao commit publicado no
[workflow Qualidade](https://github.com/patricteixeira/delivery-belo-back/actions/workflows/qualidade.yml).

## Pendências antes de produção

Gateway real, valores retornados por ele, idempotência/compensação de efeitos externos,
credenciais de produção, HTTPS/CORS/CSRF reais, cadeia de proxies, cache compartilhado,
proteção de borda e do login do Admin precisam de validação no ambiente escolhido.
Imagens de sistema operacional/container, regras de rede, backups, rotação de segredos
externos e retenção/anonimização não foram auditados em execução. O Dockerfile foi
ajustado, mas nenhuma imagem foi construída localmente nesta etapa.

Zero avisos de dependências e CI aprovado não significam ausência absoluta de falhas
nem autorização técnica para liberar o gateway falso em produção.
