# Human Typer

A small desktop app that types your text into any window at a human pace (variable speed, occasional typos that get corrected, random breaks). Optionally runs the text through [cleverhumanizer.ai](https://cleverhumanizer.ai/) first.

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
- It sometimes takes a short break: by default after about 35% of sentence endings or new lines (1.5-4 s) and 8% of spaces (0.6-1.8 s). You can change the chance and length in the app (chance 0 turns them off). This makes the overall speed lower than the Min/Max WPM settings.
- Using the keyboard or mouse, or switching windows or tabs, pauses typing. Press the pause key (F9 by default, changeable in the app) to resume.
- "Humanize first" needs 30-3000 words and depends on the third-party site, which may change or hit capacity limits.
