# Plano de correções e melhorias — SISTEMA_GESTAO_LOJA

Data: 14/12/2026
Estado em 15/12/2026: fases 1 a 6 integradas nesta branch local (sem main, merge,
deploy ou produção), com um desenho só de estorno e migrações linearizadas.
Continuam abertos, nomeados: onboarding dentro da conta, importação CSV com
prévia, exportações principais, worker fiscal completo e homologação
Focus/SEFAZ, assinatura real de release, aparelho real e CI remoto da branch.
O texto abaixo é o plano original; onde ele pede o que segue aberto, vale este estado.

## Regras da rodada

- Trabalhar somente em branch nova própria, proposta: `correcoes-auditoria-2026-12-14`.
- Sem push na `main`, sem merge, sem deploy, sem publicação em loja de aplicativos e sem tocar em produção. Merge só depois, por decisão de Gustavo, com CI e provas na mão.
- O atualizador acompanha o ramo em que a instalação já está; por isso a branch nova não pode ser o ramo de nenhuma instalação e nada desta rodada vai para `main`.
- Commits pequenos e honestos, uma frente por commit sempre que possível.
- Cada defeito grave ganha teste de regressão que representa o caso que falhava e o caminho válido ao lado.
- Dado real faltante vira pendência nomeada. Nunca zero, média chutada, vencimento inventado ou sucesso parcial.
- Migrações precisam subir e descer e preservar instalação existente, vale antigo e fiado antigo.
- Segredo não entra em código, log, commit, imagem ou relatório.
- Fiscal usa somente o contrato já existente da integração Focus. Sem homologação, o resultado é “não provado em homologação”, nunca “conforme”.
- Fora do escopo: multiloja, pedido de compra, SPED e transformar o produto em ERP novo.

## Fase 1 — Dinheiro interno

### Entregas

1. Desconto com teto configurável por cargo, editável pelo dono em tela própria.
   - Padrões iniciais declarados na tela e no README, para Gustavo mudar: Vendedora 5%, Supervisora 10%, Gerente 20%, Dono sem teto operacional além da trava de não superar o subtotal.
   - Acima do teto do cargo: motivo obrigatório e aprovação de gerente/dono sem trocar o login da vendedora nem perder o carrinho.
   - Servidor decide; web e mobile apenas mostram a regra e o caminho de aprovação.
   - Relatório de desconto por vendedora, período, venda, percentual, valor, motivo e aprovador.
2. Vale-troca novo com código aleatório de alta entropia, formato legível, não sequencial e não enumerável.
   - Limite de tentativas por usuário e origem, validade configurável, cliente/dono quando conhecido e estado visível.
   - Código fora de URL e de log sempre que o contrato permitir.
   - Vales antigos continuam consultáveis e utilizáveis, identificados como legado, sem migração que invalide papel já entregue ao cliente.
3. Limite de crédito conferido no servidor dentro da transação da venda, considerando saldo atual e a nova compra.
   - Acima do limite, bloquear ou exigir aprovação conforme a regra da Fase 6; nunca apenas pintar aviso.

### Pronto quando

- Testes provam desconto dentro do teto, acima sem aprovação, acima com aprovação e motivo, e tentativa de contorno direto na API.
- Testes provam códigos novos não sequenciais, limite de tentativas, vale vencido, vale antigo válido e reuso bloqueado.
- Teste concorrente prova que duas vendas não furam juntas o limite de fiado.
- CI da branch verde.

## Fase 2 — Telas que mentem

### Entregas

1. Corrigir a grade nova que apaga tamanhos/cores ao digitar a primeira quantidade.
2. Filtros e paginação funcionais em Crediário, Aniversariantes e Auditoria, preservando todos os filtros ao paginar e ao voltar.
3. Total do crediário calculado no servidor sobre todo o conjunto filtrado, separado da página exibida, com contagem total.
4. Ajuste de estoque alcançável pela supervisora conforme a permissão real, sem expor dinheiro que o cargo não pode ver.
5. Varredura da classe inteira “erro vira vazio/zero” na web e no mobile:
   - relatórios, fiscal, busca, backup, vale, categorias, vendedores, histórico de caixa, despesas e seletores com teto;
   - estados distintos para carregando, vazio confirmado, parcial, sem permissão, rede indisponível e erro do servidor;
   - mensagem com causa conhecida, cobertura obtida e ação para tentar de novo;
   - nenhum total parcial apresentado como geral e nenhum teto de 50/100 sem aviso e paginação ou busca no servidor.
