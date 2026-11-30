@echo off
cd /d "%~dp0"
echo Starting Vendor Onboarding Gatekeeper...
python -m streamlit run app.py
pause
