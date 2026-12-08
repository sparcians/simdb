import copy
import unittest
from unittest.mock import Mock, patch

import wx
import wx.grid

from viewer.gui.widgets.grid import Grid
from viewer.gui.widgets.scheduling_lines import CaptionManager, SchedulingLinesWidget


class SchedulingLinesCaptionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.App.Get() or wx.App(False)

    def setUp(self):
        self.frame = wx.Frame(None)
        self.frame.TrackFont = lambda *args, **kwargs: wx.Font(
            12, wx.FONTFAMILY_MODERN, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
        self.widget = SchedulingLinesWidget.__new__(SchedulingLinesWidget)
        wx.Panel.__init__(self.widget, self.frame)
        self.widget.frame = self.frame
        simhier = Mock()
        simhier.GetItemElemPaths.return_value = ['foo']
        simhier.GetScalarStatsElemPaths.return_value = []
        simhier.GetScalarStructsElemPaths.return_value = []
        self.widget.caption_mgr = CaptionManager(simhier)
        self.widget.caption_mgr.SetElemPathRegexReplacement('foo', 'foo')
        self.widget._caption_elem_paths = ['foo']
        self.widget.focus_bins_overrides = {'foo': 2}
        self.widget.unfocused_bin_height = 2
        self.widget.enable_tooltips = False
        self.widget.show_detailed_queue_packets = False
        self.widget.scalar_row_by_elem_path = {}

    def tearDown(self):
        self.frame.Destroy()
        wx.Yield()

    def make_grid(self, bins, kind='bin'):
        self.widget._layouts_by_elem_path = {
            'foo': [{'kind': kind, 'bin': bin_idx} for bin_idx in bins]
        }
        self.widget.grid = Grid(self.widget, self.frame, len(bins) + 1, 2)
        self.widget.grid.HideRowLabels()
        self.widget._non_focus_rows = {
            row for row, bin_idx in enumerate(bins) if bin_idx >= 2
        }
        self.widget._SchedulingLinesWidget__SetElementCaptions(0)
        self.widget._SchedulingLinesWidget__SetNonFocusRowHeights()
        self.widget._SchedulingLinesWidget__SetCaptionColumnWidth()
        return self.widget.grid

    def test_merged_caption_preserves_bin_rows_and_tooltips(self):
        grid = self.make_grid([5, 4, 3, 2, 1, 0])
        self.assertEqual(grid.GetCellValue(0, 0).strip(), 'foo[5-2]')
        self.assertEqual(grid.GetCellSize(0, 0)[1:], (4, 1))
        self.assertEqual(grid.GetCellValue(4, 0).strip(), 'foo[1]')
        self.assertEqual(grid.GetCellValue(5, 0).strip(), 'foo[0]')
        for row, bin_idx in enumerate([5, 4, 3, 2]):
            self.assertEqual(grid.GetCellToolTip(row, 0), f'foo[{bin_idx}]')
            self.assertEqual(self.widget.rasterizers['foo', bin_idx].row, row)
            y = sum(grid.GetRowSize(i) for i in range(row))
            self.assertEqual(grid.YToRow(y + 1), row)
        dc = wx.ScreenDC()
        dc.SetFont(grid.cell_font)
        self.assertGreaterEqual(sum(grid.GetRowSize(row) for row in range(4)),
                                dc.GetTextExtent('Ag')[1] + 2)
        self.assertGreaterEqual(grid.GetColSize(0), dc.GetTextExtent('foo[5-2]')[0] + 6)
        draw_dc = Mock()
        rect = grid.CellToRect(0, 0)
        grid.renderer.cells[0][0].Draw(grid, draw_dc, rect)
        draw_dc.DrawLabel.assert_called_once_with(' foo[5-2]', rect, wx.ALIGN_TOP | wx.ALIGN_LEFT)

    def test_reversed_sparse_and_custom_captions(self):
        self.widget.caption_mgr.SetCustomCaption('foo', 'queue')
        self.widget.caption_mgr.SetCustomCaption('foo[3]', 'special')
        self.widget.caption_mgr.SetCustomCaption('foo[4-5]', 'upper')
        grid = self.make_grid([0, 1, 2, 3, 4, 5, 7])
        self.assertEqual(grid.GetCellValue(2, 0).strip(), 'queue[2]')
        self.assertEqual(grid.GetCellValue(3, 0).strip(), 'special')
        self.assertEqual(grid.GetCellValue(4, 0).strip(), 'upper[4-5]')
        self.assertEqual(grid.GetCellSize(4, 0)[1:], (2, 1))
        self.assertEqual(grid.GetCellValue(6, 0).strip(), 'queue[7]')
        self.assertEqual(grid.GetCellToolTip(3, 0), 'special\nfoo[3]')

    def test_uncollected_fixed_bins_have_a_range_caption(self):
        grid = self.make_grid([5, 4, 3, 2, 1, 0], kind='bad_path')
        self.assertEqual(grid.GetCellValue(0, 0).strip(), 'foo[5-2]')
        self.assertEqual(grid.GetCellValue(4, 0).strip(), 'foo[1]')
        self.assertEqual(grid.GetCellSize(0, 0)[1:], (4, 1))

    def test_merged_caption_paint_and_right_click(self):
        self.widget.unfocused_bin_height = 8
        grid = self.make_grid([5, 4, 3, 2, 1, 0])
        grid.Bind(wx.grid.EVT_GRID_CELL_RIGHT_CLICK,
                  self.widget._SchedulingLinesWidget__OnGridCellRightClick)
        self.frame.SetSize((500, 300))
        self.widget.SetSize((480, 280))
        grid.SetSize((460, 260))
        cell = grid.renderer.cells[0][0]
        with patch.object(cell, 'Draw', wraps=cell.Draw) as draw:
            self.frame.Show()
            grid.Refresh()
            wx.Yield()
            grid.Update()
            self.assertTrue(draw.called)
            self.assertGreaterEqual(draw.call_args.args[2].height,
                                    sum(grid.GetRowSize(row) for row in range(4)) - 1)

        with patch('viewer.gui.widgets.scheduling_lines.ShowCopyPathMenu') as menu:
            for row, bin_idx in enumerate([5, 4, 3, 2]):
                y = sum(grid.GetRowSize(i) for i in range(row)) + 1
                self.right_click(grid, 5, y)
                self.assertEqual(menu.call_args.args[1], f'foo[{bin_idx}]')

            grid.SetSize((300, 55))
            wx.Yield()
            grid.Scroll(0, 1)
            wx.Yield()
            self.assertEqual(grid.GetViewStart()[1], 1)
            y = sum(grid.GetRowSize(i) for i in range(3)) + 1
            x, y = grid.CalcScrolledPosition(5, y)
            self.right_click(grid, x, y)
            self.assertEqual(menu.call_args.args[1], 'foo[2]')

    @staticmethod
    def right_click(grid, x, y):
        for event_type in (wx.wxEVT_RIGHT_DOWN, wx.wxEVT_RIGHT_UP):
            event = wx.MouseEvent(event_type)
            event.SetPosition(wx.Point(x, y))
            event.SetEventObject(grid.GetGridWindow())
            grid.GetGridWindow().GetEventHandler().ProcessEvent(event)

    def test_separator_border_at_end_of_merged_caption(self):
        self.widget.caption_mgr.simhier.GetItemElemPaths.return_value = ['foo', 'bar']
        self.widget.caption_mgr.SetElemPathRegexReplacement('bar', 'bar')
        self.widget._caption_elem_paths = ['foo', 'bar']
        self.widget._layouts_by_elem_path = {
            'foo': [{'kind': 'bin', 'bin': i} for i in range(6)],
            'bar': [{'kind': 'no_data'}],
        }
        self.widget._num_data_rows = 7
        self.widget.grid = Grid(self.widget, self.frame, 8, 2)
        self.widget._SchedulingLinesWidget__SetElementCaptions(0)
        self.widget._SchedulingLinesWidget__DrawElementSeparatorBorders()
        grid = self.widget.grid
        self.assertEqual(grid.GetCellValue(2, 0).strip(), 'foo[2-5]')
        self.assertTrue(grid.GetCellBorderSide(2, 0) & wx.BOTTOM)
        self.assertTrue(grid.GetCellBorderSide(5, 1) & wx.BOTTOM)

    def test_renderer_gridlines_keep_borders_solid(self):
        grid = Grid(self.widget, self.frame, 3, 3)
        self.widget.grid = grid
        grid.SetRowMinimalAcceptableHeight(1)
        grid.SetColMinimalAcceptableWidth(1)
        for i in range(3):
            grid.SetRowSize(i, 10)
            grid.SetColSize(i, 10)
        grid.SetCellSize(0, 0, 2, 1)
        grid.SetCellBorder(0, 0, 1, wx.BOTTOM)
        grid.SetCellBorder(1, 1, 1, wx.BOTTOM)
        grid.SetCellBorder(1, 2, 1, wx.BOTTOM)
        grid.SetCellBorder(2, 1, 2, wx.ALL)
        grid.SetCellBackgroundColour(1, 1, (50, 80, 110))
        grid.EnableGridLines(False)
        grid.SetRendererGridLines(True, (180, 190, 200))

        def render():
            bitmap = wx.Bitmap(30, 30)
            dc = wx.MemoryDC(bitmap)
            dc.SetBackground(wx.Brush(wx.WHITE))
            dc.Clear()
            grid.Render(dc, (0, 0), (30, 30), (0, 0), (2, 2), 0)
            dc.SelectObject(wx.NullBitmap)
            return bitmap.ConvertToImage()

        def pixel(image, x, y):
            return image.GetRed(x, y), image.GetGreen(x, y), image.GetBlue(x, y)

        image = render()
        self.assertEqual([pixel(image, x, 19) for x in range(30)], [(0, 0, 0)] * 30)
        self.assertEqual(pixel(image, 1, 9), (255, 255, 255))
        self.assertEqual(pixel(image, 9, 9), (180, 190, 200))
        self.assertEqual(pixel(image, 15, 9), (180, 190, 200))
        self.assertEqual(pixel(image, 15, 15), (50, 80, 110))
        self.assertEqual(pixel(image, 10, 25), (0, 0, 0))
        self.assertEqual(pixel(image, 11, 25), (0, 0, 0))
        self.assertEqual(pixel(image, 12, 25), (255, 255, 255))

        grid.SetRendererGridLines(True, (20, 30, 40))
        self.assertEqual(pixel(render(), 15, 9), (20, 30, 40))
        grid.SetRendererGridLines(False, (20, 30, 40))
        image = render()
        self.assertEqual(pixel(image, 15, 9), (255, 255, 255))
        self.assertEqual(pixel(image, 15, 19), (0, 0, 0))

    def test_grid_rebuilds_when_layout_changes_without_shape_change(self):
        old_grid = self.make_grid([5, 4, 3, 2, 1, 0])
        self.widget.SetSizer(wx.BoxSizer(wx.VERTICAL))
        self.widget.GetSizer().Add(old_grid)
        self.widget._grid_layouts_by_elem_path = copy.deepcopy(self.widget._layouts_by_elem_path)
        self.widget._layouts_by_elem_path['foo'][0]['bin'] = 6
        self.widget.num_samples_before = 0
        self.widget.num_samples_after = 0
        self.widget._ranges = {}
        self.widget._prev_current_cycle_col = None
        self.widget._search_cell_borders = {}
        self.widget.minimize_grid_cells = False
        self.widget.show_grid_lines = True
        self.widget.grid_line_color = (180, 190, 200)
        self.widget.use_rel_cyc_labels = False
        self.frame.simhier = self.widget.caption_mgr.simhier
        self.frame.simhier.GetCollectionID.return_value = 1
        self.frame.dtype_inspector = Mock()
        self.frame.dtype_inspector.GetDataTypeForCollectionID.return_value = ''
        self.frame.playback_bar = Mock()
        self.frame.playback_bar.GetCurrentCycle.return_value = 10
        self.frame.playback_bar.clock_combobox.GetValue.return_value = 'clk'
        self.frame.playback_bar.clock_periods = {'clk': 1}
        self.frame.widget_renderer = Mock()
        self.frame.widget_renderer.start_tick = 0

        self.widget._SchedulingLinesWidget__RegenerateSchedulingLinesGrid(False)
        grid = self.widget.grid
        self.assertIsNot(grid, old_grid)
        self.assertEqual(grid.GetCellValue(0, 0).strip(), 'foo[6]')
        self.assertEqual(grid.GetCellValue(1, 0).strip(), 'foo[4-2]')
        self.assertEqual(grid.GetCellHighlightPenWidth(), 0)
        self.assertEqual(grid.GetCellHighlightROPenWidth(), 0)
        self.assertFalse(grid.GridLinesEnabled())
        self.assertEqual(grid.renderer.grid_line_colour, wx.Colour(180, 190, 200))
        self.assertGreater(grid.GetCellBorderWidth(0, 1), 0)
        self.widget._SchedulingLinesWidget__RasterizeAllCells()
        dc = wx.ScreenDC()
        dc.SetFont(grid.cell_font)
        self.assertGreaterEqual(sum(grid.GetRowSize(row) for row in range(1, 4)),
                                dc.GetTextExtent('Ag')[1] + 2)
        self.widget._SchedulingLinesWidget__RegenerateSchedulingLinesGrid(False)
        self.assertIs(self.widget.grid, grid)
        self.widget.ApplyUserSettings({'show_grid_lines': False, 'grid_line_color': (20, 30, 40)})
        self.assertIsNone(grid.renderer.grid_line_colour)
        self.widget.ApplyUserSettings({'show_grid_lines': True, 'grid_line_color': (20, 30, 40)})
        self.assertEqual(grid.renderer.grid_line_colour, wx.Colour(20, 30, 40))
        self.assertFalse(grid.GridLinesEnabled())


if __name__ == '__main__':
    unittest.main()
