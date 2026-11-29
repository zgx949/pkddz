# T-32 procedural stage credits

The three seated placeholder characters, studio, table and effects are original
programmatic geometry created for this project. No external character, VRoid
sample, VRM file, texture, animation, font or other character asset is included or
downloaded. These placeholders do **not** constitute acceptance of real VRM
assets, native 1080p/30fps, OBS recording, AC-12 or M5.

The explicit VRM loader is available for a future approved, same-origin catalog;
the shipped catalog is empty. Its seven motion clips must already be retargeted
to that model's normalized humanoid. Offline tests use synthetic skeletons only.

| Library | Exact version | Source | License |
| --- | --- | --- | --- |
| three | 0.170.0 | https://github.com/mrdoob/three/tree/r170 | MIT |
| @react-three/fiber | 8.18.0 | https://github.com/pmndrs/react-three-fiber | MIT |
| @react-three/drei | 9.122.0 | https://github.com/pmndrs/drei | MIT |
| @pixiv/three-vrm | 3.3.3 | https://github.com/pixiv/three-vrm | MIT |
| @types/three (development types) | 0.170.0 | https://github.com/DefinitelyTyped/DefinitelyTyped/tree/master/types/three | MIT |

Package integrity hashes and transitive versions are retained in
`web/package-lock.json`; license texts ship in the corresponding npm packages.
React and ReactDOM remain at the existing 18.3.1 versions. Fiber 8 is paired with
React 18 as documented at https://r3f.docs.pmnd.rs/getting-started/installation.
