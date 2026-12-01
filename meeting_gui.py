"""Desktop control panel for recording and processing meeting audio.

Legacy: this is the Tkinter window the assistant shipped with. The interface is
now Quique in `desktop/` (Electron), and the engine behind both is
`meik_daemon.py`. This module stays as a reference and as the fallback for
`python main.py --legacy-gui`; new features belong in the desktop app.
"""

from __future__ import annotations

import ctypes
import logging
import math
import os
import queue
import re
import threading
import time
import tkinter as tk
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

import sounddevice as sd

from core.audio_optimizer import (
    AudioOptimizationReport,
    optimize_wav_files,
)
from core.audio_recorder import AudioDeviceSelection, AudioRecorderError, MeetingAudioRecorder
from core.capture_quality import SILENCE_PEAK, VERY_LOW_PEAK
from core.capture_watch import CaptureDecision, CaptureSnapshot, CaptureWatch
from core.config import (
    AppConfig,
    GlossaryEntry,
    capture_watch_config,
    glossary_path,
    read_glossary_entries,
    resolve_initial_prompt,
    save_glossary_entries,
)
from core.logging_setup import configure_logging
from core.meeting_events import (
    AudioOptimizationComplete,
    CaptureSaved,
    CloudSyncComplete,
    MeetingComplete,
    MeetingMessage,
    OperationFailed,
    OperationProgress,
    ProcessingPhase,
    RecordingStarted,
    TranscriptionComplete,
    TranscriptionProgress,
)
from core.meeting_session import MeetingSession, MeetingSessionOptions, optimize_meeting_audio
from core.meetings import (
    MEETING_TITLE_FILENAME,
    MeetingEntry,
    derive_meeting_title as derive_meeting_title,  # re-export: lo usan los tests y el CLI
    format_elapsed,
    format_meeting_duration,
    list_meetings,
    saved_meeting_audio,
)
from core.summarizer import MeetingSummarizer, SummaryConfig
from core.storage import free_disk_gb
from core.transcriber import FasterWhisperTranscriber, TranscriptionConfig

logger = logging.getLogger(__name__)

WINDOWS_APP_ID = "MeikLabs.Transcriptor"


def _configure_windows_app_identity() -> None:
    """Keep the desktop window separate from Python's taskbar group."""

    if os.name != "nt":
        return
    shell32 = ctypes.WinDLL("shell32")
    set_app_id = shell32.SetCurrentProcessExplicitAppUserModelID
    set_app_id.argtypes = [ctypes.c_wchar_p]
    set_app_id.restype = ctypes.c_long
    result = set_app_id(WINDOWS_APP_ID)
    if result != 0:
        raise OSError(f"Could not set Windows application identity (HRESULT {result:#x})")


def _dbfs(level: float) -> str:
    if level <= 0:
        return "-inf dBFS"
    return f"{20 * math.log10(level):.1f} dBFS"


def _device_label(index: int, name: str) -> str:
    return f"{' '.join(name.split())}  [{index}]"


