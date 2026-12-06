import wx, re
from collections import OrderedDict
from viewer.model.data_deserializers import StructDeserializer
from viewer.gui.copy_path_menu import BindCopyPathMenu
from viewer.gui.search_menu import ShowSearchMenu
from viewer.gui.search_marker import SearchMarker
from viewer.gui.dialogs.widget_data_selections import SummaryViewsEditDlg
from viewer.gui.widgets.scheduling_lines import CaptionManager
from viewer.gui.widgets.static_text import DefaultStaticText
from viewer.gui.font_settings import FontRole
from viewer.gui.dialogs.search import Search

class SummaryViews(wx.Panel):
    DEFAULT_SHOW_FULL_PATHS = True
    DEFAULT_SHOW_DID = False

    def __init__(self, parent, frame, show_full_paths=DEFAULT_SHOW_FULL_PATHS, show_did=DEFAULT_SHOW_DID):
        super().__init__(parent)
        self.frame = frame
        self.show_full_paths = show_full_paths
        self.show_did = show_did
        self.summary_scroller = None
        self.summary = None
        self._summary_grid_dirty = True
        self._elem_paths_by_cid = {}

    @property
    def elem_paths(self):
        return list(self._elem_paths_by_cid.values())

    @property
    def cids(self):
        return list(self._elem_paths_by_cid.keys())

    def GetWidgetCreationString(self):
        return 'Summary Views'

    def UpdateWidgetData(self):
        self.__Refresh()

    def GetCurrentViewSettings(self):
        settings = {}
        settings['elem_paths'] = self.elem_paths
        settings['show_full_paths'] = self.show_full_paths
        settings['show_did'] = self.show_did
        return settings

    def GetCurrentUserSettings(self):
        return {}

    def ApplyViewSettings(self, settings):
        show_full_paths = settings.get('show_full_paths', self.DEFAULT_SHOW_FULL_PATHS)
        show_did = settings.get('show_did', self.DEFAULT_SHOW_DID)
        paths_changed = self.elem_paths != settings['elem_paths']
        dirty = (
            paths_changed
            or self.show_full_paths != show_full_paths
            or self.show_did != show_did
            or self._summary_grid_dirty
        )
        if not dirty:
            return

        if paths_changed or self.show_full_paths != show_full_paths:
            self._summary_grid_dirty = True

        self._elem_paths_by_cid = {
            self.frame.simhier.GetCollectionID(path):path
            for path in settings['elem_paths']
        }
        self.show_full_paths = show_full_paths
        self.show_did = show_did

        self.frame.view_settings.SetDirty()
        self.__Refresh()

    def AddElement(self, elem_path):
        if elem_path in self.elem_paths:
            return

        cid = self.frame.simhier.GetCollectionID(elem_path)
        self._elem_paths_by_cid[cid] = elem_path
        self._summary_grid_dirty = True
        self.__Refresh()

    def EditWidget(self, evt, title="Edit Data Selections"):
        dlg = SummaryViewsEditDlg(
            self, self.frame, self.elem_paths, self.show_full_paths, self.show_did, title=title,
        )
        result = dlg.ShowModal()
        if result == wx.ID_OK:
            elem_paths = dlg.GetSelectedElemPaths()
            show_full_paths = dlg.show_full_paths
            show_did = dlg.show_did
        dlg.Destroy()
        if result == wx.ID_OK:
            self.ApplyViewSettings({
                'elem_paths': elem_paths,
                'show_full_paths': show_full_paths,
                'show_did': show_did,
            })
            return True
        else:
            return False

    def CreateSearchResults(self, data_constraints: dict, path_constraints: str = ''):
        if path_constraints and path_constraints not in self.elem_paths:
            return None

        results = []

        for elem_path, handler in self.summary.value_handlers.items():
            value = handler.GetLabel()
            value = Search.NormalizeDataConstraints(value)
            if value:
                take = True
                for k,v in data_constraints.items():
                    if k not in value:
                        take = False
                        break
                    if value[k] != v:
                        take = False
                        break

                if take:
                    results.append(self.__CreateSearchResult(elem_path, handler))

        return results

    def GetSearchResultSourceName(self):
        return 'Watchlist'

    def ShowSearchResult(self, result):
        """Scrolls to and marks the result's value. Returns False if it is no longer shown."""
        handler = result.value_handler
        if not self.summary or not handler or self.summary.value_handlers.get(result.elem_path) is not handler:
            return False

        if Search.NormalizeDataConstraints(handler.GetLabel()) != result.nvps:
            return False

        scroller = self.summary_scroller
        def GetRect():
            return wx.Rect(scroller.ScreenToClient(handler.GetScreenPosition()), handler.GetSize())

        rect = GetRect()
        if not wx.Rect(scroller.GetClientSize()).Contains(rect):
            x, y = scroller.CalcUnscrolledPosition(rect.x, rect.y)
            x_unit, y_unit = scroller.GetScrollPixelsPerUnit()
            scroller.Scroll(max(0, x - 20) // max(1, x_unit), max(0, y - 20) // max(1, y_unit))
            rect = GetRect()

        SearchMarker.Show(scroller, rect, [handler.GetBackgroundColour()])
        return True

    def __CreateSearchResult(self, elem_path: str, value_handler: DefaultStaticText):
        return self.SearchResult(self, elem_path, value_handler)

    def __Refresh(self):
        if len(self.elem_paths):
            self.SetBackgroundColour('white')
            self.__RegenerateSummary()
        else:
            if self.summary_scroller:
                self.summary_scroller.Destroy()
                self.summary_scroller = None
                self.summary = None
            elif self.summary:
                self.summary.Destroy()
                self.summary = None

            self._summary_grid_dirty = True

    def __RegenerateSummary(self):
        assert len(self.elem_paths)
        if self._summary_grid_dirty:
            if self.summary_scroller:
                self.summary_scroller.Destroy()
                self.summary_scroller = None
                self.summary = None

            self.summary_scroller = wx.ScrolledWindow(self, style=wx.VSCROLL | wx.HSCROLL)
            self.summary_scroller.SetScrollRate(10, 10)
            self.summary = SummaryGrid(self.summary_scroller, self.frame, self.elem_paths, self)

            scroller_sizer = wx.BoxSizer(wx.VERTICAL)
            scroller_sizer.Add(self.summary, 0)
            self.summary_scroller.SetSizer(scroller_sizer)

            if not self.GetSizer():
                self.SetSizer(wx.BoxSizer(wx.HORIZONTAL))
            hsizer = self.GetSizer()
            hsizer.Clear()
            hsizer.AddSpacer(5)
            hsizer.Add(self.summary_scroller, 1, wx.EXPAND | wx.ALL, 5)

            self.summary.Layout()
            self.summary_scroller.Layout()
            self.summary_scroller.FitInside()

            self._summary_grid_dirty = False

        self.summary.UpdateWidgetData()
        self.Layout()

    class SearchResult:
        def __init__(self, widget: None, elem_path: str, value_handler: DefaultStaticText):
            self.widget = widget
            self.elem_path = elem_path
            self.value_handler = value_handler
            self.nvps = Search.NormalizeDataConstraints(value_handler.GetLabel())

class SummaryGrid(wx.Panel):
    def __init__(self, parent, frame, elem_paths, summary_views):
        wx.Panel.__init__(self, parent)
        self.frame = frame
        self.summary_views = summary_views
        self.value_handlers = {}

        gear_btn, clear_btn, split_lr, split_tb, maximize_btn = frame.CreateWidgetStandardButtons(
            self, summary_views.EditWidget, 'Edit data selections')

        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
        btn_sizer.Add(gear_btn, 0, wx.TOP | wx.RIGHT, 5)
        btn_sizer.Add(clear_btn, 0, wx.TOP | wx.RIGHT, 5)
        btn_sizer.Add(split_lr, 0, wx.TOP | wx.RIGHT, 5)
        btn_sizer.Add(split_tb, 0, wx.TOP | wx.RIGHT, 5)
        btn_sizer.Add(maximize_btn, 0, wx.TOP, 5)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(btn_sizer, 0, wx.BOTTOM, 5)

        # Group all element leaf paths by their parents
        collectable_grps = OrderedDict()
        for p in elem_paths:
            idx = p.rfind('.')
            assert idx != -1
            assert idx + 1 < len(p)
            parent = p[:idx]
            if parent not in collectable_grps:
                collectable_grps[parent] = []
            collectable_grps[parent].append(p[idx+1:])

        # Now we have a dict that looks like this:
        #
        #   top.cpu.core0.decode
        #     foo
        #     bar
        #   top.cpu.core0.retire
        #     baz
        grid_sizer = wx.GridBagSizer(vgap=5, hgap=5)

        max_label_len = 0
        parent_paths = list(collectable_grps.keys())
        for parent, leaves in collectable_grps.items():
            if summary_views.show_full_paths:
                parent_label_text = parent
            else:
                parent_label_text = CaptionManager.GetMinimumUniqueSuffix(parent, parent_paths)
            max_label_len = max(max_label_len, len(parent_label_text))
            for leaf in leaves:
                max_label_len = max(max_label_len, len(leaf))

        row = 0
        for parent, leaves in collectable_grps.items():
            if summary_views.show_full_paths:
                parent_label_text = parent
            else:
                parent_label_text = CaptionManager.GetMinimumUniqueSuffix(parent, parent_paths)
            parent_label = DefaultStaticText(self, label=parent_label_text)
            parent_label.SetFont(frame.TrackFont(parent_label, FontRole.METADATA, weight=wx.FONTWEIGHT_BOLD))
            CaptionManager.ApplyPartialPathTooltip(
                parent_label, parent, parent_label_text, summary_views.show_full_paths)
            grid_sizer.Add(parent_label, pos=(row,0))
            row += 1

            for leaf in leaves:
                full_path = parent + '.' + leaf
                num_dashes = max_label_len - len(leaf) + 1
                if num_dashes > 0:
                    label = '-'*num_dashes + ' '
                else:
                    label = ''
                label += leaf
                leaf_label = DefaultStaticText(self, label=label)
                BindCopyPathMenu(leaf_label, full_path)
                leaf_label.SetFont(frame.TrackFont(leaf_label, FontRole.METADATA))
                CaptionManager.ApplyPartialPathTooltip(
                    leaf_label, full_path, label, summary_views.show_full_paths)
                grid_sizer.Add(leaf_label, pos=(row,0))

                leaf_cid = frame.simhier.GetCollectionID(full_path)
                if leaf_cid in frame.simhier.GetContainerIDs():
                    capacity = frame.simhier.GetCapacityByCollectionID(leaf_cid)
                    summary_handler = SummaryGrid.ContainerSummary(self, frame, capacity)
                else:
                    dtype_name = frame.dtype_inspector.GetDataTypeForCollectionID(leaf_cid)
                    if dtype_name in ('char', 'unsigned char', 'short', 'unsigned short', 'int', 'unsigned int', 'long', 'unsigned long', 'long long', 'unsigned long long'):
                        summary_handler = SummaryGrid.IntegerSummary(self, frame)
                    elif isinstance(frame.dtype_inspector.GetDeserializer(dtype_name), StructDeserializer):
                        summary_handler = SummaryGrid.StructSummary(self, frame, summary_views, full_path)
                    else:
                        summary_handler = SummaryGrid.SimpleSummary(self, frame)

                summary_handler.SetFont(frame.TrackFont(summary_handler, FontRole.METADATA))
                grid_sizer.Add(summary_handler, pos=(row,4))
                grid_sizer.AddGrowableRow(row)
                self.value_handlers[full_path] = summary_handler
                row += 1

        sizer.Add(grid_sizer)
        self.SetSizer(sizer)
        self.Layout()

    def UpdateWidgetData(self):
        if not self.value_handlers:
            return

        current_tick = self.frame.widget_renderer.tick
        elem_paths = list(self.value_handlers.keys())
        all_data = self.frame.data_retriever.UnpackRange(current_tick, current_tick, elem_paths)

        for elem_path, elem_data in all_data.items():
            handler = self.value_handlers[elem_path]
            if len(elem_data['DataVals']) == 1:
                value = elem_data['DataVals'][0]
            else:
                value = None

            handler.UpdateValue(value)

            # Only structs can match a search (not simple or integer summaries).
            if isinstance(handler, SummaryGrid.StructSummary):
                handler.SetSearchMatch(
                    self.frame.MatchesActiveSearch(elem_path, Search.NormalizeDataConstraints(handler.GetLabel())))

    class SimpleSummary(DefaultStaticText):
        def __init__(self, parent, frame):
            DefaultStaticText.__init__(self, parent, label='TODO')
            self.frame = frame

        def UpdateValue(self, value):
            self.SetLabel(str(value))

    class IntegerSummary(DefaultStaticText):
        def __init__(self, parent, frame):
            DefaultStaticText.__init__(self, parent, label='TODO')
            self.frame = frame
            self.hex = False

        def UpdateValue(self, value):
            value = str(value)
            if self.hex:
                value = hex(value)
            self.SetLabel(value)

    class StructSummary(DefaultStaticText):
        def __init__(self, parent, frame, summary_views, elem_path):
            DefaultStaticText.__init__(self, parent, label='TODO')
            self.frame = frame
            self.summary_views = summary_views
            self.elem_path = elem_path
            self.auto_color = True
            self.nvps = []
            self.Bind(wx.EVT_CONTEXT_MENU, self.__OnContextMenu)

        def UpdateValue(self, value):
            label = []
            self.nvps = []
            if value is not None:
                for field_name, field_value in value:
                    if field_name == 'DID' and not self.summary_views.show_did:
                        continue
                    field_value = str(field_value)
                    field_value = re.sub(r'\s+', ' ', field_value)
                    label.append(f'{field_name}({field_value})')
                    self.nvps.append((field_name, field_value))
                label = ' '.join(label)
                self.SetLabel(label)
                self.SetToolTip(label)
            else:
                self.SetLabel('(no data)')
                self.UnsetToolTip()

        def __OnContextMenu(self, evt):
            ShowSearchMenu(self, self.frame, self.nvps)

        def SetSearchMatch(self, matches: bool):
            self.SetBackgroundColour(wx.Colour(255, 255, 0) if matches else wx.WHITE)
            self.Refresh()

        def __HandleContextMenu(self, evt, auto_color):
            self.auto_color = auto_color

    class ContainerSummary(DefaultStaticText):
        def __init__(self, parent, frame, capacity):
            DefaultStaticText.__init__(self, parent, label='TODO')
            self.frame = frame
            self.capacity = capacity
            assert self.capacity > 0

        def UpdateValue(self, value):
            if value:
                size = len(value)
                pct = f"{100.0 * size / self.capacity:.1f}%"
                label = f'{pct} full ({size}/{self.capacity})'
                self.SetLabel(label)
            else:
                self.SetLabel('(no data)')

        # TODO XXX:
        #   Try to incorporate the search functionality/highlighting
        #   into the container summary. We show the % full figure,
        #   but we should be able to highlight this in yellow and
        #   show something like:
        #
        #       30% full (3/10) (2 search matches found)
