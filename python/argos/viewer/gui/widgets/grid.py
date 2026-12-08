import wx, wx.grid
from viewer.gui.font_settings import FontRole

class Grid(wx.grid.Grid):
    def __init__(self, parent, frame, rows, cols, cell_selection_allowed=True, font_size_offset=0, **kwargs):
        super().__init__(parent, **kwargs)
        self.frame = frame

        # The cell and label fonts follow the user's font settings. 'font_size_offset' makes this grid's fonts
        # relatively larger/smaller than those settings (e.g. for compact grids).
        self.cell_font = frame.TrackFont(self, FontRole.GRID_CELLS, size_offset=font_size_offset,
                                         apply=Grid._ApplyCellFont)
        self.renderer = GridCellRenderer(rows, cols, self.cell_font)

        self.SetLabelFont(frame.TrackFont(self, FontRole.GRID_LABELS, size_offset=font_size_offset,
                                          apply=Grid._ApplyLabelFont))

        if cell_selection_allowed:
            self.CreateGrid(rows, cols)
        else:
            self.CreateGrid(rows, cols, wx.grid.Grid.GridSelectNone)

        self._min_col_label_size = self.GetColLabelSize()

        self.EnableEditing(False)
        self.DisableDragColMove()
        self.DisableDragColSize()
        self.DisableDragRowMove()
        self.DisableDragRowSize()
        self.DisableDragGridSize()
        self.DisableCellEditControl()

        if not cell_selection_allowed:
            self.Bind(wx.grid.EVT_GRID_SELECT_CELL, lambda evt: evt.Veto())

        self.SetDefaultRenderer(self.renderer)

        self.row_label_provider = RowLabelAttrProvider()
        self.GetTable().SetAttrProvider(self.row_label_provider)

        # Protect against weird UI settings for users that use dark mode.
        self.SetDefaultCellTextColour(wx.BLACK)
        self.SetDefaultCellBackgroundColour(wx.WHITE)
        self.SetLabelTextColour(wx.BLACK)
        self.SetLabelBackgroundColour(wx.WHITE)

    def SetCellValue(self, row, col, value, immediate_refresh=False):
        self.renderer.SetCellValue(row, col, value)
        if immediate_refresh:
            self.Refresh()
            self.AutoSize()

    def GetCellValue(self, row, col):
        return self.renderer.GetCellValue(row, col)
    
    def SetCellAlignment(self, row, col, alignment):
        self.renderer.SetCellAlignment(row, col, alignment)

    def SetCellBackgroundColour(self, row, col, color, immediate_refresh=False):
        self.renderer.SetCellBackgroundColour(row, col, color)
        if immediate_refresh:
            self.Refresh()
            self.AutoSize()

    def GetCellBackgroundColour(self, row, col):
        return self.renderer.GetCellBackgroundColour(row, col)
    
    def GetCellBorderWidth(self, row, col):
        return self.renderer.GetCellBorderWidth(row, col)
    
    def GetCellBorderSide(self, row, col):
        return self.renderer.GetCellBorderSide(row, col)

    def SetCellBorder(self, row, col, border_width=1, border_side=wx.ALL, immediate_refresh=False):
        self.renderer.SetCellBorder(row, col, border_width, border_side)
        if immediate_refresh:
            self.Refresh()
            self.AutoSize()

    def SetCellBorderWidth(self, row, col, border_width, immediate_refresh=False):
        self.renderer.SetCellBorderWidth(row, col, border_width)
        if immediate_refresh:
            self.Refresh()
            self.AutoSize()

    def SetCellBorderSide(self, row, col, border_side, immediate_refresh=False):
        self.renderer.SetCellBorderSide(row, col, border_side)
        if immediate_refresh:
            self.Refresh()
            self.AutoSize()

    def SetCellDrawX(self, row, col, draw_x=True, immediate_refresh=False):
        self.renderer.SetCellDrawX(row, col, draw_x)
        if immediate_refresh:
            self.Refresh()
            self.AutoSize()

    def RemoveCellBorder(self, row, col, immediate_refresh=False):
        self.SetCellBorder(row, col, 0, wx.ALL, immediate_refresh)

    def SetCellFont(self, row, col, font):
        self.renderer.SetCellFont(row, col, font)

    def _ApplyCellFont(self, font):
        self.cell_font = font
        self.renderer.SetFontEverywhere(font)

        # Rows keep the height they had for the previous font, so size them for the new one.
        dc = wx.ClientDC(self)
        dc.SetFont(font)
        self.SetDefaultRowSize(dc.GetTextExtent('Ag')[1] + 4, True)
        self.Refresh()

    def _ApplyLabelFont(self, font):
        self.SetLabelFont(font)

        # Vertical column labels are sized by the owner of the grid.
        if self.GetColLabelTextOrientation() == wx.HORIZONTAL:
            dc = wx.ClientDC(self)
            dc.SetFont(font)
            self.SetColLabelSize(max(self._min_col_label_size, dc.GetTextExtent('Ag')[1] + 8))

        self.Refresh()

    def UsePadding(self, row, col, pad):
        self.renderer.UsePadding(row, col, pad)

    def UsePaddingEverywhere(self, pad, immediate_refresh=False):
        self.renderer.UsePaddingEverywhere(pad)
        if immediate_refresh:
            self.Refresh()
            self.AutoSize()

    def SetRendererGridLines(self, enabled, colour):
        self.SetGridLineColour(colour)
        self.renderer.grid_line_colour = wx.Colour(colour) if enabled else None
        self.Refresh()

    def SetCellToolTip(self, row, col, tooltip):
        self.renderer.SetCellToolTip(row, col, tooltip)

    def GetCellToolTip(self, row, col):
        return self.renderer.GetCellToolTip(row, col)
    
    def UnsetCellToolTip(self, row, col):
        self.renderer.UnsetCellToolTip(row, col)

    def ClearGrid(self):
        for row in range(self.GetNumberRows()):
            for col in range(self.GetNumberCols()):
                self.SetCellValue(row, col, '')
                self.SetCellBackgroundColour(row, col, (255, 255, 255))
                self.RemoveCellBorder(row, col)
                self.UnsetCellToolTip(row, col)
                self.SetCellDrawX(row, col, False)

        self.Refresh()
        self.AutoSize()

    def SetRowLabelBackgroundColour(self, row, color):
        # wx.grid only supports one label colour for all rows, so per-row colours
        # are drawn by a custom row header renderer. Rows without a colour keep
        # the default look.
        self.row_label_provider.colors[row] = wx.Colour(color)
        self.GetGridRowLabelWindow().Refresh()

    def ResetRowLabelBackgroundColours(self):
        if self.row_label_provider.colors:
            self.row_label_provider.colors.clear()
            self.GetGridRowLabelWindow().Refresh()

