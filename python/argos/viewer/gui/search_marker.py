import time
import wx
import wx.grid

class SearchMarker:
    """A pink ellipse shown around a search result that fades away on its own.

    Only one marker is shown at a time (showing a new one replaces the old one).
    """

    COLOR = (255, 64, 160)
    HOLD_MS = 500
    FADE_MS = 500
    INTERVAL_MS = 30
    LINE_WIDTH = 4

    _active = None

    @classmethod
    def Show(cls, window: wx.Window, rect: wx.Rect):
        """Marks 'rect' (in the client coordinates of 'window') for a moment."""
        if cls._active:
            cls._active.__Stop()

        cls._active = cls(window, rect)

    @classmethod
    def GridCellsRect(cls, grid: wx.grid.Grid, first_cell: tuple, last_cell: tuple):
        """Returns the rect spanning the given (row, col) cells in the coordinates of the grid's window,
        scrolling the first cell into view if needed."""
        grid.MakeCellVisible(*first_cell)
        rect = grid.CellToRect(*first_cell).Union(grid.CellToRect(*last_cell))
        x, y = grid.CalcScrolledPosition(rect.x, rect.y)
        return wx.Rect(x, y, rect.width, rect.height)

    def __init__(self, window: wx.Window, rect: wx.Rect):
        self.window = window

        # Make the ellipse enclose the rect rather than being inscribed in it.
        dx = int(rect.width * 0.21) + 6
        dy = int(rect.height * 0.21) + 6
        size = wx.Size(rect.width + 2 * dx, rect.height + 2 * dy)
        pos = window.ClientToScreen(wx.Point(rect.x - dx, rect.y - dy))

        # A wx.Overlay can't be relied on to show up (it is invisible on macOS), so the
        # ellipse is a small borderless window shaped like the ring, floated above the
        # main window. Fading is done by changing the window's opacity.
        self.popup = wx.Frame(wx.GetTopLevelParent(window), pos=pos, size=size,
                              style=wx.FRAME_SHAPED | wx.FRAME_NO_TASKBAR | wx.FRAME_FLOAT_ON_PARENT |
                              wx.BORDER_NONE)
        self.popup.SetBackgroundColour(wx.Colour(*self.COLOR))
        self.popup.SetShape(wx.Region(self.__CreateRingMask(size), wx.BLACK))
        self.popup.SetTransparent(255)
        self.popup.ShowWithoutActivating()

        self.start = time.monotonic()
        self.timer = wx.Timer()
        self.timer.Bind(wx.EVT_TIMER, self.__OnTimer)
        self.timer.Start(self.INTERVAL_MS)

    def __CreateRingMask(self, size: wx.Size):
        # Black is the transparent colour, so only the ring is kept.
        bitmap = wx.Bitmap(size.width, size.height)
        dc = wx.MemoryDC(bitmap)
        dc.SetBackground(wx.BLACK_BRUSH)
        dc.Clear()
        dc.SetPen(wx.Pen(wx.Colour(*self.COLOR), self.LINE_WIDTH))
        dc.SetBrush(wx.TRANSPARENT_BRUSH)
        half = self.LINE_WIDTH // 2 + 1
        dc.DrawEllipse(half, half, size.width - 2 * half, size.height - 2 * half)
        dc.SelectObject(wx.NullBitmap)
        return bitmap

    def __OnTimer(self, event):
        if not self.window:
            self.__Stop()
            return

        elapsed = (time.monotonic() - self.start) * 1000
        if elapsed >= self.HOLD_MS + self.FADE_MS:
            self.__Stop()
            return

        faded = max(0, elapsed - self.HOLD_MS)
        self.popup.SetTransparent(int(255 * (1 - faded / self.FADE_MS)))

    def __Stop(self):
        self.timer.Stop()
        if SearchMarker._active is self:
            SearchMarker._active = None

        self.popup.Destroy()
