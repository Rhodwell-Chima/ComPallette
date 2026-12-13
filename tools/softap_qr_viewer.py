"""Display the active ComPallete SoftAP credentials from the USB serial CLI."""

import argparse
import re
from dataclasses import dataclass, field
from time import monotonic


PORTAL_HEADER = "|         COMPALLETTE LOCAL WI-FI CAPTIVE PORTAL ONLINE        |"
PORTAL_URL = "http://192.168.4.1"
SSID = re.compile(r"\|-- SoftAP SSID\s*:\s*(Compallette-Setup-[0-9A-F]{6})")
PASSWORD = re.compile(r"\|-- Setup Password\s*:\s*([A-Za-z0-9]{12}) \(temporary; shown only on serial\)")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
PORTAL_INACTIVE = (
    "[CLI] Captive portal is not active.",
    "[PORTAL] Captive portal is not active;",
)
RESTART_MARKERS = (
    "CP_BOOT: Firmware starting;",
    "CP_BOOT: Restart followed",
    "CP_BOOT: Entering production mesh mode;",
    "CP_PORTAL: Captive portal stopped",
    "[PORTAL] Rebooting node to apply new configuration",
    "[CLI] Restarting ESP32",
    "[CLI] Entering SoftAP Setup Mode",
    "[CLI] Transitioning node to Production Mesh Mode",
    "[SETUP] BOOT button released. Restarting now",
    "rst:0x",
)


@dataclass(frozen=True)
class Credentials:
    ssid: str
    password: str = field(repr=False)


class PortalResponse:
    """Assemble a complete credential block from arbitrarily split serial reads."""

    def __init__(self):
        self.partial = bytearray()
        self.discard_line = False
        self.clear_block()

    def clear_block(self):
        self.in_block = False
        self.ssid = None
        self.password = None

    def feed(self, chunk):
        for byte in chunk:
            if byte == 10:
                line = self.partial.decode("ascii", errors="replace")
                self.partial.clear()
                if not self.discard_line:
                    event = self.read_line(ANSI.sub("", line).strip())
                    if event is not None:
                        yield event
                self.discard_line = False
            elif len(self.partial) < 512:
                self.partial.append(byte)
            else:
                self.discard_line = True
                self.clear_block()

    def read_line(self, line):
        if line.startswith(PORTAL_INACTIVE):
            self.clear_block()
            return "inactive"
        if any(marker in line for marker in RESTART_MARKERS):
            self.clear_block()
            return "restart"
        if line == PORTAL_HEADER:
            self.clear_block()
            self.in_block = True
        elif self.in_block:
            if match := SSID.fullmatch(line):
                self.ssid = match[1]
            elif match := PASSWORD.fullmatch(line):
                self.password = match[1]
            elif line.startswith("|-- Portal URL"):
                credentials = None
                if self.ssid and self.password and line.partition(":")[2].strip() == PORTAL_URL:
                    credentials = Credentials(self.ssid, self.password)
                self.clear_block()
                return credentials
        return None


def wifi_payload(credentials):
    ssid = re.sub(r'([\\;,":])', r"\\\1", credentials.ssid)
    password = re.sub(r'([\\;,":])', r"\\\1", credentials.password)
    return f"WIFI:T:WPA;S:{ssid};P:{password};;"


def qr_matrix(credentials):
    import qrcode

    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    qr.add_data(wifi_payload(credentials))
    qr.make(fit=True)
    return qr.get_matrix()


