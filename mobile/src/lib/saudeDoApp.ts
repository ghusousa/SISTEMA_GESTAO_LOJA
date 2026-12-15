/**
 * Dois estados que a tela precisa dizer na cara, sem cada tela inventar o seu:
 * o cofre do aparelho falhou (sessão/carrinho podem não sobreviver a fechar o app) e
 * o servidor da loja não respondeu mesmo com Wi-Fi (rede de pé não é loja de pé).
 */

import { create } from 'zustand';

interface Saude {
  avisoDoCofre: string | null;
  servidorMudo: boolean;
  falhouOCofre: (mensagem: string) => void;
  servidorRespondeu: () => void;
  servidorNaoRespondeu: () => void;
}

export const useSaudeDoApp = create<Saude>((set) => ({
  avisoDoCofre: null,
  servidorMudo: false,
  falhouOCofre: (mensagem) => set({ avisoDoCofre: mensagem }),
  servidorRespondeu: () => set((e) => (e.servidorMudo ? { servidorMudo: false } : e)),
  servidorNaoRespondeu: () => set((e) => (e.servidorMudo ? e : { servidorMudo: true })),
}));
