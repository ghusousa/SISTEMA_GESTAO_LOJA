/**
 * Dinheiro no app é SEMPRE inteiro de centavos.
 *
 * JavaScript não tem decimal nativo: `0.1 + 0.2 === 0.30000000000000004`. No caixa, isso
 * é dinheiro errado. A API fala string decimal ("149.90"); a conversão acontece na borda
 * (aqui) e daí para dentro tudo é `number` inteiro de centavos.
 *
 * Regra do projeto: nenhum `parseFloat` em valor monetário fora deste arquivo.
 */

export type Centavos = number;

/**
 * Converte para centavos o que vem da API e o que o usuário digita.
 *
 * Precisa aguentar os dois mundos: a API manda `"149.90"` (ponto decimal) e a pessoa digita
 * `"2.500,00"` (ponto de milhar, vírgula decimal). Tratar o ponto sempre como decimal
 * transformaria um aluguel de R$ 2.500 em R$ 2,50 — e o campo de despesa sugere exatamente
 * esse formato.
 *
 * A regra: o ÚLTIMO separador manda. Se sobrarem 1 ou 2 dígitos depois dele, ele é o decimal;
 * se sobrarem 3, era separador de milhar (`"1.000"` é mil, não um e pouco). Todos os
 * separadores anteriores são de milhar.
 */
export function paraCentavos(valor: string | number | null | undefined): Centavos {
  if (valor === null || valor === undefined || valor === '') return 0;

  if (typeof valor === 'number') {
    // Vem de um campo numérico: arredonda meio-para-cima no último centavo.
    return Number.isFinite(valor) ? Math.round(valor * 100) : 0;
  }

  const limpo = valor.trim().replace(/[\s R$]/g, '');
  const negativo = limpo.startsWith('-');
  const semSinal = (negativo ? limpo.slice(1) : limpo).replace(/[^\d.,]/g, '');
  if (semSinal === '') return 0;

  const ultimoSeparador = Math.max(semSinal.lastIndexOf('.'), semSinal.lastIndexOf(','));
  const digitosAposSeparador =
    ultimoSeparador === -1 ? 0 : semSinal.length - ultimoSeparador - 1;

  let inteiros: string;
  let decimais: string;

  if (ultimoSeparador !== -1 && digitosAposSeparador > 0 && digitosAposSeparador <= 2) {
    inteiros = semSinal.slice(0, ultimoSeparador);
    decimais = semSinal.slice(ultimoSeparador + 1);
  } else {
    // Nenhum separador, ou o último era de milhar: o valor inteiro é a parte de reais.
    inteiros = semSinal;
    decimais = '';
  }

  // Só dígitos daqui para frente: nada de float, então "149.90" nunca vira 149.89999999.
  const reais = inteiros.replace(/\D/g, '') || '0';
  const centavos = (decimais.replace(/\D/g, '') + '00').slice(0, 2);

  const total = Number(reais) * 100 + Number(centavos);
  if (!Number.isFinite(total)) return 0;
  return negativo ? -total : total;
}

/** 14990 -> "149.90". É este formato que a API espera no corpo da requisição. */
/**
 * Dinheiro DIGITADO, ou `null` se não é um valor de verdade.
 *
 * `paraCentavos` é tolerante de propósito (lê a API e lixo colado) e devolve 0 para o que
 * não entende — certo para mostrar, errado para GRAVAR: "abc", "1,2,3" ou "12,345" viravam
 * R$ 0,00 (ou outro número) sem ninguém perceber. Quem envia usa isto e bloqueia com erro
 * no campo. Vazio é `null` também: quem aceita opcional decide antes. Aceita "149,90",
 * "2.500,00", "2.500" (milhar), "149.90", "R$ 59,90", inteiro e negativo.
 */
