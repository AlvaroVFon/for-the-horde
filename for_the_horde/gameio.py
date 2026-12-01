"""Capa de sistema: encontrar la ventana de WoW, capturar pantalla y clicar.

Todo lo específico de Windows vive aquí. En macOS/Linux la app arranca en
modo simulación: la interfaz funciona, pero no mueve el ratón ni escribe.
"""

from __future__ import annotations

import ctypes
import os
import sys
import time
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import numpy as np

IS_WINDOWS = sys.platform == "win32"

# Nombres de ejecutable que consideramos "el juego".
GAME_EXES = ("wow.exe", "wowclassic.exe", "wow-64.exe", "wow_t.exe", "wowclassic_t.exe")
GAME_TITLE_HINTS = ("world of warcraft",)

VK_F8 = 0x77  # parada de emergencia
VK_F2 = 0x71  # capturar punto en la calibración
VK_ESCAPE = 0x1B
VK_RETURN = 0x0D
VK_CONTROL = 0x11
VK_A = 0x41

# Failsafe: si el cursor acaba en la esquina superior izquierda, paramos.
FAILSAFE_BOX = 8


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.left + self.width and self.top <= y < self.top + self.height

    @property
    def center(self) -> tuple[int, int]:
        return self.left + self.width // 2, self.top + self.height // 2


@dataclass(frozen=True)
class FoundWindow:
    hwnd: int
    title: str
    exe: str
    rect: Rect


@runtime_checkable
class GameIO(Protocol):
    """Interfaz que usa el motor de automatización (y los tests falsifican)."""

    def attach(self) -> FoundWindow: ...

    def focus(self) -> None: ...

    def client_rect(self) -> Rect: ...

    def screenshot(self) -> np.ndarray: ...

    def click(self, x: int, y: int) -> None: ...

    def type_text(self, text: str) -> None: ...

    def hotkey(self, *keys: str) -> None: ...

    def sleep(self, seconds: float) -> None: ...

    def stop_requested(self) -> bool: ...

    def cursor(self) -> tuple[int, int]: ...


# --------------------------------------------------------------------------
# Captura de pantalla (multiplataforma, vía mss)
# --------------------------------------------------------------------------


def grab(rect: Rect) -> np.ndarray:
    """Captura un rectángulo de pantalla y devuelve RGB uint8 (alto, ancho, 3)."""
    import mss  # import perezoso: la app de UI no lo necesita hasta capturar

    with mss.mss() as sct:
        shot = sct.grab({"left": rect.left, "top": rect.top, "width": rect.width, "height": rect.height})
        arr = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(shot.height, shot.width, 4)
        return np.ascontiguousarray(arr[..., [2, 1, 0]])


def grab_full() -> tuple[np.ndarray, Rect]:
    """Captura el escritorio virtual completo (para la calibración)."""
    import mss

    with mss.mss() as sct:
        mon = sct.monitors[0]
        shot = sct.grab(mon)
        arr = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(shot.height, shot.width, 4)
        rect = Rect(int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"]))
        return np.ascontiguousarray(arr[..., [2, 1, 0]]), rect


@dataclass
class Capture:
    patch: np.ndarray
    center: tuple[int, int]  # coordenadas de pantalla
    size: tuple[int, int]


def take_patch(
    full: np.ndarray, full_rect: Rect, cursor: tuple[int, int], size: tuple[int, int]
) -> Capture | None:
    """Recorta un parche centrado en el cursor, dentro de la captura completa."""
    x, y = cursor
    w, h = size
    ix0 = int(x - w // 2 - full_rect.left)
    iy0 = int(y - h // 2 - full_rect.top)
    ix1, iy1 = ix0 + w, iy0 + h
    H, W = full.shape[:2]
    ix0c, iy0c = max(0, ix0), max(0, iy0)
    ix1c, iy1c = min(W, ix1), min(H, iy1)
    if ix1c - ix0c < 8 or iy1c - iy0c < 8:
        return None
    patch = np.ascontiguousarray(full[iy0c:iy1c, ix0c:ix1c])
    cx = full_rect.left + (ix0c + ix1c) / 2.0
    cy = full_rect.top + (iy0c + iy1c) / 2.0
    return Capture(patch=patch, center=(int(round(cx)), int(round(cy))), size=patch.shape[1::-1])


# --------------------------------------------------------------------------
# Utilidades de ventana (plataforma)
# --------------------------------------------------------------------------


def set_dpi_aware() -> None:
    """Coherencia entre coordenadas del ratón, GetClientRect y mss."""
    if not IS_WINDOWS or os.environ.get("FOR_THE_HORDE_DPI_AWARE") == "0":
        return
    try:
        # PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


if IS_WINDOWS:  # pragma: no cover - solo se ejecuta en Windows
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    _user32.SendInput.restype = wintypes.UINT
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    _ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", _ULONG_PTR),
        ]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", _ULONG_PTR),
        ]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]

    class _INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    _INPUT_MOUSE = 0
    _INPUT_KEYBOARD = 1
    _KEYEVENTF_KEYUP = 0x0002
    _KEYEVENTF_UNICODE = 0x0004
    _MOUSEEVENTF_LEFTDOWN = 0x0002
    _MOUSEEVENTF_LEFTUP = 0x0004
    _SW_RESTORE = 9

    def _send_inputs(inputs: list[_INPUT]) -> None:
        n = len(inputs)
        arr = (_INPUT * n)(*inputs)
        _user32.SendInput(n, ctypes.byref(arr), ctypes.sizeof(_INPUT))

    def _key(vk: int, up: bool = False) -> _INPUT:
        flags = _KEYEVENTF_KEYUP if up else 0
        return _INPUT(type=_INPUT_KEYBOARD, ki=_KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0))

    def _mouse(flags: int) -> _INPUT:
        return _INPUT(type=_INPUT_MOUSE, mi=_MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=0))

    def _process_exe(pid: int) -> str:
        handle = _kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value).lower()
        finally:
            _kernel32.CloseHandle(handle)
        return ""

    def _client_rect(hwnd: int) -> Rect:
        rc = wintypes.RECT()
        if not _user32.GetClientRect(hwnd, ctypes.byref(rc)):
            return Rect(0, 0, 0, 0)
        pt = wintypes.POINT(0, 0)
        _user32.ClientToScreen(hwnd, ctypes.byref(pt))
        return Rect(int(pt.x), int(pt.y), int(rc.right - rc.left), int(rc.bottom - rc.top))

    def _window_title(hwnd: int) -> str:
        length = _user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value


