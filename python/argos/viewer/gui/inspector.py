import re
import wx
import wx.aui
from viewer.gui.canvas_grid import CanvasGrid
from viewer.gui.logs import CollectionLogs
from viewer.gui.widgets.scheduling_lines import SchedulingLinesWidget
from viewer.gui.view_settings import DirtyReasons
from viewer.gui.font_settings import FontRole
from functools import partial

class DataInspector(wx.aui.AuiNotebook):
    def __init__(self, parent, frame):
        super(DataInspector, self).__init__(parent, style=wx.aui.AUI_NB_TOP | wx.aui.AUI_NB_SCROLL_BUTTONS)

        self.frame = frame
        self.tabs = []

        self._ApplyTabFont(frame.TrackFont(self, FontRole.TABS, family=wx.FONTFAMILY_DEFAULT,
                                           apply=DataInspector._ApplyTabFont))

        # The "Logs" tab is a fixed, non-editable page pinned to index 0 when
        # present. It is not part of self.tabs (the user-managed CanvasGrid
        # tabs), so page index math below offsets past it when it exists.
        self.__has_logs_tab = False
        if self.__HasNotifications():
            self.__AddLogsTab()
        self.__AddInspectorTab("Tab 1")
        self.__SelectDefaultTab()
        self.SetMinSize((200, 200))

        self.Bind(wx.aui.EVT_AUINOTEBOOK_PAGE_CHANGED, self.__OnPageChanged)
        self.Bind(wx.aui.EVT_AUINOTEBOOK_TAB_RIGHT_DOWN, self.__OnContextMenu)

    def _ApplyTabFont(self, font):
        # The selected tab is bold, so the tab height is measured with the bold font.
        selected_font = wx.Font(font)
        selected_font.SetWeight(wx.FONTWEIGHT_BOLD)
        self.SetNormalFont(font)
        self.SetSelectedFont(selected_font)
        self.SetMeasuringFont(selected_font)

        # Recalculate the tab height for the new font.
        self.SetTabCtrlHeight(-1)
        self.Refresh()

    def GetCurrentTabWidgetContainers(self):
        tab_idx = self.__SelectedTabIndex()
        if tab_idx is None:
            return None

        return self.tabs[tab_idx].GetWidgetContainers()

    def HasSchedulingLinesWidget(self):
        return len(self.GetAllSchedulingLinesWidgets()) > 0
    
    def GetAllSchedulingLinesWidgets(self):
        widgets = []
        for tab in self.tabs:
            for container in tab.GetWidgetContainers():
                widget = container.GetWidget()
                if isinstance(widget, SchedulingLinesWidget):
                    widgets.append(widget)
        return widgets

    def ResetCurrentTab(self):
        tab_idx = self.__SelectedTabIndex()
        if tab_idx is None:
            return

        self.tabs[tab_idx].ResetLayout()

    def GetTabNames(self):
        return [self.GetPageText(i) for i in range(self.__FirstUserTabIndex(), self.GetPageCount())]

    def SelectTab(self, tab):
        # Look up the page index rather than assuming one, since it shifts depending on whether the Logs tab exists.
        self.SetSelection(self.GetPageIndex(tab))

    def GetCurrentViewSettings(self):
        settings = {}
        # Skip the fixed "Logs" tab (when present).
        settings['tab_names'] = self.GetTabNames()
        settings['tab_settings'] = [tab.GetCurrentViewSettings() for tab in self.tabs]
        return settings
    
    def ValidateViewSettings(self, settings, db, simhier, dtype_inspector, load_errors):
        # TODO cnyce: validate that the widgets would be valid if we tried to apply the view
        pass

    def ApplyViewSettings(self, settings):
        # Reset all tabs
        for tab in self.tabs:
            tab.ResetLayout()

        self.tabs = []

        # Delete all user tabs, preserving the fixed "Logs" tab (when present).
        while self.GetPageCount() > self.__FirstUserTabIndex():
            self.DeletePage(self.__FirstUserTabIndex())

        # Add new tabs
        for tab_name in settings['tab_names']:
            self.__AddInspectorTab(tab_name)

        # Apply settings to each tab
        if 'tab_settings' in settings:
            for i, tab_settings in enumerate(settings['tab_settings']):
                self.tabs[i].ApplyViewSettings(tab_settings)

    def GetCurrentUserSettings(self):
        settings = {}
        settings['selected_tab'] = self.GetPageText(self.GetSelection())
        return settings

    def ApplyUserSettings(self, settings):
        selected_tab = settings.get('selected_tab')
        if not selected_tab:
            self.__SelectDefaultTab()
            return

        # "Tab 1" was the historical default before the Logs tab existed.
        if self.__has_logs_tab and selected_tab == 'Tab 1':
            self.__SelectDefaultTab()
            return

        for i in range(self.GetPageCount()):
            if self.GetPageText(i) == selected_tab:
                self.SetSelection(i)
                return

        self.__SelectDefaultTab()

    def ResetToDefaultViewSettings(self, update_widgets=True):
        self.ApplyViewSettings({'tab_names': ['Tab 1']})
        self.__SelectDefaultTab()

    def RefreshWidgetsOnCurrentTab(self):
        tab_idx = self.__SelectedTabIndex()
        if tab_idx is None:
            return

        self.tabs[tab_idx].UpdateWidgets()
        self.tabs[tab_idx].Layout()
        self.tabs[tab_idx].Refresh()

    def RefreshWidgetsOnAllTabs(self):
        for tab in self.tabs:
            tab.UpdateWidgets()
            tab.Layout()
            tab.Refresh()

    def __GetDefaultTabName(self):
        # Suggest a "Tab N" name that does not collide with any existing tab.
        # N is one past the highest existing "Tab N" number, but at least
        # (num_tabs + 1) so the suggestion keeps growing as tabs are added.
        highest = 0
        for i in range(self.GetPageCount()):
            match = re.fullmatch(r"Tab (\d+)", self.GetPageText(i))
            if match:
                highest = max(highest, int(match.group(1)))

        return "Tab %d" % max(len(self.tabs) + 1, highest + 1)

    def __HasNotifications(self):
        cursor = self.frame.db.cursor()
        cursor.execute("SELECT COUNT(*) FROM Notifications")
        return cursor.fetchone()[0] > 0

    def __FirstUserTabIndex(self):
        return 1 if self.__has_logs_tab else 0

    def __SelectDefaultTab(self):
        # Index 0 is the Logs tab when present, otherwise the first user tab.
        self.SetSelection(0)

    def __SelectedTabIndex(self):
        # Map the currently selected page to an index into self.tabs, or None
        # when the selection is the fixed "Logs" tab.
        selected_page = self.GetSelection()
        if self.__has_logs_tab and selected_page == 0:
            return None

        return selected_page - self.__FirstUserTabIndex()

    def __AddLogsTab(self):
        self.logs = CollectionLogs(self, self.frame)
        super(DataInspector, self).InsertPage(0, self.logs, "Logs")
        self.__has_logs_tab = True

    def __AddInspectorTab(self, name):
        canvas_grid = CanvasGrid(self)
        super(DataInspector, self).InsertPage(self.GetPageCount(), canvas_grid, name)
        self.tabs.append(canvas_grid)
        self.SetSelection(self.GetPageCount() - 1)

    def __OnPageChanged(self, event):
        self.RefreshWidgetsOnCurrentTab()
        event.Skip()

    def ShowAddTabDialog(self):
        dlg = wx.TextEntryDialog(self, "Enter name for the new tab:", "New Tab", value=self.__GetDefaultTabName())

        if dlg.ShowModal() == wx.ID_OK:
            new_tab_name = dlg.GetValue().strip()
            if new_tab_name:
                for i in range(self.GetPageCount()):
                    if self.GetPageText(i) == new_tab_name:
                        wx.MessageBox("A tab with that name already exists.", "Error", wx.OK | wx.ICON_ERROR)
                        return

                self.__AddInspectorTab(new_tab_name)
                self.frame.view_settings.SetDirty(reason=DirtyReasons.TabAdded)

        dlg.Destroy()

    def __OnContextMenu(self, event):
        # The tab that was right-clicked is reported directly by the event.
        tab_idx = event.GetSelection()
        # Ignore the fixed "Logs" tab (when present).
        if tab_idx < self.__FirstUserTabIndex():
            return

        # Show the context menu
        menu = wx.Menu()
        rename_item = menu.Append(wx.ID_ANY, "Rename tab")
        self.Bind(wx.EVT_MENU, partial(self.__OnRenameTab, tab_idx=tab_idx), rename_item)

        if len(self.tabs) > 1:
            delete_item = menu.Append(wx.ID_ANY, "Delete tab")        
            self.Bind(wx.EVT_MENU, partial(self.__OnDeleteTab, tab_idx=tab_idx), delete_item)

        # Popup at the current cursor position (wxDefaultPosition).
        self.PopupMenu(menu)
        menu.Destroy()
    
    def __OnRenameTab(self, event, tab_idx):
        # Show a dialog to enter the new name
        dlg = wx.TextEntryDialog(self, "Enter new name:", "Rename Tab",
                                 self.__GetDefaultTabName())
        
        if dlg.ShowModal() == wx.ID_OK:
            new_name = dlg.GetValue().strip()
            if new_name:
                if new_name == 'Logs':
                    wx.MessageBox("You cannot rename this tab.", "Error", wx.OK | wx.ICON_ERROR)
                    return

                # Set the new name for the selected tab
                if self.GetPageText(tab_idx) != new_name:
                    self.SetPageText(tab_idx, new_name)
                    self.frame.view_settings.SetDirty(reason=DirtyReasons.TabRenamed)
        
        dlg.Destroy()
    
    def __OnDeleteTab(self, event, tab_idx):
        # Show a confirmation dialog
        dlg = wx.MessageDialog(self, "Are you sure you want to delete '{}'?".format(self.GetPageText(tab_idx)), "Delete Tab", wx.YES_NO | wx.ICON_QUESTION)
        
        if dlg.ShowModal() == wx.ID_YES:
            # Delete the selected tab
            self.DeletePage(tab_idx)
            self.tabs.pop(tab_idx - self.__FirstUserTabIndex())
            self.frame.view_settings.SetDirty(reason=DirtyReasons.TabDeleted)
        
        dlg.Destroy()
