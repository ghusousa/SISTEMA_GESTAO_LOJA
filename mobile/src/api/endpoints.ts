/**
 * Uma função por operação da API. Nenhuma tela monta URL ou corpo na mão — quando o
 * contrato muda, muda aqui, e o TypeScript aponta quem precisa acompanhar.
 */

import axios from 'axios';

import { urlDaApi } from '../lib/enderecoDoServidor';
import { api } from './client';
import type {
  Backup,
  BipeEnviado,
  BipesRetirados,
  ChamadoAberto,
  Pareamento,
  PontaDoLeitor,
  ConfiguracaoLoja,
  ConfiguracaoPublica,
  CurvaAbc,
  Categoria,
  CategoriaDespesa,
  ClienteDoBalcao,
  Condicional,
  ContagemCaixa,
  ContaPagar,
  FiltroCondicionais,
  FiltroContas,
  FormaPagamentoConta,
  NotaFornecedor,
  ResumoContas,
  Despesa,
  DespesaPorCategoria,
  DiaCaixa,
  DiaVenda,
  Entrada,
  EstoqueBaixo,
  Fechamento,
  FormaPagamento,
  InventarioResultado,
  MaisVendido,
  MeuDia,
  Movimento,
  Pagina,
  PaginaClientes,
  PaginaEstoqueParado,
  PaginaVendedoras,
  Produto,
  Recebivel,
  Replicacao,
  ResumoFinanceiro,
  Saldo,
  TaxaCartao,
  TipoMovimento,
  Tokens,
  Usuario,
  Auditoria,
  Cliente,
  ClienteBalcao,
  Devolucao,
  EmissorFiscal,
  ExtratoCliente,
  Nfce,
  PagamentoCliente,
  Vale,
  Variante,
  ValorEstoque,
  VarianteLookup,
  Versao,
  Venda,
  VendaResumo,
} from './tipos';

interface Paginado {
  page?: number;
  size?: number;
}

/** Campos fiscais do produto como o servidor recebe: `null` em NCM/CEST apaga. */
export interface DadosFiscais {
  ncm: string | null;
  cest: string | null;
  origem: number;
  cfop: string;
}

// ------------------------------------------------------------------ auth
export const auth = {
  async login(email: string, senha: string): Promise<Tokens> {
    const { data } = await api.post<Tokens>('/auth/login', { email, senha });
    return data;
  },
  async logout(refresh_token: string): Promise<void> {
    await api.post('/auth/logout', { refresh_token });
  },
  async eu(): Promise<Usuario> {
    const { data } = await api.get<Usuario>('/auth/me');
    return data;
  },
};

// ------------------------------------------------------------------ usuários
export const usuarios = {
  async listar(params: Paginado & { q?: string; papel?: string; ativo?: boolean } = {}) {
    const { data } = await api.get<Pagina<Usuario>>('/usuarios', { params });
    return data;
  },
  async obter(id: number) {
    const { data } = await api.get<Usuario>(`/usuarios/${id}`);
    return data;
  },
  async criar(dados: { nome: string; email: string; senha: string; papel: string }) {
    const { data } = await api.post<Usuario>('/usuarios', dados);
    return data;
  },
  /**
   * Comissão (% em string decimal) e meta (`null` tira) só vão quando o dono mexe nelas:
   * mandar os campos sem `DEFINIR_COMISSAO` é 403, mesmo com o valor de hoje (ADR-37).
   */
  async atualizar(
    id: number,
    dados: {
      nome?: string;
      papel?: string;
      ativo?: boolean;
      comissao_percentual?: string;
      meta_diaria?: string | null;
    },
  ) {
    const { data } = await api.patch<Usuario>(`/usuarios/${id}`, dados);
    return data;
  },
  async redefinirSenha(id: number, nova_senha: string) {
    await api.patch(`/usuarios/${id}/senha`, { nova_senha });
  },
  async trocarMinhaSenha(senha_atual: string, nova_senha: string) {
    await api.patch('/usuarios/me/senha', { senha_atual, nova_senha });
  },
  /**
   * Quem administra a equipe exclui a conta de outra pessoa (204). A própria conta não se
   * exclui por aqui (409): é `excluirMinhaConta`, com a senha (ADR-45).
   */
  async excluir(id: number) {
    await api.delete(`/usuarios/${id}`);
  },
  /**
   * Exclui a própria conta (204). A senha vai no corpo do DELETE; errada, é 422
   * `SENHA_INCORRETA` — nunca 401, que faria o interceptor tentar renovar e deslogar.
   */
  async excluirMinhaConta(senha: string, { semRenovar = false }: { semRenovar?: boolean } = {}) {
    await api.delete('/usuarios/me', { data: { senha }, semRenovar });
  },
};

