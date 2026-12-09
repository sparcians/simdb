import wx
import wx.grid

class SearchMarker:
    """An ellipse shown around a search result that disappears on its own.

    It is pink unless that is hard to see against the colours of the marked cells,
    in which case the most distinct colour from PALETTE is used instead.
    Only one marker is shown at a time (showing a new one replaces the old one).
    """

    PALETTE = ((255, 64, 160), (0, 200, 255), (60, 220, 60), (30, 60, 255),
               (255, 150, 0), (150, 0, 220), (0, 0, 0))
    MIN_DISTANCE = 300
    DEFAULT_SHOW_SECONDS = 1.5
    MIN_SHOW_SECONDS = 0.1
    MAX_SHOW_SECONDS = 30.0
    LINE_WIDTH = 4

    _active = None

    # How long a marker stays up. This is a user setting, shared by all markers.
    show_seconds = DEFAULT_SHOW_SECONDS

    @classmethod
    def Show(cls, window: wx.Window, rect: wx.Rect, background_colors=()):
        """Marks 'rect' (in the client coordinates of 'window') for a moment, in a colour that
        stands out from 'background_colors' (the colours of the cells being marked)."""
        if cls._active:
            cls._active.__Stop()

        cls._active = cls(window, rect, background_colors)

    @classmethod
    def ChooseColor(cls, background_colors):
        # The ring also lies partly over the plain background, so white always counts.
        backgrounds = [wx.Colour(c) for c in background_colors] + [wx.WHITE]

        def Distance(color):
            return min(cls.__ColorDistance(wx.Colour(*color), bg) for bg in backgrounds)

        for color in cls.PALETTE:
            if Distance(color) >= cls.MIN_DISTANCE:
                return color

        return max(cls.PALETTE, key=Distance)

    @staticmethod
    def __ColorDistance(c1, c2):
        # The weighted "redmean" approximation, which is closer to how colours are perceived than plain RGB.
        r_mean = (c1.Red() + c2.Red()) / 2
        dr, dg, db = c1.Red() - c2.Red(), c1.Green() - c2.Green(), c1.Blue() - c2.Blue()
        return ((2 + r_mean / 256) * dr * dr + 4 * dg * dg + (2 + (255 - r_mean) / 256) * db * db) ** 0.5

    @classmethod
    def GridCellsColors(cls, grid: wx.grid.Grid, first_cell: tuple, last_cell: tuple):
        """Returns the background colours of the cells in the given (row, col) range."""
        return [grid.GetCellBackgroundColour(row, col)
                for row in range(first_cell[0], last_cell[0] + 1)
                for col in range(first_cell[1], last_cell[1] + 1)]

    @classmethod
    def GridCellsRect(cls, grid: wx.grid.Grid, first_cell: tuple, last_cell: tuple):
        """Returns the rect spanning the given (row, col) cells in the coordinates of the grid's window,
        scrolling the first cell into view if needed."""
        grid.MakeCellVisible(*first_cell)
        rect = grid.CellToRect(*first_cell).Union(grid.CellToRect(*last_cell))
        x, y = grid.CalcScrolledPosition(rect.x, rect.y)
        return wx.Rect(x, y, rect.width, rect.height)

    def __init__(self, window: wx.Window, rect: wx.Rect, background_colors=()):
        self.window = window
        self.color = self.ChooseColor(background_colors)

        # Make the ellipse enclose the rect rather than being inscribed in it.
        dx = int(rect.width * 0.21) + 6
        dy = int(rect.height * 0.21) + 6
        size = wx.Size(rect.width + 2 * dx, rect.height + 2 * dy)
        client_pos = wx.Point(rect.x - dx, rect.y - dy)

        self.popup = None
        self.overlay = None
        if wx.Platform == '__WXMAC__':
            self.__CreatePopup(window.ClientToScreen(client_pos), size)
        else:
            # Flush any pending repaint (e.g. after scrolling) so it doesn't paint over the ring.
            window.Update()
            self.overlay = wx.Overlay()
            self.overlay_rect = wx.Rect(client_pos, size)
            self.__DrawOverlay()

        self.timer = wx.Timer()
        self.timer.Bind(wx.EVT_TIMER, self.__OnTimer)
        self.timer.StartOnce(max(1, int(self.show_seconds * 1000)))

    def __CreatePopup(self, pos: wx.Point, size: wx.Size):
        # A wx.Overlay is invisible on macOS, so there the ellipse is a small borderless window
        # shaped like the ring, floated above the main window.
        # Elsewhere a separate top-level window can't be relied on: e.g. under WSLg the window
        # manager decorates it and ignores its shape. There the ring is drawn with a wx.Overlay.
        self.popup = wx.Frame(wx.GetTopLevelParent(self.window), pos=pos, size=size,
                              style=wx.FRAME_SHAPED | wx.FRAME_NO_TASKBAR | wx.FRAME_FLOAT_ON_PARENT |
                              wx.BORDER_NONE)
        self.popup.SetBackgroundColour(wx.Colour(*self.color))
        self.popup.SetShape(wx.Region(self.__CreateRingMask(size), wx.BLACK))
        self.popup.ShowWithoutActivating()

    def __DrawOverlay(self):
        dc = wx.ClientDC(self.window)
        overlay_dc = wx.DCOverlay(self.overlay, dc, *self.overlay_rect.Get())
        overlay_dc.Clear()
        dc.SetPen(wx.Pen(wx.Colour(*self.color), self.LINE_WIDTH))
        dc.SetBrush(wx.TRANSPARENT_BRUSH)
        half = self.LINE_WIDTH // 2 + 1
        dc.DrawEllipse(self.overlay_rect.x + half, self.overlay_rect.y + half,
                       self.overlay_rect.width - 2 * half, self.overlay_rect.height - 2 * half)
        del overlay_dc, dc

    def __CreateRingMask(self, size: wx.Size):
        # Black is the transparent colour, so only the ring is kept.
        bitmap = wx.Bitmap(size.width, size.height)
        dc = wx.MemoryDC(bitmap)
        dc.SetBackground(wx.BLACK_BRUSH)
        dc.Clear()
        dc.SetPen(wx.Pen(wx.Colour(*self.color), self.LINE_WIDTH))
        dc.SetBrush(wx.TRANSPARENT_BRUSH)
        half = self.LINE_WIDTH // 2 + 1
        dc.DrawEllipse(half, half, size.width - 2 * half, size.height - 2 * half)
        dc.SelectObject(wx.NullBitmap)
        return bitmap

    def __OnTimer(self, event):
        self.__Stop()

    def __Stop(self):
        self.timer.Stop()
        if SearchMarker._active is self:
            SearchMarker._active = None

        if self.popup:
            self.popup.Destroy()
        elif self.window:
            # Restores what was under the ring.
            dc = wx.ClientDC(self.window)
            overlay_dc = wx.DCOverlay(self.overlay, dc, *self.overlay_rect.Get())
            overlay_dc.Clear()
            del overlay_dc, dc
            self.overlay.Reset()
