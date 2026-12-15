/**
 * O app é online-only: sem internet, ele não vende. Melhor dizer isso na cara do
 * usuário do que deixar cada tela falhar com erro genérico.
 */

import NetInfo from '@react-native-community/netinfo';
import { create } from 'zustand';
import { useEffect } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { cores, espaco, fonte } from '@/lib/tema';
import { useSaudeDoApp } from '@/lib/saudeDoApp';

interface ConexaoState {
  online: boolean;
  definir: (online: boolean) => void;
}

export const useConexao = create<ConexaoState>((set) => ({
  online: true,
  definir: (online) => set({ online }),
}));

export function BannerConexao() {
  const online = useConexao((e) => e.online);
  const definir = useConexao((e) => e.definir);
  const insets = useSafeAreaInsets();

  useEffect(() => {
    const cancelar = NetInfo.addEventListener((estado) => {
      // `isInternetReachable` fica null enquanto o teste não terminou: só o `isConnected`
      // definitivamente falso significa offline, senão o banner pisca à toa.
      definir(estado.isConnected !== false && estado.isInternetReachable !== false);
    });
    return cancelar;
  }, [definir]);

  const servidorMudo = useSaudeDoApp((e) => e.servidorMudo);
  const avisoDoCofre = useSaudeDoApp((e) => e.avisoDoCofre);
  const frases = [
    !online
      ? 'Sem conexão — vendas e cadastros ficam bloqueados'
      : servidorMudo
        ? 'O servidor da loja não responde (o Wi-Fi está de pé) — confira o computador da loja'
        : null,
    avisoDoCofre,
  ].filter(Boolean) as string[];
  if (frases.length === 0) return null;

  return (
    <View style={[s.banner, { paddingTop: insets.top + espaco.sm }]}>
      {frases.map((f) => (
        <Text key={f} style={s.texto}>{f}</Text>
      ))}
    </View>
  );
}
const s = StyleSheet.create({
  banner: {
    backgroundColor: cores.perigo,
    paddingHorizontal: espaco.lg,
    paddingBottom: espaco.sm,
  },
  texto: {
    color: cores.aoFundoEscuro,
    fontSize: fonte.pequena,
    fontWeight: '700',
    textAlign: 'center',
  },
});
