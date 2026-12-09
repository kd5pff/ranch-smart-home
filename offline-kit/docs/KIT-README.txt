OFFLINE AI + REFERENCE KIT  (offline kit PC, set up 2026-10-30)
==========================================================
Everything here works without internet. All of it starts automatically when you log in.

1) LOCAL AI CHAT - Open WebUI (browser)
   Open:  http://localhost:8081
   The first time, create a local admin account. It stays on this PC and needs no internet.
   Models: qwen2.5-coder:7b (coding), llama3.1:8b (general answers), gemma3:4b (fast),
           qwen3:4b (fast and good with tools, ~30 tok/s; put /no_think in a prompt to skip its thinking step)
   Speed measured on this laptop: gemma3 ~24 tok/s, llama3.1 ~14 tok/s, qwen-coder ~13 tok/s
   The first reply after picking a model takes 20-35 s while the model loads.
   Startup: shortcut "Open WebUI" in shell:startup -> C:\OfflineKit\start-open-webui.cmd
   Log: %USERPROFILE%\open-webui-venv\open-webui.log   Data: %USERPROFILE%\open-webui-venv\data
   Manual start: double-click C:\OfflineKit\start-open-webui-hidden.vbs

2) OLLAMA (the model engine)
   Starts at login (tray app). API: http://127.0.0.1:11434
   Terminal:  ollama run qwen2.5-coder:7b      ollama list      ollama ps
   (exe: %LOCALAPPDATA%\Programs\Ollama\ollama.exe)
   You can also point VS Code extensions such as Continue at http://127.0.0.1:11434

3) OFFLINE WIKIPEDIA AND REFERENCE (Kiwix)
   Library files: C:\OfflineKit\zim\*.zim
     wikivoyage_en_all_maxi        travel guides
     wikipedia_en_medicine_maxi    WikiMed, medical articles
     ifixit_en_all                 repair guides
     electronics.stackexchange     electronics Q&A
     zimgit-water / -food-preparation / -medicine / -knots / -post-disaster   prepper packs
     outdoors / cooking / gardening / sustainability .stackexchange   Q&A
     appropedia_en_all             appropriate technology, DIY, off-grid
     trueprepper.com_en_all        preparedness articles
     wikibooks_en_all_maxi         includes the Wikibooks Cookbook
     wikipedia_en_all_nopic        all of English Wikipedia, text only (~49 GB, downloads last)
   a) Browser: http://localhost:8090  (kiwix-serve, starts at login, serves the finished ZIMs)
      Run C:\OfflineKit\start-kiwix-serve-hidden.vbs again after new downloads finish
      (stop the old kiwix-serve.exe in Task Manager first).
   b) App: Start menu "Kiwix Desktop" (C:\OfflineKit\kiwix-desktop\...). Use File > Open file and pick a .zim.
   Download progress: C:\OfflineKit\zim-download.log ("ZIMALLDONE" means all files are finished).
   Resume or restart downloads: run C:\OfflineKit\download-zims.ps1 (it resumes partial files).

   LAN access: kiwix-serve listens on port 8090. Other devices on the network can use it at
   http://<PC-LAN-IP>:8090 only if Windows Firewall allows it. That needs an admin to do two things:
     - set the Wi-Fi network to Private
     - run: New-NetFirewallRule -DisplayName "Kiwix Serve (LAN only)" -Direction Inbound -Protocol TCP
            -LocalPort 8090 -RemoteAddress LocalSubnet -Profile Private -Action Allow
   Never forward this port on your router.

4) IF SOMETHING ISN'T WORKING
   - Chat shows no models: make sure the Ollama tray icon is running, then reload the page.
   - Port busy: edit the --port value in start-open-webui.cmd.

5) PDF LIBRARY  (C:\OfflineKit\docs)
   survival\           ATP 3-50.21 Survival (2018); FM 3-05.70 Survival (2002, replaced FM 21-76)
   plants\             FM 3-05.70 Appendices B-C: edible, medicinal and poisonous plants
   food-preservation\  USDA Complete Guide to Home Canning (2015), intro + parts 1-7
   water\              CDC: making water safe / finding clean water; EPA emergency disinfection;
                       FEMA Food and Water in an Emergency
   medical\            Where There Is No Doctor (Hesperian 2025), every chapter as a separate PDF
                       (free for non-commercial use; the full book is sold by Hesperian)

6) LET THE AI USE THE LIBRARY (Open WebUI)
   One-time setup, after signing in to http://localhost:8081 as the admin:
     Open a terminal and run:
       %USERPROFILE%\open-webui-venv\Scripts\python.exe C:\OfflineKit\openwebui\setup_openwebui.py
     It asks for your Open WebUI email and password and does not save them. Then it:
       - switches document embeddings to Ollama "nomic-embed-text"
       - creates the Knowledge collection "Offline Survival Library" from every PDF in C:\OfflineKit\docs
         (takes about 10-30 minutes)
       - installs the tool "Offline Library (Kiwix)" (code: C:\OfflineKit\openwebui\kiwix_search_tool.py)
     You can run it again after adding PDFs; it skips files that are already loaded.
   Using it in a chat:
     - PDFs: type #, pick "Offline Survival Library", then ask your question.
     - ZIMs: click "+" or the tools icon below the message box, turn on "Offline Library (Kiwix)",
       and use llama3.1:8b or qwen3:4b. Example: "Look up water purification in the offline library".
       To turn it on for a model by default: Workspace > Models > edit the model > Tools.
       Advanced Params > Function Calling = Native works best for qwen3 and llama3.1.
     - The tool only finds ZIMs that kiwix-serve has loaded. After new downloads finish, restart kiwix-serve (section 3).
   Manual alternative: Admin Panel > Settings > Documents (Embedding engine Ollama, model nomic-embed-text);
     Workspace > Knowledge > + (upload the PDFs); Workspace > Tools > + (paste kiwix_search_tool.py).
