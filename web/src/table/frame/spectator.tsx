/** Local spectator preferences. Physical seat identity never changes. */
import { createContext, useContext, useState, type ReactNode } from "react";
import type { SeatIndex } from "../../shared/types";
export const SEATS = [0, 1, 2] as const;
export function visualSeat(seat: SeatIndex, perspective: SeatIndex): SeatIndex {
  return ((seat - perspective + 3) % 3) as SeatIndex;
}
const SpectatorContext = createContext({ perspectiveSeat: 0 as SeatIndex,
  godMode: true, interactive: false, choose: (_seat: SeatIndex) => {}, toggleGod: () => {} });
export function SpectatorProvider({ children }: { children: ReactNode }) {
  const [perspectiveSeat, choose] = useState<SeatIndex>(0);
  const [godMode, setGodMode] = useState(true);
  return <SpectatorContext.Provider value={{ perspectiveSeat, choose, godMode, interactive: true,
    toggleGod: () => setGodMode((value) => !value) }}>{children}</SpectatorContext.Provider>;
}
export function useSpectator() { return useContext(SpectatorContext); }
export function useSeatView(seat: SeatIndex) {
  const { perspectiveSeat, godMode } = useSpectator();
  return { position: visualSeat(seat, perspectiveSeat),
    hidden: !godMode && seat !== perspectiveSeat };
}
export interface LiftSelection { seat: SeatIndex; text: string; ids?: readonly number[] | null }
export const LiftContext = createContext<LiftSelection | null>(null);
