PYTHON ?= python3
WAD ?= doom1.wad
MAP ?= E1M1
RAW_CHUNK_SIZE ?= 4096
PREVIEW_PALETTE ?= both
# What type-checks and runs the Silq code: the slq2d submodule. It pins the
# Silq frontend it is built with (slq2d/silq) and uses that checkout's D
# compiler, also for the code it emits; SILQ_SRC names another Silq source
# checkout instead.
SILQ_SRC ?=
SLQ2D ?= slq2d/build/slq2d

.PHONY: generate generate-raw require-slq2d check check-raw smoke test verify verify-real preview-real clean slq2d

generate:
	@test -f "$(WAD)" || { printf 'Missing WAD: %s\nSet WAD=/path/to/doom1.wad or place it at ./doom1.wad.\n' "$(WAD)"; exit 2; }
	$(PYTHON) tools/embed_wad.py "$(WAD)" --map "$(MAP)" --output generated/doom1_assets.slq

generate-raw:
	@test -f "$(WAD)" || { printf 'Missing WAD: %s\nSet WAD=/path/to/doom1.wad or place it at ./doom1.wad.\n' "$(WAD)"; exit 2; }
	$(PYTHON) tools/embed_wad.py "$(WAD)" --map "$(MAP)" --output generated/doom1_assets.slq --raw-output generated/doom1_raw.slq --raw-chunk-size "$(RAW_CHUNK_SIZE)"

require-slq2d:
	@command -v "$(SLQ2D)" >/dev/null 2>&1 || { printf 'slq2d not found: %s\nRun `make slq2d` or set SLQ2D=/path/to/slq2d.\n' "$(SLQ2D)"; exit 2; }

# Type-check and translate without running anything.
check: require-slq2d generate
	$(SLQ2D) --emit-d=/dev/null src/replay.slq
	$(SLQ2D) --emit-d=/dev/null --run=0 src/render.slq

check-raw: require-slq2d generate-raw
	$(SLQ2D) --emit-d=/dev/null --run=0 generated/doom1_raw.slq

smoke: check
	$(SLQ2D) src/replay.slq

# Build slq2d (see slq2d/README.md). The first build checks out the pinned
# frontend and fetches its D compiler.
slq2d:
	@test -f slq2d/Makefile || { printf 'The slq2d submodule is not checked out; run: git submodule update --init\n'; exit 2; }
	$(MAKE) -C slq2d $(if $(SILQ_SRC),SILQ_SRC="$(abspath $(SILQ_SRC))")

test: require-slq2d
	SLQ2D="$(SLQ2D)" SILQ_DOOM_PREVIEW_PALETTE="$(PREVIEW_PALETTE)" $(PYTHON) -m unittest discover -s tests -t . -p 'test_*.py' -v

# Self-contained: uses only the synthetic WADs created by the tests.
verify: test

# Additionally generate, type-check, and run the user's real WAD.
verify-real: test check smoke

# Render the synthetic room with Doom's original STARTAN3 and PLAYPAL.
preview-real: require-slq2d
	@test -f "$(WAD)" || { printf 'Missing WAD: %s\nSet WAD=/path/to/doom1.wad or place it at ./doom1.wad.\n' "$(WAD)"; exit 2; }
	SLQ2D="$(SLQ2D)" DOOM1_WAD="$(WAD)" SILQ_DOOM_REAL_PREVIEW=1 $(PYTHON) -m unittest tests.test_silq_replay.SilqReplayTests.test_optional_real_texture_preview -v

clean:
	rm -f generated/doom1_assets.slq generated/doom1_assets.json generated/doom1_raw.slq
	rm -rf tests/__pycache__ tools/__pycache__ test-output
