cmake_minimum_required(VERSION 3.20)
project(candidate_evaluation_replay LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
find_package(SQLite3 REQUIRED)

add_executable(replay src/main.cpp src/engine.cpp)
target_include_directories(replay PRIVATE src vendor)
target_link_libraries(replay PRIVATE SQLite3::SQLite3)
target_compile_options(replay PRIVATE -Wall -Wextra -Wpedantic)

enable_testing()
find_package(Python3 COMPONENTS Interpreter REQUIRED)
add_test(NAME replay_flow COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/tests/test_flow.py $<TARGET_FILE:replay>)
