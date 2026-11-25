# Publicação e manutenção do backend

A homologação de BH roda na AWS. O [runbook AWS](https://github.com/patricteixeira/delivery-belo-docs/blob/main/infra/README.md) descreve a instalação, a atualização e a recuperação. O Compose reúne API Django, worker e beat do Celery, PostgreSQL, Redis, frontend Next e proxy Caddy.

## Antes de publicar

1. Confirme ambiente, domínio e SHAs da API e do frontend. Qualidade e geração da imagem são etapas distintas da publicação.
2. Use a imagem aprovada no GitHub e confira o checksum. API, worker e beat usam a mesma imagem e as variáveis do arquivo privado `api.env`.
3. Confira o backup privado do banco, fotos e configuração, e a compatibilidade das migrações com a versão anterior. Na instalação existente, `publicar.sh` cria backup antes da migração quando a API está em execução.
4. Confira a saúde dos serviços e `GET /api/saude/`, sessão e CSRF, catálogo, acompanhamento, fila e tarefas do worker. Repita o teste correspondente aos provedores configurados no ambiente.

## Perfis e integrações

- `config.settings.homologacao` permite `GATEWAY_PIX=falso` ou PagBank com `PAGBANK_AMBIENTE=sandbox`. Veja [Homologação](HOMOLOGACAO.md) e [Pagamentos](PAGAMENTOS.md).
- `config.settings.producao` aplica as proteções comerciais. Para vender com PagBank, use `PAGBANK_AMBIENTE=producao`, credenciais comerciais, chave pública de verificação do webhook e origem HTTPS definitiva. O checkout do frontend ainda exige o perfil de homologação e precisa de ajuste e teste antes da publicação comercial.
- `CANAL_WHATSAPP=meta` exige credenciais e callback próprios. Homologue o número oficial no ambiente de destino, incluindo o recebimento dos avisos no aparelho. [Contrato do WhatsApp](MENSAGENS.md)

## Manutenção e recuperação

- Confira API, worker e beat separadamente. A conciliação de pagamentos e a verificação de devoluções rodam a cada cinco minutos. A expiração roda a cada minuto.
- Investigue falhas persistentes em `execucao.TarefaMorta`. Antes de reprocessar, verifique se o provedor já aceitou a cobrança, a devolução ou a mensagem e preserve a chave do evento.
- Confira o backup e teste a restauração em banco separado. O arquivo contém configuração sensível e permanece no armazenamento privado.
- Para voltar a uma versão anterior, valide a compatibilidade do banco com as imagens antigas. A troca de imagem por si só não reverte schema ou dados.

[Segurança](SEGURANCA.md) · [Desenvolvimento local](DESENVOLVIMENTO.md)
