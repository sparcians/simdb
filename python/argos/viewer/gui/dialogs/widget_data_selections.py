import wx, re
from functools import partial
from viewer.gui.widgets.scheduling_lines import SchedulingLinesWidget
from viewer.gui.search_marker import SearchMarker

class CheckboxColumn:
    """Per-path checkbox column of the selections list. Paths without an
    explicit state follow the column's default.
    If get_max is given, the checkbox only applies to containers (get_max(path) is truthy).
    Paths known not to be containers have no checkbox. Paths whose data type is unknown
    (is_known(path) is False) show "n/a*" until clicked. Clicking cycles through checked, unchecked,
    and back to "n/a*" (follow the default)."""
    CHECKED = '\u2611'
    UNCHECKED = '\u2610'

    def __init__(self, label, width, default=False, initial_states=None, get_max=None, is_known=None):
        self.label = label
        self.width = width
        self.default = default
        self.states = dict(initial_states or {})
        self.get_max = get_max
        self.is_known = is_known or (lambda path: True)

    def IsApplicable(self, path):
        return self.get_max is None or bool(self.get_max(path))

    def IsFreeform(self, path):
        return bool(path) and not self.IsApplicable(path) and not self.is_known(path)

    def IsEditable(self, path):
        return bool(path) and (self.IsApplicable(path) or self.IsFreeform(path))

    def IsChecked(self, path):
        return self.states.get(path, self.default)

    def HasExplicitState(self, path):
        return path in self.states

    def Toggle(self, path):
        if not self.IsFreeform(path):
            self.states[path] = not self.IsChecked(path)
        elif path not in self.states:
            self.states[path] = True
        elif self.states[path]:
            self.states[path] = False
        else:
            del self.states[path]

    def GetOverrides(self, selected_paths):
        # Only states that differ from the default are meaningful
        return {
            path: checked for path, checked in self.states.items()
            if checked != self.default and path in selected_paths and self.IsEditable(path)
        }

class SpinColumn:
    """Per-path integer column of the selections list, edited with a SpinCtrl.
    The value ranges from 1 to get_max(path) and defaults to that maximum.
    Paths known not to have a maximum (e.g. non-queues) have no value.
    Paths whose data type is unknown (is_known(path) is False) are edited as free text:
    any whole number >= 1 with no maximum, or no value at all."""

    def __init__(self, label, width, get_max, initial_values=None, is_known=None):
        self.label = label
        self.width = width
        self.get_max = get_max
        self.is_known = is_known or (lambda path: True)
        self.values = dict(initial_values or {})

    def IsFreeform(self, path):
        return bool(path) and not self.get_max(path) and not self.is_known(path)

    def GetValue(self, path):
        max_val = self.get_max(path)
        if not max_val:
            return self.values.get(path) if self.IsFreeform(path) else None
        return min(max(self.values.get(path, max_val), 1), max_val)

    def SetValue(self, path, value):
        if value is None:
            self.values.pop(path, None)
        else:
            self.values[path] = value

    def GetOverrides(self, selected_paths):
        # Only values that differ from the default (the maximum) are meaningful
        overrides = {}
        for path in selected_paths:
            value = self.GetValue(path)
            if value is not None and value != self.get_max(path):
                overrides[path] = value
        return overrides

