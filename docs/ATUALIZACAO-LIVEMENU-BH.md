# Atualização do LiveMenu BH — 09/09/2026

Os 151 produtos de BH foram conferidos com a API pública do
[LiveMenu](https://livemenu.app/menu/62d8294bf7f44a0021f7a379).
A cópia congelada está em `tests/fixtures/livemenu-bh-2026-09-09.json`.
O teste `test_atualizacao_livemenu_bh.py` confere todos os nomes, descrições,
preços-base e presença de fotos contra essa fonte.

- Descrição da Burrata da Casa atualizada para a receita gratinada com tomate,
  castanha de caju e pesto.
- Nome da Salada Especial Com Hamburguer Falafel corrigido. `nome_anterior` permite
  atualizar o registro existente sem perder o ID.
- Treze chaves de foto atualizadas: onze ausentes e duas substituídas. Os arquivos
  estão no repositório independente do frontend, totalizando 129 produtos com foto.
  Os outros 22 também não têm foto na fonte.
- Valores dos 151 produtos e 91 opções já coincidiam; não houve reajuste.
- Informações importadas: oito seções, volumes de 25 produtos, fichas de dez vinhos
  e dois destaques editoriais. Os destaques reproduzem a fonte, sem certificação
  de restrições alimentares; a descrição do Chaufa continua explicando a opção vegana.
- Quatro componentes do executivo e os dois espumantes sem opção ativa conservam
  seus registros, mas não permitem venda avulsa. Não são oferecidos a R$ 0 ou por
  um preço histórico desativado. A compra é rejeitada no serviço transacional.
- A API publica o menor preço de montagem calculado com opções ativas, mantendo
  o preço-base e o cálculo final do pedido separados.

O objeto de dados de SP não foi alterado. Para atualizar somente BH:

```bash
docker compose exec api python manage.py migrate
docker compose exec api python manage.py semear_cardapio --unidade bh --simular
docker compose exec api python manage.py semear_cardapio --unidade bh
```

Na execução local desta atualização, a simulação e a aplicação registraram 151
produtos atualizados, sem criar/remover produto, categoria, grupo ou adicional.
O ID da salada e os registros de SP foram preservados. A reaplicação não alterou
nenhum produto. Isso não aplica dados a um deployment externo.

Contrato: [API pública do cardápio](API-CARDAPIO.md). A referência anterior em PDF
continua como documento histórico; esta conferência usa o LiveMenu atual.

O SHA-256 da fonte pública é classificado como falso positivo de alta entropia na
baseline de segredos; trata-se do resumo de integridade do arquivo público, não de
uma credencial. Nenhuma regra do detector foi desativada.
