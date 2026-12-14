/*!
 * Brand AI Growth Engine — 第一方追踪 SDK (P4-M14)
 * 轻量、无侵入：不采集密码、表单内容、支付信息、完整 IP 或设备指纹。
 *
 * 用法：
 *   <script async src="https://your-api/api/v1/tracking/sdk.js"
 *           data-tracking-key="pk_xxx"></script>
 *   BageTracker.track('signup_click', {plan: 'pro'});
 *   BageTracker.conversion('signup', {plan: 'pro'});      // 转化事件
 *   BageTracker.consent('granted');                        // 同意
 *   BageTracker.reset();                                   // 重置匿名标识
 */
(function (window, document) {
  "use strict";
  if (window.__BAGE_TRACKER__) return;
  window.__BAGE_TRACKER__ = true;

  var SESSION_TIMEOUT_MS = 30 * 60 * 1000;
  var VISITOR_KEY = "bage_vid";
  var SESSION_KEY = "bage_sid";
  var SESSION_TS_KEY = "bage_sts";
  var CONSENT_KEY = "bage_consent";
  var UTM_KEY = "bage_utm";
  var MAX_BATCH = 20;
  var MAX_RETRY = 2;
  var UTM_FIELDS = ["source", "medium", "campaign", "content", "term"];

  var config = { trackingKey: "", endpoint: "", requireConsent: false, autoPageView: true, debug: false };
  var queue = [];
  var flushTimer = null;
  var lastPath = "";
  var initialState = null;
  // 已发出但尚未完成的请求（用于撤回同意 / reset 时中止）
  var inflight = [];
  // 队列世代：每次清空队列自增，旧世代的请求不会再重试或回填
  var epoch = 0;

  function log() {
    if (config.debug && window.console) {
      try { window.console.log.apply(window.console, ["[BageTracker]"].concat([].slice.call(arguments))); } catch (e) {}
    }
  }

  function storage() {
    try {
      var s = window.localStorage;
      s.setItem("__bage_test__", "1");
      s.removeItem("__bage_test__");
      return s;
    } catch (e) {
      return null;
    }
  }

  function uid() {
    try {
      if (window.crypto && window.crypto.randomUUID) return window.crypto.randomUUID();
      if (window.crypto && window.crypto.getRandomValues) {
        var b = new Uint8Array(16);
        window.crypto.getRandomValues(b);
        return Array.prototype.map.call(b, function (x) { return ("0" + x.toString(16)).slice(-2); }).join("");
      }
    } catch (e) {}
    return String(Date.now()) + Math.random().toString(16).slice(2, 10);
  }

  function getStored(key) {
    var s = storage();
    return s ? s.getItem(key) : null;
  }

  function setStored(key, value) {
    var s = storage();
    if (s) { try { s.setItem(key, value); } catch (e) {} }
  }

  function visitorId() {
    var id = getStored(VISITOR_KEY);
    if (!id) { id = uid(); setStored(VISITOR_KEY, id); }
    return id;
  }

  function sessionId() {
    var now = Date.now();
    var ts = parseInt(getStored(SESSION_TS_KEY) || "0", 10);
    var id = getStored(SESSION_KEY);
    if (!id || !ts || now - ts > SESSION_TIMEOUT_MS) {
      id = uid();
      setStored(SESSION_KEY, id);
      initialState = { fresh: true };
    }
    setStored(SESSION_TS_KEY, String(now));
    return id;
  }

  function consentState() {
    return getStored(CONSENT_KEY) || "unknown";
  }

  function allowed() {
    if (consentState() === "denied") return false;
    if (config.requireConsent && consentState() !== "granted") return false;
    return true;
  }

  function readUtm() {
    var result = {};
    var found = false;
    try {
      var search = (window.location.search || "").replace(/^\?/, "");
      if (search) {
        search.split("&").forEach(function (pair) {
          var idx = pair.indexOf("=");
          if (idx < 0) return;
          var key = decodeURIComponent(pair.slice(0, idx)).toLowerCase();
          var name = key.indexOf("utm_") === 0 ? key.slice(4) : "";
          if (UTM_FIELDS.indexOf(name) >= 0) {
            result[name] = decodeURIComponent(pair.slice(idx + 1)).slice(0, 200);
            found = true;
          }
        });
      }
    } catch (e) {}
    if (found) {
      try { setStored(UTM_KEY, JSON.stringify(result)); } catch (e) {}
      return result;
    }
    var stored = getStored(UTM_KEY);
    if (stored) {
      try { return JSON.parse(stored) || {}; } catch (e) {}
    }
    return {};
  }

  function endpoint() {
    if (config.endpoint) return config.endpoint.replace(/\/$/, "");
    var script = document.currentScript;
    if (script && script.src) return script.src.replace(/\/sdk\.js.*$/, "");
    return "";
  }

  function enqueue(payload) {
    if (!allowed()) return;
    queue.push(payload);
    if (queue.length >= MAX_BATCH) flush();
    else if (!flushTimer) flushTimer = window.setTimeout(flush, 1200);
  }

  // 统一清理：清空未发送队列、取消待触发的 flush、中止尚未完成的请求。
  // 只影响"尚未发送"的事件；服务端已接收的数据无法通过此函数撤回。
  function clearQueue() {
    queue = [];
    epoch += 1;
    if (flushTimer) {
      try { window.clearTimeout(flushTimer); } catch (e) {}
      flushTimer = null;
    }
    var pending = inflight;
    inflight = [];
    pending.forEach(function (controller) {
      try { controller.abort(); } catch (e) {}
    });
    return true;
  }

  function send(batch, attempt) {
    var url = endpoint() + "/api/v1/tracking/events/batch";
    var body = JSON.stringify({ tracking_key: config.trackingKey, events: batch });
    var myEpoch = epoch;
    var controller = null;
    try {
      if (window.fetch) {
        var options = {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: body,
          keepalive: true,
          credentials: "omit",
          mode: "cors"
        };
        if (window.AbortController) {
          controller = new window.AbortController();
          options.signal = controller.signal;
          inflight.push(controller);
        }
        var settle = function () {
          var index = inflight.indexOf(controller);
          if (index >= 0) inflight.splice(index, 1);
        };
        window.fetch(url, options).then(function (res) {
          settle();
          if (myEpoch !== epoch) return;
          if (!res.ok && res.status >= 500 && attempt < MAX_RETRY) {
            window.setTimeout(function () {
              if (myEpoch !== epoch) return;
              send(batch, attempt + 1);
            }, 800 * (attempt + 1));
          }
        }).catch(function () {
          settle();
          if (myEpoch !== epoch) return;
          if (attempt < MAX_RETRY) {
            window.setTimeout(function () {
              if (myEpoch !== epoch) return;
              send(batch, attempt + 1);
            }, 800 * (attempt + 1));
          }
        });
        return true;
      }
      if (window.navigator && window.navigator.sendBeacon) {
        window.navigator.sendBeacon(url, new window.Blob([body], { type: "application/json" }));
        return true;
      }
      var xhr = new window.XMLHttpRequest();
      xhr.open("POST", url, true);
      xhr.setRequestHeader("Content-Type", "application/json");
      xhr.send(body);
      return true;
    } catch (e) {
      return false;
    }
  }

  function flush() {
    if (flushTimer) { window.clearTimeout(flushTimer); flushTimer = null; }
    if (!queue.length) return;
    // 撤回同意 / 重置后不再发送任何遗留事件
    if (!allowed()) { clearQueue(); return; }
    var batch = queue.splice(0, MAX_BATCH);
    var myEpoch = epoch;
    if (!send(batch, 0) && myEpoch === epoch) { queue = batch.concat(queue); }
  }

  function baseEvent(name, type, metadata) {
    var utm = readUtm();
    var payload = {
      event_id: uid(),
      event_name: name,
      visitor_id: visitorId(),
      session_id: sessionId(),
      event_time: new Date().toISOString(),
      page_url: (window.location.href || "").slice(0, 2000),
      page_path: (window.location.pathname || "/").slice(0, 2000),
      referrer: (document.referrer || "").slice(0, 2000),
      utm: utm,
      consent: consentState()
    };
    if (type) payload.event_type = type;
    if (metadata) payload.metadata = metadata;
    return payload;
  }

  function cleanProps(props) {
    if (!props || typeof props !== "object") return null;
    var out = {};
    var count = 0;
    for (var key in props) {
      if (!Object.prototype.hasOwnProperty.call(props, key)) continue;
      if (count >= 20) break;
      var value = props[key];
      var type = typeof value;
      if (type === "string") out[key] = value.slice(0, 200);
      else if (type === "number" || type === "boolean") out[key] = value;
      else continue;
      count += 1;
    }
    return count ? out : null;
  }

  function pageView() {
    var path = (window.location.pathname || "/") + (window.location.search || "");
    if (path === lastPath) return;
    lastPath = path;
    enqueue(baseEvent("page_view", "page_view"));
  }

  function track(name, props) {
    if (!name || typeof name !== "string") return false;
    enqueue(baseEvent(name.slice(0, 120), "custom", cleanProps(props)));
    return true;
  }

  function conversion(name, props, value) {
    if (!name || typeof name !== "string") return false;
    var payload = baseEvent(name.slice(0, 120), "conversion", cleanProps(props));
    if (typeof value === "number" && isFinite(value) && value >= 0) payload.conversion_value = value;
    enqueue(payload);
    return true;
  }

  function consent(state) {
    if (state !== "granted" && state !== "denied") return false;
    setStored(CONSENT_KEY, state);
    if (state === "denied") {
      // 撤回同意：立即丢弃所有尚未发送的事件并中止未完成的请求，
      // 不为了清理队列发起任何新的网络请求；服务端已接收的数据不在此承诺撤回。
      clearQueue();
      return true;
    }
    // 重新授权：不恢复撤回前的队列，只从当前页面开始产生新事件
    lastPath = "";
    if (config.autoPageView) pageView();
    return true;
  }

  function reset() {
    // 先清空队列，避免旧 visitor/session 的待发送事件在 reset 后继续上报
    clearQueue();
    var s = storage();
    if (s) {
      try {
        s.removeItem(VISITOR_KEY);
        s.removeItem(SESSION_KEY);
        s.removeItem(SESSION_TS_KEY);
        s.removeItem(UTM_KEY);
      } catch (e) {}
    }
    lastPath = "";
    initialState = { fresh: true };
    return true;
  }

  function hookHistory() {
    try {
      ["pushState", "replaceState"].forEach(function (method) {
        var original = window.history[method];
        if (!original) return;
        window.history[method] = function () {
          var result = original.apply(this, arguments);
          try { pageView(); } catch (e) {}
          return result;
        };
      });
      window.addEventListener("popstate", function () { try { pageView(); } catch (e) {} });
    } catch (e) {}
  }

  function start() {
    if (!config.trackingKey) { log("missing tracking key"); return; }
    var fresh = !getStored(SESSION_KEY) || !getStored(SESSION_TS_KEY);
    sessionId();
    if (consentState() === "unknown" && !config.requireConsent) {
      // 未要求同意时按最小必要采集，仍可通过 consent('denied') 立即停止
    }
    if (allowed() && (fresh || (initialState && initialState.fresh))) {
      var payload = baseEvent("session_start", "session_start");
      enqueue(payload);
      initialState = null;
    }
    if (config.autoPageView) pageView();
    hookHistory();
    try {
      window.addEventListener("pagehide", flush);
      document.addEventListener("visibilitychange", function () {
        if (document.visibilityState === "hidden") flush();
      });
    } catch (e) {}
  }

  function init(options) {
    options = options || {};
    config.trackingKey = options.trackingKey || config.trackingKey;
    config.endpoint = options.endpoint || config.endpoint;
    if (typeof options.requireConsent === "boolean") config.requireConsent = options.requireConsent;
    if (typeof options.autoPageView === "boolean") config.autoPageView = options.autoPageView;
    if (options.debug) config.debug = true;
    start();
    return api;
  }

  function boot() {
    var script = document.currentScript || (function () {
      var list = document.getElementsByTagName("script");
      for (var i = list.length - 1; i >= 0; i -= 1) {
        if (list[i].src && list[i].src.indexOf("/api/v1/tracking/sdk.js") >= 0) return list[i];
      }
      return null;
    })();
    var key = script ? script.getAttribute("data-tracking-key") : "";
    if (key) {
      config.trackingKey = key;
      config.requireConsent = script.getAttribute("data-require-consent") === "true";
      start();
    }
  }

  var api = {
    init: init,
    track: track,
    conversion: conversion,
    pageView: pageView,
    consent: consent,
    reset: reset,
    flush: flush,
    // 诊断用：当前尚未发送的事件数量（不包含已发出的请求）
    pendingCount: function () { return queue.length; },
    consentState: consentState,
    visitorId: visitorId,
    sessionId: sessionId
  };
  window.BageTracker = api;

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () { try { boot(); } catch (e) {} });
  } else {
    try { boot(); } catch (e) {}
  }
})(window, document);
