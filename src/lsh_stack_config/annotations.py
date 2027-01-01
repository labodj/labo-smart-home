"""Optional comments for new installations. Never parse or rewrite an owner's files."""

from __future__ import annotations

from .scaffold_templates import HOMIE_BASELINE

# Keep these tables ahead of the first device. The last button must remain
# the current TOML table for actions appended by the quick-start guide.
CORE_OPTIONS = """# Core 7 on Controllino Maxi. Uncomment only deliberate overrides.
# Global settings apply to every controller. Per-device timing and serial
# settings go under [devices.KEY.timing] and [devices.KEY.serial].

[controller]
# hardware_include = "Controllino.h"
# debug_serial = "Serial"
# bridge_serial = "Serial2"
# disable_rtc = false
# disable_eth = false
# controllino_pin_aliases = true

[features]
# The preset enables MessagePack on the UART and all three fast I/O paths.
# Use fast_io for all three or override any of them individually.
# codec = "msgpack"
# fast_io = true
# fast_buttons = true
# fast_actuators = true
# fast_indicators = true
# aggressive_constexpr_ctors = "auto"
# The loop benchmark changes normal operation. Iterations only apply with bench.
# bench = false
# bench_iterations = 1000000
# The library supplies its ETL profile. Example for a header in include/
# etl_profile_override_header = "lsh_etl_profile_override.h"

[serial]
# Match monitor_speed in platformio.local.ini when changing debug_baud.
# debug_baud = 115200
# bridge_baud = 250000
# msgpack_frame_idle_timeout = "5ms"
# max_rx_payloads_per_loop = 4
# Automatic byte budget from the codec and maximum frame. Example limit
# max_rx_bytes_per_loop = 64
# Automatic flush is off in release and on in debug. Example forced setting
# flush_after_send = false
# The AVR framework selects buffer sizes. Examples for the Maxi
# rx_buffer_size = 64
# tx_buffer_size = 64

[timing]
# actuator_debounce = "100ms"
# button_debounce = "20ms"
# scan_interval = "1ms"
# long_click = "400ms"
# super_long_click = "1s"
# network_click_ack_timeout = "1s"
# network_click_confirm_retry_timeout = "1s"
# ping_interval = "10s"
# Automatic timeout is ping_interval + 200 ms. Example for a 10 s ping
# connection_timeout = "10200ms"
# bridge_boot_retry = "250ms"
# bridge_state_timeout = "1500ms"
# post_receive_delay = "50ms"
# network_click_check_interval = "50ms"
# auto_off_check_interval = "1s"

[generator]
# Keep the existing lock with the wiring. Move it too if changing its path.
# id_lock_file = "lsh_devices.lock.toml"
# output_dir = "include"
# config_dir = "lsh_configs"
# user_config_header = "lsh_user_config.hpp"
# static_config_router_header = "lsh_static_config_router.hpp"

[advanced]
# Examples for options without a typed setting. Do not duplicate flags below.
# build_flags = ["-Wconversion"]
# defines = { MY_LOCAL_TRACE = 1 }

"""

CORE_LOCAL = """; Local compiler options for every Core profile. Examples only.
; The public base supplies includes and C++17. Release defines NDEBUG.
; Debug defines LSH_DEBUG. Set feature, timing and UART options in lsh_devices.toml.
[local]
flags =
    ; -Wconversion
    ; -Wdouble-promotion
    ; -fstack-usage

; Match [serial].debug_baud if you override it.
; [common_base]
; monitor_speed = 115200
"""

