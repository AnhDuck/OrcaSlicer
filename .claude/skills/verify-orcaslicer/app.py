#!/usr/bin/env python3
"""Start, check and stop one OrcaSlicer window for verification. Nothing stays running but the app itself.

  app.py launch NAME PROGRAM [PROJECT.3mf]   start PROGRAM (orca-slicer.exe) with a data folder of its own, print pid and window
  app.py doctor NAME                         is it the instance started here, alive, answering, and which build
  app.py controls NAME                       every visible control with a text: window, text, on or off
  app.py click NAME TEXT [WINDOW]            left click on the control with that text, once it is enabled (WINDOW: title of its window).
                                             "<TEXT" clicks the arrow on the left of that button, which opens its menu
  app.py wait NAME TEXT on|off|gone [SECONDS]   until that control is enabled, disabled or not there
  app.py enter NAME OLD NEW                  type NEW into the field that shows OLD
  app.py save NAME PATH                      type PATH into the open file dialog and confirm
  app.py shot NAME FILE.png [WINDOW]         picture of a window into the evidence folder, also when it is covered; the 3D view is grey in it
  app.py view NAME FILE.png                  picture of the 3D view or the preview, which the app draws for it
  app.py stop NAME [Yes|No]                  close that instance, delete its data folder; the evidence stays.
                                             Yes saves a changed project first and keeps it as saved.3mf in the evidence

State is in FAST_WORK/verify/NAME, evidence in FAST_WORK/verify/evidence/NAME (FAST_WORK: default the folder that holds the clone).
"""
import ctypes
import ctypes.wintypes as wt
import hashlib
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools" / "mcp"))
import fast_limits
import orca_mcp

REPO = Path(__file__).resolve().parents[3]
ROOT = Path(os.environ.get("FAST_WORK", REPO.parent)) / "verify"
user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
kernel32.OpenProcess.restype = wt.HANDLE

# What the setup wizard would have written. Stealth mode keeps the app off the network and away from any account.
SETTINGS = {
    "header": "OrcaSlicer",
    "app": {"version": "2.5.4", "language": "en_US", "region": "North America", "stealth_mode": True, "single_instance": False,
            "show_splash_screen": False, "show_daily_tips": False, "show_hints": False, "show_home_page": False, "default_page": "1",
            "check_stable_update_only": True, "sync_user_preset": False, "sync_system_preset": False, "installed_networking": False,
            "privacy_version": "00.00.00.00", "associate_3mf": False, "associate_stl": False, "backup_switch": False},
    "firstguide": {"finish": "1", "privacyuse": False},
    "models": [{"vendor": "BBL", "model": "Bambu Lab P1S", "nozzle_diameter": "0.4"}],
    "filaments": ["Bambu PLA Basic @BBL P1S 0.4 nozzle", "Generic PLA @BBL P1S 0.4 nozzle"],
    "presets": {"machine": "Bambu Lab P1S 0.4 nozzle", "process": "0.20mm Standard @BBL X1C"},
}


def windows(pid):
    """The visible windows of the process: (handle, class, title, area)."""
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(window, _):
        owner = wt.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(window):
            title, kind, box = ctypes.create_unicode_buffer(300), ctypes.create_unicode_buffer(100), wt.RECT()
            user32.GetWindowTextW(window, title, 300)
            user32.GetClassNameW(window, kind, 100)
            user32.GetWindowRect(window, ctypes.byref(box))
            found.append((window, kind.value, title.value, (box.right - box.left) * (box.bottom - box.top)))
        return True

    user32.EnumWindows(visit, 0)
    return found


def created(pid):
    """When the process started, or None. With the pid it tells our process from a later one with the same number."""
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        code, times = wt.DWORD(), [wt.FILETIME() for _ in range(4)]
        kernel32.GetExitCodeProcess(wt.HANDLE(handle), ctypes.byref(code))
        kernel32.GetProcessTimes(wt.HANDLE(handle), *[ctypes.byref(t) for t in times])
        return (times[0].dwHighDateTime << 32 | times[0].dwLowDateTime) if code.value == 259 else None
    finally:
        kernel32.CloseHandle(wt.HANDLE(handle))


def answers(window):
    result = ctypes.c_size_t()
    return bool(user32.SendMessageTimeoutW(wt.HWND(window), 0, 0, 0, 2, 2000, ctypes.byref(result)))


def main_window(pid):
    large = [w for w in windows(pid) if w[1].startswith("wxWindow") and w[3] > 300000]
    return max(large, key=lambda w: w[3], default=None)


def state(name):
    file = ROOT / name / "state.json"
    if not file.exists():
        sys.exit(f"{name}: not started here")
    return json.loads(file.read_text())


