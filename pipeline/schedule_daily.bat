@echo off
rem Runs the pipeline every day at 7 AM while you are signed in to this computer.
schtasks /Create /F /SC DAILY /ST 07:00 /TN "Austin crash pipeline" /TR "\"%~dp0run_pipeline.bat\" quiet"
pause
