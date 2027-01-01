PYTHON ?= python3
WAD ?= doom1.wad
# WADs that add levels or other things to that one, separated by spaces.
PWAD ?=
# One map to embed, such as MAP=E1M3 or MAP=MAP07, or EPISODE=2 for all maps of an
# episode, or EPISODE=all for those of the whole game.  Without either, it is the first
# map, and for `make play` all of them.
MAP ?=
EPISODE ?=
# How many can play together. Without it, that is 1, and for `make play` 4.
PLAYERS ?=
# Which game a WAD with the maps of Doom II is, if it is not known by what it has: doom2, or tnt or
# plutonia, the two parts of Final Doom.
PACK ?=
# WADs with sprites or flats that are merged with those of the game, and patches for DeHackEd,
# separated by spaces.
MERGE ?=
DEH ?=
# Room for so many more things in a level than it usually needs.
THINGS ?=
# How many times as long the lists for a view are (src/bounds.slq), if not as long as usual.
VIEW_ROOM ?=
# LIMITS=none for levels in which more can be seen and crossed at once than the original has room for.
LIMITS ?=
# RULES=boom for levels that need Boom or a later program that can do what it does.
RULES ?=
OPTIONS = $(if $(EPISODE),--episode $(EPISODE),$(if $(MAP),--map $(MAP))) $(if $(PLAYERS),--players $(PLAYERS)) $(if $(PACK),--pack $(PACK)) $(MERGE:%=--merge %) $(DEH:%=--deh %) $(if $(THINGS),--things $(THINGS)) $(if $(VIEW_ROOM),--view-room $(VIEW_ROOM)) $(if $(filter none,$(LIMITS)),--no-limits) $(if $(RULES),--rules $(RULES))
RAW_CHUNK_SIZE ?= 4096
# Input words of the preview, each with a repeat count, and the frame size.
KEYS ?= 1*20,17*4,1*60,33*10,1*20
SIZE ?= 320x200
# Options for the program that `make play` starts; ARGS=--help lists them.
ARGS ?=
# DEAD_BRANCHES=skip lets slq2d leave out what is only there for branches that the state does not take,
# in the program that `make play` starts, which is faster, but not what a circuit does.
DEAD_BRANCHES ?=
# What type-checks and runs the Silq code: the slq2d submodule. It pins the
# Silq frontend it is built with (slq2d/silq) and uses that checkout's D
# compiler, also for the code it emits; SILQ_SRC names another Silq source
# checkout instead.
SILQ_SRC ?=
SLQ2D ?= slq2d/build/slq2d

.PHONY: golden generate generate-raw require-slq2d check check-raw count circuit smoke test verify verify-real preview-real play play-circuit windows clean clean-cache slq2d

generate:
	@test -f "$(WAD)" || { printf 'Missing WAD: %s\nSet WAD=/path/to/doom1.wad or place it at ./doom1.wad.\n' "$(WAD)"; exit 2; }
	$(PYTHON) tools/embed_wad.py "$(WAD)" $(PWAD) $(OPTIONS) --output generated/doom1_assets.slq

generate-raw:
	@test -f "$(WAD)" || { printf 'Missing WAD: %s\nSet WAD=/path/to/doom1.wad or place it at ./doom1.wad.\n' "$(WAD)"; exit 2; }
	$(PYTHON) tools/embed_wad.py "$(WAD)" $(PWAD) $(OPTIONS) --output generated/doom1_assets.slq --raw-output generated/doom1_raw.slq --raw-chunk-size "$(RAW_CHUNK_SIZE)"

require-slq2d:
	@command -v "$(SLQ2D)" >/dev/null 2>&1 || { printf 'slq2d not found: %s\nRun `make slq2d` or set SLQ2D=/path/to/slq2d.\n' "$(SLQ2D)"; exit 2; }
