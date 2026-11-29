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

## Owner-approved chibi v2 artwork (2026-11-29)

The T-32 text above records the original procedural baseline. This revision adds
five local 512×512 RGBA transparent character images under
`web/src/stage/scene/assets/chibi/`, rendered as 2.5D WebGL standees on a 3D table.

- `deepseek.png` and `openai.png` are original AI-generated transparent artwork
  created for this repository, supplied by the owner and approved unchanged.
- `claude.png`, `gemini.png`, and `bot.png` are original vector-rendered placeholders
  created for this repository. Their editable sources are in `src/*.svg`; these
  three await replacement by final original artwork with the same dimensions and
  registration.
- No third-party character artwork was scraped, downloaded, or incorporated.
  These are visual appearances and do not represent integration with OpenAI,
  Claude, Gemini, or other model SDKs.

Asset hashes, source paths, deterministic rasterization commands, tool and font
conditions, and the remaining three placeholder images are documented in
`docs/reports/visual-mascots.md`.

## Owner-approved final chibi artwork replacement (2026-11-30)

The owner-approved `claude.png`, `gemini.png`, and `bot.png` now replace the
three vector-rendered placeholders with final original AI-generated 512×512 RGBA
transparent character artwork. Together with the unchanged `deepseek.png` and
`openai.png`, all five characters now have final artwork.
The existing `src/*.svg` files remain unchanged as historical placeholder archives.
These visual appearances do not represent integration with any model SDK.
Exact PNG SHA256 values and validation records are appended to
`docs/reports/visual-mascots.md`; the earlier sections retain their historical status.