export function lerDinheiroDigitado(valor: string): Centavos | null {
  const limpo = valor.trim().replace(/^R\$\s*/i, '');
  if (!/^-?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})?$/.test(limpo)
      && !/^-?\d+\.\d{1,2}$/.test(limpo)) return null;
  const centavos = paraCentavos(limpo);
  return Number.isSafeInteger(centavos) ? centavos : null;
}

/** Percentual que pode não existir: sem base é "sem base", nunca 0%. */
export function formatarPercentualOuSemBase(valor: string | number | null | undefined, casas = 1): string {
  if (valor === null || valor === undefined || valor === '') return 'sem base';
  const numero = typeof valor === 'number' ? valor : Number(String(valor).replace(',', '.'));
  return Number.isFinite(numero) ? formatarPercentual(numero, casas) : 'sem base';
}

export function paraDecimalString(centavos: Centavos): string {
  const negativo = centavos < 0;
  const absoluto = Math.abs(Math.round(centavos));
  const inteiros = Math.floor(absoluto / 100);
  const resto = absoluto % 100;
  return `${negativo ? '-' : ''}${inteiros}.${String(resto).padStart(2, '0')}`;
}

const formatador = new Intl.NumberFormat('pt-BR', {
  style: 'currency',
  currency: 'BRL',
});

/** 14990 -> "R$ 149,90" */
export function formatar(centavos: Centavos): string {
  return formatador.format(Math.round(centavos) / 100);
}

/** 14990 -> "149,90" (sem o símbolo, para dentro de campos de entrada). */
export function formatarSemSimbolo(centavos: Centavos): string {
  const negativo = centavos < 0;
  const absoluto = Math.abs(Math.round(centavos));
  const inteiros = Math.floor(absoluto / 100);
  const resto = String(absoluto % 100).padStart(2, '0');
  const comSeparador = inteiros.toLocaleString('pt-BR');
  return `${negativo ? '-' : ''}${comSeparador},${resto}`;
}

/**
 * Entrada estilo caixa registradora: cada dígito empurra o valor pela direita.
 * Digitar 1, 5, 0 vira R$ 1,50 — sem ambiguidade de onde fica a vírgula.
 */
export function digitar(atual: Centavos, digito: string): Centavos {
  if (!/^\d$/.test(digito)) return atual;
  const proximo = atual * 10 + Number(digito);
  // Trava em R$ 9.999.999,99: acima disso é erro de digitação, não venda.
  return Math.min(proximo, 999_999_999);
}

export function apagarDigito(atual: Centavos): Centavos {
  return Math.trunc(atual / 10);
}

/** Percentual sobre um valor, arredondando meio-para-cima no centavo. */
export function percentual(base: Centavos, pct: number): Centavos {
  return Math.round((base * pct) / 100);
}

/**
 * Divide um total entre N partes sem perder nem inventar centavo.
 * O resto vai para as primeiras partes — a soma volta exatamente ao total.
 */
export function dividir(total: Centavos, partes: number): Centavos[] {
  if (partes <= 0) return [];
  const base = Math.floor(total / partes);
  const resto = total - base * partes;
  return Array.from({ length: partes }, (_, i) => base + (i < resto ? 1 : 0));
}

export function somar(valores: Centavos[]): Centavos {
  return valores.reduce((total, valor) => total + valor, 0);
}

/**
 * "42.35" -> "42,4%". A API manda percentual como string decimal.
 *
 * `casas` é o máximo depois da vírgula: 1 para margem e participação, que são leitura de
 * olho; 2 para a % da comissão, que o dono define com duas casas — 2,25% não pode
 * aparecer como 2,3%. Número inteiro sai sem vírgula.
 */
export function formatarPercentual(valor: string | number, casas = 1): string {
  const numero = typeof valor === 'number' ? valor : Number(String(valor).replace(',', '.'));
  if (!Number.isFinite(numero)) return '0%';
  return `${numero.toLocaleString('pt-BR', {
    minimumFractionDigits: numero % 1 === 0 ? 0 : Math.min(1, casas),
    maximumFractionDigits: casas,
  })}%`;
}
