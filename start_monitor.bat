@echo off
chcp 65001 >nul
title BandwagonHost Stock Monitor
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0bwh_monitor.ps1" %*
pause
