PYTHON ?= python3
SILQ ?= silq
WAD ?= doom1.wad
MAP ?= E1M1
RAW_CHUNK_SIZE ?= 4096

.PHONY: generate generate-raw check check-raw smoke test verify clean

generate:
	@test -f "$(WAD)" || { printf 'Missing WAD: %s\nSet WAD=/path/to/doom1.wad or place it at ./doom1.wad.\n' "$(WAD)"; exit 2; }
	$(PYTHON) tools/embed_wad.py "$(WAD)" --map "$(MAP)" --output generated/doom1_assets.slq

generate-raw:
	@test -f "$(WAD)" || { printf 'Missing WAD: %s\nSet WAD=/path/to/doom1.wad or place it at ./doom1.wad.\n' "$(WAD)"; exit 2; }
	$(PYTHON) tools/embed_wad.py "$(WAD)" --map "$(MAP)" --output generated/doom1_assets.slq --raw-output generated/doom1_raw.slq --raw-chunk-size "$(RAW_CHUNK_SIZE)"

check: generate
	$(SILQ) src/doom.slq
	$(SILQ) src/replay.slq

check-raw: generate-raw
	$(SILQ) generated/doom1_raw.slq

smoke: check
	$(SILQ) --run src/replay.slq

test:
	SILQ="$(SILQ)" $(PYTHON) -m unittest discover -s tests -p 'test_*.py' -v

verify: test check smoke

clean:
	rm -f generated/doom1_assets.slq generated/doom1_assets.json generated/doom1_raw.slq
	rm -rf tests/__pycache__ tools/__pycache__
