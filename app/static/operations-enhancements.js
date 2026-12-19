/* Progressive, dependency-free enhancements for the protected operations UI. */
(() => {
  const byId = (id) => document.getElementById(id);

  function addStyles() {
    const style = document.createElement("style");
    style.textContent = `
      .public-link{display:inline-block;color:inherit;font-size:.78rem;margin-top:.35rem}
      .capability-note{max-width:18rem;margin:.25rem 0 0;font-size:.76rem;color:#56645d}
      .capability-note.warning{color:#815712}.evidence-ledger{margin-top:1rem;padding:1rem;border:1px solid #d8ceb9;border-radius:.55rem;background:#fbf8ef}
      .evidence-ledger h3{margin:0 0 .5rem;font-size:1rem}.evidence-ledger p{margin:.45rem 0}.evidence-ledger .entry{padding:.65rem 0;border-top:1px solid #e5dece}.evidence-ledger .entry:first-of-type{border-top:0}
      .evidence-ledger .meta{font-size:.78rem;color:#64716c}.evidence-ledger [data-evidence-status]{font-size:.86rem;color:#52645b}.evidence-ledger button{margin-top:.6rem}
    `;
    document.head.append(style);
  }

  function capabilityNote(message, warning = false) {
    const previous = byId("providerCapability");
    if (previous) previous.remove();
    const note = document.createElement("p");
    note.id = "providerCapability";
    note.className = `capability-note${warning ? " warning" : ""}`;
    note.textContent = message;
    const settings = document.querySelector(".settings");
    if (settings) settings.append(note);
  }

  function showEvidenceModePreview() {
    const answer = byId("answer");
    const memoryToggle = byId("memoryOn");
    if (!answer || !memoryToggle) return;
    let banner = byId("evidenceMode");
    if (!banner) {
      banner = document.createElement("div");
      banner.id = "evidenceMode";
      banner.className = "memory-mode";
      banner.setAttribute("role", "status");
      answer.before(banner);
    }
    if (memoryToggle.checked) {
      banner.className = "memory-mode on";
      banner.textContent = "MEMORY ON · HINDSIGHT WILL BE CHECKED";
    } else {
      banner.className = "memory-mode off";
      banner.textContent = "MEMORY OFF · LOCAL SQLITE FACTS ONLY";
    }
  }

  async function loadCapabilities() {
    try {
      const response = await fetch("/demo-capabilities");
      if (!response.ok) throw new Error("Capability check failed");
      const capabilities = await response.json();
      const memoryToggle = byId("memoryOn");
      if (!capabilities.memory_configured && memoryToggle) {
        memoryToggle.checked = false;
        memoryToggle.disabled = true;
        capabilityNote("Hindsight is not configured here. Memory is off; SQLite workflows remain fully available.", true);
      } else {
        capabilityNote(
          capabilities.groq_configured
            ? "Optional providers are configured for this isolated demo."
            : "Groq extraction is unavailable; incomplete intake is saved as a draft for structured completion.",
          !capabilities.groq_configured,
        );
      }
      showEvidenceModePreview();
      const showcase = document.createElement("a");
      showcase.href = "/showcase";
      showcase.className = "public-link";
      showcase.textContent = "View public Shift Rescue story";
      const note = byId("providerCapability");
      if (note && !byId("showcaseLink")) {
        showcase.id = "showcaseLink";
        note.after(showcase);
      }
    } catch (_) {
      capabilityNote("Provider capability is unknown. Memory remains available only when configured server-side.", true);
    }
  }

  function appendEvidencePanel(complaintId) {
    const detail = byId("detail");
    if (!detail || byId("evidenceLedger")) return;
    const panel = document.createElement("section");
    panel.id = "evidenceLedger";
    panel.className = "evidence-ledger";
    panel.setAttribute("aria-live", "polite");
    const heading = document.createElement("h3");
    heading.textContent = "Evidence ledger";
    const description = document.createElement("p");
    description.className = "meta";
    description.textContent = "Only current, locally provenanced memory events can appear in operational advice.";
    const status = document.createElement("p");
    status.dataset.evidenceStatus = "";
    status.textContent = "Load evidence to check its authoritative SQLite source.";
    const load = document.createElement("button");
    load.type = "button";
    load.textContent = "Check current evidence";
    load.addEventListener("click", async () => {
      load.disabled = true;
      status.textContent = "Checking the local provenance ledger...";
      try {
        const response = await fetch(`/complaint/${complaintId}/evidence`, {
          headers: (() => {
            const token = byId("token")?.value.trim();
            return token ? { Authorization: `Bearer ${token}` } : {};
          })(),
        });
        const raw = await response.text();
        let data;
        try { data = raw ? JSON.parse(raw) : {}; } catch (_) { data = { detail: "Unexpected server response." }; }
        if (!response.ok) throw new Error(data.detail || "Could not load evidence.");
        panel.querySelectorAll(".entry").forEach((entry) => entry.remove());
        if (data.operational.length) {
          status.textContent = `${data.operational.length} current evidence item${data.operational.length === 1 ? "" : "s"} verified against SQLite.`;
          data.operational.forEach((item) => {
            const entry = document.createElement("div"); entry.className = "entry";
            const kind = document.createElement("strong"); kind.textContent = item.kind === "outcome" ? "Verified outcome evidence" : "Current complaint evidence";
            const summary = document.createElement("p"); summary.textContent = item.summary;
            const saved = document.createElement("p"); saved.className = "meta"; saved.textContent = `Ledger event saved ${item.saved_at}`;
            entry.append(kind, summary, saved); panel.append(entry);
          });
        } else {
          status.textContent = data.suppressed_count
            ? "No current memory evidence. Obsolete or unprovenanced items were safely suppressed."
            : "No current memory evidence is available for this complaint.";
        }
        if (!data.memory_configured) {
          const provider = document.createElement("p"); provider.className = "meta entry";
          provider.textContent = "Hindsight is not configured in this environment. This ledger remains a local verification view.";
          panel.append(provider);
        }
      } catch (error) {
        status.textContent = error.message || "Could not load evidence.";
      } finally {
        load.disabled = false;
      }
    });
    panel.append(heading, description, status, load);
    detail.append(panel);
  }

  function enhanceComplaintDetail() {
    const original = window.showComplaint;
    if (typeof original !== "function") return;
    window.showComplaint = async function enhancedShowComplaint(complaintId) {
      await original(complaintId);
      appendEvidencePanel(complaintId);
    };
  }

  addStyles();
  enhanceComplaintDetail();
  const knowledge = document.querySelector('[data-view="knowledge"]');
  if (knowledge) {
    knowledge.textContent = "Evidence Lab";
    knowledge.addEventListener("click", () => {
      const title = byId("title");
      const subtitle = byId("subtitle");
      if (title) title.textContent = "Evidence Lab";
      if (subtitle) subtitle.textContent = "Ask with current evidence, not unverified memory.";
      showEvidenceModePreview();
    });
  }
  byId("memoryOn")?.addEventListener("change", showEvidenceModePreview);
  loadCapabilities();
})();
