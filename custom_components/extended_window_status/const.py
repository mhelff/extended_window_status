DOMAIN = "extended_window_status"

# Window types
WINDOW_TYPE_SIMPLE = "simple"
WINDOW_TYPE_TILT = "tilt"
WINDOW_TYPE_SKYLIGHT = "skylight"
WINDOW_TYPE_SLIDING = "sliding"

# Wings per type
WINGS_MIN: dict[str, int] = {
    WINDOW_TYPE_SIMPLE: 2,
    WINDOW_TYPE_TILT: 1,
    WINDOW_TYPE_SKYLIGHT: 1,
    WINDOW_TYPE_SLIDING: 2,
}
WINGS_MAX: dict[str, int] = {
    WINDOW_TYPE_SIMPLE: 3,
    WINDOW_TYPE_TILT: 3,
    WINDOW_TYPE_SKYLIGHT: 1,
    WINDOW_TYPE_SLIDING: 2,
}

# Wing names by count — English abbreviations
WING_NAMES: dict[int, list[str]] = {
    1: ["w1"],
    2: ["left", "right"],
    3: ["left", "center", "right"],
}

# Sensor types per wing
SENSOR_TYPE_SIMPLE = "simple_binary"
SENSOR_TYPE_ROTARY = "rotary"
SENSOR_TYPE_DOUBLE = "double_binary"

# Available sensor types per window type
SENSOR_TYPES_FOR: dict[str, list[str]] = {
    WINDOW_TYPE_SIMPLE: [SENSOR_TYPE_SIMPLE, SENSOR_TYPE_ROTARY],
    WINDOW_TYPE_TILT: [SENSOR_TYPE_DOUBLE, SENSOR_TYPE_ROTARY],
    WINDOW_TYPE_SKYLIGHT: [SENSOR_TYPE_ROTARY],
    WINDOW_TYPE_SLIDING: [SENSOR_TYPE_SIMPLE],
}

# State keys
STATE_CLOSED = "closed"
STATE_OPEN = "open"
STATE_TILTED = "tilted"
STATE_HALF_OPEN = "half-open"

# Rotary tilt detection: |rotation| must reach this angle (degrees) before a wing counts as tilted
TILT_MIN_ANGLE = 1.0

# Legacy constants — kept for migration only
MODE_ROTARY_TILT = "rotary_tilt"
MODE_BINARY_TILT = "binary_tilt"
