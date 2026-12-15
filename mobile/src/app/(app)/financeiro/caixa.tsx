/**
 * Caixa por turno e fechamento em contagem CEGA.
 *
 * A contagem lê `/caixa/contagem`, que não entrega valor esperado: quem conta
 * digita o que achou. O esperado só aparece depois de gravar (ou em dia já
 * fechado). Diferença sem observação: a contagem congela como foi digitada e
 * só a observação entra. Turno: fundo na abertura, sangria/suprimento com motivo.
 */

import { useMutation, useQuery } from '@tanstack/react-query';
import { format } from 'date-fns';
import { ptBR } from 'date-fns/locale';
import { useRef, useState } from 'react';
import { Alert, ScrollView, StyleSheet, Text, View } from 'react-native';

import { detalheDoErro, mensagemDoErro } from '@/api/client';
import { caixa } from '@/api/endpoints';
import type { FormaPagamento } from '@/api/tipos';
import { Botao, Campo, Carregando, Cartao, ErroEstado } from '@/components/ui';
import { formatar, lerDinheiroDigitado, paraCentavos, paraDecimalString } from '@/lib/money';
import { queryClient } from '@/lib/queryClient';
import { cores, espaco, fonte } from '@/lib/tema';
import { primeiraMaiuscula } from '@/lib/texto';
import { gerarUuid } from '@/lib/uuid';

const ROTULOS: Record<FormaPagamento, string> = {
  DINHEIRO: 'Dinheiro na gaveta', PIX: 'PIX recebido', DEBITO: 'Cartão de débito',
  CREDITO: 'Cartão de crédito', VALE: 'Vale de troca', FIADO: 'Fiado',
};

