# Offline prepper kit (ranch)

An offline reference library plus a local AI assistant, built for a Windows PC and copyable to a USB drive.
Everything runs with no internet once it is downloaded.

> **This folder contains scripts, notes, and a manifest only.** No model weights, no ZIM libraries, and no survival-library PDFs, maps, or well data are stored here. `manifest.json` lists every item with its source URL, size, SHA-256, and license. `rebuild-kit.ps1` downloads the items that have a public URL and verifies them. Each listed item keeps its own license; this repository only links to it.

## What the kit is

| Piece | What it does |
|---|---|
| **Kiwix** (`kiwix-serve`, port 8090) | Serves ZIM libraries: Wikipedia (no pictures), WikiMed, Wikibooks, Wikivoyage, iFixit, Stack Exchange sites, prepper/DIY packs, plus the locally built "Ranch Offline Files" tile for every file in `docs\`. |
| **Ollama** (port 11434) | Runs local models: llama3.1:8b, gemma3:4b, qwen3:4b, qwen2.5-coder:7b, nomic-embed-text. The gemma3:4b digest in the manifest is the community build `dhiltgen/gemma3:4b-it-q4_K_M-llamacpp`, so `ollama pull gemma3:4b` may not match it. |
| **Open WebUI** (port 8081) | Browser chat for the models; `openwebui/setup_openwebui.py` adds a Knowledge collection from the PDFs and an "Offline Library (Kiwix)" tool so the model can search the ZIMs. |
| **docs\** | PDFs, maps and data (military/USDA/CDC manuals, grafting and garden sheets, radio references, well data...). Not in this repo; see the manifest. |

## Layout of this folder

```
offline-kit/
  README.md            this file
  manifest.json        machine-readable: models, ZIMs, docs (path, size, sha256, source URL, license)
  manifest.md          the same, human-readable
  rebuild-kit.ps1      downloads + verifies everything in the manifest
  scripts/             download-zims.ps1, start-kiwix-serve.ps1, start-open-webui.cmd, hidden-launch .vbs files
  sharekit/            make-kit.ps1 (copy kit to a USB drive), update-index.ps1, add-downloads.ps1, addlist.txt,
                       download-wikipedia-nopic.ps1, build-gw-map.py, drive-root/ (files for the root of a USB kit)
  openwebui/           setup_openwebui.py, kiwix_search_tool.py
  tools/               build-ranch-files-zim.py, model-rag-test.py (+ results)
  docs/                KIT-README.txt, INDEX-notes.md, notes/ (self-written notes: gardening quick guide, radio quick
                       reference, mushroom safety warning, map/well READMEs)
