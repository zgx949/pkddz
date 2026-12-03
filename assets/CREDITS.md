# 素材与第三方许可

本项目自有代码采用 [MIT](../LICENSE)，版权为 Copyright (c) 2026 PKDDZ Contributors。
MIT 不替代下列第三方快照、依赖或录音的原有许可；公开发布见 [发布清单](../docs/guides/release.md)。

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

## Final chibi artwork (Items 68 / 77)

All five 512×512 RGBA transparent PNGs are original AI-generated artwork made
for this repository, supplied and approved by the owner. DeepSeek and OpenAI
were supplied as the original chibi character images (2026-11-29); Claude,
Gemini and Bot were supplied as the final chibi artwork replacement (2026-11-30).
Each approved source was copied unchanged and its bytes verified against the
owner-supplied original. Personal source directories are omitted from this
public provenance record. No third-party character artwork was scraped or
incorporated; the names describe appearances and do not imply SDK integration.
The three superseded vector placeholders have been removed; their production
history remains in Git history.

| Final asset under `web/src/stage/scene/assets/chibi/` | Bytes | SHA-256 |
| --- | ---: | --- |
| `deepseek.png` | 278503 | `5b8d5fe781c695330196686a47975e79f7c68df80bf3a7c6d86521395f48d2b6` |
| `openai.png` | 255265 | `e33f6ae360e641798e42d92f48339936933e1e960734a3b5e16c999656e5760f` |
| `claude.png` | 182577 | `2e70e62bcc9783969b31af8b40143bce05e770c32ced253b312f7f23ffccfff4` |
| `gemini.png` | 249378 | `961fb9c98986cd5aa4b944fa6a52cae513eff8fae2dc78aab052cdbea25df401` |
| `bot.png` | 201021 | `b65b5c6420cd9d0f7b528c627e263ead59286906aef78f20dc876e262d49b776` |

## Background music

两首爱给网 BGM MP3：**本机保留，公开发布前待补授权或改用 CC0/本机可选音乐**。
不将未知许可录音自动宣告为 MIT，授权决策前保留原文件与以下 SHA-256。

| 原文件（`web/src/stage/audio/assets/`） | SHA-256 |
| --- | --- |
| `bgm-game.mp3` | `acba671cb36af085fe62b6341f109a1abab50f61a58b7973105bf027db94e159` |
| `bgm-lobby.mp3` | `2b9ad93993fcb66a4c829df440bfb5b0c413b3410107f20dcf3fe8a7703f32c4` |

`web/src/stage/audio/assets/bgm-lobby.mp3` and `bgm-game.mp3` are retained
unchanged for local operation. The existing [music credit](../web/src/stage/audio/assets/BGM-CREDIT.md)
identifies 爱给网 as the source. Before public redistribution, obtain evidence
of redistribution permission from 爱给网 or replace these tracks with CC0 audio
or optional local audio selected by the user. The project's own code license
does not grant rights to redistribute these recordings.

## Oracle vendor snapshot

`tests/oracle/vendor/` follows its upstream Apache-2.0 license, independently of
the license for this project's own code. Keep the upstream [LICENSE](../tests/oracle/vendor/LICENSE),
provenance manifest, and notices with the snapshot.
