.pragma library

var MAX_JSON_BYTES = 131072
var MAX_ITEMS = 64
var MAX_TEXT_LEN = 120
var MAX_ID_LEN = 160

function sanitizePlainText(value, maxLen) {
  if (value === null || value === undefined) return ""
  var limit = (typeof maxLen === "number" && maxLen > 0) ? maxLen : MAX_TEXT_LEN
  var str = String(value)
  // Remove control characters and neutralize markup delimiters before passing
  // dynamic strings into any shared component sink (tooltips, buttons, labels).
  str = str.replace(/[\u0000-\u001f\u007f]/g, " ")
  str = str.replace(/[<>]/g, "")
  str = str.replace(/\s+/g, " ").trim()
  if (str.length > limit) {
    str = str.slice(0, limit)
  }
  return str
}

function validateActionId(value) {
  if (typeof value !== "string") return ""
  var trimmed = value.trim()
  if (trimmed.length === 0 || trimmed.length > MAX_ID_LEN) return ""
  if (trimmed.charAt(0) === "-") return ""
  if (/[\u0000-\u001f\u007f]/.test(trimmed)) return ""
  return trimmed
}

function finiteNumberOrNull(value) {
  if (value === null || value === undefined || typeof value === "boolean") return null
  var num = Number(value)
  return isFinite(num) ? num : null
}

function nonNegIntOrNull(value) {
  var num = finiteNumberOrNull(value)
  if (num === null || num < 0) return null
  return Math.round(num)
}

function parseJsonSafe(raw) {
  if (typeof raw !== "string") return null
  if (raw.length === 0 || raw.length > MAX_JSON_BYTES) return null
  var trimmed = raw.trim()
  if (trimmed.length === 0) return null
  try {
    var parsed = JSON.parse(trimmed)
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      return parsed
    }
    return null
  } catch (e) {
    return null
  }
}

function extractGraphTelemetry(statusObj) {
  var out = {
    available: false,
    quantum: null,
    rate: null,
    latencyMs: null,
    dspLoad: null,
    governor: ""
  }
  if (!statusObj || typeof statusObj !== "object") return out
  out.available = true
  var graph = (statusObj.graph && typeof statusObj.graph === "object") ? statusObj.graph : null
  if (graph) {
    out.quantum = nonNegIntOrNull(graph.quantum)
    out.rate = nonNegIntOrNull(graph.rate)
    out.latencyMs = finiteNumberOrNull(graph.latency_ms)
    out.dspLoad = finiteNumberOrNull(graph.dsp_load)
  }
  if (statusObj.hardware && statusObj.hardware.cpu && typeof statusObj.hardware.cpu.governor === "string") {
    out.governor = sanitizePlainText(statusObj.hardware.cpu.governor, 48)
  }
  return out
}

function extractWatchTelemetry(watchObj) {
  var out = {
    available: false,
    quantum: null,
    rate: null,
    latencyMs: null,
    dspLoad: null,
    xruns: null,
    driverName: ""
  }
  if (!watchObj || typeof watchObj !== "object") return out
  out.available = true
  var driver = (watchObj.driver && typeof watchObj.driver === "object") ? watchObj.driver : null
  if (driver) {
    out.quantum = nonNegIntOrNull(driver.quantum)
    out.rate = nonNegIntOrNull(driver.rate)
    out.latencyMs = finiteNumberOrNull(driver.latency_ms)
    out.dspLoad = finiteNumberOrNull(driver.dsp_load)
    out.xruns = nonNegIntOrNull(driver.xruns)
    if (typeof driver.name === "string") {
      out.driverName = sanitizePlainText(driver.name, 80)
    }
  }
  if (out.xruns === null) {
    out.xruns = nonNegIntOrNull(watchObj.total_errors)
  }
  return out
}

function mergeTelemetry(graphData, watchData) {
  var g = graphData || {}
  var w = watchData || {}
  var quantum = (g.quantum !== null && g.quantum !== undefined) ? g.quantum : (w.quantum !== undefined ? w.quantum : null)
  var rate = (g.rate !== null && g.rate !== undefined) ? g.rate : (w.rate !== undefined ? w.rate : null)
  var latencyMs = (g.latencyMs !== null && g.latencyMs !== undefined) ? g.latencyMs : (w.latencyMs !== undefined ? w.latencyMs : null)
  if (latencyMs === null && quantum !== null && rate !== null && rate > 0) {
    latencyMs = Math.round((quantum / rate) * 100000) / 100
  }
  var dspLoad = (g.dspLoad !== null && g.dspLoad !== undefined) ? g.dspLoad : (w.dspLoad !== undefined ? w.dspLoad : null)
  var xruns = (w.xruns !== null && w.xruns !== undefined) ? w.xruns : null
  return {
    available: !!(g.available || w.available),
    quantum: quantum,
    rate: rate,
    latencyMs: latencyMs,
    dspLoad: dspLoad,
    xruns: xruns,
    governor: g.governor || "",
    driverName: w.driverName || ""
  }
}

