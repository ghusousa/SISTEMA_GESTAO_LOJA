/**
 * O endereço do servidor da loja, como o aparelho guarda e como cada pedaço do app o usa.
 *
 * A base é `esquema://host[:porta][/caminho]`. O caminho existe desde a ADR-46: a loja
 * responde em `https://loja.x.com.br` e a demonstração, no MESMO domínio, em
 * `https://loja.x.com.br/demo`. Tudo o que o app pede sai daqui — a API, a renovação da
 * sessão, o canal de tempo real, a foto, o teste de saúde e a política de privacidade —,
 * sempre juntando TEXTO à base. Nunca `new URL('/api/v1', base)`: a barra do começo apaga o
 * caminho, e o celular ligado na demonstração passaria a falar com a loja de verdade.
 *
 * Tudo aqui é texto e regex, de propósito, como em `lib/leitorRemoto.ts`: o `URL` do React
 * Native não baixa a caixa do host, não sabe IPv6 e não recusa nada. O teste roda no Node,
 * que tem o `URL` completo — com o mesmo código no Node e no Hermes, o resultado é um só.
 */

/**
 * O que vem depois disto é rota do sistema, nunca parte do endereço: `/app` é a tela do
 * navegador (`/app/#/pdv`) e `/api`, a API. A partir do primeiro segmento assim, sai tudo.
 */
const ROTA_DO_SISTEMA = /\/(?:app|api)(?:\/.*)?$/i;

const PORTA_PADRAO = { http: '80', https: '443' } as const;

type Esquema = keyof typeof PORTA_PADRAO;

/** `192.168.0.10`, com cada número até 255 (os zeros da frente não contam). */
function lerIpv4(host: string): string | null {
  const numeros = host.split('.');
  if (numeros.length !== 4 || !numeros.every((n) => /^\d{1,3}$/.test(n) && Number(n) <= 255)) {
    return null;
  }
  return numeros.map(Number).join('.');
}

/**
 * Host em minúsculas e sem o ponto final; `null` se não serve. Um host que termina em
 * número só vale como IPv4 inteiro: `192.168.0.300` e `192.168.0` são dígito errado, e a
 * tela diz "confira os números" em vez de testar um endereço que não existe.
 */
function lerHost(texto: string): string | null {
  const host = texto.toLowerCase().replace(/\.$/, '');
  if (host.startsWith('[')) return lerIpv6(host) ? host : null;
  if (!/^[a-z0-9_-]+(?:\.[a-z0-9_-]+)*$/.test(host)) return null;
  const ultimo = host.slice(host.lastIndexOf('.') + 1);
  return /^\d+$/.test(ultimo) ? lerIpv4(host) : host;
}

/** Os 8 grupos de um IPv6 (com `::` e cauda IPv4), ou `null` se não é IPv6 de verdade. */
function lerIpv6(host: string): number[] | null {
  if (!host.startsWith('[') || !host.endsWith(']')) return null;
  let texto = host.slice(1, -1);
  const v4 = /(\d{1,3}(?:\.\d{1,3}){3})$/.exec(texto);
  if (v4) {
    const ip = lerIpv4(v4[1]);
    if (!ip) return null;
    const n = ip.split('.').map(Number);
    texto = `${texto.slice(0, v4.index)}${((n[0] << 8) | n[1]).toString(16)}:${((n[2] << 8) | n[3]).toString(16)}`;
  }
  const metades = texto.split('::');
  if (metades.length > 2) return null;
  const grupos = (s: string) => (s === '' ? [] : s.split(':'));
  let partes: string[];
  if (metades.length === 2) {
    const [a, b] = [grupos(metades[0]), grupos(metades[1])];
    if (a.length + b.length > 7) return null;
    partes = [...a, ...Array(8 - a.length - b.length).fill('0'), ...b];
  } else partes = grupos(texto);
  if (partes.length !== 8 || !partes.every((g) => /^[0-9a-f]{1,4}$/.test(g))) return null;
  return partes.map((g) => parseInt(g, 16));
}

