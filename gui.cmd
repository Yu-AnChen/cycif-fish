@echo off
:: Double-click to open the GUI (optionally drag a project .toml onto this file)
cd /d "%~dp0"
pixi run cycif-fish gui %*
