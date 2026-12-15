/**
 * Carrinho do PDV.
 *
 * Vive só no aparelho até a venda ser confirmada, então é Zustand e não React Query.
 * Todo valor aqui é INTEIRO DE CENTAVOS: a conta do balcão não pode ter erro de float.
 *
 * O `clientUuid` nasce junto com o carrinho e acompanha a venda até o POST. É o que faz
 * um toque duplo em "confirmar", ou um retry depois de timeout, não virar venda duplicada.
 */

import { create } from 'zustand';

import type { FormaPagamento, VarianteLookup } from '@/api/tipos';
import { gerarUuid } from '@/lib/uuid';
import { apagarCarrinho, gravarCarrinho, lerCarrinho } from '@/api/carrinho';
import { chaveDoCarrinho, lerCarrinhoGuardado } from '@/lib/carrinhoGuardado';
import type { Centavos } from '@/lib/money';

export interface ItemCarrinho {
  varianteId: number;
  produto: string;
  tamanho: string;
  cor: string;
  codigoBarras: string;
  precoUnitario: Centavos;
  quantidade: number;
  saldoDisponivel: number;
}

export interface PagamentoCarrinho {
  forma: FormaPagamento;
  valor: Centavos;
}

interface CartState {
  clientUuid: string;
  itens: ItemCarrinho[];
  desconto: Centavos;
  pagamentos: PagamentoCarrinho[];
  /** Só para o troco na tela; não vai para a API. */
  recebidoEmDinheiro: Centavos;

  adicionar: (peca: VarianteLookup, precoCentavos: Centavos) => ResultadoAdicao;
  alterarQuantidade: (varianteId: number, quantidade: number) => void;
  remover: (varianteId: number) => void;
  definirDesconto: (valor: Centavos) => void;
  definirPagamentos: (pagamentos: PagamentoCarrinho[]) => void;
  definirRecebido: (valor: Centavos) => void;
  limpar: () => void;
  /** Preços/saldos novos do servidor, sem refazer o carrinho (preço mudou no meio). */
  atualizarPrecos: (novos: { varianteId: number; precoUnitario: Centavos; saldoDisponivel: number }[]) => void;
  /** Liga o carrinho a servidor+usuário e retoma o guardado, com o mesmo client_uuid. */
  ligarDono: (servidor: string, usuarioId: number) => Promise<void>;
  /** Sai da memória sem apagar o disco: a mesma pessoa, ao voltar, acha o carrinho. */
  desligar: () => void;
  /** Falha do cofre ao guardar/ler, nomeada para a tela — nunca engolida. */
  avisoDoCofre: string | null;

  subtotal: () => Centavos;
  total: () => Centavos;
  totalPago: () => Centavos;
  restante: () => Centavos;
  quantidadePecas: () => number;
}

export type ResultadoAdicao =
  | { ok: true; quantidade: number }
  | { ok: false; motivo: 'sem_saldo'; disponivel: number };

const estadoInicial = () => ({
  clientUuid: gerarUuid(),
  itens: [] as ItemCarrinho[],
  desconto: 0,
  pagamentos: [] as PagamentoCarrinho[],
  recebidoEmDinheiro: 0,
});

/**
 * O que precisa ser reavaliado sempre que os itens mudam.
 *
 * O desconto é o perigoso: aplicar R$ 150 num carrinho de R$ 200 e depois tirar o vestido
 * de R$ 150 deixaria um desconto maior que o subtotal, e a venda fecharia em R$ 0,00 com o
 * botão "Cobrar" habilitado. O desconto acompanha o carrinho para baixo.
 */
function aoMudarItens(itens: ItemCarrinho[], descontoAtual: Centavos) {
  const subtotal = itens.reduce((total, i) => total + i.precoUnitario * i.quantidade, 0);
  return {
    desconto: itens.length === 0 ? 0 : Math.min(descontoAtual, subtotal),
    // Mexer nos itens invalida a divisão de pagamento montada antes.
    pagamentos: [] as PagamentoCarrinho[],
    recebidoEmDinheiro: 0,
  };
}

let chaveAtual: string | null = null;
let gravacao: Promise<void> = Promise.resolve();
let trocandoDono = false;

