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
const urgency = (row, stamp, cached) => cached ? "cached" :
  row.at - stamp <= 30 ? "due" : row.at - stamp <= 180 ? "soon" : "later";
const channelKey = (channel) => (channel || "").toLowerCase().replace(/[^a-z]/g, "");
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

const silhouettes = {
  metro: "M5 11V5Q5 3 8 3h4q3 0 3 2v6q0 2-2 2H7q-2 0-2-2ZM5 8h10M7 16l2-3m4 0 2 3M7.5 10.5h.1m4.8 0h.1",
  rer: "M4 10V6q0-3 6-3t6 3v4l-2 3H6Zm0-3h12M6 16l2-3m4 0 2 3M6.5 10h1m5 0h1",
  train: "M4 12V6q0-3 6-3h2q4 0 4 3v6ZM4 8h12M6 16l2-4m4 0 2 4",
  tram: "m7 4 3-2 3 2M5 13V7q0-2 2-2h6q2 0 2 2v6ZM5 9h10M7 15l-1 1m7-1 1 1",
  bus: "M3 13V6q0-2 2-2h10q2 0 2 2v7ZM3 8h14M5 13v2m10-2v2M5.5 10.5h.1m8.8 0h.1",
  cableway: "m2 5 16-3M10 4v4M5 8h10l1 5-2 3H6l-2-3ZM5 11h10",
  funicular: "M4 12V7l10-4 2 3v6ZM4 9h12M2 16l16-3"
};
const hex = /^[0-9a-f]{6}$/i;

function luminance(color) {
  const values = color.match(/../g).map((part) => {
    const n = parseInt(part, 16) / 255;
    return n <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4;
  });
  return values[0] * .2126 + values[1] * .7152 + values[2] * .0722;
}

function LineBadge({ identity, fallback }) {
  const [label, mode, color, ink] = Array.isArray(identity) ? identity : [];
  const name = label || fallback;
  const index = name?.startsWith("TER ") ? "TER" : name;
  if (!name) return null;
  let style;
  if (hex.test(color)) {
    const l = luminance(color);
    const f = typeof ink === "string" && hex.test(ink) ? luminance(ink) : null;
    const readable = f !== null && (Math.max(l, f) + .05) / (Math.min(l, f) + .05) >= 4.5;
    style = { "--dh-line-bg": "#" + color, "--dh-line-fg": "#" + (readable ? ink : l >= .179 ? "000000" : "ffffff") };
  }
  const glyph = Object.prototype.hasOwnProperty.call(silhouettes, mode) ? silhouettes[mode] : null;
  const fullName = glyph ? t("idfm.mode_" + mode) + " " + name : name;
  return html`<span class="dh-idfm-badge" style=${style} data-mode=${mode} role="img" aria-label=${fullName} title=${fullName}>
    ${glyph && html`<svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor"
      stroke-width="1.55" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${glyph}/></svg>`}
    <span class="dh-idfm-index">${index}</span>
  </span>`;
}

function Heading({ title, name, identity }) {
  return html`<header class="dh-idfm-header"><strong>${title}</strong>
    ${(name || identity) && html`<div class="dh-idfm-line-name"><${LineBadge} identity=${identity} /><span title=${name}>${name}</span></div>`}
  </header>`;
}

function Countdown({ row, stamp, cached = false }) {
  if (!row) return null;
  return html`<b class="dh-idfm-time" data-urgency=${urgency(row, stamp, cached)}>${countdown(row, stamp)}</b>`;
}

function Departures({ rows, stamp, stale }) {
  return html`<ul class="dh-idfm-rows" tabindex="0" aria-label=${t("idfm.departures")}>
    ${rows.map((r) => html`<li key=${r.at + r.line + r.destination}>
      <${LineBadge} identity=${r.identity} fallback=${r.line || t("idfm.route")} />
      <span class="dh-idfm-dest" title=${r.destination}>${r.destination || t("idfm.unknown_destination")}
        ${!r.estimated && html`<small>${t("idfm.scheduled")}</small>`}
      </span>
      <${Countdown} row=${r} stamp=${stamp} cached=${stale} />
    </li>`)}
  </ul>`;
}

