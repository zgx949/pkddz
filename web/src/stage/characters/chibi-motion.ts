/** Seven poses sampled only from explicit animation state and presentation time. */
import type { Group, MeshBasicMaterial } from "three";
import type { CharacterState } from "../../timeline/state";

/** Reset every transform before sampling, so reverse seeks cannot retain a pose. */
export function applyChibiMotion(
  body: Group, glow: MeshBasicMaterial, state: CharacterState, timeMs: number,
): void {
  const progress = Math.min(1, Math.max(0, state.progress));
  const pulse = Math.sin(progress * Math.PI);
  const breath = Math.sin(timeMs * 0.0025);
  body.position.set(0, 0.045 + breath * 0.018 + state.mouthOpen * 0.025, 0);
  body.rotation.set(0, 0, Math.sin(timeMs * 0.0015) * 0.012);
  body.scale.set(1, 1 + breath * 0.008, 1);
  glow.opacity = 0.12 + state.mouthOpen * 0.24;
  if (state.anim === "think") body.rotation.z += 0.14 * pulse;
  if (state.anim === "play_card") {
    body.rotation.x = -0.16 * pulse; body.position.z += 0.18 * pulse;
    body.rotation.z -= 0.065 * pulse;
  }
  if (state.anim === "smug") {
    body.position.y += Math.abs(Math.sin(progress * Math.PI * 2)) * 0.12;
    body.rotation.z -= 0.08 * pulse;
  }
  if (state.anim === "shocked") {
    body.rotation.x = 0.22 * pulse;
    body.position.x += Math.sin(progress * Math.PI * 10) * pulse * 0.045;
  }
  if (state.anim === "win") {
    body.position.y += Math.abs(Math.sin(progress * Math.PI * 3)) * 0.22;
    body.rotation.z += Math.sin(progress * Math.PI * 4) * 0.1;
  }
  if (state.anim === "lose") {
    body.rotation.x = -0.12 * pulse; body.scale.y -= 0.14 * pulse;
    body.rotation.z += 0.055 * pulse;
  }
}
