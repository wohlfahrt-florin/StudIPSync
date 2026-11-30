"""Modern Windows desktop interface for StudIPSync."""

import argparse
import ctypes
from datetime import datetime
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading

import customtkinter as ctk
from dotenv import dotenv_values, set_key
from PIL import Image
from tkinter import BooleanVar, messagebox

from . import __version__
from .app_paths import PROJECT_DIR, bundled_credentials_path, clear_user_data, data_dir
from .drive_client import pick_drive_folder
from .sync import synchronize
from .task_scheduler import create_daily_task, daily_task_is_enabled, delete_daily_task


APP_NAME = "Stud.IPSync"
APP_VERSION = __version__
COLORS = {
    "background": "#f7f8f5",
    "surface": "#ffffff",
    "ink": "#172019",
    "muted": "#68736b",
    "line": "#dfe5df",
    "green": "#2f6b4f",
    "green_dark": "#1f513a",
    "green_light": "#e3eee5",
    "log": "#f2f5f1",
    "red_light": "#fde3e3",
    "red": "#a52a2a",
    "red_hover": "#f8caca",
}


def drive_folder_label(folder_id, folder_name):
    """Return a user-facing folder label without exposing the internal ID."""
    if not folder_id:
        return "Noch kein Ordner ausgewählt"
    if folder_name and folder_name.strip():
        return folder_name.strip()
    return "Ordnerauswahl erneut erforderlich"


def runtime_command():
    """Return the command to run this app's non-interactive sync entry point."""
    if getattr(sys, "frozen", False):
        return sys.executable, None
    return sys.executable, str(PROJECT_DIR / "run_app.py")


def save_configuration(username, password, folder_id, folder_name=""):
    """Save secrets and the Google OAuth client outside the packaged executable."""
    directory = data_dir()
    env_file = directory / ".env"
    values = {
        "STUDIP_USER": username.strip(),
        "STUDIP_PASSWORD": password,
        "DRIVE_ROOT_FOLDER_ID": folder_id.strip(),
        "DRIVE_ROOT_FOLDER_NAME": folder_name.strip(),
    }
    if not values["STUDIP_USER"] or not values["STUDIP_PASSWORD"]:
        raise ValueError("Bitte Stud.IP-Kennung und Passwort ausfüllen.")

    credentials_target = directory / "credentials.json"
    source = credentials_target
    if not source.is_file():
        source = bundled_credentials_path()
    if source is None or not source.is_file():
        raise FileNotFoundError(
            "Die Google-OAuth-Konfiguration fehlt. Bitte die Produktions-EXE neu bauen."
        )
    if source.resolve() != credentials_target.resolve():
        shutil.copy2(source, credentials_target)

    for key, value in values.items():
        set_key(str(env_file), key, value, quote_mode="always")
    return directory


def append_log(directory, message):
    """Append a timestamped status line to the persistent application log."""
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "sync.log").open("a", encoding="utf-8") as log_file:
        log_file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {message}\n")