6. Dinheiro inválido não vira zero; campo mostra erro e bloqueia o envio.

### Pronto quando

- Testes de API provam total com mais de 50 devedoras e filtros combinados.
- Testes de navegador provam grade completa, filtros, paginação e ajuste da supervisora.
- Testes com falha simulada provam que erro de rede/servidor não aparece como vazio, zero, “não encontrado” ou “desligado”.
- Imagens das telas corrigidas geradas a partir da aplicação de teste.

## Fase 3 — Número honesto

### Entregas

1. Custo desconhecido como estado próprio, diferente de custo zero confirmado.
2. Taxa de cartão desconhecida como pendência, diferente de 0% confirmado; recebimento de fiado no cartão também registra taxa ou pendência.
3. Margem e resultado bloqueiam ou separam a parte sem custo/taxa, mostrando quantidade, valor afetado e caminho para resolver.
4. Resultado inclui comissão e perdas de estoque conhecidas; imposto ou outra parcela ausente aparece como não incluída, sem chamar o número de lucro líquido.
5. Relatórios líquidos de devolução e desconto; venda cancelada/devolvida sem lucro cheio; margem sem base aparece como sem base.
6. Custo usado declarado como último custo, enquanto custo médio não existir.
7. Condicional congela preço e responsável pela comissão conforme regra visível, sem mudar silenciosamente no fechamento.

### Pronto quando

- Casos de teste fecham centavo a centavo: venda comum, desconto, devolução parcial, comissão, taxa, perda, custo ausente e taxa ausente.
- Nenhum relatório soma parte desconhecida como zero.
- Tela mostra resultado válido e pendências bloqueantes separadas.

## Fase 4 — Segurança de operação

### Entregas

1. Backup externo somente cifrado em instalação nova.
   - Instalação existente sem chave confirmada recebe estado bloqueante e caminho guiado de migração; não apagar cópias antigas automaticamente e não fingir que elas estão cifradas.
   - Fotos dentro do backup, manifesto e verificação de integridade.
   - Restauração provada em ambiente descartável de teste, incluindo banco e fotos.
2. Atualização falha fechada: se não verificar origem, ramo, estado e CI exigido, não atualiza.
   - Reduzir privilégio onde a arquitetura permitir, sem prometer eliminação total de root se Docker/systemd ainda exigirem.
   - Sem credencial em URL.
   - Assinatura de release só é declarada pronta se existir chave e processo reais; sem isso, bloqueio nomeado e desenho da migração.
3. Demo desligada por padrão em instalação nova; quando ligada, origem e rede isoladas, cotas e credenciais próprias.
4. API com usuário de Postgres de privilégio mínimo; migração separada do usuário de execução.
5. Mobile aceita HTTP somente em faixas privadas e nomes locais explicitamente tratados; IP público exige HTTPS.
6. Links de build e senha de demo fora de log, resumo público e input comum.
7. Refresh fora do JSON quando o cookie protegido já resolve; cliente que realmente precisar dele recebe contrato separado e justificado.
8. Endereço de origem só aceita cabeçalho de proxy quando vier de proxy confiável configurado.
9. Revisar padrões de desenvolvimento para instalação manual não nascer insegura por omissão, rate limit das rotas sensíveis e exposição desnecessária de dados de clientes.

### Pronto quando

- Testes provam backup externo sem cifra recusado, restauração completa e fotos recuperadas.
- Testes provam atualização recusada sem verificação, demo desligada por padrão, API sem superusuário e HTTP público recusado no mobile.
- Varredura da árvore e dos workflows não encontra segredo novo nem saída sensível.
- Limites que dependerem de chave, domínio ou infraestrutura de Gustavo ficam nomeados, sem selo de pronto.

## Fase 5 — Controle completo

### Entregas

1. Caixa por turno: abertura, fundo, sangria, suprimento, despesas em dinheiro, fechamento e diferença.
   - Contagem não pré-preenche o esperado; diferença exige observação.
   - Refechar cria revisão e preserva histórico, autor e datas.
