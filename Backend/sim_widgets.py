"""
sim_widgets.py
==============
A self-contained Pygame widget library providing:
  • SliderWidget     — continuous float/int slider with label + live value
  • ToggleWidget     — on/off toggle button
  • ButtonWidget     — single-press action button
  • LabelWidget      — static or dynamic text label
  • SectionHeader    — visual separator with title
  • ControlPanel     — scrollable, collapsible sidebar that hosts widgets
  • MiniChart        — live rolling line chart (for battery / speed history)

Usage
-----
    panel = ControlPanel(screen, x=0, y=0, width=260)
    spd   = panel.add_slider("Truck Speed (km/h)", 5, 60, default=20)
    panel.add_toggle("Show Comm Links", default=True)

    # In your main loop:
    panel.handle_event(event)
    panel.draw()

    truck_speed = spd.value          # current slider value
"""

import pygame
import math
import collections

# ─────────────────────────────────────────────────────────────────────────────
#  THEME  (dark industrial, matches simulation BG)
# ─────────────────────────────────────────────────────────────────────────────
T = {
    "bg":            (18,  21,  30),
    "panel":         (24,  28,  40),
    "panel_border":  (55,  65,  90),
    "header_bg":     (30,  36,  55),
    "header_text":   (180, 200, 240),
    "label":         (160, 175, 210),
    "value":         (100, 220, 180),
    "accent":        ( 70, 140, 255),
    "accent_dim":    ( 40,  80, 160),
    "slider_track":  ( 40,  48,  70),
    "slider_fill":   ( 55, 130, 230),
    "slider_thumb":  (200, 225, 255),
    "toggle_on":     ( 60, 200, 120),
    "toggle_off":    ( 80,  80,  90),
    "toggle_knob":   (240, 245, 255),
    "btn":           ( 45,  55,  80),
    "btn_hover":     ( 60,  80, 120),
    "btn_active":    ( 70, 140, 255),
    "btn_text":      (200, 215, 255),
    "section":       ( 80, 100, 140),
    "chart_bg":      ( 14,  17,  26),
    "chart_grid":    ( 30,  36,  52),
    "white":         (240, 245, 255),
    "danger":        (255,  80,  60),
    "warning":       (255, 190,  50),
    "good":          ( 60, 210, 130),
    "scrollbar":     ( 50,  60,  85),
    "scrollthumb":   ( 90, 110, 155),
    "collapse_btn":  ( 60,  70, 100),
}

# Chart line colors (cycle through for multi-series)
CHART_COLORS = [
    (100, 200, 255), (255, 160,  80), ( 80, 220, 130),
    (255, 100, 160), (180, 130, 255), (255, 230, 80),
]


# ─────────────────────────────────────────────────────────────────────────────
#  BASE WIDGET
# ─────────────────────────────────────────────────────────────────────────────
class _Widget:
    def __init__(self):
        self.rect   = pygame.Rect(0, 0, 0, 0)
        self.height = 0          # used by panel layout engine
        self.visible= True

    def layout(self, x, y, w):
        """Called by panel to position widget. Override to set self.rect."""
        pass

    def handle_event(self, event):
        """Return True if event was consumed."""
        return False

    def draw(self, surface):
        pass


# ─────────────────────────────────────────────────────────────────────────────
#  SECTION HEADER
# ─────────────────────────────────────────────────────────────────────────────
class SectionHeader(_Widget):
    def __init__(self, title: str):
        super().__init__()
        self.title  = title
        self.height = 26

    def layout(self, x, y, w):
        self.rect = pygame.Rect(x, y, w, self.height)

    def draw(self, surface):
        pygame.draw.rect(surface, T["header_bg"], self.rect)
        pygame.draw.line(surface, T["accent_dim"],
                         (self.rect.x, self.rect.bottom - 1),
                         (self.rect.right, self.rect.bottom - 1))
        font = _get_font(11, bold=True)
        txt  = font.render(self.title.upper(), True, T["section"])
        surface.blit(txt, (self.rect.x + 8, self.rect.y + 6))


