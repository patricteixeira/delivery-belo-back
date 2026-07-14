# Regras de trabalho — belocafe-backend

Este repositório é desenvolvido de forma independente dentro do workspace
`ProjetoBeloDelivery`.

## Fontes de orientação

1. As instruções explícitas mais recentes do responsável pelo projeto prevalecem.
2. [`docs/DECISOES.md`](docs/DECISOES.md) registra as decisões vigentes.
3. [`CLAUDE.md`](CLAUDE.md) reúne invariantes técnicas do backend, exceto onde for
   superado pelas decisões vigentes.
4. Arquitetura, segurança e operação ficam em [`docs/`](docs/).

## TDD obrigatório

Todo código de aplicação segue Red, Green, Refactor:

1. escrever primeiro o teste e confirmar a falha pelo motivo esperado;
2. implementar apenas o necessário para o teste passar;
3. refatorar mantendo toda a suíte verde.

Toda correção de bug começa por um teste que reproduz a falha. Testes devem verificar
comportamento, não detalhes internos de implementação.

## Linguagem do código

Domínio, módulos, funções, variáveis, campos, estados, payloads e rotas próprias usam
português brasileiro claro. Identificadores não usam acentos; comentários, mensagens e
documentação usam acentuação correta em UTF-8. Convenções impostas por Python, Django,
DRF, bibliotecas e protocolos externos permanecem no formato original quando necessário.

O mesmo conceito deve ter o mesmo nome no domínio, API, banco, testes e documentação.