ifeq ($(SLQ2D),slq2d/build/slq2d)
	@for source in slq2d/*.d; do if test "$$source" -nt "$(SLQ2D)"; then \
		printf 'Note: %s is newer than %s; `make slq2d` builds that again.\n' "$$source" "$(SLQ2D)" >&2; break; fi; done
endif

# Type-check and translate without running anything.
check: require-slq2d generate
	$(SLQ2D) --emit-d=/dev/null src/replay.slq
	$(SLQ2D) --emit-d=/dev/null --run=0 src/render.slq

check-raw: require-slq2d generate-raw
	$(SLQ2D) --emit-d=/dev/null --run=0 generated/doom1_raw.slq

# What a step comes to if nothing is left out, as in a circuit.
count: generate
	$(PYTHON) tools/count.py

# A step with frames of SIZE as HQIR, build/step.hqir, and as OpenQASM, build/step.qasm.
# HQIR names the program hqir.
HQIR ?= hqir
circuit: require-slq2d generate
	@command -v "$(HQIR)" >/dev/null 2>&1 || { printf 'hqir not found: %s\nSet HQIR=/path/to/hqir.\n' "$(HQIR)"; exit 2; }
	@mkdir -p build
	sed -e 's/^WIDTH:=[0-9]*;/WIDTH:=$(word 1,$(subst x, ,$(SIZE)));/' -e 's/^HEIGHT:=[0-9]*;/HEIGHT:=$(word 2,$(subst x, ,$(SIZE)));/' src/circuit.slq > generated/circuit.slq
	$(SLQ2D) generated/circuit.slq --compile=main --output=build/step.hqir
	$(HQIR) --qasm --experimental-loops build/step.hqir > build/step.qasm

smoke: check
	$(SLQ2D) src/replay.slq

# Build slq2d (see slq2d/README.md). The first build checks out the pinned
# frontend and fetches its D compiler.
slq2d:
	@test -f slq2d/Makefile || { printf 'The slq2d submodule is not checked out; run: git submodule update --init\n'; exit 2; }
	$(MAKE) -C slq2d $(if $(SILQ_SRC),SILQ_SRC="$(abspath $(SILQ_SRC))")

test: require-slq2d
	SLQ2D="$(SLQ2D)" $(PYTHON) -m unittest discover -s tests -t . -p 'test_*.py' -v

# Record what the original game does in the scenarios of the tests. DOOMGENERIC
# names a checkout of https://github.com/ozkl/doomgeneric, and CHOCOLATE_DOOM one
# of https://github.com/chocolate-doom/chocolate-doom for the music and for patches.
# PRBOOM_PLUS names the directory prboom2 of the source of PrBoom+ 2.6.66, for the
# rules of Boom; the views by them are those of the port.
golden: $(if $(PRBOOM_PLUS),require-slq2d)
	DOOMGENERIC="$(DOOMGENERIC)" CHOCOLATE_DOOM="$(CHOCOLATE_DOOM)" PRBOOM_PLUS="$(PRBOOM_PLUS)" SLQ2D="$(SLQ2D)" $(PYTHON) -m tests.record

# Self-contained: uses only the synthetic WADs created by the tests.
verify: test

# Additionally generate, type-check, and run the user's real WAD, and let the
# tests that need one look at it.
verify-real: export DOOM1_WAD = $(abspath $(WAD))
verify-real: test check smoke

# Play KEYS on the user's real WAD and write frames to test-output/.
preview-real: require-slq2d generate
	$(PYTHON) tools/preview.py --slq2d "$(SLQ2D)" --keys "$(KEYS)" --size "$(SIZE)" --every 38 --output test-output/$(or $(EPISODE:%=E%),$(MAP),preview).png

# Build the game as a program with a window (play/), unless that build is still
# there, and start it.
play: require-slq2d
	@test -f "$(WAD)" || { printf 'Missing WAD: %s\nSet WAD=/path/to/doom1.wad or place it at ./doom1.wad.\n' "$(WAD)"; exit 2; }
	$(PYTHON) tools/play.py "$(WAD)" $(PWAD) $(OPTIONS) --size "$(SIZE)" $(if $(filter skip,$(DEAD_BRANCHES)),--skip-dead-branches) $(CIRCUIT) --slq2d "$(SLQ2D)" -- $(ARGS)

# The same, but every step runs from its OpenQASM (circuit/), for one player.  HQIR names the program hqir.  The first
# time, this takes a quarter of an hour.
play-circuit: CIRCUIT = --circuit "$(HQIR)"
play-circuit: PLAYERS = 1
play-circuit: SIZE = 160x100
play-circuit: play

# The same as a program for Windows, build/windows/doom.exe, which needs SDL2.dll next to it.
# WINDOWS_LDC is LDC for that system, unpacked.  By default it is the one that
# slq2d/silq/dependencies-xwindows-release.sh fetches.
WINDOWS_LDC ?= $(firstword $(wildcard slq2d/silq/ldc2-*-windows-*))
windows: require-slq2d
	@test -f "$(WAD)" || { printf 'Missing WAD: %s\nSet WAD=/path/to/doom1.wad or place it at ./doom1.wad.\n' "$(WAD)"; exit 2; }
	@test -d "$(WINDOWS_LDC)" || { printf 'LDC for Windows not found; run: cd slq2d/silq && ./dependencies-xwindows-release.sh\n'; exit 2; }
	$(PYTHON) tools/play.py "$(WAD)" $(PWAD) $(OPTIONS) --size "$(SIZE)" $(if $(filter skip,$(DEAD_BRANCHES)),--skip-dead-branches) --slq2d "$(SLQ2D)" --windows "$(WINDOWS_LDC)" --output build/windows

clean:
	rm -f generated/doom1_assets.slq generated/doom1_assets.json generated/doom1_raw.slq generated/circuit.slq build/step.hqir build/step.qasm
	rm -rf tests/__pycache__ tools/__pycache__ test-output build/play build/windows

# The builds of `make play` and what slq2d keeps for the tests; tools/builds.py
# says where that is.
clean-cache:
	$(PYTHON) tools/play.py --clear-cache