class WidgetDataSelectionsDlg(wx.Dialog):
    SPIN_NA_TEXT = 'n/a'
    SPIN_UNKNOWN_TEXT = 'n/a*'
    SPIN_NA_TOOLTIP = 'This is not a container'
    SPIN_UNKNOWN_TOOLTIP = 'Data type unknown. Enter a whole number, min: 1 (no max)'
    CHECKBOX_UNKNOWN_TOOLTIP = 'Data type unknown. Click to cycle: checked, unchecked, n/a* (use default)'

    def __init__(
        self, parent, frame, elem_paths, queues_only=False, single_selection=False,
        settings_chkboxes=None, title="Edit Data Selections",
        editable_captions=False, initial_captions=None,
        dlg_help_text=None, checkbox_columns=None, spin_columns=None,
    ):
        assert not editable_captions or not single_selection
        assert not (checkbox_columns or spin_columns) or editable_captions

        _, screen_h = wx.GetDisplaySize()
        super().__init__(parent, title=title, size=(1000, int(screen_h * 0.75)))

        self.frame = frame
        self.simhier = frame.simhier
        self._settings_chkboxes = settings_chkboxes or []
        self._settings_chkboxes_by_label = {}
        self._editable_captions = editable_captions
        self._captions_by_path = dict(initial_captions or {})
        # Columns of checkboxes placed after the caption column (column index 2 and up)
        self._checkbox_columns = list(checkbox_columns or [])
        # Columns of SpinCtrls placed after the checkbox columns
        self._spin_columns = list(spin_columns or [])
        self._spin_edit_ctrl = None
        self._spin_edit_item = None
        self._spin_edit_col_idx = None
        self._list_tooltip = ''
        self._caption_edit_ctrl = None
        self._caption_edit_item = None
        self._path_edit_ctrl = None
        self._path_edit_item = None
        if queues_only:
            self._all_leaf_paths = sorted(self.simhier.GetContainerElemPaths())
        else:
            self._all_leaf_paths = sorted(self.simhier.GetElemPaths(True))

        # Keep every given elem_path, including ones not found in the simhier
        # tree (e.g. manually typed "bad" paths), so they still show up in the
        # ListCtrl rather than silently disappearing on dialog reopen.
        self._selected_paths = []
        seen = set()
        for p in elem_paths:
            if p not in seen:
                self._selected_paths.append(p)
                seen.add(p)

        self._initial_paths = list(self._selected_paths)
        self._single_selection = single_selection
        self._single_selected_path = None

        self._tree_items_by_id = {}
        self._paths_by_tree_item = {}
        self._leaf_paths_by_tree_item = {}
        self._list_indices_by_path = {}

        if single_selection and queues_only:
            instruction_text = 'Select a leaf queue from the tree'
        elif single_selection:
            instruction_text = 'Select a leaf node from the tree'
        else:
            instruction_text = 'Double-click leaves to add to widget; right-click nodes to add/remove'

        instruction_label = wx.StaticText(self, label=instruction_text)
        tree_style = wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT | wx.TR_LINES_AT_ROOT
        if not single_selection:
            tree_style = tree_style | wx.TR_MULTIPLE
        self.hier_tree = wx.TreeCtrl(self, style=tree_style)

        if not single_selection:
            self.selections_list = wx.ListCtrl(self, style=wx.LC_REPORT)
            if self._checkbox_columns or self._spin_columns:
                self.selections_list.InsertColumn(0, 'Current Selections', width=300)
                self.selections_list.InsertColumn(1, 'Caption', width=120)
                for i, col in enumerate(self._checkbox_columns):
                    self.selections_list.InsertColumn(2 + i, col.label, width=col.width, format=wx.LIST_FORMAT_CENTER)
                for i, col in enumerate(self._spin_columns):
                    self.selections_list.InsertColumn(self.__SpinColStart() + i, col.label, width=col.width, format=wx.LIST_FORMAT_LEFT)
            elif self._editable_captions:
                self.selections_list.InsertColumn(0, 'Current Selections', width=400)
                self.selections_list.InsertColumn(1, 'Caption', width=150)
            else:
                self.selections_list.InsertColumn(0, 'Current Selections', width=550)

            self.move_up_btn = wx.BitmapButton(self, bitmap=wx.ArtProvider.GetBitmap(wx.ART_GO_UP, wx.ART_BUTTON))
            self.move_up_btn.Bind(wx.EVT_BUTTON, self.__MoveSelectedElemUp)

            self.move_down_btn = wx.BitmapButton(self, bitmap=wx.ArtProvider.GetBitmap(wx.ART_GO_DOWN, wx.ART_BUTTON))
            self.move_down_btn.Bind(wx.EVT_BUTTON, self.__MoveSelectedElemDown)

            self.add_row_btn = wx.Button(self, label='+', size=self.move_down_btn.GetSize())
            self.add_row_btn.Bind(wx.EVT_BUTTON, self.__OnAddNewRow)

            self.remove_row_btn = wx.Button(self, label='X', size=self.move_down_btn.GetSize())
            self.remove_row_btn.SetToolTip('Remove all selected rows')
            self.remove_row_btn.Bind(wx.EVT_BUTTON, self.__OnRemoveSelectedRows)

        btn_sizer = wx.StdDialogButtonSizer()
        self.ok_btn = wx.Button(self, wx.ID_OK)
        btn_sizer.AddButton(self.ok_btn)
        btn_sizer.AddButton(wx.Button(self, wx.ID_CANCEL))

        if dlg_help_text is not None:
            assert isinstance(dlg_help_text, str)
            help_btn = wx.Button(self, wx.ID_HELP)
            help_btn.Bind(wx.EVT_BUTTON, partial(self.__ShowDialogHelp, help_text=dlg_help_text))
            btn_sizer.AddButton(help_btn)

        btn_sizer.Realize()

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(instruction_label, 0, wx.ALL, 5)
        sizer.Add(self.hier_tree, 1, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 5)
        if not single_selection:
            list_sizer = wx.BoxSizer(wx.HORIZONTAL)
            list_sizer.Add(self.selections_list, 1, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 5)

            arrow_btns_sizer = wx.BoxSizer(wx.VERTICAL)
            arrow_btns_sizer.Add(self.move_up_btn)
            arrow_btns_sizer.Add(self.move_down_btn)
            arrow_btns_sizer.Add(self.add_row_btn, 0, wx.TOP, 5)
            arrow_btns_sizer.Add(self.remove_row_btn, 0, wx.TOP, 5)
            list_sizer.Add(arrow_btns_sizer)
            sizer.Add(list_sizer, 1, wx.EXPAND)

        self._BuildSettingsArea(sizer)

        sizer.Add(btn_sizer, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)

        self.hier_tree.Bind(wx.EVT_RIGHT_DOWN, self.__OnTreeRightClick)
        if not single_selection:
            self.hier_tree.Bind(wx.EVT_TREE_ITEM_ACTIVATED, self.__OnTreeItemActivated)
            self.selections_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self.__UpdateButtonStates)
            self.selections_list.Bind(wx.EVT_LIST_ITEM_DESELECTED, self.__UpdateButtonStates)
            self.selections_list.Bind(wx.EVT_LEFT_DCLICK, self.__OnListCellDoubleClick)
            if self._checkbox_columns or self._spin_columns:
                self.selections_list.Bind(wx.EVT_LEFT_DOWN, self.__OnListLeftDown)
            if self._checkbox_columns or self._spin_columns:
                self.selections_list.Bind(wx.EVT_MOTION, self.__OnListMotion)
        else:
            self.hier_tree.Bind(wx.EVT_TREE_SEL_CHANGED, self.__OnTreeSelectionChanged)

        self.__BuildTree()
        self.__BuildSelectionsList()
        self.__UpdateButtonStates()

    def _OnWidgetCheckbox(self, label, checked):
        raise RuntimeError("Not implemented")

    def GetSettingCheckbox(self, label):
        return self._settings_chkboxes_by_label[label].IsChecked()

    def GetCustomCaption(self, elem_path):
        caption = self._captions_by_path.get(elem_path)
        if caption in (None, '', '<default>'):
            return None
        return caption

    def GetCustomCaptions(self):
        selected_paths = set(self._selected_paths)
        return {
            path: caption
            for path, caption in self._captions_by_path.items()
            if caption not in (None, '', '<default>')
            and re.sub(r'\[[^\]]*\]$', '', path) in selected_paths
        }

    def _SetCustomCaptions(self, custom_captions):
        self._captions_by_path = dict(custom_captions)
        if not self._editable_captions or self._single_selection:
            return

        for item in range(self.selections_list.GetItemCount()):
            path = self.selections_list.GetItemText(item, 0)
            caption = self._captions_by_path.get(path, '<default>')
            self.selections_list.SetItem(item, 1, caption)

    def GetCheckboxColumnOverrides(self, col_idx):
        return self._checkbox_columns[col_idx].GetOverrides(set(self._selected_paths))

    def GetSpinColumnOverrides(self, col_idx):
        return self._spin_columns[col_idx].GetOverrides(set(self._selected_paths))

    def _SetCheckboxColumnDefault(self, col_idx, default):
        self._checkbox_columns[col_idx].default = default
        if not self._single_selection:
            for item in range(self.selections_list.GetItemCount()):
                self.__UpdateColumnCells(item)

    def __SpinColStart(self):
        return 2 + len(self._checkbox_columns)

    def __UpdateColumnCells(self, item):
        path = self.selections_list.GetItemText(item, 0)
        for i, col in enumerate(self._checkbox_columns):
            unknown_label = col.IsFreeform(path) and not col.HasExplicitState(path)
            if unknown_label:
                text = self.SPIN_UNKNOWN_TEXT
            elif col.IsEditable(path):
                text = col.CHECKED if col.IsChecked(path) else col.UNCHECKED
            elif col.get_max is not None:
                text = self.SPIN_NA_TEXT if path else ''
            else:
                text = col.CHECKED if col.IsChecked(path) else col.UNCHECKED
            cell = wx.ListItem()
            cell.SetId(item)
            cell.SetColumn(2 + i)
            cell.SetText(text)
            cell.SetTextColour(wx.RED if unknown_label else self.selections_list.GetForegroundColour())
            self.selections_list.SetItem(cell)
        for i, col in enumerate(self._spin_columns):
            value = col.GetValue(path)
            unknown_label = value is None and col.IsFreeform(path)
            if unknown_label:
                text = self.SPIN_UNKNOWN_TEXT
            elif value is None:
                text = self.SPIN_NA_TEXT if path else ''
            else:
                text = str(value)
            cell = wx.ListItem()
            cell.SetId(item)
            cell.SetColumn(self.__SpinColStart() + i)
            cell.SetText(text)
            cell.SetTextColour(wx.RED if unknown_label else self.selections_list.GetForegroundColour())
            self.selections_list.SetItem(cell)

    def __ToggleCheckbox(self, item, col_idx):
        path = self.selections_list.GetItemText(item, 0)
        if not self._checkbox_columns[col_idx].IsEditable(path):
            return
        self._checkbox_columns[col_idx].Toggle(path)
        self.__UpdateColumnCells(item)

    def __OnListLeftDown(self, evt):
        item, _, col = self.selections_list.HitTestSubItem(evt.GetPosition())
        if item != wx.NOT_FOUND and 2 <= col < 2 + len(self._checkbox_columns):
            self.__ToggleCheckbox(item, col - 2)
        elif item != wx.NOT_FOUND and self.__SpinColStart() <= col < self.__SpinColStart() + len(self._spin_columns):
            # Deferred so the list's own handling of this click doesn't steal focus from the editor
            wx.CallAfter(self.__BeginSpinCellEdit, item, col - self.__SpinColStart())
        evt.Skip()

    def __OnListMotion(self, evt):
        # ListCtrl has no per-cell tooltips, so set the control's tooltip based on the hovered cell
        item, _, col = self.selections_list.HitTestSubItem(evt.GetPosition())
        tooltip = ''
        spin_col_idx = col - self.__SpinColStart()
        chk_col_idx = col - 2
        if item != wx.NOT_FOUND and 0 <= chk_col_idx < len(self._checkbox_columns):
            path = self.selections_list.GetItemText(item, 0)
            chk_col = self._checkbox_columns[chk_col_idx]
            if chk_col.IsFreeform(path):
                tooltip = self.CHECKBOX_UNKNOWN_TOOLTIP
            elif path and not chk_col.IsApplicable(path):
                tooltip = self.SPIN_NA_TOOLTIP
        elif item != wx.NOT_FOUND and 0 <= spin_col_idx < len(self._spin_columns):
            path = self.selections_list.GetItemText(item, 0)
            if self._spin_columns[spin_col_idx].IsFreeform(path):
                tooltip = self.SPIN_UNKNOWN_TOOLTIP
            elif self._spin_columns[spin_col_idx].GetValue(path) is not None:
                tooltip = self.__SpinRangeTooltip(path, spin_col_idx)
            elif path:
                tooltip = self.SPIN_NA_TOOLTIP
        if tooltip != self._list_tooltip:
            self._list_tooltip = tooltip
            self.selections_list.SetToolTip(tooltip if tooltip else None)
        evt.Skip()

    def __SpinRangeTooltip(self, path, col_idx):
        return 'Min: 1, Max: {}'.format(self._spin_columns[col_idx].get_max(path))

    def __BeginSpinCellEdit(self, item, col_idx):
        if item >= self.selections_list.GetItemCount():
            return
        if self._spin_edit_ctrl is not None and (item, col_idx) == (self._spin_edit_item, self._spin_edit_col_idx):
            return

        self.__CommitCaptionEdit()
        self.__CommitPathEdit()
        self.__DestroySpinEditCtrl()

        path = self.selections_list.GetItemText(item, 0)
        col = self._spin_columns[col_idx]
        value = col.GetValue(path)
        freeform = col.IsFreeform(path)
        if value is None and not freeform:
            return

        rect = wx.Rect()
        self.selections_list.GetSubItemRect(item, self.__SpinColStart() + col_idx, rect)
        self._spin_edit_item = item
        self._spin_edit_col_idx = col_idx
        if freeform:
            self._spin_edit_ctrl = wx.TextCtrl(
                self.selections_list, value=self.SPIN_UNKNOWN_TEXT if value is None else str(value),
                style=wx.TE_PROCESS_ENTER, pos=rect.GetTopLeft(), size=rect.GetSize(),
            )
            self._spin_edit_ctrl.Bind(wx.EVT_TEXT, self.__OnFreeformEditChanged)
            self._spin_edit_ctrl.Bind(wx.EVT_TEXT_ENTER, self.__OnSpinEditEnter)
            self._spin_edit_ctrl.Bind(wx.EVT_KILL_FOCUS, self.__OnSpinEditKillFocus)
            self._spin_edit_ctrl.SetToolTip(self.SPIN_UNKNOWN_TOOLTIP)
            self._spin_edit_ctrl.SetForegroundColour(
                wx.RED if value is None else self.selections_list.GetForegroundColour()
            )
            self._spin_edit_ctrl.SetFocus()
            self._spin_edit_ctrl.SelectAll()
            return

        self._spin_edit_ctrl = wx.SpinCtrl(
            self.selections_list, min=1, max=col.get_max(path), initial=value,
            style=wx.SP_ARROW_KEYS | wx.TE_PROCESS_ENTER,
            pos=rect.GetTopLeft(), size=rect.GetSize(),
        )
        self._spin_edit_ctrl.Bind(wx.EVT_SPINCTRL, self.__OnSpinEditChanged)
        self._spin_edit_ctrl.Bind(wx.EVT_TEXT, self.__OnSpinEditChanged)
        self._spin_edit_ctrl.Bind(wx.EVT_TEXT_ENTER, self.__OnSpinEditEnter)
        self._spin_edit_ctrl.Bind(wx.EVT_KILL_FOCUS, self.__OnSpinEditKillFocus)
        # Where the platform's SpinCtrl is a composite, keyboard focus and Enter go to its inner text field
        inner_text = self.__GetSpinEditInnerText(self._spin_edit_ctrl)
        if inner_text is not None:
            inner_text.Bind(wx.EVT_TEXT_ENTER, self.__OnSpinEditEnter)
            inner_text.Bind(wx.EVT_KILL_FOCUS, self.__OnSpinEditKillFocus)
        self._spin_edit_ctrl.SetFocus()
        # Child tooltips of the composite SpinCtrl may not display where the list's own does,
        # so the list's hover tooltip (__OnListMotion) shows the same text
        tooltip = self.__SpinRangeTooltip(path, col_idx)
        for window in [self._spin_edit_ctrl, *self._spin_edit_ctrl.GetChildren()]:
            window.SetToolTip(tooltip)

    @staticmethod
    def __GetSpinEditInnerText(ctrl):
        for child in ctrl.GetChildren():
            if isinstance(child, wx.TextCtrl):
                return child
        return None

    def __OnSpinEditChanged(self, evt):
        if self.__IsCurrentSpinEditEvent(evt):
            self._CommitSpinEdit()
        evt.Skip()

    def __OnFreeformEditChanged(self, evt):
        if self.__IsCurrentSpinEditEvent(evt):
            colour = (
                wx.RED if self._spin_edit_ctrl.GetValue() == self.SPIN_UNKNOWN_TEXT
                else self.selections_list.GetForegroundColour()
            )
            self._spin_edit_ctrl.SetForegroundColour(colour)
        evt.Skip()

    def _CommitSpinEdit(self):
        # Typed text is not reflected by SpinCtrl.GetValue() until the editor syncs
        # (e.g. on some platforms not even after Enter), so read the text field itself.
        ctrl = self._spin_edit_ctrl
        if ctrl is None or isinstance(ctrl, wx.TextCtrl):
            return

        value = ctrl.GetValue()
        inner_text = self.__GetSpinEditInnerText(ctrl)
        if inner_text is not None:
            try:
                value = min(max(int(inner_text.GetValue().strip()), ctrl.GetMin()), ctrl.GetMax())
            except ValueError:
                pass

        path = self.selections_list.GetItemText(self._spin_edit_item, 0)
        self._spin_columns[self._spin_edit_col_idx].SetValue(path, value)
        self.__UpdateColumnCells(self._spin_edit_item)

    def __IsCurrentSpinEditEvent(self, evt):
        # A closed editor lingers until its deferred Destroy runs and may still
        # send events; those must not close the editor that replaced it.
        ctrl = self._spin_edit_ctrl
        obj = evt.GetEventObject()
        return ctrl is not None and (obj is ctrl or obj is self.__GetSpinEditInnerText(ctrl))

    def __OnSpinEditEnter(self, evt):
        if self.__IsCurrentSpinEditEvent(evt):
            self.__DestroySpinEditCtrl(report_errors=True)

    def __OnSpinEditKillFocus(self, evt):
        if self.__IsCurrentSpinEditEvent(evt):
            self.__DestroySpinEditCtrl(report_errors=True)
        evt.Skip()

    def _CommitFreeformEdit(self, report_errors=False):
        # Blank or the placeholder clears the value. Anything else must be a whole number >= 1;
        # otherwise the previous value is kept.
        text = self._spin_edit_ctrl.GetValue().strip()
        path = self.selections_list.GetItemText(self._spin_edit_item, 0)
        col = self._spin_columns[self._spin_edit_col_idx]
        if text in ('', self.SPIN_NA_TEXT, self.SPIN_UNKNOWN_TEXT):
            col.SetValue(path, None)
        elif re.fullmatch(r'\d+', text) and int(text) >= 1:
            col.SetValue(path, int(text))
        elif report_errors:
            # Deferred so the message box doesn't run inside a focus event
            wx.CallAfter(
                wx.MessageBox,
                "'{}' is not valid. Enter a whole number of at least 1.".format(text),
                'Invalid Value', wx.OK | wx.ICON_ERROR,
            )
        self.__UpdateColumnCells(self._spin_edit_item)

    def __DestroySpinEditCtrl(self, report_errors=False):
        if isinstance(self._spin_edit_ctrl, wx.TextCtrl):
            self._CommitFreeformEdit(report_errors)
        else:
            self._CommitSpinEdit()
        ctrl = self._spin_edit_ctrl
        self._spin_edit_ctrl = None
        self._spin_edit_item = None
        self._spin_edit_col_idx = None
        if ctrl is not None:
            ctrl.Hide()
            wx.CallAfter(ctrl.Destroy)

    def _BuildSettingsArea(self, sizer):
        if not self._settings_chkboxes:
            return

        for i, (label, checked) in enumerate(self._settings_chkboxes):
            chkbox = wx.CheckBox(self, label=label)
            chkbox.SetValue(checked)
            if i == 0:
                sizer.Add(chkbox, 0, wx.LEFT, 5)
            else:
                sizer.Add(chkbox, 0, wx.TOP | wx.LEFT, 5)
            chkbox.Bind(wx.EVT_CHECKBOX, partial(self.__OnSettingsCheckbox, label=label))
            self._settings_chkboxes_by_label[label] = chkbox

    def __OnSettingsCheckbox(self, evt, label):
        if self._settings_chkboxes:
            self._OnWidgetCheckbox(label, evt.IsChecked())
        evt.Skip()

    def GetSelectedElemPaths(self):
        if self._single_selection:
            return [self._single_selected_path] if self._single_selected_path else []

        return list(self._selected_paths)

    def __OnTreeSelectionChanged(self, evt):
        item = self.hier_tree.GetSelection()
        if item.IsOk() and item in self._leaf_paths_by_tree_item:
            self._single_selected_path = self._leaf_paths_by_tree_item[item]
        else:
            self._single_selected_path = None

        self.__UpdateButtonStates()
        evt.Skip()

    def __OnTreeItemActivated(self, evt):
        item = evt.GetItem()
        if item.IsOk() and item in self._leaf_paths_by_tree_item:
            self.__SetPathsSelected([self._leaf_paths_by_tree_item[item]], True)
        evt.Skip()

    def __OnTreeRightClick(self, evt):
        item = self.hier_tree.HitTest(evt.GetPosition())
        if not item:
            return

        item = item[0]
        if not item.IsOk():
            return
        self.__PopupTreeContextMenu(self.hier_tree, item)

    def __MoveSelectedElemUp(self, evt):
        self.__MoveSelectedElems(-1)

    def __MoveSelectedElemDown(self, evt):
        self.__MoveSelectedElems(1)

    def __MoveSelectedElems(self, delta):
        # Each selected row swaps with its neighbour unless that neighbour is selected too
        # (or there is none), so a block of rows stuck at an end stays put while the other
        # selected rows still move. Rows are visited leading-edge first so they never collide.
        selected_rows = self.__GetListCtrlSelectedRows()
        if delta > 0:
            selected_rows.reverse()

        for src_row in selected_rows:
            dst_row = src_row + delta
            if 0 <= dst_row < self.selections_list.GetItemCount() and not self.selections_list.IsSelected(dst_row):
                self.__SwapListCtrlItems(src_row, dst_row)

    def __SwapListCtrlItems(self, src_row, dst_row):
        # Commit and close the editor before rows change places
        self.__DestroySpinEditCtrl()
        src_text = self.selections_list.GetItemText(src_row)
        dst_text = self.selections_list.GetItemText(dst_row)
        self.selections_list.SetItemText(dst_row, src_text)
        self.selections_list.SetItemText(src_row, dst_text)

        src_selected = self.selections_list.IsSelected(src_row)
        dst_selected = self.selections_list.IsSelected(dst_row)
        self.selections_list.Select(src_row, dst_selected)
        self.selections_list.Select(dst_row, src_selected)

        if self._editable_captions:
            src_caption = self.selections_list.GetItemText(src_row, 1)
            dst_caption = self.selections_list.GetItemText(dst_row, 1)
            self.selections_list.SetItem(dst_row, 1, src_caption)
            self.selections_list.SetItem(src_row, 1, dst_caption)

        self.__UpdateColumnCells(src_row)
        self.__UpdateColumnCells(dst_row)

        self.selections_list.EnsureVisible(dst_row)

        self._selected_paths[src_row], self._selected_paths[dst_row] = (
            self._selected_paths[dst_row], self._selected_paths[src_row]
        )
        self._list_indices_by_path[self._selected_paths[src_row]] = src_row
        self._list_indices_by_path[self._selected_paths[dst_row]] = dst_row

    def __PopupTreeContextMenu(self, tree, item):
        menu = wx.Menu()
        if not self._single_selection:
            selected_items = tree.GetSelections()
            target_items = selected_items if item in selected_items else [item]
            target_paths = []
            for target_item in target_items:
                target_paths.extend(self.__CollectLeavesFromItem(tree, target_item))
            target_paths = list(dict.fromkeys(target_paths))

            selected_target_paths = set()
            for target_item in target_items:
                selected_target_paths.update(self.__CollectSelectedPathsFromItem(target_item))
            in_widget = [path for path in self._selected_paths if path in selected_target_paths]
            not_in_widget = [path for path in target_paths if path not in self._selected_paths]
            has_branches = any(
                target_item not in self._leaf_paths_by_tree_item
                for target_item in target_items
            )
            add_label = 'Add leaves to widget' if has_branches else 'Add to Widget'
            remove_label = 'Remove leaves from widget' if has_branches else 'Remove from Widget'
            if not_in_widget:
                add_item = menu.Append(-1, add_label)
                self.Bind(
                    wx.EVT_MENU,
                    partial(self.__OnAddLeavesFromBranch, paths=not_in_widget),
                    add_item,
                )
            if in_widget:
                remove_item = menu.Append(-1, remove_label)
                self.Bind(
                    wx.EVT_MENU,
                    partial(self.__OnRemoveLeavesFromBranch, paths=in_widget),
                    remove_item,
                )
            menu.AppendSeparator()
        self.__AppendExpandCollapseSubmenu(menu, tree)
        tree.PopupMenu(menu)
        menu.Destroy()

    def __AppendExpandCollapseSubmenu(self, menu, tree):
        expand_submenu = wx.Menu()
        all_expanded, all_collapsed = self.__GetTreeExpandCollapseState(tree)
        def ExpandAll(evt, **kwargs):
            kwargs['tree'].ExpandAll()
            evt.Skip()
        def CollapseAll(evt, **kwargs):
            kwargs['tree'].CollapseAll()
            evt.Skip()
        if not all_expanded:
            expand_all = expand_submenu.Append(-1, 'Expand All')
            self.Bind(wx.EVT_MENU, partial(ExpandAll, tree=tree), expand_all)
        if not all_collapsed:
            collapse_all = expand_submenu.Append(-1, 'Collapse All')
            self.Bind(wx.EVT_MENU, partial(CollapseAll, tree=tree), collapse_all)
        menu.AppendSubMenu(expand_submenu, 'Expand / Collapse')

    def __OnAddLeavesFromBranch(self, evt, paths):
        self.__SetPathsSelected(paths, True)
        evt.Skip()

    def __OnRemoveLeavesFromBranch(self, evt, paths):
        self.__SetPathsSelected(paths, False)
        evt.Skip()

    def __SetPathsSelected(self, paths, selected):
        changed = False
        for path in paths:
            if selected:
                if path not in self._selected_paths:
                    self._selected_paths.append(path)
                    changed = True
            elif path in self._selected_paths:
                self._selected_paths.remove(path)
                changed = True

        if changed:
            self.__BuildSelectionsList()
            self.__UpdateButtonStates()

    def __UpdateButtonStates(self, *args):
        if self._single_selection:
            return

        list_ctrl_count = self.selections_list.GetItemCount()
        self.ok_btn.Enable(list_ctrl_count > 0)

        selected_rows = self.__GetListCtrlSelectedRows()

        if selected_rows:
            self.remove_row_btn.Enable()
        else:
            self.remove_row_btn.Disable()

        # A direction is available if any selected row has an unselected row next to it that way.
        selected = set(selected_rows)
        self.move_up_btn.Enable(any(row > 0 and row - 1 not in selected for row in selected_rows))
        self.move_down_btn.Enable(any(row < list_ctrl_count - 1 and row + 1 not in selected for row in selected_rows))

    def __GetListCtrlSelectedRows(self):
        rows = []
        for idx in range(self.selections_list.GetItemCount()):
            if self.selections_list.IsSelected(idx):
                rows.append(idx)

        return rows

    def __BuildTree(self):
        self._tree_items_by_id = {}
        self._paths_by_tree_item = {}
        self._leaf_paths_by_tree_item = {}

        self.hier_tree.DeleteAllItems()
        root = self.hier_tree.AddRoot('root')
        self._tree_items_by_id[0] = root
        self._paths_by_tree_item[root] = ''

        visible_paths = self.__BuildVisibleElemPaths(self._all_leaf_paths)
        self.__RecurseBuildTree(
            self.hier_tree, self.simhier.GetTree().GetRoot(), visible_paths,
        )

    def __RecurseBuildTree(self, tree_ctrl, node, visible_paths):
        if node is self.simhier.GetTree().GetRoot():
            for child in node.GetChildren():
                self.__RecurseBuildTree(tree_ctrl, child, visible_paths)
            return

        elem_path = node.GetPath()
        if elem_path not in visible_paths:
            return

        if node.GetParent():
            parent_id = node.GetParent().GetID()
        else:
            parent_id = 0

        tree_item = tree_ctrl.AppendItem(self._tree_items_by_id[parent_id], node.GetName())
        self._paths_by_tree_item[tree_item] = elem_path
        node_id = node.GetID()
        self._tree_items_by_id[node_id] = tree_item

        if not node.children:
            self._leaf_paths_by_tree_item[tree_item] = elem_path

        for child in node.GetChildren():
            self.__RecurseBuildTree(tree_ctrl, child, visible_paths)

    def __BuildSelectionsList(self):
        if self._single_selection:
            return

        self.selections_list.Freeze()
        try:
            self.__DestroySpinEditCtrl()
            self.selections_list.DeleteAllItems()
            self._list_indices_by_path = {}

            for path in self._selected_paths:
                idx = self.selections_list.InsertItem(self.selections_list.GetItemCount(), path)
                if self._editable_captions:
                    self.selections_list.SetItem(idx, 1, self._captions_by_path.get(path, '<default>'))
                self.__UpdateColumnCells(idx)
                self._list_indices_by_path[path] = idx
        finally:
            self.selections_list.Thaw()

    def __OnListCellDoubleClick(self, evt):
        item, _, col = self.selections_list.HitTestSubItem(evt.GetPosition())
        if item == wx.NOT_FOUND:
            evt.Skip()
        elif col == 0:
            self.__BeginPathCellEdit(item)
        elif col == 1 and self._editable_captions:
            self.__BeginCaptionCellEdit(item)
        elif 2 <= col < 2 + len(self._checkbox_columns):
            # The second click of a double-click arrives here instead of as a left-down
            self.__ToggleCheckbox(item, col - 2)
        elif self.__SpinColStart() <= col < self.__SpinColStart() + len(self._spin_columns):
            # Editing already began on the first click's left-down
            pass
        else:
            evt.Skip()

    def __BeginCaptionCellEdit(self, item):
        self.__DestroySpinEditCtrl()
        self.__CommitPathEdit()
        self.__CommitCaptionEdit()

        rect = wx.Rect()
        self.selections_list.GetSubItemRect(item, 1, rect)
        path = self.selections_list.GetItemText(item, 0)
        current = self._captions_by_path.get(path, '<default>')
        initial_text = '' if current == '<default>' else current

        self._caption_edit_item = item
        self._caption_edit_ctrl = wx.TextCtrl(
            self.selections_list, value=initial_text, style=wx.TE_PROCESS_ENTER,
            pos=rect.GetTopLeft(), size=rect.GetSize(),
        )
        self._caption_edit_ctrl.Bind(wx.EVT_TEXT_ENTER, self.__OnCaptionEditEnter)
        self._caption_edit_ctrl.Bind(wx.EVT_KILL_FOCUS, self.__OnCaptionEditKillFocus)
        self._caption_edit_ctrl.Bind(wx.EVT_CHAR_HOOK, self.__OnCaptionEditCharHook)
        self._caption_edit_ctrl.SetFocus()
        self._caption_edit_ctrl.SelectAll()

    def __OnCaptionEditEnter(self, evt):
        self.__CommitCaptionEdit()

    def __OnCaptionEditKillFocus(self, evt):
        self.__CommitCaptionEdit()
        evt.Skip()

    def __OnCaptionEditCharHook(self, evt):
        if evt.GetKeyCode() == wx.WXK_ESCAPE:
            self.__CancelCaptionEdit()
        else:
            evt.Skip()

    def __CommitCaptionEdit(self):
        if self._caption_edit_ctrl is None:
            return

        item = self._caption_edit_item
        value = self._caption_edit_ctrl.GetValue().strip() or '<default>'
        path = self.selections_list.GetItemText(item, 0)
        self._captions_by_path[path] = value
        self.selections_list.SetItem(item, 1, value)

        self.__DestroyCaptionEditCtrl()

    def __CancelCaptionEdit(self):
        self.__DestroyCaptionEditCtrl()

    def __DestroyCaptionEditCtrl(self):
        ctrl = self._caption_edit_ctrl
        self._caption_edit_ctrl = None
        self._caption_edit_item = None
        if ctrl is not None:
            wx.CallAfter(ctrl.Destroy)

    def __OnAddNewRow(self, evt):
        self.__CommitCaptionEdit()
        self.__CommitPathEdit()

        idx = self.selections_list.InsertItem(self.selections_list.GetItemCount(), '')
        if self._editable_captions:
            self.selections_list.SetItem(idx, 1, '<default>')
        self.__UpdateColumnCells(idx)
        self.selections_list.EnsureVisible(idx)
        self.__BeginPathCellEdit(idx)

    def __OnRemoveSelectedRows(self, evt):
        self.__CommitCaptionEdit()
        self.__CommitPathEdit()
        if self._path_edit_ctrl is not None:
            return

        selected_rows = self.__GetListCtrlSelectedRows()
        for item in reversed(selected_rows):
            self.__RemoveListRow(item)

    def __BeginPathCellEdit(self, item):
        self.__DestroySpinEditCtrl()
        self.__CommitCaptionEdit()
        self.__CommitPathEdit()

        rect = wx.Rect()
        self.selections_list.GetSubItemRect(item, 0, rect)
        current = self.selections_list.GetItemText(item, 0)

        self._path_edit_item = item
        self._path_edit_ctrl = wx.TextCtrl(
            self.selections_list, value=current, style=wx.TE_PROCESS_ENTER,
            pos=rect.GetTopLeft(), size=rect.GetSize(),
        )
        self._path_edit_ctrl.Bind(wx.EVT_TEXT_ENTER, self.__OnPathEditEnter)
        self._path_edit_ctrl.Bind(wx.EVT_KILL_FOCUS, self.__OnPathEditKillFocus)
        self._path_edit_ctrl.Bind(wx.EVT_CHAR_HOOK, self.__OnPathEditCharHook)
        self._path_edit_ctrl.SetFocus()
        self._path_edit_ctrl.SelectAll()

    def __OnPathEditEnter(self, evt):
        self.__CommitPathEdit()

    def __OnPathEditKillFocus(self, evt):
        self.__CommitPathEdit()
        evt.Skip()

    def __OnPathEditCharHook(self, evt):
        if evt.GetKeyCode() == wx.WXK_ESCAPE:
            self.__CancelPathEdit()
        else:
            evt.Skip()

    def __CommitPathEdit(self):
        if self._path_edit_ctrl is None:
            return

        item = self._path_edit_item
        value = self._path_edit_ctrl.GetValue().strip()

        if not value:
            self.__DestroyPathEditCtrl()
            self.__RemoveListRow(item)
            return

        if not self.__IsValidElemPath(value):
            wx.MessageBox(
                "'{}' is not a valid element path.\nPaths must be dot-delimited with no empty segments, e.g. 'top.foo.bar'.".format(value),
                'Invalid Path', wx.OK | wx.ICON_ERROR,
            )
            return

        for i in range(self.selections_list.GetItemCount()):
            if i != item and self.selections_list.GetItemText(i, 0) == value:
                wx.MessageBox(
                    "'{}' is already in the list.".format(value),
                    'Duplicate Path', wx.OK | wx.ICON_ERROR,
                )
                return

        old_value = self.selections_list.GetItemText(item, 0)
        self.selections_list.SetItemText(item, value)
        self._list_indices_by_path.pop(old_value, None)
        self._list_indices_by_path[value] = item
        if old_value in self._selected_paths:
            self._selected_paths[self._selected_paths.index(old_value)] = value
        elif value not in self._selected_paths:
            self._selected_paths.append(value)
        if old_value and old_value != value and old_value in self._captions_by_path:
            self._captions_by_path[value] = self._captions_by_path.pop(old_value)
        if old_value and old_value != value:
            for col in self._checkbox_columns:
                if old_value in col.states:
                    col.states[value] = col.states.pop(old_value)
        for col in self._spin_columns:
            if old_value and old_value != value and old_value in col.values:
                col.values[value] = col.values.pop(old_value)
        self.__UpdateColumnCells(item)

        self.__DestroyPathEditCtrl()
        self.__UpdateButtonStates()

    def __CancelPathEdit(self):
        item = self._path_edit_item
        self.__DestroyPathEditCtrl()
        if item is not None and self.selections_list.GetItemText(item, 0) == '':
            self.__RemoveListRow(item)

    def __DestroyPathEditCtrl(self):
        ctrl = self._path_edit_ctrl
        self._path_edit_ctrl = None
        self._path_edit_item = None
        if ctrl is not None:
            wx.CallAfter(ctrl.Destroy)

    def __RemoveListRow(self, item):
        if item is None or item < 0 or item >= self.selections_list.GetItemCount():
            return
        self.__DestroySpinEditCtrl()
        path = self.selections_list.GetItemText(item, 0)
        if path and path in self._selected_paths:
            self._selected_paths.remove(path)
        self._list_indices_by_path.pop(path, None)
        self.selections_list.DeleteItem(item)
        for remaining_path, row in self._list_indices_by_path.items():
            if row > item:
                self._list_indices_by_path[remaining_path] = row - 1
        self.__UpdateButtonStates()

    def __ShowDialogHelp(self, evt, help_text):
        dlg = wx.Dialog(
            self, title=self.GetTitle() + ' Help', size=(700, 500),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        try:
            text_ctrl = wx.TextCtrl(
                dlg, value=help_text, style=wx.TE_MULTILINE | wx.TE_READONLY,
            )
            sizer = wx.BoxSizer(wx.VERTICAL)
            sizer.Add(text_ctrl, 1, wx.ALL | wx.EXPAND, 10)
            sizer.Add(dlg.CreateButtonSizer(wx.OK), 0, wx.ALL | wx.EXPAND, 10)
            dlg.SetSizer(sizer)
            dlg.CentreOnParent()
            dlg.ShowModal()
        finally:
            dlg.Destroy()

    @staticmethod
    def __IsValidElemPath(value):
        if not value or value.startswith('.') or value.endswith('.'):
            return False
        return all(len(part) > 0 for part in value.split('.'))

    def __CollectSelectedPathsFromItem(self, item):
        if item in self._leaf_paths_by_tree_item:
            path = self._leaf_paths_by_tree_item[item]
            return [path] if path in self._selected_paths else []

        # Selected descendants may be absent from the tree (ShowInUI filtering).
        branch_path = self._paths_by_tree_item[item]
        return [
            path for path in self._selected_paths
            if not branch_path or path == branch_path or path.startswith(branch_path + '.')
        ]

    def __CollectLeavesFromItem(self, tree, item):
        if item in self._leaf_paths_by_tree_item:
            return [self._leaf_paths_by_tree_item[item]]

        paths = []
        child, cookie = tree.GetFirstChild(item)
        while child.IsOk():
            paths.extend(self.__CollectLeavesFromItem(tree, child))
            child = tree.GetNextSibling(child)

        return paths

    def __GetTreeExpandCollapseState(self, tree):
        all_expanded = True
        all_collapsed = True
        has_expandable = False

        child, cookie = tree.GetFirstChild(tree.GetRootItem())
        while child.IsOk():
            branch_expanded, branch_collapsed, branch_has_expandable = (
                self.__BranchExpandCollapseState(tree, child)
            )
            if branch_has_expandable:
                has_expandable = True
                if not branch_expanded:
                    all_expanded = False
                if not branch_collapsed:
                    all_collapsed = False
            child = tree.GetNextSibling(child)

        if not has_expandable:
            return False, False

        return all_expanded, all_collapsed

    def __BranchExpandCollapseState(self, tree, item):
        has_expandable = tree.ItemHasChildren(item)
        all_expanded = True
        all_collapsed = True

        if has_expandable:
            if tree.IsExpanded(item):
                all_collapsed = False
            else:
                all_expanded = False

        child, cookie = tree.GetFirstChild(item)
        while child.IsOk():
            child_expanded, child_collapsed, child_has_expandable = (
                self.__BranchExpandCollapseState(tree, child)
            )
            if child_has_expandable:
                has_expandable = True
                if not child_expanded:
                    all_expanded = False
                if not child_collapsed:
                    all_collapsed = False
            child = tree.GetNextSibling(child)

        return all_expanded, all_collapsed, has_expandable

    @staticmethod
    def __BuildVisibleElemPaths(leaf_elem_paths):
        visible_paths = set()
        for leaf_path in leaf_elem_paths:
            parts = leaf_path.split('.')
            for i in range(1, len(parts) + 1):
                visible_paths.add('.'.join(parts[:i]))
        return visible_paths

class CaptionsEditDlg(wx.Dialog):
    def __init__(self, parent, custom_captions):
        super().__init__(parent, title='Edit Captions', size=(1000, 450))

        self._custom_captions = {}
        self._edit_ctrl = None
        self._edit_item = None
        self._edit_col = None

        self.captions_list = wx.ListCtrl(
            self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL,
        )
        self.captions_list.InsertColumn(0, 'Elem Path', width=400)
        self.captions_list.InsertColumn(1, 'Caption', width=150)

        for path, caption in custom_captions.items():
            if caption in (None, '', '<default>'):
                continue
            item = self.captions_list.InsertItem(
                self.captions_list.GetItemCount(), path,
            )
            self.captions_list.SetItem(item, 1, caption)

        add_btn = wx.Button(self, wx.ID_ADD)
        self.remove_btn = wx.Button(self, wx.ID_REMOVE, size=add_btn.GetSize())
        add_btn.Bind(wx.EVT_BUTTON, self.__OnAddRow)
        self.remove_btn.Bind(wx.EVT_BUTTON, self.__OnRemoveRow)

        row_buttons = wx.BoxSizer(wx.VERTICAL)
        row_buttons.Add(add_btn)
        row_buttons.Add(self.remove_btn, 0, wx.TOP, 5)

        list_sizer = wx.BoxSizer(wx.HORIZONTAL)
        list_sizer.Add(self.captions_list, 1, wx.EXPAND)
        list_sizer.Add(row_buttons, 0, wx.LEFT, 5)

        dialog_buttons = wx.StdDialogButtonSizer()
        ok_btn = wx.Button(self, wx.ID_OK)
        dialog_buttons.AddButton(ok_btn)
        dialog_buttons.AddButton(wx.Button(self, wx.ID_CANCEL))
        dialog_buttons.Realize()

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(list_sizer, 1, wx.ALL | wx.EXPAND, 10)
        sizer.Add(dialog_buttons, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)

        self.captions_list.Bind(wx.EVT_LEFT_DCLICK, self.__OnCellDoubleClick)
        self.captions_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self.__UpdateButtonStates)
        self.captions_list.Bind(wx.EVT_LIST_ITEM_DESELECTED, self.__UpdateButtonStates)
        ok_btn.Bind(wx.EVT_BUTTON, self.__OnOk)
        self.__UpdateButtonStates()

    def GetCustomCaptions(self):
        return dict(self._custom_captions)

    def __OnAddRow(self, evt):
        self.__CommitCellEdit()
        item = self.captions_list.InsertItem(self.captions_list.GetItemCount(), '')
        self.captions_list.SetItem(item, 1, '')
        self.captions_list.Select(item)
        self.captions_list.EnsureVisible(item)
        self.__BeginCellEdit(item, 0)

    def __OnRemoveRow(self, evt):
        self.__CommitCellEdit()
        item = self.captions_list.GetFirstSelected()
        if item != wx.NOT_FOUND:
            self.captions_list.DeleteItem(item)
        self.__UpdateButtonStates()

    def __OnCellDoubleClick(self, evt):
        item, _, col = self.captions_list.HitTestSubItem(evt.GetPosition())
        if item == wx.NOT_FOUND or col not in (0, 1):
            evt.Skip()
            return
        self.__BeginCellEdit(item, col)

    def __BeginCellEdit(self, item, col):
        self.__CommitCellEdit()

        rect = wx.Rect()
        self.captions_list.GetSubItemRect(item, col, rect)
        self._edit_item = item
        self._edit_col = col
        self._edit_ctrl = wx.TextCtrl(
            self.captions_list,
            value=self.captions_list.GetItemText(item, col),
            style=wx.TE_PROCESS_ENTER,
            pos=rect.GetTopLeft(),
            size=rect.GetSize(),
        )
        self._edit_ctrl.Bind(wx.EVT_TEXT_ENTER, self.__OnCellEditEnter)
        self._edit_ctrl.Bind(wx.EVT_KILL_FOCUS, self.__OnCellEditKillFocus)
        self._edit_ctrl.Bind(wx.EVT_CHAR_HOOK, self.__OnCellEditCharHook)
        self._edit_ctrl.SetFocus()
        self._edit_ctrl.SelectAll()

    def __OnCellEditEnter(self, evt):
        self.__CommitCellEdit()

    def __OnCellEditKillFocus(self, evt):
        self.__CommitCellEdit()
        evt.Skip()

    def __OnCellEditCharHook(self, evt):
        if evt.GetKeyCode() == wx.WXK_ESCAPE:
            self.__DestroyCellEditCtrl()
        else:
            evt.Skip()

    def __CommitCellEdit(self):
        if self._edit_ctrl is None:
            return

        self.captions_list.SetItem(
            self._edit_item, self._edit_col, self._edit_ctrl.GetValue().strip(),
        )
        self.__DestroyCellEditCtrl()

    def __DestroyCellEditCtrl(self):
        ctrl = self._edit_ctrl
        self._edit_ctrl = None
        self._edit_item = None
        self._edit_col = None
        if ctrl is not None:
            wx.CallAfter(ctrl.Destroy)

    def __OnOk(self, evt):
        self.__CommitCellEdit()

        captions = {}
        seen_paths = set()
        for item in range(self.captions_list.GetItemCount()):
            path = self.captions_list.GetItemText(item, 0).strip()
            caption = self.captions_list.GetItemText(item, 1).strip()
            if not path and not caption:
                continue
            if not path:
                wx.MessageBox(
                    'Enter an element path for every caption.',
                    'Invalid Path', wx.OK | wx.ICON_ERROR,
                )
                return
            if not self.__IsValidCaptionKey(path):
                wx.MessageBox(
                    "'{}' is not a valid caption path. Use a dot-delimited path "
                    "with an optional single bin or bin range, e.g. 'top.foo', 'top.foo[4]', "
                    "or 'top.foo[2-end]'.".format(path),
                    'Invalid Path', wx.OK | wx.ICON_ERROR,
                )
                return
            if path in seen_paths:
                wx.MessageBox(
                    "'{}' appears more than once.".format(path),
                    'Duplicate Path', wx.OK | wx.ICON_ERROR,
                )
                return
            seen_paths.add(path)
            if caption:
                captions[path] = caption

        self._custom_captions = captions
        self.EndModal(wx.ID_OK)

    def __UpdateButtonStates(self, *args):
        self.remove_btn.Enable(self.captions_list.GetFirstSelected() != wx.NOT_FOUND)

    @classmethod
    def __IsValidCaptionKey(cls, path):
        base_path = re.sub(r'\[\d+(-(\d+|end))?\]$', '', path)
        if '[' in base_path or ']' in base_path:
            return False
        return bool(base_path) and all(base_path.split('.'))

