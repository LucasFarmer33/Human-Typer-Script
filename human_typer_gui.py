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

APP_VERSION = "1.4.0"
REPO = "LucasFarmer33/Human-Typer-Script"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPO}/releases/latest"
FROZEN = getattr(sys, "frozen", False)

try:
    _user32 = ctypes.windll.user32
except AttributeError:  # not Windows
    _user32 = None


def parse_version(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])

SETTINGS_FILE = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                             "HumanTyper", "settings.json")
DEFAULT_HOTKEY = (0x78, "F9")
MOUSE_MOVE_TOLERANCE = 25  # pixels of mouse drift ignored before it counts as input
# (label, chance in %, shortest seconds, longest seconds)
BREAK_DEFAULTS = (("After a sentence or line", 35, 1.5, 4.0),
                  ("Between words", 8, 0.6, 1.8))


class InputHooks:
    """Global Windows keyboard/mouse hooks that report only real (non-injected) input.

    The typer's own keystrokes are flagged as injected by Windows, so they are ignored.
    Nothing is recorded or stored.
    """

    def __init__(self, on_key, on_mouse):
        self.on_key = on_key      # (vk, is_down) -> True to swallow the key
        self.on_mouse = on_mouse  # (message, x, y) -> None
        self.ok = False
        ready = threading.Event()
        threading.Thread(target=self._run, args=(ready,), daemon=True).start()
        ready.wait(3)

    def _run(self, ready):
        from ctypes import wintypes as w
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, w.WPARAM, w.LPARAM)
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, proc_type, w.HINSTANCE, w.DWORD]
        user32.SetWindowsHookExW.restype = w.HHOOK
        user32.CallNextHookEx.argtypes = [w.HHOOK, ctypes.c_int, w.WPARAM, w.LPARAM]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        kernel32.GetModuleHandleW.argtypes = [w.LPCWSTR]
        kernel32.GetModuleHandleW.restype = w.HMODULE

        class KeyInfo(ctypes.Structure):
            _fields_ = [("vk", w.DWORD), ("scan", w.DWORD), ("flags", w.DWORD),
                        ("time", w.DWORD), ("extra", ctypes.c_size_t)]

        class MouseInfo(ctypes.Structure):
            _fields_ = [("pt", w.POINT), ("data", w.DWORD), ("flags", w.DWORD),
                        ("time", w.DWORD), ("extra", ctypes.c_size_t)]

        def key_proc(code, wparam, lparam):
            if code == 0:
                info = ctypes.cast(lparam, ctypes.POINTER(KeyInfo)).contents
                if not info.flags & 0x10:  # LLKHF_INJECTED
                    if self.on_key(info.vk, wparam in (0x100, 0x104)):
                        return 1
            return user32.CallNextHookEx(None, code, wparam, lparam)

        def mouse_proc(code, wparam, lparam):
            if code == 0:
                info = ctypes.cast(lparam, ctypes.POINTER(MouseInfo)).contents
                if not info.flags & 0x01:  # LLMHF_INJECTED
                    self.on_mouse(wparam, info.pt.x, info.pt.y)
            return user32.CallNextHookEx(None, code, wparam, lparam)

        self._procs = (proc_type(key_proc), proc_type(mouse_proc))  # keep references alive
        module = kernel32.GetModuleHandleW(None)
        key_hook = user32.SetWindowsHookExW(13, self._procs[0], module, 0)    # WH_KEYBOARD_LL
        mouse_hook = user32.SetWindowsHookExW(14, self._procs[1], module, 0)  # WH_MOUSE_LL
        self.ok = bool(key_hook and mouse_hook)
        ready.set()
        msg = w.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass


NEIGHBOR_KEYS = {
    "a": "sqwz", "b": "vghn", "c": "xdfv", "d": "serfcx", "e": "wsdr",
    "f": "drtgvc", "g": "ftyhbv", "h": "gyujbn", "i": "ujko", "j": "huikm",
    "k": "jiol", "l": "kop", "m": "njk", "n": "bhjm", "o": "iklp",
    "p": "ol", "q": "wa", "r": "edfgt", "s": "wedxza", "t": "rfgy",
    "u": "yhij", "v": "cfgb", "w": "qase", "x": "zsdc", "y": "tghu",
    "z": "asx",
}


def send_unicode(text):
    """Type characters as Unicode, whatever the keyboard layout (Windows only).

    pyautogui silently skips anything outside basic ASCII (curly quotes, dashes, accents).
    """
    from ctypes import wintypes as w

    class KeyInput(ctypes.Structure):
        _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD),
                    ("time", w.DWORD), ("extra", ctypes.c_size_t)]

    class MouseInput(ctypes.Structure):  # unused, but gives the union its required size
        _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD), ("flags", w.DWORD),
                    ("time", w.DWORD), ("extra", ctypes.c_size_t)]

    class Union(ctypes.Union):
        _fields_ = [("ki", KeyInput), ("mi", MouseInput)]

    class Input(ctypes.Structure):
        _fields_ = [("type", w.DWORD), ("u", Union)]

    data = text.encode("utf-16-le", "surrogatepass")  # emoji take two code units
    events = []
    for i in range(0, len(data), 2):
        unit = int.from_bytes(data[i:i + 2], "little")
        for flags in (0x0004, 0x0004 | 0x0002):  # KEYEVENTF_UNICODE, then also KEYUP
            events.append(Input(1, Union(ki=KeyInput(0, unit, flags, 0, 0))))  # INPUT_KEYBOARD
    batch = (Input * len(events))(*events)
    _user32.SendInput(len(events), batch, ctypes.sizeof(Input))


