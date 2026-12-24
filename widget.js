const { html, hooks, Icon, now, registerWidget, live: state = window.DashHub.state, t } = window.DashHub;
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

const transportIcons = {
  "metro": "M17.2 20L19 21.5V22H5V21.5L6.8 20H5C3.89543 20 3 19.1046 3 18V7C3 4.79086 4.79086 3 7 3H17C19.2091 3 21 4.79086 21 7V18C21 19.1046 20.1046 20 19 20H17.2ZM13 5V11H19V7C19 5.89543 18.1046 5 17 5H13ZM11 5H7C5.89543 5 5 5.89543 5 7V11H11V5ZM19 13H5V18H19V13ZM7.5 17C6.67157 17 6 16.3284 6 15.5C6 14.6716 6.67157 14 7.5 14C8.32843 14 9 14.6716 9 15.5C9 16.3284 8.32843 17 7.5 17ZM16.5 17C15.6716 17 15 16.3284 15 15.5C15 14.6716 15.6716 14 16.5 14C17.3284 14 18 14.6716 18 15.5C18 16.3284 17.3284 17 16.5 17Z",
  "rer": "M17.2 20L19 21.5V22H5V21.5L6.8 20H5C3.89543 20 3 19.1046 3 18V7C3 4.79086 4.79086 3 7 3H17C19.2091 3 21 4.79086 21 7V18C21 19.1046 20.1046 20 19 20H17.2ZM7 5C5.89543 5 5 5.89543 5 7V18H19V7C19 5.89543 18.1046 5 17 5H7ZM12 17C10.8954 17 10 16.1046 10 15C10 13.8954 10.8954 13 12 13C13.1046 13 14 13.8954 14 15C14 16.1046 13.1046 17 12 17ZM6 7H18V11H6V7Z",
  "train": "M17.2 20L19 21.5V22H5V21.5L6.8 20H5C3.89543 20 3 19.1046 3 18V7C3 4.79086 4.79086 3 7 3H17C19.2091 3 21 4.79086 21 7V18C21 19.1046 20.1046 20 19 20H17.2ZM7 5C5.89543 5 5 5.89543 5 7V18H19V7C19 5.89543 18.1046 5 17 5H7ZM12 17C10.8954 17 10 16.1046 10 15C10 13.8954 10.8954 13 12 13C13.1046 13 14 13.8954 14 15C14 16.1046 13.1046 17 12 17ZM6 7H18V11H6V7Z",
  "tram": "M17.2 20L19 21.5V22H5V21.5L6.8 20H5C3.89543 20 3 19.1046 3 18V7C3 4.79086 4.79086 3 7 3H17C19.2091 3 21 4.79086 21 7V18C21 19.1046 20.1046 20 19 20H17.2ZM7 5C5.89543 5 5 5.89543 5 7V18H19V7C19 5.89543 18.1046 5 17 5H7ZM12 17C10.8954 17 10 16.1046 10 15C10 13.8954 10.8954 13 12 13C13.1046 13 14 13.8954 14 15C14 16.1046 13.1046 17 12 17ZM6 7H18V11H6V7Z",
  "bus": "M17 20H7V21C7 21.5523 6.55228 22 6 22H5C4.44772 22 4 21.5523 4 21V20H3V12H2V8H3V5C3 3.89543 3.89543 3 5 3H19C20.1046 3 21 3.89543 21 5V8H22V12H21V20H20V21C20 21.5523 19.5523 22 19 22H18C17.4477 22 17 21.5523 17 21V20ZM19 12V5H5V12H19ZM19 14H5V18H19V14ZM6 15H10V17H6V15ZM14 15H18V17H14V15Z",
  "cableway": "M4 15V8.5C4 6.01472 6.01472 4 8.5 4C10.9853 4 13 6.01472 13 8.5V15.5C13 16.8807 14.1193 18 15.5 18C16.8807 18 18 16.8807 18 15.5V8.82929C16.8348 8.41746 16 7.30622 16 6C16 4.34315 17.3431 3 19 3C20.6569 3 22 4.34315 22 6C22 7.30622 21.1652 8.41746 20 8.82929V15.5C20 17.9853 17.9853 20 15.5 20C13.0147 20 11 17.9853 11 15.5V8.5C11 7.11929 9.88071 6 8.5 6C7.11929 6 6 7.11929 6 8.5V15H9L5 20L1 15H4ZM19 7C19.5523 7 20 6.55228 20 6C20 5.44772 19.5523 5 19 5C18.4477 5 18 5.44772 18 6C18 6.55228 18.4477 7 19 7Z",
  "funicular": "M4 15V8.5C4 6.01472 6.01472 4 8.5 4C10.9853 4 13 6.01472 13 8.5V15.5C13 16.8807 14.1193 18 15.5 18C16.8807 18 18 16.8807 18 15.5V8.82929C16.8348 8.41746 16 7.30622 16 6C16 4.34315 17.3431 3 19 3C20.6569 3 22 4.34315 22 6C22 7.30622 21.1652 8.41746 20 8.82929V15.5C20 17.9853 17.9853 20 15.5 20C13.0147 20 11 17.9853 11 15.5V8.5C11 7.11929 9.88071 6 8.5 6C7.11929 6 6 7.11929 6 8.5V15H9L5 20L1 15H4ZM19 7C19.5523 7 20 6.55228 20 6C20 5.44772 19.5523 5 19 5C18.4477 5 18 5.44772 18 6C18 6.55228 18.4477 7 19 7Z"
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
  const glyph = Object.prototype.hasOwnProperty.call(transportIcons, mode) ? transportIcons[mode] : null;
  const fullName = glyph ? t("idfm.mode_" + mode) + " " + name : name;
  return html`<span class="dh-idfm-badge" style=${style} data-mode=${mode} role="img" aria-label=${fullName} title=${fullName}>
    ${glyph && html`<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d=${glyph}/></svg>`}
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

const coverageLabel = (reason) => ["not_covered", "no_data"].includes(reason) ? "idfm.traffic_" + reason : null;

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
              <${Icon} name=${glyph} size=${16} /><b>${t(severity === "unknown" ? coverageLabel(unavailable) || "idfm." + unavailable : statusLabel)}</b>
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
  const hasSelection = ["route", "towards", "town", "stop_query", "stop", "stops", "lines"].some((key) => w[key] != null);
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
      <${Empty} status=${configured ? widget && !traffic && !line ? "choose_stop_again" : "pending" : pick} /></div>`;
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
      <div><b>${t(coverageLabel(minor) || statusLabel)}</b>
      ${!coverageLabel(minor) && html`<small>${stateType === "unknown" ? t("idfm." + minor) : t("idfm.route_scope")}</small>`}</div>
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
