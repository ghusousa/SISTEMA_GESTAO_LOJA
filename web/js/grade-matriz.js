/**
 * Matriz tamanho × cor do cadastro: "P, M, G" × "Preto, Branco" são seis peças,
 * não seis cliques e seis cores redigitadas. Puro e testável; a tela só desenha
 * as linhas que daqui saem, e cada linha continua editável (código, preço,
 * mínimo) como qualquer outra da grade.
 */

const lista = (texto) => [
  ...new Set(
    String(texto ?? '')
      .split(/[,;/]/)
      .map((t) => t.trim())
      .filter(Boolean),
  ),
];

/**
 * Combinações novas da matriz. Sem cor digitada, a cor é "Única" (o mesmo padrão
 * da linha avulsa). Combinação que já está na grade não nasce de novo — duplicada
 * só seria recusada pelo servidor depois de a pessoa digitar os códigos todos.
 *
 * @param {string} tamanhosTexto "P, M, G"
 * @param {string} coresTexto "Preto, Branco" (vazio = Única)
 * @param {{tamanho:string, cor:string}[]} existentes linhas já na tela
 * @returns {{tamanho:string, cor:string}[]}
 */
export function combinacoesDaGrade(tamanhosTexto, coresTexto, existentes = []) {
  const tamanhos = lista(tamanhosTexto);
  const cores = lista(coresTexto);
  const jaTem = new Set(
    existentes.map((i) => `${String(i.tamanho).trim().toLowerCase()}|${String(i.cor || 'Única').trim().toLowerCase()}`),
  );
  const novas = [];
  for (const tamanho of tamanhos) {
    for (const cor of cores.length ? cores : ['Única']) {
      const chave = `${tamanho.toLowerCase()}|${cor.toLowerCase()}`;
      if (jaTem.has(chave)) continue;
      jaTem.add(chave);
      novas.push({ tamanho, cor });
    }
  }
  return novas;
}
