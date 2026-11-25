# Decisões vigentes do backend

Este documento prevalece sobre hipóteses conflitantes presentes nos documentos de
desenho recebidos. A implementação existente é descrita em
[`ARQUITETURA-ATUAL.md`](ARQUITETURA-ATUAL.md).

## Cardápios independentes

Cada unidade possui categorias, produtos, preços, disponibilidade e adicionais próprios.
O modelo não usa `ProductUnit` nem catálogo compartilhado.

## Pagamento Pix simulado e provedor real adiado

O pagamento é exclusivamente online. Na Fase 5 local, há domínio Pix, adaptador falso,
webhook assinado, conciliação, estorno no worker e API pública de checkout. Não existe
pagamento na retirada, na entrega ou confirmação manual pelo painel. A escolha do
provedor real permanece pendente. O checkout do frontend foi integrado e publicado
na homologação AWS de BH em incremento posterior, conforme [HOMOLOGACAO.md](HOMOLOGACAO.md).

A configuração é verificada na inicialização. Produção não permite o gateway falso
e não inicia sem um provedor real. Esta atualização acompanha a D-024 do workspace e
a spec de 3 de setembro de 2026. Contrato e limites em [`PAGAMENTOS.md`](PAGAMENTOS.md).

## Ambiente atual

Desde 6 de setembro de 2026, desenvolvimento também exige segredos privados por
instalação. Valores públicos de demonstração não são credenciais válidas. Somente
`config.settings.teste` define valores determinísticos para a suíte.

A aplicação local usa `belocafe_aplicacao`, sem `SUPERUSER`, `CREATEDB`, `CREATEROLE`,
replicação ou bypass de RLS. A conta de bootstrap `belocafe` permanece exclusiva do
provisionamento, com senha aleatória em arquivo externo, montado como Docker secret
apenas no banco e no serviço temporário `provisionar`. Essa entrega por arquivo
substitui, para a credencial administrativa local, a orientação genérica de usar
somente variáveis de ambiente. O socket administrativo também fica restrito a esses
dois serviços. A API publica a porta 8000 somente em `127.0.0.1`.

O provisionamento rotaciona a senha armazenada no volume existente e transfere à
aplicação os objetos de domínio no schema `public`, sem apagar dados. Operação e
limites em [`SEGREDOS-LOCAIS.md`](SEGREDOS-LOCAIS.md).

O desenvolvimento começa localmente com Docker. Infraestrutura externa e publicação
serão tratadas posteriormente.

O ambiente da aplicação usa Python 3.13, Django 5.2 LTS, Django REST Framework,
PostgreSQL 16 e Redis 7. Versões exatas ficam em `requirements.txt` e `compose.yaml`.

## Desenvolvimento

TDD é obrigatório para todo código de aplicação. O ciclo é Red, Green, Refactor.

O código e os contratos próprios usam português brasileiro e a linguagem do domínio.
Identificadores são escritos sem acentos; comentários e documentação usam UTF-8 com
acentuação correta. Nomes técnicos impostos pelo ecossistema permanecem convencionais.

Os módulos atuais chamam-se `contas`, `unidades`, `cardapio` e `pedidos`. Além da
fundação e do cardápio, o núcleo transacional já define `Pedido`, `ItemPedido`,
`AdicionalItemPedido`, `EventoPedido` e `SequenciaPedido`.

## Publicação do checkout

O serviço interno de criação de pedidos continua responsável por recalcular e congelar
valores. O checkout local o compõe com a primeira cobrança na mesma transação; uma
falha no adaptador desfaz o pedido. As rotas públicas existem no backend local, mas o
frontend não as consome e a produção permanece bloqueada sem provedor real.

O estado inicial é `criado`. O Django Admin é somente leitura para pedidos, itens,
adicionais, eventos e sequências; ele não é um caminho alternativo de confirmação.

## Operação e confirmação são fronteiras distintas

Pessoas operadoras podem avançar apenas `confirmado -> em_preparo -> pronto ->
concluido`, sempre com vínculo ativo na unidade. `criado -> confirmado` não pertence ao
fluxo humano e pertence exclusivamente ao contrato de conciliação do pagamento.

Gerente ou administrador pode cancelar manualmente um pedido ainda `criado`, com motivo
auditável. O endpoint administrativo continua bloqueando estados já confirmados até
ser ligado ao estorno assíncrono. O contrato de estorno existe na Fase 5, mas sua
execução isolada não cancela o pedido.

## Material de cardápio recebido

O PDF do cardápio de BH é preservado como fonte visual. Nomes, descrições, preços e
opções ausentes ou ambíguos não serão inferidos. Esses casos ficam registrados em
`docs/referencias/cardapios/CARDAPIO-BH.md` até confirmação da proprietária.

## Isolamento por unidade

Dados operacionais pertencem diretamente a uma unidade e usam o gerenciador estrutural
de escopo. A operação normal consulta com `por_unidade(unidade)`. O caminho global
`sem_escopo()` é explícito e restrito a necessidades deliberadas, como administração e
relatórios comparativos.

