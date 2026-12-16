cmake_minimum_required(VERSION 3.20)

project(Nova
    VERSION 0.1.2
    LANGUAGES CXX
)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if(NOT WIN32)
    message(FATAL_ERROR "NOVA currently supports Windows only.")
endif()

find_package(CURL REQUIRED)
find_package(nlohmann_json REQUIRED)
add_library(NovaSpeech STATIC src/speech_output.cpp src/voice_interrupt.cpp)
target_include_directories(NovaSpeech PUBLIC src)
target_link_libraries(NovaSpeech PUBLIC CURL::libcurl nlohmann_json::nlohmann_json winmm sapi ole32 uuid bcrypt)

add_executable(Nova
    src/main.cpp
    src/twring_input.cpp
    src/env_loader.cpp
    src/runtime_supervisor.cpp
    src/logger.cpp
    src/input_normalizer.cpp
    src/part_a_bridge.cpp
    src/keyboard_input.cpp
    src/input_coordinator.cpp
    src/request_classifier.cpp
    src/conversation_handler.cpp
    src/llm_client.cpp
    src/primitive_registry.cpp
    src/application_resolver.cpp
    src/goal_decomposer.cpp
    src/filesystem_location_resolver.cpp
    src/primitive_execution_engine.cpp
    src/primitive_mapper.cpp
    src/branch3_runtime.cpp
    src/next_action_planner.cpp
    src/state_manager.cpp
)

target_link_libraries(Nova
    PRIVATE
        NovaSpeech
        CURL::libcurl
        nlohmann_json::nlohmann_json
        shell32
        ole32
        psapi
        user32
        winhttp
        advapi32
        gdi32
)

add_library(WorkflowKernel STATIC src/workflow_kernel.cpp src/semantic_evidence.cpp)
target_include_directories(WorkflowKernel PUBLIC src)
target_link_libraries(WorkflowKernel PUBLIC nlohmann_json::nlohmann_json)

add_library(AdaptiveCoordinator STATIC src/adaptive_runtime.cpp src/filesystem_path_policy.cpp)
target_include_directories(AdaptiveCoordinator PUBLIC src)
target_link_libraries(AdaptiveCoordinator PUBLIC WorkflowKernel CURL::libcurl nlohmann_json::nlohmann_json
    PRIVATE shell32 ole32 uuid)

target_link_libraries(Nova PRIVATE
    AdaptiveCoordinator
    WorkflowKernel
    uuid
    oleaut32
    shlwapi
)

