"""Asistente de calibración.

La idea es la misma que usa la app original: el usuario coloca el ratón una
vez sobre cada botón y pulsa F2. Guardamos un recorte pequeño y su posición
relativa dentro de la ventana del juego, de modo que luego se pueda volver a
encontrar aunque la ventana se mueva o cambie de tamaño.

No hace falta escribir coordenadas a mano ni saber la resolución.
"""

from __future__ import annotations

import time
import tkinter as tk
from dataclasses import dataclass
from tkinter import messagebox, ttk
from typing import Callable

import numpy as np

from . import paths
from .config import Calibration, Target, WindowInfo, save_calibration
from .gameio import IS_WINDOWS, Capture, find_game_window, grab_full, take_patch
from .vision import encode_png, save_patch


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    hint: str
    size: tuple[int, int]
    required: bool
    rx_frac: float = 0.06
    ry_frac: float = 0.03
    threshold: float = 0.82

    @property
    def w(self) -> int:
        return self.size[0]

    @property
    def h(self) -> int:
        return self.size[1]


STEPS: tuple[Step, ...] = (
    Step(
        "created",
        "Pantalla de personajes",
        "Primero ve a la LISTA DE PERSONAJES (no a la creación). Pon el cursor sobre algo que solo "
        "exista ahí, por ejemplo el botón «Entrar al mundo», y pulsa F2.",
        (240, 70),
        True,
        0.12,
        0.06,
    ),
    Step(
        "horde",
        "Botón de facción Horda",
        "Entra a crear un personaje, elige la Horda y pon el cursor sobre el botón/pestaña de la Horda.",
        (130, 60),
        True,
    ),
    Step(
        "race",
        "Raza",
        "Cursor sobre la raza que vayas a usar (por ejemplo Orco).",
        (90, 90),
        True,
    ),
    Step(
        "class",
        "Clase",
        "Cursor sobre la clase que vayas a usar (por ejemplo Guerrero).",
        (90, 90),
        True,
    ),
    Step(
        "customize",
        "Botón Personalizar",
        "Con la raza y la clase ya elegidas, pulsa el botón «Personalizar» para abrir la pantalla "
        "donde se pone el nombre y se elige la apariencia. Pon el cursor sobre ese botón y pulsa F2.",
        (170, 50),
        True,
    ),
    Step(
        "appearance",
        "Apariencia aleatoria (opcional)",
        "Ya en la pantalla de personalización, apunta el botón para aleatorizar la apariencia. "
        "Si no lo ves, pulsa Esc para saltar.",
        (170, 50),
        False,
    ),
    Step(
        "name",
        "Primer campo de nombre",
        "Cursor dentro de la primera caja donde se escribe el nombre del personaje "
        "(en la pantalla de personalización).",
        (260, 54),
        True,
    ),
    Step(
        "name2",
        "Segundo campo de nombre",
        "Cursor dentro de la segunda caja de nombre (apellido). La versión actual del juego pide rellenar las dos.",
        (260, 54),
        True,
    ),
    Step(
        "create",
        "Botón Crear personaje",
        "Cursor sobre el botón final de crear el personaje.",
        (240, 60),
        True,
    ),
    Step(
        "confirm",
        "Confirmación (opcional)",
        "Si al crear aparece un diálogo de confirmación, apunta el botón de aceptar. "
        "Si no aparece, pulsa Esc.",
        (220, 60),
        False,
    ),
    Step(
        "lock",
        "Mensaje de bloqueo",
        "Ahora intenta crear el personaje estando bloqueado y pon el cursor sobre el texto de error "
        "(«This faction is currently unavailable» o similar). Es el mensaje más importante.",
        (620, 56),
        True,
        0.30,
        0.03,
        0.86,
    ),
    Step(
        "error_accept",
        "Aceptar del aviso de bloqueo (opcional)",
        "Con ese aviso todavía en pantalla, apunta el botón «Aceptar»/«OK» que lo cierra. "
        "Es lo que permite reintentar en bucle; si el aviso se cierra solo, pulsa Esc.",
        (170, 50),
        False,
        0.12,
        0.05,
    ),
    Step(
        "throttle",
        "Mensaje de throttling (opcional)",
        "Opcional: el aviso de «Creation of that type of character is currently throttled». "
        "Esc para saltar.",
        (680, 56),
        False,
        0.32,
        0.03,
        0.86,
    ),
    Step(
        "name_taken",
        "Mensaje de nombre ocupado (opcional)",
        "Opcional: el aviso de que el nombre ya está en uso. Esc para saltar.",
        (620, 56),
        False,
        0.30,
        0.03,
        0.86,
    ),
    Step(
        "alliance",
        "Mensaje de Alianza (opcional)",
        "Opcional: el aviso de que ya tienes un personaje de la Alianza en ese ruleset. Esc para saltar.",
        (700, 56),
        False,
        0.32,
        0.03,
        0.86,
    ),
)

