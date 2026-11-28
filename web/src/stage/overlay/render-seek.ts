/** Each owned callback carries its own lifetime and predecessor, without a registry. */
type Seek = (time: number) => void;
interface SeekHost { __seek?: Seek }
interface Owner { active: boolean; previous: Seek | undefined }
const ownerKey = Symbol.for("pkddz.stage.render-seek-owner.v1");
type OwnedSeek = Seek & { [ownerKey]?: Owner };

/** Preserve external overrides; skip every destroyed predecessor on non-stack teardown. */
export function installRenderSeek(host: SeekHost, seek: Seek): () => void {
  const owner: Owner = { active: true, previous: host.__seek };
  Object.defineProperty(seek, ownerKey, { value: owner });
  host.__seek = seek;
  return () => {
    owner.active = false;
    let current = host.__seek as OwnedSeek | undefined;
    while (current?.[ownerKey]?.active === false) {
      current = current[ownerKey]?.previous;
    }
    if (host.__seek === current) return;
    if (current === undefined) delete host.__seek;
    else host.__seek = current;
  };
}
