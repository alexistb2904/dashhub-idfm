const { html, hooks, now, registerWidget, state, t } = window.DashHub;

function useClock() {
  const [stamp, setStamp] = hooks.useState(() => now());
  hooks.useEffect(() => {
    const timer = setInterval(() => setStamp(now()), 5000);
    return () => clearInterval(timer);
  }, []);
  return stamp;
}

function timeLabel(value) {
  return new Date(value * 1000).toLocaleTimeString(undefined, {
    hour: "2-digit", minute: "2-digit", timeZone: "Europe/Paris"
  });
}

function Board({ w, traffic = false }) {
  const stamp = useClock();
  const slot = state.value.idfm?.slots?.[String(w.slot ?? "1")];
  const updated = traffic ? slot?.traffic_updated : slot?.updated;
  const status = (traffic ? slot?.traffic_status : slot?.status) ?? "unconfigured";
  const fresh = typeof updated === "number" && stamp - updated <= 720;
  const rows = fresh ? (traffic
    ? slot.traffic.filter((row) => row.until == null || row.until >= stamp)
    : slot.departures.filter((row) => row.at >= stamp - 20)) : [];
  const fallback = traffic && status === "ok" ? "no_messages" : status === "ok" ? "empty" : status;
  const message = !fresh && updated && (status === "ok" || status === "empty") ? "stale" : fallback;
  return html`
    <div class="dh-idfm">
      <header class="dh-idfm-header"><span>${t(traffic ? "idfm.traffic" : "idfm.departures")}</span>
        ${slot?.name && html`<strong>${slot.name}</strong>`}
      </header>
      ${rows.length ? html`<ul class="dh-idfm-rows">${rows.map((row) => traffic
        ? html`<li key=${row.id} class="dh-idfm-message">${row.text}</li>`
        : html`<li key=${row.at + row.line + row.destination}>
            <span class="dh-idfm-line">${row.line || "·"}</span>
            <span class="dh-idfm-dest">${row.destination || t("idfm.unknown_destination")}
              ${!row.estimated && html`<small>${t("idfm.scheduled")}</small>`}
            </span>
            <b>${row.at - stamp <= 30 ? t("idfm.now") : t("idfm.minutes", { n: Math.ceil((row.at - stamp) / 60) })}</b>
          </li>`)}</ul>`
        : html`<p class="dh-idfm-empty">${t("idfm." + message)}</p>`}
      <footer>${t("idfm.source")}${updated ? " · " + timeLabel(updated) : ""}
        ${rows.length > 0 && !["ok", "empty"].includes(status) ? " · " + t("idfm.cached") : ""}
      </footer>
    </div>`;
}

registerWidget("idfm.departures", Board);
registerWidget("idfm.traffic", (props) => html`<${Board} ...${props} traffic=${true} />`);