def type_char(char):
    if _user32 is None or char.isascii():
        pyautogui.write(char)
    else:
        pyautogui.failSafeCheck()  # keep the screen-corner abort working
        send_unicode(char)


class TyperApp:
    def __init__(self, root):
        self.root = root
        self.root.title(f"Human Typer v{APP_VERSION}")
        self.root.resizable(True, True)

        self.cancel_flag = False
        self.typing_thread = None
        self.target_hwnd = None
        self.updating = False

        # Pause state, shared between the input hooks and the typing thread.
        self.session = False        # a typing run is in progress
        self.paused = False         # needs the pause key to resume
        self.armed = False          # actively typing, so user input should pause
        self.input_pauses = False
        self.mouse_anchor = None
        self.hotkey_down = False
        self.hotkey_vk, self.hotkey_name = self.load_hotkey()
        self.hooks = InputHooks(self.on_key, self.on_mouse) if _user32 is not None else None
        hooks_ok = self.hooks is not None and self.hooks.ok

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

        # Random breaks
        breaks_frame = tk.LabelFrame(root, text="Random breaks (set chance to 0 to turn off)", padx=8, pady=4)
        breaks_frame.pack(fill="x", padx=12, pady=(0, 6))
        for col, heading in enumerate(("Chance (%)", "Shortest (sec)", "Longest (sec)"), start=1):
            tk.Label(breaks_frame, text=heading).grid(row=0, column=col, padx=6)
        self.break_vars = []
        for row, (label, *defaults) in enumerate(BREAK_DEFAULTS, start=1):
            tk.Label(breaks_frame, text=label).grid(row=row, column=0, sticky="w")
            variables = [tk.DoubleVar(value=v) for v in defaults]
            for col, (var, top, step) in enumerate(zip(variables, (100, 600, 600), (1, 0.1, 0.1)), start=1):
                tk.Spinbox(breaks_frame, from_=0, to=top, increment=step, textvariable=var,
                           width=7).grid(row=row, column=col, padx=6, pady=2)
                var.set(defaults[col - 1])  # Spinbox resets the value to from_ when created
            self.break_vars.append(variables)

        # Humanizer option
        self.humanize = tk.BooleanVar(value=False)
        tk.Checkbutton(root, text="Humanize first via cleverhumanizer.ai (30-3000 words)",
                       variable=self.humanize).pack(anchor="w", padx=12)

        self.pause_on_blur = tk.BooleanVar(value=_user32 is not None)
        tk.Checkbutton(root, text="Auto-pause if I click away from the target window",
                       variable=self.pause_on_blur,
                       state="normal" if _user32 is not None else "disabled").pack(anchor="w", padx=12)

        self.pause_on_input = tk.BooleanVar(value=hooks_ok)
        tk.Checkbutton(root, text="Auto-pause if I use the keyboard or mouse",
                       variable=self.pause_on_input,
                       state="normal" if hooks_ok else "disabled").pack(anchor="w", padx=12)

        self.hotkey_btn = tk.Button(root, text=f"Pause / resume key: {self.hotkey_name}  (change)",
                                    command=self.capture_hotkey, state="normal" if hooks_ok else "disabled")
        self.hotkey_btn.pack(anchor="w", padx=12, pady=(6, 0))
        self.hotkey_btn.bind("<KeyPress>", self.on_capture)
        self.capturing = False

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
                             "Press the pause key to pause or resume. Cancel stops completely.",
                 fg="gray", justify="left").pack(anchor="w", padx=12, pady=(10, 0))

        # Size to fit everything, since display scaling changes how much room it needs.
        root.update_idletasks()
        width = max(520, breaks_frame.winfo_reqwidth() + 40)
        height = min(root.winfo_reqheight() + 10, root.winfo_screenheight() - 100)
        root.geometry(f"{width}x{height}")
        root.minsize(width - 40, min(560, height))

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

    # ---------- pause key ----------
    def load_hotkey(self):
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as f:
                data = json.load(f)
            return int(data["hotkey_vk"]), str(data["hotkey_name"])
        except (OSError, ValueError, KeyError, TypeError):
            return DEFAULT_HOTKEY

    def save_hotkey(self):
        try:
            os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump({"hotkey_vk": self.hotkey_vk, "hotkey_name": self.hotkey_name}, f)
        except OSError:
            pass  # the key still works for this session

    def capture_hotkey(self):
        if self.session:
            return
        self.capturing = True
        self.hotkey_btn.config(text="Press a key... (Esc to cancel)")
        self.hotkey_btn.focus_set()

    def on_capture(self, event):
        if not self.capturing:
            return None
        if event.keysym.startswith(("Shift", "Control", "Alt", "Win", "Super", "Meta")):
            return "break"
        if event.keysym != "Escape":
            self.hotkey_vk, self.hotkey_name = event.keycode, event.keysym
            self.save_hotkey()
        self.capturing = False
        self.hotkey_btn.config(text=f"Pause / resume key: {self.hotkey_name}  (change)")
        return "break"

    # ---------- input hooks (called on the hook thread: set flags only) ----------
    def on_key(self, vk, is_down):
        if not self.session:
            return False
        if vk == self.hotkey_vk:
            if is_down and not self.hotkey_down:
                self.paused = not self.paused
                self.armed = False
            self.hotkey_down = is_down
            return True  # don't let the pause key reach the document
        if is_down:
            self.pause_from_input()
        return False

    def on_mouse(self, message, x, y):
        if not (self.session and self.armed):
            return
        if message == 0x200:  # mouse move: ignore small bumps
            if self.mouse_anchor is None:
                self.mouse_anchor = (x, y)
            ax, ay = self.mouse_anchor
            if max(abs(x - ax), abs(y - ay)) <= MOUSE_MOVE_TOLERANCE:
                return
        self.pause_from_input()

    def pause_from_input(self):
        if self.armed and self.input_pauses:
            self.paused = True
            self.armed = False

    # ---------- focus tracking ----------
    def own_hwnd(self):
        return _user32.GetAncestor(self.root.winfo_id(), 2)  # GA_ROOT

    def target_focused(self):
        if _user32 is None or self.target_hwnd is None:
            return True
        current = _user32.GetForegroundWindow()
        if self.pause_on_blur.get():
            return current == self.target_hwnd
        return current not in (0, self.own_hwnd())  # never type into this app

    def wait_for_target(self, i, total):
        """Block while paused or unfocused. Returns False if cancelled."""
        while not self.cancel_flag:
            if self.paused:
                message = f"PAUSED at {i}/{total} - press {self.hotkey_name} to resume"
            elif not self.target_focused():
                message = f"PAUSED at {i}/{total} - click back into your document"
            elif self.armed:
                return True
            else:
                self.status_var.set("Resuming...")
                time.sleep(1.0)  # grace period so you can settle the cursor
                if not self.paused and self.target_focused():
                    self.mouse_anchor = None
                    self.armed = True
                    return True
                continue
            self.armed = False
            self.status_var.set(message)
            time.sleep(0.1)
        return False

    def char_delay(self):
        wpm = random.uniform(self.wpm_min.get(), self.wpm_max.get())
        cps = (wpm * 5) / 60
        base = 1 / cps
        jitter = random.gauss(0, base * 0.25)
        return max(0.02, base + jitter)

    def break_duration(self, char):
        """Occasionally return a 'thinking' break (seconds) to take after char, else 0."""
        if char in ".!?\n":
            chance, low, high = self.breaks[0]
        elif char == " ":
            chance, low, high = self.breaks[1]
        else:
            return 0.0
        if random.random() * 100 < chance:
            return random.uniform(low, high)
        return 0.0

    def read_breaks(self):
        """Return the break settings as (chance, low, high) rows, or None if one isn't a number."""
        try:
            rows = [[max(0.0, v.get()) for v in variables] for variables in self.break_vars]
        except tk.TclError:
            return None
        return [(chance, min(a, b), max(a, b)) for chance, a, b in rows]

    def interruptible_sleep(self, seconds):
        """Sleep, but cut it short on cancel or pause."""
        end = time.monotonic() + seconds
        while not (self.cancel_flag or self.paused):
            remaining = end - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(0.05, remaining))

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

        self.breaks = self.read_breaks()
        if self.breaks is None:
            messagebox.showwarning("Check break settings", "The random break settings must all be numbers.")
            return

        self.cancel_flag = False
        self.paused = self.armed = self.hotkey_down = False
        self.capturing = False
        self.hotkey_btn.config(text=f"Pause / resume key: {self.hotkey_name}  (change)", state="disabled")
        self.input_pauses = self.pause_on_input.get()
        self.session = True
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
        try:
            self._type_session(text, use_humanizer)
        except pyautogui.FailSafeException:
            self.finish("Stopped: mouse was in a screen corner.")

    def _type_session(self, text, use_humanizer):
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
        if _user32 is not None:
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
            type_char(char)
            self.progress["value"] = i + 1
            self.status_var.set(f"Typing... {i + 1}/{total}")
            if i + 1 < total:  # no break after the last character
                self.interruptible_sleep(self.break_duration(char))
            time.sleep(self.char_delay())

        self.finish(f"Done! {total} characters typed.")

    def finish(self, message):
        self.status_var.set(message)
        self.target_hwnd = None
        self.session = self.armed = self.paused = False
        if self.hooks is not None and self.hooks.ok:
            self.hotkey_btn.config(state="normal")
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
