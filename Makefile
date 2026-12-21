PYTHON ?= python3
SILQ ?= silq
WAD ?= doom1.wad
MAP ?= E1M1
RAW_CHUNK_SIZE ?= 4096
PREVIEW_PALETTE ?= both
# Reference executor: the slq2c submodule, built against a Silq source checkout.
SILQ_SRC ?=
SLQ2C ?= slq2c/build/slq2c
CC ?= cc

.PHONY: generate generate-raw require-silq check check-raw smoke test verify verify-real preview-real clean slq2c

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

# Build the Silq-to-C reference executor (see slq2c/README.md).
slq2c:
	@test -f slq2c/Makefile || { printf 'The slq2c submodule is not checked out; run: git submodule update --init\n'; exit 2; }
	@test -n "$(SILQ_SRC)" || { printf 'Set SILQ_SRC=/path/to/silq (a Silq source checkout).\n'; exit 2; }
	$(MAKE) -C slq2c SILQ_SRC="$(abspath $(SILQ_SRC))"

# The kernel-versus-C comparison skips itself unless $(SLQ2C) has been built.
test:
	SILQ="$(SILQ)" SLQ2C="$(SLQ2C)" SILQ_SRC="$(SILQ_SRC)" CC="$(CC)" SILQ_DOOM_PREVIEW_PALETTE="$(PREVIEW_PALETTE)" $(PYTHON) -m unittest discover -s tests -t . -p 'test_*.py' -v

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
