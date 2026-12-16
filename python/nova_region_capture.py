"""Pick a screen region inside an already verified target rectangle."""
import argparse
import ctypes
from ctypes import wintypes
import json
import tkinter as tk

def pick_region(bounds, drag=None):
    left, top, right, bottom = bounds
    width, height = right - left, bottom - top
    if width < 4 or height < 4:
        raise ValueError("Region bounds are too small")
    if drag:
        x, y, end_x, end_y = drag
        if not (left <= x <= end_x - 4 and top <= y <= end_y - 4 and end_x <= right and end_y <= bottom):
            raise ValueError("Drag must fit inside the capture window")
    user32 = ctypes.windll.user32
    user32.SetProcessDPIAware()
    root = tk.Tk()
    root.withdraw()
    root.title("Nova region selection")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-alpha", .40)
    root.configure(bg="#103a66")
    root.geometry(f"{width}x{height}+0+0")
    canvas = tk.Canvas(root, bg="#103a66", bd=0, highlightthickness=0, cursor="crosshair")
    canvas.pack(fill="both", expand=True)
    hint = "Nova is selecting the region" if drag else "Drag over the region to capture"
    canvas.create_text(width // 2, min(24,height//2), text=f"{hint}  ·  Esc to cancel",
                       fill="white", font=("Segoe UI Semibold", 12))
    start = None
    box = None
    selection = None
    status = "cancelled"
    pressed = False

    def point(event):
        return max(0, min(event.x, width)), max(0, min(event.y, height))

    def begin(event):
        nonlocal start, box
        start = point(event)
        if box is not None:
            canvas.delete(box)
        box = canvas.create_rectangle(*start, *start, outline="#ffffff", width=3, fill="#32ade9")

    def move(event):
        if start is not None:
            canvas.coords(box, *start, *point(event))

    def release(event):
        nonlocal selection, start, status
        if start is None:
            return
        x, y = point(event)
        x1, x2 = sorted((start[0], x))
        y1, y2 = sorted((start[1], y))
        start = None
        if drag:
            x2 = min(width, x2 + 1)
            y2 = min(height, y2 + 1)
        if x2 - x1 < 4 or y2 - y1 < 4:
            return
        selection = dict(left=left+x1, top=top+y1, right=left+x2, bottom=top+y2)
        status = "selected"
        root.destroy()

    def timeout():
        nonlocal status
        status = "timeout"
        root.destroy()

    canvas.bind("<ButtonPress-1>", begin)
    canvas.bind("<B1-Motion>", move)
    canvas.bind("<ButtonRelease-1>", release)
    root.bind("<Escape>", lambda _: root.destroy())
    root.update_idletasks()
    user32.GetAncestor.argtypes = (ctypes.c_void_p, ctypes.c_uint)
    user32.GetAncestor.restype = ctypes.c_void_p
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.WindowFromPoint.argtypes = (wintypes.POINT,)
    user32.WindowFromPoint.restype = ctypes.c_void_p
    user32.SetWindowPos.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint)
    root.deiconify()
    root.update_idletasks()
    hwnd = user32.GetAncestor(root.winfo_id(), 2)
    user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), left, top, width, height, 0x0040)
    root.focus_force()

    def release_mouse():
        nonlocal pressed
        if pressed:
            user32.mouse_event(4, 0, 0, 0, 0)
            pressed = False

    def drag_step(step=0):
        nonlocal pressed, status
        steps = 16
        px = x + (end_x - 1 - x) * step // steps
        py = y + (end_y - 1 - y) * step // steps
        hit = user32.WindowFromPoint(wintypes.POINT(px, py))
        if (user32.GetForegroundWindow() != hwnd or user32.GetAncestor(hit, 2) != hwnd
                or (step == 0 and user32.GetAsyncKeyState(1) & 0x8000)
                or not user32.SetCursorPos(px, py)):
            status = "interrupted"
            release_mouse()
            root.destroy()
            return
        if step == 0:
            user32.mouse_event(2, 0, 0, 0, 0)
            pressed = True
        if step < steps:
            root.after(12, lambda: drag_step(step + 1))
        else:
            release_mouse()

    if drag:
        root.after(140, drag_step)
    root.after(2500 if drag else 60000, timeout)
    try:
        root.mainloop()
    finally:
        release_mouse()
    return selection or {"status": status}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bounds", type=int, nargs=4, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"), required=True)
    parser.add_argument("--drag", type=int, nargs=4, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
    args = parser.parse_args()
    result = pick_region(args.bounds, args.drag)
    print(json.dumps(result))
    if "status" in result:
        raise SystemExit(2)
