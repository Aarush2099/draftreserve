const state = {
  scenarios: [],
  activeScenario: null,
  selectedBans: new Set(),
  lastComparison: null,
  lastCoachCard: null,
};

const els = {
  scenarioSelect: document.getElementById("scenarioSelect"),
  provenanceBadge: document.getElementById("provenanceBadge"),
  matchupTitle: document.getElementById("matchupTitle"),
  lockedCountPill: document.getElementById("lockedCountPill"),
  timelineGames: document.getElementById("timelineGames"),
  banCountPill: document.getElementById("banCountPill"),
  banChips: document.getElementById("banChips"),
  branchesGrid: document.getElementById("branchesGrid"),
  resetBansBtn: document.getElementById("resetBansBtn"),
  clearBansBtn: document.getElementById("clearBansBtn"),
  openCoachCardBtn: document.getElementById("openCoachCardBtn"),
  coachDrawer: document.getElementById("coachDrawer"),
  drawerBackdrop: document.getElementById("drawerBackdrop"),
  closeDrawerBtn: document.getElementById("closeDrawerBtn"),
  coachCardPreview: document.getElementById("coachCardPreview"),
  downloadMdBtn: document.getElementById("downloadMdBtn"),
  downloadJsonBtn: document.getElementById("downloadJsonBtn"),
};

function severityForDepth(depth) {
  if (depth === 0) return "EXHAUSTED";
  if (depth <= 2) return "CRITICAL";
  if (depth === 3) return "WARNING";
  return "OK";
}

function escapeHtml(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

async function fetchScenarios() {
  const res = await fetch("/api/scenarios");
  const data = await res.json();
  state.scenarios = data.scenarios || [];
  els.scenarioSelect.innerHTML = state.scenarios
    .map(
      (s) =>
        `<option value="${escapeHtml(s.series_id)}">${escapeHtml(s.event)} (${escapeHtml(s.our_team)} vs ${escapeHtml(s.opp_team)})</option>`
    )
    .join("");
  if (state.scenarios.length > 0) {
    selectScenario(state.scenarios[0].series_id);
  }
}

function selectScenario(seriesId) {
  const found = state.scenarios.find((s) => s.series_id === seriesId);
  if (!found) return;
  state.activeScenario = found;
  state.selectedBans = new Set(found.default_opp_bans || []);
  renderHeaderAndTimeline();
  renderBanToggles();
  refreshComparison();
}

function renderHeaderAndTimeline() {
  const s = state.activeScenario;
  els.provenanceBadge.textContent = `synthetic_fixture · n=${s.sample_size} · No Causal Win %`;
  els.matchupTitle.textContent = `${s.our_team} vs ${s.opp_team} — Games 1–${s.completed_games.length} Globally Locked`;
  els.lockedCountPill.textContent = `${s.consumed_count} locked`;

  els.timelineGames.innerHTML = s.completed_games
    .map(
      (g) => `
      <div class="game-row">
        <div class="game-row-head">
          <span>GAME ${g.game_number}</span>
          <span>Winner: ${escapeHtml(g.winner || "—")}</span>
        </div>
        <div class="chip-grid">
          ${g.picks.map((c) => `<span class="champ-chip locked">${escapeHtml(c)}</span>`).join("")}
        </div>
      </div>`
    )
    .join("");
}

function renderBanToggles() {
  const s = state.activeScenario;
  const targets = s.available_ban_targets || [];
  els.banCountPill.textContent = `${state.selectedBans.size} selected`;
  els.banChips.innerHTML = targets
    .map((champ) => {
      const active = state.selectedBans.has(champ) ? "active" : "";
      return `<button type="button" class="ban-toggle ${active}" data-champ="${escapeHtml(champ)}">${escapeHtml(champ)}</button>`;
    })
    .join("");

  els.banChips.querySelectorAll(".ban-toggle").forEach((btn) => {
    btn.addEventListener("click", () => {
      const champ = btn.getAttribute("data-champ");
      if (state.selectedBans.has(champ)) {
        state.selectedBans.delete(champ);
      } else {
        state.selectedBans.add(champ);
      }
      renderBanToggles();
      refreshComparison();
    });
  });
}

async function refreshComparison() {
  const s = state.activeScenario;
  if (!s) return;
  const res = await fetch("/api/compare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      scenario_id: s.series_id,
      opp_bans: Array.from(state.selectedBans).sort(),
    }),
  });
  state.lastComparison = await res.json();
  renderBranches(state.lastComparison);
}