function RouteGroups({ entries, variant, stamp }) {
  const whole = variant === "line";
  const values = entries.map(([,slot]) => whole ? slot.line_updated : slot.traffic_updated).filter((at) => fresh(at, stamp));
  return html`<div class=${"dh-idfm dh-idfm--groups dh-idfm--" + variant}>
    <${Heading} title=${t("idfm." + variant)} />
    <div class="dh-idfm-groups" tabindex="0" aria-label=${t("idfm." + variant)}>
      ${entries.map(([key, slot]) => {
        const updated = whole ? slot.line_updated : slot.traffic_updated;
        const status = whole ? slot.line_status : slot.traffic_status;
        const current = fresh(updated, stamp);
        const healthy = current && ["ok", "empty"].includes(status);
        const messages = current ? slot.traffic.filter((r) => r.until == null || r.until >= stamp) : [];
        const stops = whole && current ? slot.line_board.map((stop) => ({
          ...stop, next: upcoming(stop.departures, stamp)[0]
        })).filter((stop) => stop.next) : [];
        const severity = healthy ? messages.some((r) => channelKey(r.channel) === "perturbation") ? "disrupted"
          : messages.some((r) => channelKey(r.channel) !== "commercial") ? "notices" : "clear" : "unknown";
        const [glyph, statusLabel] = service[severity];
        const unavailable = updated && !current ? "stale" : status || "pending";
        const empty = healthy ? (whole ? "empty" : "no_messages") : unavailable;
        return html`<section class="dh-idfm-group" key=${key} aria-label=${slot.name}>
          <div class="dh-idfm-group-title">
            <${LineBadge} identity=${slot.identity} fallback=${slot.name} />
            ${variant === "status" && html`<div class="dh-idfm-status" data-status=${severity}>
              <${Icon} name=${glyph} size=${16} /><b>${t(severity === "unknown" ? "idfm." + unavailable : statusLabel)}</b>
            </div>`}
          </div>
          ${whole && (stops.length ? html`<ul class="dh-idfm-rows dh-idfm-compare">
            ${stops.map((stop) => html`<li key=${stop.id}><span class="dh-idfm-dest">
              <strong title=${stop.name || stop.id}>${stop.name || stop.id}</strong>
              <small>${stop.next.destination || t("idfm.unknown_destination")}${!stop.next.estimated ? " · " + t("idfm.scheduled") : ""}</small>
            </span><${Countdown} row=${stop.next} stamp=${stamp} cached=${!healthy} /></li>`)}
          </ul>` : html`<${Empty} status=${empty} />`)}
          ${variant === "traffic" && (messages.length ? html`<ul class="dh-idfm-rows dh-idfm-traffic">
            ${messages.map((r) => html`<li key=${r.id} data-status=${healthy ? severity : "unknown"}>
              <${Icon} name=${channelKey(r.channel) === "perturbation" ? "alert" : "bell"} size=${16} />
              <span>${r.text}</span></li>`)}
          </ul>` : html`<${Empty} status=${empty} />`)}
        </section>`;
      })}
    </div>
    <${Updated} at=${values.length ? Math.min(...values) : null} mixed />
  </div>`;
}

