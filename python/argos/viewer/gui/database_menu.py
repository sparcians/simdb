import wx, os

class DatabaseMenu:
    """The File menu items for opening/closing databases, including the dynamically
    populated Recents submenu. Shared by the blank frame and the database frame."""

    def __init__(self, frame, file_menu, workspace, can_close):
        self._frame = frame
        self._workspace = workspace
        self._entries_by_id = {}

        # The IDs are reserved once and reused each time the Recents submenu is rebuilt.
        max_entries = workspace.recents.MAX_ENTRIES
        self._id_refs = wx.NewIdRef(count=max_entries)
        self._first_id = self._id_refs[0].Id
        self._last_id = self._first_id + max_entries - 1

        open_db = file_menu.Append(wx.ID_ANY, 'Open &Database...\tCtrl+Shift+O', 'Open a database')
        close_db = file_menu.Append(wx.ID_ANY, '&Close Database\tCtrl+W', 'Close the database and its layout')
        close_db.Enable(can_close)
        self.close_db_id = close_db.GetId()

        self._recents_menu = wx.Menu()
        file_menu.AppendSubMenu(self._recents_menu, '&Recents', 'Reopen a recently used database')

        frame.Bind(wx.EVT_MENU, lambda event: workspace.PromptToOpenDatabase(), open_db)
        frame.Bind(wx.EVT_MENU, lambda event: workspace.CloseDatabase(), close_db)
        frame.Bind(wx.EVT_MENU_RANGE, self.__OnRecent, id=self._first_id, id2=self._last_id)
        frame.Bind(wx.EVT_MENU_OPEN, self.__OnMenuOpen)

        self.Refresh()

    def Refresh(self):
        for item in list(self._recents_menu.GetMenuItems()):
            self._recents_menu.Delete(item)

        self._entries_by_id = {}
        entries = self._workspace.recents.GetEntries()
        for i, (db_path, layout_path) in enumerate(entries):
            label = os.path.basename(db_path)
            help_text = db_path
            if layout_path:
                label += f' ({os.path.basename(layout_path)})'
                help_text += f' with layout {layout_path}'

            # '&' in a file name would otherwise be taken as a mnemonic.
            item = self._recents_menu.Append(self._first_id + i, label.replace('&', '&&'), help_text)
            self._entries_by_id[item.GetId()] = (db_path, layout_path)

        if not entries:
            self._recents_menu.Append(wx.ID_ANY, '(none)').Enable(False)

    def __OnMenuOpen(self, event):
        self.Refresh()
        event.Skip()

    def __OnRecent(self, event):
        entry = self._entries_by_id.get(event.GetId())
        if entry:
            self._workspace.OpenDatabase(*entry)