/**
 * Onde HTTP puro é aceito — a régua inteira, nomeada:
 * IPv4 privado (10/8, 172.16/12, 192.168/16), loopback (127/8), link-local (169.254/16) e
 * CGNAT (100.64/10, decidido ACEITAR: não é roteável na internet e é a faixa de redes
 * sobrepostas tipo Tailscale; quem não quiser, usa HTTPS); IPv6 loopback (::1), ULA
 * (fc00::/7) e link-local (fe80::/10); nome local tratado: sem ponto (`servidor`),
 * `localhost` e sufixos `.local`/`.lan`/`.home`/`.internal`/`.intranet`.
 * Todo o resto — IP público, domínio da internet, 0.0.0.0, multicast, documentação —
 * exige HTTPS: senha e token em HTTP na internet viajam legíveis.
 */
export function ehRedeLocal(host: string): boolean {
  const nome = host.toLowerCase().replace(/\.$/, '');
  if (nome.startsWith('[')) {
    const g = lerIpv6(nome);
    if (!g) return false;
    if (g.every((x, i) => x === (i === 7 ? 1 : 0))) return true; // ::1
    if ((g[0] & 0xfe00) === 0xfc00) return true; // fc00::/7
    if ((g[0] & 0xffc0) === 0xfe80) return true; // fe80::/10
    return false;
  }
  const ip = lerIpv4(nome);
  if (ip) {
    const [a, b] = ip.split('.').map(Number);
    return (
      a === 10 || a === 127 ||
      (a === 172 && b >= 16 && b <= 31) ||
      (a === 192 && b === 168) ||
      (a === 169 && b === 254) ||
      (a === 100 && b >= 64 && b <= 127)
    );
  }
  if (/^[\d.]+$/.test(nome)) return false; // número que não é IPv4 não é nome local
  return (
    !nome.includes('.') ||
    nome === 'localhost' ||
    /\.(?:local|lan|home|internal|intranet)$/.test(nome) ||
    nome.endsWith('.localhost')
  );
}

/**
 * Arruma o que a pessoa digitou (ou colou) na tela "Conectar à loja".
 *
 * O caso mais comum não é digitar o endereço "certo": é repetir o que está na barra do
 * navegador do computador do balcão — algo como `http://192.168.0.10/app/#/pdv`, ou
 * `https://loja.x.com.br/demo/app/#/pdv` na demonstração. Fica a BASE: esquema, host em
 * minúsculas, a porta que não for a padrão e o caminho até a tela do navegador ou a API,
 * sem barra no fim, sem `?` e sem `#`. Usuário e senha de dentro do endereço caem fora.
 *
 * Sem esquema: `http://` para a rede local (IP, nome sem ponto, `*.local`), que é a loja
 * típica rodando sem certificado; `https://` para domínio, que é o único que o iPhone abre
 * na internet. Esquema digitado é respeitado — menos `http://` fora da rede local,
 * que é recusado com o porquê (`conferirEndereco`): senha em HTTP público viaja legível.
 *
 * Devolve `null` quando não dá para aproveitar nada.
 */
export type ConferenciaDoEndereco =
  | { ok: true; endereco: string }
  | { ok: false; mensagem: string };

const INVALIDO: ConferenciaDoEndereco = { ok: false, mensagem: 'Endereço inválido. Confira os números.' };

