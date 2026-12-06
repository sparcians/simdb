import wx, wx.grid
from collections.abc import Iterable
from collections import OrderedDict
from viewer.gui.copy_path_menu import BindCopyPathMenu
from viewer.gui.search_menu import ShowSearchMenu
from viewer.gui.search_marker import SearchMarker
from viewer.gui.dialogs.widget_data_selections import WidgetDataSelectionsDlg
from viewer.gui.widgets.grid import Grid
from viewer.gui.widgets.static_text import DefaultStaticText
from viewer.gui.font_settings import FontRole

class IterableStruct(wx.Panel):
    def __init__(self, parent, frame, elem_path):
        super(IterableStruct, self).__init__(parent)
        self.SetBackgroundColour('white')
        self.frame = frame
        self.elem_path = elem_path
        self.deserializer = frame.data_retriever.GetDeserializer(elem_path)
        all_field_names = self.deserializer.GetAllFieldNames()
        self.capacity = frame.simhier.GetCapacityByElemPath(elem_path)
        num_rows = self.capacity
        num_cols = len(all_field_names)
        if 'DID' in all_field_names:
            num_cols -= 1
        assert len(all_field_names) > 0

        self.grid = Grid(self, frame, num_rows, num_cols, cell_selection_allowed=False)
        self.__SyncGridViewSettings()
        self.grid.Bind(wx.grid.EVT_GRID_CELL_RIGHT_CLICK, self.__OnGridCellRightClick)

        for i in range(self.capacity):
            self.grid.SetRowLabelValue(i, str(i))

        self.utiliz_elem = UtilizElement(self, frame, self.capacity)
        location_elem = DefaultStaticText(self, label=elem_path)
        BindCopyPathMenu(location_elem, elem_path)
        location_elem.SetFont(frame.TrackFont(location_elem, FontRole.METADATA))
        gear_btn, clear_btn, split_lr, split_tb, maximize_btn = frame.CreateWidgetStandardButtons(
            self, self.__EditWidget, 'Edit widget settings')

        row1 = wx.BoxSizer(wx.HORIZONTAL)
        row1.Add(gear_btn, 0, wx.TOP | wx.RIGHT, 5)
        row1.Add(clear_btn, 0, wx.TOP | wx.RIGHT, 5)
        row1.Add(split_lr, 0, wx.TOP | wx.RIGHT, 5)
        row1.Add(split_tb, 0, wx.TOP | wx.RIGHT, 5)
        row1.Add(maximize_btn, 0, wx.TOP | wx.RIGHT, 5)
        row1.AddSpacer(5)
        row1.Add(self.utiliz_elem, 0, wx.TOP, 7)
        row1.AddSpacer(5)
        row1.Add(location_elem, 0, wx.EXPAND | wx.TOP, 7)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(row1, 0, wx.ALL, 5)
        sizer.Add(self.grid, 0, wx.EXPAND | wx.LEFT | wx.TOP, 5)
        self.SetSizer(sizer)
        self.Layout()

    @property
    def visible_field_names(self):
        return self.deserializer.GetVisibleFieldNames()

    def GetWidgetCreationString(self):
        return 'IterableStruct$' + self.elem_path

    def UpdateWidgetData(self):
        # This method can get called when our table settings have changed, so
        # make sure we keep the grid in sync with settings changes.
        self.__SyncGridViewSettings()

        widget_renderer = self.frame.widget_renderer
        tick = widget_renderer.tick
        queue_data = self.frame.data_retriever.Unpack(self.elem_path, tick)

        hex_field_names = set(self.deserializer.GetHexFieldNames())
        auto_colorize_col_name = 'DID' if 'DID' in self.visible_field_names else self.visible_field_names[0]
        self.__ClearGrid()

        if len(queue_data['DataVals']) and isinstance(queue_data['DataVals'][0], Iterable):
            for idx, row_data in enumerate(queue_data['DataVals'][0]):
                if row_data is None:
                    continue

                write_col = 0
                for read_col, field_name in enumerate(self.visible_field_names):
                    if field_name == 'DID':
                        continue

                    value = str(row_data[read_col][1])
                    if field_name in hex_field_names:
                        horz_align = wx.ALIGN_RIGHT
                        value += ' '
                    else:
                        horz_align = wx.ALIGN_LEFT
                        value = ' ' + value
                    self.grid.SetCellValue(idx, write_col, value)
                    self.grid.SetCellAlignment(idx, write_col, horz_align | wx.ALIGN_CENTER_VERTICAL)

                    color_keyval = None
                    for key, keyval in row_data:
                        if key == auto_colorize_col_name:
                            color_keyval = keyval
                            break

                    assert color_keyval is not None
                    color = widget_renderer.GetAutoColor(color_keyval, self.elem_path)
                    self.grid.SetCellBackgroundColour(idx, write_col, color)
                    write_col += 1

            num_rows_shown = len(queue_data['DataVals'][0])
        else:
            num_rows_shown = 0

        self.__HighlightSearchMatches()

        for i in range(num_rows_shown):
            self.grid.ShowRow(i)

        for i in range(num_rows_shown, self.capacity):
            self.grid.HideRow(i)

        self.utiliz_elem.UpdateUtilizPct(self.frame.widget_renderer.utiliz_handler.GetUtilizPct(self.elem_path))
        self.grid.AutoSizeColumns()
        self.grid.Refresh()
        self.Layout()

    def GetCurrentViewSettings(self):
        # The view settings that we care about are the auto-colorize column (if any)
        # and the displayed columns. The DataRetriever class handles those settings.
        return {}
    
    def ApplyViewSettings(self, settings):
        # The view settings that we care about are the auto-colorize column (if any)
        # and the displayed columns. The DataRetriever class handles those settings.
        pass

    def GetCurrentUserSettings(self):
        return {}
    
    def CreateSearchResults(self, data_constraints: dict, path_constraints: str = ''):
        if path_constraints and self.elem_path != path_constraints:
            return None

        results = []
        for i in range(self.grid.GetNumberRows()):
            nvps = self.__GetNameValuePairs(i)
            take = True
            for k,v in data_constraints.items():
                if k not in nvps:
                    take = False
                    break
                if nvps[k] != v:
                    take = False
                    break

            if take:
                results.append(self.__CreateSearchResult(nvps, i))

        return results

    def GetSearchResultSourceName(self):
        return 'Queue Inspector'

    def ShowSearchResult(self, result):
        """Marks the result's row. Returns False if the row no longer holds that result."""
        row = result.row
        if not 0 <= row < self.grid.GetNumberRows() or not self.grid.IsRowShown(row):
            return False

        if self.__GetNameValuePairs(row) != result.nvps:
            return False

        labelled_cols = [c for c in range(self.grid.GetNumberCols()) if self.grid.GetColLabelValue(c)]
        if not labelled_cols:
            return False

        first_cell, last_cell = (row, labelled_cols[0]), (row, labelled_cols[-1])
        rect = SearchMarker.GridCellsRect(self.grid, first_cell, last_cell)
        SearchMarker.Show(self.grid.GetGridWindow(), rect, SearchMarker.GridCellsColors(self.grid, first_cell, last_cell))
        return True

    def __GetNameValuePairs(self, row: int):
        nvps = OrderedDict()
        for i in range(self.grid.GetNumberCols()):
            name = self.grid.GetColLabelValue(i)
            # Strip the padding added for display
            nvps[name] = self.grid.GetCellValue(row, i).strip(' ')

        return nvps

    def __OnGridCellRightClick(self, event):
        row, col = event.GetRow(), event.GetCol()
        if not self.grid.IsRowShown(row):
            return

        nvps = self.__GetNameValuePairs(row)
        if not any(nvps.values()):
            return

        ShowSearchMenu(self.grid, self.frame, nvps.items(), self.grid.GetColLabelValue(col))

    def __CreateSearchResult(self, nvps: OrderedDict, row: int):
        return self.SearchResult(self, nvps, row)

    def __SyncGridViewSettings(self):
        # Remove all column labels
        for i in range(self.grid.GetNumberCols()):
            self.grid.SetColLabelValue(i, '')

        # Only show the visible field names
        i = 0
        for field_name in self.visible_field_names:
            if field_name != 'DID':
                self.grid.SetColLabelValue(i, field_name)
                i += 1

        self.grid.AutoSizeColumns()
        self.Layout()

    def __ClearGrid(self):
        self.grid.ResetRowLabelBackgroundColours()
        for i in range(self.grid.GetNumberRows()):
            for j in range(self.grid.GetNumberCols()):
                self.grid.SetCellValue(i, j, '')
                self.grid.SetCellBackgroundColour(i, j, wx.WHITE)
                self.grid.RemoveCellBorder(i, j)

    def __HighlightSearchMatches(self):
        # Matching rows get a yellow row label and a black border around the row.
        num_cols = self.grid.GetNumberCols()
        for row in range(self.grid.GetNumberRows()):
            if not self.frame.MatchesActiveSearch(self.elem_path, self.__GetNameValuePairs(row)):
                continue

            self.grid.SetRowLabelBackgroundColour(row, wx.Colour(255, 255, 0))
            for col in range(num_cols):
                side = wx.TOP | wx.BOTTOM
                if col == 0:
                    side |= wx.LEFT
                if col == num_cols - 1:
                    side |= wx.RIGHT
                self.grid.SetCellBorder(row, col, 2, side)

    def __EditWidget(self, event):
        assert self.elem_path not in (None, '')
        selected = [self.elem_path]
        dlg = WidgetDataSelectionsDlg(self, self.frame, selected, queues_only=True, single_selection=True)
        result = dlg.ShowModal()

        if result == wx.ID_OK:
            selected = dlg.GetSelectedElemPaths()
            if len(selected) == 0:
                wx.MessageBox('No data selected', 'Error', wx.OK | wx.ICON_ERROR)
                selected = None
            else:
                selected = selected[0]
        else:
            selected = None
        dlg.Destroy()

        if selected:
            widget_container = self.GetParent()
            widget = IterableStruct(widget_container, self.frame, selected)
            widget_container.SetWidget(widget)

    class SearchResult:
        def __init__(self, widget: None, nvps: OrderedDict, row: int):
            self.widget = widget
            self.nvps = nvps
            self.row = row
            self.elem_path = widget.elem_path

class UtilizElement(DefaultStaticText):
    def __init__(self, parent, frame, capacity):
        super().__init__(parent)
        self.frame = frame
        self.capacity = capacity

        self.SetFont(frame.TrackFont(self, FontRole.METADATA))

    def UpdateUtilizPct(self, utiliz_pct):
        label = '{}% ({}/{})'.format(round(utiliz_pct * 100), int(utiliz_pct * self.capacity), self.capacity)
        self.SetLabel(label)
        color = self.frame.widget_renderer.utiliz_handler.ConvertUtilizPctToColor(utiliz_pct)
        self.SetBackgroundColour(color)

        tooltip = 'Utilization: {}% ({}/{} bins filled)'.format(round(utiliz_pct * 100), int(utiliz_pct * self.capacity), self.capacity)
        self.SetToolTip(tooltip)
