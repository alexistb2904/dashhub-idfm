const { html, hooks, Icon, now, registerWidget, state, t } = window.DashHub;
const service = {
  clear: ["check", "idfm.clear"],
  notices: ["bell", "idfm.notices"],
  disrupted: ["alert", "idfm.disrupted"],
  unknown: ["clock", "idfm.unknown"]
};

function useClock() {
  const [stamp, setStamp] = hooks.useState(now);
  hooks.useEffect(() => {
    const timer = setInterval(() => setStamp(now()), 5000);
    return () => clearInterval(timer);
  }, []);
  return stamp;
}

const fresh = (at, stamp) => typeof at === "number" && stamp - at <= 720;
const upcoming = (rows, stamp) => (rows || []).filter((row) => row.at >= stamp - 20);
const countdown = (row, stamp) => row.at - stamp <= 30
  ? t("idfm.now") : t("idfm.minutes", { n: Math.ceil((row.at - stamp) / 60) });
const timeLabel = (at) => new Date(at * 1000).toLocaleTimeString(undefined, {
  hour: "2-digit", minute: "2-digit", timeZone: "Europe/Paris"
});
const slotName = (slot, id) => slot?.name || t("idfm.slot" + id);

function Updated({ at, stale = false, mixed = false }) {
  if (!at) return null;
  const label = t(mixed ? "idfm.oldest_update" : "idfm.updated", { time: timeLabel(at) });
  return html`<footer title=${t("idfm.source")} aria-label=${label + " · " + t("idfm.source")}>
    ${label}${stale ? " · " + t("idfm.cached") : ""}
  </footer>`;
}

function Empty({ status = "unconfigured" }) {
  return html`<p class="dh-idfm-empty">${t("idfm." + status)}</p>`;
}

function Heading({ title, name }) {
  return html`<header class="dh-idfm-header"><strong>${title}</strong>${name && html`<span>${name}</span>`}</header>`;
}

function Departures({ rows, stamp }) {
  return html`<ul class="dh-idfm-rows" tabindex="0" aria-label=${t("idfm.departures")}>
    ${rows.map((r) => html`<li key=${r.at + r.line + r.destination}>
      <span class="dh-idfm-route">${r.line || t("idfm.route")}</span>
      <span class="dh-idfm-dest" title=${r.destination}>${r.destination || t("idfm.unknown_destination")}
        ${!r.estimated && html`<small>${t("idfm.scheduled")}</small>`}
      </span>
      <b class="dh-idfm-time">${countdown(r, stamp)}</b>
    </li>`)}
  </ul>`;
}