def find_game_window(enabled: bool = True) -> FoundWindow | None:
    """Busca la ventana del juego. En modo simulación devuelve una falsa."""
    if not IS_WINDOWS:  # pragma: no cover
        if not enabled:
            return None
        return FoundWindow(hwnd=0, title="World of Warcraft", exe="wow.exe", rect=Rect(0, 0, 1280, 720))

    found: list[FoundWindow] = []

    def callback(hwnd, _lparam):  # pragma: no cover - Windows
        if not _user32.IsWindowVisible(hwnd):
            return True
        title = _window_title(hwnd)
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe = _process_exe(pid.value)
        if exe in GAME_EXES or any(h in title.lower() for h in GAME_TITLE_HINTS):
            rect = _client_rect(hwnd)
            if rect.width > 200 and rect.height > 200:
                found.append(FoundWindow(hwnd=int(hwnd), title=title, exe=exe, rect=rect))
        return True

    _user32.EnumWindows(_WNDENUMPROC(callback), 0)
    if not found:
        return None
    # Preferimos la ventana más grande (suele ser la del juego).
    return max(found, key=lambda w: w.rect.width * w.rect.height)


# --------------------------------------------------------------------------
# Implementación Windows
# --------------------------------------------------------------------------


class WindowsGameIO:
    """Control real del juego. Solo funciona en Windows."""

    def __init__(self) -> None:
        if not IS_WINDOWS:
            raise RuntimeError("El control del juego solo está disponible en Windows.")
        self.window: FoundWindow | None = None
        self._last_stop_poll = 0.0

    # -- ventana -----------------------------------------------------------
    def attach(self) -> FoundWindow:
        window = find_game_window()
        if window is None:
            raise RuntimeError(
                "No encuentro la ventana de WoW. Abre el juego en modo ventana o "
                "ventana completa y déjalo en la pantalla de personajes."
            )
        self.window = window
        return window

    def client_rect(self) -> Rect:
        if self.window is None:
            self.attach()
        assert self.window is not None
        rect = _client_rect(self.window.hwnd)
        if rect.width < 200 or rect.height < 200:
            raise RuntimeError("La ventana de WoW está minimizada o demasiado pequeña.")
        self.window = FoundWindow(self.window.hwnd, self.window.title, self.window.exe, rect)
        return rect

    def focus(self) -> None:
        if self.window is None:
            self.attach()
        assert self.window is not None
        hwnd = self.window.hwnd
        for _ in range(3):
            if _user32.GetForegroundWindow() == hwnd:
                return
            # Solo restauramos si de verdad está minimizada. Llamar a
            # SW_RESTORE sobre una ventana maximizada (pantalla completa
            # ventana) la des-maximiza y cambia el tamaño/resolución del juego.
            if _user32.IsIconic(hwnd):
                _user32.ShowWindow(hwnd, _SW_RESTORE)
            target_tid = _user32.GetWindowThreadProcessId(hwnd, None)
            my_tid = _kernel32.GetCurrentThreadId()
            attached = False
            if target_tid and target_tid != my_tid:
                attached = bool(_user32.AttachThreadInput(my_tid, target_tid, True))
            try:
                _user32.SetForegroundWindow(hwnd)
            finally:
                if attached:
                    _user32.AttachThreadInput(my_tid, target_tid, False)
            time.sleep(0.2)
        if _user32.GetForegroundWindow() != hwnd:
            raise RuntimeError(
                "No consigo poner la ventana de WoW en primer plano. Haz clic dentro del juego "
                "y vuelve a pulsar Iniciar (no clicaría a ciegas en otra ventana)."
            )

    # -- acciones ----------------------------------------------------------
    def screenshot(self) -> np.ndarray:
        return grab(self.client_rect())

    def click(self, x: int, y: int) -> None:
        _user32.SetCursorPos(int(x), int(y))
        time.sleep(0.02)
        _send_inputs([_mouse(_MOUSEEVENTF_LEFTDOWN), _mouse(_MOUSEEVENTF_LEFTUP)])

    def type_text(self, text: str) -> None:
        for ch in text:
            code = ord(ch)
            if code > 0xFFFF:  # fuera del BMP: no hace falta para nombres
                continue
            _send_inputs(
                [
                    _INPUT(type=_INPUT_KEYBOARD, ki=_KEYBDINPUT(0, code, _KEYEVENTF_UNICODE, 0, 0)),
                    _INPUT(type=_INPUT_KEYBOARD, ki=_KEYBDINPUT(0, code, _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP, 0, 0)),
                ]
            )
            time.sleep(0.02)

    def hotkey(self, *keys: str) -> None:
        vk = {
            "ctrl": VK_CONTROL,
            "control": VK_CONTROL,
            "a": VK_A,
            "escape": VK_ESCAPE,
            "esc": VK_ESCAPE,
            "enter": VK_RETURN,
            "return": VK_RETURN,
        }
        codes = [vk[k.lower()] for k in keys if k.lower() in vk]
        for code in codes:
            _user32.SendInput(1, ctypes.byref(_key(code)), ctypes.sizeof(_INPUT))
        for code in reversed(codes):
            _user32.SendInput(1, ctypes.byref(_key(code, up=True)), ctypes.sizeof(_INPUT))
        time.sleep(0.05)

    def sleep(self, seconds: float) -> None:
        end = time.monotonic() + max(0.0, seconds)
        while time.monotonic() < end:
            time.sleep(min(0.05, end - time.monotonic()))

    def stop_requested(self) -> bool:
        if _user32.GetAsyncKeyState(VK_F8) & 0x8000:
            return True
        x, y = self.cursor()
        return x <= FAILSAFE_BOX and y <= FAILSAFE_BOX

    def cursor(self) -> tuple[int, int]:
        pt = wintypes.POINT()
        _user32.GetCursorPos(ctypes.byref(pt))
        return int(pt.x), int(pt.y)


