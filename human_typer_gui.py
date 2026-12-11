"""
human_typer_gui.py — A simple desktop UI for the human-pace keyboard typer.

Setup (Windows):
  py -m pip install pyautogui
  # Only needed for the "Humanize first" option:
  py -m pip install playwright
  py -m playwright install chromium

Run:
  py human_typer_gui.py

How to use:
  1. Paste your text into the box.
  2. (Optional) Tick "Humanize first" to run the text through
     cleverhumanizer.ai (30-3000 words) before typing it.
  3. Adjust speed / typo settings if you want (defaults are sensible).
  4. Click "Start Typing".
  5. You'll get a few seconds to click into the target window (Google Docs,
     Word, etc.) before it starts typing for real.
  6. Don't touch your mouse/keyboard once it starts. To abort, slam your
     mouse into any screen corner (pyautogui failsafe), or click "Cancel"
     before the countdown ends.
"""

import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
import random
import urllib.request
import tkinter as tk
from tkinter import ttk, messagebox

import pyautogui

pyautogui.FAILSAFE = True

# When packaged as an .exe, the browser is bundled inside the app.
if getattr(sys, "frozen", False):
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = "0"

HUMANIZER_URL = "https://cleverhumanizer.ai/"

APP_VERSION = "1.1.0"
REPO = "LucasFarmer33/Human-Typer-Script"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPO}/releases/latest"
FROZEN = getattr(sys, "frozen", False)

try:
    _user32 = ctypes.windll.user32
except AttributeError:  # not Windows
    _user32 = None


def parse_version(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])

NEIGHBOR_KEYS = {
    "a": "sqwz", "b": "vghn", "c": "xdfv", "d": "serfcx", "e": "wsdr",
    "f": "drtgvc", "g": "ftyhbv", "h": "gyujbn", "i": "ujko", "j": "huikm",
    "k": "jiol", "l": "kop", "m": "njk", "n": "bhjm", "o": "iklp",
    "p": "ol", "q": "wa", "r": "edfgt", "s": "wedxza", "t": "rfgy",
    "u": "yhij", "v": "cfgb", "w": "qase", "x": "zsdc", "y": "tghu",
    "z": "asx",
}


