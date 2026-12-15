# Localização para o iFood Sob Demanda

O worker consulta a operação Geocode do Amazon Location em São Paulo
quando um pedido de entrega entra na fila do iFood. A consulta envia país,
cidade, logradouro, número e CEP. O sistema usa as coordenadas para a cotação
e a solicitação de entrega desse pedido, sem gravá-las em banco ou cache.
O iFood continua responsável pela cotação da corrida.

## Configuração

1. Aplicar as migrações de pedidos, incluindo a 0013, antes de atualizar o worker.
2. Configurar `AMAZON_LOCATION_CHAVE` no ambiente protegido do servidor.
   Usar uma chave do Amazon Location restrita a `geo-places:Geocode` e
   `arn:aws:geo-places:sa-east-1::provider/default`. A chave inicial
   `belo-savassi-geocodificacao` vence em 14/12/2027. Renovar antes do vencimento.
   Não incluir o valor da chave em arquivos versionados, logs ou no frontend.
3. Ativar `IFOOD_ENTREGA_AUTOMATICA_UNIDADE` somente após homologação e
   autorização da loja, com as credenciais e o identificador da loja corretos.
   A chave do Amazon Location sozinha não ativa entregas.

O cálculo do frete por trajeto no checkout é separado. O modo
`por_distancia` ainda depende de `GOOGLE_ROUTES_CHAVE`. Não habilitar esse
modo contando apenas com a configuração do Amazon Location.

## Controle operacional

O sistema reserva uma das 300 consultas diárias antes de cada tentativa de
geocodificação, inclusive quando há erro de rede ou repetição da cotação.
O contador é compartilhado pelos processos que usam a mesma base e muda de dia
no horário de São Paulo. Não é uma cota global na conta AWS.

Se houver mais de um resultado, divergência de CEP, rua, cidade ou número,
resultado aproximado, cota esgotada ou indisponibilidade, o sistema registra
a ocorrência na entrega para conferência pela equipe. Não solicita corrida
com coordenadas incertas. Conferir o pedido já pago no painel e combinar a
entrega com o cliente se necessário.

Referências: [Geocode](https://docs.aws.amazon.com/location/latest/APIReference/API_geoplaces_Geocode.html)
e [preços por tipo de consulta](https://docs.aws.amazon.com/location/latest/developerguide/places-pricing.html).
