import wx, yaml, os, sqlite3, tempfile
from viewer.model.dirty_reasons import DirtyReasons
from viewer.gui.dialogs.save_view_file import SaveViewFileDlg
from viewer.gui.dialogs.save_view_choice import SaveViewChoiceDlg, SAVE_AS_AVF, SAVE_AS_DB

LAST_KNOWN_VIEW_TABLE = 'ArgosLastKnownView'

class ViewSettings:
    def __init__(self, read_only=False):
        self._views_dir = os.getcwd()
        self._view_file = None
        self._frame = None
        self._dirty = False
        self._dirty_reasons = set()
        self._read_only = read_only
        self._tick_overridden = False
        self._scheduling_lines_user_settings = {}

        # Undo/redo is a linear history of settings yamls plus a pointer ("_undo_index")
        # into that history representing the currently-applied state. Undo/redo move the
        # pointer without touching the list. Any new edit made while the pointer isn't at
        # the end of the list severs the "future" (redo) entries before appending the new
        # state, e.g. stack A-B-C-D-E with the pointer on B after undoing, followed by an
        # edit, becomes A-B-F. This stack is kept in memory only; it is never written to
        # the view file, the database, or the user settings.
        self._undo_stack = []
        self._undo_index = -1
        self._clean_undo_index = -1
        self._restoring_undo_state = False

    @property
    def read_only(self):
        return self._read_only

    @property
    def tick_overridden(self):
        return self._tick_overridden

    @property
    def view_file(self):
        return self._view_file
    
    @view_file.setter
    def view_file(self, view_file):
        self._view_file = view_file
        if view_file not in (None, ''):
            self._views_dir = os.path.dirname(view_file)

        self.__UpdateTitle()

    @property
    def dirty(self):
        return self._dirty

    def SetDirty(self, dirty=True, reason=None):
        if self._read_only:
            self._dirty = False
            self._dirty_reasons.clear()
            self.__UpdateTitle()
            return

        self._dirty = dirty
        if dirty and reason is not None:
            assert isinstance(reason, DirtyReasons)
            self._dirty_reasons.add(reason)
        elif not dirty:
            self._dirty_reasons.clear()
            self._clean_undo_index = self._undo_index

        if dirty:
            self.__PushUndoState()

        self.__UpdateTitle()

    def CanUndo(self):
        return not self._read_only and self._undo_index > 0

    def CanRedo(self):
        return not self._read_only and self._undo_index < len(self._undo_stack) - 1

    def Undo(self):
        if not self.CanUndo():
            return
        self.__ApplyUndoRedoState(self._undo_index - 1)

    def Redo(self):
        if not self.CanRedo():
            return
        self.__ApplyUndoRedoState(self._undo_index + 1)

    def __PushUndoState(self):
        # Called whenever SetDirty(True) is called. Severs any redo history past the
        # current pointer and appends the latest settings snapshot to the stack.
        if self._read_only or self._restoring_undo_state or self._frame is None:
            return

        try:
            snapshot = yaml.safe_dump(self.__GetViewSettings())
        except Exception:
            return

        if self._undo_index >= 0 and self._undo_stack[self._undo_index] == snapshot:
            return

        del self._undo_stack[self._undo_index + 1:]
        self._undo_stack.append(snapshot)
        self._undo_index = len(self._undo_stack) - 1

    def __ResetUndoStack(self, settings=None):
        # Establishes a fresh undo/redo baseline. Called whenever a new layout is loaded
        # or reset, so undo history never leaks across different loaded layouts.
        #
        # When the caller already has the authoritative settings dict (parsed from a view
        # file or the database), it must be passed in here rather than re-derived from the
        # live widget tree. PostLoad() runs while the frame is still frozen and not yet
        # shown (see Workspace.__DoPostLoad), so freshly-created splitter windows have not
        # been realized on screen yet; querying their sash positions at that point can
        # capture stale/incorrect values that don't match what was actually in the settings
        # we just applied, corrupting the first Undo back to this baseline.
        self._undo_stack = []
        self._undo_index = -1
        self._clean_undo_index = -1

        if self._read_only or self._frame is None:
            return

        try:
            if settings is None:
                settings = self.__GetViewSettings()
            snapshot = yaml.safe_dump(settings)
        except Exception:
            return

        self._undo_stack.append(snapshot)
        self._undo_index = 0

    def __ApplyUndoRedoState(self, index):
        settings = yaml.safe_load(self._undo_stack[index])

        self._restoring_undo_state = True
        try:
            self.__ApplyViewSettings(settings)
            self._undo_index = index
            self.SetDirty(self._undo_index != self._clean_undo_index)
        except Exception as ex:
            print (f"Error restoring undo/redo state: '{ex}'")
        finally:
            self._restoring_undo_state = False

    def PostLoad(self, frame, view_file):
        self._frame = frame
        if view_file:
            self.Load(view_file) # Not dirty
        elif not self.__LoadLastKnownView():
            self.__ResetDefaultViewSettings()

        self._tick_overridden = False
        self.__ApplyUserSettings()
    
    def Load(self, view_file, set_as_current=True):
        if not os.path.isfile(view_file):
            msg = f"Layout file '{view_file}' does not exist"
            dlg = wx.MessageDialog(None, msg, 'Error', wx.OK | wx.ICON_ERROR)
            dlg.ShowModal()
            dlg.Destroy()
            return

        settings = None
        try:
            with open(view_file, 'r') as fin:
                settings = yaml.load(fin, Loader=yaml.FullLoader)
                self.__ApplyViewSettings(settings)
        except Exception as ex:
            print (f"Error loading layout file '{view_file}': '{ex}'")
            self.__ResetDefaultViewSettings()
            set_as_current = False
            settings = None

        self._frame.inspector.RefreshWidgetsOnAllTabs()
        if set_as_current:
            self.view_file = view_file
        if settings is not None:
            self.__ResetUndoStack(settings)
        self.SetDirty(False)

    def __ApplyViewSettings(self, settings):
        db = self._frame.db
        simhier = self._frame.simhier
        dtype_inspector = self._frame.dtype_inspector

        load_errors = []
        self._frame.playback_bar.ValidateViewSettings(settings['PlaybackBar'], db, simhier, dtype_inspector, load_errors)
        self._frame.data_retriever.ValidateViewSettings(settings['DataRetriever'], db, simhier, dtype_inspector, load_errors)
        self._frame.inspector.ValidateViewSettings(settings['Inspector'], db, simhier, dtype_inspector, load_errors)
        self._frame.widget_renderer.ValidateViewSettings(settings['WidgetRenderer'], db, simhier, dtype_inspector, load_errors)

        if load_errors:
            title = 'Error ' if len(load_errors) == 1 else 'Errors '
            title += 'Loading Layout'
            msg = '\n\n-'.join(load_errors)
            wx.MessageBox(msg, title, wx.OK | wx.ICON_ERROR)
            raise RuntimeError(msg)

        self._frame.playback_bar.ApplyViewSettings(settings['PlaybackBar'])
        self._frame.data_retriever.ApplyViewSettings(settings['DataRetriever'])
        self._frame.inspector.ApplyViewSettings(settings['Inspector'])
        self._frame.widget_renderer.ApplyViewSettings(settings['WidgetRenderer'])
        self._frame.inspector.RefreshWidgetsOnAllTabs()

    def __GetViewSettings(self):
        return {
            'PlaybackBar': self._frame.playback_bar.GetCurrentViewSettings(),
            'DataRetriever': self._frame.data_retriever.GetCurrentViewSettings(),
            'Inspector': self._frame.inspector.GetCurrentViewSettings(),
            'WidgetRenderer': self._frame.widget_renderer.GetCurrentViewSettings()
        }

    def __LoadLastKnownView(self):
        try:
            cursor = self._frame.db.cursor()
            cursor.execute('SELECT ViewYaml FROM {} WHERE Id = 1'.format(LAST_KNOWN_VIEW_TABLE))
            row = cursor.fetchone()
            if row is None:
                return False

            settings = yaml.safe_load(row[0])
            self.__ApplyViewSettings(settings)
            self.view_file = None
            self.__ResetUndoStack(settings)
            self.SetDirty(False)
            return True
        except Exception as ex:
            return False

    def __SaveViewToDatabase(self):
        if self._read_only:
            return

        settings_yaml = yaml.safe_dump(self.__GetViewSettings())
        with tempfile.NamedTemporaryFile(mode='w', suffix='.alf', prefix='argos_view_',
                                         dir=tempfile.gettempdir(), delete=False) as fout:
            fout.write(settings_yaml)

        cursor = self._frame.db.cursor()
        cursor.execute('CREATE TABLE IF NOT EXISTS {} ('
                       'Id INTEGER PRIMARY KEY CHECK (Id = 1), '
                       'ViewYaml TEXT NOT NULL)'.format(LAST_KNOWN_VIEW_TABLE))
        cursor.execute('INSERT OR REPLACE INTO {} (Id, ViewYaml) VALUES (1, ?)'
                       .format(LAST_KNOWN_VIEW_TABLE), (settings_yaml,))
        self._frame.db.commit()

    def __SaveViewChoice(self):
        dlg = SaveViewChoiceDlg()
        result = dlg.ShowModal()
        dlg.Destroy()
        return result

    def CreateNewView(self):
        if self._read_only:
            self.__ResetDefaultViewSettings()
            return

        if self._dirty:
            if self.view_file:
                result = self.__AskToSaveChangesToCurrentView("Save changes to '{}'?".format(os.path.basename(self.view_file)))
                if result == wx.ID_CANCEL:
                    return

                if result == wx.ID_YES:
                    self.SaveView(prompt_if_dirty=False)

                self.__ResetDefaultViewSettings()
            else:
                result = self.__AskToSaveChangesToCurrentView("Save current layout to new file before creating a new layout?")
                if result == wx.ID_CANCEL:
                    return

                if result == wx.ID_YES:
                    view_file = self.__GetViewFileForSave()
                    if view_file is None:
                        return
                    
                    self.view_file = view_file
                    self.SetDirty(True)
                    self.SaveView(prompt_if_dirty=False)

                self.__ResetDefaultViewSettings()
        else:
            self.__ResetDefaultViewSettings()

    def OpenView(self):
        view_file = self.__GetViewFileForOpen()
        if view_file is None:
            return

        def DoLoad(view_settings, view_file):
            try:
                view_settings.Load(view_file)
            finally:
                wx.EndBusyCursor()

        if isinstance(self.view_file, str) and os.path.abspath(view_file) == os.path.abspath(self.view_file):
            msg = f"Layout file '{os.path.basename(view_file)}' is already open in Argos"
            dlg = wx.MessageDialog(None, msg, 'Error', wx.OK | wx.ICON_ERROR)
            dlg.ShowModal()
            dlg.Destroy()
            return
        
        if self._dirty and not self._read_only:
            if self.view_file:
                msg = "Save changes to '{}' before opening '{}'?"
                msg = msg.format(os.path.basename(self.view_file), os.path.basename(view_file))
                result = self.__AskToSaveChangesToCurrentView(msg)
                if result == wx.ID_CANCEL:
                    return

                if result == wx.ID_YES:
                    self.SaveView(prompt_if_dirty=False)

                wx.BeginBusyCursor()
                wx.CallAfter(DoLoad, self, view_file)
            else:
                msg = "Save current view to new file before opening '{}'?"
                msg = msg.format(os.path.basename(view_file))
                result = self.__AskToSaveChangesToCurrentView(msg)
                if result == wx.ID_CANCEL:
                    return

                if result == wx.ID_YES:
                    save_file = self.__GetViewFileForSave()
                    if save_file is None:
                        return

                    self.view_file = save_file
                    self.SetDirty(True)
                    self.SaveView(prompt_if_dirty=False)

                wx.BeginBusyCursor()
                wx.CallAfter(DoLoad, self, view_file)
        else:
            wx.BeginBusyCursor()
            wx.CallAfter(DoLoad, self, view_file)

    def SaveView(self, prompt_if_dirty=True):
        if self._read_only:
            return True

        self.SaveUserSettings()

        if not self._dirty:
            return True

        if self.view_file is None and prompt_if_dirty:
            # Ask the user if they want to save the view to a new file
            dlg = SaveViewFileDlg(prompt="Save current Argos layout to a new file?", reasons=self._dirty_reasons)
        elif self.view_file is not None and prompt_if_dirty:
            dlg = SaveViewFileDlg(prompt="Save changes to '{}'?".format(os.path.basename(self.view_file)), reasons=self._dirty_reasons)
        else:
            dlg = None
            result = wx.ID_YES

        if dlg:
            result = dlg.ShowModal()
            dlg.Destroy()

        if result == wx.ID_CANCEL:
            return False

        if result == wx.ID_YES:
            view_file = self.view_file
            if not view_file:
                assert prompt_if_dirty
                with wx.FileDialog(None, "Save Argos Layout", wildcard="ALF files (*.alf)|*.alf|All files (*.*)|*.*",
                                   style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT, defaultDir=self._views_dir) as dlg:
                    if dlg.ShowModal() == wx.ID_OK:
                        path = dlg.GetPath()
                        if not path.endswith('.alf'):
                            path += '.alf'

                        view_file = path

            # Do not close Argos if the user cancels the save dialog
            if not view_file:
                return False

        self.__WriteViewSettings(view_file)
        self.view_file = view_file
        self.SetDirty(False)
        return True

    def OnFrameClosing(self):
        # Returns True if Argos can be closed after calling this method.
        self.SaveUserSettings()

        if self._read_only:
            return True

        if self.view_file is None:
            if not self._dirty:
                return True

            result = self.__SaveViewChoice()
            if result == wx.ID_CANCEL:
                return False

            if result == SAVE_AS_AVF:
                return self.SaveView()

            if result == SAVE_AS_DB:
                self.__SaveViewToDatabase()
                self.SetDirty(False)

            return True

        # A named AVF is in use. Offer to save changes back to it.
        if self._dirty:
            result = self.__AskToSaveChangesToCurrentView("Save changes to '{}'?".format(os.path.basename(self.view_file)))
            if result == wx.ID_CANCEL:
                return False

            if result == wx.ID_YES:
                if not self.SaveView(prompt_if_dirty=False):
                    return False

        return True

    def __WriteViewSettings(self, view_file):
        if self._read_only:
            return

        settings = self.__GetViewSettings()

        settings_dir = os.path.dirname(view_file)
        if settings_dir and not os.path.exists(settings_dir):
            os.makedirs(settings_dir)

        with open(view_file, 'w') as fout:
            yaml.dump(settings, fout)

    def __UpdateTitle(self):
        view_file = self.view_file
        dirty = self._dirty and not self._read_only

        if view_file is None:
            view_file = 'unnamed'

        title = 'Argos Viewer: %s' % os.path.basename(view_file)
        if dirty:
            title += '*'

        self._frame.SetTitle(title)

    def SaveUserSettings(self):
        settings_dir = os.path.expanduser('~/.argos')
        if not os.path.exists(settings_dir):
            os.makedirs(settings_dir)
        
        settings_file = os.path.join(settings_dir, 'user_settings.yaml')

        settings = {
            'PlaybackBar': self._frame.playback_bar.GetCurrentUserSettings(),
            'DataRetriever': self._frame.data_retriever.GetCurrentUserSettings(),
            'Inspector': self._frame.inspector.GetCurrentUserSettings(),
            'WidgetRenderer': self._frame.widget_renderer.GetCurrentUserSettings(),
            'Frame': self._frame.GetCurrentUserSettings(),
            'SchedulingLinesWidget': self.__GetSchedulingLinesWidgetUserSettings()
        }

        with open(settings_file, 'w') as fout:
            yaml.dump(settings, fout)

    def __ApplyUserSettings(self):
        settings_dir = os.path.expanduser('~/.argos')
        if not os.path.exists(settings_dir):
            return
        
        settings_file = os.path.join(settings_dir, 'user_settings.yaml')
        if not os.path.exists(settings_file):
            return
        
        # Delete the user settings file on any exception. This typically happens
        # when the simulation hierarchy changes from one DB to the next. We don't
        # have a good way to partially apply the settings, so we just delete the
        # settings file and start over.
        try:
            with open(settings_file, 'r') as fin:
                settings = yaml.load(fin, Loader=yaml.FullLoader)
                self._frame.playback_bar.ApplyUserSettings(settings['PlaybackBar'])
                self._frame.data_retriever.ApplyUserSettings(settings['DataRetriever'])
                self._frame.inspector.ApplyUserSettings(settings['Inspector'])
                self._frame.widget_renderer.ApplyUserSettings(settings['WidgetRenderer'])
                # Not in settings files written by older versions, so don't require it.
                self._frame.ApplyUserSettings(settings.get('Frame', {}))
                self.__ApplySchedulingLinesWidgetUserSettings(settings.get('SchedulingLinesWidget', {}))
                self._tick_overridden = True
        except Exception as ex:
            print (f"Error loading user settings. Deleting settings file. Error: '{ex}'")
            os.remove(settings_file)
            self.__ResetDefaultViewSettings()

    def __GetSchedulingLinesWidgetUserSettings(self):
        # Gather user settings from all currently visible SchedulingLinesWidget instances
        # We only need to store the settings once since they apply globally to the widget type
        canvas_grid = self._frame.inspector.GetCanvasGrid(0)
        if not canvas_grid:
            return {}

        for container in canvas_grid.GetWidgetContainers():
            widget = container.GetWidget()
            if widget and hasattr(widget, 'GetCurrentUserSettings'):
                from viewer.gui.widgets.scheduling_lines import SchedulingLinesWidget
                if isinstance(widget, SchedulingLinesWidget):
                    return widget.GetCurrentUserSettings()

        return {}

    def __ApplySchedulingLinesWidgetUserSettings(self, settings):
        # Store the settings globally so they can be applied to new SchedulingLinesWidgets
        self._scheduling_lines_user_settings = settings

    def GetSchedulingLinesWidgetUserSettings(self):
        # This can be called by SchedulingLinesWidget instances to get the saved user settings
        return getattr(self, '_scheduling_lines_user_settings', {})

    def __AskToSaveChangesToCurrentView(self, prompt):
        dlg = SaveViewFileDlg(prompt=prompt, reasons=self._dirty_reasons)
        result = dlg.ShowModal()
        dlg.Destroy()
        return result
    
    def __ResetDefaultViewSettings(self):
        self._frame.playback_bar.ResetToDefaultViewSettings(False)
        self._frame.data_retriever.ResetToDefaultViewSettings(False)
        self._frame.inspector.ResetToDefaultViewSettings(False)
        self._frame.widget_renderer.ResetToDefaultViewSettings(False)
        self._frame.inspector.RefreshWidgetsOnAllTabs()

        self.view_file = None
        self.__ResetUndoStack()
        self.SetDirty(False)

    def __GetViewFileForOpen(self):
        with wx.FileDialog(self._frame, "Open file", defaultDir=self._views_dir, 
                    wildcard="ALF files (*.alf)|*.alf|All files (*.*)|*.*",
                    style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                return dlg.GetPath()
            else:
                return None
            
    def __GetViewFileForSave(self):
        with wx.FileDialog(None, "Save Argos Layout", wildcard="ALF files (*.alf)|*.alf|All files (*.*)|*.*",
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT, defaultDir=self._views_dir) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                path = dlg.GetPath()
                if not path.endswith('.alf'):
                    path += '.alf'

                return path