```

The scripts assume the kit root is **C:\OfflineKit** (the default for `rebuild-kit.ps1`). On a USB drive the `drive-root` launchers use paths relative to the drive.

## Rebuild the kit

Requirements: Windows 10/11, PowerShell 5.1+, `curl.exe` (included in Windows), free disk space (the full kit is about 80 GB with Wikipedia, about 27 GB without it plus models).

```powershell
# on the PC (default target C:\OfflineKit)
.\rebuild-kit.ps1 -CopyScripts            # ZIMs + docs + the scripts in this repo
.\rebuild-kit.ps1 -Models                 # also "ollama pull" every model in the manifest
# onto a USB drive, skipping the 53 GB Wikipedia, keeping 20 GB free
.\rebuild-kit.ps1 -Target E:\ -NoWikipedia -MinFreeGB 20 -CopyScripts
# preview only
.\rebuild-kit.ps1 -WhatIf
```

Behaviour: resumable downloads (`curl -C -` into a `.part` file), SHA-256 check before a file is moved into place, already-good files are skipped, items that would drop free space below `-MinFreeGB` are skipped and listed, `-NoWikipedia` / `-NoZim` / `-NoDocs` skip groups. At the end it prints what failed and which items have **no public source URL** (generated locally, or the original URL was not recorded) so you can fetch them by hand. `-Models` runs `ollama pull` and **warns instead of failing** when a pulled model digest does not match the manifest. That mismatch is expected for gemma3:4b, because the recorded digest is the community build `dhiltgen/gemma3:4b-it-q4_K_M-llamacpp`.

Also install by hand (not in the manifest): [Ollama](https://ollama.com/download), [kiwix-tools and Kiwix Desktop](https://download.kiwix.org/release/), and Python 3.11/3.12 + `pip install open-webui` in `%USERPROFILE%\open-webui-venv` if you want the chat UI.

Some upstream files change in place (Geofabrik Oklahoma extract, OCC well data, the eCFR Part 97 page): those entries have `"verify": false` and are accepted without a hash match. A few sites (extension.okstate.edu, steelsoldiers.com) block `curl`; those downloads may need a browser.

## Launch

1. **Library**: run `scripts\start-kiwix-serve.ps1` (or the hidden `.vbs` launcher) and open http://localhost:8090. It serves every `*.zim` in `zim\` on 127.0.0.1 only. Do not forward this port. After new ZIMs finish downloading, stop `kiwix-serve.exe` and start it again.
2. **AI**: start Ollama, then `scripts\start-open-webui.cmd` (uses `%USERPROFILE%\open-webui-venv`) and open http://127.0.0.1:8081. Create the first (admin) account yourself; it is stored only on the PC.
3. **Connect AI to the library** (once, after creating the account):
   ```bat
   "%USERPROFILE%\open-webui-venv\Scripts\python.exe" C:\OfflineKit\openwebui\setup_openwebui.py
   ```
   It prompts for your Open WebUI email and password (or reads `OWUI_EMAIL` / `OWUI_PASSWORD`); nothing is stored. Then use gemma3:4b (fast, best in our small test, see `tools/model-rag-test-results.txt`) or llama3.1:8b / qwen3:4b with the "Offline Library (Kiwix)" tool enabled.
4. **USB copy**: `sharekit\MAKE-KIT.bat` (or `make-kit.ps1 -Target E:\ [-NoWikipedia] [-NoModels]`) copies the kit to a drive; `SETUP-Windows.bat` and `START-Library.bat` on the drive set up another PC.

## Licenses (summary; details per item in the manifest)

Each item listed in `manifest.json` / `manifest.md` keeps its own license. This repository only links to it (source URL, size, and checksum when known). The files themselves are not committed.

The MIT license at the repository root ([LICENSE](../LICENSE)) covers the **scripts in this folder only**. It does not relicense the models, ZIMs, or documents, and this folder does not add or change that license.

- **Models**: llama3.1 under the Llama 3.1 Community License (+ Acceptable Use Policy); gemma3 under the Gemma Terms of Use; qwen3, qwen2.5-coder and nomic-embed-text under Apache 2.0. Verified from the license text bundled in each installed model. The installed gemma3:4b is the community build `dhiltgen/gemma3:4b-it-q4_K_M-llamacpp`, so a fresh `ollama pull gemma3:4b` may produce a different digest. `rebuild-kit.ps1 -Models` warns and continues when that happens.
- **ZIMs**: Wikipedia/Wikibooks/Wikivoyage CC BY-SA; Stack Exchange CC BY-SA; iFixit CC BY-NC-SA (non-commercial); Appropedia CC BY-SA; the zimgit packs and the TruePrepper mirror are mixed or unverified. Unverified ZIMs stay as download links, marked in the manifest.
- **docs**: US Government works (military manuals, USDA, CDC, EPA, FEMA, USGS, DOE) are public domain; pre-1931 books are public domain; OpenStreetMap data is ODbL; OSU, SARE, ODWC, ARRL, USU and similar are "free to download, redistribution unverified"; Hesperian's *Where There Is No Doctor* is free for non-commercial use; LDS Church PDFs are personal, non-commercial use only. Entries marked `unknown — verify before redistributing` have not been checked.
- **Personal use only, or redistribution unverified**: those entries are download links or catalog rows only, with the license note on the row. The repository never contains those files (`.gitignore` also rejects `*.pdf`, `*.zim`, map, and well-data extensions). LDS Church PDFs have no public source URL recorded, so `rebuild-kit.ps1` will not download them; obtain them yourself for personal use and do not commit or redistribute them. While downloading any other restricted item, the rebuild script prints the license note.
- **Notes in `docs/notes/`**: original text stored in this repo, not third-party library files. The MIT license covers the scripts only.

Because the library files are not in this repo, nothing here redistributes them. The license notes matter if you copy a built kit (for example a USB drive) to someone else.

## Privacy

Home-location files (private pin map, key-point KML/GeoJSON), logs, Open WebUI data, and keys are not part of this repo. `sharekit/build-gw-map.py` can rebuild the Payne County groundwater map from an OWRB GeoJSON you supply. `Payne_Pin_Map.html` is optional: if it is missing, the script skips it and uses public Leaflet. Generated popups do not include OWRB well owner names. Do not commit the generated map or the well data.

## Safety

Medical, mushroom, fuel-distilling and military material is provided as-is, without warranty. It is not a substitute for a professional; old books contain outdated or wrong edibility information (see `docs/notes/mushrooms/README_SAFETY_FIRST.txt`). AI answers can be wrong.
