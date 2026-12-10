# Extended window status

Custom integration for Home Assistant that derives a detailed open/closed/tilted
state for windows with one or more independently monitored wings.

---

## What can it do for you?

Most window sensors only report open or closed. This integration adds:

- **Tilt detection** — distinguishes fully open from tilted (gekippt)
- **Multi-wing support** — up to 3 wings per window, each monitored independently
- **Per-wing sensor entities** — each wing gets its own entity with history and automation support
- **Three to five entities per window** — binary sensor, extended status sensor, and one sensor per wing

---

## Entities

Each configured window produces the following entities (example: 2-wing tilt window named *Fenster Bad*):

| Entity | Type | Description |
|--------|------|-------------|
| `binary_sensor.fenster_bad` | Binary sensor | `on` = at least one wing open/tilted |
| `sensor.fenster_bad_extended_status` | Sensor | Human-readable summary text |
| `sensor.fenster_bad_left` | Sensor (ENUM) | State of the left wing |
| `sensor.fenster_bad_right` | Sensor (ENUM) | State of the right wing |

For 3-wing windows a `sensor.…_center` entity is added. Single-wing windows use `sensor.…_w1`.

### Binary Sensor (`binary_sensor.<name>`)

| State | Meaning |
|-------|---------|
| `on`  | At least one wing is open or tilted |
| `off` | All wings are fully closed |

**Device class:** `window` — HA displays `on` as *Open*, `off` as *Closed*.

### Extended Status Sensor (`sensor.<name>_extended_status`)

The state is a human-readable summary:

| Situation | State example |
|-----------|--------------|
| All wings same state | `closed` / `open` / `tilted` (translated by HA) |
| Wings differ, only non-closed wings shown | `left: tilted` |
| Multiple wings open/tilted | `left: open · right: tilted` |

### Wing Sensors (`sensor.<name>_left`, `…_right`, `…_center`, `…_w1`)

Each wing sensor shows the state of that individual wing:

| State | Meaning |
|-------|---------|
| `closed` | Wing is fully closed |
| `open` | Wing is fully open |
| `tilted` | Wing is tilted (tilt-and-turn position) |

Wing sensors have full **history recording**, can be used as **automation triggers**, and appear as independent entities on dashboards.

---

## Attributes

All entities expose the following extra state attributes:

| Attribute | Type | Example | Description |
|-----------|------|---------|-------------|
| `window_type` | string | `tilt` | Window type: `simple`, `tilt`, or `skylight` |
| `num_wings` | int | `2` | Number of configured wings |
| `wings` | string | `left,right` | Comma-separated wing abbreviations |

Wing abbreviations by count:

| Wings | Abbreviations |
|-------|--------------|
| 1 | `w1` |
| 2 | `left`, `right` |
| 3 | `left`, `center`, `right` |

---

## Configuration

### Window types

| Type | Wings | Description |
|------|-------|-------------|
| `simple` | 2–3 | Standard casement — open or closed, no tilt |
| `tilt` | 1–3 | European tilt-and-turn — closed, tilted, or open |
| `skylight` | 1 | Roof window |

### Sensor types per wing

| Sensor type | Entities required | How it works |
|-------------|-------------------|--------------|
| **Simple binary sensor** | 1 binary sensor | `on` → open, `off` → closed. No tilt detection. |
| **Binary sensor + rotation value** | 1 binary sensor + 1 number/sensor | `off` → closed; `on` + rotation = 0 → open; `on` + rotation > 0 → tilted. |
| **Two binary sensors (upper + lower)** | 2 binary sensors | Both `off` → closed; both `on` → open; upper `off`, lower `on` → tilted. |

> *Tilt windows* offer **Two binary sensors** or **Binary sensor + rotation** as options.  
> *Simple windows and skylights* offer **Simple binary sensor** or **Binary sensor + rotation**.

---

## Use with Shelly BLU Door/Window

The Shelly BLU Door/Window sensor provides a binary open/close entity and a
rotation sensor. Select **Binary sensor + rotation value** as the sensor type,
the binary sensor as the primary entity and the rotation sensor as the secondary entity.

## Use with two window sensors on one window

Place one sensor on the upper frame, another on the lower frame. The lower sensor
only opens when the window is fully open; the upper also opens when tilted.
Select **Two binary sensors** as the sensor type, the upper sensor as primary and
the lower sensor as secondary.

---

## Multi-wing example

A 2-wing tilt window (`left` / `right`), both Shelly BLU sensors:

**Attributes on binary sensor and extended status sensor:**
```
window_type:  tilt
num_wings:    2
wings:        left,right
```

**Entity states:**
```
binary_sensor.fenster_strasse          on       (right wing is tilted)
sensor.fenster_strasse_extended_status right: tilted
sensor.fenster_strasse_left            closed
sensor.fenster_strasse_right           tilted
```

---

## Aggregation logic (multi-wing)

When a window has more than one wing, states are combined as follows:

1. If **any** wing is `open` → window state = `open`
2. Else if **any** wing is `tilted` → window state = `tilted`
3. Else if **all** wings are `closed` → window state = `closed`
4. If all wings are unavailable → `unavailable`

The extended status sensor shows only the wings that are **not** closed.
If all wings share the same state, a single state word is shown instead of a per-wing list.
