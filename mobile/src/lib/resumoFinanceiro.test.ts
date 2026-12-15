import assert from 'node:assert/strict';
import test from 'node:test';

import type { ResumoContas, ResumoFinanceiro } from '../api/tipos';
import { paraCentavos } from './money';
import { avisoDeContasAPagar, contasDoResumo, pendenciasDoResumo, type LinhaDoResumo } from './resumoFinanceiro';

/**
 * `GET /relatorios/resumo` de novembro na loja de demonstração (api/scripts/seed_demo.py),
 * como a API devolveu: 80 vendas, uma devolução de R$ 338,61 cuja peça (custo R$ 140,00)
 * voltou ao estoque, e o mês ainda sem taxa de maquininha.
 */
const NOVEMBRO: ResumoFinanceiro = {
  inicio: '2026-11-01',
  fim: '2026-11-30',
  faturamento: '15129.90',
  devolucoes: '338.61',
  faturamento_liquido: '14791.29',
  custo_mercadoria_vendida: '6332.00',
  cmv_devolvido: '140.00',
  lucro_bruto: '8599.29',
  despesas: '8516.20',
  taxas_cartao: '0.00',
  resultado: '83.09',
  margem_bruta_pct: '58.14',
  quantidade_vendas: 80,
  quantidade_pecas: 101,
  pecas_devolvidas: 1,
  ticket_medio: '189.12',
  vendas_canceladas: 1,
};

/** Faz a conta que a pessoa faz olhando a tela: de cima para baixo, com os sinais. */
function contaDaTela(linhas: LinhaDoResumo[]) {
  const i = linhas.findIndex((l) => l.subtotal);
  const aplicar = (acc: number, l: LinhaDoResumo) =>
    l.sinal === '−' ? acc - l.valor : acc + l.valor;
  return {
    ateOSubtotal: linhas.slice(0, i).reduce(aplicar, 0),
    subtotal: linhas[i].valor,
    depois: linhas.slice(i).reduce(aplicar, 0),
  };
}

test('o cartão fecha: as linhas dão o lucro bruto e o resultado da API', () => {
  const { linhas } = contasDoResumo(NOVEMBRO);
  const conta = contaDaTela(linhas);
  assert.equal(conta.ateOSubtotal, paraCentavos(NOVEMBRO.lucro_bruto));
  assert.equal(conta.subtotal, paraCentavos(NOVEMBRO.lucro_bruto));
  assert.equal(conta.depois, paraCentavos(NOVEMBRO.resultado));
});

test('a devolução e o custo que voltou aparecem como linha (sem elas faltavam R$ 198,61)', () => {
  const { linhas } = contasDoResumo(NOVEMBRO);
  assert.deepEqual(
    linhas.map((l) => [l.rotulo, l.sinal, l.valor]),
    [
      ['Faturamento', null, 1512990],
      ['Devoluções', '−', 33861],
      ['Custo das peças vendidas', '−', 633200],
      ['Custo das peças que voltaram ao estoque', '+', 14000],
      ['Lucro bruto', null, 859929],
      ['Despesas', '−', 851620],
      ['Taxas de cartão', '−', 0],
    ],
  );
  // O cartão antigo: faturamento − custo ≠ lucro bruto.
  assert.equal(1512990 - 633200 - 859929, 19861);
});

test('a fórmula impressa é a conta que o servidor faz', () => {
  const r = NOVEMBRO;
  assert.equal(contasDoResumo(r).formula, 'Lucro bruto − despesas − taxas de cartão');
  assert.equal(
    paraCentavos(r.lucro_bruto) - paraCentavos(r.despesas) - paraCentavos(r.taxas_cartao!),
    paraCentavos(r.resultado),
  );
});

test('mês sem devolução: nada de linha zerada', () => {
  const semDevolucao: ResumoFinanceiro = {
    ...NOVEMBRO,
    devolucoes: '0.00',
    faturamento_liquido: '15129.90',
    cmv_devolvido: '0.00',
    pecas_devolvidas: 0,
    lucro_bruto: '8797.90',
    taxas_cartao: '312.40',
    resultado: '-30.70',
  };
  const { linhas } = contasDoResumo(semDevolucao);
  assert.deepEqual(
    linhas.map((l) => l.rotulo),
    ['Faturamento', 'Custo das peças vendidas', 'Lucro bruto', 'Despesas', 'Taxas de cartão'],
  );
  const conta = contaDaTela(linhas);
  assert.equal(conta.ateOSubtotal, conta.subtotal);
  assert.equal(conta.depois, -3070);
});

