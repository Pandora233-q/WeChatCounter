"""Fake chat server window for UI/engine diagnostics (no engine)."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness import Harness


def main():
    h = Harness()
    h.root.lift()
    h.root.attributes("-topmost", True)
    h.root.update()
    h.root.after(500, lambda: h.root.attributes("-topmost", False))
    print("REGION", h.region(), flush=True)
    h.root.mainloop()


if __name__ == "__main__":
    main()
