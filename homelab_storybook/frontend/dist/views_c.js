// Search, settings (notifications, maintenance) and the export/import section of the recovery module.
import { ApiError, api, banner, button, empty, errText, field, fmtTime, get, h, objectLink, qs, select, table, t, toast, tone, upload } from "./lib.js";

// ---------------------------------------------------------------- search
function resultLink(r) {
  if (r.key.startsWith("ha:")) return objectLink(r.key, r.title);
  const id = r.key.split(":")[1];
  const route = r.key.startsWith("doc:") ? "doc" : r.key.startsWith("issue:") ? "issue" : "project";
  return h("a", { href: "#/" + route + "?id=" + id }, r.title);
}
function highlight(snippet) {
  // The server marks hits with [ ]. Text only, never HTML.
  const out = [];
  for (const part of String(snippet || "").split(/(\[[^\]]*\])/)) {
    if (part.startsWith("[") && part.endsWith("]")) out.push(h("strong", {}, part.slice(1, -1)));
    else if (part) out.push(part);
  }
  return out;
}
export async function searchView(ctx) {
  const q = (ctx.query.q || "").trim();
  const root = h("div", { class: "stack" }, h("h1", {}, t("search.title")), h("p", { class: "muted" }, t("search.intro")));
  if (!q) { root.append(empty(t("search.empty_query"))); return root; }
  const result = await get("search" + qs({ q, limit: 50 }));
  root.append(h("p", { class: "muted" }, t("search.count", { n: result.items.length, q })));
  root.append(table([
    { label: t("col.type"), render: (r) => tone("neutral", t("kind." + r.kind) === "kind." + r.kind ? r.kind : t("kind." + r.kind)) },
    { label: t("col.title"), render: resultLink },
    { label: t("search.match"), render: (r) => h("span", { class: "small" }, highlight(r.snippet)) },
  ], result.items) || empty(t("search.none")));
  return root;
}

// ---------------------------------------------------------------- settings
const MIB = 1024 * 1024;
const mib = (bytes) => bytes === null || bytes === undefined ? "-" : Math.round(bytes / MIB) + " MiB";

