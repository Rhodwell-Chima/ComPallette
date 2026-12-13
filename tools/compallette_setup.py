"""Prepared-kit desktop entry point."""

import argparse
from pathlib import Path
import queue
import sys
from threading import Thread
from time import monotonic
import webbrowser

if __name__ == '__main__' and not __package__ and not getattr(sys, 'frozen', False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.setup_wizard.kit import Kit, SetupError, require
from tools.setup_wizard.platforms import current
from tools.setup_wizard.server import Server
from tools.setup_wizard.usb import USB, serial_ports
from tools.setup_wizard.workflow import Workflow


class App:
    def __init__(self, window, directory, host, profile=None, native_tools=False):
        import tkinter as tk
        from tkinter import ttk

        self.window, self.directory = window, directory
        self.host, self.native_tools = host, native_tools
        self.queue = queue.Queue()
        self.server = self.board = None
        self.busy = False
        self.ready = False
        self.started = None
        self.history = []
        self.profile = tk.StringVar(value=str(profile or directory / 'site.json'))
        self.port, self.zone, self.node = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.username, self.password, self.wifi = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.role = tk.StringVar(value='gateway')
        self.chosen = tk.StringVar()
        self.generic = tk.BooleanVar()
        self.progress = tk.StringVar(value='Plug in one ESP32 and select Check device.')
        self.summary = tk.StringVar()
        window.title('ComPallete Setup')
        panel = ttk.Frame(window, padding=24)
        panel.grid(sticky='nsew')
        panel.columnconfigure(1, weight=1)
        ttk.Label(panel, text='ComPallete Setup', font=('Segoe UI', 18, 'bold')).grid(columnspan=2, sticky='w', pady=(0, 14))
        self.profile_button = ttk.Button(panel, text='Choose site profile', command=self.choose_profile)
        self.profile_button.grid(row=1, column=0, sticky='w')
        self.profile_label = ttk.Label(panel, textvariable=self.profile, wraplength=380)
        self.profile_label.grid(row=1, column=1, columnspan=2, sticky='w', padx=8)
        self.kit_button = ttk.Button(panel, text='Choose setup kit', command=self.choose_kit)
        self.kit_button.grid(row=0, column=2, sticky='e', pady=(0, 14))
        ttk.Label(panel, text='USB device').grid(row=2, column=0, sticky='w', pady=8)
        self.ports = ttk.Combobox(panel, textvariable=self.port, state='readonly', width=14)
        self.ports.grid(row=2, column=1, sticky='w', padx=8)
        self.ports.bind('<<ComboboxSelected>>', self.clear_board)
        self.check = ttk.Button(panel, text='Check device', command=self.identify)
        self.check.grid(row=2, column=2, sticky='e')
        self.confirmation = ttk.Checkbutton(panel, text='This is a generic ESP32-S3 board (not a Feather)', variable=self.generic)
        self.confirmation.grid(row=3, column=0, columnspan=3, sticky='w')
        self.confirmation.grid_remove()
        ttk.Label(panel, textvariable=self.chosen).grid(row=4, column=0, columnspan=3, sticky='w', pady=(6, 12))
        self.fields = []
        for row, (label, variable) in enumerate((('Administrator', self.username), ('Administrator password', self.password),
                                                ('Gateway Wi-Fi password', self.wifi), ('Device ID', self.node)), start=5):
            caption = ttk.Label(panel, text=label)
            caption.grid(row=row, column=0, sticky='w', pady=3)
            entry = ttk.Entry(panel, textvariable=variable, show='•' if 'password' in label else '')
            entry.grid(row=row, column=1, columnspan=2, sticky='ew', padx=8)
            self.fields.append((caption, entry))
        ttk.Label(panel, text='Role').grid(row=9, column=0, sticky='w', pady=3)
        self.roles = ttk.Combobox(panel, state='readonly', textvariable=self.role, values=['gateway'])
        self.roles.grid(row=9, column=1, columnspan=2, sticky='ew', padx=8)
        self.roles.bind('<<ComboboxSelected>>', self.display_role)
        self.zone_label = ttk.Label(panel, text='Anchor zone')
        self.zone_label.grid(row=10, column=0, sticky='w', pady=3)
        self.zones = ttk.Combobox(panel, state='readonly', textvariable=self.zone)
        self.zones.grid(row=10, column=1, columnspan=2, sticky='ew', padx=8)
        ttk.Label(panel, textvariable=self.summary, wraplength=490).grid(row=11, column=0, columnspan=3, sticky='w', pady=(12, 3))
        self.bar = ttk.Progressbar(panel, mode='indeterminate')
        self.bar.grid(row=12, column=0, columnspan=3, sticky='ew', pady=(8, 0))
        ttk.Label(panel, textvariable=self.progress, wraplength=490).grid(row=13, column=0, columnspan=3, sticky='w', pady=(8, 12))
        buttons = ttk.Frame(panel)
        buttons.grid(row=14, column=0, columnspan=3, sticky='ew')
        self.start = ttk.Button(buttons, text='Start setup', command=self.start_setup, state='disabled')
        self.start.pack(side='left', padx=(0, 6))
        self.cockpit = ttk.Button(buttons, text='Open Cockpit', command=self.open_cockpit, state='disabled')
        self.cockpit.pack(side='left', padx=6)
        self.add = ttk.Button(buttons, text='Add device', command=self.add_device, state='disabled')
        self.add.pack(side='left', padx=6)
        ttk.Button(buttons, text='Copy diagnostics', command=self.copy_diagnostics).pack(side='left', padx=6)
        ttk.Button(panel, text='Manual setup', command=self.manual).grid(row=15, column=0, sticky='w', pady=(10, 0))
        self.display_role()
        self.window.protocol('WM_DELETE_WINDOW', self.close)
        self.window.after(100, self.poll)

    def choose_profile(self):
        from tkinter import filedialog

        selection = filedialog.askopenfilename(title='Select the prepared site profile', filetypes=[('Site profile', '*.json')])
        if selection:
            self.profile.set(selection)
            self.clear_board()

    def choose_kit(self):
        from tkinter import filedialog

        selection = filedialog.askdirectory(title='Select the extracted setup kit folder')
        if selection:
            self.directory = Path(selection).resolve()
            self.clear_board()
            self.progress.set('Choose the site profile and check the connected device.')

    def clear_board(self, _event=None):
        self.board = None
        self.generic.set(False)
        self.confirmation.grid_remove()
        self.chosen.set('')
        self.start.configure(state='disabled')

    def display_role(self, _event=None):
        role = self.role.get()
        for widget in self.fields[2]:
            widget.grid() if role == 'gateway' else widget.grid_remove()
        for widget in (self.zone_label, self.zones):
            widget.grid() if role == 'anchor' else widget.grid_remove()
        if role == 'gateway' and self.server:
            self.node.set(self.server.kit.profile['gateway_id'])
        self.fields[3][1].configure(state='readonly' if role == 'gateway' else 'normal')

    def run_job(self, name, function):
        self.busy = True
        for widget in (self.start, self.check, self.profile_button, self.kit_button, self.ports, self.roles, self.add):
            widget.configure(state='disabled')
        self.bar.start(15)

        def work():
            try:
                self.queue.put((name, function()))
            except SetupError as error:
                self.queue.put(('error', str(error)))
            except Exception:
                self.queue.put(('error', 'Setup could not complete this step. Check the prepared kit and retry.'))

        Thread(target=work, daemon=True).start()

    def identify(self):
        port, profile = self.port.get(), Path(self.profile.get())
        self.clear_board()
        self.progress.set('Checking the USB device, release files, and local network…')

        def check():
            require(port, 'Connect the ESP32 and select its USB port.')
            kit = Kit(self.directory, profile, host=self.host, native_tools=self.native_tools)
            root = self.host.state_root() / kit.profile['hostname'].lower()
            server = Server(kit, root)
            server.preflight()
            chip, hardware = USB.identify(kit, port)
            return server, USB(kit, port, chip, hardware)

        self.run_job('identified', check)

    def start_setup(self):
        if not self.board or self.busy:
            return
        if self.board.chip == 'esp32s3' and not self.generic.get():
            self.progress.set('Confirm the board model. Feather ESP32-S3 uses the manual path.')
            return
        if not self.username.get().strip() or not self.password.get():
            self.progress.set('Enter the site administrator username and password.')
            return
        if self.port.get() != self.board.port:
            self.clear_board()
            self.progress.set('Check the selected USB device before starting.')
            return
        credentials = {'username': self.username.get().strip(), 'password': self.password.get()}
        fields = (self.role.get(), self.node.get().strip(), self.zone.get(), self.wifi.get())
        if fields[0] != 'anchor':
            fields = (*fields[:2], self.server.kit.profile['gateway_zone'] if fields[0] == 'gateway' else '', fields[3])
        self.started = monotonic()
        self.history.clear()
        workflow = Workflow(self.server, self.board, lambda message: self.queue.put(('progress', message)))
        self.run_job('finished', lambda: workflow.run_setup(credentials, *fields))

    def poll(self):
        while not self.queue.empty():
            event, value = self.queue.get_nowait()
            if event == 'progress':
                self.history.append(f'{monotonic() - self.started:.1f}s  {value}')
                self.progress.set(value)
                continue
            self.busy = False
            self.bar.stop()
            for item in (self.check, self.profile_button, self.kit_button):
                item.configure(state='normal')
            for item in (self.ports, self.roles):
                item.configure(state='readonly')
            self.add.configure(state='normal' if self.ready else 'disabled')
            if event == 'identified':
                self.server, self.board = value
                p = self.server.kit.profile
                self.ready = (self.server.root / 'gateway-ready.json').is_file()
                self.cockpit.configure(state='normal' if self.ready else 'disabled')
                self.add.configure(state='normal' if self.ready else 'disabled')
                self.roles.configure(values=['gateway', 'wearable', 'anchor'] if self.ready else ['gateway'])
                if not self.ready:
                    self.role.set('gateway')
                self.chosen.set(f'{self.board.chip.upper()}  •  Chip {self.board.hardware}')
                if self.board.chip == 'esp32s3':
                    self.confirmation.grid()
                self.zones.configure(values=[zone['code'] for zone in p['zones']])
                self.summary.set(f"{p['site_name']}  •  {p['hostname']}  •  Wi-Fi {p['wifi_ssid']}  •  Channel {p['channel']}")
                self.display_role()
                self.start.configure(state='normal', text='Start setup')
                self.progress.set('Review the site and chip ID, then click Start setup.')
            elif event == 'finished':
                self.ready = True
                self.password.set('')
                self.wifi.set('')
                self.progress.set(f'Ready. Authenticated data verified in {value:.1f} seconds.')
                self.history.append(self.progress.get())
                self.cockpit.configure(state='normal')
                self.add.configure(state='normal')
            else:
                self.history.append(value)
                self.progress.set(value)
                self.start.configure(state='normal' if self.board else 'disabled', text='Retry')
            self.started = None
        if not self.busy:
            try:
                ports = sorted(serial_ports())
            except OSError:
                ports = []
            self.ports.configure(values=ports)
            if self.port.get() not in ports:
                self.clear_board()
                self.port.set(ports[0] if len(ports) == 1 else '')
        elif self.started and monotonic() - self.started >= 120 and not self.progress.get().startswith('Still verifying'):
            self.progress.set('Still verifying. ' + self.progress.get())
        self.window.after(250, self.poll)

    def add_device(self):
        self.clear_board()
        self.port.set('')
        self.role.set('wearable')
        self.node.set('')
        self.zone.set('')
        self.display_role()
        self.progress.set('Plug in the next device and click Check device.')

    def open_cockpit(self):
        webbrowser.open(self.server.cockpit.origin)

    def copy_diagnostics(self):
        self.window.clipboard_clear()
        self.window.clipboard_append('\n'.join(['ComPallete Setup', self.chosen.get(), *self.history]))

    def manual(self):
        webbrowser.open((self.directory / 'SETUP.md').as_uri())

    def close(self):
        if self.busy:
            self.progress.set('A setup operation is running. Wait for this step to finish before closing.')
        else:
            self.window.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kit', type=Path)
    parser.add_argument('--profile', type=Path)
    parser.add_argument('--native-tools', action='store_true')
    options = parser.parse_args()
    try:
        host = current()
    except ValueError as error:
        parser.error(str(error))
    if options.native_tools and host.NAME != 'linux':
        parser.error('--native-tools requires Linux.')
    try:
        import tkinter as tk
        from tkinter import messagebox
        import serial.tools.list_ports  # noqa: F401 - fail before starting the Tk polling loop
    except ImportError:
        parser.error('Use Python with Tk and install the setup extra (pyserial 3.5).')
    try:
        window = tk.Tk()
    except tk.TclError:
        raise SystemExit('Open ComPallete Setup from a desktop session. On Linux, enable X11 or XWayland.') from None
    directory = (options.kit or (Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False)
                                 else Path.cwd())).resolve()
    try:
        with host.application_lock():
            App(window, directory, host, options.profile, options.native_tools)
            window.mainloop()
    except (SetupError, OSError, ValueError) as error:
        messagebox.showerror('ComPallete Setup', str(error))
        window.destroy()
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