# ─────────────────────────────────────────────────────────────────────────────
#  LABEL WIDGET
# ─────────────────────────────────────────────────────────────────────────────
class LabelWidget(_Widget):
    def __init__(self, text: str, color=None, bold=False):
        super().__init__()
        self._text  = text
        self._fn    = None       # optional callable → dynamic text
        self.color  = color or T["label"]
        self.bold   = bold
        self.height = 18

    def set_fn(self, fn):
        self._fn = fn
        return self

    @property
    def text(self):
        return self._fn() if self._fn else self._text

    def layout(self, x, y, w):
        self.rect = pygame.Rect(x, y, w, self.height)

    def draw(self, surface):
        font = _get_font(11, bold=self.bold)
        txt  = font.render(self.text, True, self.color)
        surface.blit(txt, (self.rect.x + 8, self.rect.y + 2))


# ─────────────────────────────────────────────────────────────────────────────
#  SLIDER WIDGET
# ─────────────────────────────────────────────────────────────────────────────
class SliderWidget(_Widget):
    def __init__(self, label: str, vmin: float, vmax: float,
                 default: float = None, integer: bool = False,
                 unit: str = "", callback=None):
        super().__init__()
        self.label    = label
        self.vmin     = float(vmin)
        self.vmax     = float(vmax)
        self.integer  = integer
        self.unit     = unit
        self.callback = callback
        self._value   = float(default if default is not None else vmin)
        self._dragging= False
        self.height   = 46

    # ── public ──────────────────────────────────────────────────────
    @property
    def value(self):
        return int(round(self._value)) if self.integer else self._value

    @value.setter
    def value(self, v):
        old = self._value
        self._value = max(self.vmin, min(self.vmax, float(v)))
        if self._value != old and self.callback:
            self.callback(self.value)

    # ── layout ──────────────────────────────────────────────────────
    def layout(self, x, y, w):
        self.rect    = pygame.Rect(x, y, w, self.height)
        pad          = 10
        self._track  = pygame.Rect(x + pad, y + 30, w - 2 * pad, 4)

    # ── events ──────────────────────────────────────────────────────
    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mx, my = event.pos
            thumb_x = self._thumb_x()
            if math.hypot(mx - thumb_x, my - self._track.centery) < 10:
                self._dragging = True
                return True
            if self._track.collidepoint(mx, my):
                self._set_from_mouse(mx)
                self._dragging = True
                return True
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            if self._dragging:
                self._dragging = False
                return True
        elif event.type == pygame.MOUSEMOTION and self._dragging:
            self._set_from_mouse(event.pos[0])
            return True
        elif event.type == pygame.MOUSEWHEEL:
            if self.rect.collidepoint(pygame.mouse.get_pos()):
                step = (self.vmax - self.vmin) / 100.0
                self.value = self._value + event.y * step
                return True
        return False

    def _thumb_x(self):
        t = (self._value - self.vmin) / max(self.vmax - self.vmin, 1e-9)
        return int(self._track.x + t * self._track.width)

    def _set_from_mouse(self, mx):
        t = (mx - self._track.x) / max(self._track.width, 1)
        self.value = self.vmin + t * (self.vmax - self.vmin)

    # ── draw ────────────────────────────────────────────────────────
    def draw(self, surface):
        font_s = _get_font(10)
        font_v = _get_font(11, bold=True)

        # Label
        surface.blit(font_s.render(self.label, True, T["label"]),
                     (self.rect.x + 8, self.rect.y + 6))

        # Value (right-aligned)
        val_str = (f"{self.value}" if self.integer
                   else f"{self._value:.2f}") + (f" {self.unit}" if self.unit else "")
        vtxt = font_v.render(val_str, True, T["value"])
        surface.blit(vtxt, (self.rect.right - vtxt.get_width() - 8, self.rect.y + 4))

        # Track
        pygame.draw.rect(surface, T["slider_track"], self._track, border_radius=2)
        filled = pygame.Rect(self._track.x, self._track.y,
                             self._thumb_x() - self._track.x, self._track.height)
        if filled.width > 0:
            pygame.draw.rect(surface, T["slider_fill"], filled, border_radius=2)

        # Thumb
        tx = self._thumb_x()
        ty = self._track.centery
        if self._dragging:
            pygame.draw.circle(surface, T["accent"], (tx, ty), 8)
        pygame.draw.circle(surface, T["slider_thumb"], (tx, ty), 6)

        # Min / max labels
        surface.blit(font_s.render(str(int(self.vmin) if self.integer else f"{self.vmin:.1f}"),
                                   True, T["label"]),
                     (self._track.x, self._track.bottom + 2))
        mx_str = str(int(self.vmax) if self.integer else f"{self.vmax:.1f}")
        mtxt   = font_s.render(mx_str, True, T["label"])
        surface.blit(mtxt, (self._track.right - mtxt.get_width(), self._track.bottom + 2))


