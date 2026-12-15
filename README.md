# Extended window status

Custom integration for Home Assistant that derives a detailed open/closed/tilted
state for windows and sliding doors with one or more independently monitored wings or panels.

---

## What can it do for you?

Most window sensors only report open or closed. This integration adds:

- **Fewer entities on dashboards** — one virtual device per window, no matter how many physical sensors are behind it, with a single human-readable status instead of raw sensor states
- **Window type as device model** — the device (and the integration page) shows the type, e.g. *Window (tilt / multi-wing)*, *Skylight / roof window* or *Sliding door*, in the HA language
- **Natural status display** — instead of "sensor A: on, sensor B: off" you see "Right tilted" or "Left open, center closed"
- **Tilt detection** — distinguishes fully open from tilted (gekippt)
- **Multi-wing support** — up to 3 wings per window, each monitored independently
- **Sliding door support** — 2-panel sliding doors with per-panel binary sensors
- **Per-wing sensor entities** — each wing/panel (2- and 3-panel devices) gets its own entity with history and automation support
- **Two to five entities per device** — binary sensor + extended status sensor, plus one sensor per wing for multi-wing devices

---

## Entities

Each configured device produces the following entities (example: 2-wing tilt window named *Fenster Bad*):

| Entity | Type | Description |
|--------|------|-------------|
| `binary_sensor.fenster_bad` | Binary sensor | `on` = at least one wing open/tilted |
| `sensor.fenster_bad_extended_status` | Sensor (ENUM) | Compound state key encoding all wing positions |
| `sensor.fenster_bad_left` | Sensor (ENUM) | State of the left wing |
| `sensor.fenster_bad_right` | Sensor (ENUM) | State of the right wing |

For 3-wing windows a `sensor.…_center` entity is added.
Single-wing windows (skylights) only produce the binary sensor and the extended status sensor — no separate wing sensor.

### Binary Sensor (`binary_sensor.<name>`)

| State | Meaning |
|-------|---------|
| `on`  | At least one wing is open or tilted |
| `off` | All wings are fully closed |

Shows **Unavailable** when any source sensor is unavailable.

**Device class:** `window` — HA displays `on` as *Open*, `off` as *Closed*.

### Extended Status Sensor (`sensor.<name>_extended_status`)

ENUM sensor whose state is a compound key encoding all wing positions.
HA translates the key for display; the raw value is what automations use.

| Wing count | State key example | Displayed as (EN) |
|-----------|-------------------|-------------------|
| 1 wing | `closed` / `open` / `tilted` | Closed / Open / Tilted |
| 2 wings | `left-closed_right-tilted` | Right Tilted |
| 2 wings | `left-open_right-open` | Open |
| 3 wings | `left-open_center-closed_right-tilted` | Left Open, Right Tilted |

All 39 state key combinations (3 for 1-wing, 9 for 2-wing, 27 for 3-wing) have translations in EN, DE and FR.

Shows **Unavailable** when any source sensor is unavailable.

### Wing Sensors (`sensor.<name>_left`, `…_right`, `…_center`)

Created for 2- and 3-wing windows only. Each shows the state of one individual wing:

| State | Meaning |
|-------|---------|
| `closed` | Wing is fully closed |
| `open` | Wing is fully open |
| `tilted` | Wing is tilted (tilt-and-turn position) |

Wing sensors have full **history recording**, can be used as **automation triggers**, and appear as independent entities on dashboards. They show **Unavailable** when their source sensor is unavailable.

---

## Attributes

The **binary sensor** and **extended status sensor** expose these extra state attributes:

| Attribute | Type | Example | Description |
|-----------|------|---------|-------------|
| `window_type` | string | `tilt` | Window type: `tilt`, `skylight`, or `sliding` (`simple` only for older entries) |
| `num_wings` | int | `2` | Number of configured wings / panels |
| `wings` | string | `left,right` | Comma-separated wing abbreviations |

Wing abbreviations by count:

| Wings | Abbreviations | Wing sensors created? |
|-------|--------------|----------------------|
| 1 | *(none — single-wing uses plain ENUM keys)* | No |
| 2 | `left`, `right` | Yes |
| 3 | `left`, `center`, `right` | Yes |

---

## Configuration

### Window / door types

| Type | Panels | Description |
|------|--------|-------------|
| `tilt` | 1–3 | Window (tilt / multi-wing) — per wing closed, tilted or open; tilt detection optional per wing |
| `skylight` | 1 | Roof window |
| `sliding` | 2 | Sliding door — each panel independently open or closed |

### Sensor types per wing / panel

| Sensor type | Entities required | How it works |
|-------------|-------------------|--------------|
| **Simple binary sensor** | 1 binary sensor | `on` → open, `off` → closed. No tilt detection. |
| **Binary sensor + rotation value** | 1 binary sensor + 1 number/sensor | `off` → closed; `on` + rotation between −1° and +1° (exclusive) → open; `on` + rotation ≥ 1° or ≤ −1° → tilted. |
| **Two binary sensors (upper + lower)** | 2 binary sensors | Both `off` → closed; both `on` → open; upper `off`, lower `on` → tilted. |

