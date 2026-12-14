import wx
from functools import partial

class ClockPopup(wx.ComboPopup):
    def __init__(self, choices, selection_callback):
        super(ClockPopup, self).__init__()
        self.choices = choices
        self.selection_callback = selection_callback
        self.list_box = None

    def Init(self):
        self.list_box = None

    def Create(self, parent):
        self.list_box = wx.ListBox(parent, choices=self.choices, style=wx.LB_SINGLE)
        self.list_box.Bind(wx.EVT_LISTBOX, self.__OnSelection)
        return True

    def GetControl(self):
        return self.list_box

    def GetStringValue(self):
        selection = self.list_box.GetSelection()
        return self.list_box.GetString(selection) if selection != wx.NOT_FOUND else ''

    def SetStringValue(self, value):
        selection = self.list_box.FindString(value)
        if selection != wx.NOT_FOUND:
            self.list_box.SetSelection(selection)

    def __OnSelection(self, event):
        self.GetComboCtrl().SetValue(self.GetStringValue())
        self.GetComboCtrl().HidePopup()
        self.selection_callback()


class PlaybackBar(wx.Panel):
    def __init__(self, frame):
        super(PlaybackBar, self).__init__(frame, size=(frame.GetSize().width, -1))
        self.SetBackgroundColour('light gray')
        widget_renderer = self.frame.widget_renderer

        cursor = frame.db.cursor()
        cursor.execute('SELECT Name,Period FROM Clocks')
        self.clock_periods = {r[0]:r[1] for r in cursor.fetchall()}
        clk_names = list(self.clock_periods.keys())
        clk_names.sort()
        assert clk_names

        if len(clk_names) == 1:
            self._selected_clock = clk_names[0]
        else:
            self._selected_clock = '<any clk edge>'
            clk_names.insert(0, '<any clk edge>')

        self.clock_combobox = wx.ComboCtrl(self, value=self._selected_clock, style=wx.CB_READONLY)
        clock_popup = ClockPopup(clk_names, self.__OnClockSelected)
        self.clock_combobox.SetPopupControl(clock_popup)
        self.clock_combobox.SetPopupMaxHeight(10 * self.clock_combobox.GetCharHeight() + 8)
        text_dc = wx.ClientDC(self.clock_combobox)
        text_dc.SetFont(self.clock_combobox.GetFont())
        choice_width = max(text_dc.GetTextExtent(choice)[0] for choice in clk_names)
        self.clock_combobox.SetMinSize((choice_width + 40, -1))
        self.current_cyc_text = wx.StaticText(self, label='cycle:{}'.format(widget_renderer.tick))
        font = self.current_cyc_text.GetFont()
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        self.current_cyc_text.SetFont(font)
        self.current_tick_text = wx.StaticText(self, label='tick:{}'.format(widget_renderer.tick))
        self.__UpdateTimeLabels(widget_renderer.tick)

        # Make the cycle/tick look like a hyperlink (not clickable; purely cosmetic)
        self.current_cyc_text.SetForegroundColour(wx.BLUE)
        self.current_tick_text.SetForegroundColour(wx.BLUE)

        # Lets the user type an exact tick/cycle to jump to.
        self.time_value_ctrl = wx.TextCtrl(self, value=str(widget_renderer.tick), style=wx.TE_PROCESS_ENTER)
        text_dc = wx.ClientDC(self.time_value_ctrl)
        text_dc.SetFont(self.time_value_ctrl.GetFont())
        max_tick_width = text_dc.GetTextExtent(str(widget_renderer.end_tick))[0]
        self.time_value_ctrl.SetMinSize((max_tick_width + 20, -1))
        self.go_to_tick_button = frame.CreateTrackedButton(self, label='Go to tick')
        self.go_to_cycle_button = frame.CreateTrackedButton(self, label='Go to cycle')
        self.time_value_ctrl.Bind(wx.EVT_TEXT, self.__OnTimeValueChanged)
        self.time_value_ctrl.Bind(wx.EVT_TEXT_ENTER, self.__OnGoToTick)
        self.go_to_tick_button.Bind(wx.EVT_BUTTON, self.__OnGoToTick)
        self.go_to_cycle_button.Bind(wx.EVT_BUTTON, self.__OnGoToCycle)
        self.__UpdateGoToTimeButtons()

        self.minus_30_button = frame.CreateTrackedButton(self, label='-30')
        self.minus_10_button = frame.CreateTrackedButton(self, label='-10')
        self.minus_3_button = frame.CreateTrackedButton(self, label='-3')
        self.minus_1_button = frame.CreateTrackedButton(self, label='-1')
        self.plus_1_button = frame.CreateTrackedButton(self, label='+1')
        self.plus_3_button = frame.CreateTrackedButton(self, label='+3')
        self.plus_10_button = frame.CreateTrackedButton(self, label='+10')
        self.plus_30_button = frame.CreateTrackedButton(self, label='+30')

        self.cyc_slider = wx.Slider(self, minValue=widget_renderer.start_tick, maxValue=widget_renderer.end_tick, style=wx.SL_HORIZONTAL)

        self.minus_30_button.Bind(wx.EVT_BUTTON, partial(self.__OnStep, step=-30))
        self.minus_10_button.Bind(wx.EVT_BUTTON, partial(self.__OnStep, step=-10))
        self.minus_3_button.Bind(wx.EVT_BUTTON, partial(self.__OnStep, step=-3))
        self.minus_1_button.Bind(wx.EVT_BUTTON, partial(self.__OnStep, step=-1))
        self.plus_1_button.Bind(wx.EVT_BUTTON, partial(self.__OnStep, step=1))
        self.plus_3_button.Bind(wx.EVT_BUTTON, partial(self.__OnStep, step=3))
        self.plus_10_button.Bind(wx.EVT_BUTTON, partial(self.__OnStep, step=10))
        self.plus_30_button.Bind(wx.EVT_BUTTON, partial(self.__OnStep, step=30))

        self.cyc_slider.Bind(wx.EVT_SCROLL_THUMBTRACK, self.__OnCycSliderTrack)
        self.cyc_slider.Bind(wx.EVT_SCROLL_CHANGED, self.__OnCycSliderChanged)

        # EVT_SCROLL_CHANGED is not generated by the native slider on macOS, but THUMBRELEASE is.
        self.cyc_slider.Bind(wx.EVT_SCROLL_THUMBRELEASE, self.__OnCycSliderChanged)

        self.cyc_start_text = wx.StaticText(self, label='start-tick:{}'.format(widget_renderer.start_tick))
        self.cyc_start_text.SetForegroundColour(wx.BLUE)
        self.cyc_start_text.Bind(wx.EVT_LEFT_DOWN, self.__OnCycStart)

        self.cyc_end_text = wx.StaticText(self, label='end-tick:{}'.format(widget_renderer.end_tick))
        self.cyc_end_text.SetForegroundColour(wx.BLUE)
        self.cyc_end_text.Bind(wx.EVT_LEFT_DOWN, self.__OnCycEnd)

        curticks = wx.BoxSizer(wx.VERTICAL)
        curticks.Add(self.current_cyc_text, 1, wx.EXPAND)
        curticks.Add(self.current_tick_text, 1, wx.EXPAND)

        row1 = wx.BoxSizer(wx.HORIZONTAL)
        row1.Add(self.clock_combobox, 0, wx.EXPAND)
        row1.Add(curticks, 0, wx.EXPAND)
        row1.AddStretchSpacer(1)

        nav_sizer = wx.BoxSizer(wx.HORIZONTAL)
        nav_sizer.Add(self.minus_30_button, 0, wx.ALIGN_CENTER_VERTICAL)
        nav_sizer.Add(self.minus_10_button, 0, wx.ALIGN_CENTER_VERTICAL)
        nav_sizer.Add(self.minus_3_button, 0, wx.ALIGN_CENTER_VERTICAL)
        nav_sizer.Add(self.minus_1_button, 0, wx.ALIGN_CENTER_VERTICAL)
        nav_sizer.Add(self.plus_1_button, 0, wx.ALIGN_CENTER_VERTICAL)
        nav_sizer.Add(self.plus_3_button, 0, wx.ALIGN_CENTER_VERTICAL)
        nav_sizer.Add(self.plus_10_button, 0, wx.ALIGN_CENTER_VERTICAL)
        nav_sizer.Add(self.plus_30_button, 0, wx.ALIGN_CENTER_VERTICAL)
        row1.Add(nav_sizer)
        row1.AddStretchSpacer(1)

        go_to_time_sizer = wx.BoxSizer(wx.HORIZONTAL)
        go_to_time_sizer.Add(self.time_value_ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 3)
        go_to_time_sizer.Add(self.go_to_tick_button, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 3)
        go_to_time_sizer.Add(self.go_to_cycle_button, 0, wx.ALIGN_CENTER_VERTICAL)
        row1.Add(go_to_time_sizer, 0, wx.ALIGN_CENTER_VERTICAL)

        row2 = wx.BoxSizer(wx.HORIZONTAL)
        row2.Add(self.cyc_start_text, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 2)
        slider_sizer = wx.BoxSizer(wx.HORIZONTAL)
        slider_sizer.Add(self.cyc_slider, 1, wx.ALIGN_CENTER_VERTICAL)
        row2.Add(slider_sizer, 1, wx.EXPAND)
        row2.Add(self.cyc_end_text, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 2)

        rows = wx.BoxSizer(wx.VERTICAL)
        rows.Add(row1, 0, wx.EXPAND | wx.TOP, 2)
        rows.Add(wx.StaticLine(self, wx.ID_ANY, style=wx.VERTICAL), 0, wx.EXPAND | wx.TOP | wx.BOTTOM, 4)
        rows.Add(row2, 0, wx.EXPAND)

        self.SetSizer(rows)
        self.Fit()
        self.SetAutoLayout(True)

    def SyncControls(self, tick):
        self.cyc_slider.SetValue(tick)
        self.__UpdateTimeLabels(tick)

    def __UpdateTimeLabels(self, tick):
        selected_clock = self.clock_combobox.GetValue()
        period = self.clock_periods.get(selected_clock)
        if period:
            self.current_cyc_text.SetLabel('cycle:{}'.format(int(tick) // int(period)))
            self.current_tick_text.Show()
        else:
            self.current_cyc_text.SetLabel('tick:{}'.format(tick))
            self.current_tick_text.Hide()
        self.current_tick_text.SetLabel('tick:{}'.format(tick))
        self.Layout()

    def GetCurrentCycle(self):
        if self.clock_combobox.GetValue() == '<any clk edge>':
            raise ValueError('A clock must be selected to get the current cycle')
        return int(self.current_cyc_text.GetLabel().split(':', 1)[1])

    def __UpdateRangeLabels(self):
        period = self.clock_periods.get(self.clock_combobox.GetValue())
        if period:
            label_prefix = 'cycle'
            start_value = int(self.frame.widget_renderer.start_tick) // int(period)
            end_value = int(self.frame.widget_renderer.end_tick) // int(period)
        else:
            label_prefix = 'tick'
            start_value = self.frame.widget_renderer.start_tick
            end_value = self.frame.widget_renderer.end_tick
        self.cyc_start_text.SetLabel('start-{}:{}'.format(label_prefix, start_value))
        self.cyc_end_text.SetLabel('end-{}:{}'.format(label_prefix, end_value))

    def __OnClockSelected(self):
        selected_clock = self.clock_combobox.GetValue()
        if selected_clock == '<any clk edge>' and self.frame.inspector.HasSchedulingLinesWidget():
            wx.MessageBox('Scheduling Lines widget requires a chosen clock', 'Error', wx.OK | wx.ICON_ERROR)
            self.clock_combobox.SetValue(self._selected_clock)
            return

        self._selected_clock = selected_clock
        widget_renderer = self.frame.widget_renderer
        current_tick = widget_renderer.tick
        period = self.clock_periods.get(selected_clock)
        if period:
            period = int(period)
            lower_edge, remainder = divmod(int(current_tick), period)
            if remainder * 2 >= period:
                lower_edge += 1
            current_tick = lower_edge * period
        self.__UpdateRangeLabels()
        self.__UpdateGoToTimeButtons()
        widget_renderer.GoToTick(current_tick)

    def GetCurrentViewSettings(self):
        settings = {}
        settings['selected_clock'] = self.clock_combobox.GetValue()
        return settings

    def ValidateViewSettings(self, settings, db, simhier, dtype_inspector, load_errors):
        selected_clk = settings.get('selected_clock')
        if isinstance(selected_clk, str) and selected_clk != '<any clk edge>':
            cursor = db.cursor()
            cmd = f"SELECT COUNT(*) FROM Clocks WHERE Name='{selected_clk}'"
            cursor.execute(cmd)
            valid_clk = len(cursor.fetchall()) == 1
            if not valid_clk:
                err = f"Selected clock is not found in the database: {selected_clk}"
                load_errors.append(err)

    def ApplyViewSettings(self, settings, update_widgets=True):
        if len(self.clock_periods) > 1:
            selected_clock = settings['selected_clock']
            self.clock_combobox.SetValue(selected_clock)
            self._selected_clock = selected_clock
        else:
            selected_clock = self._selected_clock

        widget_renderer = self.frame.widget_renderer
        current_tick = widget_renderer.tick
        period = self.clock_periods.get(selected_clock)
        if period:
            period = int(period)
            lower_edge, remainder = divmod(int(current_tick), period)
            if remainder * 2 >= period:
                lower_edge += 1
            current_tick = lower_edge * period
        self.__UpdateRangeLabels()
        self.__UpdateGoToTimeButtons()
        widget_renderer.GoToTick(current_tick, update_widgets)

    def GetCurrentUserSettings(self):
        settings = {}
        settings['current_tick'] = self.cyc_slider.GetValue()
        return settings
    
    def ApplyUserSettings(self, settings, update_widgets=True):
        current_tick = settings['current_tick']
        widget_renderer = self.frame.widget_renderer
        widget_renderer.GoToTick(current_tick, update_widgets)

    def ResetToDefaultViewSettings(self, update_widgets=True):
        widget_renderer = self.frame.widget_renderer
        current_tick = widget_renderer.start_tick
        self.ApplyUserSettings({'current_tick': current_tick}, False)
        self.ApplyViewSettings({'selected_clock': '<any clk edge>'}, update_widgets)

    def __OnStep(self, event, step):
        widget_renderer = self.frame.widget_renderer
        cur_tick = widget_renderer.tick
        period = self.clock_periods.get(self.clock_combobox.GetValue())
        if period:
            # snap to the clock's cycle grid before stepping, matching v2 semantics
            cur_cycle = cur_tick // int(period)
            widget_renderer.GoToTick((cur_cycle + step) * int(period))
        else:
            widget_renderer.GoToTick(cur_tick + step)

    def __OnCycSliderTrack(self, event):
        # Live label preview while dragging; widgets are only refreshed on release.
        self.__UpdateTimeLabels(self.cyc_slider.GetValue())

    def __OnCycSliderChanged(self, event):
        widget_renderer = self.frame.widget_renderer
        tick = self.cyc_slider.GetValue()

        # Linux fires both THUMBRELEASE and CHANGED for one drag, so skip the redundant second one.
        if tick != widget_renderer.tick:
            widget_renderer.GoToTick(tick)

    def __OnCycStart(self, event):
        widget_renderer = self.frame.widget_renderer
        widget_renderer.GoToStart()

    def __OnCycEnd(self, event):
        widget_renderer = self.frame.widget_renderer
        widget_renderer.GoToEnd()

    def __GetTickRange(self):
        widget_renderer = self.frame.widget_renderer
        return int(widget_renderer.start_tick), int(widget_renderer.end_tick)

    def __GetCycleRange(self):
        # None means no clock is selected, so cycles aren't a meaningful unit right now.
        period = self.clock_periods.get(self.clock_combobox.GetValue())
        if not period:
            return None

        widget_renderer = self.frame.widget_renderer
        period = int(period)
        return int(widget_renderer.start_tick) // period, int(widget_renderer.end_tick) // period

    def __OnTimeValueChanged(self, event):
        # Strip out anything the user typed/pasted that isn't a digit, keeping the cursor in place.
        value = self.time_value_ctrl.GetValue()
        digits_only = ''.join(c for c in value if c.isdigit())
        if digits_only != value:
            insertion_point = self.time_value_ctrl.GetInsertionPoint()
            removed_before = sum(1 for c in value[:insertion_point] if not c.isdigit())
            self.time_value_ctrl.ChangeValue(digits_only)
            self.time_value_ctrl.SetInsertionPoint(insertion_point - removed_before)

        self.__UpdateGoToTimeButtons()

    def __UpdateGoToTimeButtons(self):
        text = self.time_value_ctrl.GetValue().strip()
        self.__UpdateGoToButton(self.go_to_tick_button, 'tick', text, self.__GetTickRange())
        self.__UpdateGoToButton(self.go_to_cycle_button, 'cycle', text, self.__GetCycleRange())

    def __UpdateGoToButton(self, button, unit, text, value_range):
        if value_range is None:
            button.Enable(False)
            button.SetForegroundColour(wx.RED)
            button.SetToolTip('Select a clock to go to a cycle.')
            return

        min_value, max_value = value_range
        valid = text.isdigit() and min_value <= int(text) <= max_value
        button.Enable(valid)
        button.SetForegroundColour(wx.NullColour if valid else wx.RED)
        if valid:
            button.UnsetToolTip()
        else:
            button.SetToolTip('Enter a {} between {} and {}.'.format(unit, min_value, max_value))

    def __OnGoToTick(self, event):
        if not self.go_to_tick_button.IsEnabled():
            return

        value = int(self.time_value_ctrl.GetValue().strip())
        self.frame.widget_renderer.GoToTick(value)

    def __OnGoToCycle(self, event):
        if not self.go_to_cycle_button.IsEnabled():
            return

        period = int(self.clock_periods[self.clock_combobox.GetValue()])
        value = int(self.time_value_ctrl.GetValue().strip())
        self.frame.widget_renderer.GoToTick(value * period)

    @property
    def frame(self):
        return self.GetParent()
