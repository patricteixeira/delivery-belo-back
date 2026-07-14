# Decisões vigentes do backend

## Cardápios independentes

Cada unidade possui categorias, produtos, preços, disponibilidade e adicionais próprios.
O modelo não usa `ProductUnit` nem catálogo compartilhado.

## Pagamento adiado

O pagamento será exclusivamente online, mas não integra esta etapa. Não existe pagamento
na retirada, na entrega ou confirmação manual pelo painel. Gateway, webhooks, QR Code e
estorno serão definidos em uma fase futura.

## Ambiente atual

O desenvolvimento começa localmente com Docker. Infraestrutura externa e publicação
serão tratadas posteriormente.

## Desenvolvimento

TDD é obrigatório para todo código de aplicação. O ciclo é Red, Green, Refactor.

O código e os contratos próprios usam português brasileiro e a linguagem do domínio.
Identificadores são escritos sem acentos; comentários e documentação usam UTF-8 com
acentuação correta. Nomes técnicos impostos pelo ecossistema permanecem convencionais.