test('peça devolvida com defeito (não voltou ao estoque): o custo continua contando', () => {
  const comDefeito: ResumoFinanceiro = {
    ...NOVEMBRO,
    cmv_devolvido: '0.00',
    lucro_bruto: '8459.29',
    resultado: '-56.91',
  };
  const { linhas } = contasDoResumo(comDefeito);
  assert.ok(!linhas.some((l) => l.rotulo.startsWith('Custo das peças que voltaram')));
  const conta = contaDaTela(linhas);
  assert.equal(conta.ateOSubtotal, conta.subtotal);
  assert.equal(conta.depois, -5691);
});

test('servidor sem taxa de cartão: a linha e a parte da fórmula somem', () => {
  const { taxas_cartao: _fora, ...semTaxas } = NOVEMBRO;
  const contas = contasDoResumo(semTaxas);
  assert.ok(!contas.linhas.some((l) => l.rotulo === 'Taxas de cartão'));
  assert.equal(contas.formula, 'Lucro bruto − despesas');
  assert.equal(contaDaTela(contas.linhas).depois, paraCentavos(NOVEMBRO.resultado));
});

/** O resumo de `/contas-pagar/resumo`: as faixas são disjuntas (vencidas × de hoje a +7 dias). */
function contas(vencidas: [number, string], semana: [number, string]): ResumoContas {
  return {
    hoje: '2026-11-18',
    vencidas: { quantidade: vencidas[0], valor: vencidas[1] },
    proximos_7_dias: { quantidade: semana[0], valor: semana[1] },
    em_aberto: { quantidade: vencidas[0] + semana[0], valor: '0.00' },
  };
}

/** O `Intl` separa "R$" do número com espaço sem quebra; aqui a comparação é com o texto lido. */
const lido = (texto: string | null) => texto?.replace(/\u00a0/g, ' ') ?? null;

test('aviso de boleto: cada faixa com o seu valor — o vencido não leva a semana junto', () => {
  // Um boleto de R$ 500,00 vencido ontem e dois de R$ 500,00 nesta semana: antes, "1 conta de
  // fornecedor vencida — R$ 1.500,00", enquanto Contas a pagar mostrava Vencidas R$ 500,00.
  const ambos = lido(avisoDeContasAPagar(contas([1, '500.00'], [2, '1000.00'])));
  assert.equal(ambos, '1 conta de fornecedor vencida (R$ 500,00) e 2 vencendo nos próximos 7 dias (R$ 1.000,00)');
  assert.doesNotMatch(ambos ?? '', /1\.500/);
  assert.equal(lido(avisoDeContasAPagar(contas([2, '750.50'], [0, '0.00']))), '2 contas de fornecedor vencidas — R$ 750,50');
  assert.equal(lido(avisoDeContasAPagar(contas([0, '0.00'], [1, '320.00']))), '1 conta de fornecedor nos próximos 7 dias — R$ 320,00');
  assert.equal(avisoDeContasAPagar(contas([0, '0.00'], [0, '0.00'])), null);
  assert.equal(avisoDeContasAPagar(undefined), null);
});

test('comissão e perda entram na conta; pendência nomeada, nunca zero silencioso', () => {
  const r: ResumoFinanceiro = { ...NOVEMBRO, comissoes: '100.00', perdas_estoque: '20.00',
    resultado: '-36.91', vendas_sem_custo: 2, valor_sem_custo: '300.00',
    pagamentos_sem_taxa: 1, valor_sem_taxa: '150.00', resultado_completo: false,
    nao_incluido: ['imposto'], margem_bruta_pct: null };
  const c = contasDoResumo(r);
  assert.equal(contaDaTela(c.linhas).depois, paraCentavos(r.resultado));
  assert.match(c.formula, /comissões − perdas/);
  const p = pendenciasDoResumo(r).join(' | ');
  assert.match(p, /incompleto/); assert.match(p, /2 vendas sem custo/);
  assert.match(p, /sem taxa/); assert.match(p, /imposto/);
  assert.deepEqual(pendenciasDoResumo(NOVEMBRO), []); // servidor velho: nada inventado
});
