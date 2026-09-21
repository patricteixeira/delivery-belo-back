# Fotos de produtos pelo painel — BH

Entrega autorizada em 21/09/2026 como avanço independente do provedor de pagamento.
Somente BH recebe upload nesta etapa. O acervo versionado do LiveMenu continua
válido para produtos cuja foto não foi personalizada pela gestão.

## Contrato

`POST /api/administracao/unidades/bh/produtos/{id}/foto/` recebe multipart:

- `foto`: JPEG, PNG ou WebP estático, até 5 MiB e 16 milhões de pixels;
- `chave_foto_atual`: chave que o operador conferiu, incluindo string vazia.

`DELETE` no mesmo endereço recebe JSON com `chave_foto_atual` e desvincula a foto.
Ambos devolvem `200` com o produto administrativo atualizado. Exigem sessão, CSRF e
papel de gerente ou administrador da unidade. Atendentes não podem alterar fotos.
Outra unidade/produto recebe `404`; imagem inválida, `400`; chave já alterada, `409`;
falha de armazenamento, `503`. Em conflito, recarregar o catálogo antes de substituir.

O conteúdo é decodificado com [Pillow](https://pillow.readthedocs.io/en/stable/reference/Image.html),
com formatos permitidos e limite de pixels antes da carga. A imagem é orientada pelo
EXIF, reduzida a até 2048 px por lado e convertida para WebP sem metadados.
O original não é armazenado. Nome/extensão e MIME não determinam o formato.

Cada envio gera `envios/bh/{uuid}.webp`. A rota pública
`GET /api/unidades/bh/fotos/{uuid}.webp` serve somente chaves ainda referenciadas por
produto da unidade ativa, com `image/webp`, `nosniff` e cache de uma hora.
As fotos são públicas, inclusive se o produto estiver pausado no catálogo.

A gravação bloqueia o produto e compara a chave antes de substituí-la. Em falha de
banco, o arquivo recém-criado é descartado. Arquivos anteriormente publicados são
preservados para recuperação. Desvincular remove o acesso pela rota, mas caches
que já receberam a imagem podem conservá-la até expirar.

## Persistência e implantação

- Aplicar `cardapio.0004_foto_personalizada` antes de usar o novo código.
- `DIRETORIO_FOTOS` usa `midia/` do backend por padrão. A pasta é ignorada pelo Git
  e pelo build Docker. No Compose atual, fica no bind mount persistido no host.
- Em produção, configurar caminho absoluto em volume persistente acessível pelas
  instâncias da API. Disco efêmero não atende ao contrato. Nenhum serviço externo
  foi contratado ou provisionado nesta entrega.
- Backup e restauração devem abranger banco **e arquivos**. Arquivos antigos retidos
  exigem acompanhamento de espaço; não há limpeza automática nesta entrega.
- O frontend resolve `envios/bh/...` na origem pública da API; o acervo antigo
  continua em `NEXT_PUBLIC_BASE_FOTOS`. O catálogo público pode levar até 60 segundos
  para refletir a chave nova, pela revalidação já existente.
- `foto_personalizada` protege trocas e remoções da gestão ao reaplicar o catálogo
  versionado. Executar a semeadura como manutenção, fora do horário de edição da loja.

## Verificação

Testes cobrem formatos, arquivo corrompido/SVG, tamanho, pixels, animação, orientação,
metadados, permissões, CSRF, isolamento, conflito, falhas de armazenamento/banco,
remoção e preservação na semeadura. A suíte completa e migrações rodam com PostgreSQL
no GitHub. Localmente, somente testes focados com SQLite em memória.
