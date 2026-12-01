"""Interfaz de escritorio (Tkinter).

Una sola ventana: estado en vivo de hordeopen.com, botones de control y el
registro de todo lo que hace el asistente.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk

from . import __app_name__, __version__, paths
from .api import ATTRIBUTION, Status, StatusPoller
from .automation import (
    CREATION_SCREEN_TARGETS,
    ERROR_SCREEN_TARGETS,
    LIST_SCREEN_TARGETS,
    Engine,
    EngineEvent,
    describe_calibration,
)
from .calibration import STEPS, CalibrationWizard
from .config import (
    REQUIRED_TARGETS,
    VALID_RULESETS,
    Config,
    load_calibration,
    load_config,
    save_config,
)
from .gameio import IS_WINDOWS, create_game_io

COLORS = {
    "open": "#1b8a3a",
    "locked": "#b3261e",
    "unknown": "#6b6b6b",
    "idle": "#3a3a3a",
}

RULESET_LABELS = {
    "eu-pvp": "EU PvP",
    "eu-rppvp": "EU RP-PvP",
    "us-pvp": "US PvP",
    "us-rppvp": "US RP-PvP",
}


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _split_names(raw: str) -> list[str]:
    """Convierte el texto de un campo de nombres en una lista limpia."""
    return [n.strip() for n in raw.replace("\n", ",").split(",") if n.strip()]


def play_alarm(repeats: int = 6) -> None:
    """Tambores de guerra, versión humilde: pitidos graves y fuertes."""
    def _run() -> None:
        if IS_WINDOWS:
            try:
                import winsound

                for _ in range(max(1, repeats)):
                    winsound.Beep(220, 180)
                    winsound.Beep(180, 180)
                    winsound.Beep(320, 260)
            except Exception:
                pass
        else:
            print("\a")

    threading.Thread(target=_run, daemon=True).start()


class SettingsDialog(tk.Toplevel):
    def __init__(self, master: "App") -> None:
        super().__init__(master)
        self.app = master
        self.cfg = master.cfg
        self.title("Ajustes")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()

        frm = ttk.Frame(self, padding=14)
        frm.pack(fill="both", expand=True)

        self.vars: dict[str, tk.StringVar] = {}

        def row(r: int, label: str, key: str, hint: str = "") -> None:
            ttk.Label(frm, text=label).grid(row=r, column=0, sticky="w", pady=3)
            var = tk.StringVar(value=str(getattr(self.cfg, key)))
            self.vars[key] = var
            ttk.Entry(frm, textvariable=var, width=12).grid(row=r, column=1, sticky="w", padx=6)
            if hint:
                ttk.Label(frm, text=hint, foreground="#666").grid(row=r, column=2, sticky="w")

        row(0, "Segundos entre intentos (cerrado)", "interval_locked_s")
        row(1, "Segundos entre intentos (web dice abierto)", "interval_open_s")
        row(2, "Espera si el juego hace throttling", "interval_throttle_s")
        row(3, "Máximo de intentos (0 = sin límite)", "max_attempts")
        row(4, "Espera tras pulsar Crear (s)", "settle_s")
        row(5, "Variación aleatoria (%)", "jitter_pct")

        r = 6
        self.randomize = tk.BooleanVar(value=self.cfg.randomize_appearance)
        ttk.Checkbutton(frm, text="Aleatorizar apariencia", variable=self.randomize).grid(
            row=r, column=0, columnspan=2, sticky="w"
        )
        r += 1
        self.confirm = tk.BooleanVar(value=self.cfg.confirm_dialog)
        ttk.Checkbutton(frm, text="Hay diálogo de confirmación al crear", variable=self.confirm).grid(
            row=r, column=0, columnspan=2, sticky="w"
        )
        r += 1
        ttk.Label(frm, text="Nombres preferidos (separados por coma)").grid(row=r, column=0, sticky="w", pady=(8, 2))
        r += 1
        self.names = tk.Text(frm, height=3, width=46, wrap="word")
        self.names.insert("1.0", ", ".join(self.cfg.names))
        self.names.grid(row=r, column=0, columnspan=3, sticky="we", pady=2)
        r += 1
        ttk.Label(frm, text="Apellidos preferidos (separados por coma)").grid(row=r, column=0, sticky="w", pady=(8, 2))
        r += 1
        self.surnames = tk.Text(frm, height=3, width=46, wrap="word")
        self.surnames.insert("1.0", ", ".join(self.cfg.surnames))
        self.surnames.grid(row=r, column=0, columnspan=3, sticky="we", pady=2)

        btns = ttk.Frame(frm)
        btns.grid(row=r + 1, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="Guardar", command=self._save).pack(side="right", padx=6)

    def _save(self) -> None:
        for key, var in self.vars.items():
            try:
                setattr(self.cfg, key, float(var.get()) if key != "max_attempts" else int(var.get()))
            except ValueError:
                messagebox.showerror("Valor inválido", f"«{var.get()}» no es un número.", parent=self)
                return
        self.cfg.randomize_appearance = bool(self.randomize.get())
        self.cfg.confirm_dialog = bool(self.confirm.get())
        self.cfg.names = _split_names(self.names.get("1.0", "end"))
        self.cfg.surnames = _split_names(self.surnames.get("1.0", "end"))
        self.cfg.normalized()
        save_config(self.cfg, self.app.data_dir)
        self.app.log("Ajustes guardados.")
        self.destroy()


class App(tk.Tk):
    def __init__(self, data_dir: Path, dry_run: bool = False) -> None:
        super().__init__()
        self.data_dir = data_dir
        self.dry_run = dry_run or not IS_WINDOWS
        self.cfg: Config = load_config(data_dir)
        self.calibration = load_calibration(data_dir)
        self.events: queue.Queue = queue.Queue()
        self.engine: Engine | None = None
        self.engine_thread: threading.Thread | None = None
        self._closing = False
        self.poller = StatusPoller(
            self.cfg.ruleset,
            on_update=lambda s: self.events.put(("status", s)),
            on_error=lambda e: self.events.put(("api_error", e)),
        )
        self.source = None
        self.status: Status | None = None
        self._countdown: float | None = None

        self.title(f"{__app_name__} {__version__}")
        self.geometry("760x620")
        self.minsize(680, 540)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_style()
        self._build()
        self._refresh_calibration_label()

        from .api import CachedStatusSource

        self.source = CachedStatusSource()
        self.poller.start()
        self.after(120, self._drain)
        self.after(400, self.poller.refresh_now)
        self.bind("<F8>", lambda _e: self.stop())
        self.bind("<F9>", lambda _e: self.start())
        self._log_file = None
        if self.cfg.log_to_file:
            try:
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                self._log_file = paths.logs_dir(data_dir) / f"sesion-{stamp}.log"
            except Exception:
                self._log_file = None
        if not IS_WINDOWS:
            self.log("Modo simulación: esta app controla el juego solo en Windows.", "warn")

    # -- estilos -----------------------------------------------------------
    def _build_style(self) -> None:
        style = ttk.Style(self)
        if IS_WINDOWS:
            try:
                style.theme_use("vista")
            except tk.TclError:
                pass
        style.configure("Big.TLabel", font=("Segoe UI", 26, "bold"))
        style.configure("Sub.TLabel", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 15, "bold"))
        style.configure("Warn.TLabel", foreground="#a15c00")

    def _build(self) -> None:
        outer = ttk.Frame(self, padding=14)
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(header, text=__app_name__, style="Title.TLabel").pack(side="left")
        ttk.Button(header, text="Ajustes", command=self._open_settings).pack(side="right")
        self.ruleset_var = tk.StringVar(value=RULESET_LABELS.get(self.cfg.ruleset, self.cfg.ruleset))
        combo = ttk.Combobox(
            header, textvariable=self.ruleset_var, state="readonly", width=12,
            values=[RULESET_LABELS[r] for r in VALID_RULESETS],
        )
        combo.pack(side="right", padx=(0, 8))
        combo.bind("<<ComboboxSelected>>", self._on_ruleset)
        ttk.Label(header, text="Ruleset:").pack(side="right", padx=(0, 6))

        card = ttk.LabelFrame(outer, text=" Estado en hordeopen.com ", padding=12)
        card.pack(fill="x", pady=(12, 8))

        self.state_label = ttk.Label(card, text="—", style="Big.TLabel", foreground=COLORS["idle"])
        self.state_label.grid(row=0, column=0, sticky="w")
        self.chance_label = ttk.Label(card, text="Probabilidad: —", style="Sub.TLabel")
        self.chance_label.grid(row=1, column=0, sticky="w")
        self.last_open_label = ttk.Label(card, text="Última apertura: —", style="Sub.TLabel")
        self.last_open_label.grid(row=0, column=1, sticky="w", padx=24)
        self.attempts_label = ttk.Label(card, text="Intentos: 0", style="Sub.TLabel")
        self.attempts_label.grid(row=1, column=1, sticky="w", padx=24)
        self.next_label = ttk.Label(card, text="", style="Sub.TLabel")
        self.next_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        card.columnconfigure(1, weight=1)

        controls = ttk.Frame(outer)
        controls.pack(fill="x", pady=2)
        self.btn_calibrate = ttk.Button(controls, text="Calibrar…", command=self._open_calibration)
        self.btn_calibrate.pack(side="left")
        self.btn_check = ttk.Button(controls, text="Comprobar", command=self._check_calibration)
        self.btn_check.pack(side="left", padx=(6, 0))
        self.btn_test = ttk.Button(controls, text="Probar 1 intento", command=lambda: self.start(max_attempts=1))
        self.btn_test.pack(side="left", padx=6)
        self.btn_start = ttk.Button(controls, text="▶  Iniciar (F9)", command=self.start)
        self.btn_start.pack(side="left")
        self.btn_stop = ttk.Button(controls, text="■  Parar (F8)", command=self.stop)
        self.btn_stop.pack(side="left", padx=6)
        self.btn_stop.state(["disabled"])

        self.calib_label = ttk.Label(outer, text="", style="Sub.TLabel", foreground="#555")
        self.calib_label.pack(anchor="w", pady=(8, 4))

        logfrm = ttk.LabelFrame(outer, text=" Registro ", padding=6)
        logfrm.pack(fill="both", expand=True)
        self.log_widget = scrolledtext.ScrolledText(
            logfrm, height=14, wrap="word", state="disabled",
            font=("Consolas" if IS_WINDOWS else "Menlo", 9),
        )
        self.log_widget.pack(fill="both", expand=True)
        self.log_widget.tag_config("info", foreground="#222")
        self.log_widget.tag_config("ok", foreground="#1b7a2e")
        self.log_widget.tag_config("warn", foreground="#a15c00")
        self.log_widget.tag_config("err", foreground="#b3261e")
        self.log_widget.tag_config("dim", foreground="#777")

        footer = ttk.Label(
            outer,
            text="Automatizar clics puede ir contra los ToS de Blizzard y conllevar sanciones. "
            "Úsalo solo con tu cuenta y bajo tu responsabilidad. " + ATTRIBUTION,
            style="Warn.TLabel",
            wraplength=720,
            justify="left",
        )
        footer.pack(fill="x", pady=(8, 0))

    # -- log ---------------------------------------------------------------
    def log(self, text: str, tag: str = "info") -> None:
        self.log_widget.configure(state="normal")
        self.log_widget.insert("end", f"[{_now()}] {text}\n", tag)
        self.log_widget.see("end")
        self.log_widget.configure(state="disabled")
        if getattr(self, "_log_file", None):
            try:
                with open(self._log_file, "a", encoding="utf-8") as fh:
                    fh.write(f"[{_now()}] {text}\n")
            except OSError:
                self._log_file = None

    # -- ciclo de eventos --------------------------------------------------
    def _drain(self) -> None:
        if self._closing:
            return
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "status":
                    self._on_status(payload)
                elif kind == "api_error":
                    self._on_api_error(str(payload))
                elif kind == "engine":
                    self._on_engine_event(payload)
        except queue.Empty:
            pass
        self.after(120, self._drain)

    def _on_status(self, status: Status) -> None:
        self.status = status
        if self.source is not None:
            self.source.push(status)
        self.state_label.config(text=status.label, foreground=COLORS.get(status.state, COLORS["idle"]))
        if status.chance_score is not None:
            level = {"low": "baja", "mid": "media", "high": "alta"}.get(status.chance_level, status.chance_level)
            self.chance_label.config(text=f"Probabilidad de apertura: {status.chance_score}% ({level})")
        else:
            self.chance_label.config(text="Probabilidad de apertura: sin datos")
        self.last_open_label.config(text=f"Última apertura: {status.last_open_text()}")
        self.next_label.config(
            text=f"Datos de {status.collected_at.astimezone().strftime('%H:%M') if status.collected_at else '—'} · "
            f"reportes abiertos: {status.openers} · cerrados: {status.lockers}"
        )

    def _on_api_error(self, message: str) -> None:
        self.next_label.config(text=f"API: {message}")
        self.log(message, "warn")

    # -- engine ------------------------------------------------------------
    def _on_engine_event(self, ev: EngineEvent) -> None:
        if ev.kind == "log":
            self.log(ev.text)
        elif ev.kind == "attempt":
            self.log(f"— Intento #{ev.data.get('attempt')} —", "dim")
            self.attempts_label.config(text=f"Intentos: {ev.data.get('attempt', 0)}")
        elif ev.kind == "result":
            tag = "ok" if ev.data.get("result") == "created" else "info"
            if ev.data.get("result") in {"alliance", "unknown"}:
                tag = "err"
            self.log(ev.text, tag)
        elif ev.kind == "countdown":
            secs = ev.data.get("seconds")
            if secs:
                self.next_label.config(text=f"Próximo intento en {secs:.0f} s…")
            if ev.text:
                self.log(ev.text, "dim")
        elif ev.kind == "finished":
            self._on_finished(ev)

    def _on_finished(self, ev: EngineEvent) -> None:
        reason = ev.data.get("reason")
        tag = "ok" if reason == "created" else ("err" if reason in {"unknown", "alliance", "error"} else "dim")
        self.log(ev.text, tag)
        self.next_label.config(text="")
        self.engine = None
        self._set_running(False)
        if reason == "created":
            play_alarm(self.cfg.alarm_repeats)
            self.after(300, self._celebrate)
        elif reason == "unknown":
            play_alarm(2)
            self.after(300, lambda: (self._raise_window(), messagebox.showwarning("Revisa la pantalla", ev.text, parent=self)))

    def _raise_window(self) -> None:
        """Trae la ventana de la app al frente (sin dejarla siempre encima)."""
        try:
            self.deiconify()
            self.attributes("-topmost", True)
            self.lift()
            self.focus_force()
        except tk.TclError:
            pass

    def _celebrate(self) -> None:
        self._raise_window()
        messagebox.showinfo(
            "¡HORDA CREADA!",
            "Se ha creado un personaje de la Horda.\n\n"
            "Entra al juego, comprueba que está ahí y ya puedes crear tu personaje "
            "definitivo con calma. ¡Por la Horda!",
            parent=self,
        )
        try:
            self.attributes("-topmost", False)
        except tk.TclError:
            pass

    def _set_running(self, running: bool) -> None:
        state = ["disabled"] if running else ["!disabled"]
        for btn in (self.btn_start, self.btn_test, self.btn_calibrate):
            btn.state(state)
        self.btn_stop.state(["!disabled"] if running else ["disabled"])

    # -- acciones ----------------------------------------------------------
    def start(self, max_attempts: int | None = None) -> None:
        if self.engine_thread and self.engine_thread.is_alive():
            return
        if self.calibration is None or not self.calibration.is_complete:
            messagebox.showwarning(
                "Falta calibrar",
                "Antes de empezar, pulsa «Calibrar…» y apunta los botones del juego.",
                parent=self,
            )
            return
        if self.dry_run:
            self.log("Modo simulación: no se hará ningún clic real.", "warn")
        try:
            io = create_game_io(dry_run=self.dry_run or not IS_WINDOWS)
            io.attach()
        except Exception as exc:
            messagebox.showerror("No puedo empezar", str(exc), parent=self)
            return

        self.log("Iniciando. Recuerda: F8 para parar.", "ok")
        self.engine = Engine(
            io=io,
            calibration=self.calibration,
            config=self.cfg,
            source=self.source,
            data_dir=self.data_dir,
            on_event=lambda ev: self.events.put(("engine", ev)),
        )
        self._set_running(True)
        self.attempts_label.config(text="Intentos: 0")

        def runner() -> None:
            assert self.engine is not None
            try:
                self.engine.run(max_attempts=max_attempts)
            except Exception as exc:  # pragma: no cover
                self.events.put(("engine", EngineEvent("finished", f"Error inesperado: {exc}", {"reason": "error"})))

        self.engine_thread = threading.Thread(target=runner, name="engine", daemon=True)
        self.engine_thread.start()

    def stop(self) -> None:
        if self.engine is not None:
            self.engine.stop()
            self.log("Parando…", "warn")

    # -- calibración -------------------------------------------------------
    def _refresh_calibration_label(self) -> None:
        if self.calibration is None:
            self.calib_label.config(text="Sin calibrar. Pulsa «Calibrar…» (5 minutos la primera vez).", foreground="#b3261e")
        else:
            self.calib_label.config(text="Calibración: " + describe_calibration(self.calibration), foreground="#555")

    def _open_calibration(self) -> None:
        if self.engine_thread and self.engine_thread.is_alive():
            messagebox.showinfo("En marcha", "Para el asistente antes de calibrar.", parent=self)
            return
        self.log("Abriendo calibración…")
        start_step = 0
        if self.calibration is not None and self.calibration.targets:
            missing = [s for s in STEPS if s.key not in self.calibration.targets]
            if missing and messagebox.askyesno(
                "Calibración incompleta",
                "Tu calibración guardada no tiene:\n  "
                + "\n  ".join(s.title for s in missing)
                + "\n\n¿Empezar directamente por el primero que falta?"
                "\n\nSí = solo los puntos nuevos · No = revisar todo desde el principio.",
                parent=self,
            ):
                start_step = STEPS.index(missing[0])
        CalibrationWizard(
            self,
            self.data_dir,
            on_done=self._calibration_done,
            existing=self.calibration,
            start_step=start_step,
        )

    def _calibration_done(self, cal) -> None:
        self.calibration = cal
        self._refresh_calibration_label()
        self.log("Calibración guardada.", "ok")

    def _open_settings(self) -> None:
        SettingsDialog(self)

    def _check_calibration(self) -> None:
        """Captura la pantalla y dice qué puntos de la calibración se ven ahora."""
        if self.calibration is None:
            messagebox.showwarning("Sin calibrar", "Primero pulsa «Calibrar…».", parent=self)
            return
        if self.engine_thread and self.engine_thread.is_alive():
            messagebox.showinfo("En marcha", "Para el asistente antes de comprobar.", parent=self)
            return

        self.log("Comprobando calibración sobre una captura actual…")

        def run() -> None:
            try:
                io = create_game_io(dry_run=self.dry_run or not IS_WINDOWS)
                io.attach()
                engine = Engine(
                    io=io,
                    calibration=self.calibration,
                    config=self.cfg,
                    source=None,
                    data_dir=self.data_dir,
                )
                engine._rect = io.client_rect()
                img = io.screenshot()
                try:
                    from .vision import encode_png

                    (self.data_dir / "ultima-captura.png").write_bytes(encode_png(img))
                except Exception:
                    pass

                # Búsqueda estricta: sin dar por válida la posición esperada.
                # Cada pantalla tiene sus propios puntos, así que no se puede
                # exigir que «created» o los avisos de error salgan aquí.
                found = {
                    key
                    for key in self.calibration.targets
                    if engine._locate(img, key, strict=True) is not None
                }

                on_creation = bool(found & CREATION_SCREEN_TARGETS)
                on_list = bool(found & LIST_SCREEN_TARGETS)
                if on_creation:
                    expected = set(CREATION_SCREEN_TARGETS)
                    self._engine_log("Pantalla detectada: creación de personaje.")
                elif on_list:
                    expected = set(LIST_SCREEN_TARGETS)
                    self._engine_log("Pantalla detectada: lista de personajes.")
                else:
                    expected = set()
                    self._engine_log(
                        "No reconozco la pantalla actual. Abre la lista de personajes "
                        "o la pantalla de creación y vuelve a comprobar."
                    )

                problems = 0
                for key in self.calibration.targets:
                    if key in found:
                        self._engine_log(f"  {key}: encontrado")
                    elif key in expected:
                        problems += 1
                        self._engine_log(f"  {key}: NO encontrado")
                    elif key in ERROR_SCREEN_TARGETS:
                        self._engine_log(f"  {key}: no se ve ahora (solo sale con el aviso del juego)")
                    else:
                        self._engine_log(f"  {key}: no está en esta pantalla")

                missing = sorted(REQUIRED_TARGETS - set(self.calibration.targets))
                if missing:
                    problems += len(missing)
                    self._engine_log(
                        "Faltan puntos obligatorios en la calibración: "
                        + ", ".join(missing)
                        + ". Vuelve a calibrar."
                    )

                if not expected:
                    self._engine_log("No he podido comprobar la calibración en esta pantalla.")
                elif problems == 0:
                    self._engine_log("Todo lo comprobable en esta pantalla está localizado. Puedes iniciar.")
                else:
                    self._engine_log(
                        f"{problems} problema(s): recalibra los puntos marcados o revisa "
                        "el tamaño de la ventana."
                    )
                self._engine_log(f"Captura guardada en {self.data_dir / 'ultima-captura.png'}")
            except Exception as exc:
                self._engine_log(f"Comprobación fallida: {exc}")

        threading.Thread(target=run, name="check-calibration", daemon=True).start()

    def _engine_log(self, text: str) -> None:
        self.events.put(("engine", EngineEvent("log", text)))

    def _on_ruleset(self, _event=None) -> None:
        label = self.ruleset_var.get()
        for key, name in RULESET_LABELS.items():
            if name == label:
                self.cfg.ruleset = key
                break
        save_config(self.cfg, self.data_dir)
        self.poller.set_ruleset(self.cfg.ruleset)
        self.poller.refresh_now()
        self.log(f"Ruleset: {label}")

    def _on_close(self) -> None:
        self._closing = True
        if self.engine is not None:
            self.engine.stop()
        self.poller.stop()
        self.destroy()
