/** O disco do carrinho guardado (`lib/carrinhoGuardado.ts`): SecureStore em pedaços. */

import { Platform } from 'react-native';
import * as SecureStore from 'expo-secure-store';

import { pedacos } from '../lib/carrinhoGuardado';

const armazem = {
  async ler(chave: string): Promise<string | null> {
    if (Platform.OS === 'web') return globalThis.localStorage?.getItem(chave) ?? null;
    return SecureStore.getItemAsync(chave);
  },
  async gravar(chave: string, valor: string): Promise<void> {
    if (Platform.OS === 'web') globalThis.localStorage?.setItem(chave, valor);
    else await SecureStore.setItemAsync(chave, valor);
  },
  async apagar(chave: string): Promise<void> {
    if (Platform.OS === 'web') globalThis.localStorage?.removeItem(chave);
    else await SecureStore.deleteItemAsync(chave);
  },
};

export async function gravarCarrinho(chave: string, texto: string): Promise<void> {
  const partes = pedacos(texto);
  const antes = Number((await armazem.ler(`${chave}.n`)) ?? 0);
  for (let i = 0; i < partes.length; i += 1) await armazem.gravar(`${chave}.${i}`, partes[i]);
  await armazem.gravar(`${chave}.n`, String(partes.length));
  for (let i = partes.length; i < antes; i += 1) await armazem.apagar(`${chave}.${i}`);
}

export async function lerCarrinho(chave: string): Promise<string | null> {
  const n = Number((await armazem.ler(`${chave}.n`)) ?? 0);
  if (!Number.isInteger(n) || n <= 0) return null;
  const partes: string[] = [];
  for (let i = 0; i < n; i += 1) {
    const p = await armazem.ler(`${chave}.${i}`);
    if (p === null) return null; // faltou pedaço: não é o carrinho, é metade dele
    partes.push(p);
  }
  return partes.join('');
}

export async function apagarCarrinho(chave: string): Promise<void> {
  const n = Number((await armazem.ler(`${chave}.n`)) ?? 0);
  await armazem.apagar(`${chave}.n`);
  for (let i = 0; i < n; i += 1) await armazem.apagar(`${chave}.${i}`);
}
