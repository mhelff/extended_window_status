# Extended window status

Custom integration for Home Assistant that derives a detailed open/closed/tilted
state for windows with one or more independently monitored wings.

---

## What can it do for you?

Most window sensors only report open or closed. This integration adds:

- **Tilt detection** — distinguishes fully open from tilted (gekippt)
- **Multi-wing support** — up to 3 wings per window, each monitored independently
- **Per-wing state attributes** — see exactly which wing is in which position
- **Two entities per window** — a binary sensor (on/off) for automations and an
  extended status sensor for detailed display

---

## Entities

Each configured window produces two entities:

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
| Wings differ, only non-closed shown | `left: tilted` |
| Multiple wings open/tilted | `left: open · right: tilted` |

---

## Attributes

Both entities expose the following extra state attributes:

| Attribute | Type | Example | Description |
|-----------|------|---------|-------------|
| `window_type` | string | `tilt` | Window type: `simple`, `tilt`, or `skylight` |
| `num_wings` | int | `2` | Number of configured wings |
| `wings` | string | `left,right` | Comma-separated wing abbreviations |
| `wing_left` | string | `closed` | State of the left wing |
| `wing_right` | string | `tilted` | State of the right wing |
| `wing_center` | string | `open` | State of the center wing (3-wing only) |
| `wing_w1` | string | `open` | State of the single wing (1-wing only) |

Wing state values: `closed`, `open`, `tilted`.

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

```
window_type:  tilt
num_wings:    2
wings:        left,right
wing_left:    closed
wing_right:   tilted
```

Binary sensor: `on` (at least one wing not closed)  
Extended status sensor state: `right: tilted`

---

## Aggregation logic (multi-wing)

When a window has more than one wing, states are combined as follows:

1. If **any** wing is `open` → window state = `open`
2. Else if **any** wing is `tilted` → window state = `tilted`
3. Else if **all** wings are `closed` → window state = `closed`
4. If all wings are unavailable → `unavailable`

The extended status sensor shows only the wings that are **not** closed.
If all wings share the same state, a single state word is shown instead of a per-wing list.