def launch(name, program, project=None):
    folder = ROOT / name
    if folder.exists():
        sys.exit(f"{name}: already started. Run: app.py stop {name}")
    data = folder / "data"
    data.mkdir(parents=True)
    (ROOT / "evidence" / name).mkdir(parents=True, exist_ok=True)
    (data / "OrcaSlicer.conf").write_text(json.dumps(SETTINGS, indent=1))
    program = Path(program).resolve()
    if project:  # A copy, because the app writes next to the project it has open.
        project = shutil.copy2(project, folder)
    show = subprocess.STARTUPINFO()
    show.dwFlags, show.wShowWindow = subprocess.STARTF_USESHOWWINDOW, 4  # Without taking the focus.
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    token = secrets.token_hex(32)  # For the app's own control server, which only this computer reaches.
    began = time.monotonic()
    fast_limits.apply()
    process = subprocess.Popen([str(program), "--datadir", str(data), "--mcp", "--mcp-port", str(port), *([str(project)] if project else [])],
                               cwd=folder, env={**os.environ, "ORCA_MCP_TOKEN": token}, startupinfo=show, stdin=subprocess.DEVNULL, stdout=open(folder / "output.txt", "wb"), stderr=subprocess.STDOUT,
                               creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    (folder / "state.json").write_text(json.dumps({"pid": process.pid, "created": created(process.pid), "program": str(program),
                                                   "port": port, "token": token}))
    settled = 0
    while time.monotonic() - began < 90:
        if process.poll() is not None:
            sys.exit(f"{name}: ended with code {process.returncode}, see {folder / 'output.txt'}")
        window = main_window(process.pid)
        dialogs = [w[2] for w in windows(process.pid) if window and w[0] != window[0] and w[2]]
        # The window has its title once it is built. A question over it (for instance "Modified G-code") waits for the user.
        if window and window[2] and (not dialogs or dialogs != ["Loading..."]) and answers(window[0]):
            settled += 1
        else:
            settled = 0
        if settled == 3:
            print(json.dumps({"pid": process.pid, "window_id": window[0], "title": window[2], "dialogs": dialogs,
                              "seconds": round(time.monotonic() - began, 2), "evidence": str(ROOT / "evidence" / name)}))
            return
        time.sleep(0.2)
    sys.exit(f"{name}: no main window after 90 s; windows: {windows(process.pid)}")


def doctor(name):
    known = state(name)
    alive = created(known["pid"]) == known["created"]
    window = main_window(known["pid"]) if alive else None
    library = Path(known["program"]).with_name("OrcaSlicer.dll")
    report = {"alive": alive, "answers": bool(window and answers(window[0])), "pid": known["pid"], "window_id": window and window[0],
              "title": window and window[2], "other_windows": [w[2] for w in windows(known["pid"]) if window and w[0] != window[0] and w[2]] if alive else [],
              "program": known["program"], "build": hashlib.sha256(library.read_bytes()).hexdigest()[:16]}
    print(json.dumps(report))
    return 0 if report["alive"] and report["answers"] else 1


def our_pid(name):
    known = state(name)
    if created(known["pid"]) != known["created"]:
        sys.exit(f"{name}: not running any more")
    return known["pid"]


def text_of(window):
    text, size = ctypes.create_unicode_buffer(500), ctypes.c_size_t()
    user32.SendMessageTimeoutW(wt.HWND(window), 0xD, ctypes.c_size_t(500), text, 2, 1000, ctypes.byref(size))
    return text.value


def children(window):
    """The visible controls inside a window, at any depth: (handle, text, enabled)."""
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(child, _):
        if user32.IsWindowVisible(child):
            found.append(child)
        return True

    user32.EnumChildWindows(wt.HWND(window), visit, 0)
    # A question over a window switches that whole window off, though its controls still look enabled.
    usable = bool(user32.IsWindowEnabled(wt.HWND(window)))
    return [(c, text_of(c), usable and bool(user32.IsWindowEnabled(wt.HWND(c)))) for c in found]


def find(pid, text, title=None):
    for window in windows(pid):
        if title is None or title in window[2]:
            for child in children(window[0]):
                if child[1].replace("&", "") == text:
                    return child
    return None


def controls(name):
    for window in windows(our_pid(name)):
        for child in children(window[0]):
            if child[1].strip() and child[1] not in ("panel", "control"):
                print(f"{window[2]!r}\t{child[1]!r}\t{'on' if child[2] else 'off'}")


def wait(name, text, wanted, seconds="60", title=None):
    pid, began = our_pid(name), time.monotonic()
    while time.monotonic() - began < float(seconds):
        child = find(pid, text, title)
        if (child is None) if wanted == "gone" else (child is not None and child[2] == (wanted == "on")):
            print(f"{text!r} {wanted} after {time.monotonic() - began:.2f} s")
            return child
        time.sleep(0.05)
        our_pid(name)
    sys.exit(f"{name}: {text!r} not {wanted} after {seconds} s; windows: {[w[2] for w in windows(pid)]}")


def left_of(control):
    """The control next to this one on its left. The arrow of a split button has no text of its own."""
    def place(window):
        box = wt.RECT()
        user32.GetWindowRect(wt.HWND(window), ctypes.byref(box))
        return box
    here = place(control)
    beside = [c for c in children(user32.GetAncestor(wt.HWND(control), 2))
              if place(c[0]).right <= here.left + 4 and place(c[0]).top < here.bottom and place(c[0]).bottom > here.top]
    return max(beside, key=lambda c: (place(c[0]).right, place(c[0]).left))


def click(name, text, title=None):
    arrow, text = text.startswith("<"), text.removeprefix("<")
    child = wait(name, text, "on", "8", title)
    press(left_of(child[0]) if arrow else child)


def press(child):
    box = wt.RECT()
    user32.GetClientRect(wt.HWND(child[0]), ctypes.byref(box))
    place = (box.bottom // 2) << 16 | (box.right // 2)
    for message, buttons in ((0x200, 0), (0x201, 1), (0x202, 0)):  # Move, button down, button up, as the mouse sends them.
        user32.PostMessageW(wt.HWND(child[0]), message, buttons, place)


def keys(field, text):
    """Type over what the field holds. The app and the file dialog only notice typing, not a text that is set."""
    user32.SendMessageW(wt.HWND(field), 0xB1, 0, -1)
    for key in text:
        user32.PostMessageW(wt.HWND(field), 0x102, ord(key), 1)
    until = time.monotonic() + 5
    while text_of(field) != text and time.monotonic() < until:
        time.sleep(0.05)


def enter(name, old, new):
    """Replace the text in the field that shows old, key by key, and press Enter."""
    field = wait(name, old, "on", "20")[0]
    user32.PostMessageW(wt.HWND(field), 0x201, 1, 0x50005)
    user32.PostMessageW(wt.HWND(field), 0x202, 0, 0x50005)
    time.sleep(0.2)
    keys(field, new)
    user32.PostMessageW(wt.HWND(field), 0x100, 0xD, 1)
    user32.PostMessageW(wt.HWND(field), 0x102, 0xD, 1)
    user32.PostMessageW(wt.HWND(field), 0x101, 0xD, 1)
    wait(name, new, "on", "5")


def save(name, path):
    pid, target = our_pid(name), Path(path).resolve()
    until = time.monotonic() + 8
    while time.monotonic() < until:
        for window in windows(pid):
            if window[1] == "#32770":
                # The dialog also has a search and an address field. The file name field
                # has the number 1001, the button that confirms 1.
                fields = []

                @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
                def visit(child, _):
                    kind = ctypes.create_unicode_buffer(100)
                    user32.GetClassNameW(child, kind, 100)
                    if kind.value == "Edit" and user32.IsWindowVisible(child) and user32.GetDlgCtrlID(wt.HWND(child)) == 1001:
                        fields.append(child)
                    return True

                user32.EnumChildWindows(wt.HWND(window[0]), visit, 0)
                button = user32.GetDlgItem(wt.HWND(window[0]), 1)
                if fields and button:
                    time.sleep(0.5)
                    keys(fields[0], str(target))
                    user32.PostMessageW(wt.HWND(button), 0xF5, 0, 0)
                    written = time.monotonic() + 5
                    while not target.exists() and time.monotonic() < written:
                        time.sleep(0.1)
                    print(f"{target}: {target.stat().st_size if target.exists() else 'NOT WRITTEN'}")
                    return 0 if target.exists() else 1
        time.sleep(0.2)
    sys.exit(f"{name}: no file dialog; windows: {[w[2] for w in windows(pid)]}")


def shot(name, file, title=None):
    pid = our_pid(name)
    window = next((w for w in windows(pid) if title and title in w[2]), None) or main_window(pid)
    gdi, box = ctypes.WinDLL("gdi32"), wt.RECT()
    for function in (user32.GetWindowDC, gdi.CreateCompatibleDC, gdi.CreateCompatibleBitmap, gdi.SelectObject):
        function.restype = ctypes.c_void_p
    user32.GetWindowRect(wt.HWND(window[0]), ctypes.byref(box))
    width, height = box.right - box.left, box.bottom - box.top
    screen = ctypes.c_void_p(user32.GetWindowDC(wt.HWND(window[0])))
    memory = ctypes.c_void_p(gdi.CreateCompatibleDC(screen))
    bitmap = ctypes.c_void_p(gdi.CreateCompatibleBitmap(screen, width, height))
    gdi.SelectObject(memory, bitmap)
    user32.PrintWindow(wt.HWND(window[0]), memory, 2)
    header = ctypes.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0), 64)
    pixels = ctypes.create_string_buffer(width * height * 4)
    gdi.GetDIBits(memory, bitmap, 0, height, pixels, header, 0)
    gdi.DeleteObject(bitmap)
    gdi.DeleteDC(memory)
    user32.ReleaseDC(wt.HWND(window[0]), screen)
    raw = bytearray(width * height * 3)
    raw[0::3], raw[1::3], raw[2::3] = pixels.raw[2::4], pixels.raw[1::4], pixels.raw[0::4]
    rows = b"".join(b"\0" + raw[y * width * 3:(y + 1) * width * 3] for y in range(height))
    parts = ((b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)), (b"IDAT", zlib.compress(rows, 6)), (b"IEND", b""))
    target = ROOT / "evidence" / name / file
    target.write_bytes(b"\x89PNG\r\n\x1a\n" + b"".join(
        struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d)) for k, d in parts))
    print(target)


