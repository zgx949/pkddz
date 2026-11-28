import { create } from "zustand";

interface ShellState {
  // A source is only selected when a future director integration supplies one.
  source: { gameId: string; label: string } | null;
}

export const useShellStore = create<ShellState>(() => ({ source: null }));
