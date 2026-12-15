import assert from 'node:assert/strict';
import test from 'node:test';

import { chaveDoCarrinho, lerCarrinhoGuardado, pedacos } from './carrinhoGuardado';

const C = {
  clientUuid: 'u-1',
  desconto: 500,
  itens: [
    { varianteId: 1, produto: 'Vestido', tamanho: 'M', cor: 'Preto', codigoBarras: '789', precoUnitario: 10000, quantidade: 2, saldoDisponivel: 3 },
  ],
};

test('ida e volta preserva client_uuid, itens e desconto', () => {
  assert.deepEqual(lerCarrinhoGuardado(JSON.stringify(C)), C);
});
test('chave separa servidor e usuário', () => {
  assert.notEqual(chaveDoCarrinho('http://192.168.0.10', 1), chaveDoCarrinho('http://192.168.0.10', 2));
  assert.notEqual(chaveDoCarrinho('http://192.168.0.10', 1), chaveDoCarrinho('https://loja.x', 1));
  assert.equal(chaveDoCarrinho('http://a', 1), chaveDoCarrinho('http://a', 1));
});
test('corrompido ou metade inválida não vira carrinho; desconto não passa do subtotal', () => {
  assert.equal(lerCarrinhoGuardado('{'), null);
  assert.equal(lerCarrinhoGuardado(JSON.stringify({ ...C, itens: [{ varianteId: 'x' }] })), null);
  assert.equal(lerCarrinhoGuardado(JSON.stringify({ ...C, desconto: 999999 }))?.desconto, 20000);
});
test('pedaços remontam o texto inteiro', () => {
  const t = 'x'.repeat(5000);
  assert.equal(pedacos(t).join(''), t);
  assert.ok(pedacos(t).every((p) => p.length <= 1400));
});
