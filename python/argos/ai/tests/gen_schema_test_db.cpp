// Generates a small, self-contained SQLite database exercising a variety of
// schema features (multiple column types/defaults, single and compound
// indexes, a UNIQUE column, a non-"Id" primary key, and -- via raw SQL -- a
// composite primary key, a WITHOUT ROWID table, a foreign key, and a
// descending unique index). This is used by test_schema.py to validate every
// SchemaInspector API against a real SimDB-created database.
//
// Usage: gen_schema_test_db <output_db_path>

#include "simdb/sqlite/DatabaseManager.hpp"
#include <iostream>

int main(int argc, char** argv)
{
    if (argc != 2)
    {
        std::cerr << "Usage: " << argv[0] << " <output_db_path>\n";
        return 1;
    }

    const std::string db_file = argv[1];

    using dt = simdb::SqlDataType;
    simdb::Schema schema;

    // "Experiments" -- default "Id" autoincrement primary key, a UNIQUE
    // column, a column with an integer default, and a single-column index.
    auto& experiments = schema.addTable("Experiments");
    experiments.addColumn("Name", dt::string_t);
    experiments.addColumn("Seed", dt::uint64_t);
    experiments.addColumn("Temperature", dt::double_t);
    experiments.addColumn("Notes", dt::string_t);
    experiments.ensureUnique("Name");
    experiments.setColumnDefaultValue("Seed", 42);
    experiments.setColumnDefaultValue("Notes", "none");
    experiments.createIndexOn("Temperature");

    // "Measurements" -- default "Id" primary key, a blob column, and a
    // compound (two-column) index.
    auto& measurements = schema.addTable("Measurements");
    measurements.addColumn("ExperimentId", dt::int32_t);
    measurements.addColumn("MetricName", dt::string_t);
    measurements.addColumn("MetricValue", dt::double_t);
    measurements.addColumn("RawBytes", dt::blob_t);
    measurements.createCompoundIndexOn({"ExperimentId", "MetricName"});

    // "Tags" -- primary key is an explicit TEXT column (not the default "Id").
    auto& tags = schema.addTable("Tags");
    tags.addColumn("TagName", dt::string_t);
    tags.addColumn("Description", dt::string_t);
    tags.setColumnDefaultValue("Description", "unlabeled");
    tags.setPrimaryKey("TagName");

    simdb::DatabaseManager db_mgr(db_file, true);
    db_mgr.appendSchema(schema);

    auto exp1 = db_mgr.INSERT(SQL_TABLE("Experiments"), SQL_COLUMNS("Name", "Seed", "Temperature", "Notes"),
                              SQL_VALUES("alpha", (uint64_t)111, 36.6, "stable"));
    auto exp2 = db_mgr.INSERT(SQL_TABLE("Experiments"), SQL_COLUMNS("Name", "Seed", "Temperature", "Notes"),
                              SQL_VALUES("beta", (uint64_t)222, 37.1, "noisy"));
    auto exp3 = db_mgr.INSERT(SQL_TABLE("Experiments"), SQL_COLUMNS("Name", "Seed", "Temperature", "Notes"),
                              SQL_VALUES("gamma", (uint64_t)333, 35.9, "quiet"));

    auto meas_inserter = db_mgr.prepareINSERT(SQL_TABLE("Measurements"),
                                              SQL_COLUMNS("ExperimentId", "MetricName", "MetricValue", "RawBytes"));

    const int32_t exp_ids[3] = {exp1->getId(), exp2->getId(), exp3->getId()};
    const char* metric_names[2] = {"latency", "throughput"};
    const double metric_values[2] = {12.3, 45.6};

    for (const auto exp_id : exp_ids)
    {
        for (size_t m = 0; m < 2; ++m)
        {
            meas_inserter->setColumnValue(0, exp_id);
            meas_inserter->setColumnValue(1, metric_names[m]);
            meas_inserter->setColumnValue(2, metric_values[m]);
            meas_inserter->setColumnValue(3, std::vector<int>{(int)m, exp_id});
            meas_inserter->createRecord();
        }
    }

    db_mgr.INSERT(SQL_TABLE("Tags"), SQL_COLUMNS("TagName", "Description"), SQL_VALUES("fast", "quick experiments"));
    db_mgr.INSERT(SQL_TABLE("Tags"), SQL_COLUMNS("TagName", "Description"), SQL_VALUES("slow", "long running"));

    // "RawEvents" is created with raw SQL (outside of the Schema/Table API) in
    // order to exercise schema features that SimDB's own schema system does
    // not support: a composite primary key, WITHOUT ROWID, and a foreign key.
    db_mgr.EXECUTE("CREATE TABLE RawEvents ("
                   "EventId INTEGER NOT NULL, "
                   "SubId INTEGER NOT NULL, "
                   "ExperimentId INTEGER, "
                   "Payload TEXT DEFAULT 'unknown', "
                   "PRIMARY KEY (EventId, SubId), "
                   "FOREIGN KEY (ExperimentId) REFERENCES Experiments(Id) ON DELETE CASCADE ON UPDATE SET NULL"
                   ") WITHOUT ROWID");

    // Unique, descending-order index -- not expressible via the Schema/Table API.
    db_mgr.EXECUTE("CREATE UNIQUE INDEX idx_raw_events_sub ON RawEvents(SubId DESC)");
    db_mgr.EXECUTE("CREATE INDEX idx_raw_events_payload ON RawEvents(Payload)");

    // SubId must be globally unique (it has its own unique index, separate from
    // the composite (EventId, SubId) primary key), so use a running counter.
    int next_sub_id = 1;
    for (const auto exp_id : exp_ids)
    {
        for (int i = 0; i < 2; ++i)
        {
            const std::string payload = (i == 0) ? "start" : "end";
            const std::string event_id = std::to_string(exp_id);
            const std::string sub_id_str = std::to_string(next_sub_id++);
            const std::string exp_id_str = std::to_string(exp_id);
            db_mgr.EXECUTE("INSERT INTO RawEvents (EventId, SubId, ExperimentId, Payload) VALUES (" + event_id + ", " +
                           sub_id_str + ", " + exp_id_str + ", '" + payload + "')");
        }
    }

    std::cout << "Generated schema test database: " << db_mgr.getDatabaseFilePath() << std::endl;
    return 0;
}