def new_files_by_date(directory):
    """Return successfully discovered new files grouped by their log date."""
    log_path = Path(directory) / "sync.log"
    grouped = {}
    if not log_path.is_file():
        return grouped

    for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if "  Neu:" not in line:
            continue
        date = line[:10]
        _, _, file_name = line.partition("  Neu:")
        if len(date) == 10 and file_name.strip():
            try:
                timestamp = datetime.strptime(line[:19], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                timestamp = datetime.min
            grouped.setdefault(date, []).append((timestamp, file_name.strip()))

    for entries in grouped.values():
        entries.sort(key=lambda entry: (entry[0], entry[1].casefold()), reverse=True)
    return grouped


def run_sync(log_callback):
    """Run one sync and report failures without hiding them."""
    directory = data_dir()

    def log(message):
        append_log(directory, message)
        log_callback(message)

    try:
        log("Synchronisation wird gestartet.")
        synchronize(directory, log=log)
        return True, "Synchronisation abgeschlossen."
    except Exception as error:
        log(f"Fehler: {error}")
        return False, str(error)


class StudIPSyncApp(ctk.CTk):
    """Single-window interface for configuration, sync, and daily scheduling."""

    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("800x680")
        self.minsize(720, 560)
        self.resizable(True, True)
        self.configure(fg_color=COLORS["background"])
        self._set_window_icon()
        self._fullscreen_enabled = False
        self.bind("<F11>", self._toggle_fullscreen)
        self.bind("<Escape>", self._exit_fullscreen)
        self.event_queue = queue.Queue()
        self.is_syncing = False
        self.schedule_enabled = BooleanVar(value=False)
        self.folder_id = ""
        self.folder_name = ""
        self.username = ""
        self.password = ""

        ctk.set_appearance_mode("light")
        ctk.set_default_color_theme("green")

        self._build_ui()
        self._load_configuration()
        self._load_schedule_state()
        self.after_idle(self._center_window)
        self._show_page("overview")
        self.after(150, self._process_events)

    def _center_window(self, window=None):
        """Center a window on the usable screen area."""
        target = window or self
        target.update_idletasks()
        work_left, work_top = 0, 0
        work_right = target.winfo_screenwidth()
        work_bottom = target.winfo_screenheight()
        window_scaling = 1
        native_work_area = None

        if sys.platform == "win32":
            class Rect(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long),
                    ("top", ctypes.c_long),
                    ("right", ctypes.c_long),
                    ("bottom", ctypes.c_long),
                ]

            rect = Rect()
            if ctypes.windll.user32.SystemParametersInfoW(
                0x0030, 0, ctypes.byref(rect), 0
            ):
                window_scaling = target._get_window_scaling()
                native_work_area = (
                    rect.left,
                    rect.top,
                    rect.right,
                    rect.bottom,
                )
                work_left = round(rect.left / window_scaling)
                work_top = round(rect.top / window_scaling)
                work_right = round(rect.right / window_scaling)
                work_bottom = round(rect.bottom / window_scaling)

        work_width = work_right - work_left
        work_height = work_bottom - work_top
        max_width = max(1, work_width)
        max_height = max(1, work_height)
        min_width = min(720, max_width)
        min_height = min(560, max_height)
        target.minsize(min_width, min_height)
        target.maxsize(max_width, max_height)

        width = min(
            max(round(target.winfo_width() / window_scaling), min_width),
            max_width,
        )
        height = min(
            max(round(target.winfo_height() / window_scaling), min_height),
            max_height,
        )
        if native_work_area:
            left, top, right, bottom = native_work_area
            outer_width = round((width + 16) * window_scaling)
            outer_height = round((height + 40) * window_scaling)
            x = left + max(0, (right - left - outer_width) // 2)
            y = top + max(0, (bottom - top - outer_height) // 2)
        else:
            x = work_left + max(0, (work_width - width) // 2)
            y = work_top + max(0, (work_height - height) // 2)
        target.geometry(f"{width}x{height}+{x}+{y}")

    def _set_window_icon(self, window=None):
        """Use the shared brand icon for the main and child windows."""
        base = Path(getattr(sys, "_MEIPASS", PROJECT_DIR))
        icon_path = base / "assets" / "studipsync.ico"
        if icon_path.is_file():
            try:
                (window or self).iconbitmap(str(icon_path))
            except Exception:
                pass

    def _toggle_fullscreen(self, _event=None):
        """Toggle native fullscreen with F11."""
        self._fullscreen_enabled = not self._fullscreen_enabled
        self.attributes("-fullscreen", self._fullscreen_enabled)
        return "break"

    def _exit_fullscreen(self, _event=None):
        """Leave native fullscreen with Escape."""
        if self._fullscreen_enabled:
            self._fullscreen_enabled = False
            self.attributes("-fullscreen", False)
            return "break"
        return None

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.content = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        self.content.grid(row=0, column=0, sticky="nsew")
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(2, weight=1)

        header = ctk.CTkFrame(self.content, fg_color="transparent", height=74)
        header.grid(row=0, column=0, sticky="ew", padx=32, pady=(16, 8))
        header.grid_columnconfigure((0, 1, 2), weight=1)
        logo_path = Path(getattr(sys, "_MEIPASS", PROJECT_DIR)) / "assets" / "icon-64.png"
        self.logo_image = ctk.CTkImage(light_image=Image.open(logo_path), size=(34, 34))
        brand = ctk.CTkFrame(header, fg_color="transparent")
        brand.grid(row=0, column=1, sticky="n", pady=(4, 0))
        ctk.CTkLabel(
            brand,
            text="",
            image=self.logo_image,
            width=34,
            height=34,
        ).pack(side="left", padx=(0, 8))
        ctk.CTkLabel(
            brand,
            text="Stud.IPSync",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color=COLORS["ink"],
        ).pack(side="left")
        ctk.CTkLabel(
            header,
            text="Stud.IP  →  Google Drive",
            font=ctk.CTkFont(size=12),
            text_color=COLORS["muted"],
        ).grid(row=1, column=0, columnspan=3, pady=(1, 0))

        navigation = ctk.CTkFrame(
            self.content,
            fg_color=COLORS["green_light"],
            corner_radius=10,
            height=42,
        )
        navigation.grid(row=1, column=0, sticky="ew", padx=32, pady=(0, 20))
        navigation.grid_columnconfigure((0, 1, 2), weight=1, uniform="navigation")
        self.page_buttons = {}
        for column, (page, label) in enumerate(
            (
                ("overview", "Übersicht"),
                ("account", "Konto & Verbindung"),
                ("files", "Neue Dateien"),
            )
        ):
            button = ctk.CTkButton(
                navigation,
                text=label,
                height=34,
                corner_radius=8,
                fg_color=COLORS["surface"],
                hover_color="#d4e5d7",
                text_color=COLORS["green_dark"],
                font=ctk.CTkFont(size=12, weight="bold"),
                command=lambda selected_page=page: self._show_page(selected_page),
            )
            button.grid(row=0, column=column, sticky="ew", padx=4, pady=4)
            self.page_buttons[page] = button

        self.pages = {}
        for page in ("overview", "account", "files"):
            frame = ctk.CTkFrame(self.content, fg_color="transparent", corner_radius=0)
            frame.grid(row=2, column=0, sticky="nsew", padx=32, pady=(0, 20))
            frame.grid_columnconfigure(0, weight=1)
            self.pages[page] = frame
            frame.grid_remove()

        overview = self.pages["overview"]
        ctk.CTkLabel(
            overview,
            text="Synchronisierung",
            text_color=COLORS["ink"],
            font=ctk.CTkFont(size=20, weight="bold"),
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            overview,
            text="Neue Kursdateien aus Stud.IP – automatisch in deinem Google Drive.",
            text_color=COLORS["muted"],
            font=ctk.CTkFont(size=12),
        ).grid(row=1, column=0, sticky="w", pady=(2, 14))

        actions = ctk.CTkFrame(
            overview,
            corner_radius=12,
            fg_color=COLORS["surface"],
            border_width=1,
            border_color=COLORS["line"],
        )
        actions.grid(row=2, column=0, sticky="ew")
        actions.grid_columnconfigure(0, weight=1)
        actions.grid_columnconfigure(1, weight=0)
        self.sync_button = ctk.CTkButton(
            actions,
            text="Jetzt synchronisieren",
            width=176,
            height=38,
            corner_radius=8,
            fg_color=COLORS["green"],
            hover_color=COLORS["green_dark"],
            text_color="white",
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._start_sync,
        )
        self.sync_button.grid(row=0, column=0, sticky="w", padx=18, pady=18)
        schedule_controls = ctk.CTkFrame(actions, fg_color="transparent")
        schedule_controls.grid(row=0, column=1, sticky="e", padx=18, pady=14)
        ctk.CTkLabel(
            schedule_controls,
            text="Täglich um",
            text_color=COLORS["muted"],
            font=ctk.CTkFont(size=11),
        ).grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.time_entry = ctk.CTkEntry(
            schedule_controls,
            width=82,
            height=34,
            corner_radius=8,
            placeholder_text="08:00",
            fg_color=COLORS["background"],
            border_color=COLORS["line"],
        )
        self.time_entry.insert(0, "08:00")
        self.time_entry.grid(row=1, column=0, sticky="w")
        self.schedule_toggle = ctk.CTkSwitch(
            schedule_controls,
            text="Deaktiviert",
            variable=self.schedule_enabled,
            onvalue=True,
            offvalue=False,
            progress_color=COLORS["green"],
            button_color=COLORS["surface"],
            button_hover_color=COLORS["line"],
            text_color=COLORS["ink"],
            font=ctk.CTkFont(size=11),
            command=self._toggle_schedule,
        )
        self.schedule_toggle.grid(row=1, column=1, sticky="w", padx=(12, 0))

        ctk.CTkLabel(
            overview,
            text="Protokoll",
            text_color=COLORS["muted"],
            font=ctk.CTkFont(size=12, weight="bold"),
        ).grid(row=3, column=0, sticky="w", pady=(20, 6))
        self.log_box = ctk.CTkTextbox(
            overview,
            corner_radius=12,
            fg_color=COLORS["log"],
            text_color=COLORS["ink"],
            font=ctk.CTkFont(family="Consolas", size=12),
            wrap="word",
            height=300,
            border_width=1,
            border_color=COLORS["line"],
        )
        self.log_box.grid(row=4, column=0, sticky="nsew")
        overview.grid_rowconfigure(4, weight=1)
        self.log_box.insert(
            "end",
            "Bereit. Die Automatik läuft über die Windows-Aufgabenplanung.\n",
        )
        self.log_box.configure(state="disabled")

        account = self.pages["account"]
        ctk.CTkLabel(
            account,
            text="Konto & Verbindung",
            text_color=COLORS["ink"],
            font=ctk.CTkFont(size=20, weight="bold"),
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            account,
            text="Zugangsdaten und Google-Drive-Zielordner verwalten.",
            text_color=COLORS["muted"],
            font=ctk.CTkFont(size=12),
        ).grid(row=1, column=0, sticky="w", pady=(2, 14))

        account_card = ctk.CTkFrame(
            account,
            corner_radius=12,
            fg_color=COLORS["surface"],
            border_width=1,
            border_color=COLORS["line"],
        )
        account_card.grid(row=2, column=0, sticky="ew")
        account_card.grid_columnconfigure((0, 1), weight=1, uniform="account-fields")
        ctk.CTkLabel(
            account_card,
            text="Stud.IP-Kennung",
            text_color=COLORS["ink"],
            font=ctk.CTkFont(size=11, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=(18, 8), pady=(16, 4))
        ctk.CTkLabel(
            account_card,
            text="Stud.IP-Passwort",
            text_color=COLORS["ink"],
            font=ctk.CTkFont(size=11, weight="bold"),
        ).grid(row=0, column=1, sticky="w", padx=(8, 18), pady=(16, 4))
        self.setup_username_entry = ctk.CTkEntry(
            account_card,
            height=36,
            corner_radius=8,
            fg_color=COLORS["background"],
            border_color=COLORS["line"],
        )
        self.setup_username_entry.grid(
            row=1, column=0, sticky="ew", padx=(18, 8), pady=(0, 14)
        )
        self.setup_password_entry = ctk.CTkEntry(
            account_card,
            height=36,
            corner_radius=8,
            show="•",
            fg_color=COLORS["background"],
            border_color=COLORS["line"],
        )
        self.setup_password_entry.grid(
            row=1, column=1, sticky="ew", padx=(8, 18), pady=(0, 14)
        )
        ctk.CTkLabel(
            account_card,
            text="Google Drive",
            text_color=COLORS["ink"],
            font=ctk.CTkFont(size=11, weight="bold"),
        ).grid(row=2, column=0, sticky="w", padx=(18, 8), pady=(2, 4))
        self.setup_folder_label = ctk.CTkLabel(
            account_card,
            text=drive_folder_label(self.folder_id, self.folder_name),
            text_color=COLORS["muted"],
            font=ctk.CTkFont(size=11),
            anchor="w",
        )
        self.setup_folder_label.grid(
            row=3, column=0, sticky="w", padx=(18, 8), pady=(0, 16)
        )
        self.setup_connect_button = ctk.CTkButton(
            account_card,
            text="Google Drive auswählen",
            height=36,
            corner_radius=8,
            fg_color=COLORS["green_light"],
            hover_color="#d4e5d7",
            text_color=COLORS["green_dark"],
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._setup_choose_drive_folder,
        )
        self.setup_connect_button.grid(
            row=2, column=1, rowspan=2, sticky="e", padx=(8, 18), pady=(2, 10)
        )
        self.setup_save_button = ctk.CTkButton(
            account_card,
            text="Speichern",
            height=36,
            corner_radius=8,
            fg_color=COLORS["green_light"],
            hover_color="#d4e5d7",
            text_color=COLORS["green_dark"],
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._finish_initial_setup,
        )
        self.setup_save_button.grid(
            row=4, column=1, sticky="e", padx=(8, 18), pady=(0, 16)
        )
        self.clear_data_button = ctk.CTkButton(
            account,
            text="App-Daten löschen",
            height=32,
            fg_color="transparent",
            hover_color=COLORS["red_light"],
            text_color=COLORS["red"],
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._clear_user_data,
        )
        self.clear_data_button.grid(row=3, column=0, pady=(8, 0))

        files = self.pages["files"]
        ctk.CTkLabel(
            files,
            text="Neue Dateien",
            text_color=COLORS["ink"],
            font=ctk.CTkFont(size=20, weight="bold"),
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            files,
            text="Nach Synchronisationsdatum sortiert",
            text_color=COLORS["muted"],
            font=ctk.CTkFont(size=12),
        ).grid(row=1, column=0, sticky="w", pady=(2, 14))
        files_card = ctk.CTkFrame(
            files,
            corner_radius=12,
            fg_color=COLORS["surface"],
            border_width=1,
            border_color=COLORS["line"],
        )
        files_card.grid(row=2, column=0, sticky="nsew")
        files_card.grid_rowconfigure(0, weight=1)
        files_card.grid_columnconfigure(0, weight=1)
        self.files_box = ctk.CTkTextbox(
            files_card,
            fg_color="transparent",
            text_color=COLORS["ink"],
            font=ctk.CTkFont(size=12),
            wrap="word",
        )
        self.files_box.grid(row=0, column=0, sticky="nsew", padx=14, pady=14)
        self.files_empty_label = ctk.CTkLabel(
            files_card,
            text="Noch keine neuen Dateien synchronisiert.",
            text_color=COLORS["muted"],
            font=ctk.CTkFont(size=12),
        )
        files.grid_rowconfigure(2, weight=1)
        self._render_new_files()

    def _show_page(self, page):
        for frame in self.pages.values():
            frame.grid_remove()
        self.pages[page].grid()
        for page_name, button in self.page_buttons.items():
            button.configure(
                fg_color=COLORS["surface"] if page_name == page else "transparent",
                text_color=COLORS["green_dark"] if page_name == page else COLORS["muted"],
            )
        if page == "files":
            self._render_new_files()

    def _render_new_files(self):
        self.files_box.configure(state="normal")
        self.files_box.delete("1.0", "end")
        grouped = new_files_by_date(data_dir())
        if not grouped:
            self.files_empty_label.place(relx=0.5, rely=0.5, anchor="center")
        else:
            self.files_empty_label.place_forget()
            for date in sorted(grouped, reverse=True):
                try:
                    heading = datetime.strptime(date, "%Y-%m-%d").strftime("%d.%m.%Y")
                except ValueError:
                    heading = date
                self.files_box.insert("end", f"{heading}\n", "date")
                for _, file_name in grouped[date]:
                    self.files_box.insert("end", f"  • {file_name}\n")
                self.files_box.insert("end", "\n")
        self.files_box.configure(state="disabled")

    def _show_log(self):
        """Open the integrated view of successfully added files."""
        self._show_page("files")

    def _clear_user_data(self):
        if self.is_syncing:
            messagebox.showwarning(
                "Daten löschen",
                "Bitte warte, bis die laufende Synchronisierung abgeschlossen ist.",
                parent=self,
            )
            return
        confirmed = messagebox.askyesno(
            "Alle App-Daten löschen?",
            "Gespeicherte Stud.IP-Anmeldedaten, Google-Anmeldung und Ordnerauswahl, "
            "Synchronisationshistorie, Logs und lokale temporäre Downloads werden "
            "gelöscht. Die tägliche Aufgabe wird ebenfalls entfernt.\n\n"
            "Bereits hochgeladene Dateien in Google Drive bleiben erhalten. "
            "Die App-OAuth-Konfiguration bleibt bestehen.\n\n"
            "Möchtest du fortfahren?",
            icon="warning",
            parent=self,
        )
        if not confirmed:
            return

        try:
            delete_daily_task()
            clear_user_data(data_dir())
        except (OSError, subprocess.CalledProcessError) as error:
            details = (
                getattr(error, "stderr", None)
                or getattr(error, "stdout", None)
                or str(error)
            )
            messagebox.showerror("Daten löschen", details, parent=self)
            return

        if getattr(self, "log_dialog", None) is not None and self.log_dialog.winfo_exists():
            self.log_dialog.destroy()
            self.log_dialog = None
        self._set_schedule_state(False)
        self.username = ""
        self.password = ""
        self.folder_id = ""
        self.folder_name = ""
        self.needs_setup = True
        self.setup_username_entry.delete(0, "end")
        self.setup_password_entry.delete(0, "end")
        self.setup_folder_label.configure(
            text=drive_folder_label(self.folder_id, self.folder_name)
        )
        self.setup_save_button.configure(state="disabled")
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.insert("end", "App-Daten gelöscht. Bitte neu einrichten.\n")
        self.log_box.configure(state="disabled")
        messagebox.showinfo(
            "Daten gelöscht",
            "Die App-Daten wurden gelöscht. Bitte gib deine Stud.IP-Daten ein "
            "und wähle deinen Google-Drive-Ordner erneut aus.",
            parent=self,
        )
        self._show_initial_setup()

    def _load_configuration(self):
        directory = data_dir()
        values = dotenv_values(directory / ".env")
        self.username = values.get("STUDIP_USER") or ""
        self.password = values.get("STUDIP_PASSWORD") or ""
        self.folder_id = (values.get("DRIVE_ROOT_FOLDER_ID") or "").strip()
        self.folder_name = (values.get("DRIVE_ROOT_FOLDER_NAME") or "").strip()
        credentials_file = directory / "credentials.json"
        self.credentials_available = credentials_file.is_file() or bool(
            bundled_credentials_path()
        )
        self.needs_setup = not all(
            (
                values.get("STUDIP_USER"),
                values.get("STUDIP_PASSWORD"),
                self.folder_id.strip(),
                self.folder_name.strip(),
            )
        )
        self.setup_username_entry.insert(0, self.username)
        self.setup_password_entry.insert(0, self.password)
        self.setup_folder_label.configure(
            text=drive_folder_label(self.folder_id, self.folder_name)
        )
        self.setup_folder_id = self.folder_id
        self.setup_folder_name = self.folder_name
        self.setup_save_button.configure(
            state=(
                "normal"
                if self.username
                and self.password
                and self.setup_folder_id
                and self.setup_folder_name.strip()
                else "disabled"
            )
        )

    def _show_initial_setup(self):
        """Navigate to account setup and connection settings."""
        self._show_page("account")

    def _setup_choose_drive_folder(self):
        username = self.setup_username_entry.get().strip()
        password = self.setup_password_entry.get()
        if not username or not password:
            messagebox.showerror(
                "Stud.IP-Anmeldung",
                "Bitte zuerst Stud.IP-Kennung und Passwort eintragen.",
                parent=self,
            )
            return
        try:
            save_configuration(
                username,
                password,
                self.setup_folder_id,
                self.setup_folder_name,
            )
        except (OSError, ValueError) as error:
            messagebox.showerror("Einrichtung", str(error), parent=self)
            return

        self.setup_connect_button.configure(state="disabled", text="Browser wird geöffnet …")

        def worker():
            try:
                result = pick_drive_folder(data_dir())
            except Exception as error:
                self.after(0, lambda: self._setup_folder_result(None, None, str(error)))
            else:
                self.after(0, lambda: self._setup_folder_result(*result, None))

        threading.Thread(target=worker, daemon=True).start()

    def _setup_folder_result(self, folder_id, folder_name, error):
        self.setup_connect_button.configure(state="normal", text="Google Drive auswählen")
        if error:
            messagebox.showerror("Google-Ordnerauswahl", error, parent=self)
            return
        if not folder_id or not folder_name or not folder_name.strip():
            messagebox.showerror(
                "Google-Ordnerauswahl",
                "Google hat keinen gültigen Ordnernamen zurückgegeben. Bitte erneut auswählen.",
                parent=self,
            )
            return
        self.setup_folder_id = folder_id
        self.setup_folder_name = folder_name
        self.setup_folder_label.configure(text=drive_folder_label(folder_id, folder_name))
        self.setup_save_button.configure(
            state=(
                "normal"
                if self.setup_username_entry.get().strip()
                and self.setup_password_entry.get()
                else "disabled"
            )
        )

    def _finish_initial_setup(self):
        if not self.setup_folder_id or not self.setup_folder_name.strip():
            messagebox.showerror(
                "Einrichtung",
                "Bitte zuerst einen Google-Drive-Ordner auswählen.",
                parent=self,
            )
            return
        username = self.setup_username_entry.get().strip()
        password = self.setup_password_entry.get()
        try:
            save_configuration(
                username,
                password,
                self.setup_folder_id,
                self.setup_folder_name,
            )
        except (OSError, ValueError) as error:
            messagebox.showerror("Einrichtung", str(error), parent=self)
            return

        self.username = username
        self.password = password
        self.folder_id = self.setup_folder_id
        self.folder_name = self.setup_folder_name
        self.needs_setup = False
        self._append_log("Einstellungen wurden gespeichert.")
        self._show_page("overview")

    def _save_settings(self, show_confirmation=True):
        try:
            directory = save_configuration(
                self.username,
                self.password,
                self.folder_id,
                self.folder_name,
            )
        except (OSError, ValueError) as error:
            messagebox.showerror("Einstellungen", str(error), parent=self)
            return None

        if show_confirmation:
            messagebox.showinfo("Einstellungen", "Einstellungen wurden gespeichert.", parent=self)
        return directory

    def _start_sync(self):
        if self.is_syncing:
            return
        if self.needs_setup or not self.username or not self.password:
            self._show_initial_setup()
            return
        if self._save_settings(show_confirmation=False) is None:
            return
        if not self.folder_id or not self.folder_name.strip():
            messagebox.showerror(
                "Einstellungen",
                "Bitte zuerst einen Google-Drive-Zielordner auswählen.",
                parent=self,
            )
            return
        self.is_syncing = True
        self.sync_button.configure(state="disabled", text="Synchronisierung läuft …")
        self._append_log("Synchronisierung läuft …")
        def worker():
            success, message = run_sync(self.event_queue.put)
            self.event_queue.put(("finished", success, message))

        threading.Thread(target=worker, daemon=True).start()

    def _load_schedule_state(self):
        self.schedule_toggle.configure(state="disabled")

        def worker():
            try:
                enabled = daily_task_is_enabled()
            except (OSError, subprocess.CalledProcessError) as error:
                details = (
                    getattr(error, "stderr", None)
                    or getattr(error, "stdout", None)
                    or str(error)
                )
                self.event_queue.put(("schedule_state_error", details))
            else:
                self.event_queue.put(("schedule_state", enabled))

        threading.Thread(target=worker, daemon=True).start()

    def _show_schedule_state_error(self, details):
        messagebox.showerror("Automatik", details, parent=self)
        self.schedule_toggle.configure(state="disabled")

    def _set_schedule_state(self, enabled):
        self.schedule_enabled.set(enabled)
        self.schedule_toggle.configure(
            state="normal",
            text="Aktiviert" if enabled else "Deaktiviert",
        )

    def _toggle_schedule(self):
        enabled = bool(self.schedule_enabled.get())
        succeeded = self._enable_schedule() if enabled else self._disable_schedule()
        self._set_schedule_state(enabled if succeeded else not enabled)

    def _enable_schedule(self):
        if not self.username or not self.password:
            self._show_initial_setup()
            return False
        if self._save_settings(show_confirmation=False) is None:
            return False
        if not self.folder_id or not self.folder_name.strip():
            messagebox.showerror(
                "Einstellungen",
                "Bitte zuerst einen Google-Drive-Zielordner auswählen.",
                parent=self,
            )
            return False
        executable, script = runtime_command()
        try:
            create_daily_task(self.time_entry.get().strip(), executable, script)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            details = (
                getattr(error, "stderr", None)
                or getattr(error, "stdout", None)
                or str(error)
            )
            messagebox.showerror("Automatik", details, parent=self)
            return False
        self._append_log(f"Tägliche Synchronisierung für {self.time_entry.get()} eingerichtet.")
        messagebox.showinfo(
            "Automatik aktiviert",
            "Die tägliche Aufgabe wurde eingerichtet. Sie läuft auch ohne VS Code, "
            "solange du in Windows angemeldet bist. Aus dem Energiesparmodus kann Windows ihn wecken.",
            parent=self,
        )
        return True

    def _disable_schedule(self):
        try:
            delete_daily_task()
        except (OSError, subprocess.CalledProcessError) as error:
            details = (
                getattr(error, "stderr", None)
                or getattr(error, "stdout", None)
                or str(error)
            )
            if "cannot find" not in details.lower() and "nicht finden" not in details.lower():
                messagebox.showerror("Automatik", details, parent=self)
                return False
        self._append_log("Tägliche Synchronisierung wurde deaktiviert.")
        return True

    def _append_log(self, message):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"{message}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _process_events(self):
        try:
            while True:
                event = self.event_queue.get_nowait()
                if isinstance(event, tuple) and event[0] == "finished":
                    _, success, message = event
                    self.is_syncing = False
                    self.sync_button.configure(state="normal", text="Jetzt synchronisieren")
                    self._append_log(
                        "Synchronisierung abgeschlossen."
                        if success
                        else "Synchronisierung fehlgeschlagen."
                    )
                    self._render_new_files()
                    if not success:
                        messagebox.showerror("Synchronisierung fehlgeschlagen", message, parent=self)
                elif isinstance(event, tuple) and event[0] == "schedule_state":
                    self._set_schedule_state(event[1])
                elif isinstance(event, tuple) and event[0] == "schedule_state_error":
                    self._show_schedule_state_error(event[1])
                else:
                    self._append_log(event)
        except queue.Empty:
            pass
        self.after(150, self._process_events)


def main():
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument(
        "--sync",
        action="store_true",
        help="Synchronisiert ohne grafische Oberfläche (für die Aufgabenplanung).",
    )
    args = parser.parse_args()

    if args.sync:
        success, _ = run_sync(lambda _message: None)
        return 0 if success else 1

    ctk.set_appearance_mode("light")
    app = StudIPSyncApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
