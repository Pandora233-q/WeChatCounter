"""Render the results view with sample numbers (for screenshots / manual check)."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app as appmod
from engine import Message, RunResult


def main():
    root = appmod.tk.Tk()
    application = appmod.App(root)
    messages = []
    for i in range(30):
        label = "self" if i % 2 else "other"
        messages.append(Message(uid=i, label=label, x=30 if label == "other" else 500,
                                content_y=i * 82.0, first_frame=i // 2,
                                first_time=i * 0.4, last_frame=i // 2 + 2,
                                last_screen_y=(i * 82.0) % 400, score=0.94))
    result = RunResult(self_count=15, other_count=15, messages=messages,
                       frames=12, scroll_px=2020, elapsed=9.4, stopped="top",
                       window_title="微信 · 黄睿哲", warning="")
    application.result = result
    application._render_result(result)
    application._show_results()
    application._set_status("统计完成", "ok")
    root.after(600000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
