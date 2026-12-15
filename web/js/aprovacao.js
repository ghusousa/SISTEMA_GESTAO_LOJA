/**
 * Aprovação de gerente ou dono, na tela de quem está vendendo.
 *
 * Desconto acima do teto do cargo e fiado acima do limite não trocam o login nem perdem
 * o carrinho: o servidor recusa nomeado (`APROVACAO_NECESSARIA`), esta janela pede
 * e-mail, senha e motivo de quem aprova, e a MESMA venda é reenviada com a aprovação
 * junto. A senha vai só neste pedido, não fica guardada em lugar nenhum, e quem confere
 * é o servidor, com a mesma trava de força bruta do login.
 */

import { aviso, html, modal } from './ui.js';

export const precisaAprovacao = (erro) =>
  erro?.code === 'APROVACAO_NECESSARIA' || erro?.detail?.precisa_aprovacao === true;

/** Resolve `{email, senha, motivo}` ou `undefined` se a pessoa desistir. */
export function pedirAprovacao(mensagem) {
  return modal({
    titulo: 'Precisa de aprovação',
    largura: '440px',
    render: () => html`
      <p class="texto-suave">${mensagem || 'Esta venda passa da régua do seu cargo.'}</p>
      <p class="texto-suave">
        Quem aprova digita aqui, sem trocar o login e sem perder a venda. O motivo fica
        gravado junto, com o nome de quem aprovou.
      </p>
      <label class="campo"><span>E-mail do gerente ou do dono</span>
        <input data-email type="email" autocomplete="off" /></label>
      <label class="campo"><span>Senha de quem aprova</span>
        <input data-senha type="password" autocomplete="off" /></label>
      <label class="campo"><span>Motivo</span>
        <input data-motivo maxlength="300" placeholder="Ex.: cliente antiga, peça com defeito leve" /></label>
      <div class="modal__acoes">
        <button class="botao botao--neutro" data-nao>Voltar</button>
        <button class="botao botao--acao" data-ok>Aprovar e registrar</button>
      </div>
    `,
    aoAbrir: (corpo, fechar) => {
      corpo.querySelector('[data-nao]').addEventListener('click', () => fechar(undefined));
      corpo.querySelector('[data-ok]').addEventListener('click', () => {
        const email = corpo.querySelector('[data-email]').value.trim();
        const senha = corpo.querySelector('[data-senha]').value;
        const motivo = corpo.querySelector('[data-motivo]').value.trim();
        if (!email || !senha) return aviso('E-mail e senha de quem aprova.', 'alerta');
        if (motivo.length < 3) return aviso('Escreva o motivo da aprovação.', 'alerta');
        fechar({ email, senha, motivo });
      });
    },
  });
}