class QueueUtilizEditDlg(WidgetDataSelectionsDlg):
    SHOW_FULL_PATHS_LABEL = 'Show full paths'

    def __init__(self, parent, frame, elem_paths, show_full_paths, title="Edit Data Selections"):
        chkboxes = [(self.SHOW_FULL_PATHS_LABEL, show_full_paths)]
        WidgetDataSelectionsDlg.__init__(
            self, parent, frame, elem_paths, queues_only=True,
            settings_chkboxes=chkboxes, title=title,
        )

    def _OnWidgetCheckbox(self, label, checked):
        pass

    @property
    def show_full_paths(self):
        return self.GetSettingCheckbox(self.SHOW_FULL_PATHS_LABEL)

class SummaryViewsEditDlg(WidgetDataSelectionsDlg):
    SHOW_FULL_PATHS_LABEL = 'Show full paths'
    SHOW_DID_LABEL = 'Show DID'

    def __init__(self, parent, frame, elem_paths, show_full_paths, show_did, title="Edit Data Selections"):
        chkboxes = [
            (self.SHOW_FULL_PATHS_LABEL, show_full_paths),
            (self.SHOW_DID_LABEL, show_did),
        ]
        WidgetDataSelectionsDlg.__init__(
            self, parent, frame, elem_paths,
            settings_chkboxes=chkboxes, title=title,
        )

    def _OnWidgetCheckbox(self, label, checked):
        pass

    @property
    def show_full_paths(self):
        return self.GetSettingCheckbox(self.SHOW_FULL_PATHS_LABEL)

    @property
    def show_did(self):
        return self.GetSettingCheckbox(self.SHOW_DID_LABEL)