> *Tilt windows*: per wing choose the tilt detection — **Rotation**, **Opens when tilted** or **None**.  
> *Skylights* use **Binary sensor + rotation** with the **open angle** (the position sensor is filled in automatically when the contact sensor's device has a sensor in degrees — same frontend helper as for tilt windows): closed is always 0°, the opening percentage is rotation ÷ open angle (≤ 50 % half open, > 50 % open). The open angle must not be 0°; a closed angle stored by older versions is ignored.  
> *Sliding doors* use **Simple binary sensor** — one per panel. A window without tilt is set up as *Window (tilt / multi-wing)* with tilt detection *None*.
> Existing entries of the former type `simple` keep working; editing them opens the tilt/multi-wing page.

### Setting up a window (tilt / multi-wing)

Everything is on one page (requires Home Assistant 2026.12 or newer):

1. **Number of wings** — slider 1–3; the wing sections below change immediately.
2. One section per wing, headed with the wing name (*Wing*, or *Left / Center / Right wing*):
   - **Opening sensor** — the contact sensor of the wing.
   - **Tilt detection** — toggle *Rotation* / *Opens when tilted* / *None*; below it the matching
     sensor field appears (rotation sensor or second contact sensor), nothing for *None*.
   - **Automatic rotation sensor:** when you pick the opening sensor and its device also has a sensor
     measured in degrees (e.g. the rotation sensor of a Shelly BLU Door/Window), tilt detection switches
     to *Rotation* with that sensor right away — also if *None* or *Opens when tilted* was selected.
     This is done by a small frontend helper of the integration (`config-flow-assist.js`); it hooks into
     the HA dialog unofficially, so after a frontend change it may stop working — the page then simply
     works without the automatic selection.
3. Name (pre-filled from the first opening sensor).

Reconfiguring (*Configure* on the entry) opens the detail page of the window type directly; the type itself is fixed — to change it, delete the entry and add it again. The existing wings are pre-filled; changing the number of wings keeps the left and right wing.

---

## Use with Shelly BLU Door/Window

The Shelly BLU Door/Window sensor provides a binary open/close entity and a
rotation sensor. Select the binary sensor as **Opening sensor**, choose tilt detection
**Rotation sensor** and select the rotation entity.

## Use with two window sensors on one window

Use two contact sensors: one that also opens when the wing is tilted (typically at the
top of the sash) and one that only opens when the wing is fully opened. Select the latter
as **Opening sensor**, choose tilt detection **Second opening sensor** and select the
sensor that also opens when tilted.

## Use with a sliding door

Sliding doors have exactly 2 panels. Each panel needs one binary contact sensor
(`on` = panel open, `off` = panel closed).

1. Select window type **Sliding door**.
2. The panel count is fixed at 2 — no wing count step is shown.
3. Select the binary sensor for the **left** panel, then for the **right** panel.

The integration creates 4 entities and uses `mdi:door-sliding`-style icons that
reflect which panel(s) are open:

| State key | Displayed (EN) | Icon |
|-----------|----------------|------|
| `left-closed_right-closed` | Closed | Both panels visible |
| `left-open_right-closed` | Left Open | Left panel slid behind post |
| `left-closed_right-open` | Right Open | Right panel slid behind post |
| `left-open_right-open` | Open | Both panels hidden in wall pockets |

---

## Multi-wing example

A 2-wing tilt window (`left` / `right`), both Shelly BLU sensors, right wing tilted:

**Attributes on binary sensor and extended status sensor:**
```
window_type:  tilt
num_wings:    2
wings:        left,right
```

**Entity states (raw values — HA translates for display):**
```
binary_sensor.fenster_strasse          on
sensor.fenster_strasse_extended_status left-closed_right-tilted
sensor.fenster_strasse_left            closed
sensor.fenster_strasse_right           tilted
```

HA displays `left-closed_right-tilted` as *Right Tilted* (EN) / *Rechts Gekippt* (DE).

## Sliding door example

A 2-panel sliding door, left panel open:

**Attributes:**
```
window_type:  sliding
num_wings:    2
wings:        left,right
```

**Entity states:**
```
binary_sensor.terrasse          on
sensor.terrasse_extended_status left-open_right-closed
sensor.terrasse_left            open
sensor.terrasse_right           closed
```

HA displays `left-open_right-closed` as *Left Open* (EN) / *Links Geöffnet* (DE).

---

## Aggregation logic (multi-wing)

When a device has more than one wing or panel, states are combined as follows:

1. If **any** wing is `open` → device state = `open`
2. Else if **any** wing is unavailable → entity shows **Unavailable** (safe default for alarms)
3. Else if **any** wing is `tilted` → device state = `tilted`
4. Else all wings are `closed` → device state = `closed`

A source sensor in state `unavailable` or `unknown` is treated as unknown — never as `closed`.
This prevents automation false negatives (e.g. heating/alarm seeing "closed" while the sensor is offline).

## Versions and betas

- **Releases** are published by hand (*Actions → Release → Run workflow*, bump `patch`/`minor`/`major`
  or an explicit version). The Marketplace offers them under *Settings → Updates*.
- **Betas:** every change on `main` that passes CI becomes a pre-release `vX.Y.ZbN`
  (next patch version, `N` = commits since the last release). You only get them after turning on the
  *Pre-release* switch of this repository in the Marketplace. A regular release removes the betas it replaces.
- Releases ship as `extended_window_status.zip` with the version stamped into `manifest.json`;
  the version in the repository's `manifest.json` is a placeholder (`0.0.0`).
