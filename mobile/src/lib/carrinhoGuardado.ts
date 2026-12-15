/**
 * O carrinho que sobrevive a fechar o app — por usuário E servidor.
 *
 * Guarda itens, desconto e o `client_uuid` (a mesma venda continua a mesma: reenvio
 * depois de timeout não duplica). Pagamento NÃO vai para o disco: código de vale e
 * divisão de cobrança são do momento, e o app é online-only — retomar é remontar a
 * cobrança com o carrinho de pé, não vender offline.
 */

export interface ItemGuardado {
  varianteId: number;
  produto: string;
  tamanho: string;
  cor: string;
  codigoBarras: string;
  precoUnitario: number;
  quantidade: number;
  saldoDisponivel: number;
}

export interface CarrinhoGuardado {
  clientUuid: string;
  itens: ItemGuardado[];
  desconto: number;
}

/** Chave por servidor+usuário: outra loja ou outra pessoa nunca herda o carrinho. */
export function chaveDoCarrinho(servidor: string, usuarioId: number): string {
  let h = 5381;
  for (const c of servidor) h = ((h << 5) + h + c.charCodeAt(0)) >>> 0;
  return `loja.carrinho.${h.toString(36)}.${usuarioId}`;
}

export function lerCarrinhoGuardado(texto: string | null): CarrinhoGuardado | null {
  if (!texto) return null;
  try {
    const d = JSON.parse(texto) as Partial<CarrinhoGuardado>;
    if (typeof d.clientUuid !== 'string' || !d.clientUuid || !Array.isArray(d.itens)) return null;
    const itens = d.itens.filter(
      (i): i is ItemGuardado =>
        !!i &&
        Number.isInteger(i.varianteId) &&
        Number.isInteger(i.quantidade) &&
        i.quantidade > 0 &&
        Number.isInteger(i.precoUnitario) &&
        i.precoUnitario >= 0 &&
        typeof i.produto === 'string',
    );
    if (itens.length !== d.itens.length) return null; // metade corrompida não vira carrinho
    const desconto = Number.isInteger(d.desconto) && (d.desconto ?? 0) >= 0 ? d.desconto! : 0;
    const subtotal = itens.reduce((s, i) => s + i.precoUnitario * i.quantidade, 0);
    return { clientUuid: d.clientUuid, itens, desconto: Math.min(desconto, subtotal) };
  } catch {
    return null;
  }
}

/** SecureStore não gosta de valor grande: o texto vai em pedaços numerados. */
export const TAMANHO_DO_PEDACO = 1400;
export function pedacos(texto: string): string[] {
  const partes: string[] = [];
  for (let i = 0; i < texto.length; i += TAMANHO_DO_PEDACO)
    partes.push(texto.slice(i, i + TAMANHO_DO_PEDACO));
  return partes.length ? partes : [''];
}