function normalizeItemList(rawList, includeDetail) {
  var result = []
  if (!Array.isArray(rawList)) return result
  var seen = Object.create(null)
  var limit = Math.min(rawList.length, MAX_ITEMS)
  for (var i = 0; i < limit; i++) {
    var entry = rawList[i]
    var itemId = ""
    var label = ""
    var detail = ""
    if (typeof entry === "string") {
      itemId = validateActionId(entry)
      label = sanitizePlainText(itemId, 64)
    } else if (entry && typeof entry === "object") {
      var rawId = entry.id || entry.app_id || entry.unit || entry.name || ""
      itemId = validateActionId(String(rawId))
      var rawLabel = entry.label || entry.display_name || entry.name || itemId
      label = sanitizePlainText(String(rawLabel), 64)
      if (includeDetail) {
        var parts = []
        if (label !== itemId && itemId.length > 0) {
          parts.push(sanitizePlainText(itemId, 64))
        }
        if (typeof entry.freezer_state === "string" && entry.freezer_state.trim().length > 0) {
          parts.push(sanitizePlainText(entry.freezer_state, 24))
        } else if (typeof entry.kind === "string" && entry.kind.trim().length > 0) {
          parts.push(sanitizePlainText(entry.kind, 24))
        } else if (typeof entry.type === "string" && entry.type.trim().length > 0) {
          parts.push(sanitizePlainText(entry.type, 24))
        }
        detail = parts.join(" · ")
      }
    }
    if (itemId.length === 0 || seen[itemId]) continue
    seen[itemId] = true
    result.push({
      id: itemId,
      label: label.length > 0 ? label : sanitizePlainText(itemId, 64),
      detail: detail
    })
  }
  return result
}

function extractSessionStatus(sessionObj) {
  var out = {
    available: false,
    sessionState: "off",
    preset: "",
    driftCount: 0,
    pausedItems: [],
    whitelistedItems: []
  }
  if (!sessionObj || typeof sessionObj !== "object") return out
  out.available = true

  var rawState = sessionObj.state
  if (typeof rawState === "string") {
    var lower = rawState.trim().toLowerCase()
    if (lower === "on" || lower === "active" || lower === "enabled") {
      out.sessionState = "on"
    } else if (lower === "stale") {
      out.sessionState = "stale"
    } else {
      out.sessionState = "off"
    }
  } else if (typeof sessionObj.active === "boolean") {
    out.sessionState = sessionObj.active ? "on" : "off"
  } else if (typeof sessionObj.enabled === "boolean") {
    out.sessionState = sessionObj.enabled ? "on" : "off"
  }

  if (typeof sessionObj.preset === "string") {
    out.preset = sanitizePlainText(sessionObj.preset, 32)
  }

  if (Array.isArray(sessionObj.drift)) {
    out.driftCount = sessionObj.drift.length
  }

  var rawPaused = Array.isArray(sessionObj.paused)
    ? sessionObj.paused
    : (Array.isArray(sessionObj.paused_apps)
      ? sessionObj.paused_apps
      : (Array.isArray(sessionObj.paused_items) ? sessionObj.paused_items : []))
  out.pausedItems = normalizeItemList(rawPaused, true)

  var rawWhitelist = Array.isArray(sessionObj.whitelisted)
    ? sessionObj.whitelisted
    : (Array.isArray(sessionObj.whitelist)
      ? sessionObj.whitelist
      : (Array.isArray(sessionObj.never_pause) ? sessionObj.never_pause : []))
  out.whitelistedItems = normalizeItemList(rawWhitelist, false)

  return out
}

function severityState(sessionState, driftCount, dspLoad, xruns) {
  if (sessionState === "on" && typeof xruns === "number" && xruns > 0) {
    return "urgent"
  }
  if (sessionState === "stale" || (typeof driftCount === "number" && driftCount > 0)) {
    return "warning"
  }
  if (typeof dspLoad === "number" && dspLoad > 0.8) {
    return "warning"
  }
  return "normal"
}