export async function settingsView(ctx) {
  const [cfg, history, status] = await Promise.all([get("notifications/config"), get("notifications/history"), get("maintenance/status")]);
  const root = h("div", { class: "stack" }, h("h1", {}, t("settings.title")));

  // notifications
  const rules = cfg.rules;
  root.append(h("h2", {}, t("notif.title")), h("p", { class: "muted" }, t("notif.intro")));
  root.append(h("section", { class: "card stack" },
    h("p", {}, h("strong", {}, t("notif.state")), " ", cfg.enabled ? tone("warn", t("notif.on")) : tone("neutral", t("notif.off"))),
    cfg.enabled ? h("p", {}, t("notif.server"), ": ", h("code", {}, cfg.server || "-"), " · ", t("notif.topic"), ": ", h("code", {}, cfg.topic || "-"), " · ",
      t("notif.token"), ": ", cfg.token_set ? t("notif.token_set") : t("notif.token_none")) : banner(t("notif.how_to_enable")),
    cfg.enabled && !cfg.target_valid ? banner(t("notif.invalid_target", { code: errText({ detail: cfg.target_error }) }), "bad") : null));

  const events = {};
  const eventBoxes = ["critical", "change", "info"].map((kind) => {
    const box = h("input", { type: "checkbox" }); box.checked = !!rules.events[kind]; events[kind] = box;
    return h("label", { class: "inline" }, box, t("notif.event." + kind));
  });
  const minSeverity = select([["info", t("notif.sev.info")], ["warning", t("notif.sev.warning")], ["critical", t("notif.sev.critical")]], rules.min_severity);
  const dedup = h("input", { type: "number", min: 1, max: 10080, value: Math.round(rules.dedup_seconds / 60) });
  const cap = h("input", { type: "number", min: 1, max: 200, value: rules.daily_cap });
  const quietOn = h("input", { type: "checkbox" }); quietOn.checked = !!rules.quiet_hours;
  const qStart = h("input", { type: "time", value: rules.quiet_hours ? rules.quiet_hours.start : "22:00" });
  const qEnd = h("input", { type: "time", value: rules.quiet_hours ? rules.quiet_hours.end : "07:00" });
  const message = h("div", { role: "status", class: "small" });
  root.append(h("section", { class: "card stack" }, h("h3", {}, t("notif.rules")), h("div", { class: "stack" }, eventBoxes),
    field(t("notif.min_severity"), minSeverity), field(t("notif.dedup"), dedup), field(t("notif.cap"), cap),
    h("div", { class: "row" }, h("label", { class: "inline" }, quietOn, t("notif.quiet")), qStart, "–", qEnd),
    h("p", { class: "muted small" }, t("notif.example")),
    h("div", { class: "row" }, button(t("common.save"), async () => {
      try {
        await api("PATCH", "notifications/config", {
          events: Object.fromEntries(Object.entries(events).map(([k, b]) => [k, b.checked])), min_severity: minSeverity.value,
          dedup_seconds: Math.max(1, Number(dedup.value) || 60) * 60, daily_cap: Math.max(1, Number(cap.value) || 20),
          quiet_hours: quietOn.checked ? { start: qStart.value, end: qEnd.value } : null });
        toast(t("doc.saved"));
      } catch (e) { message.textContent = errText(e); }
    }, "primary"), button(t("notif.test"), async () => {
      if (!window.confirm(t("notif.test_confirm"))) return;
      try { const r = await api("POST", "notifications/test", { confirm: true }); message.textContent = r.status === "sent" ? t("notif.test_sent") : t("notif.test_failed", { code: errText({ detail: r.error || r.status }) }); ctx.refresh(); }
      catch (e) { message.textContent = errText(e); }
    })), message));

  root.append(h("h3", {}, t("notif.history")), table([
    { label: t("col.when"), render: (r) => fmtTime(r.created_at) },
    { label: t("col.type"), render: (r) => t("notif.event." + r.kind) === "notif.event." + r.kind ? r.kind : t("notif.event." + r.kind) },
    { label: t("col.state"), render: (r) => tone(r.status === "sent" ? "ok" : r.status === "failed" ? "bad" : "neutral", t("notif.status." + r.status)) },
    { label: t("notif.attempts"), render: (r) => String(r.attempts) },
    { label: t("notif.error"), render: (r) => r.error ? errText({ detail: r.error }) : "" },
  ], history.items) || empty(t("notif.no_history")));

  // maintenance
  const disk = status.disk;
  root.append(h("h2", {}, t("maint.title")), h("section", { class: "card stack" },
    h("p", {}, t("maint.disk"), ": ", h("strong", {}, mib(disk.free_bytes)), " ", tone(disk.state === "ok" ? "ok" : disk.state === "low" ? "warn" : "bad", t("maint.disk." + disk.state))),
    h("p", { class: "muted small" }, t("maint.thresholds", { warn: mib(disk.warn_below_bytes), stop: mib(disk.stop_below_bytes) })),
    h("p", {}, t("maint.db"), ": ", mib(status.database_bytes), " · ", t("maint.memory"), ": ", mib(status.rss_bytes), " · ", t("maint.queue"), ": ", String(status.notification_queue)),
    h("p", {}, t("maint.last_scan"), ": ", status.last_successful_scan ? fmtTime(status.last_successful_scan) : t("common.not_collected")),
    h("p", { class: "muted small" }, Object.entries(status.rows).map(([k, v]) => k + ": " + v).join(" · ")),
    h("div", { class: "row" }, button(t("maint.prune"), async () => {
      try { const r = await api("POST", "maintenance/prune", {}); toast(t("maint.pruned", { n: r.outbox + r.audit + r.versions + r.files })); ctx.refresh(); } catch (e) { toast(errText(e)); }
    }))));
  return root;
}

// ---------------------------------------------------------------- export / import (used in the recovery module)
function sizeText(bytes) { return bytes > MIB ? (bytes / MIB).toFixed(1) + " MiB" : Math.max(1, Math.round(bytes / 1024)) + " KiB"; }

