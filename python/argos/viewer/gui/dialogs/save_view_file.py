import wx

class SaveViewFileDlg(wx.Dialog):
    def __init__(self, prompt='Save to layout file?'):
        super().__init__(None, title='Save Layout')

        sizer = wx.BoxSizer(wx.VERTICAL)
        instruction = wx.StaticText(self, label=prompt)
        instruction.Wrap(400)
        sizer.Add(instruction, 0, wx.ALL | wx.ALIGN_CENTER, 10)

        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)

        # Save button
        save_btn = wx.Button(self, label="Save")
        save_btn.Bind(wx.EVT_BUTTON, lambda event: self.EndModal(wx.ID_YES))
        btn_sizer.Add(save_btn, 0, wx.ALL, 5)

        # Skip button
        skip_btn = wx.Button(self, label="Skip")
        skip_btn.Bind(wx.EVT_BUTTON, lambda event: self.EndModal(wx.ID_NO))
        btn_sizer.Add(skip_btn, 0, wx.ALL, 5)

        # Cancel button
        cancel_btn = wx.Button(self, label="Cancel")
        cancel_btn.Bind(wx.EVT_BUTTON, lambda event: self.EndModal(wx.ID_CANCEL))
        btn_sizer.Add(cancel_btn, 0, wx.ALL, 5)

        sizer.Add(btn_sizer, 0, wx.ALIGN_CENTER | wx.ALL, 10)
        self.SetSizer(sizer)
        self.Fit()
        self.Layout()
