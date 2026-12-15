/**
 * Detalhe de uma venda, e o cancelamento.
 *
 * Cancelar não apaga nada: a venda fica com status CANCELADA e as peças voltam ao estoque
 * por uma movimentação de ESTORNO. O motivo é obrigatório e aparece aqui para sempre.
 *
 * Com NFC-e autorizada, o motivo vai para a SEFAZ (mínimo de 15 letras) e a nota é
 * cancelada ANTES da venda: se o emissor recusar, a venda não é cancelada (ADR-41).
 */

import { api } from '../api.js';
import { formatar, paraCentavos } from '../dinheiro.js';
import { cartaoNfce, situacaoDaNfce } from '../nfce.js';
import { recarregarRota } from '../router.js';
import { novoClientUuid } from '../store.js';
import { PODE, pode } from '../permissoes.js';
import {
  ajuda,
  aviso,
  avisarErro,
  carregando,
  cru,
  dataHora,
  erroBloco,
  etiqueta,
  grade,
  html,
  numero,
  perguntarTexto,
  plural,
  rotuloPagamento,
} from '../ui.js';

export async function render(raiz, { id }) {
  raiz.innerHTML = `<div class="pagina">${carregando()}</div>`;
  const veDinheiro = pode(PODE.VER_DINHEIRO);

  let venda;
  let nfce;
  try {
    // A nota vem junto e nunca derruba a tela: sem ela, o detalhe da venda segue igual.
    [venda, nfce] = await Promise.all([api.get(`/vendas/${id}`), situacaoDaNfce(id)]);
  } catch (erro) {
    raiz.innerHTML = `<div class="pagina">${erroBloco(erro.textoAmigavel)}</div>`;
    return;
  }

  const cancelada = venda.status === 'CANCELADA';
  const subtotal = paraCentavos(venda.subtotal);
  const desconto = paraCentavos(venda.desconto);
  const total = paraCentavos(venda.total);
  // Custo e lucro vêm do servidor, líquidos de devolução e cancelamento:
  // refazer a conta aqui mostrava lucro cheio de venda devolvida/cancelada.
  // Custo desconhecido é null, nunca zero, e o lucro fica sem base.
  const semCusto = veDinheiro && venda.custo_conhecido === false;
  const custo = veDinheiro && !semCusto && venda.custo_total != null ? paraCentavos(venda.custo_total) : null;
  const lucro = veDinheiro && venda.lucro_bruto != null ? paraCentavos(venda.lucro_bruto) : null;
  const receitaLiquida = venda.receita_liquida != null ? paraCentavos(venda.receita_liquida) : total;

  raiz.innerHTML = html`
    <div class="pagina">
      <div class="pagina__topo">
        <div>
          <a class="botao botao--fantasma botao--pequeno" href="#/vendas">← Vendas</a>
          <h1>Venda #${numero(venda.id)} ${cancelada ? cru(etiqueta('Cancelada', 'perigo')) : ''}</h1>
          <p class="texto-suave">
            ${dataHora(venda.vendida_em)} · ${venda.vendedor} ·
            ${plural(venda.quantidade_pecas, 'peça', 'peças')}
            ${venda.cliente ? cru(html` · cliente <strong>${venda.cliente}</strong>`) : ''}
          </p>
        </div>
        <div class="pagina__acoes">
          <a class="botao botao--fantasma" href="#/vendas/${venda.id}/recibo">Recibo</a>
          ${!cancelada && pode(PODE.DEVOLVER_VENDA)
            ? cru(html`<a class="botao" href="#/vendas/devolucao?venda=${venda.id}">Devolver peça</a>${ajuda('O valor volta pelas mesmas formas em que a cliente pagou, e o que não couber vira vale. Troca é isto mais uma venda nova.')}`)
            : ''}
          ${!cancelada && pode(PODE.CANCELAR_VENDA)
            ? cru(html`<button class="botao botao--perigo" data-cancelar>Cancelar venda</button>${ajuda('Desfaz a venda inteira: as peças voltam ao estoque e o motivo fica guardado. Se alguma peça já foi devolvida, devolva o resto em vez de cancelar.')}`)
            : ''}
        </div>
      </div>

      ${cancelada
        ? cru(html`
            <div class="vazio vazio--erro" style="text-align:left;padding:16px">
              <p class="vazio__titulo">Venda cancelada em ${dataHora(venda.cancelada_em)}</p>
              <p class="texto-suave">Motivo: ${venda.motivo_cancelamento || '—'}</p>
              <p class="texto-suave">As peças voltaram ao estoque por uma movimentação de estorno.</p>
            </div>
          `)
        : ''}

      <div class="grade-cartoes" style="margin-top:16px">
        <div class="indicador indicador--destaque">
          <div class="indicador__rotulo">Total</div>
          <div class="indicador__valor dinheiro">${formatar(total)}</div>
          <div class="indicador__nota">${venda.pagamentos.map((p) => rotuloPagamento(p)).join(' + ')}</div>
        </div>
        ${veDinheiro
          ? cru(html`
              <div class="indicador">
                <div class="indicador__rotulo">Custo das peças ${ajuda('O que a loja pagou ao fornecedor por estas peças. Fica congelado: mudar o custo amanhã não altera esta venda. Vendedora e supervisora não veem este número.')}</div>
                <div class="indicador__valor dinheiro">${custo === null ? 'sem custo' : formatar(custo)}</div>
                <div class="indicador__nota">congelado no momento da venda</div>
              </div>
              <div class="indicador">
                <div class="indicador__rotulo">Lucro bruto ${ajuda('Total da venda menos o custo das peças. Não desconta as despesas da loja nem a taxa da maquininha — o Resultado dos relatórios desconta as duas.')}</div>
                <div class="indicador__valor dinheiro ${cru(lucro !== null && lucro < 0 ? 'negativo' : 'positivo')}">${lucro === null ? 'sem base' : formatar(lucro)}</div>
                <div class="indicador__nota">
                  ${lucro === null ? 'peça sem custo conhecido nesta venda' : receitaLiquida > 0 ? `${numero(Math.round((lucro / receitaLiquida) * 100))}% da receita líquida` : '—'}
                </div>
              </div>
            `)
          : ''}
      </div>

      <div class="tabela-rolagem" style="margin-top:16px">
        <table>
          <thead>
            <tr>
              <th>Peça</th>
              <th class="direita">Preço</th>
              ${veDinheiro ? cru('<th class="direita">Custo</th>') : ''}
              <th class="centro">Qtd</th>
              <th class="direita">Total</th>
            </tr>
          </thead>
          <tbody>
            ${venda.itens.map(
              (i) => html`
                <tr>
                  <td>
                    <span class="celula-principal">${i.produto}</span>
                    <span class="celula-secundaria">${grade(i.tamanho, i.cor)} · ${i.codigo_barras}</span>
                  </td>
                  <td class="direita dinheiro">${formatar(paraCentavos(i.preco_unitario))}</td>
                  ${veDinheiro
                    ? cru(html`<td class="direita dinheiro texto-suave">${i.custo_unitario == null ? 'sem custo' : formatar(paraCentavos(i.custo_unitario))}</td>`)
                    : ''}
                  <td class="centro dinheiro">
                    ${numero(i.quantidade)}
                    ${(i.quantidade_devolvida || 0) > 0
                      ? cru(html`<span class="celula-secundaria alerta">${numero(i.quantidade_devolvida)} devolvida(s)</span>`)
                      : ''}
                  </td>
                  <td class="direita dinheiro celula-principal">${formatar(paraCentavos(i.total_item))}</td>
                </tr>
              `,
            )}
          </tbody>
          <tfoot>
            <tr>
              <td colspan="${cru(veDinheiro ? 3 : 2)}" class="direita">Subtotal</td>
              <td colspan="2" class="direita dinheiro">${formatar(subtotal)}</td>
            </tr>
            ${desconto > 0
              ? cru(html`
                  <tr>
                    <td colspan="${cru(veDinheiro ? 3 : 2)}" class="direita">Desconto</td>
                    <td colspan="2" class="direita dinheiro negativo">− ${formatar(desconto)}</td>
                  </tr>
                `)
              : ''}
            <tr>
              <td colspan="${cru(veDinheiro ? 3 : 2)}" class="direita">Total</td>
              <td colspan="2" class="direita dinheiro">${formatar(total)}</td>
            </tr>
          </tfoot>
        </table>
      </div>

      <div class="cartao" style="margin-top:16px">
        <div class="cartao__topo"><h2>Pagamento</h2></div>
        <div class="cartao__corpo">
          ${venda.pagamentos.map(
            (p) => html`
              <div class="pagamento-linha">
                <strong>${rotuloPagamento(p)}</strong>
                ${veDinheiro && paraCentavos(p.taxa) > 0
                  ? cru(html`<span class="texto-suave">maquininha ${formatar(paraCentavos(p.taxa))} (${p.taxa_percentual}%)</span>`)
                  : ''}
                <span class="dinheiro">${formatar(paraCentavos(p.valor))}</span>
              </div>
            `,
          )}
          ${venda.observacao ? cru(html`<p class="texto-suave">Observação: ${venda.observacao}</p>`) : ''}
        </div>
      </div>

      <div data-devolucoes></div>
      <div data-nfce></div>
    </div>
  `;

  cartaoNfce(raiz.querySelector('[data-nfce]'), venda, nfce);

  // Devoluções da venda, com estorno auditável: a errada sai das somas e
  // fica no histórico, nunca é apagada.
  void (async () => {
    const area = raiz.querySelector('[data-devolucoes]');
    let devolucoes;
    try {
      devolucoes = await api.get(`/vendas/${venda.id}/devolucoes`);
    } catch (erro) {
      area.innerHTML = erroBloco(erro?.textoAmigavel || 'Não deu para carregar as devoluções.');
      return;
    }
    if (!devolucoes.length) return;
    area.innerHTML = html`
      <div class="cartao" style="margin-top:16px">
        <div class="cartao__topo"><h2>Devoluções</h2></div>
        <div class="cartao__corpo">
          ${devolucoes.map((d) => html`
            <div class="pagamento-linha">
              <strong>#${numero(d.id)} · ${dataHora(d.devolvida_em)}</strong>
              <span class="texto-suave">${d.motivo || ''}${d.estornada_em ? ` · estornada${d.motivo_estorno ? `: ${d.motivo_estorno}` : ''}` : ''}</span>
              <span class="dinheiro">${formatar(paraCentavos(d.total))}</span>
              ${!d.estornada_em && pode(PODE.DEVOLVER_VENDA)
                ? cru(html`<button class="botao botao--fantasma botao--pequeno" data-estornar-devolucao="${d.id}">Estornar</button>`) : ''}
            </div>`)}
        </div>
      </div>`;
    area.querySelectorAll('[data-estornar-devolucao]').forEach((botao) =>
      botao.addEventListener('click', async () => {
        const motivo = await perguntarTexto({
          titulo: 'Estornar devolução',
          rotulo: 'Por que esta devolução está sendo desfeita? Peça, dinheiro e vale voltam; o histórico fica.',
          confirmarTexto: 'Estornar',
        });
        if (!motivo) return;
        botao.disabled = true;
        try {
          await api.post(
            `/vendas/${venda.id}/devolucoes/${botao.dataset.estornarDevolucao}/estorno`,
            { motivo, client_uuid: novoClientUuid() },
          );
          aviso('Devolução estornada.');
          recarregarRota();
        } catch (erro) { avisarErro(erro); botao.disabled = false; }
      }));
  })();

  raiz.querySelector('[data-cancelar]')?.addEventListener('click', async (evento) => {
    const comNota = nfce?.nota?.status === 'AUTORIZADA';
    const motivo = await perguntarTexto({
      titulo: `Cancelar a venda #${venda.id}`,
      rotulo: comNota
        ? 'Por que esta venda está sendo cancelada? A NFC-e será cancelada junto, e o motivo vai para a SEFAZ (mínimo 15 letras).'
        : 'Por que esta venda está sendo cancelada?',
      placeholder: 'Ex.: cliente desistiu na hora do pagamento',
      minimo: comNota ? 15 : 3,
      confirmarTexto: 'Cancelar venda',
    });
    if (!motivo) return;

    const botao = evento.currentTarget;
    botao.disabled = true;
    botao.innerHTML = cru('<span class="giro" aria-hidden="true"></span> Cancelando…');
    try {
      await api.post(`/vendas/${venda.id}/cancelamento`, { motivo });
      aviso(comNota ? 'NFC-e e venda canceladas; peças de volta ao estoque.' : 'Venda cancelada e peças devolvidas ao estoque.');
      recarregarRota();
    } catch (erro) {
      avisarErro(erro);
      botao.disabled = false;
      botao.textContent = 'Cancelar venda';
    }
  });
}
