"""Privileged SUDO_ASKPASS display dialog with Wayland/X11 GUI fallbacks."""
from __future__ import annotations

import argparse
import getpass
import logging
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _prompt_context(argv: list[str] | None = None) -> tuple[str, str, bool]:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--gtk-only", action="store_true")
    known, remainder = parser.parse_known_args(argv)
    reason = os.environ.get(
        "JARVIS_SUDO_REASON",
        "Administrative privileges required for this system action.",
    )
    cmd = os.environ.get("JARVIS_SUDO_CMD", "")
    if not cmd and remainder:
        cmd = " ".join(remainder)
    if not cmd:
        cmd = "systemctl / pacman administrative action"
    return reason, cmd, known.gtk_only


def _cmd_preview(cmd: str) -> str:
    preview = f"$ sudo {cmd}" if not cmd.startswith("sudo") else f"$ {cmd}"
    if len(preview) > 65:
        return preview[:62] + "..."
    return preview


def _run_qt(reason: str, cmd: str) -> tuple[bool, str | None]:
    qt_widgets = None
    qt_core = None
    for mod_name in ("PySide6", "PyQt6"):
        try:
            qt_widgets = __import__(f"{mod_name}.QtWidgets", fromlist=["QApplication"])
            qt_core = __import__(f"{mod_name}.QtCore", fromlist=["Qt"])
            break
        except (ImportError, OSError, RuntimeError) as err:
            logging.getLogger(__name__).debug("Could not load %s askpass backend: %s", mod_name, err)
            continue
    if qt_widgets is None or qt_core is None:
        raise ImportError("PySide6/PyQt6 not installed")

    app = qt_widgets.QApplication.instance() or qt_widgets.QApplication(["jarvis-askpass"])
    dialog = qt_widgets.QDialog()
    dialog.setWindowTitle("JARVIS Privileged Action")
    dialog.setFixedSize(560, 340)
    dialog.setWindowFlag(qt_core.Qt.WindowType.WindowStaysOnTopHint, True)
    dialog.setStyleSheet(
        """
        QDialog { background-color: #1e1e2e; color: #cdd6f4; }
        QLabel#badge {
            background-color: #181825; color: #89b4fa;
            border: 1px solid #313244; padding: 3px 8px; font-weight: bold;
        }
        QLabel#title { color: #89b4fa; font-size: 14px; font-weight: bold; }
        QLabel#tag { color: #6c7086; font-size: 11px; font-weight: bold; }
        QLabel#cmd {
            background-color: #11111b; color: #a6e3a1;
            border: 1px solid #313244; padding: 6px 8px; font-family: monospace;
        }
        QLineEdit {
            background-color: #181825; color: #cdd6f4;
            border: 1px solid #313244; padding: 6px 8px;
        }
        QLineEdit:focus { border: 1px solid #89b4fa; }
        QPushButton#ok {
            background-color: #89b4fa; color: #11111b;
            font-weight: bold; padding: 6px 18px; border: none;
        }
        QPushButton#cancel {
            background-color: #313244; color: #cdd6f4;
            padding: 6px 14px; border: none;
        }
        """
    )

    layout = qt_widgets.QVBoxLayout(dialog)
    layout.setContentsMargins(20, 16, 20, 16)
    layout.setSpacing(10)

    hdr = qt_widgets.QHBoxLayout()
    badge = qt_widgets.QLabel("JARVIS")
    badge.setObjectName("badge")
    title = qt_widgets.QLabel("Privileged Action Request")
    title.setObjectName("title")
    user_lbl = qt_widgets.QLabel(f"user: {getpass.getuser()}")
    hdr.addWidget(badge)
    hdr.addWidget(title)
    hdr.addStretch()
    hdr.addWidget(user_lbl)
    layout.addLayout(hdr)

    reason_tag = qt_widgets.QLabel("REASON FOR ELEVATION")
    reason_tag.setObjectName("tag")
    reason_lbl = qt_widgets.QLabel(reason)
    reason_lbl.setWordWrap(True)
    layout.addWidget(reason_tag)
    layout.addWidget(reason_lbl)

    cmd_tag = qt_widgets.QLabel("TARGET COMMAND")
    cmd_tag.setObjectName("tag")
    cmd_lbl = qt_widgets.QLabel(_cmd_preview(cmd))
    cmd_lbl.setObjectName("cmd")
    layout.addWidget(cmd_tag)
    layout.addWidget(cmd_lbl)

    pwd_tag = qt_widgets.QLabel("ADMINISTRATOR PASSWORD")
    pwd_tag.setObjectName("tag")
    pwd_edit = qt_widgets.QLineEdit()
    pwd_edit.setEchoMode(qt_widgets.QLineEdit.EchoMode.Password)
    pwd_edit.setFocus()
    layout.addWidget(pwd_tag)
    layout.addWidget(pwd_edit)

    btns = qt_widgets.QHBoxLayout()
    btns.addStretch()
    cancel_btn = qt_widgets.QPushButton("Cancel")
    cancel_btn.setObjectName("cancel")
    ok_btn = qt_widgets.QPushButton("Authorize")
    ok_btn.setObjectName("ok")
    ok_btn.setDefault(True)
    btns.addWidget(cancel_btn)
    btns.addWidget(ok_btn)
    layout.addLayout(btns)

    cancel_btn.clicked.connect(dialog.reject)
    ok_btn.clicked.connect(dialog.accept)
    pwd_edit.returnPressed.connect(dialog.accept)

    accepted = dialog.exec() == qt_widgets.QDialog.DialogCode.Accepted
    val = pwd_edit.text() if accepted else None
    pwd_edit.clear()
    app.processEvents()
    return True, val


