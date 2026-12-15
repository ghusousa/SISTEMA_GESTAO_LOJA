/**
 * O que vai em cada campo "contado" da conferência de caixa.
 *
 * O campo nasce VAZIO (auditoria 2026-12-14): pré-preencher com o esperado — e ainda
 * seguir o esperado a cada consulta — transformava a conferência num carimbo, e fechar
 * sem contar gravava "bateu" sempre. Só o dia JÁ fechado parte do contado gravado (é o
 * que foi contado, não o esperado). O que a pessoa digitou é dela e não muda.
 *
 * Separado da tela para poder testar, como as regras do leitor em `leitura.ts`.
 */

import { formatar, paraCentavos } from './money';

export interface LinhaConferida {
  forma: string;
  esperado: string;
  /** O que foi contado no fechamento já feito hoje, ou `null` se o dia está aberto. */
  contado: string | null;
}

/** "1234.50" -> "1234,50": o valor do jeito que a pessoa digitaria no campo. */
function paraCampo(valor: string): string {
  return formatar(paraCentavos(valor)).replace(/[^\d,]/g, '');
}

/**
 * Os campos para a consulta de agora. `editados` são as formas em que a pessoa digitou:
 * essas ficam como estão; as outras são o contado do fechamento já feito, ou vazio.
 */
export function camposDoContado(
  linhas: readonly LinhaConferida[],
  atual: Readonly<Record<string, string>>,
  editados: ReadonlySet<string>,
): Record<string, string> {
  const campos: Record<string, string> = {};
  for (const linha of linhas) {
    const digitado = atual[linha.forma];
    campos[linha.forma] =
      editados.has(linha.forma) && digitado !== undefined
        ? digitado
        : linha.contado !== null ? paraCampo(linha.contado) : '';
  }
  return campos;
}