class RowLabelAttrProvider(wx.grid.GridCellAttrProvider):
    def __init__(self):
        super().__init__()
        self.colors = {}
        self._default_renderer = wx.grid.GridRowHeaderRendererDefault()

        # wx only keeps a reference to the returned renderer, so they must stay alive here.
        self._colored_renderers = {}

    def GetRowHeaderRenderer(self, row):
        if row not in self.colors:
            return self._default_renderer

        renderer = self._colored_renderers.get(row)
        if renderer is None:
            renderer = ColoredRowHeaderRenderer(self.colors)
            renderer.row = row
            self._colored_renderers[row] = renderer
        return renderer

class ColoredRowHeaderRenderer(wx.grid.GridRowHeaderRendererDefault):
    def __init__(self, colors):
        super().__init__()
        self.colors = colors
        self.row = None

    # wx draws the border first and the label on top of it, so the fill goes here.
    def DrawBorder(self, grid, dc, rect):
        dc.SetBrush(wx.Brush(self.colors[self.row]))
        dc.SetPen(wx.Pen(wx.Colour(150, 150, 150)))
        dc.DrawRectangle(rect)

class GridCellRenderer(wx.grid.GridCellRenderer):
    def __init__(self, rows, cols, font=None):
        super().__init__()
        self.cells = [[GridCell(font) for _ in range(cols)] for _ in range(rows)]
        self.grid_line_colour = None

    def SetCellValue(self, row, col, value):
        self.cells[row][col].SetText(value)

    def GetCellValue(self, row, col):
        return self.cells[row][col].GetText()

    def SetCellAlignment(self, row, col, alignment):
        self.cells[row][col].AlignLabel(alignment)

    def SetCellBackgroundColour(self, row, col, color):
        self.cells[row][col].SetBackgroundColour(color)

    def GetCellBackgroundColour(self, row, col):
        return self.cells[row][col].GetBackgroundColour()
    
    def GetCellBorderWidth(self, row, col):
        return self.cells[row][col].GetBorderWidth()
    
    def GetCellBorderSide(self, row, col):
        return self.cells[row][col].GetBorderSide()

    def SetCellBorder(self, row, col, border_width, border_side):
        self.cells[row][col].SetBorder(border_width, border_side)

    def SetCellBorderWidth(self, row, col, border_width):
        self.cells[row][col].SetBorderWidth(border_width)

    def SetCellBorderSide(self, row, col, border_side):
        self.cells[row][col].SetBorderSide(border_side)

    def SetCellDrawX(self, row, col, draw_x):
        self.cells[row][col].SetDrawX(draw_x)

    def SetCellFont(self, row, col, font):
        self.cells[row][col].SetFont(font)

    def SetFontEverywhere(self, font):
        for row in self.cells:
            for cell in row:
                cell.SetFont(font)

    def UsePadding(self, row, col, pad):
        self.cells[row][col].UsePadding(pad)

    def UsePaddingEverywhere(self, pad):
        for row in self.cells:
            for cell in row:
                cell.UsePadding(pad)

    def SetCellToolTip(self, row, col, tooltip):
        self.cells[row][col].SetToolTip(tooltip)

    def GetCellToolTip(self, row, col):
        return self.cells[row][col].GetToolTip()
    
    def UnsetCellToolTip(self, row, col):
        self.cells[row][col].UnsetToolTip()

    def Draw(self, grid, attr, dc, rect, row, col, isSelected):
        self.cells[row][col].Draw(grid, dc, rect, self.grid_line_colour)

    def GetBestSize(self, grid, attr, dc, row, col):
        return self.cells[row][col].GetBestSize(grid, attr, dc, row, col)

