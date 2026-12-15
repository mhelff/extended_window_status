/*
 * Extended window status — config-flow assistant (unofficial frontend hook).
 *
 * On the "Window (tilt / multi-wing)" page: when the opening sensor of a wing is
 * selected and its device also has a sensor measured in degrees (rotation / tilt
 * angle), the wing's tilt detection is switched to "Rotation" with that sensor —
 * even if "None" or "Opens when tilted" was selected before.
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
  const TILT_FIELD = "tilt";
  const TILT_TRANSLATION_KEY = "tilt_detection";
  const ROTARY = "rotary";
  const DEGREE_UNITS = new Set(["°", "deg"]);

  // last seen opening sensor per wing section, per flow
  const lastPrimary = new Map(); // flow_id -> {section: entity_id}

  /** Our tilt page: sections whose schema contains the choose field with our translation key. */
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

  // Pre-seed the remembered sensors when a tilt page is shown, so pre-filled sensors
  // (reconfiguration) do not count as a new selection.
  const seed = (sff) => {
    if (!isTiltStep(sff?.step) || lastPrimary.has(sff.step.flow_id)) return;
    const seen = {};
    for (const f of sff.step.data_schema) {
      if (f.type !== "expandable" || !SECTION_KEYS.includes(f.name)) continue;
      const p = f.schema.find((s) => s.name === "primary_entity");
      seen[f.name] = p?.description?.suggested_value || undefined;
    }
    lastPrimary.set(sff.step.flow_id, seen);
  };
  window.addEventListener("value-changed", (ev) => {
    try {
      const path = ev.composedPath();
      const sff = path.find((el) => el?.localName === "step-flow-form");
      if (!sff || !isTiltStep(sff.step)) return;
      seed(sff);
      const form = sff.shadowRoot?.querySelector("ha-form");
      if (!form || path[0] !== form) return; // only the top-level form value
      const data = ev.detail?.value;
      if (!data || typeof data !== "object") return;

      const flowId = sff.step.flow_id;
      const seen = lastPrimary.get(flowId) ?? {};
      let changed = false;
      const next = { ...data };
      for (const key of SECTION_KEYS) {
        const sec = data[key];
        if (!sec || typeof sec !== "object") continue;
        const primary = sec.primary_entity || undefined;
        const before = seen[key];
        seen[key] = primary;
        if (!primary || primary === before) continue;
        const rotation = findRotationSensor(sff.hass, primary);
        if (!rotation) continue;
        const tilt = sec[TILT_FIELD];
        if (tilt?.active_choice === ROTARY && tilt[ROTARY] === rotation) continue;
        next[key] = { ...sec, [TILT_FIELD]: { ...(typeof tilt === "object" ? tilt : {}), active_choice: ROTARY, [ROTARY]: rotation } };
        changed = true;
      }
      lastPrimary.set(flowId, seen);
      if (!changed) return;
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
