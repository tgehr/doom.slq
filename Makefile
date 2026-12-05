PYTHON ?= python3
SILQ ?= silq
WAD ?= doom1.wad
MAP ?= E1M1
RAW_CHUNK_SIZE ?= 4096
PREVIEW_PALETTE ?= both

.PHONY: generate generate-raw require-silq check check-raw smoke test verify verify-real preview-real clean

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

test:
	SILQ="$(SILQ)" SILQ_DOOM_PREVIEW_PALETTE="$(PREVIEW_PALETTE)" $(PYTHON) -m unittest discover -s tests -t . -p 'test_*.py' -v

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