# --------------------------------------------------------------------------
# Simulación (macOS / Linux / --dry-run)
# --------------------------------------------------------------------------


class DryRunGameIO:
    """No toca el ratón: registra lo que haría. Sirve para probar la interfaz."""

    def __init__(self) -> None:
        self.actions: list[str] = []
        self.window = FoundWindow(hwnd=0, title="World of Warcraft (simulado)", exe="wow.exe", rect=Rect(0, 0, 1280, 720))

    def attach(self) -> FoundWindow:
        return self.window

    def client_rect(self) -> Rect:
        return self.window.rect

    def focus(self) -> None:
        self.actions.append("focus")

    def screenshot(self) -> np.ndarray:
        return np.zeros((self.window.rect.height, self.window.rect.width, 3), dtype=np.uint8)

    def click(self, x: int, y: int) -> None:
        self.actions.append(f"click {x},{y}")

    def type_text(self, text: str) -> None:
        self.actions.append(f"type {text}")

    def hotkey(self, *keys: str) -> None:
        self.actions.append("hotkey " + "+".join(keys))

    def sleep(self, seconds: float) -> None:
        time.sleep(min(seconds, 0.05))

    def stop_requested(self) -> bool:
        return False

    def cursor(self) -> tuple[int, int]:
        return 0, 0


def create_game_io(dry_run: bool = False) -> GameIO:
    if dry_run or not IS_WINDOWS:
        return DryRunGameIO()
    return WindowsGameIO()