export const useCartStore = create<CartState>((set, get) => ({
  ...estadoInicial(),
  avisoDoCofre: null,

  adicionar(peca, precoCentavos) {
    const existente = get().itens.find((i) => i.varianteId === peca.variante_id);
    const desejada = (existente?.quantidade ?? 0) + 1;

    // Bloqueia no carrinho: a API recusaria a venda e o vendedor descobriria só na cobrança.
    if (desejada > peca.saldo) {
      return { ok: false, motivo: 'sem_saldo', disponivel: peca.saldo };
    }

    set((estado) => {
      const itens = existente
        ? estado.itens.map((i) =>
            i.varianteId === peca.variante_id
              ? // O saldo vem do lookup mais recente: se outra venda mexeu no estoque,
                // o carrinho passa a respeitar o número novo.
                { ...i, quantidade: desejada, saldoDisponivel: peca.saldo }
              : i,
          )
        : [
            ...estado.itens,
            {
              varianteId: peca.variante_id,
              produto: peca.produto,
              tamanho: peca.tamanho,
              cor: peca.cor,
              codigoBarras: peca.codigo_barras,
              precoUnitario: precoCentavos,
              quantidade: 1,
              saldoDisponivel: peca.saldo,
            },
          ];
      return { itens, ...aoMudarItens(itens, estado.desconto) };
    });
    return { ok: true, quantidade: desejada };
  },

  alterarQuantidade(varianteId, quantidade) {
    if (quantidade <= 0) {
      get().remover(varianteId);
      return;
    }
    set((estado) => {
      const itens = estado.itens.map((i) =>
        i.varianteId === varianteId
          ? { ...i, quantidade: Math.min(quantidade, i.saldoDisponivel) }
          : i,
      );
      return { itens, ...aoMudarItens(itens, estado.desconto) };
    });
  },

  remover(varianteId) {
    set((estado) => {
      const itens = estado.itens.filter((i) => i.varianteId !== varianteId);
      return { itens, ...aoMudarItens(itens, estado.desconto) };
    });
  },

  definirDesconto(valor) {
    const subtotal = get().subtotal();
    set({
      desconto: Math.max(0, Math.min(valor, subtotal)),
      pagamentos: [],
      recebidoEmDinheiro: 0,
    });
  },

  definirPagamentos(pagamentos) {
    set({ pagamentos });
  },

  definirRecebido(valor) {
    set({ recebidoEmDinheiro: valor });
  },

  limpar() {
    // UUID novo: a próxima venda é outra venda. O guardado sai junto.
    set(estadoInicial());
    const chave = chaveAtual;
    if (chave) {
      gravacao = gravacao.then(() => apagarCarrinho(chave)).catch(() =>
        set({ avisoDoCofre: 'Não deu para apagar o carrinho guardado neste aparelho.' }),
      );
    }
  },

  atualizarPrecos(novos) {
    const porId = new Map(novos.map((n) => [n.varianteId, n]));
    set((estado) => {
      const itens = estado.itens.map((i) => {
        const n = porId.get(i.varianteId);
        return n ? { ...i, precoUnitario: n.precoUnitario, saldoDisponivel: n.saldoDisponivel } : i;
      });
      return { itens, ...aoMudarItens(itens, estado.desconto) };
    });
  },

  async ligarDono(servidor, usuarioId) {
    const chave = chaveDoCarrinho(servidor, usuarioId);
    if (chave === chaveAtual) return;
    chaveAtual = chave;
    trocandoDono = true;
    set({ ...estadoInicial(), avisoDoCofre: null });
    trocandoDono = false;
    try {
      const guardado = lerCarrinhoGuardado(await lerCarrinho(chave));
      // Só aplica se ninguém trocou de dono no meio da leitura.
      if (guardado && chaveAtual === chave && guardado.itens.length) {
        set({
          clientUuid: guardado.clientUuid,
          itens: guardado.itens,
          desconto: guardado.desconto,
          pagamentos: [],
          recebidoEmDinheiro: 0,
        });
      }
    } catch {
      set({ avisoDoCofre: 'Não deu para ler o carrinho guardado neste aparelho.' });
    }
  },

  desligar() {
    chaveAtual = null;
    set({ ...estadoInicial(), avisoDoCofre: null });
  },

  subtotal() {
    return get().itens.reduce((total, i) => total + i.precoUnitario * i.quantidade, 0);
  },

  total() {
    return Math.max(0, get().subtotal() - get().desconto);
  },

  totalPago() {
    return get().pagamentos.reduce((total, p) => total + p.valor, 0);
  },

  restante() {
    return get().total() - get().totalPago();
  },

  quantidadePecas() {
    return get().itens.reduce((total, i) => total + i.quantidade, 0);
  },
}));

// Cada mexida guarda (em fila). Esvaziar apaga o guardado; trocar de dono/desligar, não.
useCartStore.subscribe((estado, anterior) => {
  if (estado.itens === anterior.itens && estado.desconto === anterior.desconto && estado.clientUuid === anterior.clientUuid) return;
  const chave = chaveAtual;
  if (!chave || trocandoDono) return;
  if (estado.itens.length === 0) {
    // Tirou a última peça: o guardado sai junto, senão o carrinho ressuscita ao reabrir.
    if (anterior.itens.length > 0)
      gravacao = gravacao.then(() => apagarCarrinho(chave)).catch(() =>
        useCartStore.setState({ avisoDoCofre: 'Não deu para apagar o carrinho guardado neste aparelho.' }));
    return;
  }
  const texto = JSON.stringify({
    clientUuid: estado.clientUuid,
    itens: estado.itens,
    desconto: estado.desconto,
  });
  gravacao = gravacao
    .then(() => gravarCarrinho(chave, texto))
    .catch(() =>
      useCartStore.setState({
        avisoDoCofre: 'O carrinho não está sendo guardado neste aparelho (cofre indisponível).',
      }),
    );
});