class SchedulingLinesEditDlg(WidgetDataSelectionsDlg):
    SHOW_DETAILS_LABEL = 'Show detailed queue packets'
    HIDE_EMPTY_ROWS_LABEL = 'Hide always-empty queue bins'
    ENABLE_TOOLTIPS_LABEL = 'Enable tooltips'
    SHOW_DID_LABEL = 'Show DID'
    MINIMIZE_GRID_CELLS_LABEL = 'Minimize grid cells'
    USE_REL_CYCLES_LABEL = 'Use relative cycles for column labels'
    GRID_LINES_NONE = 'None'
    GRID_LINES_WHITE = 'White'
    GRID_LINES_GRAY = 'Gray'
    SHOW_ALL_COL = 0
    REVERSE_BINS_COL = 1
    FOCUS_BINS_COL = 0

    @classmethod
    def _GetGridLineChoices(cls):
        """Returns (label, rgb) pairs in combobox order. 'None' has no color (grid lines hidden)."""
        return [
            (cls.GRID_LINES_NONE, None),
            (cls.GRID_LINES_WHITE, (255, 255, 255)),
            (cls.GRID_LINES_GRAY, (128, 128, 128)),
        ]

    def __init__(
        self, parent, frame, elem_paths, num_samples_before, num_samples_after, show_details, hide_empty_rows, enable_tooltips, show_did,
        initial_captions, minimize_grid_cells, use_rel_cyc_labels, show_grid_lines, grid_line_color=None,
        show_all_overrides=None, reverse_bins_paths=None, focus_bins_overrides=None,
        unfocused_bin_height=SchedulingLinesWidget.DEFAULT_UNFOCUSED_BIN_HEIGHT,
        search_marker_seconds=SearchMarker.DEFAULT_SHOW_SECONDS,
    ):
        self._search_marker_seconds = search_marker_seconds
        self._num_samples_before = num_samples_before
        self._num_samples_after = num_samples_after
        self._unfocused_bin_height = unfocused_bin_height
        self._grid_line_choices = self._GetGridLineChoices()
        self._initial_grid_line_choice = self.__GetGridLineChoiceIndex(show_grid_lines, grid_line_color)
        chkboxes = [
            (self.SHOW_DETAILS_LABEL, show_details),
            (self.HIDE_EMPTY_ROWS_LABEL, hide_empty_rows),
            (self.ENABLE_TOOLTIPS_LABEL, enable_tooltips),
            (self.SHOW_DID_LABEL, show_did),
            (self.MINIMIZE_GRID_CELLS_LABEL, minimize_grid_cells),
            (self.USE_REL_CYCLES_LABEL, use_rel_cyc_labels),
        ]
        WidgetDataSelectionsDlg.__init__(
            self, parent, frame, elem_paths, queues_only=False, settings_chkboxes=chkboxes,
            editable_captions=True, initial_captions=initial_captions,
            dlg_help_text=SCHEDULING_LINES_HELP, checkbox_columns=[
                CheckboxColumn(
                    'Show All', 80, default=not hide_empty_rows, initial_states=show_all_overrides,
                    get_max=frame.simhier.GetCapacityByElemPath, is_known=frame.simhier.IsDataTypeKnown,
                ),
                CheckboxColumn(
                    'Reverse Bins', 100, initial_states={p: True for p in reverse_bins_paths or []},
                    get_max=frame.simhier.GetCapacityByElemPath, is_known=frame.simhier.IsDataTypeKnown,
                ),
            ],
            spin_columns=[
                SpinColumn(
                    'Focus Bins', 90, frame.simhier.GetCapacityByElemPath,
                    initial_values=focus_bins_overrides, is_known=frame.simhier.IsDataTypeKnown,
                ),
            ],
        )
        self.ok_btn.Bind(wx.EVT_BUTTON, self.__OnOk)

    def __GetGridLineChoiceIndex(self, show_grid_lines, grid_line_color):
        if not show_grid_lines:
            return 0
        default_idx = next(i for i, (label, _) in enumerate(self._grid_line_choices) if label == self.GRID_LINES_WHITE)
        if grid_line_color is None:
            return default_idx

        # Colors saved before the combobox existed may not be a preset, so use the closest one
        def Distance(rgb):
            return sum((a - b) ** 2 for a, b in zip(rgb, grid_line_color))
        candidates = [i for i, (_, rgb) in enumerate(self._grid_line_choices) if rgb is not None]
        return min(candidates, key=lambda i: Distance(self._grid_line_choices[i][1]))

    def _BuildSettingsArea(self, sizer):
        # Add num samples spinners first
        assert 1 <= self._num_samples_before <= 200
        info_ticks_before = wx.StaticText(self, label='Num samples before current cycle:')
        self._spin_ticks_before = wx.SpinCtrl(
            self, min=1, max=200, initial=self._num_samples_before,
        )

        assert 1 <= self._num_samples_after <= 200
        info_ticks_after = wx.StaticText(self, label='Num samples after current cycle:')
        self._spin_ticks_after = wx.SpinCtrl(
            self, min=1, max=200, initial=self._num_samples_after,
        )

        gb_sizer = wx.GridBagSizer(vgap=10, hgap=12)
        gb_sizer.Add(info_ticks_before, pos=(0, 0), flag=wx.ALIGN_CENTER_VERTICAL)
        gb_sizer.Add(self._spin_ticks_before, pos=(0, 1), flag=wx.EXPAND)
        gb_sizer.Add(info_ticks_after, pos=(1, 0), flag=wx.ALIGN_CENTER_VERTICAL)
        gb_sizer.Add(self._spin_ticks_after, pos=(1, 1), flag=wx.EXPAND)

        sizer.Add(gb_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)
        sizer.AddSpacer(10)

        # Add parent's checkboxes
        WidgetDataSelectionsDlg._BuildSettingsArea(self, sizer)

        # Add grid line color combobox
        grid_lines_sizer = wx.BoxSizer(wx.HORIZONTAL)
        grid_lines_label = wx.StaticText(self, label='Grid lines:')
        self._grid_lines_combo = wx.ComboBox(
            self, choices=[label for label, _ in self._grid_line_choices], style=wx.CB_READONLY,
        )
        self._grid_lines_combo.SetSelection(self._initial_grid_line_choice)
        grid_lines_sizer.Add(grid_lines_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 12)
        grid_lines_sizer.Add(self._grid_lines_combo, 0)
        sizer.Add(grid_lines_sizer, 0, wx.TOP | wx.LEFT, 10)

        # Add unfocused bin height spinner
        unfocused_height_sizer = wx.BoxSizer(wx.HORIZONTAL)
        unfocused_height_label = wx.StaticText(self, label='Unfocused bin height:')
        self._spin_unfocused_bin_height = wx.SpinCtrl(
            self, min=SchedulingLinesWidget.MIN_UNFOCUSED_BIN_HEIGHT, max=SchedulingLinesWidget.MAX_UNFOCUSED_BIN_HEIGHT,
            initial=self._unfocused_bin_height,
        )
        unfocused_height_sizer.Add(unfocused_height_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 12)
        unfocused_height_sizer.Add(self._spin_unfocused_bin_height, 0)
        sizer.Add(unfocused_height_sizer, 0, wx.TOP | wx.LEFT, 10)

        # Add search marker timeout
        marker_sizer = wx.BoxSizer(wx.HORIZONTAL)
        marker_label = wx.StaticText(self, label='Search marker timeout (seconds):')
        self._marker_seconds_text = wx.TextCtrl(self, value=f'{self._search_marker_seconds:g}', size=(60, -1))
        marker_sizer.Add(marker_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 12)
        marker_sizer.Add(self._marker_seconds_text, 0)
        sizer.Add(marker_sizer, 0, wx.TOP | wx.LEFT, 10)

        # Add edit captions button
        edit_captions_btn = wx.Button(self, label='Edit captions')
        edit_captions_btn.Bind(wx.EVT_BUTTON, self.__OnEditCaptions)
        sizer.Add(edit_captions_btn, 0, wx.TOP | wx.LEFT, 5)

    def __OnEditCaptions(self, evt):
        dlg = CaptionsEditDlg(self, self.GetCustomCaptions())
        if dlg.ShowModal() == wx.ID_OK:
            self._SetCustomCaptions(dlg.GetCustomCaptions())
        dlg.Destroy()

    def _OnWidgetCheckbox(self, label, checked):
        if label == self.HIDE_EMPTY_ROWS_LABEL:
            self._SetCheckboxColumnDefault(self.SHOW_ALL_COL, not checked)

    @property
    def show_all_overrides(self):
        return self.GetCheckboxColumnOverrides(self.SHOW_ALL_COL)

    @property
    def reverse_bins_paths(self):
        return sorted(self.GetCheckboxColumnOverrides(self.REVERSE_BINS_COL))

    @property
    def focus_bins_overrides(self):
        return self.GetSpinColumnOverrides(self.FOCUS_BINS_COL)

    @property
    def unfocused_bin_height(self):
        return self._spin_unfocused_bin_height.GetValue()

    @property
    def search_marker_seconds(self):
        return float(self._marker_seconds_text.GetValue())

    def __OnOk(self, evt):
        self._CommitSpinEdit()
        try:
            seconds = self.search_marker_seconds
            valid = SearchMarker.MIN_SHOW_SECONDS <= seconds <= SearchMarker.MAX_SHOW_SECONDS
        except ValueError:
            valid = False

        if not valid:
            wx.MessageBox(
                f'The search marker timeout must be a number between {SearchMarker.MIN_SHOW_SECONDS:g} '
                f'and {SearchMarker.MAX_SHOW_SECONDS:g} seconds.',
                'Invalid Timeout', wx.OK | wx.ICON_ERROR,
            )
            self._marker_seconds_text.SetFocus()
            return

        num_samples_before = self._spin_ticks_before.GetValue()
        num_samples_after = self._spin_ticks_after.GetValue()
        if num_samples_before + num_samples_after > 250:
            wx.MessageBox(
                'The two sample counts cannot add up to more than 250.',
                'Invalid Sample Count', wx.OK | wx.ICON_ERROR,
            )
            self._spin_ticks_after.SetFocus()
            return

        self.EndModal(wx.ID_OK)

    @property
    def num_samples_before(self):
        return self._spin_ticks_before.GetValue()

    @property
    def num_samples_after(self):
        return self._spin_ticks_after.GetValue()

    @property
    def show_details(self):
        return self.GetSettingCheckbox(self.SHOW_DETAILS_LABEL)

    @property
    def hide_empty_rows(self):
        return self.GetSettingCheckbox(self.HIDE_EMPTY_ROWS_LABEL)

    @property
    def enable_tooltips(self):
        return self.GetSettingCheckbox(self.ENABLE_TOOLTIPS_LABEL)

    @property
    def show_did(self):
        return self.GetSettingCheckbox(self.SHOW_DID_LABEL)

    @property
    def minimize_grid_cells(self):
        return self.GetSettingCheckbox(self.MINIMIZE_GRID_CELLS_LABEL)

    @property
    def use_rel_cyc_labels(self):
        return self.GetSettingCheckbox(self.USE_REL_CYCLES_LABEL)

    @property
    def show_grid_lines(self):
        return self._grid_line_choices[self._grid_lines_combo.GetSelection()][1] is not None

    @property
    def grid_line_color(self):
        """Selected color; when grid lines are hidden, the default (White) color is returned."""
        rgb = self._grid_line_choices[self._grid_lines_combo.GetSelection()][1]
        if rgb is not None:
            return rgb
        return next(rgb for label, rgb in self._grid_line_choices if label == self.GRID_LINES_WHITE)

    def __UpdateButtonStates(self, *args):
        WidgetDataSelectionsDlg.__UpdateButtonStates(self, *args)

