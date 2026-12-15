# Operação e segurança — estado e limites (auditoria de 2026-12-14)

O que a frente de operação fechou, e o que **não** está fechado porque depende de chave,
domínio ou decisão de quem mantém. Nada aqui é selo: limite nomeado é limite.

## Fechado

- **Atualização falha fechada** (`atualizar.sh`): origem e ramo do GitHub presos na primeira
  conferida (`docker/estado/origem-do-codigo`, `ramo-do-codigo`) e conferidos em toda rodada; HEAD solto ou
  operação do git pela metade não atualiza; o CI exigido é por nome (os cinco jobs do
  `ci.yml`), resposta parcial ou ilegível é recusa com erro e aviso — antes, CI ilegível
  subia "como sempre seguiu". `--ignorar-ci` continua existindo como decisão de pessoa.
  O token saiu da URL do origin (migração automática para `.git/credenciais-github`, 600).
- **Backup** (`backup.sh`): pacote `.tar` com banco, fotos e `MANIFESTO.sha256` conferido
  antes de restaurar; cópia de fora só cifrada e só com a chave confirmada — sem confirmação,
  pendência bloqueante guiada na tela/terminal/celular, cópia local feita, antiga intacta.
  Dump antigo restaura sem fotos, com aviso. A cópia da nuvem a cada intervalo leva as fotos
  junto: loja com muitas fotos sobe um pacote maior por cópia (o teto de cópias é o da tela).
- **Demonstração**: desligada por padrão em instalação nova (`--com-demo` liga; antiga ligada
  não desliga calada). Ligada, rede própria no compose (não enxerga a API da loja), teto de
  memória, CPU e processos, `cap_drop: ALL`, sem privilégio novo.
- **Banco**: a API roda como `loja_app` (DML, sem superusuário nem DDL) depois das migrations;
  a senha do dono sai do ambiente do processo. Loja antiga ganha o usuário ao rodar o
  instalador de novo (`instalar.sh` ou `instalar.ps1`); sem isso, segue como sempre com aviso no log.
- **Auth/core**: refresh fora do JSON do navegador (cookie httpOnly; o app mantém o contrato),
  `X-Forwarded-For` só de proxy confiável (o Caddy reescreve o cabeçalho; proxy que
  acrescenta vale pelo primeiro não confiável da direita; o diário usa a mesma régua), sem `AMBIENTE` não
  nasce dev, CORS sem origem por padrão, teto de taxa em refresh/senha/código do leitor/backup,
  busca de balcão sem nascimento e sem telefone sem termo, seed com senha conhecida recusado
  fora de demonstração ou bancada local.
- **Mobile**: `http://` só em faixa privada/loopback/link-local, nome sem ponto e
  `*.local`; IP público ou domínio exige HTTPS, e endereço antigo guardado é re-conferido
  na leitura.
- **CI**: branch da auditoria e `workflow_dispatch` sem dobrar PR; senha da demo só por Secret;
  link de build fora de log, resumo E artefato (repositório público: artefato também é de
  quem lê — o .ipa se pega na Expo, logado); permissões de leitura e tetos.

## Limites nomeados

### Assinatura de release — BLOQUEADO, sem chave real

Não existe chave de assinatura nem processo de release assinada neste repositório, então o
atualizador **não** verifica assinatura — e não finge que verifica. O que ele verifica hoje é
origem presa + ramo + CI exigido verde, tudo pela API do GitHub com o token da instalação:
quem comprometer a conta do GitHub ou o token ainda entrega código à loja.

Desenho da migração, quando quem mantém criar a chave:

1. Chave de assinatura fora do GitHub (ex.: `minisign` ou SSH de assinatura, privada só na
   máquina de quem publica; pública versionada no repositório e presa na instalação como a
   origem é hoje).
2. Release é uma etiqueta assinada sobre o commit (`git tag -s` ou arquivo de assinatura do
   SHA), publicada depois do CI verde — o atualizador passa a acompanhar etiquetas assinadas,
   não a cabeça do ramo.
3. `atualizar.sh` verifica a assinatura com a chave pública presa antes do `reset`; assinatura
   ausente ou inválida é a mesma falha fechada do CI ilegível. `--ignorar-ci` não ignora
   assinatura; uma opção separada e gritante, se existir, é decisão de quem mantém.
4. Transição: uma versão que só instala a chave pública e avisa; a seguinte exige. Loja que
   pular a transição para na recusa nomeada, não atualiza calada.

Até o passo 1 existir, isto é bloqueio de quem mantém, não tarefa de código.

### Root

Os timers do systemd rodam como root porque falam com o Docker e o systemd da máquina; as
unidades fecham o que dá (`PrivateTmp`, kernel, cgroups, personalidade) sem quebrar o cliente
do Docker. Quem manda no Docker manda na máquina de qualquer jeito — usuário de serviço no
grupo `docker` seria root com outro nome. Os contêineres da API rodam sem root, sem capacidades
e sem privilégio novo; o Postgres e o Caddy seguem os usuários das imagens oficiais.

### Migração no mesmo contêiner

A senha do dono do banco continua no ambiente do contêiner da API (o compose a põe; `docker
inspect` no hospedeiro a mostra). O processo da API não a vê. O passo seguinte é um serviço
`migrador` avulso (mesma imagem, `depends_on: service_completed_successfully`) e a `api` só
com a URL de execução — mexe na ordem de subida de toda loja instalada e pede uma rodada
própria com a pilha de verdade, não uma carona nesta.

### Origem da demonstração

A demo continua em `<domínio>/demo`, mesma origem da loja: origem separada exige outro domínio
ou subdomínio de quem instala (DNS e certificado). O isolamento de hoje é rede, banco, role,
segredo, cookie por caminho e cotas; um XSS na demo ainda mora na mesma origem — a CSP
`script-src 'self'` e o refresh fora do JSON são as barreiras atuais.

### Actions e ferramentas

As actions oficiais seguem em etiqueta maior (`actions/checkout@v5` etc.): fixar por SHA exige
o SHA conferido na fonte no momento da fixação e um processo de atualização (Dependabot), que
não foi ligado nesta rodada. `npx --yes eas-cli` nos workflows da Apple também não está fixado
(a versão do dia). O que se fixou: nada de `pip install --upgrade pip`, permissões de leitura,
tetos de tempo, e as dependências da aplicação já vinham travadas (`requirements.lock`,
`package-lock.json`).

### Outros

- Teto de taxa em memória vale por processo: na Vercel, por instância.
- Na Vercel a API usa a conexão que o Neon injeta (dono da base da demonstração): `loja_app`
  é da pilha do compose. Role mínima lá pede role criada no Neon, fora deste repositório.
- O manifesto do pacote local prova corrupção e troca parcial, não autoria: quem escreve no
  disco pode recalculá-lo. A cópia de fora vai no `crypt` do rclone, que autentica o conteúdo.
- O `backup.ps1` do Windows continua só com o dump local (sem fotos nem manifesto): a cópia de
  fora cifrada é do `backup.sh`. Levar o pacote ao PowerShell pede prova num Windows de verdade.
- `video_revisao_url` do workflow da Apple continua sendo entrada de formulário (link de vídeo
  de revisão, não credencial nem build); quem o usa deve tratá-lo como legível por quem lê o
  repositório.