BRIDGE_OPTIONS = """# The Core supplies CONFIG_MSG_PACK_ARDUINO, CONFIG_ARDCOM_SERIAL_BAUD,
# CONFIG_PING_INTERVAL_CONTROLLINO_MS and CONFIG_CONNECTION_TIMEOUT_CONTROLLINO_MS.
# These receive settings apply to the Bridge side only.
# CONFIG_ARDCOM_SERIAL_MSGPACK_FRAME_IDLE_TIMEOUT_MS
# msgpack_frame_idle_timeout = "5ms"
# CONFIG_ARDCOM_SERIAL_MAX_RX_BYTES_PER_LOOP is automatic. Example limit
# max_rx_bytes_per_loop = 256
# CONFIG_BOOTSTRAP_REQUEST_INTERVAL_MS
# bootstrap_request_interval = "500ms"
# Examples for personal builds and per-controller USB port names
# build_flags = ["-Wconversion"]
# usb_port_template = "/dev/serial/by-id/{device}"

[bridge.defines]
# Only reserve extra capacity if needed. These are examples. Automatic limits
# use the largest counts and longest public device name across selected boards.
# CONFIG_MAX_ACTUATORS = 12
# CONFIG_MAX_BUTTONS = 12
# CONFIG_MAX_NAME_LENGTH = 32
# EMC_MAX_TOPIC_LENGTH = 128
# CONFIG_STATE_RECONCILE_INTERVAL_MS = 60000
# CONFIG_STATE_PUBLISH_SETTLE_INTERVAL_MS = 40
# CONFIG_MQTT_COMMAND_QUEUE_CAPACITY = 8
# CONFIG_MQTT_MAX_COMMANDS_PER_LOOP = 8
# CONFIG_ACTUATOR_COMMAND_SETTLE_INTERVAL_MS = 50
# CONFIG_ACTUATOR_COMMAND_MAX_PENDING_MS = 1000
# CONFIG_ACTUATOR_COMMAND_MAX_MUTATION_COUNT = 32
# Per-output spacing is off unless set. Example for 100 ms Core debounce
# CONFIG_ACTUATOR_COMMAND_MIN_INTERVAL_MS = 105
# CONFIG_LSH_BRIDGE_DISABLE_RESET_TRIGGER = 0
# CONFIG_LSH_BRIDGE_IMPL_STORAGE_SIZE = 3072

# Bridge 4 keeps each of these timers independent of bootstrap_request_interval.
# CONFIG_TOPOLOGY_SAVE_RETRY_INTERVAL_MS = 500
# CONFIG_TOPOLOGY_REBOOT_GRACE_MS = 500
# CONFIG_STATE_REFRESH_TIMEOUT_MS = 500
# CONFIG_SERIAL_REQUEST_TX_RETRY_MS = 250
# CONFIG_MQTT_RETRY_INTERVAL_MS = 500

# [mqtt] determines CONFIG_MSG_PACK_MQTT, CONFIG_MQTT_TOPIC_BASE and
# CONFIG_MQTT_TOPIC_SERVICE. The library supplies these fixed defaults
# CONFIG_MQTT_TOPIC_INPUT (IN), CONFIG_MQTT_TOPIC_CONF (conf),
# CONFIG_MQTT_TOPIC_STATE (state), CONFIG_MQTT_TOPIC_EVENTS (events),
# CONFIG_MQTT_TOPIC_BRIDGE (bridge), CONFIG_MQTT_QOS_DEVICE_COMMANDS (2),
# CONFIG_MQTT_QOS_SERVICE_COMMANDS (1), CONFIG_MQTT_QOS_CONF (1),
# CONFIG_MQTT_QOS_STATE (1), CONFIG_MQTT_QOS_EVENTS (2), CONFIG_MQTT_QOS_BRIDGE (1).
"""

BRIDGE_LOCAL = rf"""
; Local additions for release and debug. The base already selects Homie 5,
; LittleFS and the serial pins. Debug adds LSH_DEBUG and CORE_DEBUG_LEVEL=2.
; HOMIE_RESET erases stored settings. Only define it deliberately in a recovery build.
[local]
flags =
    ; -Wconversion
    ; -fstack-usage
    ; CONFIG_HOMIE_FIRMWARE_VERSION comes from lsh-bridge. Name and brand can change.
    ; -D CONFIG_HOMIE_FIRMWARE_NAME=\"lsh-homie\"
    ; -D CONFIG_HOMIE_BRAND=\"LaboSmartHome\"
    ; Homie {HOMIE_BASELINE}. Queue limits affect RAM. Preallocation changes the
    ; default maximum payload from 4096 to 512 bytes.
    ; -D HOMIE_PENDING_MQTT_MESSAGE_QUEUE_SIZE=16U
    ; -D HOMIE_PENDING_MQTT_MESSAGE_PREALLOCATED=0
    ; -D HOMIE_PENDING_MQTT_MESSAGE_MAX_TOPIC_LENGTH=192U
    ; -D HOMIE_PENDING_MQTT_MESSAGE_MAX_PAYLOAD_LENGTH=4096U
    ; -D HOMIE_PENDING_MQTT_MESSAGE_MAX_TOPIC_LEVELS=12U
    ; -D HOMIE_PENDING_MQTT_MESSAGES_PER_LOOP=4U
    ; -D HOMIE_PENDING_MQTT_ACK_QUEUE_SIZE=32U
    ; -D HOMIE_PENDING_MQTT_ACKS_PER_LOOP=8U
    ; -D HOMIE_MDNS=1
    ; -D HOMIE_OTA_STATUS_INFO_MAX_LENGTH=48U
    ; -D HOMIE_OTA_TIMEOUT_MS=60000UL
    ; Examples only. Match your board, existing partition table and USB wiring.
    ; -D ARDUINO_LOOP_STACK_SIZE=8192
    ; -D ARDUINO_USB_MODE=1
    ; -D ARDUINO_USB_CDC_ON_BOOT=0
    ; -D LSH_ETL_PROFILE_OVERRIDE_HEADER=\"lsh_etl_profile_override.h\"

; [env]
; board_build.partitions = default_16MB.csv
; monitor_speed = 500000
"""
