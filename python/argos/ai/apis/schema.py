# Schema inspection APIs for Argos AI agents.
import os, sqlite3

class SchemaInspector:
    """Read-only inspection of a SQLite database's schema: tables, columns,
    indexes, foreign keys, and primary keys.

    Every public method returns plain dicts/lists/primitives so results can
    be serialized directly into AI agent tool responses.
    """

    # Connect the inspector to a db (file path or sqlite3 connection)
    def __init__(self, db_file):
        assert isinstance(db_file, str)
        if not os.path.isfile(db_file):
            raise ValueError(f"Database file does not exist: {db_file}")
        self.__conn = sqlite3.connect(db_file)

    # --- internal helpers ---

    @staticmethod
    def __quote_ident(name):
        # Safely quote a table/index identifier for interpolation into PRAGMA/SQL
        # statements (sqlite3 does not support parameter binding for identifiers).
        return '"' + name.replace('"', '""') + '"'

    def __query(self, sql, params=()):
        cur = self.__conn.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]

    def __require_table(self, table):
        if not self.table_exists(table):
            raise ValueError(f"No such table: {table}")

    # --- Discovery ---

    def list_tables(self):
        """Return the names of all user-defined tables (excludes internal sqlite_* tables)."""
        rows = self.__query(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        return [row["name"] for row in rows]

    def table_exists(self, table):
        """Return True if a table with this name exists."""
        rows = self.__query(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1", (table,)
        )
        return len(rows) > 0

    # --- Columns ---

    def get_columns(self, table):
        """Return column metadata for a table, in declaration order.

        Each entry: {"name", "type", "not_null", "default", "primary_key", "pk_order", "hidden"}
        "pk_order" is the column's 1-based position within the primary key (None if not a PK column).
        "hidden" is True for generated/virtual columns (always False if the SQLite build
        does not support PRAGMA table_xinfo).
        """
        self.__require_table(table)
        ident = self.__quote_ident(table)
        try:
            rows = self.__query(f"PRAGMA table_xinfo({ident})")
        except sqlite3.OperationalError:
            rows = self.__query(f"PRAGMA table_info({ident})")
            for row in rows:
                row["hidden"] = 0

        columns = []
        for row in rows:
            columns.append({
                "name": row["name"],
                "type": row["type"],
                "not_null": bool(row["notnull"]),
                "default": row["dflt_value"],
                "primary_key": row["pk"] > 0,
                "pk_order": row["pk"] if row["pk"] > 0 else None,
                "hidden": bool(row["hidden"]),
            })
        return columns

    def get_column_names(self, table):
        """Return just the column names for a table, in declaration order."""
        return [col["name"] for col in self.get_columns(table)]

    # --- Primary key / row id ---

    def get_primary_key(self, table):
        """Return the primary key column names for a table, in key order."""
        pk_columns = [col for col in self.get_columns(table) if col["primary_key"]]
        pk_columns.sort(key=lambda col: col["pk_order"])
        return [col["name"] for col in pk_columns]

    def is_without_rowid(self, table):
        """Return True if the table was declared WITHOUT ROWID."""
        self.__require_table(table)
        rows = self.__query(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
        )
        sql = (rows[0]["sql"] or "") if rows else ""
        return "WITHOUT ROWID" in sql.upper()

    # --- Indexes ---

    def get_indexes(self, table):
        """Return index metadata for a table.

        Each entry: {"name", "unique", "partial", "origin", "columns"}
        where "columns" is a list of {"name", "desc", "collation"} in index key order,
        and "origin" is one of: "c" (CREATE INDEX), "u" (UNIQUE constraint),
        "pk" (PRIMARY KEY).
        """
        self.__require_table(table)
        indexes = []
        for idx in self.__query(f"PRAGMA index_list({self.__quote_ident(table)})"):
            idx_ident = self.__quote_ident(idx["name"])
            try:
                idx_cols = self.__query(f"PRAGMA index_xinfo({idx_ident})")
                columns = [
                    {"name": c["name"], "desc": bool(c["desc"]), "collation": c["coll"]}
                    for c in idx_cols
                    if c["name"] is not None and c["key"]
                ]
            except sqlite3.OperationalError:
                idx_cols = self.__query(f"PRAGMA index_info({idx_ident})")
                columns = [{"name": c["name"], "desc": False, "collation": None} for c in idx_cols]

            indexes.append({
                "name": idx["name"],
                "unique": bool(idx["unique"]),
                "partial": bool(idx["partial"]),
                "origin": idx["origin"],
                "columns": columns,
            })
        return indexes

    def get_indexed_columns(self, table):
        """Return the de-duplicated names of columns covered by any index on this
        table, in first-seen order."""
        seen = []
        for idx in self.get_indexes(table):
            for col in idx["columns"]:
                if col["name"] not in seen:
                    seen.append(col["name"])
        return seen

    # --- Foreign keys ---

    def get_foreign_keys(self, table):
        """Return foreign key metadata for a table.

        Each entry: {"column", "ref_table", "ref_column", "on_update", "on_delete"}
        """
        self.__require_table(table)
        fks = []
        for fk in self.__query(f"PRAGMA foreign_key_list({self.__quote_ident(table)})"):
            fks.append({
                "column": fk["from"],
                "ref_table": fk["table"],
                "ref_column": fk["to"],
                "on_update": fk["on_update"],
                "on_delete": fk["on_delete"],
            })
        return fks

    # --- Misc ---

    def get_row_count(self, table):
        """Return the number of rows currently in a table."""
        self.__require_table(table)
        rows = self.__query(f"SELECT COUNT(*) AS cnt FROM {self.__quote_ident(table)}")
        return rows[0]["cnt"]

    def describe_table(self, table):
        """Return a complete summary of a table: columns, primary key, indexes,
        foreign keys, row count, and the original CREATE TABLE statement."""
        self.__require_table(table)
        sql_rows = self.__query(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
        )
        return {
            "name": table,
            "columns": self.get_columns(table),
            "primary_key": self.get_primary_key(table),
            "without_rowid": self.is_without_rowid(table),
            "indexes": self.get_indexes(table),
            "foreign_keys": self.get_foreign_keys(table),
            "row_count": self.get_row_count(table),
            "sql": sql_rows[0]["sql"] if sql_rows else None,
        }

    def get_schema_summary(self):
        """Return describe_table() for every table in the database, keyed by table name."""
        return {table: self.describe_table(table) for table in self.list_tables()}