2. Fiado novo com vencimento obrigatório; fiado antigo sem vencimento aparece como pendência, sem data inventada.
3. Estorno auditável de recebimento, devolução e entrada, com motivo, autor e vínculo ao lançamento original. Nada de apagar histórico.
4. Auditoria com antes/depois dos campos relevantes, protegendo segredo e dado sensível, incluindo tentativas barradas importantes.
5. Fila fiscal persistente com tentativas, estado e erro original.
   - Não emitir NFC-e cheia de venda devolvida.
   - Devolução fiscal somente pelo caminho que a integração existente suportar; se não suportar, pendência fiscal nomeada.
   - Cancelamento não mantém transação de banco aberta durante chamada externa; estados intermediários e reconciliação explícitos.
6. Idempotência em ajuste, despesa e cadastros que hoje podem duplicar; duplo clique bloqueado também na tela.
7. Inventário com versão/saldo de referência e conflito nomeado quando houver movimento durante a contagem.
8. Cadastro de produto e entrada inicial numa operação atômica no servidor, usada por web e mobile.

### Pronto quando

- Testes de concorrência e repetição provam caixa, estorno, inventário, idempotência e cadastro atômico.
- Migração preserva caixa, fiado, vale e vendas antigos.
- Fila fiscal sobrevive a reinício em teste; homologação Focus/SEFAZ continua separada e nomeada se não houver acesso.

## Fase 6 — Fluxo e produto

### Entregas

1. Manter o PDV rápido e em tela única; só corrigir atritos provados, sem redesenho gratuito.
2. Tela Hoje para dono/gerente: vendas, caixa esperado, itens acabando, fiado vencido e sem vencimento, contas próximas, condicional atrasada, backup e pendências fiscais, tudo clicável e com estado de erro próprio.
3. Produto e entrada com matriz tamanho × cor, quantidade e código, fornecedor informado uma vez, etiquetas e retorno ao PDV com a peça no carrinho quando o fluxo nasceu de código desconhecido.
4. Fiado sem trocar login: permissão própria, limite, vencimento e PIN/aprovação de gerente acima da régua.
5. Carrinho, conferência, entrada e inventário persistidos por usuário e aparelho/servidor conforme o risco, com retomada após recarregar ou reabrir e proteção contra reenvio duplicado.
6. NFC-e visível no fim da venda: autorizada, pendente, rejeitada ou não configurada, com próximo passo.
7. Onboarding dentro da conta, importação CSV com prévia e erros por linha, e exportações dos dados principais, somente depois do miolo provado.

### Pronto quando

- Navegador real em CI percorre vender, produto com entrada, fiado, caixa e devolução com queda de rede simulada.
- Imagens de PDV, Hoje, matriz de grade, fiado, caixa e pendências são entregues para Gustavo olhar.
- Mobile passa testes, typecheck e bundle; tela em aparelho real só é declarada provada depois de teste em aparelho.

## Fase 7 — Fechamento da branch

1. README e documentação fiéis ao estado real, incluindo padrões de desconto, validade de vale, backup, demo e limites fiscais.
2. Suíte completa, migrações sobe/desce, testes de navegador, mobile e restauração de backup no CI.
3. Revisão final da diferença inteira procurando segredo, zero silencioso, rota sem autorização, tela escondida e funcionalidade desconectada.
4. Relatório para Gustavo com: branch, commits, prova por fase, imagens, decisões de padrão, abertos reais e o que falta para ele decidir o merge.

## Decisões de padrão propostas

- Desconto: Vendedora 5%, Supervisora 10%, Gerente 20%, Dono sem teto operacional; tudo editável pelo dono.
- Vale novo: validade padrão configurável de 90 dias, mostrada na emissão; vale antigo mantém as condições com que foi emitido.
- Fiado acima do limite: aprovação de gerente/dono com motivo, nunca liberação silenciosa.
- Backup externo sem cifra: recusado em instalação nova; instalação antiga entra em pendência bloqueante guiada, sem apagar cópia antiga por conta própria.
- Demo: desligada por padrão.

Esses padrões são proposta declarada, não regra escondida. Gustavo pode mudar antes do merge.
