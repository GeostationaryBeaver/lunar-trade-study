@echo off
cd /d "%~dp0"
echo Running MELIORA phase YAML (200 MC samples)...
python src\run_awake.py configurations\meliora_new_phase3.yaml --quiet
echo.
echo Finished. Results are in results\main_runs\
pause
