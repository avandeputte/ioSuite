# the board, from the environment (../CMakeLists.txt sets it): this file is also read on its own, for what it requires
if("$ENV{WALL_BOARD}" STREQUAL "waveshare7b")
    set(BOARD_PACKAGE waveshare__esp32_p4_wifi6_touch_lcd_7b)   # its full name: the short one is not found below
else()
    set(BOARD_PACKAGE m5stack_tab5)
endif()
# "Jarvis" (voice.c): on the board whose microphone it knows, and not on an ESP32-P4 of revision 3, which this
# version of Espressif's speech library has no build for under ESP-IDF 5.4
set(VOICE_REQUIRES "")
if("$ENV{WALL_BOARD}" STREQUAL "waveshare7b" AND NOT "$ENV{WALL_CHIP}" STREQUAL "rev3")
    set(WALL_VOICE 1)
    set(VOICE_REQUIRES espressif__esp-sr)
endif()
# the measuring of the screen (bench.c): only in a build asked for it, never in the one a wall runs
set(BENCH_SRCS "")
if("$ENV{WALL_BENCH}" STREQUAL "1")
    set(BENCH_SRCS "bench.c")
endif()
idf_component_register(
    SRCS "main.c" "settings.c" "net.c" "api.c" "feed.c" "alarm.c" "words.c" "ota.c" "boot.c" "power.c" "send.c" "voice.c" ${BENCH_SRCS}
         "ui.c" "ui_wall.c" "ui_views.c" "ui_month.c" "ui_weather.c" "ui_news.c" "ui_rest.c" "ui_home.c" "ui_home_thing.c" "ui_home_choose.c" "ui_photos.c" "ui_setup.c" "ui_panels.c" "icons.c"
         "home_icons.c"
    INCLUDE_DIRS "."
    EMBED_FILES "fonts/Inter-Regular.ttf" "fonts/Inter-SemiBold.ttf" "fonts/InterDisplay-Light.ttf"
    REQUIRES ${BOARD_PACKAGE} esp_wifi esp_wifi_remote esp_netif esp_event nvs_flash esp_http_client esp_https_ota
             app_update esp_app_format json esp_driver_jpeg esp_driver_gptimer esp_driver_ppa esp_lcd esp_timer mbedtls lwip esp_hw_support esp_mm
             ${VOICE_REQUIRES}
)
# text is cut to fit its buffer on purpose throughout (a long title, a long address)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wno-format-truncation)
# boot.c keeps what a panic said, to show it at the next start
target_link_libraries(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=esp_panic_handler")
if(BENCH_SRCS)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE WALL_BENCH=1)
    # bench.c counts the pixels of everything LVGL draws
    target_link_libraries(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=lv_draw_sw_blend")
endif()
# send.c learns the panel from the first frame the board package's LVGL port sends
target_link_libraries(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=esp_lcd_panel_draw_bitmap")
# the board (board.h) and the name of its app in the release (ota.c)
if("$ENV{WALL_BOARD}" STREQUAL "waveshare7b")
    target_compile_definitions(${COMPONENT_LIB} PRIVATE WALL_BOARD_WAVESHARE7B=1)
    # Waveshare's package calls memcpy without including string.h, which only compiles when another header happens
    # to bring it in
    idf_component_get_property(board_lib ${BOARD_PACKAGE} COMPONENT_LIB)
    target_compile_options(${board_lib} PRIVATE -include string.h)
else()
    target_compile_definitions(${COMPONENT_LIB} PRIVATE WALL_BOARD_TAB5=1)
endif()
target_compile_definitions(${COMPONENT_LIB} PRIVATE WALL_OTA_FILE="${WALL_FILE}.bin")

# The wake word's model, packed by esp-sr's own script from what sdkconfig picks (sdkconfig.voice) and carried inside
# the app: esp-sr would flash it to a partition named "model", which a device updating over the air would never get.
if(WALL_VOICE)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE WALL_VOICE=1)
    if(NOT CMAKE_BUILD_EARLY_EXPANSION)
        idf_component_get_property(sr_dir espressif__esp-sr COMPONENT_DIR)
        idf_build_get_property(build_dir BUILD_DIR)
        idf_build_get_property(python PYTHON)
        set(sr_models "${build_dir}/srmodels/srmodels.bin")
        add_custom_command(
            OUTPUT "${sr_models}"
            COMMENT "Packing the wake word's model"
            COMMAND ${python} "${sr_dir}/model/movemodel.py" -d1 "${SDKCONFIG}" -d2 "${sr_dir}" -d3 "${build_dir}"
            DEPENDS "${SDKCONFIG}"
            VERBATIM)
        target_add_binary_data(${COMPONENT_LIB} "${sr_models}" BINARY DEPENDS "${sr_models}")
    endif()
endif()
