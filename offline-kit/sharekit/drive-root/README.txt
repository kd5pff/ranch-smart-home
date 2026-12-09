OFFLINE KIT - README
====================
An offline library + optional offline AI assistant. Works with no internet.

WHAT'S INCLUDED (see INDEX.md for the full current list)
- zim\        Offline libraries: Wikipedia medicine, Wikivoyage, iFixit repair guides,
              Appropedia, Wikibooks, Stack Exchange (cooking, gardening, outdoors...),
              water/food/knots/post-disaster guides, and more.
- docs\       PDF books: cooking, food preservation, medical, plants, survival, water.
- kiwix-tools\ and kiwix-desktop\   Free reader apps for the libraries (Windows, portable).
- installers\ Ollama installer (offline AI engine).
- ollama-models\  AI models: llama3.1:8b, qwen3:4b, gemma3:4b, qwen2.5-coder:7b, nomic-embed-text.
  The gemma3:4b copy recorded with this kit is the community build
  dhiltgen/gemma3:4b-it-q4_K_M-llamacpp, so `ollama pull gemma3:4b` may differ.

WINDOWS PC
1. Read the library: double-click START-Library.bat (opens your browser), or run
   kiwix-desktop\kiwix-desktop.exe and open files from the zim folder.
2. Offline AI (optional): double-click SETUP-Windows.bat. Then open a Command Prompt
   and type:  ollama run llama3.1:8b
REQUIREMENTS: Library runs on almost any Windows 10/11 PC.
AI needs 64-bit Windows 10/11, 16 GB RAM recommended (8 GB: use qwen3:4b or gemma3:4b),
about 15 GB free disk space.

MAC / ANDROID / iPHONE
Install the free "Kiwix" app (App Store / Google Play / kiwix.org), copy the .zim files
from the zim folder onto the device, and open them in Kiwix. PDFs open in any PDF reader.
(Ollama for Mac is available at ollama.com; the AI models are not for phones.)

NOTES
- Church (LDS) PDFs mirrored here are for personal, non-commercial use only; please
  do not resell or republish them.
- MEDICAL INFORMATION IS PROVIDED AS-IS WITH NO WARRANTY. It is not a substitute for a
  doctor. AI answers can be wrong - always double-check. In an emergency, seek
  professional help whenever possible.
- Everything here is provided free and without warranty of any kind.
