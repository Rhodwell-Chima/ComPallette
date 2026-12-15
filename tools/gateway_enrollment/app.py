"""Tk frontend. Worker threads never read or update Tk widgets."""

import os
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from time import monotonic
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from tools.setup_wizard.kit import SetupError
from tools.setup_wizard.usb import serial_ports

from .backend import Backend
from .certificates import LABELS, SLOTS, synchronize
from .device import automatic_port, fingerprint, read_board
from .workflow import inspect, prepare

INK = "#112e3d"
GREEN = "#066750"
AMBER = "#885109"
RED = "#ad3532"
MUTED = "#516777"
PAPER = "#f1f5f7"


class Assistant:
    def __init__(self, root, project):
        self.root = root
        self.backend = Backend(project)
        self.events = Queue()
        self.busy = self.credentials = self.session = self.board = self.review = self.done = None
        self.ports = {}
        self.next_scan = self.check_at = 0
        self.suggest = False
        self.comparison = None
        self.automatic = tk.BooleanVar(value=True)
        self.port, self.node, self.ntp = tk.StringVar(), tk.StringVar(), tk.StringVar(value="innovation-hub03.local")
        self.site = tk.StringVar()
        root.title("ComPallete  |  Gateway enrollment")
        root.configure(bg=PAPER)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.option_add("*Font", "{Segoe UI} 10")
        self.build()
        self.node.trace_add("write", self.changed)
        self.ntp.trace_add("write", self.changed)
        self.clear_device()
        self.update_controls()
        root.after(100, self.tick)

    @staticmethod
    def label(parent, text="", color=INK, size=10, weight="normal", **options):
        return tk.Label(
            parent,
            text=text,
            bg=parent["bg"],
            fg=color,
            font=("Segoe UI", size, weight),
            anchor="w",
            justify="left",
            **options,
        )

    def build(self):
        top = tk.Frame(self.root, bg=INK, padx=22, pady=14)
        top.pack(fill="x")
        self.label(top, "ComPallete   /   Gateway enrollment", "white", 16, "bold").pack(side="left")
        self.label(top, "USB   •   LOCAL", "#a9ded5", 9, "bold").pack(side="right")
        page = tk.Frame(self.root, bg=PAPER, padx=16, pady=12)
        page.pack(fill="both", expand=True)
        login = tk.Frame(page, bg="white", padx=16, pady=10)
        login.pack(fill="x")
        self.project = self.label(login, color=MUTED, size=9, wraplength=500)
        self.project.grid(row=0, column=0, columnspan=2, sticky="w")
        self.choose = ttk.Button(login, text="Choose project…", command=self.choose_project)
        self.choose.grid(row=0, column=2, sticky="e")
        self.user, self.password = ttk.Entry(login, width=28), ttk.Entry(login, show="●", width=28)
        for i, (title, entry) in enumerate([("Username", self.user), ("Password", self.password)]):
            login.columnconfigure(i, weight=1)
            self.label(login, title, MUTED, 9).grid(row=1, column=i, sticky="w", pady=(6, 1))
            entry.grid(row=2, column=i, sticky="ew", padx=(0, 12), ipady=3)
        self.password.bind("<Return>", lambda _: self.login.invoke())
        self.login = ttk.Button(login, text="Sign in", command=self.sign_in)
        self.login.grid(row=2, column=2, sticky="ew", ipady=2)
        self.auth = self.label(login, "Sign in with your site account to check the backend.", MUTED, 9)
        self.auth.grid(row=3, column=0, columnspan=3, sticky="w", pady=(7, 0))

        columns = tk.Frame(page, bg=PAPER)
        columns.pack(fill="x", pady=10)
        left = tk.Frame(columns, bg="white", padx=16, pady=12)
        right = tk.Frame(columns, bg="white", padx=16, pady=12)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        right.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        for i, (panel, title) in enumerate([(left, "01   Connected device"), (right, "02   Gateway details")]):
            columns.columnconfigure(i, weight=1, uniform="panel", minsize=350)
            self.label(panel, title, INK, 12, "bold").pack(fill="x", pady=(0, 10))
        row = tk.Frame(left, bg="white")
        row.pack(fill="x", pady=(0, 8))
        self.selector = ttk.Combobox(row, textvariable=self.port, state="readonly", width=16)
        self.selector.pack(side="left", fill="x", expand=True, ipady=3)
        self.selector.bind("<<ComboboxSelected>>", lambda _: self.refresh())
        self.refresh_button = ttk.Button(row, text="Refresh", command=self.refresh)
        self.refresh_button.pack(side="right", padx=(8, 0))
        self.facts = {}
        for name in (
            "Hardware ID",
            "Current role",
            "Node ID",
            "Enrollment",
            "LittleFS",
            "MQTT certificate",
            "HTTPS certificate",
        ):
            row = tk.Frame(left, bg="white")
            row.pack(fill="x", pady=3)
            self.label(row, name, MUTED, 9).pack(side="left")
            self.facts[name] = self.label(row, "—", INK, 9, "bold")
            self.facts[name].pack(side="right")
        self.usb = self.label(left, color=MUTED, size=9, wraplength=304)
        self.usb.pack(fill="x", pady=(8, 0))
        self.sites = ttk.Combobox(right, textvariable=self.site, state="readonly")
        self.sites.bind("<<ComboboxSelected>>", self.site_changed)
        self.gateway = ttk.Entry(right, textvariable=self.node)
        self.clock = ttk.Entry(right, textvariable=self.ntp)
        for title, widget in [("Site", self.sites), ("Gateway ID", self.gateway), ("NTP host", self.clock)]:
            self.label(right, title, MUTED, 9).pack(fill="x")
            widget.pack(fill="x", ipady=3, pady=(1, 6))
        self.auto_box = tk.Checkbutton(
            right,
            text="Auto-install missing CAs after sign-in",
            variable=self.automatic,
            command=self.changed,
            bg="white",
            fg=INK,
            anchor="w",
            font=("Segoe UI", 9),
        )
        self.auto_box.pack(fill="x")
        self.registration = self.label(right, color=MUTED, size=9, wraplength=305)
        self.registration.pack(fill="x", pady=(3, 0))

        bottom = tk.Frame(page, bg="white", padx=16, pady=12)
        bottom.pack(fill="x")
        self.message = self.label(bottom, "Connect one ESP32 with a USB data cable.", wraplength=646)
        self.message.pack(fill="x")
        self.progress = ttk.Progressbar(bottom, mode="indeterminate")
        self.progress.pack(fill="x", pady=10)
        buttons = tk.Frame(bottom, bg="white")
        buttons.pack(fill="x")
        self.action = tk.Button(
            buttons,
            text="Generate credentials",
            command=self.generate,
            bg=GREEN,
            fg="white",
            activebackground="#075645",
            activeforeground="white",
            disabledforeground="#57706e",
            relief="flat",
            padx=16,
            pady=6,
            font=("Segoe UI", 10, "bold"),
        )
        self.action.pack(side="right")
        self.open_folder = ttk.Button(
            buttons, text="Open output folder", command=lambda: os.startfile(self.review.folder)
        )
        self.instructions = ttk.Button(buttons, text="Enrollment instructions", command=self.show_instructions)
        self.open_folder.pack(side="left")
        self.instructions.pack(side="left", padx=8)
        self.label(
            page,
            "USB certificate updates preserve credentials and queued events. MQTT activation is separate.",
            MUTED,
            9,
        ).pack(fill="x", pady=(8, 0))

    def update_controls(self):
        locked = bool(self.busy or self.done)
        for widget in (self.user, self.password, self.choose):
            widget.configure(state="disabled" if locked or self.session else "normal")
        self.project.configure(text=str(self.backend.project))
        self.login.configure(
            text="Sign out" if self.session else "Sign in", state="disabled" if self.busy else "normal"
        )
        self.selector.configure(state="disabled" if locked else "readonly")
        self.auto_box.configure(state="disabled" if locked else "normal")
        self.refresh_button.configure(state="disabled" if locked else "normal")
        self.sites.configure(state="readonly" if self.session and not locked else "disabled")
        managing = self.board and self.board.gateway
        for widget in (self.gateway, self.clock):
            widget.configure(state="normal" if self.board and not managing and not locked else "disabled")
        for widget in (self.open_folder, self.instructions):
            widget.configure(state="normal" if self.done else "disabled")
        ready = self.review and not self.busy
        title = (
            "Configure another"
            if self.done
            else ("Verify existing export" if ready and self.review.state == "verified" else "Generate credentials")
        )
        if managing:
            ready = self.comparison and not self.busy
            title = "Verify again" if ready and not self.comparison.changes else "Install & verify certificates"
        self.action.configure(text=title, state="normal" if ready else "disabled", bg=GREEN if ready else "#d8e4e5")

    def choose_project(self):
        path = filedialog.askdirectory(title="Choose a trusted ComPallete checkout", initialdir=self.backend.project)
        if path:
            self.backend = Backend(Path(path))
            self.update_controls()

    def sign_in(self):
        if self.session:
            self.credentials = self.session = self.done = None
            self.site.set("")
            self.sites.configure(values=())
            self.auth.configure(text="Signed out.", fg=MUTED)
            self.clear_device()
            self.message.configure(text="Sign in to continue.", fg=INK)
            self.refresh()
            return
        credentials = dict(username=self.user.get().strip(), password=self.password.get())
        if not all(credentials.values()):
            self.auth.configure(text="Enter both your username and password.", fg=RED)
            return
        self.password.delete(0, "end")
        self.run("login", "Checking Docker and signing in…", lambda: (credentials, self.backend.session(credentials)))

    def site_changed(self, *_):
        self.changed()
        self.suggest = True

    def changed(self, *_):
        self.suggest = False
        self.review = None
        self.comparison = None
        self.check_at = monotonic() + 0.65 if self.session and self.board and not self.board.blocked else 0
        self.registration.configure(
            text="Waiting for device and site." if not self.check_at else "Waiting to check registration…", fg=MUTED
        )
        if self.board and self.board.gateway:
            self.facts["MQTT certificate"].configure(text="Present" if self.board.ca else "Missing", fg=MUTED)
            self.facts["HTTPS certificate"].configure(text="Present" if self.board.http_ca else "Missing", fg=MUTED)
            text = "Sign in to verify both certificates."
            if self.board.ca_version != 1:
                text = "Update the ESP32 sketch for USB certificate support. Keep flash erase off."
            elif self.session:
                text = "Checking site certificates…"
                self.check_at = monotonic() + 0.1
            self.registration.configure(text=text, fg=MUTED)
        self.update_controls()

    def clear_device(self):
        self.board = self.done = None
        self.progress.configure(mode="indeterminate", value=0)
        self.node.set("")
        for label in self.facts.values():
            label.configure(text="—", fg=MUTED)
        self.usb.configure(text="Connect a board or select its COM port.", fg=MUTED)

    def refresh(self):
        self.clear_device()
        port = self.port.get()
        if port:
            self.run("board", "Reading device diagnostics…", lambda: read_board(port))

    def scan(self):
        try:
            ports = serial_ports()
        except OSError:
            ports = {}
        current = self.port.get()
        signatures = {name: fingerprint(value) for name, value in ports.items()}
        if signatures == self.ports:
            return
        self.selector.configure(values=sorted(ports))
        unchanged = current in signatures and self.ports.get(current) == signatures[current]
        self.ports = signatures
        if not unchanged:
            self.port.set(automatic_port(ports) or (current if current in ports else ""))
            self.refresh()
            if not self.port.get():
                self.message.configure(text="Select the device port." if ports else "Connect a USB device.", fg=INK)

    def generate(self):
        if self.comparison and not self.busy:
            changing = [LABELS[s] for s in self.comparison.changes if self.comparison.current[s] != "missing"]
            if changing and not messagebox.askyesno(
                "Replace different certificates?",
                f"Replace the existing {', '.join(changing)} CA on {self.board.hardware} with the verified "
                f"site CA for {self.comparison.hostname}?",
            ):
                return
            self.check_certificates(bool(self.comparison.changes))
        elif self.done:
            self.port.set("")
            self.clear_device()
            self.message.configure(text="Connect the next device or select a port.", fg=INK)
        elif self.review and not self.busy:
            self.run(
                "prepare",
                "Checking device…",
                lambda: prepare(
                    self.backend, self.credentials, self.review, lambda msg: self.events.put(("progress", msg))
                ),
            )

    def check_certificates(self, install=False):
        site = self.session["sites"][self.sites.current()]["id"]
        review = self.comparison if install else None
        self.run(
            "install" if install else "certificates",
            "Authenticating the gateway and both site certificates…",
            lambda: synchronize(
                self.backend,
                self.credentials,
                self.board,
                self.session["installation"],
                site,
                lambda msg: self.events.put(("progress", msg)),
                review,
            ),
        )

    def run(self, kind, message, function):
        self.busy = kind
        self.update_controls()
        self.progress.configure(mode="indeterminate", value=0)
        self.progress.start(15)
        self.message.configure(text=message, fg=INK)

        def worker():
            try:
                result = function()
            except SetupError as exc:
                self.events.put(("error", str(exc)))
            except Exception:
                self.events.put(
                    ("error", "Operation failed. Check the project, device and private folder, then refresh.")
                )
            else:
                self.events.put((kind, result))

        Thread(target=worker, daemon=True).start()

    def receive(self, kind, value):
        if kind == "progress":
            self.message.configure(text=value)
            return
        previous, self.busy = self.busy, None
        self.progress.stop()
        if kind == "error":
            self.review = None
            self.comparison = None
            self.message.configure(text=value, fg=RED)
            if previous == "board":
                self.usb.configure(text="Could not identify the board.", fg=RED)
            elif previous in ("install", "certificates"):
                self.registration.configure(text="Refresh to recheck both files and resume.", fg=RED)
                for name in ("MQTT certificate", "HTTPS certificate"):
                    self.facts[name].configure(text="Unverified", fg=AMBER)
            elif previous in ("prepare", "review"):
                self.registration.configure(text="Check failed. Fix the issue and refresh.", fg=RED)
        elif kind == "login":
            self.credentials, self.session = value
            sites = [f"{s['name']}  (ID {s['id']})" for s in self.session["sites"]]
            self.sites.configure(values=sites)
            self.sites.current(0)
            self.select_gateway_site()
            self.auth.configure(text="Connected   •   Installation " + self.session["installation"], fg=GREEN)
            self.message.configure(text="Site access verified. Review the connected board.", fg=GREEN)
            self.site_changed()
        elif kind == "board":
            self.board = value
            for label, text in zip(
                self.facts.values(),
                [
                    value.hardware,
                    value.role,
                    value.node,
                    "Enrolled" if value.enrolled else "Inactive",
                    "Mounted" if value.mounted else "Unavailable",
                    "Present" if value.ca else "Missing",
                    "Present" if value.http_ca else "Missing",
                ],
            ):
                label.configure(text=text, fg=INK)
            if self.session and value.gateway:
                self.select_gateway_site()
            self.node.set(
                value.node
                if value.gateway or (value.role == "GATEWAY" and not value.node.startswith("PROV-"))
                else "GW-" + value.hardware
            )
            self.suggest = True
            if value.gateway:
                self.usb.configure(text="Enrolled gateway. Credentials protected.", fg=GREEN)
                self.message.configure(text="Certificate management available for enrolled gateways.", fg=INK)
                self.update_controls()
                return
            self.usb.configure(
                text=value.blocked
                or ("Ready for review." if value.ca else "Install mqtt-ca.pem before connecting to MQTT."),
                fg=RED if value.blocked else GREEN if value.ca else AMBER,
            )
            self.message.configure(
                text=value.blocked or "Device identified. Review the site and Gateway ID.",
                fg=RED if value.blocked else INK,
            )
        elif kind in ("certificates", "install"):
            self.comparison = value
            for slot in SLOTS:
                self.facts[LABELS[slot] + " certificate"].configure(
                    text=value.label(slot), fg=AMBER if slot in value.changes else GREEN
                )
            self.registration.configure(text=f"Verified server chains for {value.hostname}", fg=GREEN)
            if (
                kind == "certificates"
                and self.automatic.get()
                and value.changes
                and all(value.current[s] == "missing" for s in value.changes)
            ):
                self.check_certificates(install=True)
                return
            if value.changes:
                names = " and ".join(LABELS[s] for s in value.changes)
                self.message.configure(text=f"{names} CA update needed. Only changed files will be written.", fg=AMBER)
            else:
                self.progress.configure(mode="determinate", value=100)
                self.message.configure(
                    text="Both CA files verified on the gateway."
                    + (" Restart the gateway when ready to reload TLS." if kind == "install" else ""),
                    fg=GREEN,
                )
        elif kind == "review":
            if self.node.get() != value.node_id:
                self.node.set(value.node_id)
                self.check_at = 0
            self.review = value
            self.registration.configure(
                text={
                    "new": "Eligible for a new gateway.",
                    "pending": "Matching unfinished registration.",
                    "verified": "Matching credentials already exported.",
                }[value.state],
                fg=GREEN,
            )
            self.message.configure(
                text="Ready to prepare protected files. Confirm that the site and Gateway ID are correct.", fg=INK
            )
        elif kind == "prepare":
            self.done = value
            self.progress.configure(mode="determinate", value=100)
            self.registration.configure(text=f"Gateway registration #{value} verified.", fg=GREEN)
            self.message.configure(
                text="Credentials prepared. Device key and gateway credential verified. Complete enrollment manually.",
                fg=GREEN,
            )
        self.update_controls()

    def select_gateway_site(self):
        if self.board and self.board.gateway:
            for i, site in enumerate(self.session["sites"]):
                if site["id"] == self.board.site:
                    self.sites.current(i)
                    break

    def tick(self):
        try:
            while True:
                self.receive(*self.events.get_nowait())
        except Empty:
            pass
        if not self.busy and not self.done and monotonic() >= self.next_scan:
            self.next_scan = monotonic() + 0.5
            self.scan()
        if not self.busy and self.check_at and monotonic() >= self.check_at:
            self.check_at = 0
            if self.board.gateway:
                self.check_certificates()
                self.root.after(80, self.tick)
                return
            fields = (
                self.board,
                self.session["installation"],
                self.session["sites"][self.sites.current()]["id"],
                self.node.get().strip(),
                self.ntp.get().strip(),
                self.suggest,
            )
            self.run("review", "Checking the registration…", lambda: inspect(self.backend, self.credentials, *fields))
        self.root.after(80, self.tick)

    def show_instructions(self):
        r = self.review
        messagebox.showinfo(
            "Manual gateway enrollment",
            f"Gateway {r.node_id}   •   Chip {r.board.hardware}   •   Registration #{self.done}\n\n"
            f"Check that the firmware defaults match installation {r.installation}, site {r.site} and NTP host "
            f"{r.ntp_host}. The serial command uses compiled defaults. If different, use the file procedure in SETUP.md.\n\n"
            "Use a private serial terminal at 115200 baud with logging and history off. Verify trust first. "
            "In setup mode enter these lines, replacing the placeholders locally.\n\n"
            f"role 2\nid {r.node_id}\ntrust-init <key> <credential>\n\n"
            "key comes from device-trust.json\ncredential comes from gateway-credentials.json\n\n"
            "After reboot, refresh this gateway to install and verify both CA files. Complete the broker password, network and activation steps "
            "in SETUP.md sections 4.3–4.5. Keep these files private.",
        )

    def close(self):
        if self.busy:
            self.message.configure(text="Wait for this operation to finish before closing.", fg=AMBER)
        else:
            self.root.destroy()
