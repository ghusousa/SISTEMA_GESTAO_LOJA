import assert from 'node:assert/strict';
import test from 'node:test';

import {
  carimboDeAtualizacao,
  descontoAcimaDoTeto,
  estadoDaConsulta,
  precisaDeAprovacao,
  tetoDeDesconto,
  vencimentoFiadoISO,
} from './vendaRegras';

const CONFIG = {
  desconto_teto_vendedora: '5.00',
  desconto_teto_supervisora: '10',
  desconto_teto_gerente: '20.5',
};

test('teto por cargo; dono, servidor velho e papel estranho sem chute', () => {
  assert.equal(tetoDeDesconto('VENDEDOR', CONFIG), 5);
  assert.equal(tetoDeDesconto('SUPERVISORA', CONFIG), 10);
  assert.equal(tetoDeDesconto('GERENTE', CONFIG), 20.5);
  assert.equal(tetoDeDesconto('ADMIN', CONFIG), null);
  assert.equal(tetoDeDesconto('VENDEDOR', {}), null);
  assert.equal(tetoDeDesconto(undefined, CONFIG), null);
});

test('acima do teto é centavo a centavo: no teto passa, um centavo além não', () => {
  assert.equal(descontoAcimaDoTeto(10000, 500, 5), false);
  assert.equal(descontoAcimaDoTeto(10000, 501, 5), true);
  assert.equal(descontoAcimaDoTeto(10000, 9999, null), false);
  assert.equal(descontoAcimaDoTeto(0, 100, 5), false);
});

test('recusa nomeada de aprovação, sem adivinhar por mensagem', () => {
  assert.equal(precisaDeAprovacao('APROVACAO_NECESSARIA', null), true);
  assert.equal(precisaDeAprovacao('DESCONTO_ACIMA_DO_TETO', null), true);
  assert.equal(precisaDeAprovacao('FIADO_ACIMA_DO_LIMITE', null), true);
  assert.equal(precisaDeAprovacao('OUTRO', { precisa_aprovacao: true }), true);
  assert.equal(precisaDeAprovacao('ESTOQUE_INSUFICIENTE', null), false);
  assert.equal(precisaDeAprovacao(null, null), false);
});

test('vencimento do fiado: data real, de hoje em diante, sem inventar', () => {
  const hoje = new Date(2026, 11, 14);
  assert.equal(vencimentoFiadoISO('14/12/2026', hoje), '2026-12-14');
  assert.equal(vencimentoFiadoISO('20012027', hoje), '2027-01-20');
  assert.equal(vencimentoFiadoISO('13/12/2026', hoje), null);
  assert.equal(vencimentoFiadoISO('31/02/2027', hoje), null);
  assert.equal(vencimentoFiadoISO('', hoje), null);
});

test('erro não é vazio; vazio só confirmado; carimbo nomeia a hora', () => {
  assert.equal(estadoDaConsulta({ isError: true, temDado: false, vazio: true }), 'erro');
  assert.equal(estadoDaConsulta({ temDado: false, vazio: true }), 'carregando');
  assert.equal(estadoDaConsulta({ temDado: true, vazio: true }), 'vazio');
  assert.equal(estadoDaConsulta({ isError: true, temDado: true, vazio: false }), 'pronto');
  assert.equal(carimboDeAtualizacao(0), null);
  assert.match(carimboDeAtualizacao(Date.now()) ?? '', /^atualizado às \d{2}:\d{2}$/);
});