## Contrato operacional atual

O endpoint de diagnóstico é `GET /api/saude/`. Campos e estados da resposta usam
português: `estado`, `banco_dados`, `ok` e `indisponivel`.

As informações públicas da unidade usam
`GET /api/unidades/{slug_unidade}/informacoes/`. Somente configuração de atendimento,
frete e estimativas é exposta; identificadores operacionais e dados da equipe não fazem
parte do contrato.

O cardápio público usa `GET /api/unidades/{slug_unidade}/cardapio/` e
`GET /api/unidades/{slug_unidade}/produtos/{produto_id}/`. Recursos não publicados ou de
outra unidade devolvem o mesmo erro `NAO_ENCONTRADO` para não revelar dados internos.
Valores monetários são representados como strings decimais com duas casas.

## Autenticação do painel

O painel usa sessão nativa do Django. As rotas próprias são
`/api/autenticacao/csrf/`, `/entrar/`, `/sessao/` e `/sair/`; não existe JWT nem token de
autenticação persistido pelo frontend.

O login exige CSRF, rotaciona sessão e token, limita tentativas e não revela se uma conta
existe. O contexto retorna somente vínculos ativos com unidades ativas. Essa lista é
informativa para montar a interface: toda rota administrativa deve revalidar o
vínculo no servidor.

O navegador local acessa a API por uma allowlist explícita de CORS e CSRF para
`localhost:3000` e `127.0.0.1:3000`, sempre com credenciais e sem curinga. Essas origens
de desenvolvimento não são defaults de produção; os domínios finais permanecem uma
decisão de infraestrutura.

## Fila administrativa de pedidos

As rotas administrativas usam português e unidade explícita:
`GET /api/administracao/unidades/{slug_unidade}/pedidos/` e
`PATCH /api/administracao/unidades/{slug_unidade}/pedidos/{pedido_id}/estado/`.

A fila padrão contém `confirmado`, `em_preparo` e `pronto` em ordem FIFO. O filtro aceita
`criado` e os três estados operacionais; histórico terá consulta paginada própria. A
resposta usa somente snapshots do pedido e recebe `Cache-Control: no-store`.

A permission class resolve a unidade ativa e revalida o vínculo ativo. A mutação chama a
máquina de estados do domínio; portanto não existe atalho HTTP para confirmar pagamento
manualmente ou cancelar um estado que dependa de estorno online.

## Configuração de entrega e gestão do cardápio

Configuração de atendimento e gestão do cardápio são operações de gerente ou
administrador. Atendentes permanecem restritos à operação da fila de pedidos.

O painel consulta e altera retirada, entrega, frete e estimativas na unidade explícita.
O serviço valida o estado completo da configuração; pedidos existentes preservam os
snapshots já calculados.

O cardápio administrativo inclui categorias, produtos, grupos e adicionais, sempre
independentes por unidade. A leitura administrativa inclui itens ocultos para permitir
reativação; a leitura pública continua filtrando `ativo` e `disponivel`. Upload de foto
continua fora do contrato atual.

## Estado operacional da unidade

**Status:** adotada em 17 de agosto de 2026.

`Unidade` ganha `horarios_funcionamento` e o estado `aberto_agora` passa a ser derivado
dele no servidor, usando o fuso da própria unidade. Isso fecha o gate G3: sem estado
operacional, o futuro checkout aceitaria pedido de madrugada numa cozinha fechada.

**Não existe pausa manual.** Durante o expediente, a unidade sempre aceita pedidos. A
consequência aceita e registrada é que a cozinha não consegue interromper pedidos por
lotação ou falta de insumo; se isso doer na operação, será um incremento próprio.

O expediente tem um intervalo por dia da semana, sem turno partido e sem virada de
meia-noite. A ausência dessas duas possibilidades é regra explícita no serviço, não
consequência acidental do cálculo.

O intervalo é fechado na abertura e aberto no fechamento: às 08:00 a casa está aberta, às
22:00 já está fechada.

**Expediente vazio significa fechada.** É o padrão seguro para unidade recém-criada: ela
não começa aceitando pedidos antes de alguém dizer quando abre. A migração `0004` semeia
8h–22h nas unidades que já existiam, mas o default do campo continua vazio.

## Endereço e listagem pública das unidades

**Status:** adotada em 17 de agosto de 2026.

`Unidade` ganha `endereco`, com a mesma forma de `Pedido.endereco`, e a API publica
`GET /api/unidades/`. Antes disso, endereço e horário viviam como conteúdo versionado no
frontend e a listagem não existia, o que fixava dois slugs no cliente.

O campo se chama `endereco` no modelo, no contrato público e no contrato administrativo.
`Unidade` não possui outro endereço, então um qualificador criaria dois nomes para o
mesmo conceito.

`fuso_horario` continua fora do contrato público: o cliente recebe `aberto_agora`, que é
o resultado do cálculo, nunca os insumos dele.

