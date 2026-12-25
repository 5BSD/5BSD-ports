cmake_minimum_required(VERSION 3.17)
project(pico_tools_probe NONE)
find_package(pioasm 2.3.1 REQUIRED CONFIG NO_CMAKE_FIND_ROOT_PATH)
find_package(picotool 2.3.0 REQUIRED CONFIG NO_CMAKE_FIND_ROOT_PATH)
add_custom_target(check_tools ALL
  COMMAND $<TARGET_FILE:pioasm> --version
  COMMAND $<TARGET_FILE:picotool> version
  VERBATIM)
