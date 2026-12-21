PYTHON ?= python3
# The interpreter: the one of the Silq checkout that slq2d pins once it is
# built (`make silq-interpreter`), else `silq` from PATH.
SILQ ?= $(if $(wildcard slq2d/silq/silq),slq2d/silq/silq,silq)
WAD ?= doom1.wad
MAP ?= E1M1
RAW_CHUNK_SIZE ?= 4096
PREVIEW_PALETTE ?= both
# Reference executor: the slq2d submodule. It pins the Silq frontend it is
# built with (slq2d/silq) and uses that checkout's D compiler, also for the
# code it emits; SILQ_SRC names another Silq source checkout instead.
SILQ_SRC ?=
SLQ2D ?= slq2d/build/slq2d
# What runs the Silq expressions in the tests: silq (the interpreter, the
# reference) or slq2d (compiled D, several times faster).
EXECUTOR ?= silq

.PHONY: generate generate-raw require-silq check check-raw smoke test verify verify-real preview-real clean slq2d silq-interpreter

generate:
	@test -f "$(WAD)" || { printf 'Missing WAD: %s\nSet WAD=/path/to/doom1.wad or place it at ./doom1.wad.\n' "$(WAD)"; exit 2; }
	$(PYTHON) tools/embed_wad.py "$(WAD)" --map "$(MAP)" --output generated/doom1_assets.slq

generate-raw:
	@test -f "$(WAD)" || { printf 'Missing WAD: %s\nSet WAD=/path/to/doom1.wad or place it at ./doom1.wad.\n' "$(WAD)"; exit 2; }
	$(PYTHON) tools/embed_wad.py "$(WAD)" --map "$(MAP)" --output generated/doom1_assets.slq --raw-output generated/doom1_raw.slq --raw-chunk-size "$(RAW_CHUNK_SIZE)"

require-silq:
	@command -v "$(SILQ)" >/dev/null 2>&1 || { printf 'Silq executable not found: %s\nInstall Silq or set SILQ=/path/to/silq.\n' "$(SILQ)"; exit 2; }

check: require-silq generate
	$(SILQ) src/doom.slq
	$(SILQ) src/replay.slq

check-raw: require-silq generate-raw
	$(SILQ) generated/doom1_raw.slq

smoke: check
	$(SILQ) --run src/replay.slq

# Build the Silq-to-D reference executor (see slq2d/README.md). The first
# build checks out the pinned frontend and fetches its D compiler.
slq2d:
	@test -f slq2d/Makefile || { printf 'The slq2d submodule is not checked out; run: git submodule update --init\n'; exit 2; }
	$(MAKE) -C slq2d $(if $(SILQ_SRC),SILQ_SRC="$(abspath $(SILQ_SRC))")

# The interpreter of the same Silq checkout, for SILQ=slq2d/silq/silq.
silq-interpreter:
	@test -f slq2d/Makefile || { printf 'The slq2d submodule is not checked out; run: git submodule update --init\n'; exit 2; }
	$(MAKE) -C slq2d interpreter $(if $(SILQ_SRC),SILQ_SRC="$(abspath $(SILQ_SRC))")

# The kernel-versus-D comparison skips itself unless $(SLQ2D) has been built.
# `make test EXECUTOR=slq2d` runs every test expression as compiled D.
test:
	SILQ_DOOM_EXECUTOR="$(EXECUTOR)" SILQ="$(SILQ)" SLQ2D="$(SLQ2D)" SILQ_DOOM_PREVIEW_PALETTE="$(PREVIEW_PALETTE)" $(PYTHON) -m unittest discover -s tests -t . -p 'test_*.py' -v

# Self-contained: uses only the synthetic WAD created by the tests.
verify: require-silq test

# Additionally generate, type-check, and run the user's real WAD.
verify-real: require-silq test check smoke

# Render the synthetic room with Doom's original STARTAN3 and PLAYPAL.
preview-real: require-silq
	@test -f "$(WAD)" || { printf 'Missing WAD: %s\nSet WAD=/path/to/doom1.wad or place it at ./doom1.wad.\n' "$(WAD)"; exit 2; }
	SILQ="$(SILQ)" DOOM1_WAD="$(WAD)" SILQ_DOOM_REAL_PREVIEW=1 $(PYTHON) -m unittest tests.test_silq_replay.SilqReplayTests.test_optional_real_texture_preview -v

clean:
	rm -f generated/doom1_assets.slq generated/doom1_assets.json generated/doom1_raw.slq
	rm -rf tests/__pycache__ tools/__pycache__ test-output
