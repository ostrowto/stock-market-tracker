cmake_minimum_required(VERSION 3.16)
project(stock_tracker_cpp_engine LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

add_executable(candle_engine candle_engine.cpp)
add_executable(hourly_analyzer hourly_analyzer_cli.cpp)

if(MSVC)
  target_compile_options(candle_engine PRIVATE /O2 /W4)
  target_compile_options(hourly_analyzer PRIVATE /O2 /W4)
else()
  target_compile_options(candle_engine PRIVATE -O3 -Wall -Wextra)
  target_compile_options(hourly_analyzer PRIVATE -O3 -Wall -Wextra)
endif()
