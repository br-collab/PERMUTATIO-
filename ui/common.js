// Shared helpers for ATRIUM and PRAETORIUM. SIMULATOR, NO REAL MONEY, NOT A BANK.
// Values from the snapshot are text, never markup: everything passes through esc().
window.PX = (function () {
  const S = window.SNAPSHOT;
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  // Engine outcomes mapped to the charter's disposition vocabulary (PASS, HOLD, BLOCK, INDETERMINATE).
  const DISPOSITION = {
    RESERVED: ["PASS", "pass", "Reserved within authority"],
    REQUIRES_CHECKER_AND_SECOND_CHANNEL: ["HOLD", "hold", "Checker and second channel required"],
    REQUIRES_HUMAN_GROUP_LIMIT: ["HOLD", "hold", "Group limit reached, bank decision required"],
    REQUIRES_HUMAN_PLATFORM_CAP: ["HOLD", "hold", "Platform cap reached, bank decision required"],
    DISABLED_UNATTENDED: ["HOLD", "hold", "Unattended release disabled, human approval required"],
    REFUSED_STALE_RATE: ["BLOCK", "block", "Refused, conversion rate too old"],
    REFUSED_INSUFFICIENT_FUNDS: ["BLOCK", "block", "Refused, insufficient settled cash"],
    REFUSED_DISABLED: ["BLOCK", "block", "Refused, product or currency disabled"],
    REFUSED_ORIGINAL_UNRESOLVED: ["BLOCK", "block", "Refused, original payment unresolved"],
    REFUSED_NO_APPROVAL: ["BLOCK", "block", "Refused, approval reference missing"],
  };
  const STATUS = {
    RESERVED: ["RESERVED", "pass"], IN_FLIGHT: ["IN FLIGHT", "pass"], SETTLED: ["SETTLED", "pass"],
    UNRESOLVED: ["INDETERMINATE", "unknown"], RESOLVED_NOT_EXECUTED: ["NOT EXECUTED", "unknown"], RELEASED: ["RELEASED", "unknown"],
  };
  const ROUTE = {
    REACHABLE: ["REACHABLE", "pass"], NOT_REACHABLE: ["NOT REACHABLE", "block"],
    UNRESOLVED: ["UNRESOLVED", "unknown"], DISABLED: ["DISABLED", "block"],
  };
  const chip = (word, kind) => `<span class="chip ${esc(kind)}"><i aria-hidden="true"></i>${esc(word)}</span>`;
  const disposition = (outcome) => DISPOSITION[outcome] || ["INDETERMINATE", "unknown", "Unknown outcome"];

  const money = (v, ccy, dp = 0) => {
    const n = Number(v);
    return `${ccy ? ccy + " " : ""}${n.toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp })}`;
  };
  const short = (v) => {
    const n = Number(v);
    if (n >= 1e9) return (n / 1e9).toFixed(n >= 1e10 ? 0 : 1) + "bn";
    if (n >= 1e6) return (n / 1e6).toFixed(n >= 1e8 ? 0 : 1) + "m";
    if (n >= 1e3) return (n / 1e3).toFixed(0) + "k";
    return n.toFixed(0);
  };
  const now = new Date(S.as_of_utc);
  const time = (iso, tz = "America/New_York") => new Date(iso).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: tz });
  const until = (iso) => {
    const m = Math.round((new Date(iso) - now) / 60000);
    if (m <= 0) return `closed ${Math.abs(Math.floor(m / 60))}h ${Math.abs(m % 60)}m ago`;
    return `${Math.floor(m / 60)}h ${m % 60}m left`;
  };
  const stamp = () => `${S.marker}. Synthetic data from engine v${esc(S.engine_version)} at event ${esc(S.event_seq)}, as of ${time(S.as_of_utc)} New York (${new Date(S.as_of_utc).toUTCString().slice(0, 22)} UTC).`;

  return { S, esc, chip, disposition, STATUS, ROUTE, money, short, time, until, now, stamp };
})();

// Main navigation: each tab scrolls to its section on this page and is marked current.
// Tabs for pages the simulator has not built are shown dimmed and do nothing.
(function () {
  const links = Array.from(document.querySelectorAll(".nav a[href^='#']"));
  const bar = document.querySelector(".bar");
  const marker = document.querySelector(".marker");
  const setOffset = () => {
    document.documentElement.style.setProperty("--marker-h", `${marker?.offsetHeight || 0}px`);
    const sticky = bar && getComputedStyle(bar).position === "sticky";
    document.documentElement.style.setProperty("--nav-h", sticky ? `${bar.offsetHeight}px` : "0px");
  };
  setOffset();
  const observer = new ResizeObserver(setOffset);
  if (marker) observer.observe(marker);
  if (bar) observer.observe(bar);
  window.addEventListener("resize", setOffset);
  const mark = (a) => {
    links.forEach((l) => l.removeAttribute("aria-current"));
    a.setAttribute("aria-current", "page");
  };
  links.forEach((a) => a.addEventListener("click", (e) => {
    const target = document.getElementById(a.getAttribute("href").slice(1));
    if (!target) return;
    e.preventDefault();
    target.scrollIntoView({ behavior: "smooth", block: "start" });
    mark(a);
    try { history.replaceState(null, "", a.getAttribute("href")); } catch (_) { /* preview frames */ }
  }));
  document.querySelectorAll(".nav a[aria-disabled]").forEach((a) =>
    a.addEventListener("click", (e) => e.preventDefault()));
})();
