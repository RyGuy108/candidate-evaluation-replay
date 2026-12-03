#include "engine.hpp"

#include <fstream>
#include <iostream>
#include <optional>
#include <stdexcept>
#include <string>

int main(int argc, char** argv) {
  try {
    if (argc < 3) throw std::runtime_error("usage: replay DB append|import|history|state|candidates [argument]");
    replay::Store store(argv[1]);
    const std::string command = argv[2];
    replay::Json result;
    if (command == "append") {
      replay::Json event;
      std::cin >> event;
      result = store.append(event);
    } else if (command == "import") {
      if (argc != 4) throw std::runtime_error("import needs a JSON file");
      std::ifstream file(argv[3]);
      if (!file) throw std::runtime_error("Cannot open import file");
      replay::Json events;
      file >> events;
      if (!events.is_array()) throw std::runtime_error("Import file must be an array");
      for (const auto& event : events) store.append(event);
      result = {{"imported", events.size()}};
    } else if (command == "history") {
      if (argc != 5) throw std::runtime_error("history needs a job id and candidate id");
      result = store.history(argv[3], argv[4]);
    } else if (command == "state") {
      if (argc < 5 || argc > 6) throw std::runtime_error("state needs a job id, candidate id and optional sequence");
      std::optional<std::uint64_t> until;
      if (argc == 6) until = std::stoull(argv[5]);
      result = store.state(argv[3], argv[4], until);
    } else if (command == "candidates") {
      result = store.candidates(argc == 4 ? std::optional<std::string>(argv[3]) : std::nullopt);
    } else {
      throw std::runtime_error("Unknown command");
    }
    std::cout << result.dump() << '\n';
    return 0;
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