// ------------------------------------------------------------------ catálogo
export const sistema = {
  /** Que versão está instalada no servidor, e se existe coisa nova esperando. */
  async versao() {
    const { data } = await api.get<Versao>('/versao');
    return data;
  },
  /**
   * Quem é esta loja. Lida SEM sessão de propósito: a tela de entrada mostra o nome
   * antes de alguém digitar senha, e é assim que dá para conferir que o aparelho está
   * falando com o servidor da loja certa.
   */
  async configuracao() {
    const { data } = await api.get<ConfiguracaoPublica>('/configuracao');
    return data;
  },
  /**
   * Documento, telefone e endereço da loja, que o recibo imprime. Exige sessão (qualquer
   * papel): abertos, entregavam o CPF e o endereço de casa do dono MEI a qualquer um.
   */
  async configuracaoCompleta() {
    const { data } = await api.get<ConfiguracaoLoja>('/configuracao/completa');
    return data;
  },
  /** Os ramos que o sistema conhece, para a tela montar o seletor sem lista própria. */
  async segmentos() {
    const { data } = await api.get<
      { valor: string; rotulo: string; eixo1: string; eixo2: string }[]
    >('/configuracao/segmentos');
    return data;
  },
  /** Só o dono (`CONFIGURAR_LOJA`). */
  async salvarConfiguracao(dados: Partial<
    Pick<
      ConfiguracaoLoja,
      | 'nome'
      | 'segmento'
      | 'documento'
      | 'telefone'
      | 'endereco'
      | 'regime_tributario'
      | 'inscricao_estadual'
      | 'serie_nfce'
      | 'desconto_teto_vendedora'
      | 'desconto_teto_supervisora'
      | 'desconto_teto_gerente'
      | 'vale_validade_dias'
    >
  >) {
    const { data } = await api.patch<ConfiguracaoLoja>('/configuracao', dados);
    return data;
  },
};

// -------------------------------------------------------------------- backup
/** Só o dono (`GERIR_BACKUP`). O token entra e nunca sai — nem para o dono. */
export const backup = {
  async obter() {
    const { data } = await api.get<Backup>('/backup');
    return data;
  },
  /**
   * Trocar o token ou a pasta de um backup já conectado exige `senha_atual` (422 com
   * `detail.campo = 'senha_atual'` sem ela). Ligar, desligar e intervalo não exigem.
   */
  async salvar(
    dados: Partial<Pick<Backup, 'ativo' | 'pasta' | 'manter' | 'intervalo_min'>> & {
      rclone_token?: string;
      senha_atual?: string;
    },
  ) {
    const { data } = await api.put<Backup>('/backup', dados);
    return data;
  },
};