class GridCell:
    def __init__(self, font=None):
        self.text = ''
        self.text_alignment = wx.ALIGN_CENTER
        self.font = font if font else wx.Font(12, wx.FONTFAMILY_MODERN, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
        self.background_colour = (255, 255, 255)
        self.border_width = 0
        self.border_side = wx.ALL
        self.tooltip = None
        self.draw_x = False
        self.use_padding = True

    def SetText(self, text):
        self.text = text

    def GetText(self):
        return self.text
    
    def AlignLabel(self, alignment):
        self.text_alignment = alignment

    def SetFont(self, font):
        self.font = font
    
    def SetBackgroundColour(self, color):
        self.background_colour = color

    def GetBackgroundColour(self):
        return self.background_colour
    
    def GetBorderWidth(self):
        return self.border_width
    
    def GetBorderSide(self):
        return self.border_side
    
    def SetBorder(self, border_width, border_side):
        self.border_width = border_width
        self.border_side = border_side if border_width else wx.ALL

    def SetBorderWidth(self, border_width):
        self.border_width = border_width

    def SetBorderSide(self, border_side):
        self.border_side = border_side

    def SetDrawX(self, draw_x):
        self.draw_x = draw_x

    def UsePadding(self, pad):
        self.use_padding = pad

    def SetToolTip(self, tooltip):
        if tooltip in (None, ''):
            self.UnsetToolTip()
        else:
            self.tooltip = tooltip

    def GetToolTip(self):
        return self.tooltip
    
    def UnsetToolTip(self):
        self.tooltip = None

    def Draw(self, grid, dc, rect, grid_line_colour=None):
        dc.SetBrush(wx.Brush(self.background_colour))
        dc.SetPen(wx.Pen(wx.TRANSPARENT_PEN))
        dc.DrawRectangle(rect)

        if self.draw_x:
            # Transparent background mode keeps the gaps between hatch lines showing the cell colour.
            dc.SetBackgroundMode(wx.TRANSPARENT)
            dc.SetBrush(wx.Brush(wx.Colour(150, 150, 150), wx.CROSSDIAG_HATCH))
            dc.DrawRectangle(rect)

        if self.text:
            dc.SetFont(self.font)
            dc.SetTextForeground(wx.BLACK)
            if self.use_padding:
                dc.DrawLabel(self.text, rect, self.text_alignment)
            else:
                dc.DrawText(self.text, rect.GetLeft()+3, rect.GetTop())

        if grid_line_colour is not None:
            dc.SetPen(wx.TRANSPARENT_PEN)
            dc.SetBrush(wx.Brush(grid_line_colour))
            dc.DrawRectangle(rect.GetLeft(), rect.GetBottom(), rect.GetWidth(), 1)
            dc.DrawRectangle(rect.GetRight(), rect.GetTop(), 1, rect.GetHeight())

        if self.border_width and grid_line_colour is not None:
            # Keep each edge inside its cell so adjacent cell paints cannot break it.
            dc.SetPen(wx.TRANSPARENT_PEN)
            dc.SetBrush(wx.Brush(wx.BLACK))
            width = min(self.border_width, rect.GetWidth())
            height = min(self.border_width, rect.GetHeight())
            if self.border_side & wx.TOP:
                dc.DrawRectangle(rect.GetLeft(), rect.GetTop(), rect.GetWidth(), height)
            if self.border_side & wx.BOTTOM:
                dc.DrawRectangle(rect.GetLeft(), rect.GetBottom() - height + 1, rect.GetWidth(), height)
            if self.border_side & wx.LEFT:
                dc.DrawRectangle(rect.GetLeft(), rect.GetTop(), width, rect.GetHeight())
            if self.border_side & wx.RIGHT:
                dc.DrawRectangle(rect.GetRight() - width + 1, rect.GetTop(), width, rect.GetHeight())
        elif self.border_width:
            dc.SetPen(wx.Pen(wx.BLACK, self.border_width))
            if self.border_side & wx.TOP:
                dc.DrawLine(rect.GetLeft(), rect.GetTop(), rect.GetRight(), rect.GetTop())
            if self.border_side & wx.BOTTOM:
                dc.DrawLine(rect.GetLeft(), rect.GetBottom(), rect.GetRight(), rect.GetBottom())
            if self.border_side & wx.LEFT:
                dc.DrawLine(rect.GetLeft(), rect.GetTop(), rect.GetLeft(), rect.GetBottom())
            if self.border_side & wx.RIGHT:
                dc.DrawLine(rect.GetRight(), rect.GetTop(), rect.GetRight(), rect.GetBottom())

    def GetBestSize(self, grid, attr, dc, row, col):
        if not self.text:
            return (dc.GetTextExtent(' ')[0], 5)

        dc.SetFont(self.font)
        w,h = dc.GetTextExtent(self.text)
        if self.use_padding:
            w += 2
            h += 2
        return wx.Size(w, h)
