# Backend online para testes

`config.settings.homologacao` herda as proteções de produção e permite **somente**
o gateway falso. Produção continua recusando iniciar sem provedor real.
Homologação exige chave de 50 caracteres, segredo de webhook de 32, hosts
explícitos e Redis para compartilhar os limites de tentativas entre processos.

`Dockerfile.homologacao` usa Gunicorn com um worker e duas threads, usuário sem
privilégios e apenas dependências de execução. O Dockerfile de desenvolvimento
continua separado. Banco, cache e fotos são configurados pelo ambiente.

O workflow **Imagem de homologação**, disparado manualmente na main, constrói,
verifica o perfil seguro e exporta imagem identificada pelo SHA e checksum. O
arquivo fica privado no GitHub por sete dias. Não compilar no computador do usuário.

Infraestrutura e instruções operacionais estão no repositório independente
`delivery-belo-docs`, em `infra/README.md`. Nenhum segredo integra os pacotes.