function Board({ w, variant = "departures" }) {
  const stamp = useClock();
  const slots = state.value.idfm?.slots || {};
  const id = String(w.slot ?? "1");
  const s = slots[id];
  const traffic = variant === "traffic" || variant === "status";
  const line = variant === "line";
  const updated = line ? s?.line_updated : traffic ? s?.traffic_updated : s?.updated;
  const current = fresh(updated, stamp);
  const status = (line ? s?.line_status : traffic ? s?.traffic_status : s?.status) || "unconfigured";
  const stale = Boolean(updated && (!current || !["ok", "empty"].includes(status)));
  const fallback = !current && updated && ["ok", "empty"].includes(status) ? "stale" : status === "ok" ? (traffic ? "no_messages" : "empty") : status;
  const passages = current ? upcoming(s?.departures, stamp) : [];
  const trafficRows = current ? (s?.traffic || []).filter((r) => r.until == null || r.until >= stamp) : [];
  const lineRows = current ? (s?.line_board || []).map((r) => ({...r, next: upcoming(r.departures, stamp)[0]})).filter((r) => r.next) : [];
  const label = slotName(s, id);
  const stateType = current && status === "ok"
    ? trafficRows.some((m) => /perturbation/i.test(m.channel)) ? "disrupted"
      : trafficRows.some((m) => m.channel.toLowerCase() !== "commercial") ? "notices" : "clear"
    : "unknown";
  const [glyph, statusLabel] = service[stateType];
  const favourites = Object.entries(slots).filter(([,slot]) => slot.status !== "unconfigured");
  const dates = favourites.map(([,slot]) => slot.updated).filter((at) => fresh(at, stamp));
  const minor = !current && updated ? "stale" : fallback;
  let content;
  if (variant === "status") {
    content = html`<div class="dh-idfm-status" data-status=${stateType}>
      <${Icon} name=${glyph} size=${23} />
      <div><b>${t(statusLabel)}</b>
      <small>${stateType === "unknown" ? t("idfm." + minor) : t("idfm.route_scope")}</small></div>
    </div>`;
  } else if (variant === "next") {
    const next = passages[0];
    content = next
      ? html`<div class="dh-idfm-next"><b class="dh-idfm-time">${countdown(next, stamp)}</b>
          <span>${next.line ? next.line + " · " : ""}${next.destination || t("idfm.unknown_destination")}</span>
          ${!next.estimated && html`<small>${t("idfm.scheduled")}</small>`}
        </div>`
      : html`<${Empty} status=${fallback} />`;
  } else if (variant === "stops") {
    content = favourites.length ? html`<ul class="dh-idfm-rows dh-idfm-compare" tabindex="0" aria-label=${t("idfm.stops")}>
      ${favourites.map(([key, slot]) => {
        const row = fresh(slot.updated, stamp) && upcoming(slot.departures, stamp)[0];
        return html`<li key=${key}><span class="dh-idfm-dest">
          <strong>${slotName(slot, key)}</strong>
          <small>${row ? (row.line ? row.line + " · " : "") + (row.destination || t("idfm.unknown_destination"))
            + (!row.estimated ? " · " + t("idfm.scheduled") : "") : t("idfm." + (slot.updated && !fresh(slot.updated, stamp) ? "stale" : slot.status === "ok" ? "empty" : slot.status))}</small>
          </span><b class="dh-idfm-time">${row ? countdown(row, stamp) : ""}</b></li>`;
      })}
    </ul>` : html`<${Empty} />`;
  } else if (line) {
    content = lineRows.length ? html`<ul class="dh-idfm-rows dh-idfm-compare" tabindex="0" aria-label=${t("idfm.line")}>
      ${lineRows.map(({id: stop, name, next}) => html`<li key=${stop}><span class="dh-idfm-dest">
        <strong title=${name || stop}>${name || stop}</strong>
        <small>${next.destination || t("idfm.unknown_destination")}${!next.estimated ? " · " + t("idfm.scheduled") : ""}</small>
      </span><b class="dh-idfm-time">${countdown(next, stamp)}</b></li>`)}
    </ul>` : html`<${Empty} status=${fallback} />`;
  } else if (traffic) {
    content = trafficRows.length ? html`<ul class="dh-idfm-rows dh-idfm-traffic" tabindex="0" aria-label=${t("idfm.traffic")}>
      ${trafficRows.map((r) => html`<li key=${r.id}><${Icon} name=${/perturbation/i.test(r.channel) ? "alert" : "bell"} size=${17} /><span>${r.text}</span></li>`)}
    </ul>` : html`<${Empty} status=${fallback} />`;
  } else {
    content = passages.length ? html`<${Departures} rows=${passages} stamp=${stamp} />` : html`<${Empty} status=${fallback} />`;
  }
  return html`<div class=${"dh-idfm dh-idfm--" + variant}>
    <${Heading} title=${t("idfm." + variant)} name=${variant === "stops" ? "" : label} />
    ${content}
    <${Updated} at=${variant === "stops" ? (dates.length ? Math.min(...dates) : null) : updated}
        stale=${variant !== "stops" && stale} mixed=${variant === "stops"} />
  </div>`;
}

for (const variant of ["departures", "next", "stops", "traffic", "status", "line"]) {
  registerWidget("idfm." + variant, (props) => html`<${Board} ...${props} variant=${variant} />`);
}
