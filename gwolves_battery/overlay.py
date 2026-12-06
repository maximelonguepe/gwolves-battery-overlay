"""Borderless always-on-top overlay window."""
import os
import threading
import time
import tkinter as tk
import tkinter.font as tkfont

from . import config as cfgmod
from . import desktop
from . import trayicon
from .protocol import find_device, read_battery

# Key colour Windows renders fully transparent.
TRANSPARENT_KEY = "#010203"

STYLES = ("pill", "ring", "minimal")

# Shorter wait after a failed read, so a mouse that was merely
# asleep shows up again quickly instead of after a full interval.
RETRY_SECONDS = 15


class Overlay(object):
    def __init__(self, cfg, config_path=None):
        self.cfg = cfg
        self.config_path = config_path
        self.state = {"percent": None, "charging": False, "last_ok": 0}
        self._placed = None
        self._lock = threading.Lock()
        self._wake = threading.Event()

        overlay = cfg["overlay"]
        self.root = tk.Tk()
        self.root.title("Mouse battery")
        self.root.overrideredirect(True)
        if overlay.get("always_on_top", True):
            self.root.attributes("-topmost", True)
        self.root.attributes("-transparentcolor", TRANSPARENT_KEY)
        self.root.attributes("-alpha", self._clamp_opacity(overlay["opacity"]))
        self.root.configure(bg=TRANSPARENT_KEY)

        self.canvas = tk.Canvas(self.root, bg=TRANSPARENT_KEY,
                                highlightthickness=0, bd=0)
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self._drag_start)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<Button-3>", self._popup)

        self._log("config %s -> anchor=%s style=%s size=%s x=%s y=%s"
                  % (config_path, overlay.get("anchor"),
                     overlay.get("style"), overlay.get("font_size"),
                     overlay.get("x"), overlay.get("y")))
        self._tray = None
        self._build_menu()
        if self._mode() == "tray":
            self._start_tray()
        threading.Thread(target=self._poll_loop, daemon=True).start()
        self._draw()
        self._tick()

    # ------------------------------------------------------------- helpers

    @staticmethod
    def _clamp_opacity(value):
        try:
            return min(1.0, max(0.1, float(value)))
        except (TypeError, ValueError):
            return 0.92

    def _persist(self):
        if self.config_path is not False:
            cfgmod.save(self.cfg, self.config_path)

    def _mode(self):
        return self.cfg["overlay"].get("mode", "window")

    def _start_tray(self):
        """Hand the display over to a real notification-area icon."""
        try:
            self._tray = trayicon.TrayIcon()
        except Exception as exc:
            self._log("tray icon unavailable: %s" % exc)
            self.cfg["overlay"]["mode"] = "window"
            self._tray = None
            return
        self._tray.set_menu([
            ("Refresh now", self._wake.set),
            None,
            ("Show as a window", lambda: self._set_mode("window")),
            None,
            ("Quit", self.root.destroy),
        ])
        self.root.withdraw()
        self._pump_tray()

    def _stop_tray(self):
        if self._tray is not None:
            self._tray.close()
            self._tray = None

    def _pump_tray(self):
        """Drive the icon's message queue from the Tk loop.

        Running it here instead of on a thread keeps menu commands on the
        UI thread, so they can touch Tk without any hand-off.
        """
        if self._tray is None:
            return
        try:
            self._tray.pump()
        except Exception as exc:
            self._log("tray pump failed: %s" % exc)
        self.root.after(50, self._pump_tray)

    def _set_mode(self, mode):
        if mode == self._mode():
            return
        self.cfg["overlay"]["mode"] = mode
        self._persist()
        if mode == "tray":
            self._start_tray()
        else:
            self._stop_tray()
            self.root.deiconify()
            self._placed = None
        self._draw()

    def _update_tray(self, pct, charging):
        colors = self._colors()
        text = "--" if pct is None else str(pct)
        colour = cfgmod.status_color(pct, charging, colors)
        # White digits vanish on a light taskbar, so the ink follows the
        # system theme rather than being fixed.
        ink = (colors["outline"] if desktop.taskbar_is_light()
               else colors["text"])
        ratio = None if pct is None else pct / 100.0
        if pct is None:
            tooltip = "Mouse battery: unavailable"
        else:
            tooltip = "Mouse battery: %d%%" % pct
            if charging:
                tooltip += " - charging"
        self._tray.update(text, colour, tooltip, ink, ratio)

    def _apply_position(self):
        """Place the window, by anchor when one is set, else by x/y.

        Called after every redraw because the widget changes width with the
        level and the style, and an anchored corner has to stay put while
        the size moves.
        """
        overlay = self.cfg["overlay"]
        anchor = overlay.get("anchor", "custom")
        width = self.canvas.winfo_reqwidth()
        height = self.canvas.winfo_reqheight()
        pos = None
        if anchor and anchor != "custom":
            try:
                pos = desktop.anchor_position(
                    anchor, width, height,
                    int(overlay.get("margin_x", 12)),
                    int(overlay.get("margin_y", 0)),
                    self.root.winfo_screenwidth(),
                    self.root.winfo_screenheight())
            except Exception:
                pos = None
        if pos is None:
            pos = (int(overlay["x"]), int(overlay["y"]))
        if pos != self._placed:
            self.root.geometry("+%d+%d" % pos)
            self._placed = pos

    def _colors(self):
        return self.cfg["colors"]

    def _font(self, scale=1.0):
        overlay = self.cfg["overlay"]
        return tkfont.Font(family=overlay.get("font_family", "Segoe UI"),
                           size=max(7, int(int(overlay["font_size"]) * scale)),
                           weight="bold")

    # --------------------------------------------------------- interaction

    def _build_menu(self):
        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="Refresh now", command=self._wake.set)
        self.menu.add_separator()

        style_menu = tk.Menu(self.menu, tearoff=0)
        for key, label in (("pill", "Pill (icon + %)"),
                           ("ring", "Ring"),
                           ("minimal", "Minimal (text only)")):
            style_menu.add_command(
                label=label, command=lambda v=key: self._set("style", v))
        self.menu.add_cascade(label="Style", menu=style_menu)

        pos_menu = tk.Menu(self.menu, tearoff=0)
        for key, label in (("tray", "Beside the clock"),
                           ("bottom-right", "Bottom right"),
                           ("bottom-left", "Bottom left"),
                           ("top-right", "Top right"),
                           ("top-left", "Top left"),
                           ("custom", "Free (drag it)")):
            pos_menu.add_command(
                label=label, command=lambda v=key: self._set_anchor(v))
        self.menu.add_cascade(label="Position", menu=pos_menu)

        size_menu = tk.Menu(self.menu, tearoff=0)
        for size in (14, 16, 20, 26, 34, 44):
            size_menu.add_command(
                label="%d px" % size,
                command=lambda v=size: self._set("font_size", v))
        self.menu.add_cascade(label="Size", menu=size_menu)

        alpha_menu = tk.Menu(self.menu, tearoff=0)
        for value in (1.0, 0.92, 0.8, 0.65, 0.5):
            alpha_menu.add_command(
                label="%d %%" % int(value * 100),
                command=lambda v=value: self._set_opacity(v))
        self.menu.add_cascade(label="Opacity", menu=alpha_menu)

        self.menu.add_separator()
        self.menu.add_command(label="Show as a taskbar icon",
                              command=lambda: self._set_mode("tray"))
        self.menu.add_separator()
        self.menu.add_command(label="Quit", command=self.root.destroy)

    def _popup(self, event):
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def _drag_start(self, event):
        self._off = (event.x_root - self.root.winfo_x(),
                     event.y_root - self.root.winfo_y())

    def _drag_move(self, event):
        x = event.x_root - self._off[0]
        y = event.y_root - self._off[1]
        self.root.geometry("+%d+%d" % (x, y))
        overlay = self.cfg["overlay"]
        overlay["x"], overlay["y"] = x, y
        # Dragging is an explicit choice of position, so it releases any
        # anchor rather than fighting it on the next redraw.
        overlay["anchor"] = "custom"
        self._placed = (x, y)
        self._persist()

    def _set(self, key, value):
        self.cfg["overlay"][key] = value
        self._persist()
        self._draw()

    def _set_anchor(self, anchor):
        self.cfg["overlay"]["anchor"] = anchor
        self._placed = None          # force a reposition on the next draw
        self._persist()
        self._draw()

    def _set_opacity(self, value):
        self.cfg["overlay"]["opacity"] = value
        self.root.attributes("-alpha", self._clamp_opacity(value))
        self._persist()

    # ------------------------------------------------------------- polling

    def _log(self, message):
        """Append a line to the debug log when GWB_DEBUG is set.

        Running under pythonw means no console and no traceback, so a failing
        poll is otherwise completely silent.
        """
        if not os.environ.get("GWB_DEBUG"):
            return
        try:
            path = os.path.join(os.path.dirname(cfgmod.default_config_path()),
                                "debug.log")
            with open(path, "a", encoding="utf-8") as handle:
                handle.write("%s  %s\n" % (time.strftime("%H:%M:%S"), message))
        except OSError:
            pass

    def _poll_loop(self):
        """Poll forever.

        Every iteration is guarded: an exception escaping here would end the
        thread for good, leaving the overlay stuck on "--" with no way back,
        not even through "Refresh now". Nothing is worth that, so the loop
        logs whatever went wrong and carries on.
        """
        self._log("poll thread started")
        while True:
            interval = RETRY_SECONDS
            try:
                interval = self._poll_once()
            except Exception as exc:
                self._log("poll iteration failed, %s: %s"
                          % (type(exc).__name__, exc))
            try:
                self._wake.wait(timeout=interval)
                self._wake.clear()
            except Exception:
                time.sleep(RETRY_SECONDS)

    def _poll_once(self):
        """Run one poll and update the state. Returns the wait before the next."""
        status, present = None, False
        try:
            info, proto = find_device(self.cfg)
            present = info is not None
            if present:
                status = read_battery(self.cfg, info, proto)
            self._log("device=%s protocol=%s -> %r" % (
                "%04X:%04X" % (info.vendor_id, info.product_id)
                if info else None, proto, status))
        except Exception as exc:
            self._log("read raised %s: %s" % (type(exc).__name__, exc))

        with self._lock:
            if status is not None:
                self.state["percent"] = status.percent
                self.state["charging"] = status.charging
                self.state["last_ok"] = time.time()
            elif not present:
                # No dongle at all: we genuinely do not know.
                self.state["percent"] = None
                self.state["charging"] = False
            else:
                # Device there but silent, i.e. the mouse is asleep. Its
                # battery is not moving, so the last reading still holds;
                # dropping to "--" would discard a perfectly good value.
                age = time.time() - (self.state.get("last_ok") or 0)
                stale = float(self.cfg["polling"].get("stale_after_seconds",
                                                      3600))
                if age > stale:
                    self.state["percent"] = None
                    self.state["charging"] = False

        interval = max(5, int(self.cfg["polling"]["interval_seconds"]))
        if status is None:
            interval = min(interval, RETRY_SECONDS)
        return interval

    def _tick(self):
        self._draw()
        self.root.after(1000, self._tick)

    # ---------------------------------------------------------- primitives

    def _round_rect(self, x1, y1, x2, y2, radius, **kw):
        pts = [x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
               x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
               x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1]
        return self.canvas.create_polygon(pts, smooth=True, **kw)

    def _bolt(self, cx, cy, height):
        """Vector lightning bolt: avoids tofu boxes when no emoji font exists."""
        width = height * 0.62
        norm = [(0.52, 0.0), (0.12, 0.56), (0.40, 0.56), (0.28, 1.0),
                (0.88, 0.42), (0.58, 0.42), (0.74, 0.0)]
        x0, y0 = cx - width / 2.0, cy - height / 2.0
        pts = []
        for nx, ny in norm:
            pts += [x0 + nx * width, y0 + ny * height]
        return self.canvas.create_polygon(pts, fill=self._colors()["charging"],
                                          outline="")

    # -------------------------------------------------------------- render

    def _draw(self):
        with self._lock:
            pct = self.state["percent"]
            charging = self.state["charging"]
        if self._mode() == "tray" and self._tray is not None:
            self._update_tray(pct, charging)
            return
        self.canvas.delete("all")
        style = self.cfg["overlay"].get("style", "pill")
        {"ring": self._draw_ring,
         "minimal": self._draw_minimal}.get(style, self._draw_pill)(pct, charging)
        self._apply_position()

    def _draw_pill(self, pct, charging):
        colors = self._colors()
        size = int(self.cfg["overlay"]["font_size"])
        font = self._font()
        label = "--%" if pct is None else "%d%%" % pct
        text_w = font.measure(label)
        text_h = font.metrics("linespace")

        cell_h = max(9, int(text_h * 0.60))
        cell_w = int(cell_h * 1.95)
        nub = max(2, cell_h // 5)
        gap = max(7, size // 3)
        padx, pady = max(11, size // 2), max(6, size // 3)

        width = padx * 2 + cell_w + nub + gap + text_w
        height = pady * 2 + max(text_h, cell_h)
        self.canvas.config(width=width, height=height)

        self._round_rect(0, 0, width - 1, height - 1, min(height // 2, 20),
                         fill=colors["background"], outline=colors["border"])

        bx, by = padx, (height - cell_h) // 2
        self._round_rect(bx, by, bx + cell_w, by + cell_h, 3,
                         fill=colors["cell_background"],
                         outline=colors["cell_border"])
        self.canvas.create_rectangle(bx + cell_w + 1, int(by + cell_h * 0.30),
                                     bx + cell_w + nub, int(by + cell_h * 0.70),
                                     fill=colors["cell_border"], outline="")
        if pct:
            filled = int((cell_w - 4) * pct / 100.0)
            if filled >= 2:
                self._round_rect(bx + 2, by + 2, bx + 2 + filled,
                                 by + cell_h - 2, 2,
                                 fill=cfgmod.level_color(pct, colors),
                                 outline="")
        # The cell is large enough to carry a glyph, so this style keeps the
        # bolt; only the ring signals charging through colour.
        if charging:
            self._bolt(bx + cell_w / 2.0, height / 2.0, cell_h * 1.15)

        self.canvas.create_text(bx + cell_w + nub + gap, height // 2,
                                text=label, font=font, fill=colors["text"],
                                anchor="w")

    def _draw_ring(self, pct, charging):
        colors = self._colors()
        size = int(self.cfg["overlay"]["font_size"])
        diameter = int(size * 4.0)
        thick = max(4, int(size * 0.40))
        pad = 5
        side = diameter + pad * 2
        self.canvas.config(width=side, height=side)

        self.canvas.create_oval(0, 0, side - 1, side - 1,
                                fill=colors["background"],
                                outline=colors["border"])
        box = (pad + thick // 2, pad + thick // 2,
               side - pad - thick // 2, side - pad - thick // 2)
        self.canvas.create_arc(*box, start=90, extent=-359.9, style="arc",
                               width=thick, outline=colors["track"])
        if pct:
            self.canvas.create_arc(*box, start=90, extent=-359.9 * pct / 100.0,
                                   style="arc", width=thick,
                                   outline=cfgmod.status_color(pct, charging,
                                                               colors))

        self.canvas.create_text(side // 2, side // 2,
                                text="--" if pct is None else str(pct),
                                font=self._font(0.85), fill=colors["text"])

    def _draw_minimal(self, pct, charging):
        colors = self._colors()
        size = int(self.cfg["overlay"]["font_size"])
        font = self._font()
        text = "--%" if pct is None else "%d%%" % pct
        pad = max(3, size // 6)
        text_w = font.measure(text)
        text_h = font.metrics("linespace")
        width = text_w + pad * 2 + (int(size * 0.7) if charging else 0)
        height = text_h + pad * 2
        self.canvas.config(width=width, height=height)

        # Dark outline: readable on light and dark backgrounds alike.
        for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1),
                       (-1, -1), (1, -1), (-1, 1), (1, 1)):
            self.canvas.create_text(pad + ox, pad + oy, text=text, font=font,
                                    fill=colors["outline"], anchor="nw")
        self.canvas.create_text(pad, pad, text=text, font=font,
                                fill=cfgmod.level_color(pct, colors),
                                anchor="nw")
        if charging:
            self._bolt(pad + text_w + size * 0.35, height / 2.0, text_h * 0.78)

    def run(self):
        self.root.mainloop()
