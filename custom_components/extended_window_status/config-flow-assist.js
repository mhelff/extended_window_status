/*
 * Extended window status — config-flow assistant (unofficial frontend hook).
 *
 * When an opening sensor is selected and its device also has a sensor measured in
 * degrees (rotation / tilt angle), that sensor is filled in automatically:
 *  - "Window (tilt / multi-wing)" page: the wing's tilt detection switches to
 *    "Rotation" with that sensor — even if "None" or "Opens when tilted" was selected.
 *  - "Skylight" page: the position sensor is set to that sensor.
 *
 * HA config flows cannot react to field changes server-side, so this module listens
 * to the form's value-changed events in the browser and feeds a modified value back
 * into the flow form. It relies on frontend internals (step-flow-form / ha-form) and
 * does nothing if they change: the page then simply behaves without the assistant.
 */
(() => {
  if (window.__extwindowFlowAssist) return;
  window.__extwindowFlowAssist = true;

  const SECTION_KEYS = ["w1", "left", "center", "right"];
  const PRIMARY = "primary_entity";
  const TILT_FIELD = "tilt";
  const TILT_TRANSLATION_KEY = "tilt_detection";
  const ROTARY = "rotary";
  const SKYLIGHT_POSITION = "secondary_entity";
  const DEGREE_UNITS = new Set(["°", "deg"]);

  // last seen opening sensor per group, per flow step: "flow_id:step_id" -> {group: entity_id}
  const lastPrimary = new Map();

  const fieldNames = (schema) => (Array.isArray(schema) ? schema.map((f) => f.name) : []);

  /** Tilt/multi-wing page: sections whose schema contains the choose field with our translation key. */
  const isTiltStep = (step) =>
    step?.type === "form" &&
    step.step_id === "tilt" &&
    Array.isArray(step.data_schema) &&
    step.data_schema.some(
      (f) =>
        f.type === "expandable" &&
        SECTION_KEYS.includes(f.name) &&
        f.schema?.some(
          (s) => s.name === TILT_FIELD && s.selector?.choose?.translation_key === TILT_TRANSLATION_KEY
        )
    );

  /** Skylight page: contact sensor, position sensor and open angle. */
  const isSkylightStep = (step) => {
    if (step?.type !== "form" || step.step_id !== "skylight") return false;
    const names = fieldNames(step.data_schema);
    return [PRIMARY, SKYLIGHT_POSITION, "angle_open"].every((n) => names.includes(n));
  };

  /** First sensor of the same device whose unit is degrees (prefer names with rotation/tilt). */
  const findRotationSensor = (hass, entityId) => {
    const deviceId = hass?.entities?.[entityId]?.device_id;
    if (!deviceId) return undefined;
    const candidates = Object.values(hass.entities)
      .filter((e) => e.device_id === deviceId && e.entity_id !== entityId)
      .map((e) => e.entity_id)
      .filter((id) => {
        const st = hass.states[id];
        return st && DEGREE_UNITS.has(st.attributes?.unit_of_measurement);
      });
    if (!candidates.length) return undefined;
    const preferred = candidates.find((id) => /rotat|tilt|neig|angle|winkel/i.test(id));
    return preferred ?? candidates.sort()[0];
  };

  const prefilled = (field) => field?.description?.suggested_value || field?.default || undefined;

  /** Remember the pre-filled opening sensors when a page is shown, so they don't count as a new selection. */
  const seed = (sff, kind) => {
    const key = `${sff.step.flow_id}:${sff.step.step_id}`;
    if (lastPrimary.has(key)) return key;
    const seen = {};
    if (kind === "tilt") {
      for (const f of sff.step.data_schema) {
        if (f.type !== "expandable" || !SECTION_KEYS.includes(f.name)) continue;
        seen[f.name] = prefilled(f.schema.find((s) => s.name === PRIMARY));
      }
    } else {
      seen.skylight = prefilled(sff.step.data_schema.find((s) => s.name === PRIMARY));
    }
    lastPrimary.set(key, seen);
    return key;
  };

  /** Return the new opening sensor of a group if it was just selected, else undefined. */
  const newlySelected = (seen, group, primary) => {
    const before = seen[group];
    seen[group] = primary || undefined;
    return primary && primary !== before ? primary : undefined;
  };

  const adjustTilt = (hass, data, seen) => {
    let changed = false;
    const next = { ...data };
    for (const key of SECTION_KEYS) {
      const sec = data[key];
      if (!sec || typeof sec !== "object") continue;
      const primary = newlySelected(seen, key, sec[PRIMARY]);
      if (!primary) continue;
      const rotation = findRotationSensor(hass, primary);
      if (!rotation) continue;
      const tilt = sec[TILT_FIELD];
      if (tilt?.active_choice === ROTARY && tilt[ROTARY] === rotation) continue;
      next[key] = {
        ...sec,
        [TILT_FIELD]: { ...(typeof tilt === "object" ? tilt : {}), active_choice: ROTARY, [ROTARY]: rotation },
      };
      changed = true;
    }
    return changed ? next : undefined;
  };

  const adjustSkylight = (hass, data, seen) => {
    const primary = newlySelected(seen, "skylight", data[PRIMARY]);
    if (!primary) return undefined;
    const rotation = findRotationSensor(hass, primary);
    if (!rotation || data[SKYLIGHT_POSITION] === rotation) return undefined;
    return { ...data, [SKYLIGHT_POSITION]: rotation };
  };

  window.addEventListener("value-changed", (ev) => {
    try {
      const path = ev.composedPath();
      const sff = path.find((el) => el?.localName === "step-flow-form");
      if (!sff) return;
      const kind = isTiltStep(sff.step) ? "tilt" : isSkylightStep(sff.step) ? "skylight" : undefined;
      if (!kind) return;
      const key = seed(sff, kind);
      const form = sff.shadowRoot?.querySelector("ha-form");
      if (!form || path[0] !== form) return; // only the top-level form value
      const data = ev.detail?.value;
      if (!data || typeof data !== "object") return;

      const seen = lastPrimary.get(key);
      const next = kind === "tilt" ? adjustTilt(sff.hass, data, seen) : adjustSkylight(sff.hass, data, seen);
      if (!next) return;
      // feed the value back the same way ha-form reports changes to step-flow-form
      queueMicrotask(() => {
        form.dispatchEvent(new CustomEvent("value-changed", { detail: { value: next }, bubbles: true, composed: true }));
      });
    } catch (err) {
      // never break the dialog
      console.debug("extended_window_status flow assist:", err);
    }
  }, true);
})();
