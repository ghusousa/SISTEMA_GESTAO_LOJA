/**
 * Caixa por turno e fechamento em contagem CEGA.
 *
 * A contagem lê `GET /caixa/contagem`, que não entrega valor esperado nenhum:
 * quem conta digita o que achou, sem número do sistema na tela nem campo
 * pré-preenchido. O esperado só aparece depois de gravar (ou em dia já
 * fechado). Se o servidor recusar por diferença sem observação, a contagem
 * congela como foi digitada e só a observação entra — nada de ajustar o
 * contado para bater. Turno: abertura com fundo, sangria e suprimento com
 * motivo; dia antigo sem turno continua fechável (SEM_ABERTURA), sem fundo
 * inventado. Refechar cria revisão no servidor e preserva a anterior.
 */

import { api } from '../api.js';
import { formatar, paraCentavos, paraDecimalString } from '../dinheiro.js';
import { novoClientUuid } from '../store.js';
import {
  FORMAS, ajuda, aviso, avisarErro, carregando, cru, data as formatarData,
  dataHora, erroBloco, etiqueta, hojeISO, html, ligarCampoDinheiro, numero, plural,
} from '../ui.js';

export async function render(raiz, _params, consulta) {
  let dia = consulta.data || hojeISO();
  let digitados = new Map();
  let observacao = '';
  let congelada = false; // contagem já apresentada ao servidor: só a observação muda
  let refazendo = false;
  let gravando = false;
  let chaveTurno = novoClientUuid();
  let chaveMovimento = novoClientUuid();

  raiz.innerHTML = html`
    <div class="pagina">
      <div class="pagina__topo">
        <div>
          <h1>Caixa do dia</h1>
          <p class="texto-suave">Turno da gaveta e contagem cega: conte sem ver o esperado.</p>
        </div>
        <div class="pagina__acoes">
          <label class="campo" style="margin:0"><span>Dia</span>
            <input data-dia type="date" value="${dia}" max="${hojeISO()}" /></label>
        </div>
      </div>
      <div data-conteudo></div>
      <div data-historico style="margin-top:24px"></div>
    </div>`;
  const area = raiz.querySelector('[data-conteudo]');
  const areaHistorico = raiz.querySelector('[data-historico]');

  async function carregar() {
    area.innerHTML = carregando();
    try {
      const contagem = await api.get('/caixa/contagem', { data: dia });
      if (contagem.fechado && !refazendo) {
        desenharFechado(await api.get('/caixa/dia', { data: dia }), contagem);
      } else {
        desenharContagem(contagem);
      }
    } catch (erro) {
      area.innerHTML = erroBloco(erro.textoAmigavel);
    }
    void carregarHistorico();
  }

  function painelTurno(c) {
    if (c.estado_abertura === 'TURNO_ABERTO') {
      return html`
        <div class="cartao"><div class="cartao__corpo">
          <h2>Turno aberto</h2>
          <p class="texto-suave">Sangria tira dinheiro da gaveta; suprimento põe. Os dois com motivo, no histórico do turno.</p>
          <label class="campo"><span>Tipo</span>
            <select data-mov-tipo><option value="SANGRIA">Sangria</option>
            <option value="SUPRIMENTO">Suprimento</option></select></label>
          <label class="campo"><span>Valor</span><input data-mov-valor inputmode="numeric" /></label>
          <label class="campo"><span>Motivo</span><input data-mov-motivo maxlength="500" placeholder="Ex.: depósito no banco" /></label>
          <button class="botao" data-mover>Registrar movimento</button>
        </div></div>`;
    }
    if (c.estado_abertura === 'SEM_ABERTURA' && dia === hojeISO()) {
      return html`
        <div class="cartao"><div class="cartao__corpo">
          <h2>Abrir o turno</h2>
          <p class="texto-suave">Conte o fundo que está na gaveta agora. Sem abertura o dia ainda fecha, mas o fundo fica fora da conta.</p>
          <label class="campo"><span>Fundo contado</span><input data-fundo inputmode="numeric" /></label>
          <button class="botao botao--acao" data-abrir>Abrir turno</button>
        </div></div>`;
    }
    return c.estado_abertura === 'TURNO_FECHADO'
      ? html`<p class="texto-suave">Turno deste dia já fechado.</p>`
      : html`<p class="texto-suave">Dia sem abertura de turno: nenhum fundo é inventado.</p>`;
  }

  function ligarTurno(c) {
    const campoFundo = area.querySelector('[data-fundo]');
    if (campoFundo) {
      const fundo = ligarCampoDinheiro(campoFundo, 0);
      area.querySelector('[data-abrir]').addEventListener('click', async (e) => {
        e.currentTarget.disabled = true;
        try {
          await api.post('/caixa/turnos', {
            fundo: paraDecimalString(fundo.valor()), client_uuid: chaveTurno,
          });
          chaveTurno = novoClientUuid();
          aviso('Turno aberto com o fundo contado.');
          void carregar();
        } catch (erro) { avisarErro(erro); e.currentTarget.disabled = false; }
      });
    }
    const campoValor = area.querySelector('[data-mov-valor]');
    if (campoValor) {
      const valor = ligarCampoDinheiro(campoValor, 0);
      area.querySelector('[data-mover]').addEventListener('click', async (e) => {
        const motivo = area.querySelector('[data-mov-motivo]').value.trim();
        if (valor.valor() <= 0) return aviso('Informe o valor do movimento.', 'alerta');
        if (motivo.length < 3) return aviso('Escreva o motivo do movimento.', 'alerta');
        e.currentTarget.disabled = true;
        try {
          await api.post(`/caixa/turnos/${c.turno_id}/movimentos`, {
            tipo: area.querySelector('[data-mov-tipo]').value,
            valor: paraDecimalString(valor.valor()), motivo, client_uuid: chaveMovimento,
          });
          chaveMovimento = novoClientUuid();
          aviso('Movimento do turno registrado.');
          void carregar();
        } catch (erro) { avisarErro(erro); e.currentTarget.disabled = false; }
      });
    }
  }

  function desenharContagem(c) {
    area.innerHTML = html`
      ${painelTurno(c)}
      <div class="cartao" style="margin-top:16px">
        <div class="cartao__topo"><h2>Contagem cega ${ajuda('O esperado não aparece antes de gravar: conferir é contar, não copiar o número do sistema.')}</h2>
          <span class="texto-fraco">${formatarData(c.data)} · conte cada forma e digite o que achou</span></div>
        <div class="tabela-rolagem" style="border:0;box-shadow:none;border-radius:0">
          <table><thead><tr><th>Forma de pagamento</th><th class="direita">Contado</th></tr></thead>
          <tbody>${c.formas.map((forma) => html`
            <tr><td class="celula-principal">${FORMAS[forma] || forma}</td>
            <td class="direita"><input data-contado="${forma}" style="width:130px;text-align:right"
              aria-label="Valor contado em ${FORMAS[forma] || forma}" /></td></tr>`)}</tbody></table>
        </div>
        <div class="cartao__corpo">
          ${congelada ? cru('<p class="texto-suave">A contagem não bateu e ficou congelada como foi digitada. Escreva a observação para gravar.</p>') : ''}
          <label class="campo"><span>Observação <span class="campo__dica">obrigatória se houver diferença</span></span>
            <input data-observacao maxlength="2000" placeholder="Ex.: troco tirado para o almoço" /></label>
          <div class="pagina__acoes" style="justify-content:flex-end">
            <button class="botao botao--acao botao--grande" data-fechar>${refazendo ? 'Gravar revisão' : 'Fechar caixa do dia'}</button>
          </div>
        </div>
      </div>`;
    ligarTurno(c);
    c.formas.forEach((forma) => {
      const campo = area.querySelector(`[data-contado="${forma}"]`);
      ligarCampoDinheiro(campo, digitados.get(forma) ?? 0, (valor) => digitados.set(forma, valor));
      if (!digitados.has(forma)) campo.value = '';
      campo.disabled = congelada;
    });
    const campoObs = area.querySelector('[data-observacao]');
    campoObs.value = observacao;
    campoObs.addEventListener('input', () => { observacao = campoObs.value; });
    area.querySelector('[data-fechar]').addEventListener('click', async (evento) => {
      if (gravando) return;
      const semContar = c.formas.filter((f) => !digitados.has(f));
      if (semContar.length) {
        return aviso(`Falta contar: ${semContar.map((f) => FORMAS[f] || f).join(', ')}. Zero contado também se digita.`, 'alerta');
      }
      gravando = true;
      evento.currentTarget.disabled = true;
      try {
        const fechamento = await api.post('/caixa/fechamentos', {
          data: dia,
          contagens: c.formas.map((forma) => ({
            forma, valor_contado: paraDecimalString(digitados.get(forma)),
          })),
          observacao: observacao.trim() || null,
        });
        digitados = new Map(); observacao = ''; congelada = false; refazendo = false;
        const d = paraCentavos(fechamento.diferenca);
        aviso(d === 0 ? 'Caixa fechado: contagem bateu com o sistema.'
          : `Caixa fechado com diferença de ${formatar(d)} (revisão ${fechamento.revisao}).`,
          d === 0 ? 'ok' : 'alerta');
        void carregar();
      } catch (erro) {
        if (erro?.detail?.diferencas) {
          congelada = true;
          aviso('O caixa não bateu. A contagem ficou congelada; escreva a observação.', 'alerta');
          desenharContagem(c);
        } else { avisarErro(erro); evento.currentTarget.disabled = false; }
      } finally { gravando = false; }
    });
  }

  function desenharFechado(resumo, c) {
    area.innerHTML = html`
      <div class="grade-cartoes">
        <div class="indicador indicador--destaque"><div class="indicador__rotulo">Esperado no caixa</div>
          <div class="indicador__valor dinheiro">${formatar(paraCentavos(resumo.total_esperado))}</div>
          <div class="indicador__nota">${formatarData(resumo.data)}</div></div>
        <div class="indicador"><div class="indicador__rotulo">Vendas do dia</div>
          <div class="indicador__valor">${numero(resumo.quantidade_vendas)}</div>
          <div class="indicador__nota">${resumo.quantidade_canceladas
            ? `${plural(resumo.quantidade_canceladas, 'cancelada', 'canceladas')} não entram na conta` : 'nenhuma cancelada'}</div></div>
        <div class="indicador"><div class="indicador__rotulo">Situação</div>
          <div class="indicador__valor" style="font-size:20px">${cru(etiqueta('Já conferido', 'ok'))}</div>
          <div class="indicador__nota">refazer cria revisão e preserva a anterior</div></div>
      </div>
      <div class="tabela-rolagem" style="margin-top:16px"><table>
        <thead><tr><th>Forma</th><th class="direita">Esperado</th><th class="direita">Contado</th><th class="direita">Diferença</th></tr></thead>
        <tbody>${resumo.linhas.map((l) => html`<tr>
          <td class="celula-principal">${FORMAS[l.forma] || l.forma}</td>
          <td class="direita dinheiro texto-suave">${formatar(paraCentavos(l.esperado))}</td>
          <td class="direita dinheiro">${l.contado != null ? formatar(paraCentavos(l.contado)) : '—'}</td>
          <td class="direita dinheiro">${l.diferenca != null ? (paraCentavos(l.diferenca) === 0 ? 'confere' : formatar(paraCentavos(l.diferenca))) : '—'}</td>
        </tr>`)}</tbody></table></div>
      <div class="pagina__acoes" style="margin-top:14px">
        <button class="botao" data-refazer>Refazer contagem (cega)</button>
        ${c.fechamento_id ? cru('<button class="botao botao--neutro" data-revisoes>Ver revisões</button>') : ''}
      </div>
      <div data-lista-revisoes></div>`;
    area.querySelector('[data-refazer]').addEventListener('click', () => {
      refazendo = true; digitados = new Map(); observacao = ''; congelada = false;
      void carregar();
    });
    area.querySelector('[data-revisoes]')?.addEventListener('click', async () => {
      const destino = area.querySelector('[data-lista-revisoes]');
      try {
        const { items } = await api.get(`/caixa/fechamentos/${c.fechamento_id}/revisoes`, { size: 50 });
        destino.innerHTML = html`<h2 style="margin:16px 0 10px">Revisões</h2>
          ${items.map((r) => html`<p class="texto-suave">Revisão ${numero(r.revisao)} · ${r.fechado_por} ·
            ${dataHora(r.criado_em)} · esperado ${formatar(paraCentavos(r.total_esperado))} ·
            contado ${formatar(paraCentavos(r.total_contado))}${r.observacao ? ` · ${r.observacao}` : ''}</p>`)}`;
      } catch (erro) { destino.innerHTML = erroBloco(erro?.textoAmigavel || 'Não deu para carregar as revisões.'); }
    });
  }

  async function carregarHistorico() {
    try {
      const { items } = await api.get('/caixa/fechamentos', { size: 10 });
      if (!items.length) { areaHistorico.innerHTML = ''; return; }
      areaHistorico.innerHTML = html`
        <h2 style="margin-bottom:10px">Últimos fechamentos</h2>
        <div class="tabela-rolagem"><table>
          <thead><tr><th>Dia</th><th>Quem fechou</th><th class="direita">Esperado</th>
            <th class="direita">Contado</th><th class="direita">Diferença</th><th>Observação</th></tr></thead>
          <tbody>${items.map((f) => {
            const d = paraCentavos(f.diferenca);
            return html`<tr class="clicavel" data-dia="${f.data}" tabindex="0">
              <td class="celula-principal">${formatarData(f.data)}</td>
              <td class="texto-suave">${f.fechado_por}<span class="celula-secundaria">${dataHora(f.fechado_em)}</span></td>
              <td class="direita dinheiro texto-suave">${formatar(paraCentavos(f.total_esperado))}</td>
              <td class="direita dinheiro">${formatar(paraCentavos(f.total_contado))}</td>
              <td class="direita dinheiro ${cru(d === 0 ? 'texto-suave' : d > 0 ? 'positivo' : 'negativo')}">${d === 0 ? 'confere' : formatar(d)}</td>
              <td class="texto-fraco">${f.observacao || ''}</td></tr>`;
          })}</tbody></table></div>`;
      areaHistorico.querySelectorAll('[data-dia]').forEach((tr) => tr.addEventListener('click', () => {
        dia = tr.dataset.dia; refazendo = false; congelada = false; digitados = new Map();
        raiz.querySelector('[data-dia]').value = dia; void carregar();
      }));
    } catch (erro) {
      areaHistorico.innerHTML = erroBloco(erro?.textoAmigavel || 'Não deu para carregar o histórico de fechamentos.');
    }
  }

  raiz.querySelector('[data-dia]').addEventListener('change', (e) => {
    dia = e.target.value || hojeISO();
    digitados = new Map(); observacao = ''; congelada = false; refazendo = false;
    void carregar();
  });
  await carregar();
}
