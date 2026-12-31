simdb_test(PipelineSnoopers main.cpp)
find_package(Boost REQUIRED CONFIG COMPONENTS serialization)
target_link_libraries(PipelineSnoopers PRIVATE Boost::serialization)
