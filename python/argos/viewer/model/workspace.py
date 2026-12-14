import wx, os, sqlite3
from viewer.model.frame import ArgosFrame
from viewer.model.recent_databases import RecentDatabases
from viewer.gui.blank_frame import BlankFrame
from viewer.gui.view_settings import ViewSettings

class Workspace:
    def __init__(self, db_path=None, view_file=None, read_only=False):
        self._read_only = read_only
        self._frame = None
        self._view_settings = None
        self._db_path = None
        self.recents = RecentDatabases()

        if db_path:
            self.__ValidateDatabase(db_path)
            self.__ShowDatabaseFrame(db_path, view_file)
        else:
            self.__ShowBlankFrame()

    def PromptToOpenDatabase(self):
        default_dir = os.getcwd()
        entries = self.recents.GetEntries()
        if entries:
            default_dir = os.path.dirname(entries[0][0])

        with wx.FileDialog(self._frame, "Open Database", defaultDir=default_dir,
                           wildcard="Database files (*.db;*.sqlite;*.sqlite3)|*.db;*.sqlite;*.sqlite3|All files (*.*)|*.*",
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            db_path = dlg.GetPath()

        # Deferred so the file dialog is gone before the frame that owns it is replaced.
        wx.CallAfter(self.OpenDatabase, db_path)

    def OpenDatabase(self, db_path, view_file=None):
        # Replaces the open database (if any) and its layout. The new layout is unnamed
        # unless 'view_file' is given.
        try:
            self.__ValidateDatabase(db_path)
        except Exception as ex:
            self.recents.Remove(db_path)
            wx.MessageBox(str(ex), 'Error Opening Database', wx.OK | wx.ICON_ERROR)
            return

        if view_file and not os.path.isfile(view_file):
            view_file = None

        if self._view_settings is not None:
            before = "opening '{}'".format(os.path.basename(db_path))
            if not self._view_settings.OnFrameClosing(before):
                return

        try:
            self.__ShowDatabaseFrame(db_path, view_file, self._frame)
        except Exception as ex:
            wx.MessageBox(f"Unable to open '{db_path}': {ex}", 'Error Opening Database', wx.OK | wx.ICON_ERROR)

    def CloseDatabase(self):
        if self._view_settings is None:
            return

        if self._view_settings.OnFrameClosing("closing the database"):
            self.__ShowBlankFrame(self._frame)

    @staticmethod
    def __ValidateDatabase(db_path):
        if not os.path.isfile(db_path):
            raise ValueError(f"Database file does not exist: {db_path}")

        db = sqlite3.connect(db_path)
        try:
            cursor = db.cursor()
            cursor.execute('SELECT COUNT(*) FROM Timestamps')
            if not cursor.fetchone()[0]:
                raise RuntimeError(f"No data found in database: {db_path}")
        finally:
            db.close()

    def __ShowDatabaseFrame(self, db_path, view_file, old_frame=None):
        db_path = os.path.abspath(db_path)
        view_settings = ViewSettings(read_only=self._read_only)
        frame = ArgosFrame(db_path, view_settings, self)
        frame.Bind(wx.EVT_CLOSE, self.__OnCloseFrame)

        self._frame = frame
        self._view_settings = view_settings
        self._db_path = db_path
        self.__DiscardFrame(old_frame)

        wx.CallAfter(self.__DoPostLoad, frame, view_settings, view_file)

    def __ShowBlankFrame(self, old_frame=None):
        frame = BlankFrame(self)
        self._frame = frame
        self._view_settings = None
        self._db_path = None
        self.__DiscardFrame(old_frame)

        frame.Maximize()
        frame.Show()

    @staticmethod
    def __DiscardFrame(frame):
        # The replacement frame must already exist so the app doesn't see its last window go away.
        if frame is None:
            return

        if isinstance(frame, ArgosFrame):
            frame.Unbind(wx.EVT_CLOSE)
            frame.Destroy()
            frame.CloseConnections()
        else:
            frame.Destroy()

    def __DoPostLoad(self, frame, view_settings, view_file):
        if frame is not self._frame:
            return

        try:
            frame.Freeze()
            frame.Maximize()
            frame.PostLoad(view_file)
            frame.Show()
        finally:
            if frame.IsFrozen():
                frame.Thaw()

        self.recents.Add(self._db_path, view_settings.view_file)
        view_settings.on_view_file_changed = self.__OnViewFileChanged

    def __OnViewFileChanged(self, view_file):
        self.recents.Add(self._db_path, view_file)

    def __OnCloseFrame(self, event):
        if self._view_settings.OnFrameClosing():
            self._frame.Unbind(wx.EVT_CLOSE)
            self._frame.Destroy()
