/**
 * Os defeitos de tela da auditoria de 14/12/2026, no caso que falhava:
 * grade que se apagava, filtro que só mudava a URL, papel desconhecido ganhando
 * acesso de vendedora e resultado bonito escondendo custo que falta.
 */

import assert from 'node:assert/strict';
import { test } from 'node:test';

import { aplicarQuantidade } from '../../web/js/tabela-conferencia.js';
import { papelPode, PODE } from '../../web/js/permissoes.js';
import { cartoesDoResumo } from '../../web/js/views/relatorios-resumo.js';

test('primeira quantidade da grade nova não apaga M, G e GG', () => {
  const grade = ['P', 'M', 'G', 'GG'].map((t, i) => ({ variante_id: i + 1, tamanho: t, quantidade: 0 }));
  const depois = aplicarQuantidade(grade, 1, () => 10);
  assert.equal(depois.length, 4);
  assert.deepEqual(depois.map((i) => i.quantidade), [10, 0, 0, 0]);
  assert.equal(aplicarQuantidade(depois, 1, (q) => q - 99)[0].quantidade, 0);
});

test('papel desconhecido não recebe nada', () => {
  assert.equal(papelPode('ESTAGIARIO', PODE.ATENDER_CLIENTE), false);
  assert.equal(papelPode(undefined, PODE.ATENDER_CLIENTE), false);
  assert.equal(papelPode('VENDEDOR', PODE.ATENDER_CLIENTE), true);
  assert.equal(papelPode('SUPERVISORA', PODE.CORRIGIR_ESTOQUE), true);
});

test('navegarConsulta mescla filtros e recarrega a tela', async () => {
  let hash = '#/auditoria?inicio=2026-12-01&acao=VENDA&page=3';
  globalThis.location = { get hash() { return hash; }, set hash(v) { hash = v; } };
  globalThis.history = { replaceState: (_a, _b, url) => { hash = url; } };
  const { navegarConsulta, consultaAtual } = await import('../../web/js/router.js?teste=1');
  // Sem roteador iniciado, aplicar() para na sessão carregando; o que se prova aqui é
  // a query: paginar não apaga os outros filtros e undefined tira a chave.
  navegarConsulta({ page: 2 });
  assert.deepEqual(consultaAtual(), { inicio: '2026-12-01', acao: 'VENDA', page: '2' });
  navegarConsulta({ acao: undefined, page: undefined });
  assert.deepEqual(consultaAtual(), { inicio: '2026-12-01' });
});

test('resultado incompleto nomeia custo e taxa que faltam, margem sem base não é zero', () => {
  const html = String(cartoesDoResumo({
    faturamento: '1000.00', devolucoes: '0.00', custo_mercadoria_vendida: '300.00',
    cmv_devolvido: '0.00', lucro_bruto: '700.00', despesas: '100.00', taxas_cartao: '10.00',
    comissoes: '50.00', perdas_estoque: '20.00', resultado: '520.00',
    resultado_completo: false, vendas_sem_custo: 2, valor_sem_custo: '400.00',
    pagamentos_sem_taxa: 1, valor_sem_taxa: '200.00', nao_incluido: ['imposto'],
    margem_bruta_pct: null, quantidade_vendas: 5, quantidade_pecas: 6,
    ticket_medio: '200.00', vendas_canceladas: 0,
  }));
  assert.match(html, /Resultado \(incompleto\)/);
  assert.match(html, /sem custo conhecido/);
  assert.match(html, /sem taxa cadastrada/);
  assert.match(html, /Não incluído neste número: imposto/);
  assert.match(html, /margem sem base/);
  assert.match(html, /Comissões/);
  assert.match(html, /Perdas de estoque/);
});

import { centavosDoTexto, formatarPercentual } from '../../web/js/dinheiro.js';
import { combinacoesDaGrade } from '../../web/js/grade-matriz.js';
import { precisaAprovacao } from '../../web/js/aprovacao.js';

test('dinheiro inválido não vira zero; válido colado entra inteiro', () => {
  assert.equal(centavosDoTexto('abc'), null);
  assert.equal(centavosDoTexto('12,345'), null);
  assert.equal(centavosDoTexto(''), null);
  assert.equal(centavosDoTexto('1.2.3'), null);
  assert.equal(centavosDoTexto('R$ 2.500,00'), 250000);
  assert.equal(centavosDoTexto('149,90'), 14990);
  assert.equal(centavosDoTexto('149.90'), 14990);
  assert.equal(centavosDoTexto('150'), 15000);
  assert.equal(formatarPercentual(null), '—');
  assert.equal(formatarPercentual('x'), '—');
});

test('matriz tamanho × cor sem duplicar o que já está na grade', () => {
  assert.equal(combinacoesDaGrade('P, M, G', 'Preto, Branco').length, 6);
  assert.deepEqual(combinacoesDaGrade('P', ''), [{ tamanho: 'P', cor: 'Única' }]);
  assert.equal(combinacoesDaGrade('P, M', 'Preto', [{ tamanho: 'p', cor: 'preto' }]).length, 1);
  assert.deepEqual(combinacoesDaGrade('', 'Preto'), []);
});

test('só o código nomeado do servidor pede aprovação', () => {
  assert.equal(precisaAprovacao({ code: 'APROVACAO_NECESSARIA' }), true);
  assert.equal(precisaAprovacao({ code: 'SEM_REDE', status: 0 }), false);
  assert.equal(precisaAprovacao({ code: 'VALIDACAO', status: 422 }), false);
});

test('rascunho é por usuário: F5 restaura, outro turno não herda', async () => {
  const dados = new Map();
  globalThis.localStorage = {
    getItem: (k) => dados.get(k) ?? null,
    setItem: (k, v) => dados.set(k, v),
  };
  const { sessao, carrinho, inventario } = await import('../../web/js/store.js?teste=rascunho');
  sessao.set({ usuario: { id: 1 }, carregando: false });
  carrinho.set({ itens: [{ variante_id: 9, quantidade: 2 }], desconto: 500, clientUuid: 'u-1' });
  inventario.set({ itens: [{ variante_id: 9, contado: 3 }], observacao: 'arara' });
  sessao.set({ usuario: { id: 2 }, carregando: false });
  assert.deepEqual(carrinho.get().itens, []);
  assert.deepEqual(inventario.get().itens, []);
  sessao.set({ usuario: { id: 1 }, carregando: false });
  assert.equal(carrinho.get().itens[0].quantidade, 2);
  assert.equal(carrinho.get().clientUuid, 'u-1'); // replay, não venda nova
  assert.equal(inventario.get().itens[0].contado, 3);
});
