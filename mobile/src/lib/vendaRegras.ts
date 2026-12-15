/**
 * As réguas da venda que a tela mostra — quem DECIDE é o servidor.
 *
 * Teto de desconto por cargo, vencimento do fiado e a leitura da recusa nomeada de
 * aprovação. Servidor velho sem tetos: a tela não chuta número nenhum (teto `null`),
 * e se o servidor recusar pedindo aprovação, a tela abre a aprovação do mesmo jeito.
 */

import type { ConfiguracaoPublica, Papel } from '../api/tipos';
import type { Centavos } from './money';

/** Teto do cargo em %, ou `null` (dono sem teto, servidor sem o campo, papel estranho). */
export function tetoDeDesconto(
  papel: Papel | undefined,
  config: Partial<ConfiguracaoPublica> | null | undefined,
): number | null {
  const bruto =
    papel === 'VENDEDOR'
      ? config?.desconto_teto_vendedora
      : papel === 'SUPERVISORA'
        ? config?.desconto_teto_supervisora
        : papel === 'GERENTE'
          ? config?.desconto_teto_gerente
          : undefined;
  if (bruto === undefined || bruto === null || bruto === '') return null;
  const n = Number(String(bruto).replace(',', '.'));
  return Number.isFinite(n) && n >= 0 ? n : null;
}

/** Desconto acima do teto conhecido? Conta em centavos, sem float no dinheiro. */
export function descontoAcimaDoTeto(
  subtotal: Centavos,
  desconto: Centavos,
  tetoPct: number | null,
): boolean {
  if (tetoPct === null || subtotal <= 0 || desconto <= 0) return false;
  // desconto/subtotal > teto/100, cruzado para não dividir dinheiro.
  return desconto * 10000 > subtotal * Math.round(tetoPct * 100);
}

/**
 * A recusa do servidor é "precisa de aprovação"? Contrato: recusa NOMEADA. Aceita os
 * nomes combinados e o `detail.precisa_aprovacao`, sem adivinhar por texto de mensagem.
 */
export function precisaDeAprovacao(
  codigo: string | null,
  detalhe: Record<string, unknown> | null,
): boolean {
  if (detalhe?.precisa_aprovacao === true) return true;
  return (
    codigo === 'APROVACAO_NECESSARIA' ||
    codigo === 'PRECISA_APROVACAO' ||
    codigo === 'DESCONTO_ACIMA_DO_TETO' ||
    codigo === 'FIADO_ACIMA_DO_LIMITE' ||
    codigo === 'LIMITE_DE_CREDITO'
  );
}

/** "20/01/2027" → "2027-01-20", de hoje em diante. `null` = data impossível ou passada. */
export function vencimentoFiadoISO(texto: string, hoje: Date = new Date()): string | null {
  const d = texto.replace(/\D/g, '');
  if (d.length !== 8) return null;
  const [dia, mes, ano] = [Number(d.slice(0, 2)), Number(d.slice(2, 4)), Number(d.slice(4))];
  if (mes < 1 || mes > 12 || dia < 1 || dia > new Date(Date.UTC(ano, mes, 0)).getUTCDate())
    return null;
  const iso = `${ano}-${String(mes).padStart(2, '0')}-${String(dia).padStart(2, '0')}`;
  const hojeIso = `${hoje.getFullYear()}-${String(hoje.getMonth() + 1).padStart(2, '0')}-${String(hoje.getDate()).padStart(2, '0')}`;
  return iso >= hojeIso ? iso : null;
}

/** Estado de uma consulta sem mentir: erro nunca é vazio, vazio é só confirmado. */
export type EstadoDaConsulta = 'carregando' | 'erro' | 'vazio' | 'pronto';
export function estadoDaConsulta(c: {
  isPending?: boolean;
  isFetching?: boolean;
  isError?: boolean;
  temDado: boolean;
  vazio: boolean;
}): EstadoDaConsulta {
  if (c.isError && !c.temDado) return 'erro';
  if (!c.temDado) return 'carregando';
  return c.vazio ? 'vazio' : 'pronto';
}

/** "atualizado às 14:32" do carimbo do React Query; sem carimbo, nada. */
export function carimboDeAtualizacao(dataUpdatedAt: number | undefined): string | null {
  if (!dataUpdatedAt) return null;
  const d = new Date(dataUpdatedAt);
  return `atualizado às ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}