STEP_BY_KEY = {s.key: s for s in STEPS}


class CalibrationWizard(tk.Toplevel):
    """Ventana paso a paso. Se oculta sola al capturar para no tapar el juego."""

    def __init__(
        self,
        master: tk.Misc,
        base_dir,
        on_done: Callable[[Calibration], None] | None = None,
        start_step: int = 0,
        existing: Calibration | None = None,
    ) -> None:
        super().__init__(master)
        self.title("Calibrar For The Horde")
        self.base_dir = base_dir
        self.on_done = on_done
        self.calibration = existing or Calibration()
        if start_step == 0 and existing is not None and existing.targets:
            # Si ya hay calibración, empezamos por el primer punto que falte:
            # así añadir un paso nuevo (p. ej. el aceptar del aviso) no obliga
            # a repetir todos los anteriores.
            first_missing = next(
                (i for i, step in enumerate(STEPS) if step.key not in existing.targets),
                None,
            )
            if first_missing is not None:
                start_step = first_missing
        self.index = start_step
        self._capturing = False
        self._f2_was_down = False
        self._thumb: tk.PhotoImage | None = None

        if not IS_WINDOWS:
            messagebox.showerror(
                "Solo Windows",
                "La calibración captura la pantalla y guarda coordenadas de la ventana del juego: "
                "solo está disponible en Windows.",
                parent=master,
            )
            self.destroy()
            return

        window = find_game_window()
        if window is None:
            messagebox.showerror(
                "No veo WoW",
                "No encuentro la ventana de World of Warcraft. Abre el juego en modo ventana o "
                "ventana completa y déjalo en la pantalla de personajes.",
                parent=master,
            )
            self.destroy()
            return
        self.game_window = window
        self.calibration.window = WindowInfo(
            title=window.title, exe=window.exe, client_w=window.rect.width, client_h=window.rect.height
        )

        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self._build()
        self._show_step()
        # Arrimada a la esquina inferior derecha para no tapar el juego.
        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = self.winfo_width(), self.winfo_height()
        self.geometry(f"+{max(0, sw - w - 40)}+{max(0, sh - h - 80)}")
        self._poll_keys()

    # -- UI ----------------------------------------------------------------
    def _build(self) -> None:
        frame = ttk.Frame(self, padding=16)
        frame.pack(fill="both", expand=True)

        self.step_label = ttk.Label(frame, text="", font=("Segoe UI", 13, "bold"))
        self.step_label.pack(anchor="w")

        self.hint_label = ttk.Label(frame, text="", wraplength=560, justify="left")
        self.hint_label.pack(anchor="w", pady=(6, 10))

        self.preview = ttk.Label(frame, text="(sin vista previa)", anchor="center")
        self.preview.pack(pady=6)

        keyhint = "F2 = capturar   ·   Esc = saltar (solo opcionales)\nTras cada captura, haz clic en el juego para seguir."
        if not IS_WINDOWS:
            keyhint += "\nAviso: en macOS no hay captura de teclas global; usa el botón «Capturar»."
        ttk.Label(frame, text=keyhint, foreground="#666").pack(anchor="w", pady=(4, 10))

        btns = ttk.Frame(frame)
        btns.pack(fill="x")
        ttk.Button(btns, text="Capturar (F2)", command=self.capture).pack(side="left")
        self.skip_btn = ttk.Button(btns, text="Saltar (Esc)", command=self.skip)
        self.skip_btn.pack(side="left", padx=6)
        ttk.Button(btns, text="Cancelar", command=self._cancel).pack(side="right")

        self.status = ttk.Label(frame, text="", foreground="#666")
        self.status.pack(anchor="w", pady=(10, 0))

        self.bind("<F2>", lambda _e: self.capture())
        self.bind("<Escape>", lambda _e: self.skip())

    def _show_step(self) -> None:
        if self.index >= len(STEPS):
            self._finish()
            return
        step = STEPS[self.index]
        self.step_label.config(text=f"Paso {self.index + 1} de {len(STEPS)} · {step.title}")
        self.hint_label.config(text=step.hint)
        self.skip_btn.state(["!disabled"] if not step.required else ["disabled"])
        done = len(self.calibration.targets)
        self.status.config(text=f"{done} puntos guardados · ventana {self.calibration.window.client_w}×{self.calibration.window.client_h}")
        self._clear_preview()

    def _clear_preview(self) -> None:
        self._thumb = None
        self.preview.config(image="", text="(sin vista previa)")

    # -- captura -----------------------------------------------------------
    def capture(self) -> None:
        if self._capturing or self.index >= len(STEPS):
            return
        self._capturing = True
        step = STEPS[self.index]
        try:
            cursor = self.winfo_pointerxy()
            if not self.game_window.rect.contains(*cursor):
                if not messagebox.askyesno(
                    "Fuera de la ventana",
                    "El cursor no está dentro de la ventana del juego. ¿Capturar igualmente?",
                    parent=self,
                ):
                    return
            self.withdraw()
            self.update_idletasks()
            time.sleep(0.25)
            full, full_rect = grab_full()
            cap = take_patch(full, full_rect, cursor, step.size)
            if cap is None:
                messagebox.showerror("Captura fallida", "No he podido recortar esa zona.", parent=self)
                return
            self._store(step, cap)
            self.index += 1
        except Exception as exc:  # pragma: no cover - depende del entorno
            messagebox.showerror("Captura fallida", str(exc), parent=self)
        finally:
            self.deiconify()
            self.lift()
            self._capturing = False
            self._show_step()

    def _store(self, step: Step, cap: Capture) -> None:
        patches = paths.patches_dir(self.base_dir)
        patch_file = patches / f"{step.key}.npy"
        save_patch(patch_file, cap.patch)
        try:
            patch_ref = patch_file.relative_to(self.base_dir).as_posix()
        except ValueError:
            patch_ref = str(patch_file)
        cx, cy = cap.center
        self.calibration.targets[step.key] = Target(
            x_frac=(cx - self.game_window.rect.left) / max(1, self.game_window.rect.width),
            y_frac=(cy - self.game_window.rect.top) / max(1, self.game_window.rect.height),
            w=cap.size[0],
            h=cap.size[1],
            patch=patch_ref,
            mode="template",
            threshold=step.threshold,
            rx_frac=step.rx_frac,
            ry_frac=step.ry_frac,
        )
        save_calibration(self.calibration, self.base_dir)
        self._preview(cap.patch)

    def _preview(self, patch: np.ndarray) -> None:
        try:
            data = encode_png(patch)
            # Tk acepta PNG en base64 desde 8.6.
            import base64

            self._thumb = tk.PhotoImage(data=base64.b64encode(data).decode("ascii"))
            self.preview.config(image=self._thumb, text="")
        except Exception:
            self.preview.config(text=f"capturado {patch.shape[1]}×{patch.shape[0]}")

    def skip(self) -> None:
        if self.index >= len(STEPS):
            return
        step = STEPS[self.index]
        if step.required:
            messagebox.showinfo("Obligatorio", "Este punto es necesario para funcionar.", parent=self)
            return
        self.index += 1
        self._show_step()

    # -- teclas globales ---------------------------------------------------
    def _poll_keys(self) -> None:
        try:
            if not self.winfo_exists():
                return
            if IS_WINDOWS:  # pragma: no cover
                import ctypes

                state = ctypes.windll.user32.GetAsyncKeyState(0x71) & 0x8000  # F2
                down = bool(state)
                if down and not self._f2_was_down:
                    self.capture()
                self._f2_was_down = down
            self.after(50, self._poll_keys)
        except tk.TclError:
            return

    # -- fin ---------------------------------------------------------------
    def _finish(self) -> None:
        missing = [s.key for s in STEPS if s.required and s.key not in self.calibration.targets]
        if missing:
            messagebox.showwarning(
                "Faltan puntos",
                "No puedo terminar: faltan puntos obligatorios:\n" + ", ".join(missing),
                parent=self,
            )
            self.index = 0
            self._show_step()
            return
        save_calibration(self.calibration, self.base_dir)
        if self.on_done:
            self.on_done(self.calibration)
        self.destroy()

    def _cancel(self) -> None:
        if messagebox.askyesno("Cancelar", "¿Descartar la calibración de esta sesión?", parent=self):
            self.destroy()
