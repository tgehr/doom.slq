# Silq Doom vertical slice

This project is a **working, tested vertical slice** toward a Doom benchmark for a Silq-to-OpenQASM compiler. It is not a full Doom port. The current kernel implements deterministic player movement, one-sided-wall collision and rendering, original patch-composed wall textures, sector-height projection, packed RGB frames with optional original color or grayscale, optional COLORMAP-based shading, a shot counter, and optional audio-event output.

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
):DoomState×uint[24][]×uint[8][]×𝔹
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

The frame has `width*height` row-major `uint[24]` entries, each packed as `0xRRGGBB`. Silq performs the palette lookup before returning the frame: `colorEnabled=true` selects the original PLAYPAL colors, while `colorEnabled=false` selects a deterministic Rec. 601 integer-luminance palette. Every grayscale pixel therefore has identical red, green, and blue channels **before it leaves Silq**. The generated `assetPalette0` and `assetGrayscale0` globals each contain 256 packed `uint[24]` values. The host only unpacks channels for display or serialization; it never chooses or recolors a palette. Palette selection does not change the quantum game state or texture sampling.

`audioEvents` contains four `uint[8]` slots. Slot 0 can contain event `1` (pistol), slot 1 event `2` (wall bump), and slot 2 event `3` (use); zero means no event. Slot 3 is reserved. Audio is an event interface, not waveform synthesis. `collision` reports whether the requested movement segment intersected a supported wall.

### Compile-time fidelity controls

- `width`, `height`: frame dimensions; both must be positive.
- `audioEnabled`: emits audio event IDs without changing gameplay or frames.
- `shading`: enables approximate distance/light selection through the original COLORMAP data.
- `colorEnabled`: produces original PLAYPAL color when true, or Silq-generated equal-channel Rec. 601 grayscale when false.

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

Equivalently, run the steps directly:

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
- `make clean` — remove generated source, Python caches, and test previews.

`MAP`, `WAD`, `PYTHON`, `SILQ`, `RAW_CHUNK_SIZE`, and `PREVIEW_PALETTE` are configurable Make variables. `PREVIEW_PALETTE` accepts `color`, `grayscale`, or `both` (the default). Each selected mode is rendered separately inside Silq.

## WAD embedding modes

### Typed assets used by the kernel

The default generator parses E1M1's original THINGS, LINEDEFS, SIDEDEFS, VERTEXES, and SECTORS records. It also reads PNAMES and TEXTURE1/2, decodes vanilla patch posts, and composes every wall texture used by the supported one-sided linedefs into flat palette-index images. It emits the player-one start, wall geometry and sidedef offsets, texture pixels and metadata, flat-derived floor/ceiling base colors, sector attributes, packed original-color and grayscale PLAYPAL palette-zero tables, COLORMAP, and fixed-point sine/cosine tables. It validates WAD bounds, record sizes, map/texture references, patch-post bounds, palette completeness, and the player start. Typed arrays are emitted as global classical constants for direct quantum indexing. The adjacent JSON manifest records the source name, SHA-256, byte size, map name, texture names, record counts, palette modes, and packed pixel format.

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

The tests generate an original 9,910-byte synthetic IWAD in a temporary directory, including a visible 4×4 patch, a saturated original-color PLAYPAL, and TEXTURE1. They cover malformed-WAD rejection, deterministic generation, original map-record extraction, exact patch-pixel composition, color/grayscale conversion and `uint[24]` packing, exact raw-WAD reconstruction, manifest creation, deterministic replay, movement and shot counting, audio-invariant gameplay/frames, shading toggles, exact packed-pixel texture/height projection, Silq-side grayscale channel equality, and collision at a synthetic wall.

The preview test renders two 32×20 viewpoints in each selected palette mode, enlarged to 384×240 RGB PNGs with nearest-neighbor scaling. By default it writes both palettes:

- `test-output/synthetic-room-color.png`
- `test-output/synthetic-room-grayscale.png`
- `test-output/synthetic-room-turned-color.png`
- `test-output/synthetic-room-turned-grayscale.png`

Use `make verify PREVIEW_PALETTE=color` or `make verify PREVIEW_PALETTE=grayscale` to emit only one mode. Set `SILQ_DOOM_TEST_OUTPUT` to choose another output directory. Selecting both modes performs four separate Silq renders so that each PNG serializes the actual output of its own mode; the host does not derive grayscale from the color frame. The complete packed-pixel suite took about 70 seconds on the reference interpreter. Shaded previews are not part of the default suite because COLORMAP evaluation is substantially slower.

To enable the additional real-WAD validation:

```sh
DOOM1_WAD=/path/to/doom1.wad make test SILQ=/path/to/silq
```

Python-only tests still run if Silq is absent, while interpreter tests are skipped. `make verify` requires Silq. `make check`, `make smoke`, and `make verify-real` also require a real WAD supplied through `WAD`.

## OpenQASM compiler integration boundary

Compile the generated `generated/doom1_assets.slq` together with `src/doom.slq`; add `src/replay.slq` for repeated calls and measured traces. No compiler-specific OpenQASM command is assumed here. The benchmark entry points are `gameStep` for embedding in another driver and `runReplay`/`main` for standalone execution.

A backend targeting this slice must handle fixed-width integer types, product types, lifted functions, loops, arrays whose promotable elements permit quantum indices, and measurement of output frames/events. Both palette selection and grayscale conversion feed the packed `uint[24]` frame inside the generated circuit. Only channel unpacking/file serialization and actual sound playback remain outside it.

The Silq interpreter is a correctness reference, not a real-time Doom runtime. Cost grows with wall count, pixel count, and tic count; fixed-width arithmetic, 64-bit intersection math, and division are particularly expensive. Start with 1×1 or 2×2 frames and short scripts. Larger interpreter configurations can take minutes.

## Current fidelity and next milestones

The slice includes features relevant to the goal of exceeding Quandoom's fidelity: packed RGB output with original PLAYPAL color or equal-channel grayscale selected inside Silq, nearest-wall occlusion instead of x-ray wall rendering, original wall-texture sampling with sidedef offsets and Doom's one-sided vertical pegging rule, sector-height projection with fisheye correction, optional COLORMAP shading, and an audio-event interface. This is **not yet a demonstration of higher full-game fidelity**.

Current limitations are explicit:

- Only one-sided linedefs participate in rendering and collision. Two-sided lines are counted in the manifest but deferred.
- No sprite, enemy, projectile, item, door, sector-action, menu, automap, or level-transition logic.
- Only one-sided middle wall textures are sampled. Floor/ceiling colors remain stable hashes of flat names rather than original flat sampling, and animated/switch texture state is absent.
- Wall projection uses the wall sector's floor and ceiling with a fixed 41-unit eye height; full sector traversal, view-height movement, and Doom's exact fixed-point rasterization remain deferred.
- COLORMAP selection uses coarse distance thresholds and sector light, not Doom's complete lighting pipeline.
- Collision is segment intersection without the full player-radius, sliding, and two-sided-line behavior.
- Audio consists only of event IDs; there is no sound or music synthesis.
- Fire repeats while held, and there is no weapon state machine.

Recommended milestones are original floor/ceiling flat casting, two-sided linedefs and sector traversal, player-radius collision and sliding, Thing/sprite rendering, animated/switch textures, weapon and interaction state, then the remaining game simulation. Each stage should preserve the explicit pure transition boundary and add deterministic replay comparisons.
