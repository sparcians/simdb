import os, yaml

class RecentDatabases:
    """Most-recently-used databases, each with the layout file that was last open on it.
    Persisted so it is shared across Argos sessions."""

    MAX_ENTRIES = 10

    def __init__(self, path=None):
        self._path = path or os.path.expanduser('~/.argos/recent_databases.yaml')

    def GetEntries(self):
        # Returns [(db_path, layout_path or None)], newest first. Always read from disk
        # so entries added by another Argos instance show up too.
        try:
            with open(self._path, 'r') as fin:
                data = yaml.safe_load(fin)
        except Exception:
            return []

        entries = []
        for item in data if isinstance(data, list) else []:
            if isinstance(item, dict) and isinstance(item.get('database'), str):
                layout = item.get('layout')
                entries.append((item['database'], layout if isinstance(layout, str) and layout else None))

        return entries[:self.MAX_ENTRIES]

    def Add(self, db_path, layout_path=None):
        # Records the database as the most recent one, replacing any earlier entry for it.
        db_path = os.path.abspath(db_path)
        layout_path = os.path.abspath(layout_path) if layout_path else None
        entries = [e for e in self.GetEntries() if e[0] != db_path]
        entries.insert(0, (db_path, layout_path))
        self.__Save(entries[:self.MAX_ENTRIES])

    def Remove(self, db_path):
        db_path = os.path.abspath(db_path)
        self.__Save([e for e in self.GetEntries() if e[0] != db_path])

    def __Save(self, entries):
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            with open(self._path, 'w') as fout:
                yaml.safe_dump([{'database': db, 'layout': layout} for db, layout in entries], fout)
        except OSError as ex:
            print (f"Error saving recent databases: '{ex}'")