export default function Caixa() {
  const hoje = format(new Date(), 'yyyy-MM-dd');
  const [contado, setContado] = useState<Record<string, string>>({});
  const [observacao, setObservacao] = useState('');
  const [congelada, setCongelada] = useState(false);
  const [refazendo, setRefazendo] = useState(false);
  const [fundo, setFundo] = useState('');
  const [movTipo, setMovTipo] = useState<'SANGRIA' | 'SUPRIMENTO'>('SANGRIA');
  const [movValor, setMovValor] = useState('');
  const [movMotivo, setMovMotivo] = useState('');
  const chaveTurno = useRef(gerarUuid());
  const chaveMovimento = useRef(gerarUuid());

  const contagem = useQuery({
    queryKey: ['caixa-contagem', hoje],
    queryFn: () => caixa.contagem(hoje),
  });
  const fechado = !!contagem.data?.fechado && !refazendo;
  const dia = useQuery({
    queryKey: ['caixa-dia', hoje],
    queryFn: () => caixa.dia(hoje),
    enabled: fechado,
  });

  const recarregar = () => {
    void queryClient.invalidateQueries({ queryKey: ['caixa-contagem'] });
    void queryClient.invalidateQueries({ queryKey: ['caixa-dia'] });
  };

  const abrir = useMutation({
    mutationFn: () => caixa.abrirTurno({
      fundo: paraDecimalString(lerDinheiroDigitado(fundo) ?? 0),
      client_uuid: chaveTurno.current,
    }),
    onSuccess: () => { chaveTurno.current = gerarUuid(); recarregar(); },
    onError: (e) => Alert.alert('Não deu para abrir o turno', mensagemDoErro(e)),
  });
  const mover = useMutation({
    mutationFn: () => caixa.moverTurno(contagem.data!.turno_id!, {
      tipo: movTipo,
      valor: paraDecimalString(lerDinheiroDigitado(movValor) ?? 0),
      motivo: movMotivo.trim(),
      client_uuid: chaveMovimento.current,
    }),
    onSuccess: () => {
      chaveMovimento.current = gerarUuid(); setMovValor(''); setMovMotivo(''); recarregar();
      Alert.alert('Movimento registrado', movTipo === 'SANGRIA' ? 'Sangria no histórico do turno.' : 'Suprimento no histórico do turno.');
    },
    onError: (e) => Alert.alert('Não deu para registrar', mensagemDoErro(e)),
  });
  const fechar = useMutation({
    mutationFn: () => caixa.fechar({
      data: hoje,
      observacao: observacao.trim() || null,
      contagens: (contagem.data?.formas ?? []).map((forma) => ({
        forma,
        valor_contado: paraDecimalString(lerDinheiroDigitado(contado[forma] ?? '') ?? 0),
      })),
    }),
    onSuccess: (f) => {
      setContado({}); setObservacao(''); setCongelada(false); setRefazendo(false); recarregar();
      const d = paraCentavos(f.diferenca);
      Alert.alert('Caixa fechado', d === 0 ? 'A contagem bateu com o sistema.'
        : `Diferença de ${formatar(d)} (revisão ${f.revisao ?? 1}).`);
    },
    onError: (e) => {
      if (detalheDoErro(e)?.diferencas) {
        setCongelada(true);
        Alert.alert('O caixa não bateu', 'A contagem ficou congelada como foi digitada. Escreva a observação para gravar.');
      } else Alert.alert('Não deu para fechar', mensagemDoErro(e));
    },
  });

  if (contagem.isPending) return <Carregando />;
  if (contagem.isError) {
    return <ErroEstado mensagem={mensagemDoErro(contagem.error, 'Não deu para carregar o caixa.')}
      aoTentarNovamente={() => void contagem.refetch()} />;
  }
  const c = contagem.data;
  const cabecalho = (
    <Cartao>
      <Text style={s.data}>{primeiraMaiuscula(format(new Date(`${hoje}T12:00:00`), "EEEE, dd 'de' MMMM", { locale: ptBR }))}</Text>
      <Text style={s.ajuda}>
        {c.estado_abertura === 'TURNO_ABERTO' ? 'Turno aberto.'
          : c.estado_abertura === 'TURNO_FECHADO' ? 'Turno fechado.'
          : 'Sem abertura de turno: nenhum fundo é inventado.'}
      </Text>
    </Cartao>
  );

  if (fechado) {
    if (dia.isPending) return <Carregando />;
    return (
      <ScrollView contentContainerStyle={s.conteudo}>
        {cabecalho}
        {dia.isError ? (
          <ErroEstado mensagem={mensagemDoErro(dia.error, 'Não deu para carregar o fechamento.')}
            aoTentarNovamente={() => void dia.refetch()} />
        ) : (
          <>
            <Cartao>
              <Text style={s.forma}>Já conferido</Text>
              {(dia.data?.linhas ?? []).map((l) => (
                <View key={l.forma} style={s.totais}>
                  <Text style={s.totalRotulo}>{ROTULOS[l.forma]}</Text>
                  <Text style={s.ajuda}>
                    esperado {formatar(paraCentavos(l.esperado))}
                    {l.contado != null ? ` · contado ${formatar(paraCentavos(l.contado))}` : ''}
                  </Text>
                </View>
              ))}
            </Cartao>
            <Botao titulo="Refazer contagem (cega)" variante="secundario"
              onPress={() => { setRefazendo(true); setContado({}); setCongelada(false); }} />
          </>
        )}
      </ScrollView>
    );
  }

  const faltando = c.formas.filter((f) => !(contado[f] ?? '').trim());
  return (
    <ScrollView contentContainerStyle={s.conteudo} keyboardShouldPersistTaps="handled">
      {cabecalho}
      {c.estado_abertura === 'SEM_ABERTURA' && (
        <Cartao>
          <Text style={s.forma}>Abrir o turno</Text>
          <Campo rotulo="Fundo contado (R$)" value={fundo} onChangeText={setFundo}
            keyboardType="decimal-pad" placeholder="0,00" />
          <Botao titulo="Abrir turno" carregando={abrir.isPending} onPress={() => {
            if (lerDinheiroDigitado(fundo) === null) return Alert.alert('Fundo inválido', 'Escreva como 200,00. Zero também se digita.');
            abrir.mutate();
          }} />
        </Cartao>
      )}
      {c.estado_abertura === 'TURNO_ABERTO' && c.turno_id && (
        <Cartao>
          <Text style={s.forma}>Sangria ou suprimento</Text>
          <View style={s.totais}>
            <Botao titulo="Sangria" variante={movTipo === 'SANGRIA' ? 'primario' : 'secundario'}
              onPress={() => setMovTipo('SANGRIA')} />
            <Botao titulo="Suprimento" variante={movTipo === 'SUPRIMENTO' ? 'primario' : 'secundario'}
              onPress={() => setMovTipo('SUPRIMENTO')} />
          </View>
          <Campo rotulo="Valor (R$)" value={movValor} onChangeText={setMovValor}
            keyboardType="decimal-pad" placeholder="0,00" />
          <Campo rotulo="Motivo" value={movMotivo} onChangeText={setMovMotivo}
            placeholder="Ex.: depósito no banco" />
          <Botao titulo="Registrar movimento" carregando={mover.isPending} onPress={() => {
            if ((lerDinheiroDigitado(movValor) ?? 0) <= 0) return Alert.alert('Valor inválido', 'Escreva o valor do movimento.');
            if (movMotivo.trim().length < 3) return Alert.alert('Sem motivo', 'Escreva o motivo do movimento.');
            mover.mutate();
          }} />
        </Cartao>
      )}
      <Cartao>
        <Text style={s.forma}>Contagem cega</Text>
        <Text style={s.ajuda}>O esperado não aparece antes de gravar: conte cada forma e digite o que achou.</Text>
      </Cartao>
      {c.formas.map((forma) => (
        <Cartao key={forma}>
          <Text style={s.forma}>{ROTULOS[forma]}</Text>
          <Campo rotulo="Contado (R$)" value={contado[forma] ?? ''} editable={!congelada}
            onChangeText={(v) => setContado((a) => ({ ...a, [forma]: v }))}
            keyboardType="decimal-pad" placeholder="0,00" />
        </Cartao>
      ))}
      <Cartao>
        <Campo rotulo={congelada ? 'Observação da diferença (obrigatória)' : 'Observação (se houver diferença)'}
          value={observacao} onChangeText={setObservacao} multiline
          placeholder="Troco errado, venda em dinheiro lançada como PIX…" />
      </Cartao>
      <Botao titulo={refazendo ? 'Gravar revisão' : 'Fechar caixa'} grande carregando={fechar.isPending}
        onPress={() => {
          if (faltando.length) return Alert.alert('Falta contar',
            `Conte ${faltando.map((f) => ROTULOS[f]).join(', ')} — zero contado também se digita.`);
          const ruim = c.formas.find((f) => lerDinheiroDigitado(contado[f] ?? '') === null);
          if (ruim) return Alert.alert('Valor contado inválido', `Confira ${ROTULOS[ruim]}: escreva como 1.250,00.`);
          if (congelada && observacao.trim().length < 3) return Alert.alert('Diferença sem observação', 'Escreva o que houve antes de fechar.');
          fechar.mutate();
        }} />
    </ScrollView>
  );
}

const s = StyleSheet.create({
  conteudo: { padding: espaco.lg, paddingBottom: espaco.xxl },
  data: { fontSize: fonte.pequena, color: cores.textoSuave, fontWeight: '700' },
  ajuda: { fontSize: fonte.pequena, color: cores.textoSuave, marginTop: espaco.xs },
  forma: { fontSize: fonte.base, fontWeight: '700', color: cores.texto, marginBottom: espaco.sm },
  totais: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: espaco.xs, gap: espaco.sm },
  totalRotulo: { fontSize: fonte.base, color: cores.textoSuave },
});
