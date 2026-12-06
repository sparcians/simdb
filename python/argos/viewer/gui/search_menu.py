import wx
from collections import OrderedDict


def AppendExtraItems(menu, extra_items):
    """Appends (label, callback) items after a separator."""
    if not extra_items:
        return
    menu.AppendSeparator()
    for label, callback in extra_items:
        item = menu.Append(wx.ID_ANY, label.replace('&', '&&'))
        menu.Bind(wx.EVT_MENU, lambda event, callback=callback: callback(), item)


def ShowSearchMenu(window, frame, nvps, clicked_field=None, extra_items=None):
    """Pops up a context menu with a 'Search' submenu that has one entry per name/value
    pair of a struct. Picking an entry searches for that single field/value in elem_path.
    If clicked_field is given, its entry is also shown first, followed by a separator.
    extra_items is an optional list of (label, callback) entries shown below the submenu."""
    nvps = [(str(name), str(value)) for name, value in nvps]
    if not nvps:
        return

    menu = wx.Menu()
    search_menu = wx.Menu()

    def AddSearchItem(name, value):
        # '&' would otherwise be taken as a menu mnemonic.
        label = f'{name}:{value}'.replace('&', '&&')
        item = search_menu.Append(wx.ID_ANY, label)

        def RunSearch(event):
            frame.RunSearch(OrderedDict([(name, value)]))

        search_menu.Bind(wx.EVT_MENU, RunSearch, item)

    if clicked_field is not None:
        clicked = [(name, value) for name, value in nvps if name == clicked_field]
        if clicked:
            AddSearchItem(*clicked[0])
            search_menu.AppendSeparator()

    for name, value in nvps:
        AddSearchItem(name, value)

    menu.AppendSubMenu(search_menu, 'Search')
    AppendExtraItems(menu, extra_items)
    try:
        window.PopupMenu(menu)
    finally:
        menu.Destroy()


def ShowDisabledSearchMenu(window, reason, extra_items=None):
    """Pops up a context menu whose 'Search' entry is disabled. The reason it is
    unavailable is set as the item's help text and shown as a tooltip over the
    window while the menu is up (native popup menus have no tooltips of their own)."""
    menu = wx.Menu()
    item = menu.Append(wx.ID_ANY, 'Search')
    item.SetHelp(reason)
    item.Enable(False)
    AppendExtraItems(menu, extra_items)

    def OnHighlight(event):
        if event.GetId() == item.GetId():
            window.SetToolTip(reason)
        else:
            window.UnsetToolTip()
        event.Skip()

    menu.Bind(wx.EVT_MENU_HIGHLIGHT, OnHighlight)
    window.SetToolTip(reason)
    try:
        window.PopupMenu(menu)
    finally:
        window.UnsetToolTip()
        menu.Destroy()