def _run_gtk(reason: str, cmd: str) -> tuple[bool, str | None]:
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, Gtk

    css = b"""
    window { background-color: #1e1e2e; color: #cdd6f4; }
    .jarvis-tag { color: #6c7086; font-size: 11px; font-weight: bold; }
    .jarvis-title { color: #89b4fa; font-size: 14px; font-weight: bold; }
    .jarvis-cmd {
        background-color: #11111b; color: #a6e3a1;
        padding: 6px 8px; font-family: monospace;
    }
    entry {
        background-color: #181825; color: #cdd6f4;
        border: 1px solid #313244; padding: 6px;
    }
    """
    provider = Gtk.CssProvider()
    provider.load_from_data(css)
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    dialog = Gtk.Dialog(title="JARVIS Privileged Action", modal=True)
    dialog.set_default_size(540, 290)
    dialog.set_keep_above(True)
    dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
    auth_btn = dialog.add_button("Authorize", Gtk.ResponseType.OK)
    auth_btn.set_can_default(True)
    dialog.set_default_response(Gtk.ResponseType.OK)

    box = dialog.get_content_area()
    box.set_margin_top(16)
    box.set_margin_bottom(12)
    box.set_margin_start(20)
    box.set_margin_end(20)
    box.set_spacing(8)

    title_lbl = Gtk.Label(label=f"JARVIS Privileged Action Request (user: {getpass.getuser()})")
    title_lbl.set_xalign(0.0)
    title_lbl.get_style_context().add_class("jarvis-title")
    box.pack_start(title_lbl, False, False, 0)

    r_tag = Gtk.Label(label="REASON FOR ELEVATION")
    r_tag.set_xalign(0.0)
    r_tag.get_style_context().add_class("jarvis-tag")
    box.pack_start(r_tag, False, False, 0)

    r_lbl = Gtk.Label(label=reason)
    r_lbl.set_line_wrap(True)
    r_lbl.set_xalign(0.0)
    box.pack_start(r_lbl, False, False, 0)

    c_tag = Gtk.Label(label="TARGET COMMAND")
    c_tag.set_xalign(0.0)
    c_tag.get_style_context().add_class("jarvis-tag")
    box.pack_start(c_tag, False, False, 0)

    c_lbl = Gtk.Label(label=_cmd_preview(cmd))
    c_lbl.set_xalign(0.0)
    c_lbl.get_style_context().add_class("jarvis-cmd")
    box.pack_start(c_lbl, False, False, 0)

    p_tag = Gtk.Label(label="ADMINISTRATOR PASSWORD")
    p_tag.set_xalign(0.0)
    p_tag.get_style_context().add_class("jarvis-tag")
    box.pack_start(p_tag, False, False, 0)

    entry = Gtk.Entry()
    entry.set_visibility(False)
    entry.set_activates_default(True)
    box.pack_start(entry, False, False, 0)

    dialog.show_all()
    entry.grab_focus()
    response = dialog.run()
    password = entry.get_text() if response == Gtk.ResponseType.OK else None
    entry.set_text("")
    dialog.destroy()
    while Gtk.events_pending():
        Gtk.main_iteration()
    return True, password