def clear_of_mouse(pid):
    """Moves the window from under the pointer, which would highlight what it is over, and tells its controls so."""
    window, box, pointer = main_window(pid)[0], wt.RECT(), wt.POINT()
    user32.GetWindowRect(wt.HWND(window), ctypes.byref(box))
    user32.GetCursorPos(ctypes.byref(pointer))
    width = box.right - box.left
    if box.left <= pointer.x < box.right and box.top <= pointer.y < box.bottom:
        # To the side with more room. A part of it may be off the screen, which it draws all the same.
        left = pointer.x + 1 if pointer.x < user32.GetSystemMetrics(0) // 2 else pointer.x - width
        user32.SetWindowPos(wt.HWND(window), None, left, box.top, 0, 0, 0x0001 | 0x0004 | 0x0010)
    for child in children(window):
        user32.PostMessageW(wt.HWND(child[0]), 0x0200, 0, 1 << 16 | 1)
    time.sleep(0.3)


def view(name, file):
    our_pid(name)
    known = state(name)
    _, pictures = orca_mcp.OrcaMcp(port=known["port"], token=known["token"]).images("window_screenshot", target="canvas", max_dim=2000)
    target = ROOT / "evidence" / name / file
    target.write_bytes(pictures[0])
    print(target)


def stop(name, answer="No"):
    known = state(name)
    ending = "had already ended"
    if created(known["pid"]) == known["created"]:
        process = wt.HANDLE(kernel32.OpenProcess(0x1000, False, known["pid"]))
        window = main_window(known["pid"])
        if window:
            user32.PostMessageW(wt.HWND(window[0]), 0x10, 0, 0)
        until = time.monotonic() + 15
        while created(known["pid"]) == known["created"] and time.monotonic() < until:
            for title, text in (("Orca Slicer - Save", answer), ("Closing application", "Discard")):
                button = find(known["pid"], text, title)
                if button and button[2]:
                    press(button)
                    time.sleep(0.5)
            time.sleep(0.1)
        if created(known["pid"]) == known["created"]:  # Another question is open, or it hangs.
            handle = kernel32.OpenProcess(1, False, known["pid"])
            kernel32.TerminateProcess(wt.HANDLE(handle), 1)
            kernel32.CloseHandle(wt.HANDLE(handle))
            time.sleep(1)
        code = wt.DWORD()
        kernel32.GetExitCodeProcess(process, ctypes.byref(code))
        kernel32.CloseHandle(process)
        ending = "closed" if code.value == 0 else f"ended with exit code {code.value:#x}"
    if answer == "Yes":
        for project in (ROOT / name).glob("*.3mf"):
            shutil.copy2(project, ROOT / "evidence" / name / "saved.3mf")
    for attempt in range(20):  # Windows lets go of the files a moment after the process has ended.
        shutil.rmtree(ROOT / name, ignore_errors=attempt < 19)
        if not (ROOT / name).exists():
            break
        time.sleep(0.2)
    print(f"{name}: {ending}; evidence: {ROOT / 'evidence' / name}")
    return ending


if __name__ == "__main__":
    user32.SetProcessDPIAware()
    jobs = {"launch": launch, "doctor": doctor, "controls": controls, "click": click, "wait": wait, "enter": enter, "save": save, "shot": shot, "view": view, "stop": stop}
    if len(sys.argv) < 3 or sys.argv[1] not in jobs:
        sys.exit(__doc__)
    outcome = jobs[sys.argv[1]](*sys.argv[2:])
    sys.exit(outcome if isinstance(outcome, int) else 0)
