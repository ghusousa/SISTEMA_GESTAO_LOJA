/**
 * Estado compartilhado, sem framework: um objeto e quem quiser ser avisado se inscreve.
 *
 * Só entra aqui o que mais de uma tela precisa enxergar: a sessão (quem está logado) e o
 * carrinho do PDV (que não pode sumir se a pessoa abrir o catálogo para conferir um preço
 * no meio da venda). Todo o resto é estado local da view.
 */

import { nomeNaRaiz } from './raiz.js';

function criarStore(inicial) {
  let estado = inicial;
  const inscritos = new Set();

  return {
    get() {
      return estado;
    },
    set(parcial) {
      const anterior = estado;
      estado = typeof parcial === 'function' ? parcial(estado) : { ...estado, ...parcial };
      if (estado !== anterior) inscritos.forEach((fn) => fn(estado));
    },
    inscrever(fn) {
      inscritos.add(fn);
      return () => inscritos.delete(fn);
    },
  };
}

/** Quem está logado. `carregando` cobre o instante entre abrir a página e renovar a sessão. */
export const sessao = criarStore({ usuario: null, carregando: true });

// Quem pode o quê mora em `permissoes.js`. Aqui ficou só quem está logado: perguntar
// pelo cargo levava a checagens espalhadas que não sobreviveram a quatro papéis.

/**
 * Carrinho do PDV. Itens são `{ variante_id, produto, tamanho, cor, codigo_barras,
 * preco_unitario (centavos), quantidade, saldo }`; desconto em centavos.
 */
export const carrinho = criarStore({ itens: [], desconto: 0, clientUuid: null });

export function novoClientUuid() {
  // crypto.randomUUID existe em todo navegador atual; o fallback cobre http em rede local,
  // onde o contexto não é seguro e a API some.
  if (globalThis.crypto?.randomUUID) return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const hex = [...b].map((n) => n.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export const carrinhoVazio = () => carrinho.get().itens.length === 0;

/** Soma dos itens, antes do desconto. */
export function subtotalCarrinho() {
  return carrinho.get().itens.reduce((t, i) => t + i.preco_unitario * i.quantidade, 0);
}

/**
 * Total a cobrar. O desconto é limitado ao subtotal aqui — se a pessoa tirar um item
 * depois de dar desconto, o desconto órfão não pode virar uma venda de R$ 0,00.
 */
export function totalCarrinho() {
  const subtotal = subtotalCarrinho();
  return Math.max(0, subtotal - Math.min(carrinho.get().desconto, subtotal));
}

export function descontoEfetivo() {
  return Math.min(carrinho.get().desconto, subtotalCarrinho());
}

export function limparCarrinho() {
  carrinho.set({ itens: [], desconto: 0, clientUuid: null });
}

/**
 * Conferência da entrada de mercadoria, pelo mesmo motivo do carrinho.
 *
 * Bipar trinta peças e descobrir que a de número trinta e uma ainda não está cadastrada é
 * rotina, não exceção. Antes, ir cadastrar significava perder as trinta e recomeçar a
 * sacola inteira — o que na prática ensina a não cadastrar. Itens são
 * `{ variante_id, produto, tamanho, cor, codigo_barras, quantidade, custo }`.
 */
export const conferencia = criarStore({
  itens: [], fornecedor: '', observacao: '', clientUuid: null, nota: null, voltarAoPdv: null,
});

/** Contagem do inventário em curso: F5 no meio da arara não perde o que foi bipado. */
export const inventario = criarStore({ itens: [], observacao: '' });

/** A nota do fornecedor vai junto: o próximo turno não herda o boleto de outra compra. */
export function limparConferencia() {
  conferencia.set({ itens: [], fornecedor: '', observacao: '', clientUuid: null, nota: null, voltarAoPdv: null, etiquetas: [] });
}

export function limparTudoDaSessao() {
  limparCarrinho();
  limparConferencia();
  inventario.set({ itens: [], observacao: '' });
}

/* ---------------------------------------------------------- rascunho que sobrevive */

/**
 * Carrinho e conferência guardados no navegador, por usuário.
 *
 * F5, queda do navegador ou o computador reiniciando no meio da sacola não podem custar
 * a venda inteira — e o `clientUuid` vai junto de propósito: se a venda gravou e a
 * resposta se perdeu, remontar com a mesma chave é replay no servidor, não venda nova.
 * A chave leva o id de quem estava trabalhando: o próximo turno nunca herda o rascunho
 * de outra pessoa. Sair pelo botão limpa antes de encerrar, então o vazio é o que fica.
 */
const RASCUNHOS = [
  ['carrinho', carrinho, { itens: [], desconto: 0, clientUuid: null }],
  ['conferencia', conferencia, { itens: [], fornecedor: '', observacao: '', clientUuid: null, nota: null, voltarAoPdv: null, etiquetas: [] }],
  ['inventario', inventario, { itens: [], observacao: '' }],
];
let donoDoRascunho = null;
let restaurando = false;

function chaveDoRascunho(nome) {
  return donoDoRascunho ? `loja:rascunho:${donoDoRascunho}:${nome}` : null;
}

for (const [nome, store] of RASCUNHOS) {
  store.inscrever((estado) => {
    const chave = chaveDoRascunho(nome);
    if (!chave || restaurando) return;
    try {
      localStorage.setItem(nomeNaRaiz(chave), JSON.stringify(estado));
    } catch {
      // Navegador sem espaço ou em modo privado: o rascunho volta a ser só memória,
      // como era. Travar a venda por causa do guarda seria pior que não guardar.
    }
  });
}

sessao.inscrever(({ usuario }) => {
  const id = usuario?.id ?? null;
  if (id === donoDoRascunho) return;
  donoDoRascunho = id;
  if (!id) return;
  restaurando = true;
  try {
    for (const [nome, store, vazio] of RASCUNHOS) {
      let guardado = null;
      try {
        guardado = JSON.parse(localStorage.getItem(nomeNaRaiz(chaveDoRascunho(nome))) || 'null');
      } catch {
        guardado = null;
      }
      // Sem rascunho desta pessoa, o estado zera: memória do turno anterior nunca
      // atravessa para quem entrou depois, mesmo sem passar pelo botão Sair.
      store.set(guardado && Array.isArray(guardado.itens) ? { ...vazio, ...guardado } : vazio);
    }
  } finally {
    restaurando = false;
  }
});
