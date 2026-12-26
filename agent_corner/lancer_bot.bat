@echo off
rem Double-clique pour lancer le bot Telegram. Laisse la fenetre ouverte.
cd /d "%~dp0"
.venv\Scripts\python.exe -m agent_corner bot
pause
