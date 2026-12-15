/**
 * Crediário — a caderneta, dentro do sistema.
 *
 * A loja já vendia fiado; o que não existia era o registro. Caderneta perdida é venda
 * perdida, e ninguém cobra o que não sabe que tem a receber.
 *
 * A tela abre em **quem está devendo**, não na lista inteira de clientes: a pergunta de
 * segunda-feira é "quem preciso cobrar?", e não "quantos clientes eu tenho". O limite
 * combinado aparece como aviso, nunca como bloqueio (ADR-20) — travar a venda ensina a
 * vendedora a lançar como dinheiro e anotar no papel, e aí a dívida some da conta.
 */

import { api } from '../api.js';
import { mostrarCompras } from '../compras-da-cliente.js';
import { formatar, paraCentavos, paraDecimalString } from '../dinheiro.js';
import { novoClientUuid } from '../store.js';
import { navegarConsulta } from '../router.js';
import {
  ajuda,
  aviso,
  avisarErro,
  confirmar,
  cru,
  data as formatarData,
  diaNaLoja,
  erroBloco,
  html,
  ligarCampoDinheiro,
  ligarPaginacao,
  modal,
  numero,
  paginacao,
  plural,
  perguntarTexto,
} from '../ui.js';

export async function render(raiz, _params, consulta) {
  const somenteDevendo = consulta.devendo !== '0';
  const busca = consulta.q || '';
  const page = Number(consulta.page) || 1;

  raiz.innerHTML = html`
    <div class="pagina">
      <div class="pagina__topo">
        <div>
          <h1>Crediário</h1>
          <p class="texto-suave">Quem levou fiado, quanto deve e quem já acertou.</p>
        </div>
        <div class="pagina__acoes">
          <button class="botao botao--acao" data-novo>Novo cliente</button>
        </div>
      </div>

      <div class="filtros">
        <input data-q value="${busca}" placeholder="Nome, telefone ou documento" />
        <label class="filtro-check">
          <input type="checkbox" data-devendo ${somenteDevendo ? 'checked' : ''} />
          Só quem está devendo
        </label>
      </div>

      <div data-lista><div class="carregando">Carregando…</div></div>
    </div>
  `;

  const lista = raiz.querySelector('[data-lista]');

  raiz.querySelector('[data-q]').addEventListener('change', (e) =>
    navegarConsulta({ q: e.target.value.trim() || undefined, page: undefined }),
  );
  raiz.querySelector('[data-devendo]').addEventListener('change', (e) =>
    navegarConsulta({ devendo: e.target.checked ? undefined : '0', page: undefined }),
  );
  raiz.querySelector('[data-novo]').addEventListener('click', () => abrirCadastro());

  async function carregar() {
    try {
      const resposta = await api.get('/clientes', {
        q: busca || undefined,
        somente_devendo: somenteDevendo,
        page,
        size: 50,
      });
      const { items, total } = resposta;
      if (!items.length && total) {
        lista.innerHTML = html`<div class="vazio"><p class="vazio__titulo">Página além do fim</p><p class="texto-suave">${total} no filtro.</p><button class="botao botao--neutro" data-primeira>Primeira página</button></div>`;
        lista.querySelector('[data-primeira]').addEventListener('click', () => navegarConsulta({ page: undefined }));
        return;
      }
      if (!items.length) {
        lista.innerHTML = html`
          <div class="vazio">
            <p class="vazio__titulo">${somenteDevendo ? 'Ninguém devendo' : 'Nenhum cliente'}</p>
            <p class="texto-suave">
              ${somenteDevendo
                ? 'Todo mundo em dia — é o estado que a gente quer.'
                : 'Cadastre a cliente na hora de vender no fiado.'}
            </p>
          </div>
        `;
        return;
      }
      // O total é do servidor, sobre o conjunto inteiro. Somar a página fazia a
      // quinquagésima primeira devedora sumir do dinheiro sem aviso. Servidor velho
      // sem o campo: a soma da página aparece nomeada como parcial, nunca como geral.
      const devendo = items.filter((c) => Number(c.deve) > 0);
      const totalDoServidor = resposta.a_receber_total != null;
      const totalDevido = totalDoServidor
        ? paraCentavos(resposta.a_receber_total)
        : devendo.reduce((t, c) => t + paraCentavos(c.deve), 0);
      const quantasDevendo = resposta.devendo_total ?? devendo.length;
      lista.innerHTML = html`
        ${quantasDevendo
          ? cru(html`
              <div class="cartao" style="margin-bottom:12px">
                <div class="cartao__corpo">
                  <span class="texto-suave">A receber de ${plural(quantasDevendo, 'cliente', 'clientes')}${totalDoServidor ? '' : ' (só desta página — o servidor não mandou o total)'}:</span>
                  <strong class="dinheiro" style="font-size:22px;display:block">${formatar(totalDevido)}</strong>
                </div>
              </div>
            `)
          : ''}
        <table>
          <thead>
            <tr><th>Cliente</th><th>Telefone</th><th class="direita">Deve ${ajuda('O que ela ainda deve: o que levou no fiado, menos o que já pagou e menos o que devolveu. A conta é refeita toda vez que a tela abre.')}</th><th></th></tr>
          </thead>
          <tbody>
            ${items.map(
              (c) => html`
                <tr>
                  <td>
                    <span class="celula-principal">${c.nome}</span>
                    ${c.acima_do_limite
                      ? cru('<span class="celula-secundaria alerta">acima do limite combinado</span>')
                      : ''}
                    ${c.fiados_sem_vencimento
                      ? cru('<span class="celula-secundaria alerta">fiado antigo sem vencimento</span>')
                      : c.proximo_vencimento
                        ? cru(html`<span class="celula-secundaria">vence ${formatarData(c.proximo_vencimento)}</span>`)
                        : ''}
                  </td>
                  <td>${c.telefone || '—'}</td>
                  <td class="direita dinheiro ${Number(c.deve) > 0 ? 'negativo' : ''}">
                    ${formatar(paraCentavos(c.deve))}
                  </td>
                  <td class="direita">
                    <button class="botao botao--fantasma botao--pequeno" data-extrato="${c.id}">Extrato</button>
                    ${Number(c.deve) > 0
                      ? cru(html`<button class="botao botao--pequeno" data-receber="${c.id}">Receber</button>`)
                      : ''}
                  </td>
                </tr>
              `,
            )}
          </tbody>
        </table>
        <p class="texto-fraco">${plural(total, 'cliente', 'clientes')}</p>
        ${cru(paginacao({ total, page: resposta.page ?? page, size: resposta.size ?? 50 }))}
      `;
      ligarPaginacao(lista, (nova) => navegarConsulta({ page: nova > 1 ? nova : undefined }));
      lista.querySelectorAll('[data-extrato]').forEach((b) =>
        b.addEventListener('click', () => void abrirExtrato(Number(b.dataset.extrato))),
      );
      lista.querySelectorAll('[data-receber]').forEach((b) =>
        b.addEventListener('click', () => void abrirRecebimento(Number(b.dataset.receber))),
      );
    } catch (erro) {
      lista.innerHTML = erroBloco(erro?.textoAmigavel || erro?.message || 'Falha ao carregar o crediário.');
      lista.querySelector('[data-recarregar]')?.addEventListener('click', () => void carregar());
    }
  }

  /* ------------------------------------------------------------- cadastro */

  function abrirCadastro() {
    modal({
      titulo: 'Novo cliente',
      render: () => html`
          <label class="campo"><span>Nome</span><input data-nome maxlength="120" placeholder="Maria da Silva" /></label>
          <label class="campo"><span>Telefone</span><input data-telefone maxlength="20" placeholder="(11) 99999-8888" /></label>
          <label class="campo"><span>Documento <span class="campo__dica">opcional</span></span><input data-documento maxlength="20" /></label>
          <div class="linha-campos">
            <label class="campo"><span>Aniversário <span class="campo__dica">opcional</span></span><input data-nascimento type="date" /></label>
            <label class="campo"><span>Preferências <span class="campo__dica">tamanho, estilo</span></span><input data-preferencias maxlength="200" /></label>
          </div>
          <label class="campo">
            <span>Limite combinado <span class="campo__dica">acima disso, só com aprovação</span> ${ajuda('Quanto você aceita deixar essa cliente dever. Passando disso, a venda só sai com aprovação de gerente ou dono e motivo — sem trocar o login de quem está no balcão.')}</span>
            <input data-limite inputmode="numeric" />
          </label>
        <button class="botao botao--acao botao--largo" data-ok>Cadastrar</button>
      `,
      aoAbrir: (corpo, fechar) => {
        let limite = 0;
        ligarCampoDinheiro(corpo.querySelector('[data-limite]'), 0, (v) => {
          limite = v;
        });
        const clientUuid = novoClientUuid();
        let enviando = false;
        corpo.querySelector('[data-ok]').addEventListener('click', async (e) => {
          if (enviando) return;
          const nome = corpo.querySelector('[data-nome]').value.trim();
          if (nome.length < 2) {
            aviso('Escreva o nome da cliente.', 'alerta');
            return;
          }
          enviando = true;
          e.currentTarget.disabled = true;
          try {
            await api.post('/clientes', {
              client_uuid: clientUuid,
              nome,
              telefone: corpo.querySelector('[data-telefone]').value.trim() || null,
              documento: corpo.querySelector('[data-documento]').value.trim() || null,
              limite: limite > 0 ? paraDecimalString(limite) : null,
              nascimento: corpo.querySelector('[data-nascimento]').value || null,
              preferencias: corpo.querySelector('[data-preferencias]').value.trim() || null,
            });
            fechar();
            aviso(`${nome} cadastrada.`);
            void carregar();
          } catch (erro) {
            avisarErro(erro);
            enviando = false;
            e.currentTarget.disabled = false;
          }
        });
      },
    });
  }

  /* -------------------------------------------------------------- extrato */

  // Compras e pagamentos vêm paginados juntos (o mesmo ?page=&size=): "Carregar mais" traz a
  // próxima leva das duas listas. Os totais do topo são da conta inteira, nunca da página —
  // a caderneta de anos não desce numa resposta só, e a conta continua fechando.
  const linhaVenda = (v) => html`
    <tr>
      <td><a href="#/vendas/${v.venda_id}">Venda #${v.venda_id}</a></td>
      <td>${diaNaLoja(v.vendida_em)}</td>
      <td class="direita dinheiro">${formatar(paraCentavos(v.no_fiado))}</td>
    </tr>`;
  const linhaPagamento = (p) => html`
    <tr>
      <td>${diaNaLoja(p.pago_em)}</td>
      <td>${p.forma.toLowerCase()}${p.estornado_em
        ? cru(html`<span class="celula-secundaria">estornado${p.motivo_estorno ? `: ${p.motivo_estorno}` : ''}</span>`) : ''}</td>
      <td class="direita dinheiro">${formatar(paraCentavos(p.valor))}</td>
      <td class="direita">${p.estornado_em ? '' : cru(html`<button class="botao botao--fantasma botao--pequeno" data-estornar-pagamento="${p.id}">Estornar</button>`)}</td>
    </tr>`;
  const temMais = ({ vendas, pagamentos }) =>
    vendas.page * vendas.size < Math.max(vendas.total, pagamentos.total);

  async function abrirExtrato(clienteId) {
    const buscar = (page) => api.get(`/clientes/${clienteId}/extrato`, { page, size: 20 });
    try {
      const extrato = await buscar(1);
      modal({
        titulo: extrato.cliente.nome,
        largura: '620px',
        render: () => html`
            ${extrato.cliente.nascimento || extrato.cliente.preferencias
              ? cru(html`<p class="texto-suave">${[extrato.cliente.nascimento && `Aniversário ${formatarData(extrato.cliente.nascimento)}`, extrato.cliente.preferencias].filter(Boolean).join(' · ')}</p>`)
              : ''}
            <div class="pdv__linha"><span class="texto-suave">Levou no fiado</span><span class="dinheiro">${formatar(paraCentavos(extrato.total_fiado))}</span></div>
            <div class="pdv__linha"><span class="texto-suave">Já pagou</span><span class="dinheiro">${formatar(paraCentavos(extrato.total_pago))}</span></div>
            <div class="pdv__linha"><span class="texto-suave">Devolveu</span><span class="dinheiro">${formatar(paraCentavos(extrato.total_devolvido))}</span></div>
            <div class="pdv__total"><span>Deve</span><strong class="dinheiro">${formatar(paraCentavos(extrato.deve))}</strong></div>

            <h3 style="margin-top:16px">Compras no fiado</h3>
            ${extrato.vendas.total
              ? cru(html`<table><tbody data-vendas>${extrato.vendas.items.map(linhaVenda)}</tbody></table>`)
              : cru('<p class="texto-suave">Nenhuma.</p>')}

            <h3 style="margin-top:16px">Pagamentos</h3>
            ${extrato.pagamentos.total
              ? cru(html`<table><tbody data-pagamentos>${extrato.pagamentos.items.map(linhaPagamento)}</tbody></table>`)
              : cru('<p class="texto-suave">Ainda não pagou nada.</p>')}
            ${temMais(extrato)
              ? cru('<button class="botao botao--neutro botao--largo" style="margin-top:12px" data-mais>Carregar mais</button>')
              : ''}

            <h3 style="margin-top:16px">Todas as compras</h3>
            <div data-historico></div>
            ${Number(extrato.deve) > 0
              ? ''
              : cru('<button class="botao botao--fantasma botao--pequeno" style="margin-top:16px" data-excluir>Excluir cadastro (pedido da cliente)</button>')}
        `,
        aoAbrir: (corpo, fechar) => {
          void mostrarCompras(corpo.querySelector('[data-historico]'), clienteId);
          corpo.addEventListener('click', async (e) => {
            const botao = e.target.closest('[data-estornar-pagamento]');
            if (!botao) return;
            const motivo = await perguntarTexto({
              titulo: 'Estornar recebimento',
              rotulo: 'Por que este recebimento está sendo desfeito? Ele fica no extrato, fora das somas.',
              confirmarTexto: 'Estornar',
            });
            if (!motivo) return;
            try {
              await api.post(
                `/clientes/${clienteId}/pagamentos/${botao.dataset.estornarPagamento}/estorno`,
                { motivo, client_uuid: novoClientUuid() },
              );
              fechar();
              aviso('Recebimento estornado; a dívida voltou ao extrato.');
              void carregar();
            } catch (erro) { avisarErro(erro); }
          });
          // LGPD: só quitada. A API anonimiza (nome, telefone, CPF e observação somem) e as
          // vendas ficam — a mensagem diz exatamente isso, que é o que a página pública promete.
          corpo.querySelector('[data-excluir]')?.addEventListener('click', async () => {
            fechar();
            const ok = await confirmar({
              titulo: 'Excluir o cadastro',
              mensagem: `Nome, telefone, CPF, aniversário, preferências e observação de ${extrato.cliente.nome} serão apagados de vez. As compras continuam no histórico, sem o nome. Não tem volta.`,
              confirmarTexto: 'Excluir',
              perigo: true,
            });
            if (!ok) return;
            try {
              await api.delete(`/clientes/${clienteId}`);
              aviso('Cadastro excluído. As vendas ficaram, sem os dados dela.');
              carregar();
            } catch (erro) {
              avisarErro(erro);
            }
          });
          const mais = corpo.querySelector('[data-mais]');
          let ultima = extrato;
          mais?.addEventListener('click', async () => {
            mais.disabled = true;
            try {
              ultima = await buscar(ultima.vendas.page + 1);
              corpo.querySelector('[data-vendas]')
                ?.insertAdjacentHTML('beforeend', ultima.vendas.items.map(linhaVenda).join(''));
              corpo.querySelector('[data-pagamentos]')
                ?.insertAdjacentHTML('beforeend', ultima.pagamentos.items.map(linhaPagamento).join(''));
              if (!temMais(ultima)) mais.remove();
            } catch (erro) {
              avisarErro(erro);
            } finally {
              mais.disabled = false;
            }
          });
        },
      });
    } catch (erro) {
      avisarErro(erro);
    }
  }

  /* ---------------------------------------------------------- recebimento */

  async function abrirRecebimento(clienteId) {
    const cliente = await api.get(`/clientes/${clienteId}`);
    modal({
      titulo: `Receber de ${cliente.nome}`,
      render: () => html`
          <p class="texto-suave">Deve <strong class="dinheiro">${formatar(paraCentavos(cliente.deve))}</strong>.</p>
          <label class="campo"><span>Valor recebido ${ajuda('Pode receber em partes. O sistema não aceita mais do que ela deve hoje, senão a loja é que ficaria devendo a ela.')}</span><input data-valor inputmode="numeric" /></label>
          <label class="campo">
            <span>Forma ${ajuda('Como o dinheiro entrou. O que você receber hoje entra na conferência da gaveta do dia por essa forma.')}</span>
            <select data-forma>
              <option value="DINHEIRO">Dinheiro</option>
              <option value="PIX">PIX</option>
              <option value="DEBITO">Débito</option>
              <option value="CREDITO">Crédito</option>
            </select>
          </label>
        <button class="botao botao--acao botao--largo" data-ok>Registrar pagamento</button>
      `,
      aoAbrir: (corpo, fechar) => {
        // Já vem preenchido com o que falta: é o valor que a pessoa digita em nove de dez
        // vezes, e o campo de dinheiro troca tudo no primeiro dígito se for outro.
        let valor = paraCentavos(cliente.deve);
        ligarCampoDinheiro(corpo.querySelector('[data-valor]'), valor, (v) => {
          valor = v;
        });
        // Um uuid por diálogo aberto, não por clique: se a resposta se perder no caminho e
        // a pessoa clicar de novo, o servidor reconhece o replay e responde o MESMO
        // pagamento. Com uuid novo a cada envio, o segundo clique perdoaria uma dívida que
        // ninguém pagou — que é justamente o que o UNIQUE de `customer_payments` existe
        // para impedir.
        const clientUuid = novoClientUuid();
        const botao = corpo.querySelector('[data-ok]');
        let enviando = false;
        botao.addEventListener('click', async () => {
          if (enviando) return;
          if (valor <= 0) {
            aviso('Informe o valor recebido.', 'alerta');
            return;
          }
          enviando = true;
          botao.disabled = true;
          botao.innerHTML = cru('<span class="giro" aria-hidden="true"></span> Registrando…');
          try {
            await api.post(`/clientes/${clienteId}/pagamentos`, {
              forma: corpo.querySelector('[data-forma]').value,
              valor: paraDecimalString(valor),
              client_uuid: clientUuid,
            });
            fechar();
            aviso(`${formatar(valor)} recebidos de ${cliente.nome}.`);
            void carregar();
          } catch (erro) {
            avisarErro(erro);
            enviando = false;
            botao.disabled = false;
            botao.textContent = 'Registrar pagamento';
          }
        });
      },
    });
  }

  await carregar();
}