SCHEDULING_LINES_HELP = """This widget gives a bird's-eye view of collected data spanning a wide range of cycles.

You can show between 1 and 200 cycles before/after the current cycle, but the total before+after is capped at 250.

The checkboxes are used to toggle the following:

- "Show detailed queue packets"
  * When checked, the data's expanded annotations at the current cycle will be displayed in the far right column.

- "Hide always-empty queue bins"
  * If checked, never-collected bins will be squashed into a bin range e.g. "Fetch Queue[28-31]" will be used if this queue never exceeded size 28 for capacity 32. If unchecked, "Fetch Queue[28]" through "Fetch Queue [31]" will be expanded in the grid and will always be empty.
  * The "Show All" column in the list of selections overrides this setting for an individual element. It is checked (show every bin) when this checkbox is unchecked, and unchecked when this checkbox is checked, until you click it to override the global setting for that element.
  * The "Show All" cell shows "n/a" for elements that are not queues. If it is not known whether an element is a queue (it was never collected or instantiated in the simulator), the cell shows a red "n/a*" (meaning the global setting is used); click it to cycle through checked, unchecked, and back to "n/a*".

- "Reverse Bins" (column in the list of selections, unchecked by default)
  * When checked for an element, its bins are listed in ascending order ("foo[0]", "foo[1]", "foo[2]") instead of the default descending order ("foo[2]", "foo[1]", "foo[0]").
  * Like "Show All", the cell shows "n/a" for non-queues and a red, clickable "n/a*" for elements whose data type is unknown.

- "Focus Bins" (column in the list of selections, defaults to the queue's capacity)
  * Click the cell to edit it. The value ranges from 1 to the queue's capacity. It shows "n/a" for elements that are not queues.
  * If it is not known whether an element is a queue (it was never collected or instantiated in the simulator), the cell shows an editable red "n/a*" instead. Type any whole number of at least 1 (there is no maximum), or leave it as "n/a*" to show all bins.
  * Bins 0 through (Focus Bins - 1) are drawn as regular cells with a color and letter. All other bins are drawn as thin, color-only rows ("Unfocused bin height" sets their height in pixels, 2 to 8, default 4). Consecutive unfocused bins share a range caption; their individual tooltips still work. Rows may be taller when needed to fit the caption.

- "Enable tooltips"
  * When checked, hovering over any colored grid cell will show a tooltip with that data's expanded annotations at that cycle.

- "Show DID"
  * When checked, the DID field (if the collected data had the DID field) will be shown in the detailed packet column as well as the grid cell tooltips.

- "Minimize grid cells"
  * When checked, smaller fonts and smaller padding will be used to render the grid.

- "Use relative cycle labels"
  * When checked, the cycle labels in the grid will be shown relative to the current cycle rather than as absolute cycle numbers.

- "Grid lines" (dropdown: None, White, Gray; defaults to White)
  * Sets the color of the grid lines displayed in the widget, making it easier to distinguish individual cells. Choose "None" to hide the grid lines.

By default, the data captions in the far left column will be the full path e.g. "top.cpu.core0.decode.fetch_queue[3]", but you can edit the caption in this dialog. Replace the "Caption" with "Fetch Queue" to use shorter captions like "Fetch Queue[3]". Let's walk through a full example:

If we have these captions:

    top.cpu.core0.foo.bar[3]
    top.cpu.core0.foo.bar[2]
    top.cpu.core0.foo.bar[1]
    top.cpu.core0.foo.bar[0]

And we want to show this:

    Bar[3]
    Bar[2]
    Bar[1]
    Bar[0]

Then simply change the "<default>" caption to "Bar". If we then want to rename individual bins' captions to something else without affecting the rest of that queue's captions:

    Bar[3]
    Bar[2]
    Fiz
    Buz

You can do that by clicking the "Edit Captions" button and manually entering the bin captions:

    top.cpu.core0.foo.bar[1] -> "Fiz"
    top.cpu.core0.foo.bar[0] -> "Buz"

Finally, there may be use cases where you never want to show one or more specific bins. Sometimes data is collected in a queue, but for a specific layout some of the bins might not make sense. If you want to omit individual bins, open the "Edit Captions" dialog and change their captions like this:

    top.cpu.core0.foo.bar[3] -> "<hide>"
    top.cpu.core0.foo.bar[2] -> "<hide>"

That will leave only this in the widget:

    Fiz
    Buz

To hide or caption several bins at once without knowing the queue's capacity, use a bin range. The range end may be a number or "end" (the last bin):

    top.cpu.core0.foo.bar[2-end] -> "<hide>"
    top.cpu.core0.foo.bar[2-5] -> "<hide>"
    top.cpu.core0.foo.bar[2-end] -> "FooBar"

The last one shows the bins as "FooBar[3]", "FooBar[2]", keeping each bin's index. A caption for a single bin always wins over a range, and if several ranges cover a bin, the one with the highest start index wins.

By default, bins whose data was never collected are not shown (and a path that was never collected at all is shown as a single hatched row). To always show specific bins with their custom caption anyway, append ", <fixed>" to the caption:

    top.cpu.core0.foo.bar[0] -> "P0, <fixed>"
    top.cpu.core0.foo.bar[1] -> "P1, <fixed>"
    top.cpu.core0.foo.bar[2-end] -> "<hide>"

If "top.cpu.core0.foo.bar" was never collected, this shows the "P1" and "P0" rows hatched, with the tooltip "top.cpu.core0.foo.bar not in <database>". Bin ranges can be fixed too (e.g. "[0-3]"), though a range ending in "end" needs the queue to have been collected.
"""
