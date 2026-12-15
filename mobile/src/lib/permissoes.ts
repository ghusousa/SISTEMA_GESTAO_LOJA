/**
 * Quem pode o quê, no aparelho.
 *
 * **Espelho de `api/app/core/permissoes.py` — mudou lá, mude aqui** (e em
 * `web/js/permissoes.js`, que é o mesmo espelho do outro lado). As três tabelas precisam
 * bater, mas não é daqui que vem a segurança: quem recusa é o servidor, e o dado que a
 * vendedora não pode ver nem sai da API. Isto existe para o app não desenhar uma aba que
 * responderia 403 no primeiro toque.
 */

import type { Papel } from '@/api/tipos';

export const PODE = {
  VER_DINHEIRO: 'VER_DINHEIRO',
  LANCAR_DESPESA: 'LANCAR_DESPESA',
  CANCELAR_VENDA: 'CANCELAR_VENDA',
  DEVOLVER_VENDA: 'DEVOLVER_VENDA',
  GERIR_CREDIARIO: 'GERIR_CREDIARIO',
  ATENDER_CLIENTE: 'ATENDER_CLIENTE',
  FAZER_CONDICIONAL: 'FAZER_CONDICIONAL',
  VER_VENDAS_DE_TODOS: 'VER_VENDAS_DE_TODOS',
  CORRIGIR_ESTOQUE: 'CORRIGIR_ESTOQUE',
  EDITAR_CATALOGO: 'EDITAR_CATALOGO',
  FECHAR_CAIXA: 'FECHAR_CAIXA',
  GERIR_USUARIOS: 'GERIR_USUARIOS',
  VER_AUDITORIA: 'VER_AUDITORIA',
  CONFIGURAR_LOJA: 'CONFIGURAR_LOJA',
  GERIR_BACKUP: 'GERIR_BACKUP',
  /** Comissão e meta do dia da equipe. Só o dono: quem recebe não decide quanto (ADR-37). */
  DEFINIR_COMISSAO: 'DEFINIR_COMISSAO',
} as const;

export type Capacidade = (typeof PODE)[keyof typeof PODE];

const VENDEDORA: Capacidade[] = [PODE.ATENDER_CLIENTE, PODE.FAZER_CONDICIONAL];

const SUPERVISORA: Capacidade[] = [
  ...VENDEDORA,
  PODE.VER_VENDAS_DE_TODOS,
  PODE.CORRIGIR_ESTOQUE,
  PODE.EDITAR_CATALOGO,
  PODE.FECHAR_CAIXA,
];

const GERENTE: Capacidade[] = [
  ...SUPERVISORA,
  PODE.VER_DINHEIRO,
  PODE.LANCAR_DESPESA,
  PODE.CANCELAR_VENDA,
  PODE.DEVOLVER_VENDA,
  PODE.GERIR_CREDIARIO,
  PODE.GERIR_USUARIOS,
];

const DONO: Capacidade[] = Object.values(PODE);

const PERMISSOES: Record<Papel, Capacidade[]> = {
  ADMIN: DONO,
  GERENTE,
  SUPERVISORA,
  VENDEDOR: VENDEDORA,
};

/** Como o cargo aparece na tela. Os valores gravados são históricos (ver o modelo da API). */
export const TITULO: Record<Papel, string> = {
  ADMIN: 'Dono',
  GERENTE: 'Gerente',
  SUPERVISORA: 'Supervisora',
  VENDEDOR: 'Vendedora',
};

export const PAPEIS: Papel[] = ['ADMIN', 'GERENTE', 'SUPERVISORA', 'VENDEDOR'];

/** O que cada cargo faz, em uma linha — para quem escolhe o papel de alguém. */
export const DESCRICAO: Record<Papel, string> = {
  ADMIN: 'Vê e faz tudo.',
  GERENTE:
    'Tudo do chão de loja, mais custo, lucro, despesas, estorno e os logins da equipe.',
  SUPERVISORA:
    'Estoque, catálogo, caixa e as vendas da equipe. Não vê custo nem despesa, e não estorna.',
  VENDEDOR:
    'Vende, consulta preço, cadastra peça e cliente, dá entrada de mercadoria e leva peça em condicional.',
};

/** Papel desconhecido não recebe nada — falha fechada, igual ao servidor. */
/** Papel que este app conhece? Desconhecido não vira vendedora: a tela nomeia e para. */
export function papelConhecido(papel: string | undefined | null): boolean {
  return !!papel && papel in PERMISSOES;
}

export function pode(papel: Papel | undefined, capacidade: Capacidade): boolean {
  if (!papel) return false;
  return (PERMISSOES[papel] ?? []).includes(capacidade);
}

export const titulo = (papel: Papel | undefined): string =>
  papel ? (TITULO[papel] ?? papel) : '';

/**
 * Os papéis que `meuPapel` pode dar a alguém — a régua de `_barrar_escalada` no servidor:
 * só o dono cria ou promove outro dono. Do mais baixo ao mais alto, a escada da loja.
 */
export function papeisQuePossoDar(meuPapel: Papel | undefined): Papel[] {
  if (!meuPapel || !PERMISSOES[meuPapel]) return [];
  const escada: Papel[] = ['VENDEDOR', 'SUPERVISORA', 'GERENTE', 'ADMIN'];
  return escada.filter((p) => p !== 'ADMIN' || meuPapel === 'ADMIN');
}

/**
 * Em quem a lista da equipe oferece "Mudar papel": quem administra a equipe, nunca no próprio
 * papel (a loja não fica sem dono por um toque), e conta de dono só o dono mexe. É o caminho do
 * dono único que quer sair: passa o papel de dono a outra pessoa antes (ADR-45).
 */
export function possoMudarPapel(
  eu: { id: number; papel: Papel } | null | undefined,
  alvo: { id: number; papel: Papel } | null | undefined,
): boolean {
  if (!eu || !alvo || eu.id === alvo.id || !pode(eu.papel, PODE.GERIR_USUARIOS)) return false;
  return alvo.papel !== 'ADMIN' || eu.papel === 'ADMIN';
}
