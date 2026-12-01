"""Pick a screen region inside an already verified target rectangle."""
import argparse
import ctypes
import json
import tkinter as tk

def pick_region(bounds):
    left, top, right, bottom = bounds
    width, height = right - left, bottom - top
    if width < 4 or height < 4:
        raise ValueError("Region bounds are too small")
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
    canvas.create_text(width // 2, min(24,height//2), text="Drag to select  ·  Esc to cancel",
                       fill="white", font=("Segoe UI Semibold", 12))
    start = None
    box = None
    selection = None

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
        nonlocal selection
        if start is None:
            return
        x, y = point(event)
        x1, x2 = sorted((start[0], x))
        y1, y2 = sorted((start[1], y))
        if x2 - x1 < 4 or y2 - y1 < 4:
            return
        selection = dict(left=left+x1, top=top+y1, right=left+x2, bottom=top+y2)
        root.destroy()

    canvas.bind("<ButtonPress-1>", begin)
    canvas.bind("<B1-Motion>", move)
    canvas.bind("<ButtonRelease-1>", release)
    root.bind("<Escape>", lambda _: root.destroy())
    root.update_idletasks()
    user32.GetAncestor.argtypes = (ctypes.c_void_p, ctypes.c_uint)
    user32.GetAncestor.restype = ctypes.c_void_p
    user32.SetWindowPos.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint)
    root.deiconify()
    root.update_idletasks()
    hwnd = user32.GetAncestor(root.winfo_id(), 2)
    user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), left, top, width, height, 0x0040)
    root.focus_force()
    root.after(60000, root.destroy)
    root.mainloop()
    return selection

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bounds", type=int, nargs=4, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"), required=True)
    args = parser.parse_args()
    result = pick_region(args.bounds)
    if result is None:
        raise SystemExit(2)
    print(json.dumps(result))
