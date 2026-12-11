# Human Typer

A small desktop app that types your text into any window at a human pace (variable speed, occasional typos that get corrected). Optionally runs the text through [cleverhumanizer.ai](https://cleverhumanizer.ai/) first.

## Easiest way to run it

1. Download **HumanTyperLauncher.bat** from this repo.
2. Double-click it. The first run downloads the app (~500 MB, one time) and starts it. After that it launches instantly.

Windows SmartScreen may warn about an unsigned app: click **More info -> Run anyway**.

## Run from source

```
py -m pip install pyautogui playwright
py -m playwright install chromium
py human_typer_gui.py
```

## Build the exe

```
set PLAYWRIGHT_BROWSERS_PATH=0
py -m playwright install chromium
py -m PyInstaller --onefile --windowed --name HumanTyper --collect-all playwright human_typer_gui.py
```

Upload `dist\HumanTyper.exe` to a GitHub Release named so that `releases/latest/download/HumanTyper.exe` resolves.

## Notes
- Move the mouse to a screen corner to emergency-stop typing.
- "Humanize first" needs 30-3000 words and depends on the third-party site, which may change or hit capacity limits.
