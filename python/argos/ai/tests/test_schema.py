"""Tests for every SchemaInspector API (see ../apis/schema.py).

This test does not rely on real simulator output. Instead it:
  1. Compiles gen_schema_test_db.cpp, a small standalone program that uses
     SimDB's DatabaseManager to create a database exercising a variety of
     schema features (multiple column types/defaults, a UNIQUE column, single
     and compound indexes, a non-"Id" primary key, and -- via raw SQL -- a
     composite primary key, a WITHOUT ROWID table, a foreign key, and a
     descending unique index).
  2. Runs the compiled generator with os.system() to produce the database.
  3. Inspects the resulting database with SchemaInspector and verifies every
     API against the known schema.

Run with: python3 -m unittest python/argos/ai/tests/test_schema.py -v
(requires a C++17 compiler, and the SQLite3/zlib/Boost headers SimDB depends
on -- e.g. by running inside the project's "sparta-v3" conda environment).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "..", ".."))
INCLUDE_DIR = os.path.join(REPO_ROOT, "include")
APIS_DIR = os.path.join(REPO_ROOT, "python", "argos", "ai", "apis")
GENERATOR_SRC = os.path.join(THIS_DIR, "gen_schema_test_db.cpp")

sys.path.insert(0, APIS_DIR)
from schema import SchemaInspector  # noqa: E402  (import after sys.path setup)


def _compile_generator(binary_path):
    """Compile gen_schema_test_db.cpp into an executable at binary_path."""
    compiler = os.environ.get("CXX") or shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
    if compiler is None:
        raise unittest.SkipTest("No C++ compiler found (c++/g++/clang++); cannot run this test.")

    if not os.path.isdir(INCLUDE_DIR):
        raise unittest.SkipTest(f"Could not find SimDB's include/ directory at {INCLUDE_DIR}")

    cmd = [compiler, "-std=c++17", "-O0", "-I", INCLUDE_DIR]

    # SimDB depends on SQLite3, zlib, and Boost headers. The project's conda
    # environment (e.g. "sparta-v3") provides all three.
    conda_prefix = os.environ.get("CONDA_PREFIX")
    if conda_prefix:
        cmd += [
            "-isystem", os.path.join(conda_prefix, "include"),
            "-L", os.path.join(conda_prefix, "lib"),
            "-Wl,-rpath," + os.path.join(conda_prefix, "lib"),
        ]

    cmd += ["-o", binary_path, GENERATOR_SRC, "-lsqlite3", "-lz", "-pthread"]

    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"Failed to compile {GENERATOR_SRC} (is the project's conda environment, e.g. "
            f"\"sparta-v3\", activated?).\ncommand: {' '.join(cmd)}\n\n{result.stdout}"
        )


def _run_generator(binary_path, db_path):
    """Run the compiled generator with os.system(), producing the database at db_path."""
    status = os.system(f'"{binary_path}" "{db_path}"')
    exit_code = os.waitstatus_to_exitcode(status)
    if exit_code != 0:
        raise RuntimeError(f"Generator '{binary_path}' exited with code {exit_code}")
    if not os.path.isfile(db_path):
        raise RuntimeError(f"Generator did not produce a database file at {db_path}")


class SchemaInspectorTest(unittest.TestCase):
    """Exercises every SchemaInspector API against a generated SimDB database."""

    # Tables created by DatabaseManager itself, present on every SimDB database
    # regardless of this test's own schema.
    INTERNAL_TABLES = {"internal$SchemaTables", "internal$SchemaColumns", "internal$Pragmas"}
    USER_TABLES = {"Experiments", "Measurements", "Tags", "RawEvents"}

    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.mkdtemp(prefix="simdb_schema_test_")
        binary_path = os.path.join(cls.tmp_dir, "gen_schema_test_db")
        cls.db_path = os.path.join(cls.tmp_dir, "schema_test.db")

        _compile_generator(binary_path)
        _run_generator(binary_path, cls.db_path)

        cls.inspector = SchemaInspector(cls.db_path)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp_dir, ignore_errors=True)

    # --- list_tables / table_exists ---

    def test_list_tables(self):
        self.assertEqual(set(self.inspector.list_tables()), self.INTERNAL_TABLES | self.USER_TABLES)

    def test_table_exists(self):
        self.assertTrue(self.inspector.table_exists("Experiments"))
        self.assertTrue(self.inspector.table_exists("RawEvents"))
        self.assertFalse(self.inspector.table_exists("NoSuchTable"))

    # --- get_columns / get_column_names ---

    def test_get_columns_experiments(self):
        columns = {c["name"]: c for c in self.inspector.get_columns("Experiments")}
        self.assertEqual(list(columns.keys()), ["Id", "Name", "Seed", "Temperature", "Notes"])

        self.assertTrue(columns["Id"]["primary_key"])
        self.assertEqual(columns["Id"]["pk_order"], 1)

        self.assertFalse(columns["Name"]["primary_key"])
        self.assertIsNone(columns["Name"]["default"])

        self.assertEqual(columns["Seed"]["type"], "TEXT")  # SimDB maps uint64_t -> TEXT
        self.assertEqual(columns["Seed"]["default"], "42")

        self.assertEqual(columns["Temperature"]["type"], "REAL")
        self.assertIsNone(columns["Temperature"]["default"])

        self.assertEqual(columns["Notes"]["default"], "none")

        for col in columns.values():
            self.assertFalse(col["hidden"])
            self.assertFalse(col["not_null"])  # SimDB's own Schema API never emits NOT NULL

    def test_get_columns_raw_events(self):
        # RawEvents was created with raw SQL, so this also verifies that NOT NULL
        # and quoted string defaults are both surfaced exactly as declared.
        columns = {c["name"]: c for c in self.inspector.get_columns("RawEvents")}

        self.assertTrue(columns["EventId"]["not_null"])
        self.assertTrue(columns["SubId"]["not_null"])
        self.assertFalse(columns["ExperimentId"]["not_null"])
        self.assertEqual(columns["Payload"]["default"], "'unknown'")

        self.assertTrue(columns["EventId"]["primary_key"])
        self.assertEqual(columns["EventId"]["pk_order"], 1)
        self.assertTrue(columns["SubId"]["primary_key"])
        self.assertEqual(columns["SubId"]["pk_order"], 2)
        self.assertFalse(columns["ExperimentId"]["primary_key"])

    def test_get_column_names(self):
        self.assertEqual(
            self.inspector.get_column_names("Measurements"),
            ["Id", "ExperimentId", "MetricName", "MetricValue", "RawBytes"],
        )

    def test_get_columns_unknown_table_raises(self):
        with self.assertRaises(ValueError):
            self.inspector.get_columns("NoSuchTable")

    # --- get_primary_key / is_without_rowid ---

    def test_get_primary_key(self):
        self.assertEqual(self.inspector.get_primary_key("Experiments"), ["Id"])
        self.assertEqual(self.inspector.get_primary_key("Measurements"), ["Id"])
        self.assertEqual(self.inspector.get_primary_key("Tags"), ["TagName"])
        self.assertEqual(self.inspector.get_primary_key("RawEvents"), ["EventId", "SubId"])

    def test_is_without_rowid(self):
        self.assertFalse(self.inspector.is_without_rowid("Experiments"))
        self.assertFalse(self.inspector.is_without_rowid("Measurements"))
        self.assertFalse(self.inspector.is_without_rowid("Tags"))
        self.assertTrue(self.inspector.is_without_rowid("RawEvents"))

    # --- get_indexes / get_indexed_columns ---

    def test_get_indexes_experiments_unique_and_regular(self):
        indexes = self.inspector.get_indexes("Experiments")
        self.assertEqual(len(indexes), 2)
        by_origin = {idx["origin"]: idx for idx in indexes}

        unique_idx = by_origin["u"]  # from ensureUnique("Name")
        self.assertTrue(unique_idx["unique"])
        self.assertEqual([c["name"] for c in unique_idx["columns"]], ["Name"])

        regular_idx = by_origin["c"]  # from createIndexOn("Temperature")
        self.assertFalse(regular_idx["unique"])
        self.assertEqual([c["name"] for c in regular_idx["columns"]], ["Temperature"])

    def test_get_indexes_measurements_compound(self):
        indexes = self.inspector.get_indexes("Measurements")
        self.assertEqual(len(indexes), 1)
        self.assertEqual([c["name"] for c in indexes[0]["columns"]], ["ExperimentId", "MetricName"])

    def test_get_indexes_tags_pk_origin(self):
        # TagName is a TEXT primary key, so SQLite backs it with an autoindex
        # (unlike an INTEGER PRIMARY KEY, which aliases the rowid directly).
        indexes = self.inspector.get_indexes("Tags")
        self.assertEqual(len(indexes), 1)
        self.assertEqual(indexes[0]["origin"], "pk")
        self.assertTrue(indexes[0]["unique"])
        self.assertEqual([c["name"] for c in indexes[0]["columns"]], ["TagName"])

    def test_get_indexes_raw_events_desc_and_composite_pk(self):
        indexes = {idx["name"]: idx for idx in self.inspector.get_indexes("RawEvents")}
        self.assertEqual(len(indexes), 3)

        desc_idx = indexes["idx_raw_events_sub"]
        self.assertTrue(desc_idx["unique"])
        self.assertEqual(desc_idx["columns"], [{"name": "SubId", "desc": True, "collation": "BINARY"}])

        payload_idx = indexes["idx_raw_events_payload"]
        self.assertFalse(payload_idx["unique"])
        self.assertEqual([c["name"] for c in payload_idx["columns"]], ["Payload"])

        pk_idx = next(idx for idx in indexes.values() if idx["origin"] == "pk")
        self.assertTrue(pk_idx["unique"])
        self.assertEqual([c["name"] for c in pk_idx["columns"]], ["EventId", "SubId"])

    def test_get_indexed_columns(self):
        self.assertEqual(set(self.inspector.get_indexed_columns("Experiments")), {"Name", "Temperature"})
        self.assertEqual(set(self.inspector.get_indexed_columns("Measurements")), {"ExperimentId", "MetricName"})
        self.assertEqual(set(self.inspector.get_indexed_columns("Tags")), {"TagName"})
        self.assertEqual(set(self.inspector.get_indexed_columns("RawEvents")), {"Payload", "SubId", "EventId"})

    # --- get_foreign_keys ---

    def test_get_foreign_keys_no_fks(self):
        self.assertEqual(self.inspector.get_foreign_keys("Experiments"), [])
        self.assertEqual(self.inspector.get_foreign_keys("Measurements"), [])
        self.assertEqual(self.inspector.get_foreign_keys("Tags"), [])

    def test_get_foreign_keys_raw_events(self):
        fks = self.inspector.get_foreign_keys("RawEvents")
        self.assertEqual(len(fks), 1)
        self.assertEqual(fks[0]["column"], "ExperimentId")
        self.assertEqual(fks[0]["ref_table"], "Experiments")
        self.assertEqual(fks[0]["ref_column"], "Id")
        self.assertEqual(fks[0]["on_delete"], "CASCADE")
        self.assertEqual(fks[0]["on_update"], "SET NULL")

    # --- get_row_count ---

    def test_get_row_count(self):
        self.assertEqual(self.inspector.get_row_count("Experiments"), 3)
        self.assertEqual(self.inspector.get_row_count("Measurements"), 6)
        self.assertEqual(self.inspector.get_row_count("Tags"), 2)
        self.assertEqual(self.inspector.get_row_count("RawEvents"), 6)

    # --- describe_table / get_schema_summary ---

    def test_describe_table_matches_individual_apis(self):
        for table in self.USER_TABLES:
            desc = self.inspector.describe_table(table)
            self.assertEqual(desc["name"], table)
            self.assertEqual(desc["columns"], self.inspector.get_columns(table))
            self.assertEqual(desc["primary_key"], self.inspector.get_primary_key(table))
            self.assertEqual(desc["without_rowid"], self.inspector.is_without_rowid(table))
            self.assertEqual(desc["indexes"], self.inspector.get_indexes(table))
            self.assertEqual(desc["foreign_keys"], self.inspector.get_foreign_keys(table))
            self.assertEqual(desc["row_count"], self.inspector.get_row_count(table))
            self.assertIn("CREATE TABLE", desc["sql"].upper())

        self.assertIn("WITHOUT ROWID", self.inspector.describe_table("RawEvents")["sql"].upper())

    def test_get_schema_summary(self):
        summary = self.inspector.get_schema_summary()
        self.assertEqual(set(summary.keys()), set(self.inspector.list_tables()))
        for table, desc in summary.items():
            self.assertEqual(desc, self.inspector.describe_table(table))


if __name__ == "__main__":
    unittest.main()
