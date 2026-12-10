import wx


SAVE_TO_CURRENT = wx.NewIdRef()
SAVE_AS_AVF = wx.NewIdRef()
SAVE_AS_DB = wx.NewIdRef()


class SaveViewChoiceDlg(wx.Dialog):
    # If layout_name is given, a layout file is attached: offer to save back to it (or to a
    # new .alf) but never to the database. Otherwise offer the database (labeled with
    # db_name) or a new .alf.
    def __init__(self, prompt='Save layout?', layout_name=None, db_name='*.db'):
        super().__init__(None, title='Save Layout')

        sizer = wx.BoxSizer(wx.VERTICAL)
        instruction = wx.StaticText(self, label=prompt)
        instruction.Wrap(400)
        sizer.Add(instruction, 0, wx.ALL | wx.ALIGN_CENTER, 10)

        if layout_name:
            choices = [(layout_name, SAVE_TO_CURRENT), ('*.alf', SAVE_AS_AVF)]
        else:
            choices = [(db_name, SAVE_AS_DB), ('*.alf', SAVE_AS_AVF)]
        choices += [('Skip', wx.ID_NO), ('Cancel', wx.ID_CANCEL)]

        button_sizer = wx.BoxSizer(wx.HORIZONTAL)
        for label, result in choices:
            button = wx.Button(self, label=label)
            button.Bind(wx.EVT_BUTTON, lambda event, result=result: self.EndModal(result))
            button_sizer.Add(button, 0, wx.ALL, 5)

        sizer.Add(button_sizer, 0, wx.ALIGN_CENTER | wx.ALL, 10)
        self.SetSizer(sizer)
        self.Fit()
        self.Layout()