class MeetingControlApp:
    """Tkinter UI that runs recording and post-processing off the UI thread."""

    def __init__(self, root: tk.Tk, config: AppConfig) -> None:
        self.root = root
        self.config = config
        self._messages: queue.Queue[MeetingMessage] = queue.Queue()
        self._recorder: MeetingAudioRecorder | None = None
        self._output_dir: Path | None = None
        self._state = "idle"
        self._close_after_processing = False
        self._loopback_devices: dict[str, int] = {}
        self._loopback_device_names: dict[str, str] = {}
        self._microphone_devices: dict[str, int] = {}
        self._meeting_entries: dict[str, MeetingEntry] = {}
        self._glossary_entries: list[GlossaryEntry] = []
        self._glossary_dirty = False
        self._selected_transcript_text = ""
        self._selected_system_label = ""
        self._preview_path: Path | None = None
        self._preview_improved = False
        self._session_summary_enabled = True
        self._session_cleanup_enabled = True
        self._summary_enabled = tk.BooleanVar(value=True)
        self._cleanup_enabled = tk.BooleanVar(value=True)
        self._silence_stop_enabled = tk.BooleanVar(value=True)
        self._voice_prompt_enabled = tk.BooleanVar(value=True)
        self._watch = CaptureWatch(capture_watch_config(config))
        self._recording_notice: str | None = None
        self._popup_notice: str | None = None
        self._auto_stop_notice: str | None = None
        self._voice_prompt: tk.Toplevel | None = None
        self._free_disk_gb: float | None = None
        self._free_disk_checked_at: float | None = None
        self._recording_popup: tk.Toplevel | None = None
        self._popup_timer_label: tk.Label | None = None
        self._popup_status_label: tk.Label | None = None
        self._progress_determinate = False

        self.root.title("Meik Labs | Asistente de reuniones")
        icon_path = str(Path(__file__).resolve().with_name("icon.ico"))
        self.root.iconbitmap(default=icon_path)
        self.root.iconbitmap(icon_path)
        self.root.geometry("900x720")
        self.root.minsize(760, 660)
        self.root.configure(background="#f4f6f8")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Unmap>", self._on_root_unmapped, add="+")
        self.root.bind("<Map>", self._on_root_mapped, add="+")
        self._configure_styles()
        self._build_interface()
        self._refresh_meetings()
        self._refresh_glossary()
        self._refresh_devices()
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self.root.after(120, self._poll_messages)
        self.root.after(250, self._update_live_status)

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("App.TFrame", background="#f4f6f8")
        style.configure("Card.TFrame", background="#ffffff")
        style.configure("TLabel", background="#f4f6f8", foreground="#344054", font=("Segoe UI", 10))
        style.configure("Card.TLabel", background="#ffffff", foreground="#344054", font=("Segoe UI", 10))
        style.configure("Muted.Card.TLabel", background="#ffffff", foreground="#667085", font=("Segoe UI", 9))
        style.configure("Title.Card.TLabel", background="#ffffff", foreground="#101828", font=("Segoe UI", 12, "bold"))
        style.configure("Timer.TLabel", background="#ffffff", foreground="#101828", font=("Segoe UI", 32, "bold"))
        style.configure("Status.TLabel", background="#ffffff", foreground="#067647", font=("Segoe UI", 10, "bold"))
        style.configure("Warning.TLabel", background="#ffffff", foreground="#b54708", font=("Segoe UI", 10, "bold"))
        style.configure("TCombobox", fieldbackground="#ffffff", background="#ffffff", foreground="#344054")
        style.configure("TCheckbutton", background="#ffffff", foreground="#344054")
        style.map("TCheckbutton", background=[("active", "#ffffff")])
        style.configure("TButton", background="#ffffff", foreground="#344054", padding=(10, 6))
        style.map(
            "TButton",
            background=[("active", "#f2f4f7"), ("disabled", "#f9fafb")],
            foreground=[("disabled", "#98a2b3")],
        )
        style.configure("TNotebook", background="#f4f6f8", borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background="#e4e7ec",
            foreground="#344054",
            padding=(14, 8),
            font=("Segoe UI", 10, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", "#ffffff"), ("active", "#eaecf0")],
            foreground=[("selected", "#101828")],
        )
        style.configure(
            "Treeview",
            background="#ffffff",
            fieldbackground="#ffffff",
            foreground="#344054",
            rowheight=28,
            borderwidth=0,
            font=("Segoe UI", 10),
        )
        style.map("Treeview", background=[("selected", "#d1e9ff")], foreground=[("selected", "#1849a9")])
        style.configure(
            "Treeview.Heading",
            background="#f2f4f7",
            foreground="#344054",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
        )
        style.map("Treeview.Heading", background=[("active", "#eaecf0")])
        style.configure("System.Horizontal.TProgressbar", troughcolor="#e4e7ec", background="#1570ef")
        style.configure("Microphone.Horizontal.TProgressbar", troughcolor="#e4e7ec", background="#12b76a")
        style.configure("Start.TButton", font=("Segoe UI", 11, "bold"), padding=(18, 12))
        style.configure("Stop.TButton", font=("Segoe UI", 11, "bold"), padding=(18, 12))
        style.configure("Refresh.TButton", padding=(10, 5))

    def _build_interface(self) -> None:
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True)
        capture_tab = ttk.Frame(self.notebook, style="App.TFrame")
        meetings_tab = ttk.Frame(self.notebook, style="App.TFrame")
        self.glossary_tab = ttk.Frame(self.notebook, style="App.TFrame")
        self.notebook.add(capture_tab, text="Captura")
        self.notebook.add(meetings_tab, text="Reuniones")
        self.notebook.add(self.glossary_tab, text="Glosario")

        container = ttk.Frame(capture_tab, style="App.TFrame", padding=(24, 20))
        container.pack(fill="both", expand=True)

        header = ttk.Frame(container, style="App.TFrame")
        header.pack(fill="x", pady=(0, 18))
        ttk.Label(
            header,
            text="ASISTENTE DE REUNIONES",
            font=("Segoe UI", 18, "bold"),
            foreground="#101828",
        ).pack(anchor="w")
        ttk.Label(
            header,
            text="Control local de captura y procesamiento. Revisa los medidores antes de empezar.",
            foreground="#667085",
        ).pack(anchor="w", pady=(4, 0))

        devices_card = self._card(container)
        devices_card.pack(fill="x", pady=(0, 14))
        top_row = ttk.Frame(devices_card, style="Card.TFrame")
        top_row.pack(fill="x", padx=18, pady=(15, 8))
        ttk.Label(top_row, text="FUENTES DE AUDIO", style="Title.Card.TLabel").pack(side="left")
        ttk.Button(top_row, text="Actualizar dispositivos", style="Refresh.TButton", command=self._refresh_devices).pack(
            side="right"
        )
        device_grid = ttk.Frame(devices_card, style="Card.TFrame")
        device_grid.pack(fill="x", padx=18, pady=(2, 16))
        device_grid.columnconfigure((0, 1), weight=1)

        ttk.Label(device_grid, text="Audio de la reunion", style="Muted.Card.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 12), pady=(3, 6)
        )
        ttk.Label(device_grid, text="Tu microfono", style="Muted.Card.TLabel").grid(
            row=0, column=1, sticky="w", padx=(12, 0), pady=(3, 6)
        )
        self.system_combo = ttk.Combobox(device_grid, state="readonly")
        self.system_combo.grid(row=1, column=0, sticky="ew", padx=(0, 12))
        self.microphone_combo = ttk.Combobox(device_grid, state="readonly")
        self.microphone_combo.grid(row=1, column=1, sticky="ew", padx=(12, 0))

        self.system_meter, self.system_level_text, self.system_signal_text = self._build_meter_card(
            container, "AUDIO DE LA REUNION", "Lo que se escucha por la salida seleccionada", "System"
        )
        self.microphone_meter, self.microphone_level_text, self.microphone_signal_text = self._build_meter_card(
            container, "TU MICROFONO", "Tu voz y el dispositivo de entrada seleccionado", "Microphone"
        )

        status_card = self._card(container)
        status_card.pack(fill="x", pady=(0, 14))
        status_row = ttk.Frame(status_card, style="Card.TFrame")
        status_row.pack(fill="x", padx=18, pady=(14, 12))
        self.timer_label = ttk.Label(status_row, text="00:00:00", style="Timer.TLabel")
        self.timer_label.pack(side="left")
        status_copy = ttk.Frame(status_row, style="Card.TFrame")
        status_copy.pack(side="left", fill="x", expand=True, padx=(22, 0))
        self.status_label = ttk.Label(status_copy, text="LISTO PARA GRABAR", style="Status.TLabel")
        self.status_label.pack(anchor="w")
        self.phase_label = ttk.Label(status_copy, text="Selecciona los dispositivos y comienza.", style="Muted.Card.TLabel")
        self.phase_label.pack(anchor="w", pady=(5, 0))
        self.progress_bar = ttk.Progressbar(status_copy, mode="determinate", maximum=100.0, value=0.0)
        self.progress_bar.pack(fill="x", pady=(8, 0))
        self.summary_check = ttk.Checkbutton(
            status_card,
            text=f"Generar resumen y analisis al terminar ({self.config.summary_provider})",
            variable=self._summary_enabled,
        )
        has_cleanup = self._supports_transcript_cleanup()
        self.summary_check.pack(
            anchor="w",
            padx=18,
            pady=(0, 6 if has_cleanup or self.config.silence_autostop_seconds > 0 else 13),
        )
        if has_cleanup:
            self.cleanup_check = ttk.Checkbutton(
                status_card,
                text=f"Guardar transcripción mejorada con {self.config.summary_provider}",
                variable=self._cleanup_enabled,
            )
            self.cleanup_check.pack(
                anchor="w",
                padx=18,
                pady=(0, 6 if self.config.silence_autostop_seconds > 0 else 13),
            )
        if self.config.silence_autostop_seconds > 0:
            minutes = self.config.silence_autostop_seconds / 60.0
            self.silence_check = ttk.Checkbutton(
                status_card,
                text=f"Detener la grabacion tras {minutes:g} min sin audio",
                variable=self._silence_stop_enabled,
            )
            self.silence_check.pack(anchor="w", padx=18, pady=(0, 6))
        self.voice_check = ttk.Checkbutton(
            status_card,
            text=(
                "Preguntar si la reunion continua tras "
                f"{self.config.voice_prompt_seconds / 60:g} min sin voz"
            ),
            variable=self._voice_prompt_enabled,
        )
        self.voice_check.pack(anchor="w", padx=18, pady=(0, 13))

        controls = ttk.Frame(container, style="App.TFrame")
        controls.pack(fill="x", pady=(0, 12))
        self.start_button = ttk.Button(controls, text="Iniciar grabacion", style="Start.TButton", command=self._start)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(
            controls, text="Detener y procesar", style="Stop.TButton", command=self._stop, state="disabled"
        )
        self.stop_button.pack(side="left", padx=(10, 0))
        self.open_folder_button = ttk.Button(
            controls, text="Abrir carpeta de resultados", command=self._open_output_folder, state="disabled"
        )
        self.open_folder_button.pack(side="right")

        self.message_label = ttk.Label(container, text="", wraplength=830, justify="left", foreground="#b54708")
        self.message_label.pack(fill="x", pady=(0, 8))
        ttk.Label(
            container,
            text="La transcripcion se procesa localmente. El resumen, si esta activado, envia el texto al proveedor configurado.",
            foreground="#667085",
            wraplength=830,
        ).pack(anchor="w", side="bottom", pady=(8, 0))

        self._build_meetings_interface(meetings_tab)
        self._build_glossary_interface(self.glossary_tab)

    def _build_meetings_interface(self, parent: ttk.Frame) -> None:
        container = ttk.Frame(parent, style="App.TFrame", padding=(24, 20))
        container.pack(fill="both", expand=True)
        header = ttk.Frame(container, style="App.TFrame")
        header.pack(fill="x", pady=(0, 18))
        ttk.Label(
            header,
            text="REUNIONES",
            font=("Segoe UI", 18, "bold"),
            foreground="#101828",
        ).pack(side="left")
        ttk.Button(
            header,
            text="Actualizar",
            style="Refresh.TButton",
            command=self._refresh_meetings,
        ).pack(side="right")
        self.rename_meeting_button = ttk.Button(
            header,
            text="Cambiar nombre",
            style="Refresh.TButton",
            command=self._rename_selected_meeting,
            state="disabled",
        )
        self.rename_meeting_button.pack(side="right", padx=(0, 8))

        card = self._card(container)
        card.pack(fill="both", expand=True)
        ttk.Label(
            card,
            text="Selecciona una reunión para ver su transcripción o transcribir una grabación pendiente.",
            style="Muted.Card.TLabel",
        ).pack(anchor="w", padx=16, pady=(14, 10))

        table_frame = ttk.Frame(card, style="Card.TFrame")
        table_frame.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        columns = ("title", "date", "duration", "transcript", "improved", "summary")
        self.meetings_table = ttk.Treeview(table_frame, columns=columns, show="headings", height=8)
        self.meetings_table.heading("title", text="Reunión")
        self.meetings_table.heading("date", text="Fecha")
        self.meetings_table.heading("duration", text="Duración")
        self.meetings_table.heading("transcript", text="Cruda")
        self.meetings_table.heading("improved", text="Mejorada")
        self.meetings_table.heading("summary", text="Resumen")
        self.meetings_table.column("title", width=250, anchor="w")
        self.meetings_table.column("date", width=130, anchor="w")
        self.meetings_table.column("duration", width=85, anchor="center")
        self.meetings_table.column("transcript", width=85, anchor="center")
        self.meetings_table.column("improved", width=85, anchor="center")
        self.meetings_table.column("summary", width=90, anchor="center")
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.meetings_table.yview)
        self.meetings_table.configure(yscrollcommand=scrollbar.set)
        self.meetings_table.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.meetings_table.bind("<<TreeviewSelect>>", self._on_meeting_selected)
        self.meetings_table.bind("<ButtonRelease-1>", self._on_meeting_table_click)
        self.meetings_table.bind("<Double-1>", self._on_meeting_table_double_click)

        preview_card = self._card(container)
        preview_card.pack(fill="both", expand=True, pady=(8, 0))
        preview_header = ttk.Frame(preview_card, style="Card.TFrame")
        preview_header.pack(fill="x", padx=16, pady=(12, 8))
        self.preview_title_label = ttk.Label(
            preview_header,
            text="Previsualización de la transcripción",
            style="Title.Card.TLabel",
        )
        self.preview_title_label.pack(side="left")
        self.improved_toggle_button = ttk.Button(
            preview_header,
            text="Ver mejorada",
            command=self._toggle_improved_preview,
            state="disabled",
        )
        self.improved_toggle_button.pack(side="right", padx=(0, 8))
        self.copy_transcript_button = ttk.Button(
            preview_header,
            text="Copiar",
            command=self._copy_selected_transcript,
            state="disabled",
        )
        self.copy_transcript_button.pack(side="right")
        preview_frame = ttk.Frame(preview_card, style="Card.TFrame")
        preview_frame.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        self.transcript_preview = tk.Text(
            preview_frame,
            wrap="word",
            height=8,
            state="disabled",
            background="#ffffff",
            foreground="#344054",
            insertbackground="#344054",
            relief="flat",
            padx=12,
            pady=10,
            font=("Segoe UI", 10),
        )
        self.transcript_preview.tag_configure("h1", font=("Segoe UI", 16, "bold"), foreground="#101828")
        self.transcript_preview.tag_configure("h2", font=("Segoe UI", 13, "bold"), foreground="#101828")
        self.transcript_preview.tag_configure("h3", font=("Segoe UI", 11, "bold"), foreground="#101828")
        self.transcript_preview.tag_configure("bold", font=("Segoe UI", 10, "bold"))
        self.transcript_preview.tag_configure("italic", font=("Segoe UI", 10, "italic"))
        self.transcript_preview.tag_configure("code", font=("Consolas", 10), foreground="#175cd3")
        self.transcript_preview.tag_configure("muted", foreground="#667085")
        self.transcript_preview.tag_configure("bullet", foreground="#067647")
        preview_scrollbar = ttk.Scrollbar(preview_frame, orient="vertical", command=self.transcript_preview.yview)
        self.transcript_preview.configure(yscrollcommand=preview_scrollbar.set)
        self.transcript_preview.pack(side="left", fill="both", expand=True)
        preview_scrollbar.pack(side="right", fill="y")

        footer = ttk.Frame(container, style="App.TFrame")
        footer.pack(fill="x", side="bottom", before=card, pady=(12, 0))
        self.meetings_count_label = ttk.Label(footer, text="0 reuniones", foreground="#667085")
        self.meetings_count_label.pack(side="left")
        self.open_transcript_button = ttk.Button(
            footer,
            text="Abrir archivo MD",
            command=self._open_selected_transcript,
            state="disabled",
        )
        self.open_transcript_button.pack(side="right")
        self.open_summary_button = ttk.Button(
            footer,
            text="Ver resumen",
            command=self._open_selected_summary,
            state="disabled",
        )
        self.open_summary_button.pack(side="right", padx=(0, 8))
        self.optimize_audio_button = ttk.Button(
            footer,
            text="Optimizar / Reintentar MP3",
            command=self._optimize_selected_audio,
            state="disabled",
        )
        self.optimize_audio_button.pack(side="right", padx=(0, 8))
        recovery_row = ttk.Frame(container, style="App.TFrame")
        recovery_row.pack(fill="x", side="bottom", before=footer, pady=(8, 0))
        self.transcribe_audio_button = ttk.Button(
            recovery_row,
            text="Transcribir grabación",
            command=self._transcribe_selected_audio,
            state="disabled",
        )
        self.transcribe_audio_button.pack(side="right")
        self.optimization_label = ttk.Label(container, text="", wraplength=800, foreground="#667085")
        self.optimization_label.pack(fill="x", side="bottom", before=recovery_row, pady=(8, 0))

    def _build_glossary_interface(self, parent: ttk.Frame) -> None:
        container = ttk.Frame(parent, style="App.TFrame", padding=(24, 20))
        container.pack(fill="both", expand=True)
        header = ttk.Frame(container, style="App.TFrame")
        header.pack(fill="x", pady=(0, 18))
        ttk.Label(
            header,
            text="GLOSARIO",
            font=("Segoe UI", 18, "bold"),
            foreground="#101828",
        ).pack(side="left")
        self.glossary_save_button = ttk.Button(
            header,
            text="Guardar cambios",
            style="Refresh.TButton",
            command=self._save_glossary,
        )
        self.glossary_save_button.pack(side="right")

        card = self._card(container)
        card.pack(fill="both", expand=True)
        ttk.Label(
            card,
            text=(
                "Whisper recibe solo los términos correctos como contexto de la transcripción. "
                "Las variantes se corrigen al generar resúmenes y análisis. "
                "Los cambios se aplican a las próximas transcripciones."
            ),
            style="Muted.Card.TLabel",
            wraplength=800,
            justify="left",
        ).pack(anchor="w", padx=16, pady=(14, 10))

        table_frame = ttk.Frame(card, style="Card.TFrame")
        table_frame.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        columns = ("term", "variants")
        self.glossary_table = ttk.Treeview(table_frame, columns=columns, show="headings", height=12)
        self.glossary_table.heading("term", text="Término correcto")
        self.glossary_table.heading("variants", text="Variantes que reemplaza")
        self.glossary_table.column("term", width=270, anchor="w")
        self.glossary_table.column("variants", width=450, anchor="w")
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.glossary_table.yview)
        self.glossary_table.configure(yscrollcommand=scrollbar.set)
        self.glossary_table.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.glossary_table.bind("<Double-1>", lambda _event: self._edit_glossary_entry())
        self.glossary_table.bind("<Delete>", lambda _event: self._delete_glossary_entry())
        self.glossary_table.bind("<<TreeviewSelect>>", lambda _event: self._update_glossary_buttons())

        actions = ttk.Frame(card, style="Card.TFrame")
        actions.pack(fill="x", padx=16, pady=(0, 8))
        self.glossary_add_button = ttk.Button(
            actions, text="Agregar término", command=self._add_glossary_entry
        )
        self.glossary_add_button.pack(side="left")
        self.glossary_edit_button = ttk.Button(
            actions, text="Editar", command=self._edit_glossary_entry, state="disabled"
        )
        self.glossary_edit_button.pack(side="left", padx=(8, 0))
        self.glossary_delete_button = ttk.Button(
            actions, text="Eliminar", command=self._delete_glossary_entry, state="disabled"
        )
        self.glossary_delete_button.pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Recargar", command=self._reload_glossary).pack(side="right")
        ttk.Button(actions, text="Abrir archivo", command=self._open_glossary_file).pack(
            side="right", padx=(0, 8)
        )

        self.glossary_status_label = ttk.Label(
            card, text="", style="Muted.Card.TLabel", wraplength=800, justify="left"
        )
        self.glossary_status_label.pack(anchor="w", padx=16, pady=(0, 14))

    def _refresh_glossary(self) -> None:
        try:
            entries = read_glossary_entries()
        except (OSError, UnicodeError, ValueError) as exc:
            logger.exception("Could not load the transcription glossary")
            self._glossary_entries = []
            self._glossary_dirty = False
            self._render_glossary()
            self._set_glossary_status(f"No se pudo leer el glosario: {exc}")
            return
        self._glossary_entries = entries
        self._glossary_dirty = False
        self._render_glossary()
        self._set_glossary_status(self._glossary_summary_text())

    def _glossary_summary_text(self) -> str:
        count = len(self._glossary_entries)
        noun = "término" if count == 1 else "términos"
        message = f"{count} {noun} · {glossary_path()}"
        if os.getenv("WHISPER_GLOSSARY", "").strip():
            message += (
                "\nWHISPER_GLOSSARY está definido en .env, así que la transcripción ignora este "
                "archivo hasta que quites esa variable."
            )
        return message

    def _render_glossary(self) -> None:
        for item in self.glossary_table.get_children():
            self.glossary_table.delete(item)
        for index, entry in enumerate(self._glossary_entries):
            self.glossary_table.insert(
                "",
                "end",
                iid=str(index),
                values=(entry.term, ", ".join(entry.variants) or "—"),
            )
        self._update_glossary_buttons()

    def _set_glossary_status(self, message: str) -> None:
        self.glossary_status_label.configure(text=message)

    def _update_glossary_buttons(self) -> None:
        state = "normal" if self._glossary_selected_index() is not None else "disabled"
        self.glossary_edit_button.configure(state=state)
        self.glossary_delete_button.configure(state=state)

    def _glossary_selected_index(self) -> int | None:
        selection = self.glossary_table.selection()
        if not selection:
            return None
        try:
            index = int(selection[0])
        except ValueError:
            return None
        return index if 0 <= index < len(self._glossary_entries) else None

    def _add_glossary_entry(self) -> None:
        entry = self._glossary_entry_dialog("Agregar término")
        if entry is None:
            return
        self._glossary_entries.append(entry)
        self._glossary_changed()
        last = str(len(self._glossary_entries) - 1)
        self.glossary_table.selection_set(last)
        self.glossary_table.see(last)

    def _edit_glossary_entry(self) -> None:
        index = self._glossary_selected_index()
        if index is None:
            return
        entry = self._glossary_entry_dialog("Editar término", self._glossary_entries[index], index)
        if entry is None:
            return
        self._glossary_entries[index] = entry
        self._glossary_changed()
        self.glossary_table.selection_set(str(index))

    def _delete_glossary_entry(self) -> None:
        index = self._glossary_selected_index()
        if index is None:
            return
        term = self._glossary_entries[index].term
        if not messagebox.askyesno(
            "Glosario", f"¿Eliminar «{term}» del glosario?", parent=self.root
        ):
            return
        del self._glossary_entries[index]
        self._glossary_changed()

    def _glossary_changed(self) -> None:
        self._glossary_dirty = True
        self._render_glossary()
        self._set_glossary_status(
            f"Cambios sin guardar · {glossary_path()}\n"
            "Pulsa «Guardar cambios» para aplicarlos a las próximas transcripciones."
        )

    def _glossary_entry_dialog(
        self, title: str, entry: GlossaryEntry | None = None, index: int | None = None
    ) -> GlossaryEntry | None:
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.transient(self.root)
        dialog.configure(background="#f4f6f8")
        dialog.resizable(False, False)
        result: list[GlossaryEntry] = []

        body = ttk.Frame(dialog, style="App.TFrame", padding=(22, 18))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Término correcto", foreground="#344054").grid(
            row=0, column=0, sticky="w"
        )
        term_var = tk.StringVar(value=entry.term if entry else "")
        term_entry = ttk.Entry(body, textvariable=term_var, width=48)
        term_entry.grid(row=1, column=0, sticky="ew", pady=(4, 12))
        ttk.Label(body, text="Variantes incorrectas (separadas por coma)", foreground="#344054").grid(
            row=2, column=0, sticky="w"
        )
        variants_var = tk.StringVar(value=", ".join(entry.variants) if entry else "")
        variants_entry = ttk.Entry(body, textvariable=variants_var, width=48)
        variants_entry.grid(row=3, column=0, sticky="ew", pady=(4, 12))
        error_label = ttk.Label(body, text="", foreground="#b54708", wraplength=360, justify="left")
        error_label.grid(row=4, column=0, sticky="w")

        def submit() -> None:
            term = term_var.get().strip()
            if not term:
                error_label.configure(text="Escribe el término correcto.")
                return
            if "|" in term or "," in term:
                error_label.configure(text="El término correcto no puede contener «|» ni comas.")
                return
            variants = tuple(
                part.strip() for part in variants_var.get().split(",") if part.strip()
            )
            if any("|" in variant for variant in variants):
                error_label.configure(text="Las variantes no pueden contener «|».")
                return
            existing = {
                item.term.casefold()
                for position, item in enumerate(self._glossary_entries)
                if position != index
            }
            if term.casefold() in existing:
                error_label.configure(text=f"«{term}» ya está en el glosario.")
                return
            result.append(GlossaryEntry(term, variants))
            dialog.destroy()

        def cancel(*_args: object) -> None:
            dialog.destroy()

        buttons = ttk.Frame(body, style="App.TFrame")
        buttons.grid(row=5, column=0, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="Cancelar", command=cancel).pack(side="left")
        ttk.Button(buttons, text="Guardar", command=submit).pack(side="left", padx=(8, 0))
        dialog.bind("<Return>", lambda _event: submit())
        dialog.bind("<Escape>", cancel)
        term_entry.focus_set()
        dialog.grab_set()
        self.root.wait_window(dialog)
        return result[0] if result else None

    def _reload_glossary(self) -> None:
        if self._glossary_dirty and not messagebox.askyesno(
            "Glosario",
            "Se descartarán los cambios sin guardar. ¿Recargar el archivo?",
            parent=self.root,
        ):
            return
        self._refresh_glossary()

    def _open_glossary_file(self) -> None:
        path = glossary_path()
        if not path.exists():
            messagebox.showwarning(
                "Glosario",
                f"El archivo todavía no existe:\n{path}\n\nGuarda un término para crearlo.",
                parent=self.root,
            )
            return
        if os.name != "nt":
            messagebox.showinfo("Glosario", f"Archivo del glosario:\n{path}", parent=self.root)
            return
        try:
            os.startfile(path)
        except OSError as exc:
            messagebox.showerror("Glosario", f"No se pudo abrir el archivo:\n{exc}", parent=self.root)

    def _save_glossary(self) -> bool:
        try:
            path = save_glossary_entries(self._glossary_entries)
        except (OSError, UnicodeError, ValueError) as exc:
            logger.exception("Could not save the transcription glossary")
            messagebox.showerror("Glosario", f"No se pudo guardar el glosario:\n{exc}", parent=self.root)
            return False
        self._glossary_dirty = False
        try:
            self.config = replace(self.config, initial_prompt=resolve_initial_prompt())
        except (OSError, UnicodeError, ValueError) as exc:
            logger.exception("Could not reload the glossary prompt")
            self._set_glossary_status(
                f"Glosario guardado en {path}, pero no se pudo recargar el prompt: {exc}"
            )
            return True
        self._set_glossary_status(self._glossary_summary_text())
        return True

    def _refresh_meetings(self) -> None:
        entries = list_meetings(self.config.output_root)
        for item in self.meetings_table.get_children():
            self.meetings_table.delete(item)
        self._meeting_entries.clear()
        for index, entry in enumerate(entries):
            item_id = str(index)
            self._meeting_entries[item_id] = entry
            self.meetings_table.insert(
                "",
                "end",
                iid=item_id,
                values=(
                    entry.title,
                    entry.meeting_date.strftime("%d/%m/%Y %H:%M"),
                    format_meeting_duration(entry.duration_seconds),
                    "Ver" if entry.transcript_path.is_file() else "Pendiente",
                    "Ver" if entry.improved_path is not None else "—",
                    "Ver" if entry.summary_path is not None else "—",
                ),
            )
        count = len(entries)
        noun = "reunión" if count == 1 else "reuniones"
        self.meetings_count_label.configure(text=f"{count} {noun}")
        self.open_transcript_button.configure(state="disabled")
        self.open_summary_button.configure(state="disabled")
        self.copy_transcript_button.configure(state="disabled")
        self.rename_meeting_button.configure(state="disabled")
        self.optimize_audio_button.configure(state="disabled")
        self.transcribe_audio_button.configure(state="disabled")
        self.improved_toggle_button.configure(state="disabled", text="Ver mejorada")
        self.preview_title_label.configure(text="Previsualización de la transcripción")
        self._preview_path = None
        self._preview_improved = False
        self._selected_transcript_text = ""
        self._set_transcript_preview("")

    def _on_tab_changed(self, _event: tk.Event[tk.Misc]) -> None:
        if self.notebook.select() == str(self.glossary_tab):
            if not self._glossary_dirty:
                self._refresh_glossary()
            return
        self._refresh_meetings()

    def _on_meeting_selected(self, _event: tk.Event[tk.Misc]) -> None:
        selection = self.meetings_table.selection()
        entry = self._meeting_entries.get(selection[0]) if selection else None
        if entry is None:
            self._selected_transcript_text = ""
            self._preview_path = None
            self._preview_improved = False
            self._set_transcript_preview("")
            self.improved_toggle_button.configure(state="disabled", text="Ver mejorada")
            self.open_transcript_button.configure(state="disabled")
            self.open_summary_button.configure(state="disabled")
            self.copy_transcript_button.configure(state="disabled")
            self.rename_meeting_button.configure(state="disabled")
            self.optimize_audio_button.configure(state="disabled")
            self.transcribe_audio_button.configure(state="disabled")
            return
        has_transcript = entry.transcript_path.is_file()
        if not has_transcript:
            self._selected_transcript_text = ""
            self._preview_path = None
            self._preview_improved = False
            self.improved_toggle_button.configure(
                state="disabled", text="Ver mejorada"
            )
            self._set_transcript_preview(
                "Grabación pendiente de transcripción.\n\n"
                "Pulsa «Transcribir grabación» para procesar el audio guardado localmente. "
                "Si la captura se interrumpió, solo se recuperará el audio disponible."
            )
            self.copy_transcript_button.configure(state="disabled")
        else:
            self._render_transcript_file(entry, improved=False)
            self.improved_toggle_button.configure(
                state="normal" if entry.improved_path is not None else "disabled"
            )
        self.preview_title_label.configure(text=entry.title)
        self.open_transcript_button.configure(state="normal" if has_transcript else "disabled")
        self.open_summary_button.configure(state="normal" if entry.summary_path is not None else "disabled")
        self.rename_meeting_button.configure(state="normal")
        self._update_optimize_button()
        self._update_transcribe_button()

    def _render_transcript_file(self, entry: MeetingEntry, *, improved: bool) -> None:
        path = entry.transcript_path
        if improved:
            if entry.improved_path is None:
                return
            path = entry.improved_path
        try:
            content = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            self._selected_transcript_text = ""
            self._preview_path = None
            self._preview_improved = False
            logger.exception("Could not load meeting transcript %s", path)
            self._set_transcript_preview(f"No se pudo cargar la transcripción:\n{exc}")
            self.copy_transcript_button.configure(state="disabled")
            self.improved_toggle_button.configure(text="Ver mejorada")
            return
        self._selected_transcript_text = content
        self._preview_path = path
        self._preview_improved = improved
        self._set_transcript_preview(content)
        self.copy_transcript_button.configure(state="normal")
        self.improved_toggle_button.configure(text="Ver cruda" if improved else "Ver mejorada")

    def _toggle_improved_preview(self) -> None:
        selection = self.meetings_table.selection()
        entry = self._meeting_entries.get(selection[0]) if selection else None
        if entry is None or entry.improved_path is None:
            return
        self._render_transcript_file(entry, improved=not self._preview_improved)

    def _update_transcribe_button(self) -> None:
        selection = self.meetings_table.selection()
        entry = self._meeting_entries.get(selection[0]) if selection else None
        available = False
        if self._state in {"idle", "ready", "complete", "error"} and entry is not None:
            tracks, mixed_audio = saved_meeting_audio(entry.transcript_path.parent)
            available = not entry.transcript_path.is_file() and (
                mixed_audio is not None or any(path is not None for _label, path in tracks)
            )
        self.transcribe_audio_button.configure(state="normal" if available else "disabled")

    def _transcribe_selected_audio(self) -> None:
        if self._state not in {"idle", "ready", "complete", "error"}:
            messagebox.showwarning(
                "Procesamiento en curso",
                "Espera a que termine la captura o el procesamiento antes de transcribir.",
                parent=self.root,
            )
            return
        selection = self.meetings_table.selection()
        entry = self._meeting_entries.get(selection[0]) if selection else None
        if entry is None:
            return
        output_dir = entry.transcript_path.parent
        if entry.transcript_path.is_file():
            messagebox.showinfo("Transcripción existente", "Esta reunión ya tiene transcripción.", parent=self.root)
            self._update_transcribe_button()
            return
        tracks, mixed_audio = saved_meeting_audio(output_dir)
        sources = [path for _label, path in tracks if path is not None]
        if not sources and mixed_audio is not None:
            sources = [mixed_audio]
        if not sources:
            messagebox.showerror("Audio no disponible", "No se encontró audio guardado para esta reunión.", parent=self.root)
            self._update_transcribe_button()
            return
        if not messagebox.askyesno(
            "Transcribir grabación guardada",
            f"Reunión: {entry.title}\n\n"
            "Se transcribirá localmente el audio disponible:\n"
            + "\n".join(path.name for path in sources)
            + "\n\nLa captura puede estar incompleta. No se generarán resúmenes ni se convertirán "
            "o borrarán audios. No ejecutes esta acción desde otra instancia a la vez.\n¿Continuar?",
            parent=self.root,
        ):
            return
        self.optimization_label.configure(text=f"Transcribiendo grabación: {entry.title}")
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="disabled")
        self._set_status("TRANSCRIBIENDO GRABACIÓN", "Procesando el audio guardado...", "transcribing")
        threading.Thread(target=self._transcribe_selected_audio_worker, args=(output_dir,), daemon=True).start()

    def _transcribe_selected_audio_worker(self, output_dir: Path) -> None:
        try:
            if (output_dir / "transcript_raw.md").is_file():
                raise AudioRecorderError("La reunión ya tiene una transcripción; no se sobrescribió.")
            tracks, mixed_audio = saved_meeting_audio(output_dir)
            if mixed_audio is None and not any(path is not None for _label, path in tracks):
                raise AudioRecorderError("No se encontró audio guardado para transcribir.")
            has_participants = any(label == "Participantes" and path is not None for label, path in tracks)
            diarize = self.config.enable_diarization and (has_participants or mixed_audio is not None)
            transcriber = self._create_transcriber(diarize=diarize)
            transcript = transcriber.transcribe_tracks(tracks, output_dir, fallback_audio=mixed_audio)
            if not transcript.markdown_path.is_file():
                raise AudioRecorderError("La transcripción no generó el archivo Markdown esperado.")
        except Exception as exc:
            logger.exception("Could not transcribe saved meeting audio in %s", output_dir)
            self._messages.put(OperationFailed(str(exc)))
            return
        self._messages.put(TranscriptionComplete(output_dir, transcript.markdown_path))

    def _update_optimize_button(self) -> None:
        selection = self.meetings_table.selection()
        entry = self._meeting_entries.get(selection[0]) if selection else None
        available = (
            self._state in {"idle", "ready", "complete", "error"}
            and entry is not None
            and any(entry.transcript_path.parent.glob("*.wav"))
        )
        self.optimize_audio_button.configure(state="normal" if available else "disabled")

    def _optimize_selected_audio(self) -> None:
        if self._state not in {"idle", "ready", "complete", "error"}:
            messagebox.showwarning(
                "Procesamiento en curso",
                "Espera a que termine la captura o el procesamiento antes de optimizar audio.",
                parent=self.root,
            )
            return
        selection = self.meetings_table.selection()
        entry = self._meeting_entries.get(selection[0]) if selection else None
        if entry is None:
            return
        output_dir = entry.transcript_path.parent
        if not any(output_dir.glob("*.wav")):
            self.optimization_label.configure(text="Esta reunión no tiene archivos WAV pendientes.")
            self._update_optimize_button()
            return
        if not messagebox.askyesno(
            "Optimizar audio",
            "Se convertirán los WAV a MP3 y se borrará cada WAV solo después de validar su MP3.\n"
            "No se volverá a transcribir ni generar el resumen. ¿Continuar?",
            parent=self.root,
        ):
            return
        self.optimization_label.configure(text=f"Optimizando audio de: {entry.title}")
        self.start_button.configure(state="disabled")
        self._set_status("OPTIMIZANDO AUDIO", "Convirtiendo los WAV de la reunión seleccionada...", "optimizing")
        threading.Thread(target=self._optimize_selected_audio_worker, args=(output_dir,), daemon=True).start()

    def _optimize_selected_audio_worker(self, output_dir: Path) -> None:
        try:
            report = optimize_wav_files(output_dir)
        except Exception as exc:
            logger.exception("Could not optimize meeting audio in %s", output_dir)
            report = AudioOptimizationReport(converted=(), warnings=(f"No se pudo completar la optimización: {exc}",))
        self._messages.put(AudioOptimizationComplete(output_dir, report))

    def _rename_selected_meeting(self) -> None:
        selection = self.meetings_table.selection()
        if not selection:
            return
        item_id = selection[0]
        entry = self._meeting_entries.get(item_id)
        if entry is None:
            return

        new_title = simpledialog.askstring(
            "Cambiar nombre de la reunión",
            "Escribe el nuevo nombre:",
            initialvalue=entry.title,
            parent=self.root,
        )
        if new_title is None:
            return
        new_title = new_title.strip()
        if not new_title:
            messagebox.showwarning(
                "Nombre no válido",
                "El nombre de la reunión no puede quedar vacío.",
                parent=self.root,
            )
            return
        if new_title == entry.title:
            return

        title_path = entry.transcript_path.parent / MEETING_TITLE_FILENAME
        try:
            title_path.write_text(new_title + "\n", encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            logger.exception("Could not save manual meeting title to %s", title_path)
            messagebox.showerror(
                "No se pudo cambiar el nombre",
                f"No se pudo guardar el nuevo nombre de la reunión:\n{exc}",
                parent=self.root,
            )
            return

        self._meeting_entries[item_id] = MeetingEntry(
            title=new_title,
            meeting_date=entry.meeting_date,
            duration_seconds=entry.duration_seconds,
            transcript_path=entry.transcript_path,
            summary_path=entry.summary_path,
            improved_path=entry.improved_path,
        )
        values = self.meetings_table.item(item_id, "values")
        self.meetings_table.item(item_id, values=(new_title, *values[1:]))
        self.preview_title_label.configure(text=new_title)

    def _set_transcript_preview(self, content: str) -> None:
        self.transcript_preview.configure(state="normal")
        self.transcript_preview.delete("1.0", "end")
        for line in content.splitlines():
            heading = re.match(r"^(#{1,6})\s+(.*)$", line)
            if heading:
                tag = "h1" if len(heading.group(1)) == 1 else "h2" if len(heading.group(1)) == 2 else "h3"
                self._insert_markdown_inline(heading.group(2), (tag,))
            elif re.match(r"^\s*(?:---+|\*\*\*+|___+)\s*$", line):
                self.transcript_preview.insert("end", "────────────────────────────\n", ("muted",))
                continue
            else:
                bullet = re.match(r"^(\s*)([-*+]|\d+\.)\s+(.*)$", line)
                if bullet:
                    self.transcript_preview.insert("end", f"{bullet.group(1)}{bullet.group(2)} ", ("bullet",))
                    self._insert_markdown_inline(bullet.group(3))
                else:
                    quote = re.match(r"^\s*>\s?(.*)$", line)
                    if quote:
                        self.transcript_preview.insert("end", "│ ", ("muted",))
                        self._insert_markdown_inline(quote.group(1), ("muted",))
                    else:
                        self._insert_markdown_inline(line)
            self.transcript_preview.insert("end", "\n")
        self.transcript_preview.configure(state="disabled")

    def _insert_markdown_inline(self, text: str, base_tags: tuple[str, ...] = ()) -> None:
        pattern = re.compile(r"(\*\*.+?\*\*|__.+?__|`[^`]+`|\*[^*]+\*|_[^_]+_)")
        offset = 0
        for match in pattern.finditer(text):
            if match.start() > offset:
                self.transcript_preview.insert("end", text[offset : match.start()], base_tags)
            token = match.group()
            if token.startswith(("**", "__")):
                rendered, tags = token[2:-2], (*base_tags, "bold")
            elif token.startswith("`"):
                rendered, tags = token[1:-1], (*base_tags, "code")
            else:
                rendered, tags = token[1:-1], (*base_tags, "italic")
            self.transcript_preview.insert("end", rendered, tags)
            offset = match.end()
        if offset < len(text):
            self.transcript_preview.insert("end", text[offset:], base_tags)

    def _on_meeting_table_click(self, event: tk.Event[tk.Misc]) -> None:
        item_id = self.meetings_table.identify_row(event.y)
        if item_id:
            self.meetings_table.selection_set(item_id)
            column = self.meetings_table.identify_column(event.x)
            if column == "#4":
                entry = self._meeting_entries.get(item_id)
                if entry is not None and entry.transcript_path.is_file():
                    self._render_transcript_file(entry, improved=False)
                    self._open_selected_transcript()
            elif column == "#5":
                entry = self._meeting_entries.get(item_id)
                if entry is not None and entry.improved_path is not None:
                    self._render_transcript_file(entry, improved=True)
                    self._open_selected_transcript()
            elif column == "#6":
                self._open_selected_summary()

    def _on_meeting_table_double_click(self, _event: tk.Event[tk.Misc]) -> None:
        self._on_meeting_selected(_event)

    def _open_selected_transcript(self) -> None:
        selection = self.meetings_table.selection()
        if not selection:
            return
        entry = self._meeting_entries.get(selection[0])
        if entry is None:
            return
        target = self._preview_path if self._preview_path is not None else entry.transcript_path
        if not target.is_file():
            messagebox.showerror("Archivo no encontrado", "La transcripción seleccionada ya no existe.", parent=self.root)
            self._refresh_meetings()
            return
        try:
            os.startfile(target)
        except OSError as exc:
            logger.exception("Could not open meeting transcript %s", target)
            messagebox.showerror("No se pudo abrir el archivo", str(exc), parent=self.root)

    def _open_selected_summary(self) -> None:
        selection = self.meetings_table.selection()
        if not selection:
            return
        entry = self._meeting_entries.get(selection[0])
        if entry is None or entry.summary_path is None or not entry.summary_path.is_file():
            messagebox.showerror("Resumen no disponible", "Esta reunión no tiene un archivo de resumen.", parent=self.root)
            self._refresh_meetings()
            return
        try:
            os.startfile(entry.summary_path)
        except OSError as exc:
            logger.exception("Could not open meeting summary %s", entry.summary_path)
            messagebox.showerror("No se pudo abrir el resumen", str(exc), parent=self.root)

    def _copy_selected_transcript(self) -> None:
        selection = self.meetings_table.selection()
        if not selection or not self._selected_transcript_text:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(self._selected_transcript_text)
        entry = self._meeting_entries.get(selection[0])
        if entry is not None:
            self.preview_title_label.configure(text=f"{entry.title} — copiada")

    @staticmethod
    def _card(parent: tk.Widget) -> ttk.Frame:
        return ttk.Frame(parent, style="Card.TFrame")

    def _build_meter_card(
        self, parent: tk.Widget, title: str, description: str, style_name: str
    ) -> tuple[ttk.Progressbar, ttk.Label, ttk.Label]:
        card = self._card(parent)
        card.pack(fill="x", pady=(0, 12))
        row = ttk.Frame(card, style="Card.TFrame")
        row.pack(fill="x", padx=18, pady=(13, 5))
        ttk.Label(row, text=title, style="Title.Card.TLabel").pack(side="left")
        signal_label = ttk.Label(row, text="SIN SEÑAL", style="Muted.Card.TLabel")
        signal_label.pack(side="right")
        ttk.Label(card, text=description, style="Muted.Card.TLabel").pack(anchor="w", padx=18)
        meter_row = ttk.Frame(card, style="Card.TFrame")
        meter_row.pack(fill="x", padx=18, pady=(8, 15))
        meter = ttk.Progressbar(
            meter_row,
            maximum=1.0,
            mode="determinate",
            style=f"{style_name}.Horizontal.TProgressbar",
        )
        meter.pack(side="left", fill="x", expand=True)
        level_label = ttk.Label(meter_row, text="-inf dBFS", style="Muted.Card.TLabel", width=13, anchor="e")
        level_label.pack(side="right", padx=(12, 0))
        return meter, level_label, signal_label

    def _refresh_devices(self) -> None:
        if self._state not in {"idle", "ready", "complete", "error"}:
            messagebox.showwarning(
                "Operación en curso",
                "No se pueden actualizar dispositivos durante la captura o el procesamiento.",
                parent=self.root,
            )
            return
        from core.wasapi_loopback import list_loopback_devices

        self.message_label.configure(text="")
        errors: list[str] = []
        try:
            loopback_devices = list_loopback_devices()
        except (AudioRecorderError, OSError, RuntimeError, ValueError) as exc:
            loopback_devices = []
            errors.append(f"No se pudieron consultar salidas WASAPI: {exc}")

        self._loopback_devices = {
            _device_label(device.index, device.clean_name): device.index for device in loopback_devices
        }
        self._loopback_device_names = {
            _device_label(device.index, device.clean_name): device.clean_name for device in loopback_devices
        }
        loopback_values = list(self._loopback_devices)
        self.system_combo.configure(values=loopback_values)
        if loopback_values:
            default_device = next((device for device in loopback_devices if device.is_default), loopback_devices[0])
            self.system_combo.set(_device_label(default_device.index, default_device.clean_name))
        else:
            self.system_combo.set("")
            errors.append("No hay una salida WASAPI disponible para capturar el audio de la reunion.")

        try:
            devices = sd.query_devices()
            self._microphone_devices = {
                _device_label(index, str(device["name"])): index
                for index, device in enumerate(devices)
                if int(device["max_input_channels"]) > 0
            }
            microphone_values = list(self._microphone_devices)
        except (sd.PortAudioError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            self._microphone_devices = {}
            microphone_values = []
            errors.append(f"No se pudieron consultar los microfonos: {exc}")

        self.microphone_combo.configure(values=microphone_values)
        if microphone_values:
            try:
                default_index = MeetingAudioRecorder.default_wasapi_input()
            except (sd.PortAudioError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                default_index = None
                errors.append(f"No se pudo detectar el microfono WASAPI predeterminado: {exc}")
            default_label = next(
                (label for label, index in self._microphone_devices.items() if index == default_index),
                microphone_values[0],
            )
            self.microphone_combo.set(default_label)
        else:
            self.microphone_combo.set("")
            errors.append("No hay microfonos de entrada disponibles.")

        self._set_status("LISTO PARA GRABAR", "Elige las fuentes de audio antes de iniciar.", "ready")
        self.start_button.configure(state="normal" if loopback_values and microphone_values else "disabled")
        if errors:
            self.message_label.configure(text="\n".join(errors))

    def _set_status(self, title: str, detail: str, state: str) -> None:
        self._state = state
        self.status_label.configure(text=title)
        self.phase_label.configure(text=detail)
        self._update_progress_bar(state)
        self._set_device_controls_enabled(state in {"idle", "ready", "complete", "error"})
        self._sync_recording_popup()
        self._update_optimize_button()
        self._update_transcribe_button()

    def _update_progress_bar(self, state: str) -> None:
        if state in {"starting", "stopping", "transcribing", "summarizing", "optimizing"}:
            if state == "transcribing" and self._progress_determinate:
                return
            self._progress_determinate = False
            self.progress_bar.stop()
            self.progress_bar.configure(mode="indeterminate", value=0.0)
            self.progress_bar.start(14)
            return
        self._progress_determinate = False
        self.progress_bar.stop()
        self.progress_bar.configure(mode="determinate", maximum=100.0, value=0.0)

    def _on_root_unmapped(self, event: tk.Event[tk.Misc]) -> None:
        if event.widget is self.root:
            self.root.after_idle(self._sync_recording_popup)

    def _on_root_mapped(self, event: tk.Event[tk.Misc]) -> None:
        if event.widget is self.root:
            self.root.after_idle(self._sync_recording_popup)

    def _sync_recording_popup(self) -> None:
        if self._state != "recording" or self.root.state() != "iconic":
            self._close_recording_popup()
            return
        if self._recording_popup is None:
            try:
                self._show_recording_popup()
            except tk.TclError:
                logger.exception("Could not display the minimized recording status window")
                self._close_recording_popup()

    def _show_recording_popup(self) -> None:
        popup = tk.Toplevel(self.root)
        self._recording_popup = popup
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(background="#ffffff")
        popup.resizable(False, False)
        popup.update_idletasks()
        x_position = max(0, popup.winfo_screenwidth() - 330)
        y_position = max(0, popup.winfo_screenheight() - 180)
        popup.geometry(f"310x132+{x_position}+{y_position}")

        card = tk.Frame(
            popup,
            background="#ffffff",
            highlightbackground="#d0d5dd",
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        card.pack(fill="both", expand=True)
        self._popup_status_label = tk.Label(
            card,
            text="●  GRABACIÓN ACTIVA",
            background="#ffffff",
            foreground="#b42318",
            font=("Segoe UI", 10, "bold"),
        )
        self._popup_status_label.pack(anchor="w")
        self._popup_timer_label = tk.Label(
            card,
            text=self.timer_label.cget("text"),
            background="#ffffff",
            foreground="#101828",
            font=("Segoe UI", 20, "bold"),
        )
        self._popup_timer_label.pack(anchor="w", pady=(3, 4))
        tk.Button(
            card,
            text="Volver a la ventana",
            command=self._restore_main_window,
            font=("Segoe UI", 9),
        ).pack(anchor="e")

    def _close_recording_popup(self) -> None:
        popup = self._recording_popup
        self._recording_popup = None
        self._popup_timer_label = None
        self._popup_status_label = None
        if popup is not None and popup.winfo_exists():
            popup.destroy()

    def _restore_main_window(self) -> None:
        self._close_recording_popup()
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _set_device_controls_enabled(self, enabled: bool) -> None:
        device_state = "readonly" if enabled else "disabled"
        self.system_combo.configure(state=device_state)
        self.microphone_combo.configure(state=device_state)
        self.summary_check.configure(state="normal" if enabled else "disabled")

    def _start(self) -> None:
        if self._state not in {"idle", "ready", "complete", "error"}:
            return
        if self.system_combo.get() not in self._loopback_devices:
            messagebox.showerror("Falta la salida de audio", "Selecciona una salida de audio valida.", parent=self.root)
            return
        if self.microphone_combo.get() not in self._microphone_devices:
            messagebox.showerror("Falta el microfono", "Selecciona un microfono valido.", parent=self.root)
            return

        output_dir = self.config.output_root / datetime.now().strftime("%Y%m%d_%H%M%S")
        self._output_dir = output_dir
        self._selected_system_label = self.system_combo.get()
        self._recorder = MeetingAudioRecorder(
            output_dir=output_dir,
            target_sample_rate=self.config.sample_rate,
            target_channels=self.config.channels,
            devices=AudioDeviceSelection(microphone_device=self._microphone_devices[self.microphone_combo.get()]),
            backend="wasapi-loopback",
            loopback_device_index=self._loopback_devices[self.system_combo.get()],
            loopback_device_name=self._loopback_device_names[self.system_combo.get()],
            stall_seconds=self.config.loopback_stall_seconds,
        )
        self.message_label.configure(text="")
        self._recording_notice = None
        self._auto_stop_notice = None
        self._popup_notice = None
        self._free_disk_checked_at = None
        self.timer_label.configure(text="00:00:00")
        self._reset_meters()
        self._set_status("INICIANDO CAPTURA", "Abriendo las fuentes de audio seleccionadas...", "starting")
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="disabled")
        threading.Thread(target=self._start_recording_worker, daemon=True).start()

    def _start_recording_worker(self) -> None:
        assert self._recorder is not None
        try:
            device = self._recorder.start()
            name = device.clean_name if device is not None else self._selected_system_label
            self._messages.put(RecordingStarted(name))
        except Exception as exc:
            logger.exception("Could not start meeting recording")
            self._messages.put(OperationFailed(str(exc)))

    def _stop(self) -> None:
        if self._recorder is None or self._state != "recording":
            return
        self._close_voice_prompt()
        self._session_summary_enabled = self._summary_enabled.get()
        self._session_cleanup_enabled = self._supports_transcript_cleanup() and self._cleanup_enabled.get()
        self._set_status("GUARDANDO AUDIO", "Cerrando la captura y preparando el archivo de audio...", "stopping")
        self.stop_button.configure(state="disabled")
        self.start_button.configure(state="disabled")
        threading.Thread(target=self._process_recording_worker, daemon=True).start()

    def _process_recording_worker(self) -> None:
        recorder = self._recorder
        output_dir = self._output_dir
        if recorder is None or output_dir is None:
            self._messages.put(OperationFailed("No hay una grabacion activa para procesar."))
            return
        # Las factorías se resuelven aquí para que los parches de los tests, que
        # apuntan a este módulo, sigan interceptando transcripción y resumen.
        MeetingSession(
            recorder=recorder,
            output_dir=output_dir,
            config=self.config,
            options=MeetingSessionOptions(
                summary_enabled=self._session_summary_enabled,
                cleanup_enabled=self._session_cleanup_enabled,
            ),
            emit=self._messages.put,
            create_transcriber=self._create_transcriber,
            summarizer_factory=MeetingSummarizer,
            summary_config_factory=SummaryConfig,
            optimize=self._optimize_audio_after_processing,
            log=logger,
        ).run()

    def _supports_transcript_cleanup(self) -> bool:
        """The Google provider has no cleanup pass, so it cannot improve transcripts."""

        return self.config.summary_provider.lower().strip() != "google"

    def _create_transcriber(self, *, diarize: bool) -> FasterWhisperTranscriber:
        transcriber = FasterWhisperTranscriber(
            TranscriptionConfig(
                model_size=self.config.whisper_model,
                device=self.config.whisper_device,
                compute_type=self.config.whisper_compute_type,
                language=self.config.language,
                allow_cpu_fallback=self.config.allow_cpu_fallback,
                initial_prompt=self.config.initial_prompt,
                use_whisperx=diarize,
                diarize=diarize,
                hf_token=os.getenv("HF_TOKEN"),
            )
        )
        return transcriber

    def _optimize_audio_after_processing(self, output_dir: Path) -> AudioOptimizationReport:
        return optimize_meeting_audio(output_dir, self._messages.put)

    def _poll_messages(self) -> None:
        try:
            self._drain_messages()
        except Exception:  # a UI failure must not stop the message pump
            logger.exception("Could not process a meeting-control message")
        finally:
            self.root.after(120, self._poll_messages)

    def _drain_messages(self) -> None:
        while True:
            try:
                message = self._messages.get_nowait()
            except queue.Empty:
                break
            if isinstance(message, RecordingStarted):
                self._set_status("GRABANDO", f"Capturando audio del sistema: {message.system_name}", "recording")
                self.stop_button.configure(state="normal")
            elif isinstance(message, CaptureSaved):
                auto_stop_notice = self._take_auto_stop_notice()
                lines = [auto_stop_notice] if auto_stop_notice else []
                lines.extend(message.warnings)
                warning_text = "\n".join(lines)
                detail = f"Audio guardado: {message.audio_path}"
                self.message_label.configure(text=warning_text)
                self._recording_notice = warning_text or None
                self.open_folder_button.configure(state="normal")
                self._set_status("AUDIO GUARDADO", detail, "transcribing")
            elif isinstance(message, ProcessingPhase):
                self._set_status(message.title, message.detail, message.state)
            elif isinstance(message, TranscriptionProgress):
                if self._state == "transcribing" and message.total_seconds > 0:
                    self._progress_determinate = True
                    self.progress_bar.stop()
                    self.progress_bar.configure(mode="determinate", maximum=message.total_seconds)
                    self.progress_bar.configure(value=message.processed_seconds)
                    percent = min(int(message.processed_seconds / message.total_seconds * 100), 100)
                    self.phase_label.configure(
                        text=(
                            f"Transcribiendo audio: {percent}% "
                            f"({format_elapsed(message.processed_seconds)} de "
                            f"{format_elapsed(message.total_seconds)})"
                        )
                    )
            elif isinstance(message, TranscriptionComplete):
                detail = f"Transcripción guardada: {message.transcript}"
                self.message_label.configure(text=detail)
                self.optimization_label.configure(text=detail)
                self._output_dir = message.output_dir
                self.open_folder_button.configure(state="normal")
                self.start_button.configure(
                    state="normal" if self._loopback_devices and self._microphone_devices else "disabled"
                )
                self.stop_button.configure(state="disabled")
                self._set_status("TRANSCRIPCIÓN COMPLETA", "El audio original se conservó sin cambios.", "complete")
                self._refresh_meetings()
                for item_id, entry in self._meeting_entries.items():
                    if entry.transcript_path.parent == message.output_dir:
                        self.meetings_table.selection_set(item_id)
                        self.meetings_table.see(item_id)
                        self._on_meeting_selected(tk.Event())
                        break
            elif isinstance(message, AudioOptimizationComplete):
                details = [
                    f"Carpeta: {message.output_dir}",
                    f"Archivos convertidos a MP3: {len(message.report.converted)}.",
                    *message.report.warnings,
                ]
                self.optimization_label.configure(text="\n".join(details))
                self.start_button.configure(
                    state="normal" if self._loopback_devices and self._microphone_devices else "disabled"
                )
                self._refresh_meetings()
                self._set_status(
                    "OPTIMIZACIÓN CON ADVERTENCIAS" if message.report.warnings else "AUDIO OPTIMIZADO",
                    "Consulta el resultado en la pestaña Reuniones.",
                    "error" if message.report.warnings else "complete",
                )
                if message.report.warnings:
                    messagebox.showwarning("Optimización de audio", "\n".join(details), parent=self.root)
            elif isinstance(message, CloudSyncComplete):
                # Written where the storage outcome already goes: the meeting is
                # complete either way, but the client's registry is what the
                # consultant reads next.
                self.optimization_label.configure(text=f"Supabase: {message.detail}")
                if not message.ok:
                    logger.warning("Supabase upload failed for %s: %s", message.output_dir, message.detail)
            elif isinstance(message, MeetingComplete):
                details = [f"Transcripcion: {message.transcript}"]
                if message.report is not None:
                    details.append(f"Resumen: {message.report}")
                if message.analysis is not None:
                    details.append(f"Analisis: {message.analysis}")
                if message.storage_optimization.converted:
                    details.append(
                        f"Audio optimizado: {len(message.storage_optimization.converted)} archivo(s) MP3."
                    )
                details.extend(message.storage_optimization.warnings)
                self.message_label.configure(text="\n".join(details))
                self._output_dir = message.output_dir
                self._refresh_meetings()
                self.open_folder_button.configure(state="normal")
                self.start_button.configure(state="normal")
                self.stop_button.configure(state="disabled")
                self._set_status("REUNION PROCESADA", "La captura, transcripcion y tareas seleccionadas terminaron.", "complete")
                self._recorder = None
                if self._close_after_processing:
                    self.root.destroy()
                    return
            elif isinstance(message, OperationProgress):
                # The report stage reports percentages, and a stray message here
                # used to end up in the error branch as an AttributeError.
                if message.detail:
                    self.phase_label.configure(text=message.detail)
                    if self._state == "summarizing" or self._state == "optimizing":
                        self.progress_bar.configure(mode="determinate", maximum=100)
                        self.progress_bar.configure(value=message.percent or 0)
            elif isinstance(message, OperationFailed):
                details = [f"Error: {message.message}", *message.storage_optimization.warnings]
                error_details = "\n".join(details)
                self.message_label.configure(text=error_details)
                self.start_button.configure(state="normal" if self._loopback_devices and self._microphone_devices else "disabled")
                self.stop_button.configure(state="disabled")
                self._set_status("OCURRIO UN ERROR", "Revisa el mensaje para ver el motivo y corregirlo.", "error")
                self._recorder = None
                self._refresh_meetings()
                self.optimization_label.configure(text=error_details)
                messagebox.showerror("Error de procesamiento", error_details, parent=self.root)

    def _update_live_status(self) -> None:
        try:
            self._refresh_live_status()
        except Exception:  # the recording watch must survive a transient UI error
            logger.exception("Could not update the live recording status")
        finally:
            self.root.after(250, self._update_live_status)

    def _refresh_live_status(self) -> None:
        recorder = self._recorder
        if recorder is not None and self._state in {"recording", "stopping"}:
            elapsed = recorder.elapsed_seconds()
            formatted_elapsed = format_elapsed(elapsed)
            self.timer_label.configure(text=formatted_elapsed)
            if self._popup_timer_label is not None:
                self._popup_timer_label.configure(text=formatted_elapsed)
            levels = recorder.levels()
            peaks = recorder.session_peaks()
            self._update_meter(
                self.system_meter,
                self.system_level_text,
                self.system_signal_text,
                levels.get("system", 0.0),
                peaks.get("system", 0.0),
            )
            self._update_meter(
                self.microphone_meter,
                self.microphone_level_text,
                self.microphone_signal_text,
                levels.get("microphone", 0.0),
                peaks.get("microphone", 0.0),
            )
            if self._state == "recording":
                self._update_recording_notices(recorder)

    def _update_recording_notices(self, recorder: MeetingAudioRecorder) -> None:
        """Apply the watch decision for the current state of the capture."""

        decision = self._watch.evaluate(
            self._capture_snapshot(recorder),
            silence_autostop_enabled=self._silence_stop_enabled.get(),
            voice_prompt_enabled=self._voice_prompt_enabled.get(),
        )
        self._apply_capture_decision(recorder, decision)

    def _capture_snapshot(self, recorder: MeetingAudioRecorder) -> CaptureSnapshot:
        return CaptureSnapshot(
            elapsed_seconds=recorder.elapsed_seconds(),
            silence_seconds=recorder.silence_seconds(),
            voice_silence_seconds=recorder.voice_silence_seconds(),
            has_audio_activity=recorder.has_audio_activity(),
            has_voice_activity=recorder.has_voice_activity(),
            system_stalled_seconds=recorder.system_stalled_seconds(),
            system_voice_silence_seconds=recorder.system_voice_silence_seconds(),
            has_system_voice=recorder.has_system_voice(),
            free_disk_gb=self._current_free_disk_gb(),
        )

    def _current_free_disk_gb(self) -> float | None:
        """Re-read free space at most every 10 s; it changes slowly."""

        now = time.monotonic()
        if self._free_disk_checked_at is None or now - self._free_disk_checked_at >= 10.0:
            self._free_disk_checked_at = now
            self._free_disk_gb = free_disk_gb(self._output_dir or self.config.output_root)
        return self._free_disk_gb

    def _apply_capture_decision(
        self, recorder: MeetingAudioRecorder, decision: CaptureDecision
    ) -> None:
        if decision.notice != self._recording_notice:
            self._recording_notice = decision.notice
            self.message_label.configure(text=decision.notice or "")
        if decision.popup != self._popup_notice:
            self._update_popup_notice(decision.popup)
        if decision.stops_recording:
            logger.warning("Stopping the meeting recording: %s", decision.stop_reason)
            self._auto_stop_notice = decision.stop_reason
            self._close_voice_prompt()
            self._stop()
            return
        if decision.prompt_voice:
            if self._voice_prompt is None:
                self._show_voice_prompt(recorder.voice_silence_seconds())
        elif decision.dismiss_voice_prompt:
            self._close_voice_prompt()

    def _show_voice_prompt(self, silence: float) -> None:
        """Ask whether the meeting continues, without blocking the capture."""

        try:
            window = tk.Toplevel(self.root)
        except tk.TclError:
            logger.exception("Could not display the meeting-continuation prompt")
            return
        self._voice_prompt = window
        window.title("?Contin?a la reuni?n?")
        window.attributes("-topmost", True)
        window.resizable(False, False)
        window.configure(background="#ffffff")
        card = tk.Frame(window, background="#ffffff", padx=18, pady=14)
        card.pack(fill="both", expand=True)
        tk.Label(
            card,
            text="?  NO SE DETECTA VOZ",
            background="#ffffff",
            foreground="#b54708",
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor="w")
        tk.Label(
            card,
            text=(
                f"No hay voz humana desde hace {format_elapsed(silence)}.\n"
                "La grabacion sigue en curso."
            ),
            background="#ffffff",
            foreground="#344054",
            justify="left",
            font=("Segoe UI", 10),
        ).pack(anchor="w", pady=(6, 12))
        buttons = tk.Frame(card, background="#ffffff")
        buttons.pack(fill="x")
        tk.Button(
            buttons, text="Si, continua la reunion", command=self._continue_after_voice_prompt
        ).pack(side="left")
        tk.Button(buttons, text="Detener y procesar", command=self._stop_after_voice_prompt).pack(
            side="right"
        )
        window.protocol("WM_DELETE_WINDOW", self._continue_after_voice_prompt)
        window.update_idletasks()
        x_position = max(0, window.winfo_screenwidth() - 420)
        y_position = max(0, window.winfo_screenheight() - 300)
        window.geometry(f"+{x_position}+{y_position}")

    def _continue_after_voice_prompt(self) -> None:
        recorder = self._recorder
        silence = recorder.voice_silence_seconds() if recorder is not None else 0.0
        self._watch.snooze_voice_prompt(silence)
        self._close_voice_prompt()

    def _stop_after_voice_prompt(self) -> None:
        self._close_voice_prompt()
        self._stop()

    def _close_voice_prompt(self) -> None:
        window = self._voice_prompt
        self._voice_prompt = None
        if window is not None:
            try:
                window.destroy()
            except tk.TclError:
                pass

    def _take_auto_stop_notice(self) -> str | None:
        notice = self._auto_stop_notice
        self._auto_stop_notice = None
        return notice

    def _update_popup_notice(self, text: str | None) -> None:
        self._popup_notice = text
        label = self._popup_status_label
        if label is None:
            return
        try:
            label.configure(text=text or "?  GRABACI?N ACTIVA")
        except tk.TclError:  # the popup was destroyed between the check and the update
            self._popup_status_label = None

    @staticmethod
    def _update_meter(
        meter: ttk.Progressbar,
        level_label: ttk.Label,
        signal_label: ttk.Label,
        current_level: float,
        session_peak: float,
    ) -> None:
        meter.configure(value=min(max(current_level, 0.0), 1.0))
        level_label.configure(text=_dbfs(current_level))
        if session_peak < SILENCE_PEAK:
            signal_label.configure(text="SIN SEÑAL")
        elif session_peak < VERY_LOW_PEAK:
            signal_label.configure(text="SEÑAL BAJA")
        else:
            signal_label.configure(text="RECIBIENDO AUDIO")

    def _reset_meters(self) -> None:
        for meter, level_label, signal_label in (
            (self.system_meter, self.system_level_text, self.system_signal_text),
            (self.microphone_meter, self.microphone_level_text, self.microphone_signal_text),
        ):
            meter.configure(value=0.0)
            level_label.configure(text="-inf dBFS")
            signal_label.configure(text="SIN SEÑAL")

    def _open_output_folder(self) -> None:
        if self._output_dir is not None and self._output_dir.exists():
            os.startfile(self._output_dir)

    def _on_close(self) -> None:
        if self._glossary_dirty:
            save_glossary = messagebox.askyesnocancel(
                "Glosario",
                "Hay cambios sin guardar en el glosario.\n\n"
                "• Sí: guardarlos antes de cerrar.\n"
                "• No: descartarlos.",
                parent=self.root,
            )
            if save_glossary is None:
                return
            if save_glossary and not self._save_glossary():
                return
        if self._state == "recording":
            should_stop = messagebox.askyesno(
                "Detener grabacion",
                "Hay una grabacion activa. ¿Quieres detenerla y procesarla antes de cerrar?",
                parent=self.root,
            )
            if should_stop:
                self._close_after_processing = True
                self._stop()
            return
        if self._state in {"starting", "stopping", "transcribing", "summarizing", "optimizing"}:
            force_close = messagebox.askyesno(
                "Procesamiento en curso",
                "Hay un proceso en ejecución.\n\n"
                "• Sí: cerrar el programa y terminar el proceso (se perderá el progreso).\n"
                "• No: seguir esperando a que termine y conservar los resultados.",
                icon="warning",
                parent=self.root,
            )
            if force_close:
                self._close_recording_popup()
                self.root.destroy()
                # The worker threads run native faster-whisper/ctranslate2 code
                # that does not respond to normal thread shutdown, so force the
                # process to exit to actually terminate the running process.
                os._exit(0)
            return
        self.root.destroy()


def show_startup_error(message: str) -> None:
    """Show a startup problem without leaving a window behind to close."""

    root = tk.Tk()
    root.withdraw()
    messagebox.showerror("Asistente de reuniones", message, parent=root)
    root.destroy()


def run_gui(config: AppConfig) -> int:
    """Create the desktop application and run its Tk event loop."""

    configure_logging()
    _configure_windows_app_identity()
    root = tk.Tk()
    MeetingControlApp(root, config)
    root.mainloop()
    return 0
