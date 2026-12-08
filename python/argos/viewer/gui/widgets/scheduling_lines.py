import wx, copy, re, os
from collections import OrderedDict
from viewer.gui.copy_path_menu import ShowCopyPathMenu
from viewer.gui.search_menu import ShowSearchMenu, ShowDisabledSearchMenu
from viewer.gui.widgets.grid import Grid
from viewer.gui.search_marker import SearchMarker

class SchedulingLinesWidget(wx.Panel):
    DEFAULT_TICKS_BEFORE = 10
    DEFAULT_TICKS_AFTER = 10
    DEFAULT_SHOW_DETAILS = True
    DEFAULT_HIDE_EMPTY_ROWS = True
    DEFAULT_ENABLE_TOOLTIPS = True
    DEFAULT_SHOW_DID = False
    DEFAULT_MINIMIZE_GRID_CELLS = False
    DEFAULT_USE_REL_CYC_LABELS = False
    DEFAULT_SHOW_GRID_LINES = False

    @staticmethod
    def GetDefaultGridLineColor():
        """Returns the system default grid line color."""
        sys_color = wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNFACE)
        return (sys_color.red, sys_color.green, sys_color.blue)
    
    DEFAULT_GRID_LINE_COLOR = None  # Will be computed dynamically

    # Extra blank row appended below the real data rows, inside the grid's own
    # scrollable area. Its height is this value plus the horizontal scrollbar's
    # height (see __RasterizeAllCells). Some platforms/themes intercept mouse-motion events near
    # the bottom edge of a grid that needs horizontal (but not vertical)
    # scrolling, in order to reveal a horizontal scrollbar on hover; that
    # interception can otherwise swallow the hover events needed to show
    # tooltips over the last row of data. A sizer-level spacer placed outside
    # the grid does not help since it does not affect the grid's own bottom
    # edge. Keeping this buffer inside the grid guarantees real separation
    # regardless of whether the grid also happens to need vertical scrolling.
    TOOLTIP_ROW_SPACER_HEIGHT = 5

    # Height range of the thin, color-only rows used for bins beyond an element's focus bins
    DEFAULT_UNFOCUSED_BIN_HEIGHT = 4
    MIN_UNFOCUSED_BIN_HEIGHT = 2
    MAX_UNFOCUSED_BIN_HEIGHT = 8

    def __init__(self, parent, frame, elem_paths=None, num_samples_before=DEFAULT_TICKS_BEFORE, num_samples_after=DEFAULT_TICKS_AFTER,
                 show_details=DEFAULT_SHOW_DETAILS, hide_empty_rows=DEFAULT_HIDE_EMPTY_ROWS, enable_tooltips=DEFAULT_ENABLE_TOOLTIPS,
                 show_did=DEFAULT_SHOW_DID, minimize_grid_cells=DEFAULT_MINIMIZE_GRID_CELLS,
                 use_rel_cyc_labels=DEFAULT_USE_REL_CYC_LABELS, show_grid_lines=DEFAULT_SHOW_GRID_LINES,
                 grid_line_color=None, show_all_overrides=None, reverse_bins_paths=None, focus_bins_overrides=None,
                 unfocused_bin_height=DEFAULT_UNFOCUSED_BIN_HEIGHT):
        super().__init__(parent)
        self.frame = frame
        self.num_samples_before = num_samples_before
        self.num_samples_after = num_samples_after
        self.show_detailed_queue_packets = show_details
        self.hide_empty_rows = hide_empty_rows
        # Per-element overrides of hide_empty_rows: elem_path -> True to show all
        # bins, False to hide never-filled bins. Elements not listed follow the global setting.
        self.show_all_overrides = dict(show_all_overrides or {})
        # Elements whose bins are listed in ascending order instead of the default descending order
        self.reverse_bins_paths = sorted(reverse_bins_paths or [])
        # Per-element number of focus bins (1 to the queue's capacity). Elements not listed
        # use the queue's capacity.
        self.focus_bins_overrides = dict(focus_bins_overrides or {})
        self.unfocused_bin_height = unfocused_bin_height
        self._non_focus_rows = set()
        self.enable_tooltips = enable_tooltips
        self.show_did = show_did
        self.minimize_grid_cells = minimize_grid_cells
        self.use_rel_cyc_labels = use_rel_cyc_labels
        self.show_grid_lines = show_grid_lines
        
        # Use system default if no color provided
        if grid_line_color is None:
            grid_line_color = self.GetDefaultGridLineColor()
        self.grid_line_color = tuple(grid_line_color) if grid_line_color else self.GetDefaultGridLineColor()

        self.caption_mgr = CaptionManager(frame.simhier)
        self.tracked_annos = {}
        self.grid = None
        self._prev_current_cycle_col = None
        self._detailed_pkt_tooltips = {}

        # Original (width, side) of cells given a search-match border, to put back on the next refresh.
        self._search_cell_borders = {}
        self.rasterizers = {}
        self.scalar_row_by_elem_path = {}
        self.scalar_elem_paths = set(frame.simhier.GetScalarStatsElemPaths()) | set(frame.simhier.GetScalarStructsElemPaths())

        cursor = frame.db.cursor()
        cmd = 'SELECT CID,MaxSize FROM QueueMaxSizes'

        cursor.execute(cmd)
        self.queue_max_sizes_by_collection_id = {}
        for collection_id,max_size in cursor.fetchall():
            self.queue_max_sizes_by_collection_id[collection_id] = max_size

        # Scalars are single-value collectables, not queue bins. They still have
        # a collection ID and should be treated as having data for display purposes,
        # even though they do not participate in queue-capacity logic.
        for elem_path in self.scalar_elem_paths:
            collection_id = frame.simhier.GetCollectionID(elem_path)
            if collection_id is not None:
                self.queue_max_sizes_by_collection_id[collection_id] = 1

        if elem_paths:
            self.SetElements(elem_paths)

        # Apply global user settings if not explicitly set (i.e., if using default)
        if show_grid_lines == self.DEFAULT_SHOW_GRID_LINES:
            user_settings = self.frame.view_settings.GetSchedulingLinesWidgetUserSettings()
            if user_settings:
                self.ApplyUserSettings(user_settings)

    def IsNonFocusBin(self, elem_path, bin_idx):
        """Bins at or beyond an element's focus bins are drawn as thin, color-only rows."""
        focus_bins = self.focus_bins_overrides.get(elem_path)
        return focus_bins is not None and bin_idx >= focus_bins

    def __IsNonFocusSegment(self, elem_path, segment):
        return 'bin' in segment and self.IsNonFocusBin(elem_path, segment['bin'])

    @staticmethod
    def GetRootDataTypeName(frame, elem_path):
        collection_id = frame.simhier.GetCollectionID(elem_path)
        dtype = frame.dtype_inspector.GetDataTypeForCollectionID(collection_id)
        if not dtype:
            return None

        idx = dtype.find('_sparse_capacity')
        if idx != -1:
            return dtype[:idx]

        idx = dtype.find('_contig_capacity')
        if idx != -1:
            return dtype[:idx]

        return dtype

    @classmethod
    def ElemPathHasDidField(cls, frame, elem_path):
        dtype = cls.GetRootDataTypeName(frame, elem_path)
        if not dtype:
            return False
        return frame.dtype_inspector.GetEffectiveColorKey(dtype) == 'DID'

    @classmethod
    def AnyElemPathHasDidField(cls, frame, elem_paths):
        return any(cls.ElemPathHasDidField(frame, elem_path) for elem_path in elem_paths)

    def GetWidgetCreationString(self):
        return 'Scheduling Lines'

    def AddElement(self, elem_path):
        self.__AddElement(elem_path)
        self.__Refresh()
        self.frame.view_settings.SetDirty()

    def SetElements(self, elem_paths):
        self.caption_mgr.ClearSelections()
        for elem_path in elem_paths:
            self.__AddElement(elem_path)

        self.__Refresh()
        self.frame.view_settings.SetDirty()

    def UpdateWidgetData(self, regenerate_grid=False):
        if not self.grid:
            return

        self.__Refresh(regenerate_grid)

    def GetCurrentViewSettings(self):
        settings = {}

        # TODO cnyce: The regex replacements are from an older design which no longer applies.
        # We should clean up the CaptionManager to just use a flat list of elem paths.
        settings['displayed_elems'] = self.__GetDisplayedElemPaths()
        settings['custom_captions'] = self.caption_mgr.GetCustomCaptions()
        settings['num_samples_before'] = self.num_samples_before
        settings['num_samples_after'] = self.num_samples_after
        settings['show_detailed_queue_packets'] = self.show_detailed_queue_packets
        settings['hide_empty_rows'] = self.hide_empty_rows
        settings['show_all_overrides'] = dict(self.show_all_overrides)
        settings['reverse_bins_paths'] = list(self.reverse_bins_paths)
        settings['focus_bins_overrides'] = dict(self.focus_bins_overrides)
        settings['unfocused_bin_height'] = self.unfocused_bin_height
        settings['enable_tooltips'] = self.enable_tooltips
        settings['show_did'] = self.show_did
        settings['minimize_grid_cells'] = self.minimize_grid_cells
        settings['use_rel_cyc_labels'] = self.use_rel_cyc_labels
        settings['tracked_annos'] = copy.deepcopy(self.tracked_annos)
        return settings
    
    def GetCurrentUserSettings(self):
        return {
            'show_grid_lines': self.show_grid_lines,
            'grid_line_color': self.grid_line_color
        }

    def ApplyUserSettings(self, settings):
        show_grid_lines = settings.get('show_grid_lines', self.DEFAULT_SHOW_GRID_LINES)
        grid_line_color = tuple(settings.get('grid_line_color', self.GetDefaultGridLineColor()))
        
        grid_lines_changed = self.show_grid_lines != show_grid_lines
        color_changed = self.grid_line_color != grid_line_color
        
        if not (grid_lines_changed or color_changed):
            return

        self.show_grid_lines = show_grid_lines
        self.grid_line_color = grid_line_color
        if hasattr(self, 'grid') and self.grid:
            self.grid.SetRendererGridLines(show_grid_lines, self.grid_line_color)

    def ApplyViewSettings(self, settings):
        custom_captions = settings.get('custom_captions', {})
        dirty = self.__GetDisplayedElemPaths() != settings['displayed_elems'] or \
                self.caption_mgr.GetCustomCaptions() != custom_captions or \
                self.num_samples_before != settings['num_samples_before'] or \
                self.num_samples_after != settings['num_samples_after'] or \
                self.show_detailed_queue_packets != settings['show_detailed_queue_packets'] or \
                self.hide_empty_rows != settings['hide_empty_rows'] or \
                self.show_all_overrides != settings.get('show_all_overrides', {}) or \
                self.reverse_bins_paths != sorted(settings.get('reverse_bins_paths', [])) or \
                self.focus_bins_overrides != settings.get('focus_bins_overrides', {}) or \
                self.unfocused_bin_height != settings.get('unfocused_bin_height', self.DEFAULT_UNFOCUSED_BIN_HEIGHT) or \
                self.enable_tooltips != settings['enable_tooltips'] or \
                self.show_did != settings['show_did'] or \
                self.minimize_grid_cells != settings['minimize_grid_cells'] or \
                self.use_rel_cyc_labels != settings.get('use_rel_cyc_labels', self.DEFAULT_USE_REL_CYC_LABELS) or \
                self.tracked_annos != settings['tracked_annos']

        if not dirty:
            return

        self.caption_mgr.SetElemPathRegexReplacements(settings['displayed_elems'])
        self.caption_mgr.SetCustomCaptions(custom_captions)
        self.num_samples_before = settings['num_samples_before']
        self.num_samples_after = settings['num_samples_after']
        self.show_detailed_queue_packets = settings['show_detailed_queue_packets']
        self.hide_empty_rows = settings['hide_empty_rows']
        self.show_all_overrides = dict(settings.get('show_all_overrides', {}))
        self.reverse_bins_paths = sorted(settings.get('reverse_bins_paths', []))
        self.focus_bins_overrides = dict(settings.get('focus_bins_overrides', {}))
        self.unfocused_bin_height = settings.get('unfocused_bin_height', self.DEFAULT_UNFOCUSED_BIN_HEIGHT)
        self.enable_tooltips = settings['enable_tooltips']
        self.show_did = settings['show_did']
        self.minimize_grid_cells = settings['minimize_grid_cells']
        self.use_rel_cyc_labels = settings.get('use_rel_cyc_labels', self.DEFAULT_USE_REL_CYC_LABELS)
        self.tracked_annos = settings['tracked_annos']

        self.__Refresh()
        self.frame.view_settings.SetDirty()

    def CreateSearchResults(self, data_constraints: dict, path_constraints: str = ''):
        if path_constraints and path_constraints not in self.caption_mgr.GetAllMatchingElemPaths():
            return []

        if not self.grid or not data_constraints:
            return []

        # Search the unpacked timeline data that was used to rasterize the grid
        # (self._ranges) rather than the cells' text. The cells only hold the short
        # auto-tag letter (e.g. 'A'), whereas the data holds the real (name, value)
        # pairs. No per-cell metadata is needed: the sample column comes from
        # self._sample_col_by_time and the row from the rasterizer / scalar row.
        elem_paths = [path_constraints] if path_constraints else self.caption_mgr.GetAllMatchingElemPaths()
        constraints = [(k, str(v)) for k, v in data_constraints.items()]

        results = []
        for elem_path in elem_paths:
            vals = self._ranges.get(elem_path)
            if not vals:
                continue

            is_scalar = elem_path in self.scalar_elem_paths
            if is_scalar:
                scalar_row = self.scalar_row_by_elem_path.get(elem_path)
                if scalar_row is None:
                    continue

            for time_val, data in zip(vals['TimeVals'], vals['DataVals']):
                col = self._sample_col_by_time.get(time_val)
                if col is None or data is None:
                    continue

                # Scalar structs hold one list of (name, value) pairs; queues hold one
                # such list per bin. Plain scalar values have no names to match.
                if is_scalar:
                    bins = [(scalar_row, data, None)] if isinstance(data, (list, tuple)) else []
                else:
                    bins = []
                    for bin_idx, annos in enumerate(data):
                        rasterizer = self.rasterizers.get((elem_path, bin_idx))
                        if annos and rasterizer:
                            bins.append((rasterizer.row, annos, bin_idx))

                for row, annos, bin_idx in bins:
                    nvps = OrderedDict((k, str(v)) for k, v in annos)
                    if all(nvps.get(k) == v for k, v in constraints):
                        results.append(self.__CreateSearchResult(elem_path, nvps, row, col, bin_idx))

        return results

    def GetSearchResultSourceName(self):
        return 'Scheduling Lines'

    def ShowSearchResult(self, result):
        """Marks the result's cell. Returns False if the cell no longer holds that result."""
        row, col = result.row, result.col
        if not self.grid or not (0 <= row < self.grid.GetNumberRows() and 0 <= col < self.grid.GetNumberCols()):
            return False

        found = self.__FindStructAtCell(row, col)
        if not found or found[0] != result.elem_path:
            return False

        if OrderedDict((k, str(v)) for k, v in found[1]) != result.nvps:
            return False

        rect = SearchMarker.GridCellsRect(self.grid, (row, col), (row, col))
        SearchMarker.Show(self.grid.GetGridWindow(), rect, SearchMarker.GridCellsColors(self.grid, (row, col), (row, col)))
        return True

    def __CreateSearchResult(self, elem_path: str, nvps: dict, row: int, col: int, bin_idx):
        caption = self.__GetCustomCaption(elem_path, bin_idx)
        return self.SearchResult(self, elem_path, nvps, row, col, caption)

    def __GetCustomCaption(self, elem_path, bin_idx):
        # Only captions explicitly set in the CaptionManager (custom_captions) count.
        # The default caption derived from the elem path is not one, so it gives ''.
        segment = {} if bin_idx is None else {'bin': bin_idx}
        custom_caption = self.caption_mgr.GetCustomCaption(self.__SegmentElemPathTooltip(elem_path, segment))
        if custom_caption is not None:
            return custom_caption

        if bin_idx is not None:
            range_caption = self.caption_mgr.GetRangeCaption(elem_path, bin_idx)
            if range_caption is not None:
                return f'{range_caption}[{bin_idx}]'

            container_caption = self.caption_mgr.GetCustomCaption(elem_path)
            if container_caption is not None:
                return f'{container_caption}[{bin_idx}]'

        return ''

    def __AddElement(self, elem_path):
        assert elem_path not in self.caption_mgr.GetAllMatchingElemPaths()
            
        # The default behavior is to take an element path like this:
        #   top.cpu.core0.rob.stats.num_insts_retired
        #
        # And use the caption replacement:
        #   NumInstsRetired
        #
        # Which results in captions like this (assume queue has capacity of 4):
        #
        #   NumInstsRetired[3]
        #   NumInstsRetired[2]
        #   NumInstsRetired[1]
        #   NumInstsRetired[0]
        #
        # A complete example might be to also use the core index in the caption,
        # which would change the regex to:
        #
        #   top.cpu.core([0-9]+).rob.stats.num_insts_retired
        #
        # And use the caption replacement:
        #
        #   NumInstsRetired\1
        #
        # Which results in captions like this (assume queue has capacity of 4):
        #
        #   NumInstsRetired0[3]
        #   NumInstsRetired0[2]
        #   NumInstsRetired0[1]
        #   NumInstsRetired0[0]
        #
        #   NumInstsRetired1[3]
        #   NumInstsRetired1[2]
        #   NumInstsRetired1[1]
        #   NumInstsRetired1[0]
        #
        # The user can adjust these settings in the widget settings dialog.
        self.caption_mgr.SetElemPathRegexReplacement(elem_path, elem_path)

    def __Refresh(self, new_grid=True):
        if len(self.caption_mgr.GetAllMatchingElemPaths()) > 0:
            # Preserve the scrollbar position across the grid regeneration below.
            # The old grid is destroyed and a brand-new one is created, which
            # would otherwise reset the scroll position back to the top.
            saved_view_start = self.grid.GetViewStart() if self.grid else None

            elem_paths = self.caption_mgr.GetAllMatchingElemPaths()
            self._caption_elem_paths = elem_paths

            # Paths that don't exist in the simulation hierarchy (e.g. typed in
            # manually and never collected) can't be queried for data; they are
            # still shown as a row, just without any data to rasterize.
            known_elem_paths = [p for p in elem_paths if self.__IsKnownElemPath(p)]

            current_cycle = self.frame.playback_bar.GetCurrentCycle()
            timeline_cycles = self.__GetSchedulingTimelineCycles(current_cycle)
            self._ranges = self.__UnpackTimelineData(timeline_cycles, known_elem_paths)
            known_elem_paths = set(known_elem_paths)
            self._layouts_by_elem_path = {}
            for elem_path in elem_paths:
                if elem_path in known_elem_paths:
                    layout = self.__BuildRowLayout(elem_path)
                    self._layouts_by_elem_path[elem_path] = [
                        segment
                        for segment in layout
                        if not self.__IsSegmentHidden(elem_path, segment)
                    ]
                else:
                    layout = self.__BuildUncollectedLayout(elem_path)
                    self._layouts_by_elem_path[elem_path] = [
                        segment
                        for segment in layout
                        if not self.__IsSegmentHidden(elem_path, segment)
                    ]

            try:
                self.Freeze()
                self.SetBackgroundColour('white')
                self.__RegenerateSchedulingLinesGrid(new_grid)
                self.__RasterizeAllCells()
            finally:
                if self.IsFrozen():
                    self.Thaw()

            # Restore the scroll position after the new grid has been laid out
            # and auto-sized (which establishes its scroll range).
            if saved_view_start is not None:
                self.grid.Scroll(saved_view_start[0], saved_view_start[1])

    def __IsKnownElemPath(self, elem_path):
        if elem_path in self.scalar_elem_paths:
            return True
        return self.frame.simhier.GetCollectionID(elem_path) is not None

    def __UnpackTimelineData(self, timeline_cycles, elem_paths):
        selected_clock = self.frame.playback_bar.clock_combobox.GetValue()
        clock_period = int(self.frame.playback_bar.clock_periods[selected_clock])
        start_tick = int(self.frame.widget_renderer.start_tick)
        timeline_ticks = [max(cycle * clock_period, start_tick) for cycle in timeline_cycles]
        return self.frame.data_retriever.UnpackTicks(timeline_ticks, elem_paths)

    def __GetSchedulingTimelineCycles(self, current_cycle):
        selected_clock = self.frame.playback_bar.clock_combobox.GetValue()
        clock_period = int(self.frame.playback_bar.clock_periods[selected_clock])
        first_valid_cycle = int(self.frame.widget_renderer.start_tick) // clock_period
        num_sample_cols = self.num_samples_before + self.num_samples_after + 1
        first_cycle = max(first_valid_cycle, current_cycle - self.num_samples_before)
        return list(range(first_cycle, first_cycle + num_sample_cols))

    def __RegenerateSchedulingLinesGrid(self, new_grid):
        sizer = self.GetSizer()

        self._struct_dtypes_by_row = {}
        num_rows = 0
        self._bad_path_rows = set()
        self._bad_path_elem_path_by_row = {}
        self._non_focus_rows = set()
        for elem_path in self.caption_mgr.GetAllMatchingElemPaths():
            collection_id = self.frame.simhier.GetCollectionID(elem_path)
            layout = self._layouts_by_elem_path[elem_path]

            dtype = self.frame.dtype_inspector.GetDataTypeForCollectionID(collection_id) or ''
            idx = dtype.find('_sparse_capacity')
            if idx != -1:
                dtype = dtype[:idx]
            else:
                idx = dtype.find('_contig_capacity')
                if idx != -1:
                    dtype = dtype[:idx]

            for i, segment in enumerate(layout):
                row = num_rows + i
                self._struct_dtypes_by_row[row] = dtype
                if segment['kind'] == 'bad_path':
                    self._bad_path_rows.add(row)
                    self._bad_path_elem_path_by_row[row] = elem_path
                if self.__IsNonFocusSegment(elem_path, segment):
                    self._non_focus_rows.add(row)

            num_rows += len(layout)

        # The number of columns can be calculated as:
        #  1. Start with the sum of self.num_samples_before and self.num_samples_after (A)
        #  2. Add 2 to (A) to account for the element paths column (captions)
        #     and the current-cycle timeline column
        #  3. If self.show_detailed_queue_packets is True, add 3 to (A) to account for:
        #     a. A column to add a separator between the summary and detailed sections
        #     b. A column to duplicate the element paths column (captions)
        #     c. A column to show the stringified packet data e.g. "IntVal(4) DoubleVal(3.14)"

        num_cols = self.num_samples_before + self.num_samples_after + 2
        if self.show_detailed_queue_packets:
            num_cols += 2

        # Remember the real (data) row count; the grid itself gets one extra
        # trailing row beyond this (see TOOLTIP_ROW_SPACER_HEIGHT above).
        self._num_data_rows = num_rows
        total_rows = num_rows + 1

        # A playback step only changes which cycle is "current"; reuse the existing
        # grid instead of destroying/recreating it unless its shape must change.
        needs_full_rebuild = (
            new_grid or self.grid is None or
            self.grid.GetNumberRows() != total_rows or self.grid.GetNumberCols() != num_cols or
            self._grid_layouts_by_elem_path != self._layouts_by_elem_path
        )

        if needs_full_rebuild:
            if self.grid:
                sizer.Detach(self.grid)
                self.grid.Destroy()
            self._prev_current_cycle_col = None
            self._search_cell_borders = {}

            # Minimized grids use smaller fonts than the user's settings.
            font_size_offset = -2 if self.minimize_grid_cells else 0
            self.grid = Grid(self, self.frame, total_rows, num_cols, cell_selection_allowed=False,
                             font_size_offset=font_size_offset)
            # The non-selectable grid doesn't need a cursor outline on its first cell.
            self.grid.SetCellHighlightPenWidth(0)
            self.grid.SetCellHighlightROPenWidth(0)
            self.grid.Bind(wx.grid.EVT_GRID_CELL_RIGHT_CLICK, self.__OnGridCellRightClick)
            self.grid.GetGridWindow().Bind(wx.EVT_MOTION, self.__OnGridMouseMotion)
            self.grid.EnableGridLines(False)
            self.grid.SetRendererGridLines(self.show_grid_lines, self.grid_line_color)
            self.grid.SetLabelBackgroundColour('white')
            self.grid.UsePaddingEverywhere(not self.minimize_grid_cells)
            self._grid_layouts_by_elem_path = copy.deepcopy(self._layouts_by_elem_path)

        current_cycle = self.frame.playback_bar.GetCurrentCycle()
        timeline_cycles = self.__GetSchedulingTimelineCycles(current_cycle)
        cycle_col_by_cycle = {
            cycle: col + 1
            for col, cycle in enumerate(timeline_cycles)
        }
        sample_time_vals = sorted({
            int(time_val)
            for elem_data in self._ranges.values()
            for time_val in elem_data['TimeVals']
        })
        selected_clock = self.frame.playback_bar.clock_combobox.GetValue()
        clock_period = int(self.frame.playback_bar.clock_periods[selected_clock])
        self._sample_col_by_time = {
            time_val: cycle_col_by_cycle[time_val // clock_period]
            for time_val in sample_time_vals
            if time_val // clock_period in cycle_col_by_cycle
        }
        current_cycle_col = cycle_col_by_cycle.get(current_cycle)
        self._current_cycle_col = current_cycle_col
        col_labels = []

        for col in range(1, self.num_samples_before + self.num_samples_after + 2):
            label_idx = col - 1
            if label_idx < len(timeline_cycles):
                if self.use_rel_cyc_labels:
                    # We are setting the col labels using +/- notation:
                    # -3, -2, -1, <tick>, +1, +2, +3
                    cycle_offset = timeline_cycles[label_idx] - current_cycle
                    label = str(current_cycle) if cycle_offset == 0 else f'{cycle_offset:+d}'
                else:
                    # We are setting the col labels using the actual cycle:
                    # <tick-3>, <tick-2>, <tick-1>, <tick>, <tick+1>, <tick+2>, <tick+3>
                    label = str(timeline_cycles[label_idx])

                self.grid.SetColLabelValue(col, label)
                col_labels.append(label)
            else:
                self.grid.SetColLabelValue(col, '')

        if self.show_detailed_queue_packets:
            detailed_pkt_col = self.num_samples_before + self.num_samples_after + 3
            self.grid.SetColLabelValue(detailed_pkt_col - 1, '')
            if current_cycle_col is not None:
                self.grid.SetColLabelValue(detailed_pkt_col, str(current_cycle))
                col_labels.append(str(current_cycle))
            else:
                self.grid.SetColLabelValue(detailed_pkt_col, '')

        # Use a DC to get the length of the longest col label
        dc = wx.ScreenDC()
        dc.SetFont(self.grid.GetLabelFont())
        max_col_label_len = max([dc.GetTextExtent(col_label)[0] for col_label in col_labels]) if col_labels else 0
        self.grid.SetColLabelSize(max_col_label_len + 4)

        max_data_col = num_cols - 1
        if self.show_detailed_queue_packets:
            max_data_col -= 2

        if needs_full_rebuild:
            self.grid.SetColLabelValue(0, '')
            self.grid.SetColLabelTextOrientation(wx.VERTICAL)
            self.grid.HideRowLabels()

            if sizer is None:
                sizer = wx.BoxSizer(wx.VERTICAL)

                gear_btn, clear_btn, split_lr, split_tb, maximize_btn = self.frame.CreateWidgetStandardButtons(
                    self, self.__EditWidget, 'Edit widget settings')

                btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
                btn_sizer.Add(gear_btn, 0, wx.TOP | wx.RIGHT | wx.LEFT, 5)
                btn_sizer.Add(clear_btn, 0, wx.TOP | wx.RIGHT, 5)
                btn_sizer.Add(split_lr, 0, wx.TOP | wx.RIGHT, 5)
                btn_sizer.Add(split_tb, 0, wx.TOP | wx.RIGHT, 5)
                btn_sizer.Add(maximize_btn, 0, wx.TOP, 5)
                sizer.Add(btn_sizer, 0, wx.BOTTOM, 5)
                self.SetSizer(sizer)

            sizer.Add(self.grid, 0, wx.EXPAND)

            # Mark the data cells of rows for unrecognized ("bad") paths with an X
            # rather than trying to rasterize data that doesn't exist.
            for row in self._bad_path_rows:
                for col in range(1, self.grid.GetNumberCols()):
                    self.grid.SetCellDrawX(row, col, True)

            self.__SetElementCaptions(0)
            self.__DrawElementSeparatorBorders()
        else:
            # Grid shape is unchanged: only clear the cycle-dependent data cells so
            # values from cycles that scrolled out of the sample window don't linger.
            for (row, col), (width, side) in self._search_cell_borders.items():
                self.grid.SetCellBorder(row, col, width, side)
            self._search_cell_borders = {}

            for row in range(num_rows):
                for col in range(1, max_data_col + 1):
                    self.grid.SetCellValue(row, col, '')
                    self.grid.SetCellBackgroundColour(row, col, (255, 255, 255))
                    self.grid.UnsetCellToolTip(row, col)
            if self.show_detailed_queue_packets:
                detailed_pkt_col = self.num_samples_before + self.num_samples_after + 3
                for row in range(num_rows):
                    self.grid.SetCellValue(row, detailed_pkt_col, '')
                    self.grid.SetCellBackgroundColour(row, detailed_pkt_col, (255, 255, 255))
                    self.grid.UnsetCellToolTip(row, detailed_pkt_col)

        # Move the current-cycle border instead of redrawing borders for every row/col.
        if self._prev_current_cycle_col is not None and self._prev_current_cycle_col != current_cycle_col:
            for row in range(num_rows):
                self.__RemoveCellBorderSides(row, self._prev_current_cycle_col, wx.LEFT | wx.RIGHT)
        if current_cycle_col is not None and current_cycle_col != self._prev_current_cycle_col:
            for row in range(num_rows):
                self.__AddCellBorderSides(row, current_cycle_col, wx.LEFT | wx.RIGHT)
        self._prev_current_cycle_col = current_cycle_col

    def __AddCellBorderSides(self, row, col, border_side):
        current_width = self.grid.GetCellBorderWidth(row, col)
        current_side = self.grid.GetCellBorderSide(row, col) if current_width else 0
        self.grid.SetCellBorder(row, col, max(current_width, 1), current_side | border_side)

    def __RemoveCellBorderSides(self, row, col, border_side):
        current_width = self.grid.GetCellBorderWidth(row, col)
        if not current_width:
            return
        new_side = self.grid.GetCellBorderSide(row, col) & ~border_side
        if new_side:
            self.grid.SetCellBorder(row, col, current_width, new_side)
        else:
            self.grid.RemoveCellBorder(row, col)

    def __DrawElementSeparatorBorders(self):
        elem_paths = self.caption_mgr.GetAllMatchingElemPaths()
        if len(elem_paths) < 2:
            return

        caption_separator_rows = {
            row + count - 1: row
            for row, count, _ in self._non_focus_caption_groups if count > 1
        }
        row_offset = 0
        for elem_path in elem_paths[:-1]:
            row_offset += len(self._layouts_by_elem_path[elem_path])
            separator_row = row_offset - 1
            for col in range(self.grid.GetNumberCols()):
                row = caption_separator_rows.get(separator_row, separator_row) if col == 0 else separator_row
                self.__AddCellBorderSides(row, col, wx.BOTTOM)

        last_row = self._num_data_rows - 1
        for col in range(self.grid.GetNumberCols()):
            row = caption_separator_rows.get(last_row, last_row) if col == 0 else last_row
            self.__AddCellBorderSides(row, col, wx.BOTTOM)

    def __ScalarValueToString(self, value):
        if value is None:
            return ''
        if isinstance(value, (list, tuple)):
            parts = []
            for key, val in value:
                if key == 'DID' and not self.show_did:
                    continue
                parts.append(f'{key}({val})')
            return ' '.join(parts)
        return str(value)

    def __RasterizeAllCells(self):
        self._detailed_pkt_tooltips = {}

        if self.enable_tooltips and self._bad_path_rows:
            max_data_col = self.grid.GetNumberCols() - 1
            if self.show_detailed_queue_packets:
                max_data_col -= 2
            db_name = os.path.basename(self.frame.db_path)
            for row in self._bad_path_rows:
                elem_path = self._bad_path_elem_path_by_row[row]
                tooltip = f'{elem_path} not in {db_name}'
                for col in range(1, self.grid.GetNumberCols()):
                    self.grid.SetCellToolTip(row, col, tooltip)

        for elem_path, vals in self._ranges.items():
            if elem_path in self.scalar_elem_paths:
                row = self.scalar_row_by_elem_path.get(elem_path)
                if row is None:
                    continue

                selected_clock = self.frame.playback_bar.clock_combobox.GetValue()
                clock_period = int(self.frame.playback_bar.clock_periods[selected_clock])
                current_cycle = self.frame.playback_bar.GetCurrentCycle()
                detailed_pkt_col = self.num_samples_before + self.num_samples_after + 3 if self.show_detailed_queue_packets else -1

                for i, value in enumerate(vals['DataVals']):
                    if value is None:
                        continue

                    time_val = vals['TimeVals'][i]
                    time_cycle = int(time_val) // clock_period
                    text = self.__ScalarValueToString(value)
                    matches_search = isinstance(value, (list, tuple)) and \
                        self.frame.MatchesActiveSearch(elem_path, value)

                    auto_colorize_column = self.frame.data_retriever.GetAutoColorizeColumn(elem_path)
                    auto_colorize_key = None
                    if isinstance(value, (list, tuple)) and auto_colorize_column is not None:
                        for key, keyval in value:
                            if key == auto_colorize_column:
                                auto_colorize_key = keyval
                                break

                    if auto_colorize_key is None:
                        auto_colorize_key = text if text else str(value)

                    auto_label = self.frame.widget_renderer.GetAutoTag(auto_colorize_key, elem_path)
                    auto_color = self.frame.widget_renderer.GetAutoColor(auto_colorize_key, elem_path)

                    for col in range(self.grid.GetNumberCols()):
                        if not self.grid.IsColShown(col):
                            break
                        if self._sample_col_by_time.get(time_val) == col:
                            self.grid.SetCellValue(row, col, auto_label)
                            self.grid.SetCellBackgroundColour(row, col, auto_color)
                            if self.enable_tooltips:
                                self.grid.SetCellToolTip(row, col, text)
                            if matches_search:
                                self.HighlightSearchMatch(row, [col])
                            break

                    if detailed_pkt_col != -1 and time_cycle == current_cycle:
                        self.grid.SetCellValue(row, detailed_pkt_col, text)
                        self.grid.SetCellAlignment(row, detailed_pkt_col, wx.ALIGN_CENTER_VERTICAL)
                        self.grid.SetCellBackgroundColour(row, detailed_pkt_col, auto_color)
                        self._detailed_pkt_tooltips[row] = text
                        if matches_search:
                            self.HighlightSearchMatch(row, [detailed_pkt_col])
                continue

            time_vals = vals['TimeVals']
            data_vals = vals['DataVals']

            for i, data_dicts in enumerate(data_vals):
                if data_dicts is None:
                    continue

                time_val = time_vals[i]
                for bin_idx, annos in enumerate(data_dicts):
                    self.__RerouteUnpackedDataToRasterizer(time_val, elem_path, bin_idx, annos)

        # Left-justify the detailed packet column
        if self.show_detailed_queue_packets:
            col = self.num_samples_before + self.num_samples_after + 3

            def GetMaxFieldVarLengths(strings):
                result = {}

                for row in strings:
                    for field, value in re.findall(r'(\w+)\((.*?)\)', row):
                        result[field] = max(
                            result.get(field, 0),
                            len(value)
                        )

                return result

            def AlignLabel(label, max_varlens_by_field):
                parts = []

                for field, value in re.findall(r'(\w+)\((.*?)\)', label):
                    target = max_varlens_by_field[field]

                    part = f'{field}({value})'

                    # Pad based on value width difference
                    pad = target - len(value)
                    parts.append(part + (' ' * pad))

                if not parts:
                    # This is a scalar value, not a struct
                    return ' ' + label

                return ' ' + ' '.join(parts)

            labels = [self.grid.GetCellValue(row,col).strip() for row in range(self._num_data_rows)]
            labels = [label.replace('\t', ' ') for label in labels]
            labels_by_dtype = {}
            for row, dtype in self._struct_dtypes_by_row.items():
                if dtype not in labels_by_dtype:
                    labels_by_dtype[dtype] = []
                labels_by_dtype[dtype].append(labels[row])

            for row, label in enumerate(labels):
                if not self.show_did and 'DID(' in label:
                    parts = label.split()
                    new_label_parts = []
                    for p in parts:
                        if p.find('DID(') != 0:
                            new_label_parts.append(p)
                    label = ' '.join(new_label_parts)

                if row in self._struct_dtypes_by_row:
                    row_dtype = self._struct_dtypes_by_row[row]
                    row_align_labels = labels_by_dtype[row_dtype]
                    max_varlens_by_field = GetMaxFieldVarLengths(row_align_labels)
                    label = AlignLabel(label, max_varlens_by_field)

                # Prepend the letter code to the detailed packet column label
                auto_label = self.grid.GetCellValue(row, self._current_cycle_col) if self._current_cycle_col is not None else ''
                if auto_label:
                    label = f' {auto_label}{label}  '
                self.grid.SetCellValue(row, col, label)

        for row in range(self._num_data_rows):
            for col in range(1, self.grid.GetNumberCols()):
                if self.grid.GetCellValue(row, col).strip() == '' and self.grid.GetCellBackgroundColour(row, col) == (255, 255, 255):
                    self.grid.SetCellBackgroundColour(row, col, (240,240,240))

        self.grid.AutoSize()
        if self.minimize_grid_cells:
            self.__SetMinimizedRowHeights()
            self.__SetMinimizedColWidths()

        # AutoSize() (and the minimized-row-height logic above) size every row,
        # including the trailing tooltip-buffer row, based on its (empty)
        # content; pin it back to its intended height afterwards. A horizontal
        # scrollbar overlays the bottom of the grid when the columns don't fit,
        # so the buffer must be taller than the scrollbar to keep the last real
        # row of data fully visible and hoverable. The height is set explicitly,
        # not left to the grid's minimum row height, which the non-focus rows
        # lower.
        scrollbar_height = wx.SystemSettings.GetMetric(wx.SYS_HSCROLL_Y, self.grid)
        self.grid.SetRowSize(self._num_data_rows, max(scrollbar_height, 0) + self.TOOLTIP_ROW_SPACER_HEIGHT)
        self.__SetNonFocusRowHeights()
        self.__SetCaptionColumnWidth()

        self.Layout()
        self.Update()
        self.Refresh()

    def HighlightSearchMatch(self, row, cols):
        """Draws a 2px black border around the given cells (keeping their colours),
        for data matching the active search."""
        for col in cols:
            if (row, col) not in self._search_cell_borders:
                self._search_cell_borders[(row, col)] = (
                    self.grid.GetCellBorderWidth(row, col), self.grid.GetCellBorderSide(row, col))
            self.grid.SetCellBorder(row, col, 2, wx.ALL)

    def __RerouteUnpackedDataToRasterizer(self, time_val, elem_path, bin_idx, annos):
        key = (elem_path, bin_idx)
        if key in self.rasterizers:
            self.rasterizers[key].Draw(elem_path, bin_idx, time_val, annos)

    def __SetNonFocusRowHeights(self):
        if not self._non_focus_rows:
            return

        height = self.unfocused_bin_height
        self.grid.SetRowMinimalAcceptableHeight(height)
        row_heights = {row: height for row in self._non_focus_rows}
        dc = wx.ScreenDC()
        dc.SetFont(self.grid.cell_font)
        text_height = dc.GetTextExtent('Ag')[1] + 2
        for row, count, _ in self._non_focus_caption_groups:
            # A short run of thin rows may not provide enough room for the label.
            extra = max(0, text_height - height * count)
            per_row, remainder = divmod(extra, count)
            for offset in range(count):
                row_heights[row + offset] += per_row + (offset < remainder)
        for row in self._non_focus_rows:
            self.grid.SetRowMinimalHeight(row, height)
            self.grid.SetRowSize(row, row_heights[row])

    def __SetCaptionColumnWidth(self):
        if not self._non_focus_caption_groups:
            return
        dc = wx.ScreenDC()
        dc.SetFont(self.grid.cell_font)
        width = max(dc.GetTextExtent(caption)[0] + 6
                    for _, _, caption in self._non_focus_caption_groups)
        self.grid.SetColSize(0, max(self.grid.GetColSize(0), width))

    def __SetMinimizedRowHeights(self):
        dc = wx.ScreenDC()
        dc.SetFont(self.grid.cell_font)
        _, height = dc.GetTextExtent('Ag')
        self.grid.SetRowMinimalAcceptableHeight(height)
        self.grid.SetDefaultRowSize(height, True)
        for row in range(self.grid.GetNumberRows()):
            self.grid.SetRowMinimalHeight(row, height)
            self.grid.SetRowSize(row, height)

    def __SetMinimizedColWidths(self):
        dc = wx.ScreenDC()
        dc.SetFont(self.grid.GetLabelFont())
        # Column labels are drawn vertically, so their text height sets the minimum width.
        min_width = dc.GetTextExtent('Ag')[1]

        dc.SetFont(self.grid.cell_font)
        self.grid.SetColMinimalAcceptableWidth(1)
        for col in range(self.grid.GetNumberCols()):
            if not self.grid.IsColShown(col):
                continue

            width = min_width
            for row in range(self.grid.GetNumberRows()):
                text = self.grid.GetCellValue(row, col)
                if text:
                    width = max(width, dc.GetTextExtent(text)[0])

            self.grid.SetColMinimalWidth(col, width)
            self.grid.SetColSize(col, width)

    def __SetElementCaptions(self, col):
        if col == 0:
            self.rasterizers = {}
            self._caption_path_by_row = {}
            self._non_focus_caption_groups = []

        font = self.grid.cell_font
        for row in range(self.grid.GetNumberRows()):
            self.grid.SetCellFont(row, col, font)
            if col > 0:
                self.grid.SetCellFont(row, col+1, font)

        row = 0
        captions = []
        for elem_path in self.caption_mgr.GetAllMatchingElemPaths():
            for segment in self._layouts_by_elem_path[elem_path]:
                caption = self.__FormatSegmentCaption(elem_path, segment)
                tooltip = self.__GetCaptionColumnTooltip(elem_path, segment, caption)

                if not self.__IsNonFocusSegment(elem_path, segment):
                    captions.append(caption)
                if col == 0:
                    self._caption_path_by_row[row] = self.__SegmentElemPathTooltip(elem_path, segment)
                if tooltip:
                    self.grid.SetCellToolTip(row, col, tooltip)
                else:
                    self.grid.UnsetCellToolTip(row, col)
                row += 1

        max_num_chars = max([len(caption) for caption in captions], default=0)

        if self.show_detailed_queue_packets:
            num_visible_columns = 0
            for i in range(self.grid.GetNumberCols()):
                if self.grid.IsColShown(i):
                    num_visible_columns += 1

            detailed_pkt_col = num_visible_columns - 1
        else:
            detailed_pkt_col = -1

        row_offset = 0
        for elem_path in self.caption_mgr.GetAllMatchingElemPaths():
            row_offset += self.__SetCaptionsForElement(elem_path, row_offset, col, max_num_chars, detailed_pkt_col)

        for row, count, caption in self._non_focus_caption_groups:
            if count > 1:
                self.grid.SetCellSize(row, col, count, 1)
            self.grid.SetCellValue(row, col, caption)
            self.grid.SetCellAlignment(row, col, wx.ALIGN_TOP | wx.ALIGN_LEFT)

    def __SetCaptionsForElement(self, elem_path, row_offset, col, max_num_chars, detailed_pkt_col):
        layout = self._layouts_by_elem_path[elem_path]

        for start, count, caption in self.__GetNonFocusCaptionGroups(elem_path, layout):
            self._non_focus_caption_groups.append((row_offset + start, count, caption))

        for i, segment in enumerate(layout):
            caption = self.__FormatSegmentCaption(elem_path, segment)
            caption += ' ' * (max_num_chars - len(caption))
            caption += '  '
            row = row_offset + i
            # Thin rows are too short for text; the caption is in the tooltip instead
            self.grid.SetCellValue(row, col, '' if self.__IsNonFocusSegment(elem_path, segment) else caption)
            # Matches the left edge of the merged unfocused captions
            self.grid.SetCellAlignment(row, col, wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL)

            if segment['kind'] == 'bin':
                bin_idx = segment['bin']
                self.rasterizers[(elem_path, bin_idx)] = Rasterizer(
                    self.frame, self.grid, self, elem_path, bin_idx, row, detailed_pkt_col)
            elif segment['kind'] == 'scalar':
                self.scalar_row_by_elem_path[elem_path] = row

        return len(layout)

    def __GetNonFocusCaptionGroups(self, elem_path, layout):
        groups = []
        start = 0
        while start < len(layout):
            segment = layout[start]
            if not self.__IsNonFocusSegment(elem_path, segment):
                start += 1
                continue

            first = segment['bin']
            key = self.__SegmentElemPathTooltip(elem_path, segment)
            custom_caption = self.caption_mgr.GetCustomCaption(key)
            prefix = self.caption_mgr.GetRangeCaption(elem_path, first)
            if prefix is None:
                prefix = self.caption_mgr.GetCaptionPrefix(elem_path)
            end = start + 1
            if custom_caption is None:
                while end < len(layout):
                    next_segment = layout[end]
                    if not self.__IsNonFocusSegment(elem_path, next_segment):
                        break
                    next_bin = next_segment['bin']
                    next_key = self.__SegmentElemPathTooltip(elem_path, next_segment)
                    next_prefix = self.caption_mgr.GetRangeCaption(elem_path, next_bin)
                    if next_prefix is None:
                        next_prefix = self.caption_mgr.GetCaptionPrefix(elem_path)
                    if (abs(next_bin - layout[end - 1]['bin']) != 1 or
                            self.caption_mgr.GetCustomCaption(next_key) is not None or
                            next_prefix != prefix):
                        break
                    end += 1

            last = layout[end - 1]['bin']
            if custom_caption is not None:
                caption = custom_caption
            elif first == last:
                caption = f'{prefix}[{first}]'
            else:
                caption = f'{prefix}[{first}-{last}]'
            groups.append((start, end - start, caption))
            start = end
        return groups

    def __BuildRowLayout(self, elem_path):
        if elem_path in self.scalar_elem_paths:
            return [{'kind': 'scalar'}]

        collection_id = self.frame.simhier.GetCollectionID(elem_path)
        num_bins = self.frame.simhier.GetCapacityByCollectionID(collection_id)
        max_size = self.queue_max_sizes_by_collection_id.get(collection_id, 0)

        # Hiding empty rows caps the row count at the queue's overall max size ever
        # reached; otherwise every bin up to the full capacity is shown. The global
        # hide_empty_rows setting can be overridden per element.
        show_all = self.show_all_overrides.get(elem_path, not self.hide_empty_rows)
        upper = num_bins if show_all else max_size
        bin_indices = set(range(upper))

        # Bins with a custom caption are always shown, even if never filled.
        bin_key_regex = re.compile(re.escape(elem_path) + r'\[(\d+)\]$')
        for key in self.caption_mgr.GetCustomCaptions():
            match = bin_key_regex.match(key)
            if match and int(match.group(1)) < num_bins:
                bin_indices.add(int(match.group(1)))

        # Bins in a "<fixed>" range are always shown too.
        bin_indices |= self.caption_mgr.GetFixedBins(elem_path, num_bins)

        if not bin_indices:
            return [{'kind': 'no_data'}]

        return [{'kind': 'bin', 'bin': bin_idx} for bin_idx in sorted(bin_indices, reverse=elem_path not in self.reverse_bins_paths)]

    def __BuildUncollectedLayout(self, elem_path):
        # The path was never collected, so only bins marked "<fixed>" are shown
        # (as hatched rows). Without any, a single hatched row stands in for the path.
        fixed_bins = self.caption_mgr.GetFixedBins(elem_path)
        if not fixed_bins:
            return [{'kind': 'bad_path'}]

        return [{'kind': 'bad_path', 'bin': bin_idx} for bin_idx in sorted(fixed_bins, reverse=elem_path not in self.reverse_bins_paths)]

    def __IsSegmentHidden(self, elem_path, segment):
        if 'bin' not in segment:
            return False
        segment_key = self.__SegmentElemPathTooltip(elem_path, segment)
        caption = self.caption_mgr.GetCustomCaption(segment_key)
        if caption is None:
            caption = self.caption_mgr.GetRangeCaption(elem_path, segment['bin'])
        return caption == '<hide>'

    def __FormatSegmentCaption(self, elem_path, segment, elem_paths=None):
        if elem_paths is None:
            elem_paths = self._caption_elem_paths

        segment_key = self.__SegmentElemPathTooltip(elem_path, segment)
        custom_caption = self.caption_mgr.GetCustomCaption(segment_key)
        if custom_caption is not None:
            return custom_caption

        if 'bin' in segment:
            range_caption = self.caption_mgr.GetRangeCaption(elem_path, segment['bin'])
            if range_caption is not None:
                return '{}[{}]'.format(range_caption, segment['bin'])
            return self.caption_mgr.GetCaption(elem_path, segment['bin'])

        if segment['kind'] == 'no_data':
            return '{}(no data)'.format(self.caption_mgr.GetCaptionPrefix(elem_path))
        return self.caption_mgr.GetCaptionPrefix(elem_path)

    def __GetDisplayedElemPaths(self):
        regexes = self.caption_mgr.GetElemPathRegexReplacements(as_list=True)
        displayed_elems = [r[0] for r in regexes]
        return displayed_elems

    def __GetCaptionColumnTooltip(self, elem_path, segment, caption):
        full_tooltip = self.__SegmentElemPathTooltip(elem_path, segment)
        if self.__IsNonFocusSegment(elem_path, segment):
            # The caption text is not drawn in thin rows, so always show it here
            caption = caption.rstrip()
            return full_tooltip if caption == full_tooltip else f'{caption}\n{full_tooltip}'

        if caption.rstrip() == full_tooltip:
            return None

        if self.enable_tooltips:
            return full_tooltip
        return None

    def __SegmentElemPathTooltip(self, elem_path, segment):
        if 'bin' not in segment:
            return elem_path
        return '{}[{}]'.format(elem_path, segment['bin'])

    def __OnGridCellRightClick(self, event):
        row, col = event.GetRow(), event.GetCol()
        if col == 0:
            # wx reports the anchor row for a merged cell, not the clicked bin.
            pos = self.grid.GetGridWindow().ScreenToClient(
                self.grid.ClientToScreen(event.GetPosition()))
            _, y = self.grid.CalcUnscrolledPosition(pos.x, pos.y)
            physical_row = self.grid.YToRow(y)
            if physical_row >= 0:
                row = physical_row
            path = self._caption_path_by_row.get(row)
            if path is not None:
                ShowCopyPathMenu(self.grid, path)
            return

        extra_items = self.__GetGoToChangeItems(row, col)
        found = self.__FindStructAtCell(row, col)
        if found:
            elem_path, annos = found
            nvps = [(k, v) for k, v in annos if k != 'DID' or self.show_did]
            ShowSearchMenu(self.grid, self.frame, nvps, extra_items=extra_items)
        else:
            ShowDisabledSearchMenu(self.grid, 'There is no struct data in this cell to search for.',
                                   extra_items=extra_items)

    def __GetGoToChangeItems(self, row, col):
        """Returns the (label, callback) context menu items that jump to the previous/next
        cycle where the value in this cell changes, or [] if the cell is not a data cell."""
        detailed_col = self.num_samples_before + self.num_samples_after + 3
        is_detailed_col = self.show_detailed_queue_packets and col == detailed_col
        if not is_detailed_col and not 1 <= col <= self.num_samples_before + self.num_samples_after + 1:
            return []

        elem_path_and_bin = self.__GetElemPathAndBinAtRow(row)
        if elem_path_and_bin is None:
            return []
        elem_path, bin_idx = elem_path_and_bin

        current_cycle = self.frame.playback_bar.GetCurrentCycle()
        if is_detailed_col:
            cell_cycle = current_cycle
        else:
            timeline_cycles = self.__GetSchedulingTimelineCycles(current_cycle)
            if col - 1 >= len(timeline_cycles):
                return []
            cell_cycle = timeline_cycles[col - 1]

        period = self.__GetClockPeriod()
        vals = self._ranges.get(elem_path, {'TimeVals': [], 'DataVals': []})
        baseline = None
        for time_val, data in zip(vals['TimeVals'], vals['DataVals']):
            if int(time_val) // period == cell_cycle:
                baseline = self.__GetChangeKey(data, bin_idx)
                break

        def GoTo(forward):
            # CallAfter: navigating rebuilds the grid, which must not happen while its popup menu is open.
            wx.CallAfter(self.__GoToChange, elem_path, bin_idx, cell_cycle, baseline, forward)

        return [
            ('Go to previous cycle where this changes', lambda: GoTo(False)),
            ('Go to next cycle where this changes', lambda: GoTo(True)),
        ]

    def __GetElemPathAndBinAtRow(self, row):
        for (elem_path, bin_idx), rasterizer in self.rasterizers.items():
            if rasterizer.row == row:
                return elem_path, bin_idx
        for elem_path, scalar_row in self.scalar_row_by_elem_path.items():
            if scalar_row == row:
                return elem_path, None
        return None

    def __GetChangeKey(self, data, bin_idx):
        """Reduces the unpacked data of a collectable (or of one of its bins) to a value that
        is None when empty and otherwise comparable for equality, ignoring a hidden DID."""
        if bin_idx is not None:
            data = data[bin_idx] if data is not None and bin_idx < len(data) else None

        if isinstance(data, (list, tuple)):
            try:
                return tuple((str(k), str(v)) for k, v in data if k != 'DID' or self.show_did) or None
            except (TypeError, ValueError):
                return str(data)

        return None if data is None else str(data)

    def __GetClockPeriod(self):
        selected_clock = self.frame.playback_bar.clock_combobox.GetValue()
        return int(self.frame.playback_bar.clock_periods[selected_clock])

    def __GoToChange(self, elem_path, bin_idx, cell_cycle, baseline, forward):
        period = self.__GetClockPeriod()
        cell_tick = cell_cycle * period

        # Going to empty is not a change: only a different non-empty value is a hit.
        def IsChange(data):
            key = self.__GetChangeKey(data, bin_idx)
            return key is not None and key != baseline

        tick = self.frame.FindNextTick(
            elem_path, cell_tick + period - 1 if forward else cell_tick, forward, IsChange)

        if tick is None:
            direction = 'after' if forward else 'before'
            wx.MessageBox(f'No change found {direction} cycle {cell_cycle}.', 'Go to change', wx.OK | wx.ICON_INFORMATION, self)
            return

        # Keep the clicked cell's offset from the current cycle, so the change lands in that same column.
        current_cycle = self.frame.playback_bar.GetCurrentCycle()
        target_cycle = tick // period - (cell_cycle - current_cycle)
        self.frame.widget_renderer.GoToTick(target_cycle * period)

    def __FindStructAtCell(self, row, col):
        """Returns the (elem_path, name/value pairs) of the struct drawn in the grid cell,
        or None if the cell holds no struct."""
        if col == self.num_samples_before + self.num_samples_after + 3 and self.show_detailed_queue_packets:
            col = self._current_cycle_col

        time_val = next((t for t, c in self._sample_col_by_time.items() if c == col), None)
        if time_val is None:
            return None

        for elem_path, vals in self._ranges.items():
            try:
                data = vals['DataVals'][vals['TimeVals'].index(time_val)]
            except ValueError:
                continue

            if data is None:
                continue

            if elem_path in self.scalar_elem_paths:
                if self.scalar_row_by_elem_path.get(elem_path) == row and isinstance(data, (list, tuple)) and data:
                    return elem_path, data
                continue

            for bin_idx, annos in enumerate(data):
                rasterizer = self.rasterizers.get((elem_path, bin_idx))
                if annos and rasterizer and rasterizer.row == row:
                    return elem_path, annos

        return None

    def __OnGridMouseMotion(self, evt):
        x, y = self.grid.CalcUnscrolledPosition(evt.GetX(), evt.GetY())
        row, col = self.grid.XYToCell(x, y)

        # XYToCell returns -1 for positions outside any real cell (e.g. past the
        # last column); negative indices would otherwise alias to the last row/col.
        in_bounds = 0 <= row < self.grid.GetNumberRows() and 0 <= col < self.grid.GetNumberCols()

        if in_bounds and (col == 0 or self.enable_tooltips):
            tooltip = self.grid.GetCellToolTip(row, col)
        else:
            tooltip = None

        # The detailed packet column's text is only shown as a tooltip when the
        # column is not entirely visible (scrolled out of view or clipped).
        if in_bounds and self.show_detailed_queue_packets and col == self.num_samples_before + self.num_samples_after + 3:
            if not self.__IsColumnFullyVisible(col):
                tooltip = self._detailed_pkt_tooltips.get(row)

        if tooltip:
            current_cyc_label = self.grid.GetColLabelValue(col)
            if current_cyc_label:
                current_cyc = self.frame.playback_bar.GetCurrentCycle()
                if current_cyc_label[0] == '+':
                    delta_cyc = int(current_cyc_label[1:])
                    tooltip_cyc = current_cyc + delta_cyc
                elif current_cyc_label[0] == '-':
                    delta_cyc = int(current_cyc_label[1:])
                    tooltip_cyc = current_cyc - delta_cyc
                else:
                    tooltip_cyc = current_cyc_label

                tooltip = f"Cycle: {tooltip_cyc}\n\n{tooltip}"

            self.grid.SetToolTip(tooltip)
        else:
            self.grid.UnsetToolTip()

    def __IsColumnFullyVisible(self, col):
        left = sum(self.grid.GetColSize(c) for c in range(col) if self.grid.IsColShown(c))
        right = left + self.grid.GetColSize(col)
        scrolled_left, _ = self.grid.CalcScrolledPosition(left, 0)
        scrolled_right = scrolled_left + (right - left)
        return scrolled_left >= 0 and scrolled_right <= self.grid.GetGridWindow().GetClientSize().width

    def __EditWidget(self, evt):
        widget_container = self.GetParent()
        widget_container.LaunchSchedulingLinesViewer()

    class SearchResult:
        def __init__(self, widget: None, elem_path: str, nvps: dict, row: int, col: int, caption: str = ''):
            self.widget = widget
            self.nvps = nvps
            self.row = row
            self.col = col

            cycle = widget.grid.GetColLabelValue(col)
            assert cycle
            try:
                cycle = int(cycle)
            except:
                # We are using relative cycles e.g. '-4' or '+10'
                assert cycle[0] in ('-', '+')
                if cycle[0] == '-':
                    delta = -1 * int(cycle[1:])
                else:
                    delta = int(cycle[1:])

                cycle = widget.frame.playback_bar.GetCurrentCycle()
                cycle += delta

            selected_clock = widget.frame.playback_bar.clock_combobox.GetValue()
            period = widget.frame.playback_bar.clock_periods.get(selected_clock)

            assert period
            self.tick = cycle * period
            self.elem_path = elem_path
            self.caption = caption

class CaptionManager:
    MINIMUM_CAPTION_PATH_PARTS = 2
    FIXED_FLAG_REGEX = re.compile(r'\s*,\s*<fixed>\s*$')

    def __init__(self, simhier):
        self.simhier = simhier
        self.ClearSelections()

    @classmethod
    def GetMinimumUniqueSuffix(cls, elem_path, elem_paths, min_parts=MINIMUM_CAPTION_PATH_PARTS):
        parts = elem_path.split('.')
        all_parts = [path.split('.') for path in elem_paths]

        for suffix_len in range(1, len(parts) + 1):
            my_suffix = parts[-suffix_len:]
            matches = sum(
                1 for other_parts in all_parts
                if len(other_parts) >= suffix_len and other_parts[-suffix_len:] == my_suffix
            )
            if matches == 1:
                display_len = max(min_parts, suffix_len)
                return '.'.join(parts[-display_len:])

        return elem_path

    @classmethod
    def ApplyPartialPathTooltip(cls, control, full_path, label_text, show_full_paths):
        if not show_full_paths and label_text.rstrip() != full_path:
            control.SetToolTip(full_path)
        else:
            control.UnsetToolTip()

    def ClearSelections(self):
        self.regex_replacements_by_elem_path_regex = OrderedDict()
        self.custom_captions = {}

    def SetCustomCaption(self, segment_key, caption):
        self.custom_captions[segment_key] = caption

    def RemoveCustomCaption(self, segment_key):
        self.custom_captions.pop(segment_key, None)

    def RemoveContainerCustomCaptions(self, elem_path):
        self.RemoveCustomCaption(elem_path)
        keys_to_remove = [
            k for k in self.custom_captions
            if k == elem_path or k.startswith(f"{elem_path}[")
        ]
        for k in keys_to_remove:
            self.custom_captions.pop(k, None)

    @classmethod
    def SplitFixedFlag(cls, caption):
        """Splits "P0, <fixed>" into ("P0", True). <fixed> means the bin is always
        shown with this caption, even if its data was never collected."""
        match = cls.FIXED_FLAG_REGEX.search(caption)
        if match:
            return caption[:match.start()], True
        return caption, False

    def GetCustomCaption(self, segment_key):
        caption = self.custom_captions.get(segment_key)
        if caption is None:
            return None
        return self.SplitFixedFlag(caption)[0]

    def GetFixedBins(self, elem_path, num_bins=None):
        """Returns the bins of elem_path marked "<fixed>" by a key like "path[1]" or
        "path[2-5]". Ranges ending in "end" need num_bins to be expanded. If num_bins
        is given, only bins below it are returned."""
        key_regex = re.compile(re.escape(elem_path) + r'\[(\d+)(?:-(\d+|end))?\]$')
        fixed_bins = set()
        for key, caption in self.custom_captions.items():
            match = key_regex.match(key)
            if not match or not self.SplitFixedFlag(caption)[1]:
                continue
            first = int(match.group(1))
            last = match.group(2)
            if last is None:
                last = first
            elif last == 'end':
                if num_bins is None:
                    continue
                last = num_bins - 1
            else:
                last = int(last)
            if num_bins is not None:
                last = min(last, num_bins - 1)
            fixed_bins.update(range(first, last + 1))
        return fixed_bins

    def GetCustomCaptions(self):
        return copy.deepcopy(self.custom_captions)

    def SetCustomCaptions(self, custom_captions):
        if isinstance(custom_captions, list):
            self.custom_captions = dict(custom_captions)
        elif isinstance(custom_captions, dict):
            self.custom_captions = copy.deepcopy(custom_captions)
        else:
            self.custom_captions = {}

    def ClearCustomCaptions(self):
        self.custom_captions = {}

    def SetElemPathRegexReplacement(self, elem_path_regex, regex_replacement):
        self.regex_replacements_by_elem_path_regex[elem_path_regex] = regex_replacement

    def SetElemPathRegexReplacements(self, regex_replacements_by_elem_path_regex):
        if isinstance(regex_replacements_by_elem_path_regex, list):
            regex_replacements_by_elem_path_regex = OrderedDict({x:x for x in regex_replacements_by_elem_path_regex})
        elif not isinstance(regex_replacements_by_elem_path_regex, OrderedDict):
            raise TypeError('Must be a list or an OrderedDict, not a regular unordered python dict.')

        self.regex_replacements_by_elem_path_regex = copy.deepcopy(regex_replacements_by_elem_path_regex)

    def GetElemPathRegexReplacements(self, as_list=False):
        d = copy.deepcopy(self.regex_replacements_by_elem_path_regex)
        if as_list:
            return list(d.items())

        return d

    def GetCaption(self, elem_path, bin_idx):
        is_scalar = elem_path in self.simhier.GetScalarStatsElemPaths() or elem_path in self.simhier.GetScalarStructsElemPaths()

        prefix = self.GetCaptionPrefix(elem_path)
        if is_scalar:
            return prefix
        return f'{prefix}[{bin_idx}]'

    def GetRangeCaption(self, elem_path, bin_idx):
        """Returns the caption of a range key like "path[2-end]" or "path[2-5]"
        covering bin_idx, or None. "end" means up to the queue's last bin. If
        several ranges cover the bin, the one starting closest to it wins."""
        range_key_regex = re.compile(re.escape(elem_path) + r'\[(\d+)-(\d+|end)\]$')
        best_first = -1
        best_caption = None
        for key, caption in self.custom_captions.items():
            match = range_key_regex.match(key)
            if not match:
                continue
            first = int(match.group(1))
            last = match.group(2)
            if first > bin_idx or (last != 'end' and bin_idx > int(last)):
                continue
            if first > best_first:
                best_first = first
                best_caption = self.SplitFixedFlag(caption)[0]
        return best_caption

    def GetCaptionPrefix(self, elem_path):
        # Check custom container-level caption first
        custom_prefix = self.GetCustomCaption(elem_path)
        if custom_prefix is not None:
            return custom_prefix

        # An elem_path that was added as-is (not a regex covering other paths)
        # registers itself as its own key/replacement. That exact self-match
        # must win before scanning other entries' regexes below, otherwise an
        # unrelated elem_path that happens to be a literal prefix of this one
        # (e.g. "top.foo" vs "top.foo_bar") can match first, since "."
        # in a regex matches any character, not just a literal dot.
        if elem_path in self.regex_replacements_by_elem_path_regex:
            replacements = self.regex_replacements_by_elem_path_regex[elem_path]
            if replacements == elem_path:
                return elem_path
            return replacements

        for regex, replacements in self.regex_replacements_by_elem_path_regex.items():
            if re.compile(regex).match(elem_path):
                return re.sub(regex, replacements, elem_path)

        return elem_path

    def GetAllMatchingElemPaths(self):
        # The display order follows the regex OrderedDict, but scalar leaves and
        # queue containers are both valid collectables. We therefore match against
        # the full item set rather than only container paths.
        item_elem_paths = self.simhier.GetItemElemPaths()

        elem_paths = []
        seen = set()
        for regex, _ in self.regex_replacements_by_elem_path_regex.items():
            if regex in item_elem_paths:
                if regex not in seen:
                    elem_paths.append(regex)
                    seen.add(regex)
                continue

            compiled = re.compile(regex)
            matched_any = False
            for elem_path in item_elem_paths:
                if elem_path in seen:
                    continue

                if compiled.match(elem_path):
                    elem_paths.append(elem_path)
                    seen.add(elem_path)
                    matched_any = True

            # Not a known elem path and doesn't match anything in the hierarchy either;
            # show it as-is (e.g. a bad/unknown path typed in manually) instead of
            # silently dropping it.
            if not matched_any and regex not in seen:
                elem_paths.append(regex)
                seen.add(regex)

        return elem_paths

    def GetRegex(self, elem_path):
        for regex, _ in self.regex_replacements_by_elem_path_regex.items():
            if re.compile(regex).match(elem_path):
                return regex

        return None

    def GetMatchingElemPaths(self, regex):
        elem_paths = []
        for elem_path in self.simhier.GetItemElemPaths():
            if re.compile(regex).match(elem_path):
                elem_paths.append(elem_path)

        return elem_paths

class Rasterizer:
    def __init__(self, frame, grid, widget, elem_path, bin_idx, row, detailed_pkt_col):
        self.frame = frame
        self.grid = grid
        self.widget = widget
        self.elem_path = elem_path
        self.bin_idx = bin_idx
        self.row = row
        self.detailed_pkt_col = detailed_pkt_col

    def Draw(self, elem_path, bin_idx, time_val, annos):
        if not annos:
            return

        assert elem_path == self.elem_path
        assert bin_idx == self.bin_idx

        auto_colorize_column = self.frame.data_retriever.GetAutoColorizeColumn(elem_path)
        auto_colorize_key = None
        for key, keyval in annos:
            if key == auto_colorize_column:
                auto_colorize_key = keyval
                break

        assert auto_colorize_key is not None
        auto_color = self.frame.widget_renderer.GetAutoColor(auto_colorize_key, elem_path)
        auto_label = self.frame.widget_renderer.GetAutoTag(auto_colorize_key, elem_path)

        anno = []
        for k, v in annos:
            if k == 'DID' and not self.widget.show_did:
                continue
            anno.append('{}({})'.format(k, v))

        stringized_tooltip = '\n'.join(anno)
        stringized_anno = ' '.join(anno)
        # Non-focus bins are color-only (tooltips are kept); their rows are too thin for text
        is_focus_bin = not self.widget.IsNonFocusBin(elem_path, bin_idx)

        tracked_annos = self.widget.tracked_annos
        show_border = auto_colorize_column in tracked_annos and tracked_annos[auto_colorize_column] == auto_colorize_key
        selected_clock = self.frame.playback_bar.clock_combobox.GetValue()
        clock_period = int(self.frame.playback_bar.clock_periods[selected_clock])
        time_cycle = int(time_val) // clock_period
        matches_search = self.frame.MatchesActiveSearch(elem_path, annos)

        for col in range(self.grid.GetNumberCols()):
            if not self.grid.IsColShown(col):
                break

            if self.widget._sample_col_by_time.get(time_val) == col:
                self.grid.SetCellValue(self.row, col, auto_label if is_focus_bin else '')
                self.grid.SetCellBackgroundColour(self.row, col, auto_color)
                if self.widget.enable_tooltips:
                    self.grid.SetCellToolTip(self.row, col, stringized_tooltip)

                border_width = 1 if show_border else self.grid.GetCellBorderWidth(self.row, col)
                border_side = wx.ALL if show_border else self.grid.GetCellBorderSide(self.row, col)
                self.grid.SetCellBorder(self.row, col, border_width, border_side)
                if matches_search:
                    self.widget.HighlightSearchMatch(self.row, [col])
                break

        if self.detailed_pkt_col != -1 and time_cycle == self.frame.playback_bar.GetCurrentCycle():
            def Strip(stringized_anno, string, replace):
                while string in stringized_anno:
                    stringized_anno = stringized_anno.replace(string, replace)
                return stringized_anno

            stringized_anno = Strip(stringized_anno, '((', '(')
            stringized_anno = Strip(stringized_anno, '))', ')')
            self.grid.SetCellValue(self.row, self.detailed_pkt_col, stringized_anno if is_focus_bin else '')
            self.grid.SetCellAlignment(self.row, self.detailed_pkt_col, wx.ALIGN_CENTER_VERTICAL)
            self.grid.SetCellBackgroundColour(self.row, self.detailed_pkt_col, auto_color)
            self.widget._detailed_pkt_tooltips[self.row] = stringized_tooltip
            if show_border:
                self.grid.SetCellBorder(self.row, self.detailed_pkt_col, 1, wx.ALL)
            if matches_search:
                self.widget.HighlightSearchMatch(self.row, [self.detailed_pkt_col])