export const catalogo = {
  async categorias(params: Paginado & { q?: string } = { size: 100 }) {
    const { data } = await api.get<Pagina<Categoria>>('/categorias', { params });
    return data;
  },
  async criarCategoria(nome: string) {
    const { data } = await api.post<Categoria>('/categorias', { nome });
    return data;
  },
  async renomearCategoria(id: number, nome: string) {
    const { data } = await api.patch<Categoria>(`/categorias/${id}`, { nome });
    return data;
  },
  async excluirCategoria(id: number) {
    await api.delete(`/categorias/${id}`);
  },

  async produtos(params: Paginado & { q?: string; categoria_id?: number } = {}) {
    const { data } = await api.get<Pagina<Produto>>('/produtos', { params });
    return data;
  },
  async produto(id: number) {
    const { data } = await api.get<Produto>(`/produtos/${id}`);
    return data;
  },
  /** Cadastro sem entrada. `client_uuid` estável: reenvio não nasce produto de novo. */
  async criarProduto(dados: {
    client_uuid?: string;
    categoria_id: number;
    nome: string;
    descricao?: string | null;
    variantes: VariantePayload[];
  } & Partial<DadosFiscais>) {
    const { data } = await api.post<Produto>('/produtos', dados);
    return data;
  },
  /** Produto, grade e entrada inicial numa operação só, ou nada. */
  async criarProdutoComEntrada(dados: {
    client_uuid: string;
    categoria_id: number;
    nome: string;
    descricao?: string | null;
    fornecedor?: string | null;
    observacao_entrada?: string | null;
    variantes: (VariantePayload & { quantidade: number })[];
  } & Partial<DadosFiscais>) {
    const { data } = await api.post<{ produto: Produto; entrada_id: number; total_pecas: number }>(
      '/produtos/com-entrada', dados,
    );
    return data;
  },
  async atualizarProduto(
    id: number,
    dados: { categoria_id?: number; nome?: string; descricao?: string | null } & Partial<DadosFiscais>,
  ) {
    const { data } = await api.patch<Produto>(`/produtos/${id}`, dados);
    return data;
  },
  async excluirProduto(id: number) {
    await api.delete(`/produtos/${id}`);
  },
  async adicionarVariante(produtoId: number, variante: VariantePayload) {
    const { data } = await api.post<Produto>(`/produtos/${produtoId}/variantes`, variante);
    return data;
  },
  async atualizarVariante(
    id: number,
    dados: {
      tamanho?: string;
      cor?: string;
      codigo_barras?: string;
      preco_custo?: string;
      preco_venda?: string;
      estoque_minimo?: number;
    },
  ) {
    const { data } = await api.patch<Variante>(`/variantes/${id}`, dados);
    return data;
  },
  async excluirVariante(id: number) {
    await api.delete(`/variantes/${id}`);
  },
  /**
   * Peças pelo NOME (ou pelo código). Existe para a mercadoria que chega sem a nossa
   * etiqueta colada — ver `components/BuscarPeca.tsx`.
   */
  async buscarVariantes(q: string) {
    const { data } = await api.get<Pagina<Variante>>('/variantes', { params: { q, size: 20 } });
    return data;
  },
  async porCodigoBarras(codigo: string) {
    const { data } = await api.get<VarianteLookup>(
      `/variantes/codigo-barras/${encodeURIComponent(codigo)}`,
    );
    return data;
  },
  async gerarCodigoInterno() {
    const { data } = await api.post<{ codigo: string; tipo: string }>(
      '/variantes/gerar-codigo-interno',
    );
    return data.codigo;
  },
  async enviarFoto(produtoId: number, arquivo: { uri: string; nome: string; tipo: string }) {
    const form = new FormData();
    // O React Native aceita este formato de "arquivo" no FormData.
    form.append('arquivo', {
      uri: arquivo.uri,
      name: arquivo.nome,
      type: arquivo.tipo,
    } as unknown as Blob);
    const { data } = await api.put<Produto>(`/produtos/${produtoId}/foto`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return data;
  },
};

export interface VariantePayload {
  tamanho: string;
  cor: string;
  codigo_barras?: string | null;
  preco_custo: string | null;
  preco_venda: string;
  estoque_minimo?: number;
}

// ------------------------------------------------------------------ estoque
export const estoque = {
  async saldos(
    params: Paginado & { q?: string; categoria_id?: number; somente_baixo?: boolean } = {},
  ) {
    const { data } = await api.get<Pagina<Saldo>>('/estoque/saldos', { params });
    return data;
  },
  async movimentacoes(
    params: Paginado & { variante_id?: number; tipo?: TipoMovimento } = {},
  ) {
    const { data } = await api.get<Pagina<Movimento>>('/estoque/movimentacoes', { params });
    return data;
  },
  async registrarEntrada(dados: {
    client_uuid: string;
    fornecedor?: string | null;
    observacao?: string | null;
    itens: { variante_id: number; quantidade: number; custo_unitario?: string }[];
    /** Só quem vê dinheiro: o servidor recusa com 403 a nota vinda de outro papel. */
    nota?: NotaFornecedor;
  }) {
    const { data } = await api.post<Entrada>('/estoque/entradas', dados);
    return data;
  },
  async ajustar(dados: { variante_id: number; quantidade: number; motivo: string }) {
    const { data } = await api.post<Movimento>('/estoque/ajustes', dados);
    return data;
  },
  async inventariar(dados: {
    observacao?: string | null;
    contagens: { variante_id: number; quantidade_contada: number; saldo_esperado?: number }[];
  }) {
    const { data } = await api.post<InventarioResultado>('/estoque/inventarios', dados);
    return data;
  },
};

// ------------------------------------------------------------------ vendas
export const vendas = {
  async registrar(dados: {
    client_uuid: string;
    desconto?: string;
    observacao?: string | null;
    cliente_id?: number | null;
    /** Gerente/dono aprovando na tela da vendedora, sem trocar o login dela. */
    aprovacao?: { email: string; senha: string; motivo: string };
    /** Obrigatório quando há FIADO (yyyy-mm-dd); fiado novo sem data não sai. */
    vencimento_fiado?: string;
    itens: { variante_id: number; quantidade: number }[];
    pagamentos: {
      forma: FormaPagamento;
      valor: string;
      codigo_vale?: string;
      /** Só no crédito, de 1 a 12 (ADR-35). */
      parcelas?: number;
      bandeira?: string | null;
    }[];
  }) {
    const { data } = await api.post<Venda>('/vendas', dados);
    return data;
  },
  async listar(
    params: Paginado & {
      inicio?: string;
      fim?: string;
      status?: string;
      /** Só vendas que levaram esta peça — é o caminho da devolução no balcão. */
      variante_id?: number;
      cliente_id?: number;
    } = {},
  ) {
    const { data } = await api.get<Pagina<VendaResumo>>('/vendas', { params });
    return data;
  },
  async detalhe(id: number) {
    const { data } = await api.get<Venda>(`/vendas/${id}`);
    return data;
  },
  async cancelar(id: number, motivo: string) {
    const { data } = await api.post<Venda>(`/vendas/${id}/cancelamento`, { motivo });
    return data;
  },
  async devolver(
    vendaId: number,
    dados: {
      client_uuid: string;
      motivo?: string | null;
      itens: { item_id: number; quantidade: number; voltar_ao_estoque?: boolean }[];
    },
  ) {
    const { data } = await api.post<Devolucao>(`/vendas/${vendaId}/devolucoes`, dados);
    return data;
  },
  async devolucoesDaVenda(vendaId: number) {
    const { data } = await api.get<Devolucao[]>(`/vendas/${vendaId}/devolucoes`);
    return data;
  },
  async consultarVale(codigo: string) {
    // Código no CORPO, nunca na URL (URL vai para log de proxy). Servidor velho sem a
    // rota responde 405: só aí cai no GET antigo, para o balcão não parar na atualização.
    try {
      const { data } = await api.post<Vale>('/vendas/vales/consulta', { codigo });
      return data;
    } catch (erro) {
      if (axios.isAxiosError(erro) && erro.response?.status === 405) {
        const { data } = await api.get<Vale>(`/vendas/vales/${encodeURIComponent(codigo)}`);
        return data;
      }
      throw erro;
    }
  },
};

// ------------------------------------------------------------------ NFC-e (ADR-41)
export const fiscal = {
  /** A nota da venda (ou `null`) e se há emissor ligado. Quem vê a venda vê a nota. */
  async nfce(vendaId: number) {
    const { data } = await api.get<Nfce>(`/vendas/${vendaId}/nfce`);
    return data;
  },
  /** Idempotente: venda com nota autorizada devolve a mesma nota, sem emitir outra. */
  async emitir(vendaId: number) {
    const { data } = await api.post<Nfce>(`/vendas/${vendaId}/nfce`);
    return data;
  },
  async emissor() {
    const { data } = await api.get<EmissorFiscal>('/fiscal/emissor');
    return data;
  },
};

export const auditoria = {
  async listar(
    params: Paginado & {
      usuario_id?: number;
      acao?: string;
      inicio?: string;
      fim?: string;
    } = {},
  ) {
    const { data } = await api.get<Pagina<Auditoria>>('/auditoria', { params });
    return data;
  },
};

export const clientes = {
  async listar(params: Paginado & { q?: string; somente_devendo?: boolean } = {}) {
    const { data } = await api.get<PaginaClientes>('/clientes', { params });
    return data;
  },
  async criar(dados: {
    client_uuid?: string;
    nome: string;
    telefone?: string | null;
    documento?: string | null;
    /** Limite combinado, string decimal. Avisa na venda, nunca bloqueia (ADR-20). */
    limite?: string | null;
    nascimento?: string | null;
    preferencias?: string | null;
  }) {
    const { data } = await api.post<Cliente>('/clientes', dados);
    return data;
  },
  /** A porta do balcão (ATENDER_CLIENTE): busca sem saldo nem limite (ADR-36). */
  async buscarNoBalcao(params: Paginado & { q?: string } = {}) {
    const { data } = await api.get<Pagina<ClienteBalcao>>('/clientes/balcao', { params });
    return data;
  },
  /** Idempotente por `client_uuid`: a rede caindo não faz a cliente nascer duas vezes. */
  async cadastrarNoBalcao(dados: {
    client_uuid: string;
    nome: string;
    telefone?: string | null;
    nascimento?: string | null;
    preferencias?: string | null;
  }) {
    const { data } = await api.post<ClienteBalcao>('/clientes/balcao', dados);
    return data;
  },
  async aniversariantes(params: Paginado & { mes?: number } = {}) {
    const { data } = await api.get<Pagina<ClienteBalcao>>('/clientes/aniversariantes', {
      params,
    });
    return data;
  },
  async detalhe(id: number) {
    const { data } = await api.get<Cliente>(`/clientes/${id}`);
    return data;
  },
  async extrato(id: number, params: Paginado = {}) {
    const { data } = await api.get<ExtratoCliente>(`/clientes/${id}/extrato`, { params });
    return data;
  },
  async receber(
    id: number,
    dados: { forma: FormaPagamento; valor: string; client_uuid: string; observacao?: string | null },
  ) {
    const { data } = await api.post<PagamentoCliente>(`/clientes/${id}/pagamentos`, dados);
    return data;
  },
  /**
   * Exclui a pedido da cliente (LGPD), só quitada. O servidor ANONIMIZA: nome, telefone,
   * documento e observação somem; as vendas ficam, sem o nome.
   */
  async excluir(id: number) {
    await api.delete(`/clientes/${id}`);
  },
};

// ------------------------------------------------------------------ despesas
export const despesas = {
  async categorias(params: Paginado = { size: 100 }) {
    const { data } = await api.get<Pagina<CategoriaDespesa>>('/despesas/categorias', {
      params,
    });
    return data;
  },
  async criarCategoria(nome: string) {
    const { data } = await api.post<CategoriaDespesa>('/despesas/categorias', { nome });
    return data;
  },
  async excluirCategoria(id: number) {
    await api.delete(`/despesas/categorias/${id}`);
  },
  async listar(
    params: Paginado & {
      inicio?: string;
      fim?: string;
      categoria_id?: number;
      recorrente?: boolean;
    } = {},
  ) {
    const { data } = await api.get<Pagina<Despesa>>('/despesas', { params });
    return data;
  },
  async criar(dados: {
    categoria_id: number;
    descricao: string;
    valor: string;
    data: string;
    recorrente?: boolean;
    observacao?: string | null;
  }) {
    const { data } = await api.post<Despesa>('/despesas', dados);
    return data;
  },
  async excluir(id: number) {
    await api.delete(`/despesas/${id}`);
  },
  async replicarRecorrentes(competencia: string) {
    const { data } = await api.post<Replicacao>('/despesas/replicar-recorrentes', null, {
      params: { competencia },
    });
    return data;
  },
};

// ------------------------------------------------------------------ caixa
export const caixa = {
  async dia(data?: string) {
    const resposta = await api.get<DiaCaixa>('/caixa/dia', { params: { data } });
    return resposta.data;
  },
  async fechar(dados: {
    data: string;
    contagens: { forma: FormaPagamento; valor_contado: string }[];
    observacao?: string | null;
  }) {
    const { data } = await api.post<Fechamento>('/caixa/fechamentos', dados);
    return data;
  },
  async contagem(data?: string) {
    const r = await api.get<ContagemCaixa>('/caixa/contagem', { params: { data } });
    return r.data;
  },
  async abrirTurno(dados: { fundo: string; client_uuid: string }) {
    const { data } = await api.post('/caixa/turnos', dados);
    return data;
  },
  async moverTurno(turnoId: number, dados: {
    tipo: 'SANGRIA' | 'SUPRIMENTO'; valor: string; motivo: string; client_uuid: string;
  }) {
    const { data } = await api.post(`/caixa/turnos/${turnoId}/movimentos`, dados);
    return data;
  },
  async fechamentos(params: Paginado & { inicio?: string; fim?: string } = {}) {
    const { data } = await api.get<Pagina<Fechamento>>('/caixa/fechamentos', { params });
    return data;
  },
};

// ------------------------------------------------------------------ relatórios
export const relatorios = {
  async resumo(inicio: string, fim: string) {
    const { data } = await api.get<ResumoFinanceiro>('/relatorios/resumo', {
      params: { inicio, fim },
    });
    return data;
  },
  async vendasPorDia(inicio: string, fim: string) {
    const { data } = await api.get<DiaVenda[]>('/relatorios/vendas-por-dia', {
      params: { inicio, fim },
    });
    return data;
  },
  async maisVendidos(inicio: string, fim: string, limite = 10) {
    const { data } = await api.get<MaisVendido[]>('/relatorios/mais-vendidos', {
      params: { inicio, fim, limite },
    });
    return data;
  },
  async despesasPorCategoria(inicio: string, fim: string) {
    const { data } = await api.get<DespesaPorCategoria[]>(
      '/relatorios/despesas-por-categoria',
      { params: { inicio, fim } },
    );
    return data;
  },
  /**
   * Paginado como toda listagem. Para só saber QUANTAS peças estão no mínimo, peça
   * `size: 1` e leia `total` — a lista inteira passava de 1 MB numa loja grande.
   */
  async estoqueBaixo(params: Paginado = {}) {
    const { data } = await api.get<Pagina<EstoqueBaixo>>('/relatorios/estoque-baixo', {
      params,
    });
    return data;
  },
  /** Faturamento líquido e comissão de cada pessoa da equipe, com os totais do período. */
  async vendedoras(inicio: string, fim: string, params: Paginado = {}) {
    const { data } = await api.get<PaginaVendedoras>('/relatorios/vendedoras', {
      params: { inicio, fim, ...params },
    });
    return data;
  },
  /** O placar de hoje de quem está logado (aberto a toda a equipe). */
  async meuDia() {
    const { data } = await api.get<MeuDia>('/relatorios/meu-dia');
    return data;
  },
  async estoqueParado(dias: number, params: Paginado = {}) {
    const { data } = await api.get<PaginaEstoqueParado>('/relatorios/estoque-parado', {
      params: { dias, ...params },
    });
    return data;
  },
  async curvaAbc(inicio: string, fim: string, params: Paginado = {}) {
    const { data } = await api.get<Pagina<CurvaAbc>>('/relatorios/curva-abc', {
      params: { inicio, fim, ...params },
    });
    return data;
  },
  async valorDoEstoque() {
    const { data } = await api.get<ValorEstoque>('/relatorios/valor-do-estoque');
    return data;
  },
  /**
   * Agenda do que a maquininha ainda vai depositar. Servidor sem o módulo de taxas
   * responde 404: aqui isso vira `null`, e a seção some da tela em vez de pintar erro.
   */
  async recebiveis(inicio: string, fim: string, params: Paginado = {}) {
    try {
      const { data } = await api.get<Pagina<Recebivel>>('/relatorios/recebiveis', {
        params: { inicio, fim, ...params },
      });
      return data;
    } catch (erro) {
      if (axios.isAxiosError(erro) && erro.response?.status === 404) return null;
      throw erro;
    }
  },
};

// ------------------------------------------------------------------ taxas da maquininha
/** Ler é de quem vê dinheiro; mudar, só do dono (ADR-35). */
export const taxasCartao = {
  async listar(params: Paginado = {}) {
    const { data } = await api.get<Pagina<TaxaCartao>>('/taxas-cartao', { params });
    return data;
  },
  async criar(dados: Omit<TaxaCartao, 'id'>) {
    const { data } = await api.post<TaxaCartao>('/taxas-cartao', dados);
    return data;
  },
  async atualizar(id: number, dados: Partial<Omit<TaxaCartao, 'id' | 'forma'>>) {
    const { data } = await api.patch<TaxaCartao>(`/taxas-cartao/${id}`, dados);
    return data;
  },
  async excluir(id: number) {
    await api.delete(`/taxas-cartao/${id}`);
  },
};

// ------------------------------------------------------------------ condicional (ADR-39)
export const condicionais = {
  async listar(params: Paginado & { situacao?: FiltroCondicionais; cliente_id?: number } = {}) {
    const { data } = await api.get<Pagina<Condicional>>('/condicionais', { params });
    return data;
  },
  async obter(id: number) {
    const { data } = await api.get<Condicional>(`/condicionais/${id}`);
    return data;
  },
  async abrir(dados: {
    client_uuid: string;
    cliente_id: number;
    prazo: string;
    observacao?: string | null;
    itens: { variante_id: number; quantidade: number }[];
  }) {
    const { data } = await api.post<Condicional>('/condicionais', dados);
    return data;
  },
  async fechar(
    id: number,
    dados: {
      client_uuid: string;
      itens: { variante_id: number; devolvida: number }[];
      desconto?: string;
      /** Mesmos contratos da venda: aprovação de gerente/dono e vencimento do fiado. */
      aprovacao?: { email: string; senha: string; motivo: string };
      vencimento_fiado?: string;
      pagamentos: {
        forma: FormaPagamento;
        valor: string;
        codigo_vale?: string;
        /** Só no crédito, de 1 a 12 — como no PDV (ADR-35). */
        parcelas?: number;
        bandeira?: string | null;
      }[];
    },
  ) {
    const { data } = await api.post<Condicional>(`/condicionais/${id}/fechamento`, dados);
    return data;
  },
  /** A busca de balcão (frente B1, `ATENDER_CLIENTE`): sem saldo nem limite. */
  async buscarCliente(q: string) {
    const { data } = await api.get<Pagina<ClienteDoBalcao>>('/clientes/balcao', {
      params: { q, size: 10 },
    });
    return data;
  },
};

// ------------------------------------------------------------------ contas a pagar (ADR-40)
export const contasPagar = {
  async listar(params: Paginado & { situacao?: FiltroContas; fornecedor?: string } = {}) {
    const { data } = await api.get<Pagina<ContaPagar>>('/contas-pagar', { params });
    return data;
  },
  async resumo() {
    const { data } = await api.get<ResumoContas>('/contas-pagar/resumo');
    return data;
  },
  async pagar(id: number, dados: { forma: FormaPagamentoConta; pago_em?: string | null }) {
    const { data } = await api.post<ContaPagar>(`/contas-pagar/${id}/pagamento`, dados);
    return data;
  },
  async desfazerPagamento(id: number) {
    const { data } = await api.delete<ContaPagar>(`/contas-pagar/${id}/pagamento`);
    return data;
  },
};

// ------------------------------------------------------------------ leitor pelo celular (ADR-43)
/**
 * O celular como leitor de código de barras do computador. Qualquer pessoa logada usa
 * (sem capacidade própria). O app aceita, consulta, desliga e manda bipe; criar e
 * retirar são do computador (web), e ficam aqui para o contrato morar num lugar só.
 */
export const leitor = {
  /** Computador: gera o código (AGUARDANDO). `substitui_id` encerra o anterior. */
  async criar(substitui_id: number | null = null) {
    const { data } = await api.post<Pareamento>('/leitor/pareamentos', { substitui_id });
    return data;
  },
  /**
   * Celular: aceita o código lido ou digitado. 404 `LEITOR_CODIGO_INVALIDO` para tudo. A
   * `instalacao` (ADR-47) prende o leitor a ESTE aparelho: o reenvio só vale para ele, e o
   * bipe de outro aparelho do mesmo login é recusado. Servidor antigo ignora o campo.
   */
  async aceitar(codigo: string, instalacao?: string) {
    const { data } = await api.post<Pareamento>('/leitor/pareamentos/aceitar', { codigo, instalacao });
    return data;
  },
  async consultar(id: number) {
    const { data } = await api.get<Pareamento>(`/leitor/pareamentos/${id}`);
    return data;
  },
  /**
   * Desliga (204). O `timeout` curto serve ao logout: sair do app não pode esperar 15 s
   * por um servidor que não responde. `ponta: 'celular'`: com o mesmo login nas duas pontas,
   * o diário diz que foi o celular que desligou (sem ela, o servidor entende "computador").
   */
  async desligar(id: number, opcoes: { timeout?: number; ponta?: PontaDoLeitor } = {}) {
    const { ponta, ...resto } = opcoes;
    await api.delete(`/leitor/pareamentos/${id}`, { ...resto, params: ponta ? { ponta } : undefined });
  },
  /** Idempotente por `client_uuid`: o reenvio idêntico volta 200 com o mesmo bipe. */
  async enviarBipe(dados: { client_uuid: string; pareamento_id: number; codigo: string; instalacao?: string }) {
    const { data } = await api.post<BipeEnviado>('/leitor/bipes', dados);
    return data;
  },
  /**
   * Celular: os chamados do computador esperando o celular deste login (ADR-47), do mais novo
   * ao mais velho. O servidor guarda no máximo 10 vivos por login: cabem numa página.
   */
  async chamadosAbertos() {
    const { data } = await api.get<Pagina<ChamadoAberto>>('/leitor/chamados/abertos', {
      params: { page: 1, size: 10 },
    });
    return data.items;
  },
  /**
   * Celular: atende o chamado, sem código. Depois disso é um leitor ligado como o do QR. 404
   * `LEITOR_CHAMADO_INVALIDO` é a mesma resposta para tudo que não serve (venceu, foi
   * cancelado, outro aparelho atendeu): sem oráculo.
   */
  async atender(id: number, instalacao: string) {
    const { data } = await api.post<Pareamento>(`/leitor/chamados/${id}/atender`, { instalacao });
    return data;
  },
  /** Computador: retira até 50 bipes, cada um entregue uma vez só. */
  async retirar(id: number) {
    const { data } = await api.post<BipesRetirados>(`/leitor/pareamentos/${id}/retirar`);
    return data;
  },
};

// ------------------------------------------------------------ notificações do leitor (ADR-47)
/**
 * Esta instalação do app no servidor da loja, para o login da sessão: é o que faz o computador
 * saber se há um app capaz de atender o chamado, e (com o push ligado no servidor) para onde
 * mandar a notificação. O token da Expo é credencial ao portador: só entra, nunca sai.
 */
export const notificacoes = {
  /**
   * `PUT /notificacoes/aparelho` (204). O `token` tem três estados, e o JSON os carrega como
   * são: AUSENTE (`undefined` some do corpo) mantém o que o servidor tem — o app não falou
   * com a Expo agora; `null` diz que este aparelho não recebe push e apaga o guardado; texto
   * é o token.
   */
  async registrar(dados: { instalacao: string; plataforma: 'ios' | 'android'; token?: string | null }) {
    await api.put('/notificacoes/aparelho', dados);
  },
  /**
   * `DELETE /notificacoes/aparelho` (204 sempre), SEM sessão: na saída, depois de a sessão
   * cair, ou na limpeza que ficou pendente para um servidor de antes. Por isso o axios puro,
   * sem o interceptor (que renovaria uma sessão que já foi) — e no servidor de quem chama, que
   * pode não ser o atual. A base junta por texto (`urlDaApi`): vale em `<domínio>/demo`.
   */
  async esquecer(base: string, instalacao: string, opcoes: { timeout?: number } = {}) {
    await axios.delete(`${urlDaApi(base)}/notificacoes/aparelho`, {
      data: { instalacao },
      headers: { 'Content-Type': 'application/json' },
      timeout: opcoes.timeout ?? 15000,
    });
  },
};