function renderBranches(comp) {
  const branches = comp.branches || [];
  els.branchesGrid.innerHTML = branches
    .map((b) => {
      const isRec = b.branch_id === comp.recommended_branch_id;
      const deltaClass = b.reserve_delta > 0 ? "delta-pos" : b.reserve_delta < 0 ? "delta-neg" : "delta-zero";
      const deltaTxt = b.reserve_delta > 0 ? `+${b.reserve_delta}` : `${b.reserve_delta}`;
      const flexSet = new Set(Object.keys(b.flex_overlap_champions || {}));

      const rolesHtml = Object.entries(b.our_remaining_by_role || {})
        .map(([role, champs]) => {
          const depth = (b.our_reserve_depth_by_role || {})[role] ?? champs.length;
          const sev = severityForDepth(depth);
          const pct = Math.min(100, Math.round((depth / 6) * 100));
          const chips = champs.length
            ? champs
                .map(
                  (c) =>
                    `<span class="champ-mini ${flexSet.has(c) ? "flex" : ""}" title="${
                      flexSet.has(c)
                        ? `Flex: ${escapeHtml((b.flex_overlap_champions[c] || []).join("/"))}`
                        : "Comfort pick"
                    }">${escapeHtml(c)}</span>`
                )
                .join("")
            : `<span class="champ-mini" style="color:#fca5a5;border-color:#ef4444">EXHAUSTED</span>`;
          return `
            <div class="role-item">
              <div class="role-top">
                <span class="role-name">${escapeHtml(role)}</span>
                <span class="depth-tag sev-${sev}">${depth} · ${sev}</span>
              </div>
              <div class="meter-track"><div class="meter-fill fill-${sev}" style="width:${pct}%"></div></div>
              <div class="champ-list">${chips}</div>
            </div>`;
        })
        .join("");

      const alertItems = [];
      (b.legality_errors || []).forEach((err) =>
        alertItems.push(`<div class="alert-item alert-CRITICAL"><strong>[ILLEGAL]</strong> ${escapeHtml(err)}</div>`)
      );
      (b.redundant_bans_ignored || []).forEach((champ) =>
        alertItems.push(
          `<div class="alert-item alert-INFO"><strong>[INFO]</strong> Ignored redundant Game 5 ban <code>${escapeHtml(champ)}</code> (already consumed under Hard Fearless)</div>`
        )
      );
      (b.bottleneck_alerts || []).forEach((a) =>
        alertItems.push(
          `<div class="alert-item alert-${escapeHtml(a.severity)}"><strong>[${escapeHtml(a.severity)}]</strong> ${escapeHtml(a.message)}</div>`
        )
      );
      if (alertItems.length === 0) {
        alertItems.push(
          `<div class="alert-item alert-OK">All 5 roles retain &ge; 4 comfort picks entering Game 5.</div>`
        );
      }

      const flexSummary = flexSet.size
        ? `<div class="picks-block"><strong>Live Flex Contention:</strong> ${Object.entries(b.flex_overlap_champions)
            .map(([c, rs]) => `<code>${escapeHtml(c)}</code> (${escapeHtml(rs.join("/"))})`)
            .join(", ")}</div>`
        : "";

      return `
        <article class="branch-card ${isRec ? "recommended" : ""}">
          <div class="branch-head">
            <div>
              <h3 class="branch-title">${escapeHtml(b.branch_id)}${isRec ? " ★" : ""}</h3>
              <div class="branch-label">${escapeHtml(b.label)}</div>
            </div>
            <span class="rank-badge ${b.rank === 1 ? "rank-1" : ""}">RANK #${b.rank}</span>
          </div>

          <div class="status-row">
            <span class="status-pill ${b.branch_legal ? "pill-ok" : "pill-crit"}">${b.branch_legal ? "LEGAL" : "ILLEGAL"}</span>
            <span class="status-pill ${b.game5_feasible ? "pill-ok" : "pill-crit"}">G5 ${b.game5_feasible ? "FEASIBLE" : "EXHAUSTED"}</span>
            <span class="status-pill" style="background:#1e293b;color:#cbd5e1">${b.total_consumed_entering_game5} locked in G5</span>
          </div>

          <div class="score-grid">
            <div class="metric-box">
              <div class="metric-value">${b.our_reserve_score}${b.our_reserve_score_exact ? "" : "+"}</div>
              <div class="metric-label">Our Reserve</div>
            </div>
            <div class="metric-box">
              <div class="metric-value">${b.opp_reserve_score}${b.opp_reserve_score_exact ? "" : "+"}</div>
              <div class="metric-label">Opp Reserve</div>
            </div>
            <div class="metric-box">
              <div class="metric-value ${deltaClass}">${deltaTxt}</div>
              <div class="metric-label">Reserve Delta</div>
            </div>
          </div>

          <div class="picks-block">
            <div><strong>Our Picks:</strong> ${escapeHtml((b.our_picks || []).join(", "))}</div>
            <div><strong>Opp Picks:</strong> ${escapeHtml((b.opp_picks || []).join(", "))}</div>
          </div>
          ${flexSummary}

          <div class="roles-list">${rolesHtml}</div>
          <div class="alerts-list">${alertItems.join("")}</div>
        </article>`;
    })
    .join("");
}