include(CTest)
if(BUILD_TESTING)
    add_test(NAME DesktopOcrRegression COMMAND powershell.exe -NoProfile -ExecutionPolicy Bypass -File "${CMAKE_CURRENT_SOURCE_DIR}/tests/desktop_ocr_regression.ps1")
    set_tests_properties(DesktopOcrRegression PROPERTIES TIMEOUT 20)
    add_executable(RuntimeRegression tests/runtime_regression.cpp src/primitive_mapper.cpp src/primitive_registry.cpp src/llm_client.cpp)
    target_link_libraries(RuntimeRegression PRIVATE AdaptiveCoordinator ole32)
    add_test(NAME RuntimeRegression COMMAND RuntimeRegression)
    add_executable(PlanningOutlierRegression tests/planning_outlier_regression.cpp src/primitive_mapper.cpp src/primitive_registry.cpp src/llm_client.cpp)
    target_link_libraries(PlanningOutlierRegression PRIVATE AdaptiveCoordinator NovaSpeech ole32)
    add_test(NAME PlanningOutlierRegression COMMAND PlanningOutlierRegression)
    set_tests_properties(RuntimeRegression PlanningOutlierRegression PROPERTIES ENVIRONMENT "NOVA_BROWSER_MODE=attach")
    add_executable(NovaCompanionAdaptiveRegression tests/nova_companion_adaptive.cpp src/primitive_mapper.cpp src/primitive_registry.cpp src/llm_client.cpp)
    target_link_libraries(NovaCompanionAdaptiveRegression PRIVATE AdaptiveCoordinator ole32)
    add_test(NAME NovaCompanionAdaptiveRegression COMMAND NovaCompanionAdaptiveRegression)
    set_tests_properties(NovaCompanionAdaptiveRegression PROPERTIES TIMEOUT 90)
    add_executable(NotionResearchRegression tests/notion_research_regression.cpp)
    target_include_directories(NotionResearchRegression PRIVATE src)
    target_link_libraries(NotionResearchRegression PRIVATE nlohmann_json::nlohmann_json)
    add_test(NAME NotionResearchRegression COMMAND NotionResearchRegression)
    add_executable(PlannerEvidenceRegression tests/planner_evidence_regression.cpp)
    target_include_directories(PlannerEvidenceRegression PRIVATE src)
    target_link_libraries(PlannerEvidenceRegression PRIVATE nlohmann_json::nlohmann_json)
    add_test(NAME PlannerEvidenceRegression COMMAND PlannerEvidenceRegression)
    add_executable(SpeechRegression tests/speech_regression.cpp)
    target_link_libraries(SpeechRegression PRIVATE NovaSpeech nlohmann_json::nlohmann_json)
    add_test(NAME SpeechRegression COMMAND SpeechRegression)
    add_executable(ConnectedServicesClient tests/connected_services_client.cpp)
    target_include_directories(ConnectedServicesClient PRIVATE src)
    target_link_libraries(ConnectedServicesClient PRIVATE CURL::libcurl nlohmann_json::nlohmann_json)
    find_package(Python3 COMPONENTS Interpreter QUIET)
    if(Python3_Interpreter_FOUND)
        add_test(NAME BrowserSessionRegression COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/tests/browser_session_regression.py)
        if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/.venv-win/Scripts/python.exe")
            add_test(NAME NovaCompanionBridgeRegression COMMAND "${CMAKE_CURRENT_SOURCE_DIR}/.venv-win/Scripts/python.exe" "${CMAKE_CURRENT_SOURCE_DIR}/tests/nova_companion_bridge.py")
            set_tests_properties(NovaCompanionBridgeRegression PROPERTIES TIMEOUT 30)
            add_test(NAME VoiceAudioRegression COMMAND "${CMAKE_CURRENT_SOURCE_DIR}/.venv-win/Scripts/python.exe" "${CMAKE_CURRENT_SOURCE_DIR}/tests/voice_audio_regression.py" $<TARGET_FILE:SpeechRegression>)
            set_tests_properties(VoiceAudioRegression PROPERTIES TIMEOUT 120)
            add_test(NAME BrowserDomRegression COMMAND "${CMAKE_CURRENT_SOURCE_DIR}/.venv-win/Scripts/python.exe" "${CMAKE_CURRENT_SOURCE_DIR}/tests/browser_dom_regression.py")
            set_tests_properties(BrowserDomRegression PROPERTIES TIMEOUT 60)
        endif()
        add_test(NAME ConnectedServicesHttpRegression COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/tests/connected_services_http.py $<TARGET_FILE:ConnectedServicesClient>)
        add_test(NAME NotionDiscoveryHttpRegression COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/tests/notion_discovery_http.py $<TARGET_FILE:ConnectedServicesClient>)
        set_tests_properties(NotionDiscoveryHttpRegression PROPERTIES TIMEOUT 30)
        set_tests_properties(ConnectedServicesHttpRegression PROPERTIES WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR} TIMEOUT 30)
        find_program(NOVA_NODE_EXECUTABLE node)
        if(NOVA_NODE_EXECUTABLE)
            add_test(NAME SpeechHttpRegression COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/tests/speech_transport.py $<TARGET_FILE:SpeechRegression>)
            set_tests_properties(SpeechHttpRegression PROPERTIES TIMEOUT 30)
        endif()
    endif()
endif()