function Board({ w, variant = "departures" }) {
  const stamp = useClock();
  const data = state.value.idfm || {};
  const slots = data.slots || {};
  const widget = data.widgets?.[w.id];
  const hasSelection = w.stop_query != null || w.stop != null || w.stops != null || w.lines != null;
  const legacy = w.slot != null && !hasSelection;
  const entries = (widget?.targets || []).flatMap((key) => data.targets?.[key] ? [[key, data.targets[key]]] : []);
  const id = String(w.slot ?? "1");
  const s = legacy ? slots[id] : entries[0]?.[1];
  const traffic = variant === "traffic" || variant === "status";
  const line = variant === "line";
  if (!legacy && !entries.length) {
    const pick = line || traffic ? "pick_line_first" : "pick_stop_first";
    const configured = line || traffic ? w.lines?.length : w.stop || w.stops?.length;
    return html`<div class="dh-idfm"><${Heading} title=${t("idfm." + variant)} />
      <${Empty} status=${configured ? "pending" : pick} /></div>`;
  }
  if (entries.length > 1 && (line || traffic)) return html`<${RouteGroups} entries=${entries} variant=${variant} stamp=${stamp} />`;
  const updated = line ? s?.line_updated : traffic ? s?.traffic_updated : s?.updated;
  const current = fresh(updated, stamp);
  const status = (line ? s?.line_status : traffic ? s?.traffic_status : s?.status) || "unconfigured";
  const stale = Boolean(updated && (!current || !["ok", "empty"].includes(status)));
  const fallback = !current && updated && ["ok", "empty"].includes(status) ? "stale" : status === "ok" ? (traffic ? "no_messages" : "empty") : status;
  const passages = current ? upcoming(s?.departures, stamp) : [];
  const trafficRows = current ? (s?.traffic || []).filter((r) => r.until == null || r.until >= stamp) : [];
  const lineRows = current ? (s?.line_board || []).map((r) => ({...r, next: upcoming(r.departures, stamp)[0]})).filter((r) => r.next) : [];
  const label = legacy ? slotName(s, id) : traffic || line ? "" : s?.name || "";
  const stateType = current && status === "ok"
    ? trafficRows.some((m) => channelKey(m.channel) === "perturbation") ? "disrupted"
      : trafficRows.some((m) => channelKey(m.channel) !== "commercial") ? "notices" : "clear"
    : "unknown";
  const [glyph, statusLabel] = service[stateType];
  const favourites = legacy ? Object.entries(slots).filter(([,slot]) => slot.status !== "unconfigured") : entries;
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
      ? html`<div class="dh-idfm-next"><${Countdown} row=${next} stamp=${stamp} cached=${stale} />
          <div class="dh-idfm-line-name"><${LineBadge} identity=${next.identity} fallback=${next.line} />
            <span title=${next.destination}>${next.destination || t("idfm.unknown_destination")}</span></div>
          ${!next.estimated && html`<small>${t("idfm.scheduled")}</small>`}
        </div>`
      : html`<${Empty} status=${fallback} />`;
  } else if (variant === "stops") {
    content = favourites.length ? html`<ul class="dh-idfm-rows dh-idfm-compare" tabindex="0" aria-label=${t("idfm.stops")}>
      ${favourites.map(([key, slot]) => {
        const row = fresh(slot.updated, stamp) && upcoming(slot.departures, stamp)[0];
        return html`<li key=${key}><span class="dh-idfm-dest">
          <strong>${slotName(slot, key)}</strong>
          <small class="dh-idfm-line-name"><${LineBadge} identity=${row?.identity || slot.identity} fallback=${row?.line} /><span>
          ${row ? (row.destination || t("idfm.unknown_destination"))
            + (!row.estimated ? " · " + t("idfm.scheduled") : "") : t("idfm." + (slot.updated && !fresh(slot.updated, stamp) ? "stale" : slot.status === "ok" ? "empty" : slot.status))}</span></small>
          </span><${Countdown} row=${row} stamp=${stamp} cached=${slot.status !== "ok"} /></li>`;
      })}
    </ul>` : html`<${Empty} />`;
  } else if (line) {
    content = lineRows.length ? html`<ul class="dh-idfm-rows dh-idfm-compare" tabindex="0" aria-label=${t("idfm.line")}>
      ${lineRows.map(({id: stop, name, next}) => html`<li key=${stop}><span class="dh-idfm-dest">
        <strong title=${name || stop}>${name || stop}</strong>
        <small>${next.destination || t("idfm.unknown_destination")}${!next.estimated ? " · " + t("idfm.scheduled") : ""}</small>
      </span><${Countdown} row=${next} stamp=${stamp} cached=${stale} /></li>`)}
    </ul>` : html`<${Empty} status=${fallback} />`;
  } else if (traffic) {
    content = trafficRows.length ? html`<ul class="dh-idfm-rows dh-idfm-traffic" tabindex="0" aria-label=${t("idfm.traffic")}>
      ${trafficRows.map((r) => {
        const disruption = channelKey(r.channel) === "perturbation";
        return html`<li key=${r.id} data-status=${stale ? "unknown" : disruption ? "disrupted" : "notices"}>
          <${Icon} name=${disruption ? "alert" : "bell"} size=${17} /><span>${r.text}</span>
        </li>`;
      })}
    </ul>` : html`<${Empty} status=${fallback} />`;
  } else {
    content = passages.length ? html`<${Departures} rows=${passages} stamp=${stamp} stale=${stale} />` : html`<${Empty} status=${fallback} />`;
  }
  return html`<div class=${"dh-idfm dh-idfm--" + variant}>
    <${Heading} title=${t("idfm." + variant)} name=${variant === "stops" ? "" : label} identity=${traffic || line ? s?.identity : null} />
    ${content}
    <${Updated} at=${variant === "stops" ? (dates.length ? Math.min(...dates) : null) : updated}
        stale=${variant !== "stops" && stale} mixed=${variant === "stops"} />
  </div>`;
}

for (const variant of ["departures", "next", "stops", "traffic", "status", "line"]) {
  registerWidget("idfm." + variant, (props) => html`<${Board} ...${props} variant=${variant} />`);
}
