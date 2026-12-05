import wx, wx.adv, wx.aui
from viewer.gui.widgets.splitter_window import DirtySplitterWindow
from viewer.gui.view_settings import DirtyReasons
from viewer.gui.widgets.queue_utiliz import QueueUtilizWidget
from viewer.gui.widgets.scheduling_lines import SchedulingLinesWidget
from viewer.gui.widgets.summary_views import SummaryViews
from viewer.gui.widgets.iterable_struct import IterableStruct
from viewer.gui.dialogs.widget_data_selections import WidgetDataSelectionsDlg
from viewer.gui.dialogs.widget_data_selections import SchedulingLinesEditDlg

class CanvasGrid(wx.Panel):
    def __init__(self, parent, rows=1, cols=1):
        super(CanvasGrid, self).__init__(parent)

        if rows == 1 and cols == 1:
            self.container = WidgetContainer(self)
        else:
            self.container = DirtySplitterWindow(self.frame, self, style=wx.SP_LIVE_UPDATE)
            self.__BuildGrid(self.container, rows, cols)
            if not self.container.GetSizer():
                sizer = wx.BoxSizer(wx.VERTICAL)
                sizer.Add(self.container.GetWindow1(), 1, wx.EXPAND)
                sizer.Add(self.container.GetWindow2(), 1, wx.EXPAND)
                self.container.SetSizer(sizer)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.container, 1, wx.EXPAND)
        self.SetSizer(sizer)

    @property
    def frame(self):
        frame = self.GetParent()
        while frame and not isinstance(frame, wx.Frame):
            frame = frame.GetParent()

        return frame

    def DestroyAllWidgets(self):
        self.__DestroyAllWidgets(self.container)

    def UpdateWidgets(self):
        self.__UpdateWidgets(self.container)

    def GetWidgetContainers(self):
        widget_containers = []
        self.__GetWidgetContainers(widget_containers)
        return widget_containers
    
    def ResetLayout(self):
        sizer = self.GetSizer()
        sizer.Detach(self.container)
        self.container.Destroy()
 
        self.container = WidgetContainer(self)
        sizer.Add(self.container, 1, wx.EXPAND)
        self.Layout()

    def GetCurrentViewSettings(self):
        settings = {}
        self.__RecursivelyGetViewSettings(settings, self.container)
        return settings
    
    def ApplyViewSettings(self, settings):
        self.__RecursivelyApplyViewSettings(settings, self)

    def AddQuickLinks(self, links, splitters_only=False):
        links.append(("Split left/right", self.__OnSplitVertically))
        links.append(("Split top/bottom", self.__OnSplitHorizontally))
        if not splitters_only:
            links.append(("Maximize", self.__Explode))

    def __RecursivelyApplyViewSettings(self, settings, window):
        if settings['window_type'] == 'widget_container':
            widget_creation_str = settings['widget_creation_str']
            if widget_creation_str and widget_creation_str != 'NO_WIDGET':
                widget = self.frame.widget_creator.CreateWidget(widget_creation_str, window.container)
                if 'widget_settings' in settings:
                    widget.ApplyViewSettings(settings['widget_settings'])

                window.container.SetWidget(widget)
            else:
                window.container.SetWidget(None)
        elif settings['window_type'] == 'splitter':
            if settings['split_mode'] == 'horizontal':
                window.__OnSplitHorizontally(None)
            else:
                window.__OnSplitVertically(None)

            splitter = window.container.container
            window1, window2 = splitter.GetWindow1(), splitter.GetWindow2()
            if 'window1' in settings:
                assert window1
                self.__RecursivelyApplyViewSettings(settings['window1'], window1)
            if 'window2' in settings:
                assert window2
                self.__RecursivelyApplyViewSettings(settings['window2'], window2)

            splitter.SetSashPosition(settings['sash_position'])

    def __RecursivelyGetViewSettings(self, settings, window):
        if isinstance(window, WidgetContainer):
            widget = window.GetWidget()
            settings['window_type'] = 'widget_container'
            settings['widget_creation_str'] = widget.GetWidgetCreationString() if widget else 'NO_WIDGET'
            if widget:
                settings['widget_settings'] = widget.GetCurrentViewSettings()
        elif isinstance(window, CanvasGrid):
            self.__RecursivelyGetViewSettings(settings, window.container)
        elif isinstance(window, wx.SplitterWindow):
            settings['window_type'] = 'splitter'
            settings['sash_position'] = window.GetSashPosition()
            settings['split_mode'] = 'vertical' if window.GetSplitMode() == wx.SPLIT_VERTICAL else 'horizontal'
            if window.Window1:
                settings['window1'] = {}
                self.__RecursivelyGetViewSettings(settings['window1'], window.Window1)

            if window.Window2:
                settings['window2'] = {}
                self.__RecursivelyGetViewSettings(settings['window2'], window.Window2)

    def __GetWidgetContainers(self, widget_containers):
        if isinstance(self.container, WidgetContainer):
            widget_containers.append(self.container)
        elif isinstance(self.container, DirtySplitterWindow):
            win1 = self.container.Window1
            win2 = self.container.Window2
            if isinstance(win1, CanvasGrid):
                win1.__GetWidgetContainers(widget_containers)
            if isinstance(win2, CanvasGrid):
                win2.__GetWidgetContainers(widget_containers)
        else:
            for child in self.container.GetChildren():
                if isinstance(child, CanvasGrid):
                    child.__GetWidgetContainers(widget_containers)
                elif isinstance(child, DirtySplitterWindow):
                    win1 = child.Window1
                    win2 = child.Window2
                    if isinstance(win1, CanvasGrid):
                        win1.__GetWidgetContainers(widget_containers)
                    if isinstance(win2, CanvasGrid):
                        win2.__GetWidgetContainers(widget_containers)

    def __BuildGrid(self, splitter, rows, cols):
        assert rows > 0 and cols > 0

        if rows > 1 and cols > 1:
            top_splitter = DirtySplitterWindow(self.frame, splitter, style=wx.SP_LIVE_UPDATE)
            bottom_splitter = DirtySplitterWindow(self.frame, splitter, style=wx.SP_LIVE_UPDATE)

            top_grid = CanvasGrid(top_splitter, rows=rows // 2, cols=cols)
            top_sizer = wx.BoxSizer(wx.VERTICAL)
            top_sizer.Add(top_grid, 1, wx.EXPAND)
            top_splitter.SetSizer(top_sizer)

            bottom_grid = CanvasGrid(bottom_splitter, rows=rows - rows // 2, cols=cols)
            bottom_sizer = wx.BoxSizer(wx.VERTICAL)
            bottom_sizer.Add(bottom_grid, 1, wx.EXPAND)
            bottom_splitter.SetSizer(bottom_sizer)

            splitter.SplitHorizontally(top_splitter, bottom_splitter)

            sizer = wx.BoxSizer(wx.VERTICAL)
            sizer.Add(top_splitter, 1, wx.EXPAND)
            sizer.Add(bottom_splitter, 1, wx.EXPAND)
            splitter.SetSizer(sizer)
        elif rows == 1:
            splitter.SplitVertically(CanvasGrid(splitter, rows, cols // 2), CanvasGrid(splitter, rows, cols - cols // 2))
        elif cols == 1:
            splitter.SplitHorizontally(CanvasGrid(splitter, rows // 2, cols), CanvasGrid(splitter, rows - rows // 2, cols))

    def __GetWidgetState(self):
        if not isinstance(self.container, WidgetContainer):
            return None, None

        widget = self.container.GetWidget()
        if widget is None:
            return None, None

        return widget.GetWidgetCreationString(), widget.GetCurrentViewSettings()

    @staticmethod
    def __PlaceWidgetInContainer(frame, widget_container, widget_creation_str, widget_settings):
        if not widget_creation_str:
            return

        widget = frame.widget_creator.CreateWidget(widget_creation_str, widget_container)
        if widget_settings is not None:
            widget.ApplyViewSettings(widget_settings)

        widget_container.SetWidget(widget)

    def __OnSplitVertically(self, event=None):
        widget_creation_str, widget_settings = self.__GetWidgetState()

        if self.container:
            self.container.DestroyAllWidgets()
            self.container.Destroy()
            self.container = None

        self.GetSizer().Clear()
        self.container = CanvasGrid(self, rows=1, cols=2)
        self.GetSizer().Add(self.container, 1, wx.EXPAND)
        self.Layout()

        win1 = self.container.container.GetWindow1()
        self.__PlaceWidgetInContainer(self.frame, win1.container, widget_creation_str, widget_settings)

        splitter = self.container.container
        splitter.SetSashPosition(splitter.GetSize().GetWidth() // 2)
        self.frame.view_settings.SetDirty(reason=DirtyReasons.WidgetSplit)

    def __OnSplitHorizontally(self, event=None):
        widget_creation_str, widget_settings = self.__GetWidgetState()

        if self.container:
            self.container.DestroyAllWidgets()
            self.container.Destroy()
            self.container = None

        self.GetSizer().Clear()
        self.container = CanvasGrid(self, rows=2, cols=1)
        self.GetSizer().Add(self.container, 1, wx.EXPAND)
        self.Layout()

        win1 = self.container.container.GetWindow1()
        self.__PlaceWidgetInContainer(self.frame, win1.container, widget_creation_str, widget_settings)

        splitter = self.container.container
        splitter.SetSashPosition(splitter.GetSize().GetHeight() // 2)
        self.frame.view_settings.SetDirty(reason=DirtyReasons.WidgetSplit)

    def __FindFirstWidgetContainer(self, container):
        if isinstance(container, WidgetContainer):
            return container
        else:
            for child in container.GetChildren():
                return self.__FindFirstWidgetContainer(child)
            
        return None

    def __Explode(self, event):
        widget_creation_str, widget_settings = self.__GetWidgetState()

        frame = self.frame
        inspector = frame.inspector
        inspector.ResetCurrentTab()

        if widget_creation_str:
            containers = inspector.GetCurrentTabWidgetContainers()
            CanvasGrid.__PlaceWidgetInContainer(
                frame, containers[0], widget_creation_str, widget_settings,
            )

        frame.view_settings.SetDirty(reason=DirtyReasons.CanvasExploded)

    def __DestroyAllWidgets(self, container):
        if isinstance(container, WidgetContainer):
            container.DestroyAllWidgets()
            container.frame.view_settings.SetDirty(reason=DirtyReasons.WidgetRemoved)
        else:
            for child in container.GetChildren():
                self.__DestroyAllWidgets(child)

    def __UpdateWidgets(self, container):
        if isinstance(container, WidgetContainer):
            container.UpdateWidgets()
        else:
            for child in container.GetChildren():
                self.__UpdateWidgets(child)

class WidgetContainer(wx.Panel):
    def __init__(self, parent):
        super(WidgetContainer, self).__init__(parent)
        self._widget = None
        self._quick_links = WidgetQuickLinks(self)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self._quick_links, 1, wx.EXPAND | wx.LEFT | wx.TOP, 5)
        self.SetSizer(sizer)

    @property
    def frame(self):
        frame = self.GetParent()
        while frame and not isinstance(frame, wx.Frame):
            frame = frame.GetParent()

        return frame

    def SetWidget(self, widget):
        sizer = self.GetSizer()
        if widget:
            dirty_reason = DirtyReasons.WidgetDropped
        elif self._widget:
            dirty_reason = DirtyReasons.WidgetRemoved
        else:
            dirty_reason = None

        if self._widget:
            sizer.Detach(self._widget)
            self._widget.Destroy()
            self._widget = None

        if widget:
            self.__HideQuickLinks()
            self._widget = widget
            sizer.Add(widget, 1, wx.EXPAND)
        else:
            self.__ShowQuickLinks()

        self.Layout()
        if dirty_reason is not None:
            self.frame.view_settings.SetDirty(reason=dirty_reason)
        wx.CallAfter(self.__RefreshWidget)

    def SetWidgetFocus(self):
        if self._widget:
            self._widget.SetFocus()

    def DestroyAllWidgets(self):
        self.SetWidget(None)

    def UpdateWidgets(self):
        if self._widget:
            self._widget.UpdateWidgetData()

    def GetWidget(self):
        return self._widget

    def LaunchQueueViewer(self):
        selected = [self._widget.elem_path] if self._widget else []
        dlg = WidgetDataSelectionsDlg(self, self.frame, selected, queues_only=True, single_selection=True, title="Select queue")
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

        if not selected:
            return

        widget = IterableStruct(self, self.frame, selected)
        self.SetWidget(widget)

    def LaunchQueueUtilizViewer(self):
        widget = QueueUtilizWidget(self, self.frame)
        self.SetWidget(widget)

    def LaunchSchedulingLinesViewer(self):
        if self.frame.playback_bar.clock_combobox.GetValue() == '<any clk edge>':
            wx.MessageBox('Select a clock domain before using Scheduling Lines', 'Error', wx.OK | wx.ICON_ERROR)
            return

        if isinstance(self._widget, SchedulingLinesWidget):
            elem_paths = self._widget.caption_mgr.GetAllMatchingElemPaths()
            num_samples_before = self._widget.num_samples_before
            num_samples_after = self._widget.num_samples_after
            show_details = self._widget.show_detailed_queue_packets
            hide_empty_rows = self._widget.hide_empty_rows
            enable_tooltips = self._widget.enable_tooltips
            show_did = self._widget.show_did
            minimize_grid_cells = self._widget.minimize_grid_cells
            use_rel_cyc_labels = self._widget.use_rel_cyc_labels
            show_grid_lines = self._widget.show_grid_lines
            grid_line_color = self._widget.grid_line_color
            initial_captions = self._widget.caption_mgr.GetCustomCaptions()
            show_all_overrides = self._widget.show_all_overrides
            reverse_bins_paths = self._widget.reverse_bins_paths
        else:
            elem_paths = []
            num_samples_before = SchedulingLinesWidget.DEFAULT_TICKS_BEFORE
            num_samples_after = SchedulingLinesWidget.DEFAULT_TICKS_AFTER
            show_details = SchedulingLinesWidget.DEFAULT_SHOW_DETAILS
            hide_empty_rows = SchedulingLinesWidget.DEFAULT_HIDE_EMPTY_ROWS
            enable_tooltips = SchedulingLinesWidget.DEFAULT_ENABLE_TOOLTIPS
            show_did = SchedulingLinesWidget.DEFAULT_SHOW_DID
            minimize_grid_cells = SchedulingLinesWidget.DEFAULT_MINIMIZE_GRID_CELLS
            use_rel_cyc_labels = SchedulingLinesWidget.DEFAULT_USE_REL_CYC_LABELS
            show_grid_lines = SchedulingLinesWidget.DEFAULT_SHOW_GRID_LINES
            grid_line_color = SchedulingLinesWidget.GetDefaultGridLineColor()
            initial_captions = {}
            show_all_overrides = {}
            reverse_bins_paths = []

        dlg = SchedulingLinesEditDlg(
            self, self.frame, elem_paths, num_samples_before, num_samples_after, show_details, hide_empty_rows, enable_tooltips, show_did,
            initial_captions, minimize_grid_cells, use_rel_cyc_labels, show_grid_lines,
            show_all_overrides, reverse_bins_paths,
        )
        
        # Set initial grid_line_color on dialog from existing widget
        if isinstance(self._widget, SchedulingLinesWidget):
            dlg._grid_line_color = self._widget.grid_line_color

        result = dlg.ShowModal()
        if result == wx.ID_OK:
            elem_paths = dlg.GetSelectedElemPaths()
            num_samples_before = dlg.num_samples_before
            num_samples_after = dlg.num_samples_after
            show_details = dlg.show_details
            hide_empty_rows = dlg.hide_empty_rows
            enable_tooltips = dlg.enable_tooltips
            show_did = dlg.show_did
            minimize_grid_cells = dlg.minimize_grid_cells
            use_rel_cyc_labels = dlg.use_rel_cyc_labels
            show_grid_lines = dlg.show_grid_lines
            grid_line_color = dlg.grid_line_color
            show_all_overrides = dlg.show_all_overrides
            reverse_bins_paths = dlg.reverse_bins_paths

            # If only user settings changed (show_grid_lines, grid_line_color), apply without dirtying
            if isinstance(self._widget, SchedulingLinesWidget):
                widget = self._widget
                old_show_grid_lines = widget.show_grid_lines
                old_grid_line_color = widget.grid_line_color
                
                layout_params_changed = (
                    elem_paths != widget.caption_mgr.GetAllMatchingElemPaths() or
                    num_samples_before != widget.num_samples_before or
                    num_samples_after != widget.num_samples_after or
                    show_details != widget.show_detailed_queue_packets or
                    hide_empty_rows != widget.hide_empty_rows or
                    show_all_overrides != widget.show_all_overrides or
                    reverse_bins_paths != widget.reverse_bins_paths or
                    enable_tooltips != widget.enable_tooltips or
                    show_did != widget.show_did or
                    minimize_grid_cells != widget.minimize_grid_cells or
                    use_rel_cyc_labels != widget.use_rel_cyc_labels
                )
                
                if not layout_params_changed and (show_grid_lines != old_show_grid_lines or grid_line_color != old_grid_line_color):
                    # Only user settings changed, apply without dirtying
                    widget.ApplyUserSettings({'show_grid_lines': show_grid_lines, 'grid_line_color': grid_line_color})
                    self.frame.view_settings.SaveUserSettings()
                    return

            # Layout parameters changed, need to recreate widget
            if len(elem_paths) > 0:
                widget = SchedulingLinesWidget(self, self.frame, elem_paths, num_samples_before, num_samples_after, show_details, hide_empty_rows, enable_tooltips, show_did, minimize_grid_cells, use_rel_cyc_labels, show_grid_lines, grid_line_color, show_all_overrides, reverse_bins_paths)
                widget.caption_mgr.SetCustomCaptions(dlg.GetCustomCaptions())
                widget.UpdateWidgetData(regenerate_grid=True)
                self.SetWidget(widget)
            else:
                wx.MessageBox("No data selected", "Error", wx.OK | wx.ICON_ERROR)

        dlg.Destroy()

    def LaunchWatchlistBuilder(self):
        widget = SummaryViews(self, self.frame)
        widget.Hide()
        if widget.EditWidget(None):
            widget.Show()
            self.SetWidget(widget)
        else:
            widget.Destroy()

    def AddQuickLinks(self, links):
        self.GetParent().AddQuickLinks(links, True)

    def __HideQuickLinks(self):
        if not self._quick_links.IsShown():
            return

        sizer = self.GetSizer()
        for item in sizer.GetChildren():
            if item.GetWindow() == self._quick_links:
                sizer.Detach(self._quick_links)
                break
        self._quick_links.Hide()

    def __ShowQuickLinks(self):
        sizer = self.GetSizer()
        self._quick_links.Show()
        for item in sizer.GetChildren():
            if item.GetWindow() == self._quick_links:
                return
        sizer.Add(self._quick_links, 1, wx.EXPAND | wx.LEFT | wx.TOP, 5)

    def __RefreshWidget(self):
        self.UpdateWidgets()
        self.SetWidgetFocus()

class WidgetQuickLinks(wx.Panel):
    def __init__(self, widget_container):
        wx.Panel.__init__(self, widget_container)

        def AddLinks(label, links):
            label = wx.StaticText(self, label=label)
            vsizer.Add(label)
            for label, callback in links:
                row = wx.BoxSizer(wx.HORIZONTAL)
                bullet = wx.StaticText(self, label="\u2022")
                link = wx.adv.HyperlinkCtrl(
                    self, label=label, style=wx.adv.HL_DEFAULT_STYLE & ~wx.adv.HL_CONTEXTMENU)
                link.Bind(wx.adv.EVT_HYPERLINK, lambda evt, cb=callback: cb())
                row.Add(bullet, 0, wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 8)
                row.Add(link)
                vsizer.Add(row, 0, wx.LEFT, 5)

        vsizer = wx.BoxSizer(wx.VERTICAL)
        self.SetSizer(vsizer)

        # Links to create widgets
        links = [
            ("Queue Inspector", widget_container.LaunchQueueViewer),
            ("Queue Utilizations", widget_container.LaunchQueueUtilizViewer),
            ("Scheduling Lines", widget_container.LaunchSchedulingLinesViewer),
            ("Watchlist", widget_container.LaunchWatchlistBuilder)
        ]
        AddLinks("Widgets:", links)

        # Links to split canvas
        links = []
        widget_container.AddQuickLinks(links)
        AddLinks("Canvas:", links)

        self.Layout()