async function openCoachCard() {
  const s = state.activeScenario;
  if (!s) return;
  els.coachDrawer.classList.remove("hidden");
  els.coachDrawer.setAttribute("aria-hidden", "false");
  els.coachCardPreview.textContent = "Generating Coach Card…";
  const res = await fetch("/api/coach-card", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      scenario_id: s.series_id,
      opp_bans: Array.from(state.selectedBans).sort(),
    }),
  });
  state.lastCoachCard = await res.json();
  els.coachCardPreview.textContent = state.lastCoachCard.markdown || "";
}

function closeCoachCard() {
  els.coachDrawer.classList.add("hidden");
  els.coachDrawer.setAttribute("aria-hidden", "true");
}

function triggerDownload(filename, content, mimeType) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

els.scenarioSelect.addEventListener("change", (e) => selectScenario(e.target.value));
els.resetBansBtn.addEventListener("click", () => {
  if (!state.activeScenario) return;
  state.selectedBans = new Set(state.activeScenario.default_opp_bans || []);
  renderBanToggles();
  refreshComparison();
});
els.clearBansBtn.addEventListener("click", () => {
  state.selectedBans = new Set();
  renderBanToggles();
  refreshComparison();
});
els.openCoachCardBtn.addEventListener("click", openCoachCard);
els.closeDrawerBtn.addEventListener("click", closeCoachCard);
els.drawerBackdrop.addEventListener("click", closeCoachCard);
els.downloadMdBtn.addEventListener("click", () => {
  if (!state.lastCoachCard) return;
  triggerDownload(
    `${state.lastCoachCard.series_id}_coach_card.md`,
    state.lastCoachCard.markdown,
    "text/markdown;charset=utf-8"
  );
});
els.downloadJsonBtn.addEventListener("click", () => {
  if (!state.lastCoachCard) return;
  triggerDownload(
    `${state.lastCoachCard.series_id}_coach_card.json`,
    JSON.stringify(state.lastCoachCard.json, null, 2),
    "application/json;charset=utf-8"
  );
});

fetchScenarios();
