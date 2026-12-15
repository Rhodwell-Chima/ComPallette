"""Launch the Windows gateway enrollment desktop."""

import argparse
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, help="Trusted local ComPallete Compose checkout")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Use this assistant on the Windows Docker Desktop host.")
    import tkinter as tk
    from tkinter import messagebox

    from tools.gateway_enrollment.app import Assistant
    from tools.gateway_enrollment.backend import COMMAND
    from tools.setup_wizard.kit import SetupError
    from tools.setup_wizard.windows import application_lock

    root = tk.Tk()
    root.withdraw()
    try:
        with application_lock():
            base = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve()
            project = args.project or next((p for p in base.parents if (p / COMMAND).is_file()), Path.cwd())
            Assistant(root, project)
            root.deiconify()
            root.mainloop()
    except SetupError as exc:
        messagebox.showerror("ComPallete Enrollment", str(exc), parent=root)
        root.destroy()


if __name__ == "__main__":
    main()
