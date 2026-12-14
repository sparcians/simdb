#!/usr/bin/env python3

import wx, sys, argparse
from viewer.model.workspace import Workspace

class MyApp(wx.App):
    def OnInit(self):
        return True

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", "-d", help="Path to the database file. If omitted, Argos starts with no database open")
    parser.add_argument("--layout-file", "-l", help="Path to the layout file (*.alf) to load (requires --database)")
    parser.add_argument("--read-only", action="store_true", default=False, help="Open in read-only mode")
    args = parser.parse_args()

    if args.layout_file and not args.database:
        parser.error("--layout-file requires --database")

    app = MyApp()
    workspace = Workspace(args.database, args.layout_file, read_only=args.read_only)
    app.MainLoop()
