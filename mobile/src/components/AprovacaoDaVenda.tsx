/**
 * Aprovação de gerente/dono na tela da vendedora: desconto acima do teto ou fiado acima
 * do limite. Sem trocar o login dela e sem perder o carrinho — e-mail e senha de quem
 * aprova vão só nesta venda, nunca ficam guardados no aparelho.
 */

import { useEffect, useState } from 'react';
import { KeyboardAvoidingView, Modal, Platform, Pressable, StyleSheet, Text, View } from 'react-native';

import { Botao, Campo } from '@/components/ui';
import { cores, espaco, fonte, raio } from '@/lib/tema';

export interface Aprovacao {
  email: string;
  senha: string;
  motivo: string;
}

export function ModalAprovacao({
  visivel,
  porQue,
  aoAprovar,
  aoCancelar,
}: {
  visivel: boolean;
  porQue: string;
  aoAprovar: (a: Aprovacao) => void;
  aoCancelar: () => void;
}) {
  const [email, setEmail] = useState('');
  const [senha, setSenha] = useState('');
  const [motivo, setMotivo] = useState('');
  const [erro, setErro] = useState<string | null>(null);

  useEffect(() => {
    if (visivel) {
      setEmail('');
      setSenha('');
      setMotivo('');
      setErro(null);
    }
  }, [visivel]);

  function aprovar() {
    if (!email.trim().includes('@')) return setErro('E-mail de quem aprova (gerente ou dono).');
    if (!senha) return setErro('Senha de quem aprova.');
    if (motivo.trim().length < 3) return setErro('Escreva o motivo — ele fica no relatório.');
    aoAprovar({ email: email.trim().toLowerCase(), senha, motivo: motivo.trim() });
  }

  return (
    <Modal visible={visivel} transparent animationType="fade" onRequestClose={aoCancelar}>
      <KeyboardAvoidingView style={s.fundo} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <Pressable style={StyleSheet.absoluteFill} onPress={aoCancelar} accessibilityLabel="Fechar" />
        <View style={s.caixa} accessibilityViewIsModal>
          <Text style={s.titulo}>Precisa de aprovação</Text>
          <Text style={s.ajuda}>{porQue} Quem aprova digita aqui; o seu login e o carrinho ficam como estão.</Text>
          <Campo rotulo="E-mail do gerente ou dono" value={email} onChangeText={setEmail}
            autoCapitalize="none" autoCorrect={false} keyboardType="email-address" autoFocus />
          <Campo rotulo="Senha" value={senha} onChangeText={setSenha} secureTextEntry />
          <Campo rotulo="Motivo" value={motivo} onChangeText={setMotivo}
            placeholder="Cliente antiga, peça com defeito leve…" erro={erro ?? undefined} />
          <View style={s.botoes}>
            <Botao titulo="Voltar" variante="secundario" estilo={s.metade} onPress={aoCancelar} />
            <Botao titulo="Aprovar e vender" estilo={s.metade} onPress={aprovar} />
          </View>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

const s = StyleSheet.create({
  fundo: { flex: 1, backgroundColor: 'rgba(0,0,0,0.45)', justifyContent: 'center', padding: espaco.lg },
  caixa: { backgroundColor: cores.superficie, borderRadius: raio.lg, padding: espaco.xl },
  titulo: { fontSize: fonte.grande, fontWeight: '800', color: cores.texto },
  ajuda: { fontSize: fonte.pequena, color: cores.textoSuave, marginTop: espaco.xs, marginBottom: espaco.md, lineHeight: 19 },
  botoes: { flexDirection: 'row', gap: espaco.sm, marginTop: espaco.md },
  metade: { flex: 1 },
});
