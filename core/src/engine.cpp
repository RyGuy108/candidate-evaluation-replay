#include "engine.hpp"

#include <chrono>
#include <regex>
#include <stdexcept>
#include <unordered_set>

namespace replay {
namespace {
using namespace std::string_literals;

void require(bool condition, const std::string& message) {
  if (!condition) throw std::runtime_error(message);
}

std::string field(const Json& value, const char* key, std::size_t limit = 2000) {
  require(value.is_object() && value.contains(key) && value.at(key).is_string(),
          std::string("Missing or invalid ") + key);
  auto text = value.at(key).get<std::string>();
  require(!text.empty() && text.size() <= limit, std::string("Invalid ") + key);
  return text;
}

void identifier(const std::string& value) {
  static const std::regex safe("^[A-Za-z0-9._:-]{1,120}$");
  require(std::regex_match(value, safe), "Invalid identifier");
}

Json references(const Json& payload, const Json& evidence, bool required) {
  require(payload.contains("evidenceRefs") && payload.at("evidenceRefs").is_array(),
          "evidenceRefs must be an array");
  Json refs = Json::array();
  std::unordered_set<std::string> seen;
  for (const auto& ref : payload.at("evidenceRefs")) {
    require(ref.is_string(), "Evidence reference must be a string");
    auto id = ref.get<std::string>();
    require(evidence.contains(id), "Evidence reference does not exist: " + id);
    require(seen.insert(id).second, "Duplicate evidence reference");
    refs.push_back(id);
  }
  require(!required || !refs.empty(), "A finding needs cited evidence");
  return refs;
}

void check_status(const std::string& status, bool reviewer) {
  require(status == "strong" || status == "partial" || status == "weak" ||
              status == "unknown" || (reviewer && status == "needs_review"),
          "Invalid status");
}

struct Statement {
  sqlite3_stmt* ptr = nullptr;
  Statement(sqlite3* db, const char* sql) {
    if (sqlite3_prepare_v2(db, sql, -1, &ptr, nullptr) != SQLITE_OK)
      throw std::runtime_error(sqlite3_errmsg(db));
  }
  ~Statement() { sqlite3_finalize(ptr); }
  void bind(int index, const std::string& value) {
    if (sqlite3_bind_text(ptr, index, value.c_str(), -1, SQLITE_TRANSIENT) != SQLITE_OK)
      throw std::runtime_error("Could not bind SQLite value");
  }
  void bind(int index, std::int64_t value) {
    if (sqlite3_bind_int64(ptr, index, value) != SQLITE_OK)
      throw std::runtime_error("Could not bind SQLite number");
  }
  int step() {
    int result = sqlite3_step(ptr);
    if (result != SQLITE_ROW && result != SQLITE_DONE)
      throw std::runtime_error(sqlite3_errmsg(sqlite3_db_handle(ptr)));
    return result;
  }
};

std::string column(sqlite3_stmt* stmt, int index) {
  const auto* value = sqlite3_column_text(stmt, index);
  return value ? reinterpret_cast<const char*>(value) : "";
}
}  // namespace

Json apply_event(Json state, const Json& event) {
  require(event.is_object(), "Event must be an object");
  require(event.value("schemaVersion", 0) == 1, "Unsupported event schema version");
  const auto type = field(event, "type", 60);
  const auto candidate_id = field(event, "candidateId", 120);
  const auto job_id = field(event, "jobId", 120);
  identifier(candidate_id);
  identifier(job_id);
  require(event.contains("payload") && event.at("payload").is_object(),
          "Event payload must be an object");
  const auto& p = event.at("payload");
  if (type == "candidate_submitted") {
    require(state.is_null(), "Candidate already submitted");
    require(!p.contains("criteriaVersion") ||
                (p.at("criteriaVersion").is_number_unsigned() &&
                 p.at("criteriaVersion").get<std::uint64_t>() > 0),
            "criteriaVersion must be a positive integer");
    const auto criteria_version = p.value("criteriaVersion", std::uint64_t{1});
    require(p.contains("criteria") && p.at("criteria").is_array() &&
                !p.at("criteria").empty() && p.at("criteria").size() <= 30,
            "Criteria must contain 1 to 30 items");
    Json criteria = Json::array();
    std::unordered_set<std::string> ids;
    for (const auto& c : p.at("criteria")) {
      auto id = field(c, "id", 120);
      identifier(id);
      require(ids.insert(id).second, "Duplicate criterion id");
      criteria.push_back({{"id", id}, {"label", field(c, "label", 200)}});
    }
    state = {{"candidateId", candidate_id}, {"jobId", job_id},
             {"candidateName", field(p, "candidateName", 200)},
             {"roleTitle", field(p, "roleTitle", 200)},
             {"criteriaVersion", criteria_version}, {"criteria", criteria},
             {"evidence", Json::object()},
             {"findings", Json::object()}, {"completed", false}};
  } else {
    require(state.is_object(), "Candidate submission must be first");
    require(state.at("candidateId") == candidate_id && state.at("jobId") == job_id,
            "Event belongs to a different candidate or job");
    if (type == "evidence_extracted") {
      require(!state.at("completed").get<bool>(), "Evaluation is complete");
      auto id = field(p, "evidenceId", 120);
      identifier(id);
      require(!state.at("evidence").contains(id), "Evidence id already exists");
      auto url = field(p, "sourceUrl", 2048);
      require(url.starts_with("https://") || url.starts_with("http://"),
              "Evidence source must be an HTTP URL");
      Json item = {{"evidenceId", id}, {"kind", field(p, "kind", 40)},
                   {"summary", field(p, "summary", 4000)}, {"sourceUrl", url}};
      if (p.contains("sourcePath")) item["sourcePath"] = field(p, "sourcePath", 500);
      if (p.contains("sourceRevision"))
        item["sourceRevision"] = field(p, "sourceRevision", 120);
      state["evidence"][id] = item;
    } else if (type == "criterion_evaluated" || type == "reviewer_override") {
      const auto criterion_id = field(p, "criterionId", 120);
      bool known = false;
      for (const auto& c : state.at("criteria"))
        if (c.at("id") == criterion_id) known = true;
      require(known, "Unknown criterion id");
      auto status = field(p, "status", 40);
      check_status(status, type == "reviewer_override");
      auto reason = field(p, "reason", 2000);
      auto refs = references(p, state.at("evidence"),
                             status != "unknown" && status != "needs_review");
      if (type == "criterion_evaluated") {
        require(!state.at("completed").get<bool>(), "Evaluation is complete");
        require(!state.at("findings").contains(criterion_id), "Criterion already evaluated");
        state["findings"][criterion_id] = {
            {"criterionId", criterion_id},
            {"ai", {{"status", status}, {"reason", reason}, {"evidenceRefs", refs}}},
            {"effective", {{"status", status}, {"reason", reason}, {"evidenceRefs", refs}}}};
      } else {
        require(state.at("completed").get<bool>(), "Complete evaluation before review");
        require(state.at("findings").contains(criterion_id), "Criterion was not evaluated");
        auto reviewer = field(p, "reviewer", 200);
        state["findings"][criterion_id]["effective"] = {
            {"status", status}, {"reason", reason}, {"evidenceRefs", refs},
            {"reviewer", reviewer}, {"eventId", event.at("eventId")}};
      }
    } else if (type == "evaluation_completed") {
      require(!state.at("completed").get<bool>(), "Evaluation already complete");
      require(state.at("findings").size() == state.at("criteria").size(),
              "Evaluate every criterion before completion");
      state["completed"] = true;
    } else {
      throw std::runtime_error("Unknown event type: " + type);
    }
  }
  state["lastSequence"] = event.at("sequence");
  return state;
}

Store::Store(const std::string& path) {
  if (sqlite3_open(path.c_str(), &db_) != SQLITE_OK) {
    std::string error = sqlite3_errmsg(db_);
    sqlite3_close(db_);
    db_ = nullptr;
    throw std::runtime_error(error);
  }
  sqlite3_busy_timeout(db_, 5000);
  exec("PRAGMA foreign_keys = ON");
  exec("CREATE TABLE IF NOT EXISTS evaluation_events ("
       "event_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL, job_id TEXT NOT NULL,"
       "sequence INTEGER NOT NULL CHECK(sequence > 0), timestamp_ms INTEGER NOT NULL,"
       "schema_version INTEGER NOT NULL CHECK(schema_version = 1),"
       "event_type TEXT NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)),"
       "UNIQUE(job_id, candidate_id, sequence))");
  Statement schema(db_, "SELECT sql FROM sqlite_master WHERE type = 'table' "
                        "AND name = 'evaluation_events'");
  require(schema.step() == SQLITE_ROW, "Event table is missing");
  static const std::regex old_key(
      R"(UNIQUE\s*\(\s*candidate_id\s*,\s*sequence\s*\))",
      std::regex_constants::icase);
  require(!std::regex_search(column(schema.ptr, 0), old_key),
          "Legacy event database uses candidate-only sequences; preserve it and import "
          "events into a new database");
  exec("CREATE INDEX IF NOT EXISTS events_by_job ON evaluation_events(job_id, candidate_id)");
  exec("CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON evaluation_events "
       "BEGIN SELECT RAISE(ABORT, 'events are append-only'); END");
  exec("CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON evaluation_events "
       "BEGIN SELECT RAISE(ABORT, 'events are append-only'); END");
  exec("CREATE TABLE IF NOT EXISTS evaluation_snapshots ("
       "job_id TEXT NOT NULL, candidate_id TEXT NOT NULL, sequence INTEGER NOT NULL "
       "CHECK(sequence > 0), event_id TEXT NOT NULL REFERENCES evaluation_events(event_id),"
       "state TEXT NOT NULL CHECK(json_valid(state)),"
       "PRIMARY KEY(job_id, candidate_id, sequence))");
  exec("CREATE TRIGGER IF NOT EXISTS snapshots_no_update BEFORE UPDATE ON evaluation_snapshots "
       "BEGIN SELECT RAISE(ABORT, 'snapshots are immutable'); END");
  exec("CREATE TRIGGER IF NOT EXISTS snapshots_no_delete BEFORE DELETE ON evaluation_snapshots "
       "BEGIN SELECT RAISE(ABORT, 'snapshots are immutable'); END");
}

Store::~Store() { if (db_) sqlite3_close(db_); }

void Store::exec(const char* sql) const {
  char* message = nullptr;
  if (sqlite3_exec(db_, sql, nullptr, nullptr, &message) != SQLITE_OK) {
    std::string error = message ? message : sqlite3_errmsg(db_);
    sqlite3_free(message);
    throw std::runtime_error(error);
  }
}

Json Store::history(const std::string& job_id, const std::string& candidate_id) const {
  Statement query(db_, "SELECT event_id, candidate_id, job_id, sequence, timestamp_ms,"
                       "schema_version, event_type, payload FROM evaluation_events "
                       "WHERE job_id = ? AND candidate_id = ? ORDER BY sequence");
  query.bind(1, job_id);
  query.bind(2, candidate_id);
  Json events = Json::array();
  while (query.step() == SQLITE_ROW) {
    auto* row = query.ptr;
    events.push_back({{"eventId", column(row, 0)}, {"candidateId", column(row, 1)},
                      {"jobId", column(row, 2)}, {"sequence", sqlite3_column_int64(row, 3)},
                      {"timestampMs", sqlite3_column_int64(row, 4)},
                      {"schemaVersion", sqlite3_column_int(row, 5)},
                      {"type", column(row, 6)}, {"payload", Json::parse(column(row, 7))}});
  }
  return events;
}

Json Store::state(const std::string& job_id, const std::string& candidate_id,
                  std::optional<std::uint64_t> until) const {
  Json current = nullptr;
  std::uint64_t expected = 1;
  auto events = history(job_id, candidate_id);
  if (until && !events.empty())
    require(*until <= events.size(), "Replay target is beyond the candidate history");
  for (const auto& event : events) {
    auto sequence = event.at("sequence").get<std::uint64_t>();
    require(sequence == expected++, "Event sequence has a gap");
    if (until && sequence > *until) break;
    current = apply_event(std::move(current), event);
  }
  return current;
}

Json Store::create_snapshot(const std::string& job_id, const std::string& candidate_id,
                            std::uint64_t sequence) {
  require(sequence > 0, "Snapshot sequence must be positive");
  exec("BEGIN IMMEDIATE");
  try {
    auto events = history(job_id, candidate_id);
    require(sequence <= events.size(), "Snapshot sequence is beyond the candidate history");
    auto snapshot_state = state(job_id, candidate_id, sequence);
    const auto event_id = events.at(sequence - 1).at("eventId").get<std::string>();
    Statement existing(db_, "SELECT event_id, state FROM evaluation_snapshots "
                            "WHERE job_id = ? AND candidate_id = ? AND sequence = ?");
    existing.bind(1, job_id);
    existing.bind(2, candidate_id);
    existing.bind(3, static_cast<std::int64_t>(sequence));
    if (existing.step() == SQLITE_ROW) {
      require(column(existing.ptr, 0) == event_id &&
                  Json::parse(column(existing.ptr, 1)) == snapshot_state,
              "Existing snapshot differs from replayed history");
    } else {
      Statement insert(db_, "INSERT INTO evaluation_snapshots "
                            "(job_id, candidate_id, sequence, event_id, state) "
                            "VALUES (?, ?, ?, ?, ?)");
      insert.bind(1, job_id);
      insert.bind(2, candidate_id);
      insert.bind(3, static_cast<std::int64_t>(sequence));
      insert.bind(4, event_id);
      insert.bind(5, snapshot_state.dump());
      insert.step();
    }
    exec("COMMIT");
    return {{"jobId", job_id}, {"candidateId", candidate_id},
            {"sequence", sequence}, {"eventId", event_id}, {"state", snapshot_state}};
  } catch (...) {
    try { exec("ROLLBACK"); } catch (...) {}
    throw;
  }
}

Json Store::restore_snapshot(const std::string& job_id, const std::string& candidate_id,
                             std::uint64_t sequence,
                             std::optional<std::uint64_t> until) const {
  require(!until || *until >= sequence, "Replay target precedes snapshot");
  Statement snapshot(db_, "SELECT event_id, state FROM evaluation_snapshots "
                          "WHERE job_id = ? AND candidate_id = ? AND sequence = ?");
  snapshot.bind(1, job_id);
  snapshot.bind(2, candidate_id);
  snapshot.bind(3, static_cast<std::int64_t>(sequence));
  require(snapshot.step() == SQLITE_ROW, "Snapshot not found");
  const auto event_id = column(snapshot.ptr, 0);
  Json current = Json::parse(column(snapshot.ptr, 1));
  require(current.is_object() && current.value("jobId", std::string{}) == job_id &&
              current.value("candidateId", std::string{}) == candidate_id &&
              current.value("lastSequence", std::uint64_t{0}) == sequence,
          "Snapshot state does not match its key");
  require(current == state(job_id, candidate_id, sequence),
          "Snapshot state differs from replayed history");
  auto events = history(job_id, candidate_id);
  require(sequence <= events.size() && events.at(sequence - 1).at("eventId") == event_id,
          "Snapshot no longer matches event history");
  if (until) require(*until <= events.size(), "Replay target is beyond the candidate history");
  for (std::size_t index = sequence; index < events.size(); ++index) {
    const auto& event = events.at(index);
    require(event.at("sequence").get<std::uint64_t>() == index + 1,
            "Event sequence has a gap");
    if (until && index + 1 > *until) break;
    current = apply_event(std::move(current), event);
  }
  return current;
}

Json Store::append(const Json& input) {
  const auto event_id = field(input, "eventId", 120);
  identifier(event_id);
  const auto candidate_id = field(input, "candidateId", 120);
  const auto job_id = field(input, "jobId", 120);
  identifier(candidate_id);
  identifier(job_id);
  require(input.contains("payload") && input.at("payload").is_object(),
          "Event payload must be an object");
  const auto type = field(input, "type", 60);
  exec("BEGIN IMMEDIATE");
  try {
    Statement existing(db_, "SELECT candidate_id, job_id, sequence, timestamp_ms,"
                            "event_type, payload FROM evaluation_events WHERE event_id = ?");
    existing.bind(1, event_id);
    if (existing.step() == SQLITE_ROW) {
      auto* row = existing.ptr;
      require(column(row, 0) == candidate_id && column(row, 1) == job_id &&
                  column(row, 4) == type && Json::parse(column(row, 5)) == input.at("payload"),
              "Event id is already used for different content");
      Json event = {{"eventId", event_id}, {"candidateId", candidate_id},
                    {"jobId", job_id}, {"sequence", sqlite3_column_int64(row, 2)},
                    {"timestampMs", sqlite3_column_int64(row, 3)},
                    {"schemaVersion", 1}, {"type", type}, {"payload", input.at("payload")}};
      exec("COMMIT");
      return event;
    }
    auto events = history(job_id, candidate_id);
    const auto sequence = events.size() + 1;
    if (input.contains("expectedSequence")) {
      require(input.at("expectedSequence").is_number_unsigned() &&
                  input.at("expectedSequence").get<std::uint64_t>() == events.size(),
              "History changed; reload before saving the review");
    }
    const auto timestamp = std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::system_clock::now().time_since_epoch()).count();
    Json event = {{"eventId", event_id}, {"candidateId", candidate_id},
                  {"jobId", job_id}, {"sequence", sequence}, {"timestampMs", timestamp},
                  {"schemaVersion", 1}, {"type", type}, {"payload", input.at("payload")}};
    auto next = state(job_id, candidate_id);
    auto validated = apply_event(std::move(next), event);
    if (type == "candidate_submitted") {
      Statement versions(db_, "SELECT payload FROM evaluation_events "
                              "WHERE job_id = ? AND event_type = 'candidate_submitted'");
      versions.bind(1, job_id);
      while (versions.step() == SQLITE_ROW) {
        auto prior = Json::parse(column(versions.ptr, 0));
        const auto prior_version = prior.value("criteriaVersion", std::uint64_t{1});
        if (prior_version == validated.at("criteriaVersion"))
          require(prior.at("criteria") == input.at("payload").at("criteria"),
                  "A criteria version must have the same definition for every candidate in a job");
      }
    }
    Statement insert(db_, "INSERT INTO evaluation_events "
                          "(event_id, candidate_id, job_id, sequence, timestamp_ms,"
                          "schema_version, event_type, payload) VALUES (?, ?, ?, ?, ?, 1, ?, ?)");
    insert.bind(1, event_id);
    insert.bind(2, candidate_id);
    insert.bind(3, job_id);
    insert.bind(4, static_cast<std::int64_t>(sequence));
    insert.bind(5, timestamp);
    insert.bind(6, type);
    insert.bind(7, input.at("payload").dump());
    insert.step();
    exec("COMMIT");
    return event;
  } catch (...) {
    try { exec("ROLLBACK"); } catch (...) {}
    throw;
  }
}

Json Store::candidates(const std::optional<std::string>& job_id) const {
  Statement query(db_, "SELECT job_id, candidate_id FROM evaluation_events "
                       "WHERE event_type = 'candidate_submitted' AND (? IS NULL OR job_id = ?) "
                       "ORDER BY job_id, candidate_id");
  if (job_id) {
    query.bind(1, *job_id);
    query.bind(2, *job_id);
  }
  Json out = Json::array();
  while (query.step() == SQLITE_ROW)
    out.push_back(state(column(query.ptr, 0), column(query.ptr, 1)));
  return out;
}
}  // namespace replay
