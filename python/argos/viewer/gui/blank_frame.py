import wx
from viewer.gui.database_menu import DatabaseMenu

class BlankFrame(wx.Frame):
    """Shown while no database is open."""

    def __init__(self, workspace):
        super().__init__(None, title='Argos Viewer')

        file_menu = wx.Menu()
        self.database_menu = DatabaseMenu(self, file_menu, workspace, can_close=False)
        file_menu.AppendSeparator()
        exit_argos = file_menu.Append(wx.ID_EXIT, 'E&xit\tAlt+F4', 'Exit Argos')
        self.Bind(wx.EVT_MENU, lambda event: self.Close(), exit_argos)

        menu_bar = wx.MenuBar()
        menu_bar.Append(file_menu, '&File')
        self.SetMenuBar(menu_bar)
