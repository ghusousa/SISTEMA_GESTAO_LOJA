/**
 * Hoje — a primeira tela de quem manda na loja.
 *
 * Dono e gerente caíam no PDV e precisavam de três telas para três perguntas de
 * segunda-feira: quanto vendeu, o que está acabando, quem deve. Aqui cada bloco lê a
 * rota que já existe, com erro próprio: bloco que falhou diz que falhou, nunca vira
 * zero nem some, e um bloco caído não derruba os outros. Vendedora continua caindo
 * no PDV, que é onde o dia dela acontece.
 */

import { api } from '../api.js';
import { formatar, paraCentavos } from '../dinheiro.js';
import { PODE, pode } from '../permissoes.js';
import { carregando, cru, erroBloco, hojeISO, html, numero, plural } from '../ui.js';

export async function render(raiz) {
  const hoje = hojeISO();
  raiz.innerHTML = html`
    <div class="pagina">
      <div class="pagina__topo">
        <div>
          <h1>Hoje</h1>
          <p class="texto-suave">A loja agora: vendas, caixa, o que acaba, quem deve e o que vence.</p>
        </div>
        <div class="pagina__acoes">
          <a class="botao botao--acao" href="#/pdv">Vender</a>
        </div>
      </div>
      <div class="grade-cartoes" data-blocos></div>
    </div>
  `;
  const grade = raiz.querySelector('[data-blocos]');

  const blocos = [
    {
      titulo: 'Vendas de hoje',
      href: '#/relatorios',
      ler: () => api.get('/relatorios/resumo', { inicio: hoje, fim: hoje }),
      pintar: (r) => [
        formatar(paraCentavos(r.faturamento_liquido ?? r.faturamento)),
        `${plural(r.quantidade_vendas, 'venda', 'vendas')} · ${plural(r.quantidade_pecas, 'peça', 'peças')}` +
          (r.resultado_completo === false ? ' · resultado incompleto, veja Relatórios' : ''),
      ],
    },
    {
      titulo: 'Caixa esperado',
      href: '#/caixa',
      quando: () => pode(PODE.FECHAR_CAIXA),
      ler: () => api.get('/caixa/dia', { data: hoje }),
      pintar: (c) => [
        formatar(paraCentavos(c.total_esperado)),
        c.fechado ? 'já conferido hoje' : 'ainda em aberto',
      ],
    },
    {
      titulo: 'Precisam repor',
      href: '#/estoque?somente_baixo=true',
      ler: () => api.get('/relatorios/estoque-baixo', { page: 1, size: 1 }),
      pintar: (p) => [numero(p.total), p.total ? 'no mínimo ou abaixo' : 'tudo abastecido'],
    },
    {
      titulo: 'Fiado a receber',
      href: '#/clientes',
      quando: () => pode(PODE.GERIR_CREDIARIO),
      ler: () => api.get('/clientes', { somente_devendo: true, page: 1, size: 1 }),
      pintar: (c) =>
        c.a_receber_total != null
          ? [formatar(paraCentavos(c.a_receber_total)),
             plural(c.devendo_total ?? c.total, 'cliente devendo', 'clientes devendo') +
             (c.vencido_total != null ? ` · ${formatar(paraCentavos(c.vencido_total))} vencido` : '') +
             (c.sem_vencimento_total != null && paraCentavos(c.sem_vencimento_total) > 0 ? ` · ${formatar(paraCentavos(c.sem_vencimento_total))} sem vencimento` : '')]
          : [plural(c.total, 'cliente', 'clientes'), 'o servidor não mandou o total'],
    },
    {
      titulo: 'Contas da semana',
      href: '#/contas-pagar',
      ler: () => api.get('/contas-pagar/resumo'),
      pintar: (r) => [
        formatar(paraCentavos(r.vencidas.valor) + paraCentavos(r.proximos_7_dias.valor)),
        r.vencidas.quantidade
          ? `${numero(r.vencidas.quantidade)} vencidas · ${numero(r.proximos_7_dias.quantidade)} até 7 dias`
          : `${numero(r.proximos_7_dias.quantidade)} até 7 dias`,
      ],
    },
    {
      titulo: 'Condicional vencida',
      href: '#/condicionais?situacao=vencidas',
      quando: () => pode(PODE.FAZER_CONDICIONAL),
      ler: () => api.get('/condicionais', { situacao: 'vencidas', page: 1, size: 1 }),
      pintar: (p) => [numero(p.total), p.total ? 'peça fora além do combinado' : 'nada vencido'],
    },
    {
      titulo: 'Pendências fiscais',
      href: '#/vendas',
      quando: () => pode(PODE.VER_DINHEIRO),
      ler: async () => {
        const estados = ['PENDENTE', 'PENDENCIA', 'ERRO', 'REJEITADA'];
        const paginas = await Promise.all(
          estados.map((estado) => api.get('/fiscal/fila', { estado, page: 1, size: 1 })),
        );
        return Object.fromEntries(estados.map((e, i) => [e, paginas[i].total]));
      },
      pintar: (f) => {
        const total = Object.values(f).reduce((s, n) => s + n, 0);
        return [numero(total), total
          ? `${numero(f.PENDENTE)} na fila · ${numero(f.PENDENCIA + f.ERRO + f.REJEITADA)} pedindo atenção`
          : 'nenhuma nota pendente'];
      },
    },
    {
      titulo: 'Backup',
      href: '#/backup',
      quando: () => pode(PODE.GERIR_BACKUP),
      ler: () => api.get('/backup'),
      pintar: (b) => [
        !b.ativo ? 'Desligado' : b.ultimo_ok === false ? 'Falhou' : b.atrasado ? 'Atrasado' : 'Em dia',
        b.ultimo_em ? `última cópia ${new Date(b.ultimo_em).toLocaleString('pt-BR')}` : 'nenhuma cópia ainda',
      ],
    },
  ].filter((b) => !b.quando || b.quando());

  grade.innerHTML = blocos
    .map((b, i) => html`<div class="indicador" data-bloco="${i}">${carregando(b.titulo)}</div>`)
    .join('');

  await Promise.all(
    blocos.map(async (bloco, i) => {
      const area = grade.querySelector(`[data-bloco="${i}"]`);
      try {
        const [valor, nota] = bloco.pintar(await bloco.ler());
        area.innerHTML = html`
          <div class="indicador__rotulo"><a href="${bloco.href}">${bloco.titulo}</a></div>
          <div class="indicador__valor dinheiro">${valor}</div>
          <div class="indicador__nota">${nota}</div>
        `;
      } catch (erro) {
        area.innerHTML = html`
          <div class="indicador__rotulo">${bloco.titulo}</div>
          ${cru(erroBloco(erro?.textoAmigavel || 'Não deu para carregar este bloco.'))}
        `;
        area.querySelector('[data-recarregar]')?.addEventListener('click', () => render(raiz));
      }
    }),
  );
}