def _run_gtk_subprocess(reason: str, cmd: str) -> tuple[bool, str | None]:
    sys_python = Path("/usr/bin/python3")
    if not sys_python.exists() or Path(sys.executable).resolve() == sys_python.resolve():
        raise ImportError("No separate /usr/bin/python3 with gi available")
    env = dict(os.environ)
    repo = str(_repo_root())
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{repo}{os.pathsep}{existing}" if existing else repo
    env["JARVIS_SUDO_REASON"] = reason
    env["JARVIS_SUDO_CMD"] = cmd
    proc = subprocess.run(
        [str(sys_python), "-m", "control.askpass_dialog", "--gtk-only"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0:
        return True, proc.stdout.rstrip("\n")
    if "failed initializing display dialog" in proc.stderr:
        raise RuntimeError(proc.stderr.strip())
    return True, None


def _run_tk(reason: str, cmd: str) -> tuple[bool, str | None]:
    import tkinter as tk
    from tkinter import font as tkfont

    password = None
    root = tk.Tk(className="jarvis-askpass")
    root.title("JARVIS Privileged Action")
    root.geometry("560x350")
    root.resizable(False, False)

    bg_base = "#1e1e2e"
    bg_mantle = "#181825"
    bg_crust = "#11111b"
    surface_0 = "#313244"
    surface_1 = "#45475a"
    text_main = "#cdd6f4"
    text_sub = "#a6adc8"
    text_muted = "#6c7086"
    accent_blue = "#89b4fa"
    accent_green = "#a6e3a1"
    accent_hover = "#b4befe"

    root.configure(bg=bg_base)
    families = set(tkfont.families())
    mono_font = "JetBrainsMono Nerd Font" if "JetBrainsMono Nerd Font" in families else "Monospace"
    sans_font = "Noto Sans" if "Noto Sans" in families else "Sans"

    outer = tk.Frame(root, bg=bg_base, padx=20, pady=16)
    outer.pack(fill=tk.BOTH, expand=True)

    hdr_row = tk.Frame(outer, bg=bg_base)
    hdr_row.pack(fill=tk.X, pady=(0, 10))
    hdr_left = tk.Frame(hdr_row, bg=bg_base)
    hdr_left.pack(side=tk.LEFT)
    tk.Label(
        hdr_left, text="JARVIS", font=(sans_font, 9, "bold"),
        bg=bg_mantle, fg=accent_blue, highlightbackground=surface_0,
        highlightthickness=1, padx=6, pady=2,
    ).pack(side=tk.LEFT, padx=(0, 8))
    tk.Label(
        hdr_left, text="Privileged Action Request",
        font=(sans_font, 11, "bold"), bg=bg_base, fg=accent_blue,
    ).pack(side=tk.LEFT)

    user_pill = tk.Frame(
        hdr_row, bg=bg_mantle, highlightbackground=surface_0,
        highlightthickness=1, padx=8, pady=2,
    )
    user_pill.pack(side=tk.RIGHT)
    tk.Label(user_pill, text="●", font=(sans_font, 7), bg=bg_mantle, fg=accent_green).pack(side=tk.LEFT, padx=(0, 4))
    tk.Label(user_pill, text=f"user: {getpass.getuser()}", font=(mono_font, 8), bg=bg_mantle, fg=text_sub).pack(side=tk.LEFT)

    reason_sec = tk.Frame(outer, bg=bg_base)
    reason_sec.pack(fill=tk.X, pady=(0, 8))
    tk.Label(reason_sec, text="REASON FOR ELEVATION", font=(sans_font, 8, "bold"), bg=bg_base, fg=text_muted, anchor="w").pack(fill=tk.X, pady=(0, 2))
    tk.Label(reason_sec, text=reason, font=(sans_font, 10), bg=bg_base, fg=text_main, wraplength=515, justify=tk.LEFT, anchor="w").pack(fill=tk.X)

    cmd_sec = tk.Frame(outer, bg=bg_base)
    cmd_sec.pack(fill=tk.X, pady=(0, 10))
    tk.Label(cmd_sec, text="TARGET COMMAND", font=(sans_font, 8, "bold"), bg=bg_base, fg=text_muted, anchor="w").pack(fill=tk.X, pady=(0, 2))
    cmd_box = tk.Frame(cmd_sec, bg=bg_crust, highlightbackground=surface_0, highlightthickness=1, padx=8, pady=5)
    cmd_box.pack(fill=tk.X)
    tk.Label(cmd_box, text=_cmd_preview(cmd), font=(mono_font, 9), bg=bg_crust, fg=accent_green, anchor="w").pack(fill=tk.X)

    pwd_sec = tk.Frame(outer, bg=bg_base)
    pwd_sec.pack(fill=tk.X, pady=(0, 12))
    tk.Label(pwd_sec, text="ADMINISTRATOR PASSWORD", font=(sans_font, 8, "bold"), bg=bg_base, fg=text_muted, anchor="w").pack(fill=tk.X, pady=(0, 3))
    entry_wrap = tk.Frame(pwd_sec, bg=bg_mantle, highlightbackground=surface_0, highlightthickness=1)
    entry_wrap.pack(fill=tk.X)
    pwd_entry = tk.Entry(entry_wrap, show="•", font=(sans_font, 11), bg=bg_mantle, fg=text_main, insertbackground=accent_blue, relief=tk.FLAT, highlightthickness=0)
    pwd_entry.pack(fill=tk.X, padx=8, ipady=4)
    pwd_entry.focus_set()

    btn_row = tk.Frame(outer, bg=bg_base)
    btn_row.pack(fill=tk.X, side=tk.BOTTOM)

    def on_submit(event=None):
        nonlocal password
        password = pwd_entry.get()
        pwd_entry.delete(0, tk.END)
        root.destroy()

    def on_cancel(event=None):
        pwd_entry.delete(0, tk.END)
        root.destroy()

    tk.Button(btn_row, text="Authorize", font=(sans_font, 9, "bold"), bg=accent_blue, fg=bg_crust, activebackground=accent_hover, activeforeground=bg_crust, relief=tk.FLAT, padx=20, pady=5, command=on_submit, cursor="hand2").pack(side=tk.RIGHT)
    tk.Button(btn_row, text="Cancel", font=(sans_font, 9), bg=surface_0, fg=text_main, activebackground=surface_1, activeforeground=text_main, relief=tk.FLAT, padx=16, pady=5, command=on_cancel, cursor="hand2").pack(side=tk.RIGHT, padx=(0, 10))
    root.bind("<Return>", on_submit)
    root.bind("<KP_Enter>", on_submit)
    root.bind("<Escape>", on_cancel)
    root.protocol("WM_DELETE_WINDOW", on_cancel)
    root.lift()
    root.attributes("-topmost", True)
    root.mainloop()
    return True, password


def _run_cli_prompt(reason: str, cmd: str) -> tuple[bool, str | None]:
    prompt = f"JARVIS Privileged Action ({_cmd_preview(cmd)}): {reason}"
    if shutil.which("zenity"):
        proc = subprocess.run(
            ["zenity", "--password", "--title=JARVIS Privileged Action", f"--text={prompt}"],
            capture_output=True,
            text=True,
            check=False,
        )
        return True, (proc.stdout.rstrip("\n") if proc.returncode == 0 else None)
    if shutil.which("kdialog"):
        proc = subprocess.run(
            ["kdialog", "--password", prompt, "--title", "JARVIS Privileged Action"],
            capture_output=True,
            text=True,
            check=False,
        )
        return True, (proc.stdout.rstrip("\n") if proc.returncode == 0 else None)
    if shutil.which("pinentry"):
        script = (
            "SETTITLE JARVIS Privileged Action\n"
            f"SETDESC {prompt}\n"
            "SETPROMPT Password:\n"
            "GETPIN\n"
        )
        proc = subprocess.run(["pinentry"], input=script, capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                if line.startswith("D "):
                    return True, line[2:]
        return True, None
    raise FileNotFoundError("No zenity, kdialog, or pinentry found")


def _is_wayland_reachable(wayland_display: str, timeout: float = 0.25) -> bool:
    if not wayland_display:
        return False
    if os.path.isabs(wayland_display):
        sock_path = Path(wayland_display)
    else:
        runtime_dir = os.environ.get("XDG_RUNTIME_DIR", "").strip()
        if not runtime_dir:
            return False
        sock_path = Path(runtime_dir) / wayland_display
    if not sock_path.is_socket():
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(sock_path))
        return True
    except OSError:
        return False


def _is_x11_reachable(display: str, timeout: float = 0.25) -> bool:
    if not display:
        return False
    if display.startswith("/") and Path(display).is_socket():
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(timeout)
                sock.connect(display)
            return True
        except OSError:
            return False
    host, sep, rest = display.rpartition(":")
    if not sep:
        return False
    num_str = rest.split(".", 1)[0]
    if not num_str.isdigit():
        return False
    display_num = int(num_str)
    if host.rstrip("/") in ("", "unix"):
        for addr in (f"/tmp/.X11-unix/X{display_num}", f"\0/tmp/.X11-unix/X{display_num}"):
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                    sock.settimeout(timeout)
                    sock.connect(addr)
                return True
            except OSError:
                continue
        return False
    try:
        with socket.create_connection((host, 6000 + display_num), timeout=timeout):
            return True
    except OSError:
        return False


def main(argv: list[str] | None = None) -> int:
    reason, cmd, gtk_only = _prompt_context(argv)
    display = os.environ.get("DISPLAY", "").strip()
    wayland_display = os.environ.get("WAYLAND_DISPLAY", "").strip()
    if not (display or wayland_display):
        sys.stderr.write(
            "jarvis-askpass: failed initializing display dialog: no DISPLAY or WAYLAND_DISPLAY set\n"
        )
        return 1
    if not (_is_wayland_reachable(wayland_display) or _is_x11_reachable(display)):
        sys.stderr.write(
            "jarvis-askpass: failed initializing display dialog: unreachable display server\n"
        )
        return 1

    backends = [_run_gtk] if gtk_only else [
        _run_qt,
        _run_gtk,
        _run_gtk_subprocess,
        _run_tk,
        _run_cli_prompt,
    ]
    errors: list[str] = []
    for backend in backends:
        try:
            initialized, password = backend(reason, cmd)
            if initialized:
                if password is not None:
                    sys.stdout.write(password + "\n")
                    sys.stdout.flush()
                    return 0
                return 1
        except (ImportError, OSError, RuntimeError, ValueError) as err:
            errors.append(f"{backend.__name__}: {err}")

    sys.stderr.write(
        f"jarvis-askpass: failed initializing display dialog: {'; '.join(errors)}\n"
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
