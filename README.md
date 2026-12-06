# Silq Doom vertical slice

This project is a **working, tested vertical slice** toward a Doom benchmark for a Silq-to-OpenQASM compiler. It is not a full Doom port. The current kernel implements deterministic player movement, one-sided-wall collision and rendering, original patch-composed wall textures, perspective-correct floor/ceiling flat sampling, sector-height projection, RGB frames with optional original color or single-channel grayscale, optional COLORMAP-based shading, a shot counter, and optional audio-event output.

The implementation uses ideas and scope references from [Doom](https://github.com/id-Software/DOOM), [doomgeneric](https://github.com/ozkl/doomgeneric), and [Quandoom](https://github.com/lumorti/quandoom). It uses the current [Silq language](https://github.com/silq-lang/silq) rather than wrapping Doom's global C state.

## Layout

- `src/doom.slq` — pure game transition, collision, ray casting, and rendering.
- `src/replay.slq` — repeated-call driver and measured-output replay digests.
- `tools/embed_wad.py` — deterministic WAD-to-Silq compiler; Python standard library only.
- `generated/` — generated typed assets, manifest, and optional raw-WAD module. These files are intentionally not distributed.
- `tests/` — synthetic-WAD unit tests and Silq interpreter regression tests.

No Doom WAD or extracted commercial asset data is included. Supply your own `doom1.wad`; the original shareware WAD is sufficient for E1M1.

## Pure transition API

```silq
DoomState := int[32]×int[32]×uint[10]×int[32]×uint[32]×uint[32];

def gameStep[width:!ℕ,height:!ℕ,audioEnabled:!𝔹,shading:!𝔹,colorEnabled:!𝔹](
    state:DoomState,
    const input:uint[16]
):DoomState×uint[8][]×uint[8][]×𝔹
```

`gameStep` consumes the previous state and returns:

```text
(nextState, frame, audioEvents, collision)
```

The state fields are:

| Field | Type | Meaning |
|---|---|---|
| `x`, `y` | `int[32]` | Player position in Doom map units |
| `angle` | `uint[10]` | Angle; 1024 units per revolution, with modular turns |
| `health` | `int[32]` | Currently initialized to 100; damage is not implemented |
| `tic` | `uint[32]` | Number of completed transition calls |
| `shots` | `uint[32]` | Number of tics on which fire was active |

The frame is a row-major `uint[8][]` whose length and interpretation are selected at compile time. With `colorEnabled=true`, it contains `3*width*height` bytes: three consecutive R/G/B bytes per pixel from the original PLAYPAL. With `colorEnabled=false`, it contains only `width*height` Rec. 601 integer-luminance bytes—**8 output bits per pixel rather than 24**, with no redundant color channels. Palette lookup and grayscale selection happen inside Silq. The generated `assetPalette0` global contains 768 RGB bytes, while `assetGrayscale0` contains 256 luminance bytes. A host can serialize the former as an RGB image and the latter directly as a grayscale image; it never chooses or recolors a palette. Palette selection does not change the quantum game state or texture sampling.

For a horizontal plane, the renderer derives perpendicular distance from its eye-relative height, the screen-row displacement, and the projection-plane distance. It converts that to distance along the column's ray using the same angular correction as wall projection, computes world X/Y from the fixed-point ray direction, and wraps both coordinates through the original 64×64 flat. Plane shading uses the plane's own distance rather than the wall's distance. Flat storage is lossless: the generator packs each group of eight adjacent palette bytes into one little-endian `uint[64]`, and Silq selects the requested byte bit by bit. This reduces quantum-indexed table entries without discarding source pixels. This all occurs inside the pure Silq renderer; no host-side texture or plane reconstruction is involved.

`audioEvents` contains four `uint[8]` slots. Slot 0 can contain event `1` (pistol), slot 1 event `2` (wall bump), and slot 2 event `3` (use); zero means no event. Slot 3 is reserved. Audio is an event interface, not waveform synthesis. `collision` reports whether the requested movement segment intersected a supported wall.

### Compile-time fidelity controls

- `width`, `height`: frame dimensions; both must be positive.
- `audioEnabled`: emits audio event IDs without changing gameplay or frames.
- `shading`: enables approximate distance/light selection through the original COLORMAP data.
- `colorEnabled`: emits original PLAYPAL R/G/B triples when true, or only one Silq-generated Rec. 601 luminance byte per pixel when false.

### Input bits

| Value | Action |
|---:|---|
| 1 | Forward |
| 2 | Back |
| 4 | Strafe left |
| 8 | Strafe right |
| 16 | Turn left |
| 32 | Turn right |
| 64 | Fire |
| 128 | Use |
| 256 | Run modifier |

Bits can be combined. Normal movement is 4 map units per tic and running is 8. Normal turning is 8 angle units and run-turning is 16. Fire currently activates on every tic while held; there is no previous-button register or weapon cooldown.

The host owns timing, keyboard collection, file I/O, presentation, and sound playback. The intended host cadence is one explicit transition per 35-Hz game tic, but the kernel itself has no clock. The previous state can remain quantum between calls. Table lookups such as `assetSin[angle]` deliberately use Silq's quantum indexing with promotable element types. Generated arrays are global classical constants, so lookups do not reconstruct the tables.

## Build and run

Install a current Silq compiler/interpreter and either place it on `PATH` or set `SILQ` to its executable. This source was validated against Silq commit `1f02d21ccdc8ffade5bc464b4606b1ebfec65208`.

From the project root, run the self-contained suite:

```sh
make verify
```

This requires Silq but not `doom1.wad`. It uses the synthetic WAD and writes viewable PNGs under `test-output/`. To generate and run the real E1M1 assets instead:

```sh
make verify-real WAD=/path/to/doom1.wad
```

To render the four-wall test room with Doom's actual STARTAN3 wall texture, FLOOR1_1/CEIL3_5 flats, and PLAYPAL, plus a reference image of the original source wall texture:

```sh
make preview-real WAD=/path/to/doom1.wad
```

This opt-in preview uses the supplied WAD and writes to `test-output/`. It is separate from `verify-real` so normal validation does not incur that rendering cost.

Equivalently, run the build and replay steps directly:

```sh
python3 tools/embed_wad.py /path/to/doom1.wad \
  --output generated/doom1_assets.slq
silq src/doom.slq
silq src/replay.slq
silq --run src/replay.slq
```

The default `main` runs two tics at 2×2 with audio events and color enabled and shading disabled. The reusable driver accepts an arbitrary classical input script:

```sh
silq --run='runReplay[4,4,true,true,true]([1,1,64,32,0]:!uint[16][])' src/replay.slq
```

For each tic, `runReplay` calls `gameStep`, carries the unmeasured next state into the following call, measures that tic's frame/audio/collision outputs, and records stable frame and audio digests. It returns the measured final state, frame hashes, audio hashes, and collision trace. The digest is for regression comparisons, not cryptography.

### Make targets

- `make generate` — generate typed E1M1 assets and a JSON provenance manifest.
- `make generate-raw` — additionally embed every original WAD byte.
- `make check` — generate assets and type-check the kernel and replay driver.
- `make check-raw` — also type-check the complete raw-WAD module.
- `make smoke` — run the small default replay.
- `make test` — run Python and available Silq regression tests; does not require `doom1.wad`.
- `make verify` — require Silq and run the self-contained synthetic suite, including PNG previews.
- `make verify-real` — additionally generate, type-check, and smoke-run the user's real WAD.
- `make preview-real` — render the test room with real STARTAN3/FLOOR1_1/CEIL3_5/PLAYPAL assets and write the original source wall texture for comparison.
- `make clean` — remove generated source, Python caches, and test previews.

`MAP`, `WAD`, `PYTHON`, `SILQ`, `RAW_CHUNK_SIZE`, and `PREVIEW_PALETTE` are configurable Make variables. `PREVIEW_PALETTE` accepts `color`, `grayscale`, or `both` (the default). Each selected mode is rendered separately inside Silq.

## WAD embedding modes

### Typed assets used by the kernel

The default generator parses E1M1's original THINGS, LINEDEFS, SIDEDEFS, VERTEXES, and SECTORS records. It also reads PNAMES and TEXTURE1/2, decodes vanilla patch posts, composes every wall texture used by the supported one-sided linedefs into palette-index images, and reads every 64×64 floor/ceiling flat referenced by the map's sectors. It emits the player-one start, wall geometry and sidedef offsets, texture pixels, losslessly eight-byte-packed flat pixels with metadata, sector attributes, the original 768-byte PLAYPAL palette-zero table, a 256-byte luminance table, COLORMAP, and fixed-point sine/cosine tables. It validates WAD bounds, record sizes, map/texture references, patch-post bounds, 4,096-byte flat sizes, palette completeness, and the player start. Typed arrays are emitted as global classical constants for direct quantum indexing. The adjacent JSON manifest records the source name, SHA-256, byte size, map name, texture and flat names, record counts, palette modes, and mode-dependent frame formats.

### Optional exact raw-WAD embedding

```sh
make generate-raw WAD=/path/to/doom1.wad RAW_CHUNK_SIZE=4096
```

This emits `generated/doom1_raw.slq` with `rawWadSize()`, `rawWadChunkCount()`, numbered chunk functions, `rawWadChunk(index)`, and `rawWadByte(index)`. Concatenating all chunks reconstructs the original file exactly. Chunk size must be a power of two from 16 through 4096. A full WAD produces a large Silq module; chunking avoids one multi-million-element literal.

Raw mode is an embedding/provenance option, not a Silq WAD parser. The current kernel consumes the typed asset module, not `rawWadByte`.

## Tests

```sh
make test SILQ=/path/to/silq
```

The tests generate an 18,134-byte synthetic IWAD in a temporary directory, including a deliberately artificial 4×4 TESTWALL patch, two distinct 64×64 flats, and saturated synthetic PLAYPAL—not Doom artwork. They cover malformed-WAD rejection, deterministic generation, map-record extraction, exact patch-pixel and flat composition, lossless flat packing, color/luminance conversion, exact raw-WAD reconstruction, manifest creation, deterministic replay, movement and shot counting, audio-invariant gameplay/frames, shading toggles, source-byte texture/flat sampling and wrapping, known-coordinate plane mapping, exact RGB/luminance frame contents, single-channel grayscale sizing, and collision at a synthetic wall.

The preview test renders two 32×20 viewpoints in each selected palette mode, enlarged to 384×240 RGB or single-channel grayscale PNGs with nearest-neighbor scaling. By default it writes both palettes:

- `test-output/synthetic-room-color.png`
- `test-output/synthetic-room-grayscale.png`
- `test-output/synthetic-room-turned-color.png`
- `test-output/synthetic-room-turned-grayscale.png`

It also writes 192×192 reference images showing the actual 4×4 fixture texture before rendering:

- `test-output/synthetic-texture-source-color.png`
- `test-output/synthetic-texture-source-grayscale.png`

It also writes 512×256 contact sheets with the floor flat on the left and ceiling flat on the right:

- `test-output/synthetic-flats-source-color.png`
- `test-output/synthetic-flats-source-grayscale.png`

`make preview-real WAD=/path/to/doom1.wad` additionally writes `original-startan3-texture.png` and `original-startan3-room-color.png`. These use real Doom wall, floor, ceiling, and palette data, unlike the self-contained synthetic previews.

Use `make verify PREVIEW_PALETTE=color` or `make verify PREVIEW_PALETTE=grayscale` to emit only one mode. Set `SILQ_DOOM_TEST_OUTPUT` to choose another output directory. Selecting both modes performs four separate Silq renders so that each PNG serializes the actual output of its own mode; the host does not derive grayscale from the color frame. Shaded previews are not part of the default suite because COLORMAP evaluation is substantially slower.

To enable the additional real-WAD validation:

```sh
DOOM1_WAD=/path/to/doom1.wad make test SILQ=/path/to/silq
```

Python-only tests still run if Silq is absent, while interpreter tests are skipped. `make verify` requires Silq. `make check`, `make smoke`, `make verify-real`, and `make preview-real` also require a real WAD supplied through `WAD`.

## OpenQASM compiler integration boundary

Compile the generated `generated/doom1_assets.slq` together with `src/doom.slq`; add `src/replay.slq` for repeated calls and measured traces. No compiler-specific OpenQASM command is assumed here. The benchmark entry points are `gameStep` for embedding in another driver and `runReplay`/`main` for standalone execution.

A backend targeting this slice must handle fixed-width integer types, product types, lifted functions, loops, arrays whose promotable elements permit quantum indices, and measurement of output frames/events. Both palette selection and grayscale selection feed the `uint[8]` frame inside the generated circuit: color emits 24 bits per pixel and grayscale emits only 8. Only PNG serialization and actual sound playback remain outside it.

The Silq interpreter is a correctness reference, not a real-time Doom runtime. Cost grows with wall count, pixel count, and tic count; fixed-width arithmetic, 64-bit intersection math, and division are particularly expensive. Start with 1×1 or 2×2 frames and short scripts. Larger interpreter configurations can take minutes.

## Current fidelity and next milestones

The slice includes features relevant to the goal of exceeding Quandoom's fidelity: original PLAYPAL RGB output or single-channel luminance selected inside Silq, nearest-wall occlusion instead of x-ray wall rendering, original wall-texture sampling with sidedef offsets and Doom's one-sided vertical pegging rule, perspective-correct original floor/ceiling flat sampling, sector-height projection with fisheye correction, optional COLORMAP shading, and an audio-event interface. This is **not yet a demonstration of higher full-game fidelity**.

Current limitations are explicit:

- Only one-sided linedefs participate in rendering and collision. Two-sided lines are counted in the manifest but deferred.
- No sprite, enemy, projectile, item, door, sector-action, menu, automap, or level-transition logic.
- Only one-sided middle wall textures and the hit wall sector's floor/ceiling flats are sampled. Animated/switch texture state is absent, and F_SKY1 is currently drawn as an ordinary flat rather than Doom's sky texture.
- Wall and plane projection use the hit wall sector's floor and ceiling with a fixed 41-unit eye height; full sector traversal, visplane clipping, view-height movement, and Doom's exact fixed-point rasterization remain deferred.
- COLORMAP selection uses coarse distance thresholds and sector light, not Doom's complete lighting pipeline.
- Collision is segment intersection without the full player-radius, sliding, and two-sided-line behavior.
- Audio consists only of event IDs; there is no sound or music synthesis.
- Fire repeats while held, and there is no weapon state machine.

Recommended milestones are two-sided linedefs and sector traversal, player-radius collision and sliding, Thing/sprite rendering, animated/switch textures, weapon and interaction state, then the remaining game simulation. Each stage should preserve the explicit pure transition boundary and add deterministic replay comparisons.