class SetupViewer:
    def __init__(self, root, tk, ttk, serial, list_ports):
        self.root = root
        self.serial = serial
        self.list_ports = list_ports
        self.connection = None
        self.parser = PortalResponse()
        self.request_until = None
        self.next_query = 0
        self.port = tk.StringVar()
        self.native_usb = tk.BooleanVar()
        self.status = tk.StringVar(value="Connect an ESP32 in setup mode and select its serial port.")
        self.network = tk.StringVar()

        root.title("ComPallete Setup Viewer")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        panel = ttk.Frame(root, padding=20)
        panel.grid()
        connection = ttk.Frame(panel)
        connection.grid(sticky="ew")
        ttk.Label(connection, text="Serial port").grid(row=0, column=0, sticky="w")
        self.ports = ttk.Combobox(connection, textvariable=self.port, state="readonly", width=18)
        self.ports.grid(row=0, column=1, padx=8)
        self.ports.bind("<<ComboboxSelected>>", self.change_connection)
        ttk.Button(connection, text="Rescan ports", command=self.rescan).grid(row=0, column=2)
        ttk.Checkbutton(
            panel, text="Native USB CDC (ESP32-S3 USB port)", variable=self.native_usb, command=self.change_connection
        ).grid(sticky="w", pady=(8, 12))
        ttk.Button(panel, text="Show / Refresh Wi-Fi QR", command=self.request_qr).grid(sticky="ew")
        self.canvas = tk.Canvas(panel, width=320, height=320, background="white", highlightthickness=0)
        self.canvas.grid(pady=(12, 8))
        ttk.Label(panel, textvariable=self.network).grid(sticky="w")
        ttk.Label(panel, text=f"After joining, open {PORTAL_URL} if setup doesn’t open.").grid(sticky="w")
        ttk.Label(panel, textvariable=self.status, wraplength=320, justify="left").grid(sticky="w", pady=(8, 0))
        self.rescan()
        root.after(50, self.poll)

    def rescan(self):
        ports = sorted(port.device for port in self.list_ports.comports())
        selected = self.port.get()
        self.ports.configure(values=ports)
        if selected not in ports:
            self.port.set(ports[0] if len(ports) == 1 else "")
            self.change_connection()
        if not ports:
            self.status.set("No serial ports found. Connect the ESP32 with a USB data cable, then rescan.")

    def clear_qr(self, message):
        self.canvas.delete("all")
        self.network.set("")
        self.status.set(message)

    def disconnect(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None
        self.request_until = None
        self.parser = PortalResponse()

    def change_connection(self, _event=None):
        self.disconnect()
        self.clear_qr("Select the device’s port and click Show / Refresh Wi-Fi QR.")

    def request_qr(self):
        port = self.port.get()
        self.clear_qr("Reading the active setup network…")
        if not port:
            self.clear_qr("Select the ESP32’s serial port first.")
            return
        try:
            if self.connection is None:
                connection = self.serial.Serial(baudrate=115200, timeout=0, write_timeout=0.2, exclusive=True)
                connection.port = port
                connection.dtr = self.native_usb.get()
                connection.rts = self.native_usb.get()
                connection.open()
                self.connection = connection
            self.connection.reset_input_buffer()
        except (OSError, self.serial.SerialException):
            self.disconnect()
            self.clear_qr(f"Could not open {port}. Check serial permissions, close other serial tools and reconnect.")
            return
        self.parser = PortalResponse()
        self.next_query = monotonic() + 0.35
        self.request_until = self.next_query + 5

    def show_qr(self, credentials):
        try:
            matrix = qr_matrix(credentials)
        except (ImportError, ValueError):
            self.clear_qr("Could not create the QR. Check the viewer dependencies, then refresh.")
            return
        scale = 320 // len(matrix)
        inset = (320 - scale * len(matrix)) // 2
        for y, row in enumerate(matrix):
            for x, dark in enumerate(row):
                if dark:
                    left, top = inset + x * scale, inset + y * scale
                    self.canvas.create_rectangle(left, top, left + scale, top + scale, fill="black", width=0)
        self.network.set(credentials.ssid)
        self.status.set("Scan with your phone camera and choose Join Wi-Fi.")

    def handle_event(self, event):
        if event == "restart":
            if self.request_until is None:
                self.clear_qr("Setup stopped or the device restarted. Refresh after setup mode is active.")
        elif event == "inactive":
            self.request_until = None
            self.clear_qr("Setup mode is inactive. Hold BOOT for 3 seconds, wait for restart, then refresh.")
        elif self.request_until is not None:
            self.request_until = None
            self.show_qr(event)

    def poll(self):
        if self.connection is not None:
            try:
                now = monotonic()
                if self.request_until is not None:
                    if now >= self.request_until:
                        self.request_until = None
                        self.parser = PortalResponse()
                        self.clear_qr("No complete setup response. Check the port and USB mode, then refresh.")
                    elif now >= self.next_query:
                        self.connection.write(b"portal\n")
                        self.next_query = now + 1.5
                for event in self.parser.feed(self.connection.read(4096)):
                    self.handle_event(event)
            except (OSError, self.serial.SerialException):
                self.disconnect()
                self.clear_qr("Serial connection lost. Reconnect the ESP32, rescan ports, and refresh.")
        self.root.after(50, self.poll)

    def close(self):
        self.disconnect()
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        import tkinter as tk
        from tkinter import ttk

        import qrcode  # noqa: F401 - check before opening the serial port
        import serial
        from serial.tools import list_ports
    except ImportError:
        parser.error("Use Python with Tk and install the qr extra (pyserial and qrcode).")

    try:
        root = tk.Tk()
    except tk.TclError:
        parser.error("Open the QR viewer from a desktop session. On Linux, enable X11 or XWayland.")
    SetupViewer(root, tk, ttk, serial, list_ports)
    root.mainloop()


if __name__ == "__main__":
    main()