class TyperApp:
    def __init__(self, root):
        self.root = root
        self.root.title(f"Human Typer v{APP_VERSION}")
        self.root.geometry("520x570")
        self.root.minsize(480, 490)
        self.root.resizable(True, True)

        self.cancel_flag = False
        self.typing_thread = None
        self.target_hwnd = None
        self.updating = False

        pad = {"padx": 12, "pady": 6}

        tk.Label(root, text="Text to type", font=("Segoe UI", 10, "bold")).pack(anchor="w", **pad)
        self.text_box = tk.Text(root, height=7, wrap="word", font=("Segoe UI", 10))
        self.text_box.pack(fill="both", expand=False, padx=12)

        settings_frame = tk.Frame(root)
        settings_frame.pack(fill="x", **pad)

        # WPM range
        tk.Label(settings_frame, text="Min WPM").grid(row=0, column=0, sticky="w")
        self.wpm_min = tk.IntVar(value=55)
        tk.Spinbox(settings_frame, from_=10, to=200, textvariable=self.wpm_min, width=6).grid(row=0, column=1, padx=(4, 20))

        tk.Label(settings_frame, text="Max WPM").grid(row=0, column=2, sticky="w")
        self.wpm_max = tk.IntVar(value=85)
        tk.Spinbox(settings_frame, from_=10, to=300, textvariable=self.wpm_max, width=6).grid(row=0, column=3, padx=4)

        # Typo chance
        tk.Label(settings_frame, text="Typo chance (%)").grid(row=1, column=0, sticky="w", pady=(10, 0))
        self.typo_chance = tk.DoubleVar(value=1.8)
        tk.Spinbox(settings_frame, from_=0, to=20, increment=0.1, textvariable=self.typo_chance, width=6).grid(row=1, column=1, padx=(4, 20), pady=(10, 0))

        # Countdown
        tk.Label(settings_frame, text="Countdown (sec)").grid(row=1, column=2, sticky="w", pady=(10, 0))
        self.countdown = tk.IntVar(value=5)
        tk.Spinbox(settings_frame, from_=1, to=30, textvariable=self.countdown, width=6).grid(row=1, column=3, padx=4, pady=(10, 0))

        # Humanizer option
        self.humanize = tk.BooleanVar(value=False)
        tk.Checkbutton(root, text="Humanize first via cleverhumanizer.ai (30-3000 words)",
                       variable=self.humanize).pack(anchor="w", padx=12)

        self.pause_on_blur = tk.BooleanVar(value=_user32 is not None)
        tk.Checkbutton(root, text="Auto-pause if I click away from the target window",
                       variable=self.pause_on_blur,
                       state="normal" if _user32 is not None else "disabled").pack(anchor="w", padx=12)

        # Status / progress
        self.status_var = tk.StringVar(value="Idle")
        tk.Label(root, textvariable=self.status_var, font=("Segoe UI", 10)).pack(anchor="w", **pad)

        self.progress = ttk.Progressbar(root, length=480, mode="determinate")
        self.progress.pack(padx=12, pady=(0, 10))

        btn_frame = tk.Frame(root)
        btn_frame.pack(pady=10)

        self.start_btn = tk.Button(btn_frame, text="Start Typing", width=16, bg="#2e7d32", fg="white",
                                    font=("Segoe UI", 10, "bold"), command=self.start_typing)
        self.start_btn.grid(row=0, column=0, padx=8)

        self.cancel_btn = tk.Button(btn_frame, text="Cancel", width=16, command=self.cancel_typing, state="disabled")
        self.cancel_btn.grid(row=0, column=1, padx=8)

        tk.Label(root, text="Tip: click into your target window during the countdown.\n"
                             "Move your mouse to a screen corner anytime to emergency-stop.",
                 fg="gray", justify="left").pack(anchor="w", padx=12, pady=(10, 0))

        if FROZEN:
            self.root.after(1500, lambda: threading.Thread(target=self.check_for_update, daemon=True).start())

    # ---------- auto-update ----------
    def check_for_update(self):
        try:
            req = urllib.request.Request(LATEST_RELEASE_API, headers={
                "Accept": "application/vnd.github+json", "User-Agent": "HumanTyper"})
            with urllib.request.urlopen(req, timeout=10) as r:
                data = json.load(r)
            tag = data["tag_name"]
            if parse_version(tag) <= parse_version(APP_VERSION):
                return
            asset = next(a for a in data["assets"] if a["name"].lower() == "humantyper.exe")
            self.root.after(0, lambda: self.prompt_update(tag, asset["browser_download_url"], asset["size"]))
        except Exception:
            pass  # offline / rate-limited / no release: just skip silently

    def prompt_update(self, tag, url, size):
        if self.typing_thread and self.typing_thread.is_alive():
            return
        mb = size / 1048576
        if messagebox.askyesno("Update available",
                               f"Version {tag} is available (you have v{APP_VERSION}).\n\n"
                               f"Download and install it now? (~{mb:.0f} MB, the app will restart)"):
            self.updating = True
            self.start_btn.config(state="disabled")
            self.progress["value"] = 0
            self.progress["maximum"] = max(1, size)
            threading.Thread(target=self.download_update, args=(url, size), daemon=True).start()

    def download_update(self, url, size):
        exe = sys.executable
        new, old = exe + ".new", exe + ".old"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "HumanTyper"})
            done = 0
            with urllib.request.urlopen(req, timeout=30) as r, open(new, "wb") as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    self.progress["value"] = done
                    self.status_var.set(f"Downloading update... {done / 1048576:.0f}/{size / 1048576:.0f} MB")
            if done != size:
                raise RuntimeError("Download was incomplete.")
            # A running exe can be renamed on Windows, so swap files in place.
            if os.path.exists(old):
                os.remove(old)
            os.replace(exe, old)
            try:
                os.replace(new, exe)
            except Exception:
                os.replace(old, exe)  # roll back
                raise
            self.status_var.set("Update installed. Restarting...")
            env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
            subprocess.Popen([exe], env=env, close_fds=True)
            self.root.after(500, self.root.destroy)
        except Exception as e:
            try:
                if os.path.exists(new):
                    os.remove(new)
            except OSError:
                pass
            self.updating = False
            self.start_btn.config(state="normal")
            self.status_var.set("Update failed - continuing with current version.")
            msg = str(e)
            self.root.after(0, lambda: messagebox.showwarning("Update failed", msg))

    # ---------- focus tracking ----------
    def own_hwnd(self):
        return _user32.GetAncestor(self.root.winfo_id(), 2)  # GA_ROOT

    def wait_for_target(self, i, total):
        """Block while the target window isn't focused. Returns False if cancelled."""
        if not self.pause_on_blur.get() or self.target_hwnd is None:
            return True
        if _user32.GetForegroundWindow() == self.target_hwnd:
            return True
        while _user32.GetForegroundWindow() != self.target_hwnd:
            if self.cancel_flag:
                return False
            self.status_var.set(f"PAUSED at {i}/{total} - click back into your document to resume")
            time.sleep(0.25)
        self.status_var.set("Resuming...")
        time.sleep(1.0)  # grace period so you can settle the cursor
        return not self.cancel_flag

    def char_delay(self):
        wpm = random.uniform(self.wpm_min.get(), self.wpm_max.get())
        cps = (wpm * 5) / 60
        base = 1 / cps
        jitter = random.gauss(0, base * 0.25)
        return max(0.02, base + jitter)

    def maybe_typo(self, char):
        c = char.lower()
        chance = self.typo_chance.get() / 100.0
        if c in NEIGHBOR_KEYS and random.random() < chance:
            return random.choice(NEIGHBOR_KEYS[c])
        return None

    def start_typing(self):
        text = self.text_box.get("1.0", "end-1c")
        if not text.strip():
            messagebox.showwarning("No text", "Type or paste something into the text box first.")
            return

        self.cancel_flag = False
        self.start_btn.config(state="disabled")
        self.cancel_btn.config(state="normal")
        self.progress["value"] = 0
        self.progress["maximum"] = max(1, len(text))

        self.typing_thread = threading.Thread(target=self.run_typing, args=(text, self.humanize.get()), daemon=True)
        self.typing_thread.start()

    def cancel_typing(self):
        self.cancel_flag = True
        self.status_var.set("Cancelling...")

    def humanize_text(self, text):
        """Send text to cleverhumanizer.ai via a headless browser; return the result."""
        try:
            from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
        except ImportError:
            raise RuntimeError("Playwright isn't installed.\nRun:\n  py -m pip install playwright\n"
                               "  py -m playwright install chromium")

        words = len(text.split())
        if words < 30 or words > 3000:
            raise RuntimeError(f"The humanizer needs 30-3000 words; you have {words}.")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(HUMANIZER_URL, wait_until="domcontentloaded", timeout=60000)
                editor = page.locator(".ql-editor").first
                editor.wait_for(timeout=30000)
                page.wait_for_timeout(1500)
                editor.click()
                page.keyboard.insert_text(text)
                page.get_by_role("button", name="Humanize AI").click()
                page.wait_for_timeout(2000)

                # Wait for the loader to go away and the result to appear.
                deadline = time.time() + 180
                result = ""
                while time.time() < deadline:
                    if self.cancel_flag:
                        raise RuntimeError("Cancelled.")
                    loading = page.locator("#loaderContainer").first
                    if not loading.is_visible():
                        result = page.locator(".quillOutput").first.inner_text().strip()
                        if result:
                            break
                    page.wait_for_timeout(1000)
                if not result:
                    raise RuntimeError("Timed out waiting for the humanizer (it may be at capacity - try again later).")
                return result
            except PWTimeout:
                raise RuntimeError("The humanizer page didn't load as expected (timed out).")
            finally:
                browser.close()

    def run_typing(self, text, use_humanizer=False):
        if use_humanizer:
            self.status_var.set("Humanizing via cleverhumanizer.ai... (can take ~30s)")
            try:
                text = self.humanize_text(text)
            except Exception as e:
                msg = str(e)
                self.finish("Humanizing failed." if msg != "Cancelled." else "Cancelled.")
                if msg != "Cancelled.":
                    self.root.after(0, lambda: messagebox.showerror("Humanizer error", msg))
                return
            if self.cancel_flag:
                self.finish("Cancelled.")
                return
            # Show the humanized text so the user can see what will be typed.
            self.root.after(0, lambda t=text: (self.text_box.delete("1.0", "end"), self.text_box.insert("1.0", t)))

        self.progress["maximum"] = max(1, len(text))
        n = self.countdown.get()
        for s in range(n, 0, -1):
            if self.cancel_flag:
                self.finish("Cancelled.")
                return
            self.status_var.set(f"Click into target window... starting in {s}s")
            time.sleep(1)

        # Remember which window should receive the typing.
        self.target_hwnd = None
        if _user32 is not None and self.pause_on_blur.get():
            me = self.own_hwnd()
            while _user32.GetForegroundWindow() in (0, me):
                if self.cancel_flag:
                    self.finish("Cancelled.")
                    return
                self.status_var.set("Waiting - click into the window you want me to type in...")
                time.sleep(0.25)
            time.sleep(0.3)
            self.target_hwnd = _user32.GetForegroundWindow()

        self.status_var.set("Typing...")
        total = len(text)

        for i, char in enumerate(text):
            if self.cancel_flag:
                self.finish("Cancelled mid-way.")
                return

            wrong = self.maybe_typo(char)
            if wrong:
                if not self.wait_for_target(i, total):
                    self.finish("Cancelled mid-way.")
                    return
                pyautogui.write(wrong)
                time.sleep(random.uniform(0.15, 0.8))
                if not self.wait_for_target(i, total):
                    self.finish("Cancelled mid-way.")
                    return
                pyautogui.press("backspace")
                time.sleep(self.char_delay() * 0.5)

            if not self.wait_for_target(i, total):
                self.finish("Cancelled mid-way.")
                return
            pyautogui.write(char)
            self.progress["value"] = i + 1
            self.status_var.set(f"Typing... {i + 1}/{total}")
            time.sleep(self.char_delay())

        self.finish(f"Done! {total} characters typed.")

    def finish(self, message):
        self.status_var.set(message)
        self.target_hwnd = None
        self.start_btn.config(state="normal")
        self.cancel_btn.config(state="disabled")


if __name__ == "__main__":
    if FROZEN:  # clean up the previous version left behind by an update
        try:
            os.remove(sys.executable + ".old")
        except OSError:
            pass
    root = tk.Tk()
    app = TyperApp(root)
    root.mainloop()