# ─────────────────────────────────────────────────────────────────────────────
#  TOGGLE WIDGET
# ─────────────────────────────────────────────────────────────────────────────
class ToggleWidget(_Widget):
    def __init__(self, label: str, default: bool = True, callback=None):
        super().__init__()
        self.label    = label
        self._on      = default
        self.callback = callback
        self.height   = 32
        self._anim    = 1.0 if default else 0.0   # 0..1 for knob animation

    @property
    def value(self):
        return self._on

    @value.setter
    def value(self, v):
        self._on = bool(v)

    def layout(self, x, y, w):
        self.rect      = pygame.Rect(x, y, w, self.height)
        tw, th         = 36, 18
        self._tog_rect = pygame.Rect(x + w - tw - 8,
                                     y + (self.height - th) // 2, tw, th)

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self.rect.collidepoint(event.pos):
                self._on      = not self._on
                if self.callback:
                    self.callback(self._on)
                return True
        return False

    def draw(self, surface):
        font = _get_font(11)
        surface.blit(font.render(self.label, True, T["label"]),
                     (self.rect.x + 8, self.rect.y + 8))

        # Animate knob
        target  = 1.0 if self._on else 0.0
        self._anim += (target - self._anim) * 0.25
        col     = _lerp_color(T["toggle_off"], T["toggle_on"], self._anim)
        r       = self._tog_rect
        pygame.draw.rect(surface, col, r, border_radius=r.height // 2)
        knob_x  = int(r.x + r.height // 2 + self._anim * (r.width - r.height))
        knob_y  = r.centery
        pygame.draw.circle(surface, T["toggle_knob"], (knob_x, knob_y), r.height // 2 - 2)


# ─────────────────────────────────────────────────────────────────────────────
#  BUTTON WIDGET
# ─────────────────────────────────────────────────────────────────────────────
class ButtonWidget(_Widget):
    def __init__(self, label: str, callback=None, danger: bool = False):
        super().__init__()
        self.label    = label
        self.callback = callback
        self.danger   = danger
        self.height   = 30
        self._hover   = False
        self._flash   = 0.0

    def layout(self, x, y, w):
        self.rect = pygame.Rect(x + 8, y + 2, w - 16, self.height - 4)

    def handle_event(self, event):
        if event.type == pygame.MOUSEMOTION:
            self._hover = self.rect.collidepoint(event.pos)
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self.rect.collidepoint(event.pos):
                self._flash = 1.0
                if self.callback:
                    self.callback()
                return True
        return False

    def draw(self, surface):
        self._flash = max(0.0, self._flash - 0.08)
        if self.danger:
            base  = (120, 30, 30)
            hover = (180, 50, 50)
            flash = T["danger"]
        else:
            base  = T["btn"]
            hover = T["btn_hover"]
            flash = T["btn_active"]

        col = _lerp_color(hover if self._hover else base, flash, self._flash)
        pygame.draw.rect(surface, col, self.rect, border_radius=4)
        pygame.draw.rect(surface, T["panel_border"], self.rect, 1, border_radius=4)

        font = _get_font(11, bold=True)
        txt  = font.render(self.label, True, T["btn_text"])
        surface.blit(txt, (self.rect.centerx - txt.get_width() // 2,
                           self.rect.centery - txt.get_height() // 2))


# ─────────────────────────────────────────────────────────────────────────────
#  MINI CHART  (rolling line chart)
# ─────────────────────────────────────────────────────────────────────────────
class MiniChart(_Widget):
    def __init__(self, title: str, maxlen: int = 200,
                 ymin: float = 0, ymax: float = 100,
                 chart_height: int = 80, unit: str = "%"):
        super().__init__()
        self.title       = title
        self.unit        = unit
        self.ymin        = ymin
        self.ymax        = ymax
        self.chart_height= chart_height
        self.height      = chart_height + 26
        self._series     = {}   # name -> deque
        self._maxlen     = maxlen
        self._colors     = {}

    def add_series(self, name: str, color=None):
        self._series[name] = collections.deque(maxlen=self._maxlen)
        idx = len(self._colors)
        self._colors[name] = color or CHART_COLORS[idx % len(CHART_COLORS)]
        return self

    def push(self, name: str, value: float):
        if name not in self._series:
            self.add_series(name)
        self._series[name].append(float(value))

    def layout(self, x, y, w):
        self.rect        = pygame.Rect(x, y, w, self.height)
        self._chart_rect = pygame.Rect(x + 6, y + 20, w - 12, self.chart_height)

    def draw(self, surface):
        font_s = _get_font(10)
        font_b = _get_font(10, bold=True)

        # Title
        surface.blit(font_b.render(self.title, True, T["header_text"]),
                     (self.rect.x + 6, self.rect.y + 4))

        # Chart background + grid
        pygame.draw.rect(surface, T["chart_bg"], self._chart_rect)
        pygame.draw.rect(surface, T["panel_border"], self._chart_rect, 1)
        for pct in (0, 25, 50, 75, 100):
            gy = self._chart_rect.bottom - (pct / 100) * self._chart_rect.height
            pygame.draw.line(surface, T["chart_grid"],
                             (self._chart_rect.left, int(gy)),
                             (self._chart_rect.right, int(gy)), 1)
            lbl = font_s.render(f"{self.ymin + (self.ymax - self.ymin) * pct / 100:.0f}",
                                True, T["chart_grid"])
            surface.blit(lbl, (self._chart_rect.right + 2, int(gy) - 5))

        # Series lines
        yrange = max(self.ymax - self.ymin, 1e-6)
        for name, data in self._series.items():
            if len(data) < 2:
                continue
            pts = []
            for i, v in enumerate(data):
                px = self._chart_rect.x + int(i / max(len(data) - 1, 1) * self._chart_rect.width)
                py = self._chart_rect.bottom - int((v - self.ymin) / yrange * self._chart_rect.height)
                py = max(self._chart_rect.top, min(self._chart_rect.bottom, py))
                pts.append((px, py))
            if len(pts) >= 2:
                pygame.draw.lines(surface, self._colors[name], False, pts, 1)
            # Last-value label
            if pts:
                lx, ly = pts[-1]
                last_v = list(data)[-1]
                lbl = font_s.render(f"{name}:{last_v:.0f}{self.unit}",
                                    True, self._colors[name])
                surface.blit(lbl, (min(lx + 2, self._chart_rect.right - lbl.get_width() - 2),
                                   max(ly - 12, self._chart_rect.top)))


# ─────────────────────────────────────────────────────────────────────────────
#  CONTROL PANEL  (scrollable, collapsible sidebar)
# ─────────────────────────────────────────────────────────────────────────────
class ControlPanel:
    """
    A scrollable sidebar panel. Attach to edge of screen.

    panel = ControlPanel(screen, x=0, y=0, width=260, title="SIM CONTROLS")
    slider = panel.add_slider(...)
    toggle = panel.add_toggle(...)
    chart  = panel.add_chart(...)

    In loop:
        panel.handle_event(event)
        panel.draw()
    """

    def __init__(self, screen: pygame.Surface,
                 x: int, y: int, width: int, height: int = None,
                 title: str = "CONTROLS", side: str = "left"):
        self.screen   = screen
        self._x       = x
        self._y       = y
        self._w       = width
        self._h       = height or screen.get_height()
        self.title    = title
        self.side     = side          # "left" or "right"
        self._widgets = []
        self._scroll  = 0
        self._total_h = 0
        self._collapsed = False
        self._col_anim  = 0.0        # 0=open, 1=closed animation
        self._dragging_scroll = False
        self._scroll_start    = 0
        self._scroll_start_y  = 0
        self._hover_collapse  = False

        # Collapse button rect (always visible)
        self._btn_w = 18
        if side == "left":
            self._col_btn = pygame.Rect(x + width, y + 40, self._btn_w, 36)
        else:
            self._col_btn = pygame.Rect(x - self._btn_w, y + 40, self._btn_w, 36)

    # ── widget factory helpers ───────────────────────────────────────
    def add_section(self, title: str) -> SectionHeader:
        w = SectionHeader(title)
        self._widgets.append(w)
        self._relayout()
        return w

    def add_slider(self, label, vmin, vmax, default=None,
                   integer=False, unit="", callback=None) -> SliderWidget:
        w = SliderWidget(label, vmin, vmax, default, integer, unit, callback)
        self._widgets.append(w)
        self._relayout()
        return w

    def add_toggle(self, label, default=True, callback=None) -> ToggleWidget:
        w = ToggleWidget(label, default, callback)
        self._widgets.append(w)
        self._relayout()
        return w

    def add_button(self, label, callback=None, danger=False) -> ButtonWidget:
        w = ButtonWidget(label, callback, danger)
        self._widgets.append(w)
        self._relayout()
        return w

    def add_label(self, text="", color=None, bold=False) -> LabelWidget:
        w = LabelWidget(text, color, bold)
        self._widgets.append(w)
        self._relayout()
        return w

    def add_chart(self, title, maxlen=200, ymin=0, ymax=100,
                  chart_height=70, unit="%") -> MiniChart:
        w = MiniChart(title, maxlen, ymin, ymax, chart_height, unit)
        self._widgets.append(w)
        self._relayout()
        return w

    def add_spacer(self, h: int = 6):
        class _Spacer(_Widget):
            pass
        s = _Spacer(); s.height = h
        s.layout = lambda x, y, w: setattr(s, "rect", pygame.Rect(x, y, w, h))
        s.draw   = lambda surf: None
        self._widgets.append(s)
        self._relayout()

    # ── layout engine ────────────────────────────────────────────────
    def _relayout(self):
        HEADER_H = 36
        y_off    = HEADER_H + 4
        for wgt in self._widgets:
            wgt.layout(self._x + 2, y_off, self._w - 4)
            y_off += wgt.height + 2
        self._total_h = y_off + 8

    # ── clamp scroll ────────────────────────────────────────────────
    def _clamp_scroll(self):
        max_scroll = max(0, self._total_h - self._h + 36)
        self._scroll = max(0, min(self._scroll, max_scroll))

    # ── panel rect for clip ──────────────────────────────────────────
    @property
    def _panel_rect(self):
        w = int(self._w * (1 - self._col_anim))
        return pygame.Rect(self._x, self._y, max(w, 0), self._h)

    # ── events ───────────────────────────────────────────────────────
    def handle_event(self, event) -> bool:
        """Returns True if event was consumed (prevents map interaction)."""
        pr = self._panel_rect

        # Animate collapse
        target = 1.0 if self._collapsed else 0.0
        self._col_anim += (target - self._col_anim) * 0.2

        # Collapse button
        self._hover_collapse = self._col_btn.collidepoint(
            pygame.mouse.get_pos())
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self._col_btn.collidepoint(event.pos):
                self._collapsed = not self._collapsed
                return True

        if self._collapsed:
            return False

        # Scrollbar drag
        sb_rect = self._scrollbar_rect()
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if sb_rect and sb_rect.collidepoint(event.pos):
                self._dragging_scroll = True
                self._scroll_start    = self._scroll
                self._scroll_start_y  = event.pos[1]
                return True
        if event.type == pygame.MOUSEBUTTONUP:
            self._dragging_scroll = False
        if event.type == pygame.MOUSEMOTION and self._dragging_scroll:
            dy        = event.pos[1] - self._scroll_start_y
            max_s     = max(0, self._total_h - self._h + 36)
            ratio     = dy / max(self._h - 60, 1)
            self._scroll = self._scroll_start + ratio * max_s
            self._clamp_scroll()
            return True

        # Mouse wheel
        if event.type == pygame.MOUSEWHEEL:
            if pr.collidepoint(pygame.mouse.get_pos()):
                self._scroll -= event.y * 20
                self._clamp_scroll()
                return True

        # Forward to widgets (with scroll offset applied)
        if pr.collidepoint(getattr(event, "pos", (-1, -1))):
            for wgt in self._widgets:
                wr = wgt.rect.copy()
                wr.y -= self._scroll
                evt_shifted = _shift_event(event, 0, self._scroll)
                if wgt.handle_event(evt_shifted):
                    return True
            return True   # still consume: inside panel

        return False

    # ── draw ─────────────────────────────────────────────────────────
    def draw(self):
        pr = self._panel_rect
        if pr.width <= 0:
            self._draw_collapse_btn()
            return

        # Panel background
        pygame.draw.rect(self.screen, T["panel"], pr)
        pygame.draw.rect(self.screen, T["panel_border"], pr, 1)

        # Clip to panel
        old_clip = self.screen.get_clip()
        self.screen.set_clip(pr)

        # Header
        hdr = pygame.Rect(self._x, self._y, pr.width, 36)
        pygame.draw.rect(self.screen, T["header_bg"], hdr)
        font = _get_font(12, bold=True)
        txt  = font.render(self.title, True, T["header_text"])
        self.screen.blit(txt, (self._x + 8, self._y + 10))

        # Widgets (scrolled)
        clip_inner = pygame.Rect(self._x, self._y + 36,
                                 pr.width, self._h - 36)
        self.screen.set_clip(clip_inner)
        for wgt in self._widgets:
            wr = wgt.rect.copy()
            wr.y -= int(self._scroll)
            if wr.bottom < self._y + 36 or wr.top > self._y + self._h:
                continue
            # Draw with offset: temporarily shift widget rect
            orig_y     = wgt.rect.y
            wgt.rect.y = wr.y
            if hasattr(wgt, "_track"):
                wgt._track.y -= int(self._scroll)
            if hasattr(wgt, "_tog_rect"):
                wgt._tog_rect.y -= int(self._scroll)
            if hasattr(wgt, "_chart_rect"):
                wgt._chart_rect.y -= int(self._scroll)
            wgt.draw(self.screen)
            wgt.rect.y = orig_y
            if hasattr(wgt, "_track"):
                wgt._track.y += int(self._scroll)
            if hasattr(wgt, "_tog_rect"):
                wgt._tog_rect.y += int(self._scroll)
            if hasattr(wgt, "_chart_rect"):
                wgt._chart_rect.y += int(self._scroll)

        # Scrollbar
        self.screen.set_clip(pr)
        self._draw_scrollbar()

        # Restore clip
        self.screen.set_clip(old_clip)
        self._draw_collapse_btn()

    def _draw_scrollbar(self):
        sb = self._scrollbar_rect()
        if sb is None:
            return
        track = pygame.Rect(self._x + self._w - 6, self._y + 38,
                            5, self._h - 40)
        pygame.draw.rect(self.screen, T["scrollbar"], track, border_radius=3)
        pygame.draw.rect(self.screen, T["scrollthumb"], sb, border_radius=3)

    def _scrollbar_rect(self):
        max_scroll = max(0, self._total_h - self._h + 36)
        if max_scroll == 0:
            return None
        track_h = self._h - 40
        thumb_h = max(20, int(track_h * (self._h / max(self._total_h, 1))))
        thumb_y = self._y + 38 + int(
            (self._scroll / max_scroll) * (track_h - thumb_h))
        return pygame.Rect(self._x + self._w - 6, thumb_y, 5, thumb_h)

    def _draw_collapse_btn(self):
        col  = T["btn_hover"] if self._hover_collapse else T["collapse_btn"]
        pygame.draw.rect(self.screen, col, self._col_btn, border_radius=4)
        pygame.draw.rect(self.screen, T["panel_border"], self._col_btn, 1, border_radius=4)
        font = _get_font(11, bold=True)
        arrow = "◀" if (self.side == "left") == (not self._collapsed) else "▶"
        txt  = font.render(arrow, True, T["white"])
        self.screen.blit(txt, (self._col_btn.centerx - txt.get_width() // 2,
                               self._col_btn.centery - txt.get_height() // 2))


# ─────────────────────────────────────────────────────────────────────────────
#  FONT CACHE  (avoid recreating fonts every frame)
# ─────────────────────────────────────────────────────────────────────────────
_font_cache = {}

def _get_font(size: int, bold: bool = False) -> pygame.font.Font:
    key = (size, bold)
    if key not in _font_cache:
        _font_cache[key] = pygame.font.SysFont("Consolas", size, bold=bold)
    return _font_cache[key]


# ─────────────────────────────────────────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────────────────────────────────────────
def _lerp_color(a, b, t):
    t = max(0.0, min(1.0, t))
    return (int(a[0] + (b[0] - a[0]) * t),
            int(a[1] + (b[1] - a[1]) * t),
            int(a[2] + (b[2] - a[2]) * t))

def _shift_event(event, dx, dy):
    """Return a copy of a mouse event with position offset by (dx, dy)."""
    if not hasattr(event, "pos"):
        return event
    new_evt       = pygame.event.Event(event.type, dict(event.__dict__))
    new_evt.__dict__["pos"] = (event.pos[0] + dx, event.pos[1] + dy)
    return new_evt