# Silq Doom vertical slice

This project is a **working, tested vertical slice** toward a Doom benchmark for a Silq-to-OpenQASM compiler. It is not a full Doom port. The current kernel implements deterministic player movement, one-sided-wall collision, original patch-composed wall textures, two-sided upper/lower and masked-middle portal textures with bounded near-to-far sector traversal, tic-driven Doom wall/portal/flat animation, perspective-correct floor/ceiling flat sampling, static map-Thing spawn sprites with eight-way rotation, mirrored-lump selection, transparency, and scene-depth occlusion, fullbright episode sky textures, sector-height projection, RGB frames with original color or single-channel grayscale, optional COLORMAP-based shading, a shot counter, and optional audio-event output.

The implementation uses ideas and scope references from [Doom](https://github.com/id-Software/DOOM), [doomgeneric](https://github.com/ozkl/doomgeneric), and [Quandoom](https://github.com/lumorti/quandoom). It uses the current [Silq language](https://github.com/silq-lang/silq) rather than wrapping Doom's global C state.

## Layout

- `src/doom.slq` — pure game transition, collision, ray casting, and rendering.
- `src/render.slq` — the ray-walking renderer that is replacing the one in `src/doom.slq` (see [Ray-walking renderer](#ray-walking-renderer)).
- `src/replay.slq` — repeated-call driver and measured-output replay digests.
- `tools/embed_wad.py` — deterministic WAD-to-Silq compiler; Python standard library only.
- `tools/map_mesh.py` — triangulates the map for the renderer; used by `embed_wad.py`.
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

An `F_SKY1` floor or ceiling is a sky marker rather than ordinary world-mapped artwork. The generator selects `SKY1` through `SKY4` from the episode number and composes that original texture from its patch posts. Silq maps the 10-bit ray angle directly into Doom's 1,024 sky columns per revolution, with horizontal wrapping through the texture width. Vertical sampling uses Doom's texture midpoint 100 and fixed-point `320/viewwidth` scale. Sky pixels bypass sector-light and distance shading, remaining fullbright in both solid-wall and portal traversal paths. The 64×64 marker flat is still validated, but its pixels are not sampled. Maps without sky use a generated classical fast path that bypasses sky-table lookups.

Doom's `p_spec.c` picture animations are a pure function of the explicit `tic` field. The generator reads original TEXTURE1-then-TEXTURE2 directory order and flat order between F_START/F_END, preserves every absolute original index, and expands all frames of each animation group referenced by the map. Silq selects `basepic + ((tic/speed + originalIndex) % numpics)` for one-sided walls, portal upper/lower textures, masked middles, floors, and ceilings; all current groups use eight-tic steps. The selected frame's dimensions also drive vertical pegging and masked anchoring. Sky textures themselves are not animated. Generated classical fast paths bypass animation lookup for maps without texture or flat animation.

`renderFrameAtTic` accepts the same camera arguments as `renderFrame` plus a `uint[32]` tic. `renderFrame` remains as a time-zero compatibility wrapper. `gameStep` renders with the previous state's tic before incrementing it, matching Doom's `P_UpdateSpecials`/`leveltime++` ordering, so neither animation nor any other rendering behavior introduces a host clock.

For maps containing two-sided linedefs, the generator emits one directed portal record for each sidedef. A single geometric pass intersects the original camera ray with solid walls and the directed portals, then insertion-sorts the nearest four boundaries. Each pixel resolves those boundaries near to far: a solid wall, front-sector plane, or upper/lower portal texture terminates traversal, while an open portal band continues into the next boundary. Portal planes are clipped at the near traversal distance, and the eye remains 41 units above the first visible sector's floor across the whole column. Upper-unpegged flag `8` and lower-unpegged flag `4` are applied to the corresponding upper/lower portal textures. Maps with no portals retain the simpler solid-wall renderer through a generated classical compile-time branch.

Masked two-sided middle textures occupy the open band. An opaque texel terminates traversal at that portal; a transparent texel leaves the pixel unresolved so a farther wall or plane can supply its color. Opacity is independent of palette index zero, which remains a valid color. Middle textures wrap horizontally but not vertically, matching Doom's one-pass masked-post behavior. By default their top is anchored to the lower of the front and back ceilings; lower-unpegged flag `4` instead anchors their bottom to the higher of the two floors.

Texture storage is lossless. As with flats, the generator packs eight adjacent wall/portal/sky palette bytes into each little-endian `uint[64]`. It separately packs 64 opacity bits into each `uint[64]`, padding only the final word of each texture. Silq selects the requested byte or bit from these tables, preserving every source texel and transparent position while reducing quantum-indexed table entries.

Initial Things use the original spawn sprite and frame associated with each Doom `doomednum`. The generator keeps the medium-skill, single-player initial set: player/deathmatch starts and multiplayer-only Things are excluded. It locates each Thing's sector through the original SEGS/SSECTORS/NODES BSP when present, with geometric sector containment and nearest-boundary fallback for small synthetic maps. Spawn Z is the sector floor, or ceiling minus mobj height for `MF_SPAWNCEILING` Things. Rotation-zero and eight-way spawn frames are composed from their original patch posts between S_START/S_END, including signed left/top offsets. Mixed rotation-zero/rotated frames, duplicate rotations, malformed suffixes, and incomplete eight-way frames are rejected.

Map spawn angles use Doom's exact `ANG45 * (mthing->angle/45)` integer quantization. For rotating frames, Silq computes the viewer-to-Thing vector through the original octant logic and a generated table matching all 2,049 `tantoangle` entries, then applies `(ang-thingAngle+9*(ANG45/2))>>29`. Each Thing has eight generated physical-sprite/flip slots; names such as `POSSA2A8` install rotation two normally and rotation eight mirrored. Projection selects the slot once per Thing and column. Mirrored columns use Doom's `spritewidth-1` starting fraction and negative inverse scale. Non-rotating Things bypass the point-angle calculation.

Sprite pixels use the same lossless eight-byte packing and independent 64-bit opacity words as masked textures. Palette index zero therefore remains a valid opaque sprite color, absent posts and out-of-range coordinates remain transparent, and neither coordinate wraps. For each screen column, Silq projects Things with camera-forward depth, projection scale, and the selected patch's offsets, then insertion-sorts the four nearest screen-space projections. At each pixel, transparent posts continue to farther Things; the nearest opaque Thing texel in front of the resolved wall, portal band, masked texel, floor, or ceiling depth wins. Fullbright spawn frames bypass COLORMAP shading, while ordinary sprites use their sector light and camera-forward depth. This compositing happens before PLAYPAL or luminance selection, so RGB and true single-channel grayscale retain identical scene coverage.

The four-boundary and four-Thing windows are deliberately bounded; this is not Doom's complete BSP/visplane/vissprite algorithm. Crossing a portal does not yet change movement or collision rules, and static Things do not yet participate in gameplay state.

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

The `slq2d` submodule pins a Silq commit as a submodule of its own, and `make silq-interpreter` builds that checkout's interpreter at `slq2d/silq/silq`, which the Makefile then uses. Any other Silq works too: place it on `PATH` or set `SILQ` to its executable. The test suite passes with the pinned commit, `78ebea1645204c6d94f351ad69825145ba934e86`, and with `a62ddc1925565c7c5efc1d37f4562674a43f43b9`. With commit `1f02d21ccdc8ffade5bc464b4606b1ebfec65208` (release build, LDC 1.42.0) the simulator fails an assertion at `qsim.d(871)` on `castRay`, and 20 of the tests fail.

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

The default generator parses E1M1's original THINGS, LINEDEFS, SIDEDEFS, VERTEXES, and SECTORS records. It also reads PNAMES and TEXTURE1/2, decodes vanilla patch posts, composes every wall or upper/lower/masked-middle portal texture used by the supported linedefs into palette-index images with independent opacity, and reads every 64×64 floor/ceiling flat referenced by the map's sectors. When any referenced texture or flat belongs to a Doom animation group, it preserves original directory/WAD indices and includes every frame in that group. If a sector uses F_SKY1, it additionally composes the episode's SKY1/SKY2/SKY3/SKY4 texture and marks the corresponding flat records. For the selected medium-skill, single-player map Things, it resolves original BSP sectors and spawn heights, composes every available rotation-zero or complete eight-way spawn frame between S_START/S_END, and emits Thing position/Z/light/fullbright/spawn-angle tables plus eight physical-sprite/flip slots per Thing plus sprite dimensions, signed offsets, packed pixels, and independent packed opacity. One-sided lines produce solid-wall records; each two-sided line produces two directed portal records with sidedef offsets, line flags, upper/lower/middle texture indices, middle-texture presence, and front/back sector heights. It emits the player-one start, geometry, losslessly packed texture pixels and opacity bits, losslessly eight-byte-packed flat pixels with metadata, original-index animation tables and flattened frame maps, sky selection, sector attributes, the original 768-byte PLAYPAL palette-zero table, a 256-byte luminance table, COLORMAP, fixed-point sine/cosine tables, and the exact 2,049-entry tangent-angle table. It validates WAD bounds, record sizes, map/texture/portal references, patch-post bounds, 4,096-byte flat sizes, palette completeness, opacity values, and the player start. Typed arrays are emitted as global classical constants for direct quantum indexing. The adjacent format-9 JSON manifest records the source name, SHA-256, byte size, map name, texture/flat/sprite names, original-index animation groups and speeds, one-/two-sided linedef and directed-portal counts, masked-portal usage, sky-sector/texture usage, rendered-Thing selection, rotating/mirrored counts and angle mappings, source/packed texture and sprite sizes, independent opacity sizes, sprite traversal rules, palette modes, and mode-dependent frame formats.

### Optional exact raw-WAD embedding

```sh
make generate-raw WAD=/path/to/doom1.wad RAW_CHUNK_SIZE=4096
```

This emits `generated/doom1_raw.slq` with `rawWadSize()`, `rawWadChunkCount()`, numbered chunk functions, `rawWadChunk(index)`, and `rawWadByte(index)`. Concatenating all chunks reconstructs the original file exactly. Chunk size must be a power of two from 16 through 4096. A full WAD produces a large Silq module; chunking avoids one multi-million-element literal.

Raw mode is an embedding/provenance option, not a Silq WAD parser. The current kernel consumes the typed asset module, not `rawWadByte`.

## Ray-walking renderer

`src/render.slq` draws walls, floors, ceilings and sky for any number of sectors in view, with Doom's projection, texture pegging and light diminishing. It does not draw Things or masked middle textures yet, and nothing in `gameStep` calls it yet: the renderer in `src/doom.slq` stays in place, with its tests, until the new one covers everything the old one does.

Doom finds what is visible by walking a BSP tree and keeping per-column clip ranges. A lifted Silq function cannot recurse or follow lists of unknown length cheaply, so this renderer walks a triangle mesh instead. `tools/map_mesh.py` builds a constrained Delaunay triangulation of the linedef end points in which every linedef appears as a chain of edges, labels each triangle with its sector, and drops the triangles outside every sector. Inside a triangle a ray leaves through exactly one edge, and one cross product with the corner opposite the entry edge says which. All corners are map vertices, so these tests are exact in 64-bit integers.

- **One ray per column.** Each mesh edge that lies on a linedef gives one record: projection scale, texture column, and the screen rows where the front and back sectors' floors and ceilings project. A row is then decided by the first record that covers it, which is what clips far surfaces behind near ones.
- **Ties.** An eye on a line, or a ray through a vertex, is treated as if the eye were moved by an infinitesimal (e, e²). Point location and ray walking use the same rule, so every ray crosses a well-defined sequence of edges and no pixel is left undrawn.
- **Loop bounds.** The generator casts sample rays from every triangle and emits twice the largest number of triangles and of sidedefs any of them crossed (`assetRaySteps`, `assetRaySides`; 140 and 48 for E1M1). A ray that needs more stops early and leaves its far rows undrawn. These bounds are estimates, not proofs.
- **Entry points.** `renderScene[width,height,shading](x, y, z, angle, tic, floors, ceilings, lights)` returns one palette index per pixel; positions and heights are 16.16 fixed point, the angle is a 32-bit binary angle, and the three arrays are indexed by sector so that doors and lifts can move. `renderStill` supplies the map's initial heights, and `presentFrame[colorEnabled]` turns palette indices into RGB or grayscale bytes.

Wall texture columns use sidedef offsets and edge lengths rounded to whole map units, as Doom's segs do, so a column can be one texel off along a wall whose length is not a whole number.

## Reference executor (`slq2d` submodule)

The Silq interpreter is the semantic reference, but it is far too slow to run this kernel at useful sizes: one 2×2 frame of E1M1 takes about 12 seconds. The `slq2d` submodule is a second way to run the *same* Silq source: it links Silq's own frontend and emits D from the type-checked, lowered tree. See `slq2d/README.md` for what it supports and its limits.

```sh
git submodule update --init
make slq2d                             # checks out the pinned Silq frontend and fetches its D compiler
slq2d/build/slq2d --run='EXPRESSION' FILE.slq
```

slq2d is called like `silq`: it translates, compiles with the D compiler of the Silq checkout it was built with, runs the result, and prints what `silq --run` prints. `make slq2d SILQ_SRC=/path/to/silq` builds it with another Silq source checkout instead.

`tests/test_slq2d.py` runs 11 kernel entry points on the synthetic room through both the interpreter and the emitted D and requires equal results, up to an 8×6 frame. Separately, one 2×2 frame of the real E1M1 matched the interpreter. A 320×200 frame of E1M1 runs in about 16 ms, but there is no interpreter reference at that size, so that figure says nothing about correctness.

The whole regression suite can also run through slq2d instead of the interpreter:

```sh
make silq-interpreter                  # once: the interpreter of the pinned Silq, for the comparisons
make test EXECUTOR=slq2d
```

The tests' expected frames, states and digests are computed independently of either tool, so this checks slq2d against them directly, `gameStep` and the replay driver included. On the two-CPU machine this was last measured on it takes under three minutes instead of more than eight. The interpreter remains the reference: run without `EXECUTOR` before relying on a change.

## Tests

```sh
make test SILQ=/path/to/silq
```

The tests generate an 18,134-byte synthetic IWAD in a temporary directory, including a deliberately artificial 4×4 TESTWALL patch, two distinct 64×64 flats, and saturated synthetic PLAYPAL—not Doom artwork. A second 18,696-byte artificial fixture contains two sectors, eight one-sided walls, and one two-sided linedef emitted as two directed portals. A third 21,644-byte fixture adds an artificial TESTMID texture with alternating opaque and transparent blocks; a lower-unpegged variant exercises the reverse portal direction and bottom anchoring. A fourth 57,386-byte fixture adds an artificial 256×128 SKY1 patch and an F_SKY1 ceiling; its 57,948-byte portal variant places that sky in the front sector of the two-room map. A separate 40,154-byte animated-room fixture and its 40,356-byte portal variant contain only newly generated SLADRIP/BLODRIP/FIREBLU/WFALL texture frames and NUKAGE/FWATER flats. The latter exercise a group spanning TEXTURE1 into TEXTURE2, F_START/F_END flat ordering, non-base frame references, animated upper/lower/masked-middle textures, and both animated planes. These names select Doom's animation definitions; all associated pixels are artificial. An 18,370-byte sprite-room fixture adds artificial STIMA0/SOULA0 patches with transparent posts and signed offsets, three selected static Things, and deliberately excluded unavailable-rotating, multiplayer-only, easy-only, and player-start records. Its 21,850-byte masked-portal variant places Things in both sector heights and light levels, including an out-of-bounds Thing behind the rear wall to exercise nearest-segment fallback and occlusion. An 18,452-byte variant adds a ceiling-spawned GOR1 Thing. A separate 18,546-byte rotating fixture contains two POSS actors with different spawn angles and five artificial physical patches—POSSA1, POSSA2A8, POSSA3A7, POSSA4A6, and POSSA5—covering all eight rotations and three mirrored aliases. A standalone synthetic BSP checks the SEGS/SSECTORS/NODES sector-selection path. All sprite artwork is newly generated synthetic fixture data, not extracted Doom artwork.

They cover malformed-WAD rejection, deterministic generation, map and bidirectional portal-record extraction, exact patch-pixel/flat composition and opacity, lossless flat/texture/opacity packing, color/luminance conversion, exact raw-WAD reconstruction, manifest creation, deterministic replay, movement and shot counting, audio-invariant gameplay/frames, shading toggles, source-byte texture/flat sampling and wrapping, known-coordinate plane mapping, exact RGB/luminance frame contents, single-channel grayscale sizing, and collision at a synthetic wall. The portal tests independently calculate expected source bytes from the fixture geometry, require the farther wall to be visible between upper/lower portal textures, and render from both sides of the portal. The masked tests additionally require transparent texels to reveal the farther wall, opaque texels to occlude it, out-of-range rows to remain transparent, and both default and lower-unpegged middle-texture anchors to match the independent oracle exactly. Sky tests verify episode selection, exact source bytes, horizontal wrapping, fixed-point vertical scaling, portal-sector sampling, and fullbright output under a separate shaded render. Animation tests independently check absolute-index selection at tics 0, 1, 7, 8, and 16, exact solid/portal source-byte frames in RGB and single-channel grayscale, all animated wall/portal/flat roles, time-zero `renderFrame` compatibility, and `gameStep`'s render-before-tic-increment ordering. Sprite tests independently compose source posts and opacity, verify palette-zero opacity and signed offsets, check medium/single-player selection, BSP sector lookup, floor/ceiling spawn Z and front/back-sector lighting, project and depth-sort Things without reading generated tables, exercise transparent and opaque posts, reject Things at or beyond scene depth, distinguish shaded STIM from fullbright SOUL pixels, compare exact solid and masked-portal frames, and confirm deterministic `gameStep` output without changing gameplay state. Rotating-sprite tests compare exact point angles around every octant and both sides of a 22.5-degree lookup boundary, select all eight rotations, verify spawn-angle quantization, reject malformed/incomplete frames, check mirrored fixed-point X directly, and compare exact front/back/mirrored frames in RGB, grayscale, and shaded grayscale from multiple camera positions.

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

The exact portal regression always renders both output modes and writes enlarged 96×192 images:

- `test-output/synthetic-portal-room-color.png`
- `test-output/synthetic-portal-room-grayscale.png`

These use only the artificial two-room fixture and visibly include its upper/lower portal bands and the farther room through the opening.

The exact masked-middle regression also renders both output modes and writes enlarged 96×192 images:

- `test-output/synthetic-masked-portal-color.png`
- `test-output/synthetic-masked-portal-grayscale.png`

These contain only artificial fixture artwork. Their alternating transparent and opaque blocks make both the farther-wall visibility and the middle-texture occlusion directly inspectable.

The exact sky regression also renders both output modes and writes enlarged 96×192 images:

- `test-output/synthetic-sky-room-color.png`
- `test-output/synthetic-sky-room-grayscale.png`

These contain only the artificial room and SKY1 fixture artwork. A separate portal regression checks the same sky mapping through the bounded sector traversal path.

The animation regressions write enlarged 48×48 room images and a 48×96 portal image, all containing only artificial fixture artwork:

- `test-output/synthetic-animated-room-tic8-color.png`
- `test-output/synthetic-animated-room-tic16-grayscale.png`
- `test-output/synthetic-animated-portal-tic8-grayscale.png`

The static-sprite regressions write enlarged 96×192 images containing only artificial fixture artwork:

- `test-output/synthetic-sprite-room-color.png`
- `test-output/synthetic-sprite-room-grayscale.png`
- `test-output/synthetic-sprite-portal-grayscale.png`
- `test-output/synthetic-rotating-sprite-back-color.png`
- `test-output/synthetic-rotating-sprite-mirrored-grayscale.png`
- `test-output/synthetic-rotating-sprite-front-color.png`

The room images include a fullbright SOULA0 texel behind a transparent nearer STIMA0 post; the portal image places that overlap through the two-room opening. The rotating images select POSSA5, mirrored POSSA4A6, and POSSA1 respectively. These deliberately tiny frames make the independently calculated source-byte comparison exact, not a visual approximation.

`make preview-real WAD=/path/to/doom1.wad` additionally writes `original-startan3-texture.png` and `original-startan3-room-color.png`. These use real Doom wall, floor, ceiling, and palette data, unlike the self-contained synthetic previews.

Use `make verify PREVIEW_PALETTE=color` or `make verify PREVIEW_PALETTE=grayscale` to emit only one mode for the four original-room previews. Set `SILQ_DOOM_TEST_OUTPUT` to choose another output directory. Selecting both modes performs four separate Silq renders so that each PNG serializes the actual output of its own mode; the host does not derive grayscale from the color frame. The portal, masked-middle, and sky regressions separately perform their exact color/grayscale renders in both configurations. Animated solid and portal frames are likewise rendered by Silq at explicit tics, with RGB and grayscale expectations derived independently from source bytes. The sky test additionally performs a shaded grayscale render to prove that sky pixels remain fullbright; its shaded frame is not written as a preview.

To enable the additional real-WAD validation:

```sh
DOOM1_WAD=/path/to/doom1.wad make test SILQ=/path/to/silq
```

Python-only tests still run if Silq is absent, while interpreter tests are skipped. `make verify` requires Silq. `make check`, `make smoke`, `make verify-real`, and `make preview-real` also require a real WAD supplied through `WAD`.

`tests/test_map_mesh.py` checks the triangulation on its own and on three synthetic maps described as sector outlines (`tests/map_fixtures.py`): triangles are counter-clockwise and tile each sector to its exact area, neighbour links are symmetric, point location agrees with an even-odd test against the outlines, including on lines and vertices, and rays cross the same sidedefs in the same order as a search over all lines.

`tests/test_render.py` compares frames from `src/render.slq` with `tests/reference_view.py`, which works from the scene description alone with exact rationals: no mesh, no generated tables, no fixed point. The kernel rounds where the reference does not, so a pixel is compared only if its centre and four points a quarter of a pixel away give the same answer; every such pixel must match exactly, and at least half the pixels of a frame must be of that kind. Through slq2d this runs 29 views up to 128×80, with and without lighting, plus eleven views from eyes placed exactly on a line, on a vertex, or with a ray through a vertex, which must match the reference for an eye nudged by a tiny amount and leave no pixel undrawn. Through the interpreter, which needs seconds per pixel row, it runs two flat-coloured 12×8 views, the only kind the reference is sure about at that size. Either way the two executors must agree exactly on two more 10×6 frames, one lit and one with texture grids.

## OpenQASM compiler integration boundary

Compile the generated `generated/doom1_assets.slq` together with `src/doom.slq`; add `src/replay.slq` for repeated calls and measured traces. No compiler-specific OpenQASM command is assumed here. The benchmark entry points are `gameStep` for embedding in another driver and `runReplay`/`main` for standalone execution.

A backend targeting this slice must handle fixed-width integer types, product types, lifted functions, loops, arrays whose promotable elements permit quantum indices, and measurement of output frames/events. Both palette selection and grayscale selection feed the `uint[8]` frame inside the generated circuit: color emits 24 bits per pixel and grayscale emits only 8. Only PNG serialization and actual sound playback remain outside it.

The Silq interpreter is a correctness reference, not a real-time Doom runtime. Cost grows with wall and directed-portal count, pixel count, and tic count; fixed-width arithmetic, 64-bit intersection math, sorting, and division are particularly expensive. Start with 1×1 or 2×2 frames and short scripts. Larger interpreter configurations can take minutes.

## Current fidelity and next milestones

The slice includes features relevant to the goal of exceeding Quandoom's fidelity: original PLAYPAL RGB output or single-channel luminance selected inside Silq, nearest-wall occlusion instead of x-ray wall rendering, original wall-texture sampling with sidedef offsets and Doom's one-sided vertical pegging rule, two-sided upper/lower and masked-middle portal textures with transparent-band traversal, perspective-correct original floor/ceiling flat sampling, eight-tic original-index wall/portal/flat animation, original static Thing spawn sprites with eight-way rotations, mirrored aliases, transparent posts, and scene-depth occlusion, fullbright episode sky textures, sector-height projection with fisheye correction, optional COLORMAP shading, and an audio-event interface. This is **not yet a demonstration of higher full-game fidelity**.

Current limitations are explicit:

- Portal traversal keeps only the four nearest ordered wall/portal intersections per column. It does not implement Doom's BSP renderer traversal, REJECT visibility, exact visplane rasterization/clipping, or unlimited sector recursion. Original BSP data is currently used only to locate static Thing sectors.
- Sprite traversal keeps only the four nearest projected Things per column. Initial spawn sprites support rotation-zero and complete eight-way frames with mirrored aliases, but sprite-state animation, AI, movement, health, pickups, projectiles, and Thing removal remain absent. Static Things do not yet respond to gameplay.
- No door, sector-action, menu, automap, or level-transition logic.
- Switch texture state, scrolling linedefs, and other animated sector actions are absent; only Doom's cyclic wall/portal texture and flat picture groups are implemented.
- Projection uses a fixed eye height 41 units above the first visible sector's floor for each column. View-height movement, player stepping, Doom's complete fixed-point rounding behavior, and exact screen-space clipping remain deferred.
- COLORMAP selection uses coarse distance thresholds and sector light, not Doom's complete lighting pipeline.
- Collision still considers only one-sided linedefs and uses segment intersection without the full player radius, sliding, two-sided-line opening checks, or floor/ceiling height handling.
- Audio consists only of event IDs; there is no sound or music synthesis.
- Fire repeats while held, and there is no weapon state machine.

Recommended milestones are deeper portal visibility and closer BSP/visplane parity, player-radius collision and sliding with portal height checks, sprite-state animation, switch/scrolling textures, explicit Thing/pickup/enemy simulation, weapon and interaction state, then the remaining game simulation. Each stage should preserve the explicit pure transition boundary and add deterministic replay comparisons.

## License

Copyright (C) the doom.slq contributors.

This program is free software; you can redistribute it and/or modify it under the terms of the GNU General Public License, version 2 or later, as published by the Free Software Foundation. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See [LICENSE](LICENSE) for the full text.

Parts of the game logic are ported from the Doom source code as distributed with [doomgeneric](https://github.com/ozkl/doomgeneric), which is Copyright (C) 1993-1996 id Software, Inc. and Copyright (C) 2005-2014 Simon Howard and others, and is licensed under the GNU General Public License, version 2 or later. Source files say which parts they follow.

The repository contains no game data. Maps, textures, sprites, palettes and sounds are read from a WAD that you supply at build time, and the generated Silq modules that embed them are not checked in. The `slq2d` submodule is a separate project with its own terms.
