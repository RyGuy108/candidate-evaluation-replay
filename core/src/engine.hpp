#pragma once

#include <nlohmann/json.hpp>
#include <sqlite3.h>

#include <cstdint>
#include <optional>
#include <string>

namespace replay {
using Json = nlohmann::json;

class Store {
 public:
  explicit Store(const std::string& path);
  ~Store();
  Store(const Store&) = delete;
  Store& operator=(const Store&) = delete;

  Json append(const Json& input);
  Json history(const std::string& job_id, const std::string& candidate_id) const;
  Json state(const std::string& job_id, const std::string& candidate_id,
             std::optional<std::uint64_t> until = std::nullopt) const;
  Json create_snapshot(const std::string& job_id, const std::string& candidate_id,
                       std::uint64_t sequence);
  Json restore_snapshot(const std::string& job_id, const std::string& candidate_id,
                        std::uint64_t sequence,
                        std::optional<std::uint64_t> until = std::nullopt) const;
  Json candidates(const std::optional<std::string>& job_id) const;

 private:
  sqlite3* db_ = nullptr;
  void exec(const char* sql) const;
};

Json apply_event(Json state, const Json& event);
}  // namespace replay
