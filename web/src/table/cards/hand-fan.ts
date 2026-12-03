/** The 1920px table keeps a 330px portrait safety zone on either side. */
export const HAND_AREA = { left: 330, width: 1260, cardWidth: 156, cardHeight: 235 } as const;
export function handFan(count: number) {
  const step = Math.min(94, (HAND_AREA.width - HAND_AREA.cardWidth) / Math.max(1, count - 1));
  const width = count > 0 ? HAND_AREA.cardWidth + (count - 1) * step : 0;
  return { step, width, left: HAND_AREA.left + (HAND_AREA.width - width) / 2 };
}
