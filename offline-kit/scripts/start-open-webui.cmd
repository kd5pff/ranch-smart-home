@echo off
set OLLAMA_BASE_URL=http://127.0.0.1:11434
set RAG_EMBEDDING_ENGINE=ollama
set RAG_EMBEDDING_MODEL=nomic-embed-text
set DATA_DIR=%USERPROFILE%\open-webui-venv\data-2026-11
set ENABLE_OPENAI_API=False
set SCARF_NO_ANALYTICS=true
set DO_NOT_TRACK=true
set ANONYMIZED_TELEMETRY=false
"%USERPROFILE%\open-webui-venv\Scripts\open-webui.exe" serve --host 127.0.0.1 --port 8081 >> "%USERPROFILE%\open-webui-venv\open-webui.log" 2>&1