export async function transferSection(ctx) {
  const exports = await get("exports");
  const root = h("section", { class: "stack" }, h("h2", {}, t("transfer.title")), h("p", { class: "muted" }, t("transfer.intro")));

  // export
  const mode = select([["user_content", t("transfer.mode.user_content")], ["restricted", t("transfer.mode.restricted")]], "user_content");
  const confirmBox = h("input", { type: "checkbox" });
  const confirmLabel = h("label", { class: "inline" }, confirmBox, t("transfer.confirm_personal"));
  const exportMessage = h("div", { role: "status" });
  const syncMode = () => { confirmLabel.hidden = mode.value !== "user_content"; };
  mode.addEventListener("change", syncMode); syncMode();
  root.append(h("div", { class: "card stack" }, h("h3", {}, t("transfer.export")), banner(t("transfer.not_encrypted"), "warn"),
    field(t("transfer.mode"), mode), h("p", { class: "muted small" }, t("transfer.mode_note")), confirmLabel,
    h("div", { class: "row" }, button(t("transfer.create"), async () => {
      if (mode.value === "user_content" && !confirmBox.checked) { exportMessage.textContent = t("transfer.confirm_needed"); return; }
      exportMessage.textContent = t("transfer.creating");
      try { const r = await api("POST", "exports", { mode: mode.value, confirm_user_content: confirmBox.checked }); toast(t("transfer.created", { name: r.filename })); ctx.refresh(); }
      catch (e) { exportMessage.textContent = errText(e); }
    }, "primary")), exportMessage));
  root.append(table([
    { label: t("col.when"), render: (e) => fmtTime(e.created_at) },
    { label: t("transfer.mode"), render: (e) => t("transfer.mode." + e.mode) },
    { label: t("transfer.size"), render: (e) => sizeText(e.size_bytes || 0) },
    { label: "SHA-256", render: (e) => h("code", { class: "small" }, (e.sha256 || "").slice(0, 16) + "...") },
    { label: "", render: (e) => e.available ? h("a", { class: "btn", href: "api/v1/exports/" + e.id + "/download", download: e.filename }, t("transfer.download")) : tone("neutral", t("transfer.gone")) },
  ], exports.items) || empty(t("transfer.no_exports")));

  // import / restore
  const file = h("input", { type: "file", accept: ".zip,application/zip", "aria-label": t("transfer.file") });
  const reportBox = h("div", { class: "stack" });
  const importMessage = h("div", { role: "status" });
  root.append(h("div", { class: "card stack" }, h("h3", {}, t("transfer.import")), banner(t("transfer.import_warning"), "warn"), field(t("transfer.file"), file),
    h("div", { class: "row" }, button(t("transfer.check"), async () => {
      reportBox.replaceChildren(); importMessage.textContent = "";
      if (!file.files.length) { importMessage.textContent = t("transfer.pick_file"); return; }
      importMessage.textContent = t("transfer.checking");
      try {
        const r = await upload("imports/validate", file.files[0]);
        importMessage.textContent = "";
        reportBox.replaceChildren(report(r));
      } catch (e) { importMessage.textContent = e instanceof ApiError && e.status === 422 ? t("transfer.rejected", { code: errText(e) }) : errText(e); }
    })), importMessage, reportBox));
  return root;
}

function report(r) {
  const box = h("div", { class: "stack" }, banner(t("transfer.valid"), ""),
    h("p", {}, t("transfer.exported"), ": ", fmtTime(r.exported_at), " · ", t("transfer.app_version"), ": ", r.app_version, " · ", t("transfer.schema"), ": ", r.package_schema_version, " → ", r.app_schema_version),
    h("p", {}, t("transfer.contains"), ": ", r.includes_user_content ? tone("ok", t("transfer.with_personal")) : tone("warn", t("transfer.without_personal"))),
    table([{ label: t("transfer.table"), render: (x) => x[0] }, { label: t("transfer.in_package"), render: (x) => String(x[1].rows) }, { label: t("transfer.current"), render: (x) => String(x[1].current_rows) }], Object.entries(r.tables)),
    r.warnings.length ? banner(t("transfer.ignored", { n: r.warnings.length }), "warn") : null,
    h("p", {}, r.effect));
  if (!r.can_apply) { box.append(banner(t("transfer.cannot_apply"), "bad")); return box; }
  const typed = h("input", { type: "text", autocomplete: "off", "aria-label": t("transfer.type_restore") });
  const go = button(t("transfer.restore"), async () => {
    go.disabled = true;
    try {
      const done = await api("POST", "imports/" + r.import_id + "/apply", { confirm_text: typed.value });
      toast(t("transfer.restored")); box.replaceChildren(banner(t("transfer.restored_note", { name: done.pre_restore_backup }), ""));
      setTimeout(() => { location.hash = "#/overview"; location.reload(); }, 2500);
    } catch (e) { toast(errText(e)); go.disabled = typed.value !== "RESTORE"; }
  }, "danger");
  go.disabled = true;
  typed.addEventListener("input", () => { go.disabled = typed.value !== "RESTORE"; });
  box.append(field(t("transfer.type_restore"), typed), h("div", { class: "row" }, go));
  return box;
}