A edição fica em `perfil-publico/`, separada de `configuracao-entrega/`, porque horário e
endereço não são configuração de frete.

## Financeiro por aprovação e preservação da categoria

**Status:** código e testes concluídos em 6 de setembro de 2026, na branch
`new/financeiro-administrativo`; integração ao branch principal pendente.

O financeiro usa `aprovado_em` no fuso da unidade e o estado atual do pagamento.
Estornos posteriores revisam o período original e aparecem separados; não se
subtraem duas vezes. Comparativo exige vínculo admin_geral ativo em cada unidade.
Pedidos novos também congelam o nome da categoria. Os antigos não são preenchidos
com informação do catálogo atual. Regras, contrato e evidências: [FINANCEIRO.md](FINANCEIRO.md).

## Histórico por criação e unidade

**Status:** autorizado em 6 de setembro de 2026, na branch `new/historico-pedidos`.

O histórico usa `criado_em` no fuso da unidade, com intervalo inclusivo de até 366
dias e 20 registros por página. Todos os papéis operacionais com vínculo ativo
podem consultar. A listagem resume os pedidos; o detalhe expõe snapshots e eventos
com campos explícitos, sem ator, token público ou metadados brutos. A fila continua
separada e nenhuma das consultas altera estado. Contrato: [HISTORICO-PEDIDOS.md](HISTORICO-PEDIDOS.md).

## Fotos administrativas de BH

Em 21/09/2026, o responsável autorizou avançar nas pendências independentes da
proprietária. Upload, substituição e remoção de fotos passam a integrar o painel
de BH. Isso amplia o marco administrativo anterior, sem ativar SP ou contratar
armazenamento externo. Contrato, validação e persistência: [FOTOS-PRODUTOS.md](FOTOS-PRODUTOS.md).

## Acompanhamento público com conferência da unidade

Na continuidade autorizada em 21/09/2026, a tela de acompanhamento de BH consome
uma variante da leitura por token que também confere o slug da unidade. Mantém o
contrato anterior, o anonimato, a projeção sem dados pessoais e a ausência de cache.
A consulta continua disponível para pedidos existentes mesmo com a casa fechada.
Contrato: [ACOMPANHAMENTO-PUBLICO.md](ACOMPANHAMENTO-PUBLICO.md).

## Cozinha e ajuste de item pago — 05/10/2026

Na decisão de 05/10, pronto exigia gestão. A revisão de 21/10 permite que a cozinha marque pronto. Atendimento bloqueia e libera disponibilidade. Gestão pode trocar linha pelo mesmo valor ou autorizar devolução Pix com acordo registrado, preservando a compra original. A autorização de devolução por item em BH tem escopo próprio. [Contrato e limites do provedor](AJUSTES-PEDIDOS-PAGOS.md)

## Bot de WhatsApp, saída para entrega e pronto pela cozinha — 21/10/2026

> Revisão de 03/11/2026: removida a espera de seis horas e a necessidade de palavras
> específicas. Cada mensagem do cliente recebe cardápio com acolhimento, inclusive
> entrada informal sem saudação. Códigos de vínculo têm prioridade; ecos e reentregas
> não duplicam o retorno. Confirmação após pagamento, resumo, pronto e saída continuam.
> A descrição original abaixo deve ser lida com essa revisão. [Contrato](MENSAGENS.md).

Acompanha D-036 e D-037 do workspace. O app `mensagens` atende o número +55 31
99097-1329 de BH pela API oficial da Meta, inicialmente com canal falso: saúda
conversas novas com link pessoal, envia comprovante, resumo e previsão após o
pagamento, avisa pronto (retirada) e saída, e deixa o resto para a equipe no mesmo
chat. Sem templates nesta etapa: fora da janela de 24 h nada é enviado. O pedido
de entrega passa por `saiu_para_entrega` antes de concluir; pronto e saída podem
ser desfeitos por 10 s antes do aviso. "Pronto" deixa de ser exclusivo da gestão
(revoga essa parte da seção anterior). Contrato e limites: [MENSAGENS.md](MENSAGENS.md).

### Atualização operacional — 02/11/2026

Canal Meta ativo na homologação BH. A autorização efetiva do usuário do bot na
conta de mensagens foi corrigida pela API sem trocar o token permanente. Uma
mensagem real e a saudação recebida no aparelho foram confirmadas. A logo original
foi aplicada ao perfil do número. Pix permanece falso; vínculo de compra, avisos
reais e coexistência não são aceitos por esse teste. [Operação e evidências](https://github.com/patricteixeira/delivery-belo-docs/blob/main/docs/OPERACAO-WHATSAPP-META-BH.md).

### Aviso de conclusão — 12/11/2026

Concluir um pedido vinculado enfileira uma confirmação de retirada ou entrega
após gravar a transição. O aviso identifica o pedido, usa a janela de 24 h
e reaproveita a deduplicação por evento. [Contrato](MENSAGENS.md).
