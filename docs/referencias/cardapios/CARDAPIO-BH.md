# Cardápio da unidade BH

## Origem

- Arquivo preservado: [`cardapio-bh.pdf`](cardapio-bh.pdf)
- Título interno: `Cardápio belo BH`
- Páginas: 4
- Tamanho: 280255 bytes
- SHA-256: `581B0A9B8C9E5C866154098A0776B87DC7120928014FE178741A463CC37EA726`
- Recebido em: 14 de julho de 2026

O PDF é a fonte visual recebida. A transcrição para o banco deve manter nomes,
descrições e preços conferidos visualmente, sem inferir valores ausentes.

## Seções identificadas

1. Entradinhas do brunch
2. Brunch
3. Toasts
4. Sanduíches
5. Saladas e bowls
6. Entradinhas
7. Pratos principais
8. Sobremesas
9. Cafés quentes e infusões
10. Gelados
11. Mocktails
12. Chás gelados
13. Sucos
14. Softs
15. Drinks
16. Cervejas
17. Vinhos tintos
18. Vinhos rosé
19. Vinhos branco
20. Espumantes

As duas seções de entrada têm finalidades diferentes e não devem ser unificadas sem
confirmação: `Entradinhas do brunch` e `Entradinhas`.

## Validação do modelo de domínio

O cardápio confirma a necessidade das seguintes estruturas:

- `Categoria` própria da unidade BH;
- `Produto` com nome, descrição, preço, disponibilidade e ativação;
- `GrupoAdicional` com mínimo e máximo de escolhas;
- `Adicional` com acréscimo monetário, inclusive acréscimo zero;
- ordenação editorial de categorias e produtos;
- preço persistido como `Decimal`, nunca `float`;
- suporte futuro a marcadores visuais, como vegano e opção vegana.

Exemplos de composição que cabem em grupos de adicionais:

- `Escolha uma proteína e um bowl`: dois grupos obrigatórios;
- `Mimosa (taça/jarra)`: uma escolha obrigatória com variação de preço;
- `Soda italiana`: escolha obrigatória de sabor sem acréscimo;
- `Opção com leite vegetal`: adicional de R$ 6,00 nos produtos compatíveis;
- `Broinha de fubá com queijo`: doce de leite ou goiabada por R$ 4,00;
- `Pão de queijo doce`: escolha entre doce de leite e goiabada.

## Pendências do material recebido

Estas informações não devem ser inventadas durante a carga:

1. `Croque Monsieur ou Madame` informa acréscimo de ovo, mas não mostra o valor do
   acréscimo.
2. `Caipirinha` pede para consultar sabores, sem listar as opções.
3. `Tortas doces`, `Refrigerantes` e `Long neck` não detalham sabores, marcas ou itens.
4. A página de drinks aparenta trocar as descrições de `Aperol Spritz` e `Carajillo`:
   `Espresso com licor 43` pertence semanticamente ao Carajillo, enquanto `Aperol,
   espumante e água com gás` pertence ao Aperol Spritz. Exige confirmação antes da
   carga.
5. Os três bowls não exibem preço isolado; o valor aparece associado à proteína
   escolhida. A montagem deverá preservar essa regra sem somar preço duas vezes.
6. `Mimosa` possui dois preços, R$ 29,00 e R$ 129,00, que precisam ser associados
   explicitamente a taça e jarra.

## Estado da incorporação

O documento já validou o desenho das entidades de cardápio. A carga completa dos dados
fica bloqueada apenas nos itens ambíguos acima; os demais produtos poderão ser
transcritos em uma etapa controlada, com testes de contagem, preços e idempotência.