/** Como `normalizarEndereco`, mas a recusa ensina o porquê (HTTP público, por exemplo). */
export function conferirEndereco(bruto: string | null | undefined): ConferenciaDoEndereco {
  const texto = String(bruto ?? '').trim();
  if (!texto || /\s/.test(texto)) return INVALIDO;

  let esquema: Esquema | null = null;
  let resto = texto;
  const comEsquema = /^([a-z][a-z0-9+.-]*):\/\//i.exec(texto);
  if (comEsquema) {
    const nome = comEsquema[1].toLowerCase();
    if (nome !== 'http' && nome !== 'https') return INVALIDO;
    esquema = nome;
    resto = texto.slice(comEsquema[0].length);
  }

  // Autoridade (`usuario@host:porta`) vai até a primeira barra, `?` ou `#`.
  const corte = resto.search(/[/?#]/);
  const autoridade = (corte < 0 ? resto : resto.slice(0, corte)).replace(/^.*@/, '');
  const caminho = corte < 0 ? '' : resto.slice(corte).split(/[?#]/, 1)[0];

  const partes = /^(\[[^\]]*\]|[^:]*)(?::(\d*))?$/.exec(autoridade);
  if (!partes) return INVALIDO;
  const host = lerHost(partes[1]);
  if (!host) return INVALIDO;

  const esquemaFinal: Esquema = esquema ?? (ehRedeLocal(host) ? 'http' : 'https');
  if (esquemaFinal === 'http' && !ehRedeLocal(host)) return null;

  let porta = '';
  if (partes[2]) {
    const numero = Number(partes[2]);
    if (!Number.isInteger(numero) || numero < 1 || numero > 65535) return INVALIDO;
    porta = String(numero) === PORTA_PADRAO[esquemaFinal] ? '' : `:${numero}`;
  }

  const raiz = caminho.replace(/\/{2,}/g, '/').replace(ROTA_DO_SISTEMA, '').replace(/\/+$/, '');
  if (esquemaFinal === 'http' && !ehRedeLocal(host)) {
    return {
      ok: false,
      mensagem:
        'Esse endereço é da internet, e por HTTP a senha viajaria legível. Use https:// ' +
        '(o endereço com cadeado), ou o IP da rede da loja, tipo 192.168.0.10.',
    };
  }
  return { ok: true, endereco: `${esquemaFinal}://${host}${porta}${raiz}` };
}

export function normalizarEndereco(bruto: string | null | undefined): string | null {
  const c = conferirEndereco(bruto);
  return c.ok ? c.endereco : null;
}

// ------------------------------------------------------------------ junções com a base

/** A API: `https://loja.x.com.br/demo` -> `https://loja.x.com.br/demo/api/v1`. */
export function urlDaApi(base: string): string {
  return `${base}/api/v1`;
}

/**
 * O canal de tempo real: `ws://` para `http://`, `wss://` para `https://`, com a porta e o
 * caminho da base. O token vai no primeiro quadro, nunca na URL.
 */
export function urlDoTempoReal(base: string): string {
  return `${urlDaApi(base.replace(/^http/i, 'ws'))}/tempo-real`;
}

/** O teste de "há mesmo um sistema da loja aqui?", antes de guardar o endereço. */
export function urlDeSaude(base: string): string {
  return `${base}/health`;
}

/**
 * A frase do teste de endereço quando o servidor respondeu, mas com erro.
 *
 * 502, 503 e 504 são o proxy dizendo que o sistema atrás dele está desligado ou começando —
 * a demonstração depois da renovação da madrugada, a loja no meio de uma atualização —, e
 * não endereço errado: "erro 503" faria a pessoa redigitar um endereço que está certo. Se o
 * servidor explicou (`message` no JSON, como o `DEMONSTRACAO_FORA_DO_AR` do proxy), vale a
 * explicação dele.
 */
export function mensagemDoTesteRecusado(status: number, corpo?: unknown): string {
  const explicacao =
    corpo && typeof corpo === 'object' ? (corpo as { message?: unknown }).message : undefined;
  if (typeof explicacao === 'string' && explicacao.trim()) return explicacao.trim();
  if (status === 502 || status === 503 || status === 504) {
    return 'O servidor está desligado ou começando. Tente de novo em um minuto.';
  }
  return `O servidor respondeu com erro ${status}.`;
}

/** A política de privacidade, servida pelo próprio servidor da loja (ou da demonstração). */
export function urlDaPrivacidade(base: string): string {
  return `${base}/privacidade`;
}
