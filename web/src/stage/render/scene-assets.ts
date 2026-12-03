/** Synchronous scene allocation, before R3F starts its independent commit. */
import type { CharacterRig } from "../characters/placeholder";
import { createFurniture } from "../environment/furniture";
import { createDecorations } from "../environment/decorations";

/** A partial constructor failure releases both attached and unattached parts. */
export function createSceneAssets(rigs: readonly CharacterRig[]) {
  const furniture = createFurniture();
  try {
    const decorations = createDecorations(rigs);
    let disposed = false;
    return { furniture: furniture.root, decorations,
      dispose() {
        if (disposed) return;
        disposed = true; decorations.dispose();
        furniture.root.removeFromParent(); furniture.dispose();
      },
    };
  } catch (error: unknown) { furniture.dispose(); throw error; }
}
export type SceneAssets = ReturnType<typeof createSceneAssets>;
