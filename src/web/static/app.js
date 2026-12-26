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
  cardWitness: document.getElementById("cardWitness"),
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
        `<option value="${escapeHtml(s.series_id)}">${escapeHtml(s.event.replace(/^Synthetic /,""))}</option>`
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
  els.provenanceBadge.textContent = `${s.series_id} · n=${s.sample_size} · Assignment counts only`;
  els.matchupTitle.textContent = `${s.our_team} vs ${s.opp_team}  / Game ${s.completed_games.length + 1} plans`;
  els.lockedCountPill.textContent = `${s.consumed_count} locked`;

  els.timelineGames.innerHTML = s.completed_games
    .map(
      (g) => `
      <div class="game-row">
        <span title="Winner: ${escapeHtml(g.winner || "—")}">G${Number(g.game_number)}</span>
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
      return `<button type="button" class="ban-toggle ${active}" aria-pressed="${Boolean(active)}" data-champ="${escapeHtml(champ)}">${escapeHtml(champ)}</button>`;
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
      btn.classList.toggle("active", state.selectedBans.has(champ));
      btn.setAttribute("aria-pressed", String(state.selectedBans.has(champ)));
      els.banCountPill.textContent = `${state.selectedBans.size} selected`;
      refreshComparison();
    });
  });
}

let revision = 0;
async function refreshComparison() {
  const current = ++revision;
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
  const result = await res.json();
  if (current !== revision) return;
  state.lastComparison = result;
  renderBranches(state.lastComparison);
}

const shortRole = role => role === "JUNGLE" ? "JNG" : role === "SUPPORT" ? "SUP" : role;

function witness(branch) {
  const entries = Object.entries(branch.sample_composition || {});
  if (!branch.game5_feasible || entries.length !== 5 ||
      new Set(entries.map(([, item]) => item.champion)).size !== 5) {
    return '<div class="critical">No five-role assignment</div>';
  }
  return entries.map(([role, item]) =>
    `<div><small>${escapeHtml(shortRole(role))}</small>${escapeHtml(item.champion)}</div>`).join("");
}

function renderBranches(comp) {
  const e = escapeHtml;
  els.branchesGrid.innerHTML = comp.branches.map(b => {
    const rec = b.branch_id === comp.recommended_branch_id;
    const delta = Number(b.reserve_delta);
    const pools = Object.entries(b.our_remaining_by_role).map(([role, names]) => {
      const depth = names.length;
      const chips = names.map(name => e(name) + (Object.hasOwn(b.flex_overlap_champions, name)
        ? ' <span class="flex">FLEX</span>' : '')).join(' · ');
      return `<div class="pool ${severityForDepth(depth)}">
        <b>${e(shortRole(role))}</b><strong>${depth}</strong>
        <span class="track"><i style="width:${Math.min(100, depth / 6 * 100)}%"></i></span>
        <span>${chips || 'Exhausted'}</span></div>`;
    }).join('');
    const ignored = b.redundant_bans_ignored || [];
    const alerts = [
      ...b.legality_errors.map(msg => '<p class="critical">Illegal · ' + e(msg) + '</p>'),
      ...(ignored.length ? ['<p class="info">Redundant ban ignored · ' + e(ignored.join(', ')) + ' already spent</p>'] : []),
      ...b.bottleneck_alerts.filter(a => a.severity === 'CRITICAL')
        .map(a => '<p class="critical"><b>CRITICAL</b> · ' + e(a.message) + '</p>')
    ];
    const warnings = Object.entries(b.our_remaining_by_role).filter(([,pool]) => pool.length === 3);
    if (!alerts.length) alerts.push(warnings.length
      ? '<p class="warn">WARNING · ' + warnings.map(([r]) => e(shortRole(r))).join(' / ') + ' at three picks</p>'
      : '<p class="clear">Clear · All five roles have four or more picks</p>');
    return `<article class="branch-card panel ${rec ? 'recommended' : ''}">
      <div class="row"><h3>${e(b.branch_id)}</h3><span class="rank">#${e(b.rank)}${rec?' RECOMMENDED':''}</span>
        <span class="stamp ${b.game5_feasible && b.branch_legal?'clear':'critical'}">${!b.branch_legal?'ILLEGAL':b.game5_feasible?'G5 FEASIBLE':'EXHAUSTED'}</span></div>
      <div class="caption">${e(b.label)}</div>
      <div class="scores">
        <div>Our reserve<strong>${e(b.our_reserve_score)}${b.our_reserve_score_exact?'':'+'}</strong></div>
        <div>Opp reserve<strong>${e(b.opp_reserve_score)}${b.opp_reserve_score_exact?'':'+'}</strong></div>
        <div>Delta<strong class="${delta>0?'info':delta<0?'critical':''}">${delta>0?'+':''}${delta}</strong></div>
      </div>
      <details class="picks"><summary><b>G${Number(comp.decision_game)}</b> ${e(b.our_picks.join(' · '))}</summary>
        Opponent · ${e(b.opp_picks.join(' · '))}</details>
      <div class="row cap">G5 role depth <span>${e(b.total_consumed_entering_game5)} locked</span></div>
      ${pools}
      <div class="alerts">${alerts.join('')}</div>
      <div class="proof"><div class="cap">G5 assignment witness</div><div class="witness">${witness(b)}</div></div>
    </article>`;
  }).join('');
}

async function openCoachCard() {
  const s = state.activeScenario;
  if (!s) return;
  const current = revision;
  state.lastCoachCard = null;
  els.cardWitness.textContent = "";
  els.coachDrawer.showModal();
  els.coachCardPreview.textContent = "Generating Coach Card…";
  const res = await fetch("/api/coach-card", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      scenario_id: s.series_id,
      opp_bans: Array.from(state.selectedBans).sort(),
    }),
  });
  const card = await res.json();
  if (revision !== current || !els.coachDrawer.open) return;
  state.lastCoachCard = card;
  const plan = card.json.branches[0];
  els.cardWitness.innerHTML = `<div class="cap">${escapeHtml(plan.branch_id)} / G5 assignment witness</div><div class="witness">${witness(plan)}</div>`;
  els.coachCardPreview.textContent = state.lastCoachCard.markdown || "";
}

function closeCoachCard() {
  els.coachDrawer.close();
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

els.downloadMdBtn.addEventListener("click", () => {
  if (!state.lastCoachCard) return;
  triggerDownload(
    `pinch-coach-card-${state.lastCoachCard.series_id}.md`,
    state.lastCoachCard.markdown,
    "text/markdown;charset=utf-8"
  );
});
els.downloadJsonBtn.addEventListener("click", () => {
  if (!state.lastCoachCard) return;
  triggerDownload(
    `pinch-coach-card-${state.lastCoachCard.series_id}.json`,
    JSON.stringify(state.lastCoachCard.json, null, 2),
    "application/json;charset=utf-8"
  );
});

fetchScenarios();
