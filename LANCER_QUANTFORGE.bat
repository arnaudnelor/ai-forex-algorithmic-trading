@echo off
REM ==================================================================
REM  QuantForge - lancement local (Windows)
REM  Double-cliquez ce fichier, ou lancez-le depuis "Anaconda Prompt".
REM  Le navigateur s'ouvre seulement quand le serveur repond.
REM  Journal complet : quantforge_log.txt (dans ce dossier)
REM ==================================================================
setlocal
cd /d "%~dp0"
set LOG=%~dp0quantforge_log.txt
echo ==== %date% %time% ==== > "%LOG%"

where python >nul 2>nul
if errorlevel 1 (
  echo [ERREUR] Python introuvable dans cette fenetre.
  echo Ouvrez "Anaconda Prompt" depuis le menu Demarrer, puis tapez :
  echo     cd /d "%~dp0"
  echo     LANCER_QUANTFORGE.bat
  echo [ERREUR] python introuvable >> "%LOG%"
  pause
  exit /b 1
)

python --version
python --version >> "%LOG%" 2>&1
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 (
  echo [ERREUR] Python 3.11 ou plus recent est requis. Dans "Anaconda Prompt", tapez :
  echo     conda create -n quantforge python=3.12 -y
  echo     conda activate quantforge
  echo     cd /d "%~dp0"
  echo     LANCER_QUANTFORGE.bat
  echo [ERREUR] version Python trop ancienne >> "%LOG%"
  pause
  exit /b 1
)

if not exist ".venv\Scripts\qterminal.exe" (
  echo [1/3] Installation - premiere fois seulement, 3 a 5 minutes...
  python -m venv .venv >> "%LOG%" 2>&1 || goto :err
  ".venv\Scripts\python.exe" -m pip install --upgrade pip >> "%LOG%" 2>&1
  ".venv\Scripts\python.exe" -m pip install -e packages/qcore -e platforms/p1_market_intel -e platforms/p5_risk -e platforms/p2_research_lab -e platforms/p3_signal_engine -e platforms/p4_execution -e platforms/p6_terminal >> "%LOG%" 2>&1 || goto :err
  echo      Installation terminee.
)
if not exist ".venv\Scripts\qterminal.exe" goto :err

if not exist ".env" copy ".env.example" ".env" >nul

echo [2/3] Le navigateur s'ouvrira automatiquement des que le serveur repondra (30 s a 2 min).
start "" /min powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 180;$i++){try{Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:8000/api/health | Out-Null; Start-Process 'http://127.0.0.1:8000'; break}catch{Start-Sleep 2}}"

echo [3/3] Demarrage du serveur. NE FERMEZ PAS cette fenetre tant que vous utilisez le terminal.
".venv\Scripts\qterminal.exe" serve --replay
echo.
echo [ARRET] Le serveur s'est arrete. Si c'est inattendu, le message d'erreur est juste au-dessus.
echo [ARRET] serveur arrete, code %errorlevel% >> "%LOG%"
pause
exit /b 0

:err
echo.
echo [ERREUR] L'installation a echoue. Details dans quantforge_log.txt (fin du fichier).
echo Envoyez-moi les 30 dernieres lignes de ce fichier.
pause
exit /b 1
