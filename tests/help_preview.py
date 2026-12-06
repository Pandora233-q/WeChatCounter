"""Open the help dialog for a visual check."""
import pathlib
import sys
import tkinter as tk

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app as appmod


def main():
    root = tk.Tk()
    application = appmod.App(root)
    root.after(600, application._show_help)
    root.after(600000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
