// Touchwood World RMS — Charts, Combo Trend, Funnel & Team Performance
const TW_COLORS = {
  purple: '#8B5CF6',
  purpleDark: '#6D28D9',
  purpleLight: 'rgba(139, 92, 246, 0.16)',
  navy: '#161233',
  indigo: '#4F46E5',
  emerald: '#10B981',
  amber: '#F59E0B',
  rose: '#F43F5E',
  blue: '#3B82F6',
  slate: '#94A3B8',
  palette: ['#7C3AED', '#3B82F6', '#10B981', '#F59E0B', '#F43F5E', '#4F46E5', '#8B5CF6', '#161233'],
};

const _chartInstances = {};

function renderChart(canvasId, config) {
  if (typeof Chart === 'undefined') return null;
  const el = document.getElementById(canvasId);
  if (!el) return null;
  if (_chartInstances[canvasId]) _chartInstances[canvasId].destroy();
  Chart.defaults.font.family = "'Plus Jakarta Sans', system-ui, sans-serif";
  Chart.defaults.color = '#64748B';
  _chartInstances[canvasId] = new Chart(el.getContext('2d'), config);
  return _chartInstances[canvasId];
}

function makeBarChart(canvasId, labels, datasets, horizontal = false) {
  return renderChart(canvasId, {
    type: 'bar',
    data: { labels, datasets },
    options: {
      indexAxis: horizontal ? 'y' : 'x',
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { position: 'top', labels: { usePointStyle: true, boxWidth: 8 } } },
      scales: {
        x: { grid: { display: horizontal }, border: { display: false } },
        y: { beginAtZero: true, grid: { color: '#F1F5F9', display: !horizontal }, border: { display: false } },
      },
    },
  });
}

function makeHiringTrendCombo(canvasId, trends) {
  const labels = (trends && trends.length) ? trends.map(m => m.month) : ['Current'];
  const apps = (trends && trends.length) ? trends.map(m => m.applications || 0) : [0];
  const ivs = (trends && trends.length) ? trends.map(m => m.interviews || 0) : [0];
  const hires = (trends && trends.length) ? trends.map(m => m.selected || 0) : [0];
  return renderChart(canvasId, {
    type: 'bar',
    data: {
      labels,
      datasets: [
        { type: 'bar', label: 'Applications', data: apps, backgroundColor: '#9353F6', borderRadius: 6, barPercentage: 0.72 },
        { type: 'bar', label: 'Interviews', data: ivs, backgroundColor: '#3B82F6', borderRadius: 6, barPercentage: 0.72 },
        { type: 'line', label: 'Hires', data: hires, borderColor: '#10B981', backgroundColor: '#FFFFFF', pointBackgroundColor: '#FFFFFF', pointBorderColor: '#10B981', pointBorderWidth: 2.5, pointRadius: 4.5, tension: 0.35, borderWidth: 2.5 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: { legend: { position: 'top', align: 'end', labels: { usePointStyle: true, boxWidth: 8 } } },
      scales: {
        x: { grid: { display: false }, border: { display: false } },
        y: { beginAtZero: true, grid: { color: '#F1F5F9' }, border: { display: false }, ticks: { precision: 0 } },
      },
    },
  });
}

function makeDoughnutChart(canvasId, labels, data, centerTotalId = null, centerLabel = 'Total') {
  const fLabels = [], fData = [];
  labels.forEach((l, idx) => {
    if ((data[idx] || 0) > 0) { fLabels.push(l); fData.push(data[idx]); }
  });
  const total = fData.reduce((a, b) => a + b, 0);
  if (centerTotalId) {
    const cel = document.getElementById(centerTotalId);
    if (cel) cel.innerHTML = `<strong>${total}</strong><span>${API.esc(centerLabel)}</span>`;
  }
  return renderChart(canvasId, {
    type: 'doughnut',
    data: {
      labels: fLabels.length ? fLabels : ['No data yet'],
      datasets: [{
        data: fData.length ? fData : [1],
        backgroundColor: fData.length ? TW_COLORS.palette : ['#E2E8F0'],
        borderWidth: 2, borderColor: '#FFFFFF',
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false, cutout: '66%',
      plugins: { legend: { position: 'right', labels: { usePointStyle: true, boxWidth: 9, font: { size: 11.5 } } } },
    },
  });
}

function makeLineChart(canvasId, labels, datasets) {
  return renderChart(canvasId, {
    type: 'line',
    data: { labels, datasets },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: { legend: { position: 'top', labels: { usePointStyle: true, boxWidth: 8 } } },
      scales: {
        x: { grid: { display: false }, border: { display: false } },
        y: { beginAtZero: true, grid: { color: '#F1F5F9' }, border: { display: false } },
      },
    },
  });
}

function renderVisualFunnel(funnel, containerId) {
  const el = document.getElementById(containerId);
  if (!el) return;
  const rows = (funnel || []).slice(0, 4);
  const top = Math.max(rows[0]?.count || 0, 1);
  const colors = [
    'linear-gradient(135deg,#6D28D9,#5B21B6)',
    'linear-gradient(135deg,#7C3AED,#6D28D9)',
    'linear-gradient(135deg,#936BF8,#7C3AED)',
    'linear-gradient(135deg,#B79BFF,#936BF8)',
  ];
  const widths = [100, 86, 72, 58];
  el.innerHTML = `<div class="funnel-stack">${rows.map((r, i) => {
    const pct = rows[0]?.count ? ((r.count / top) * 100).toFixed(1) : '0.0';
    return `<div class="funnel-stage" style="width:${widths[i] || 55}%;background:${colors[i] || colors[3]};clip-path:polygon(0 0,100% 0,93% 100%,7% 100%)">
      <span>${API.esc(r.stage)}</span>
      <strong>${r.count} <small style="font-weight:500;opacity:0.9">(${pct}%)</small></strong>
    </div>`;
  }).join('')}</div>`;
}

function renderLocationTable(locations, tbodyId) {
  const el = document.getElementById(tbodyId);
  if (!el) return;
  el.innerHTML = (locations && locations.length) ? locations.slice(0, 6).map(l => `<tr>
    <td><strong>📍 ${API.esc(l.location)}</strong></td>
    <td>${l.openings}</td>
    <td>${l.applicants}</td>
    <td>${l.in_process}</td>
    <td><span class="badge badge-emerald">${l.selected}</span></td>
  </tr>`).join('') : '<tr><td colspan="5" class="empty-state">No open job locations yet.</td></tr>';
}

function renderActivityFeed(activities, containerId) {
  const el = document.getElementById(containerId);
  if (!el) return;
  el.innerHTML = (activities && activities.length) ? activities.slice(0, 6).map(a => {
    const act = (a.action || '').toLowerCase();
    const cls = act.includes('select') || act.includes('pass') || act.includes('approve') ? 'green' : act.includes('interview') ? 'blue' : '';
    const icon = cls === 'green' ? '✓' : cls === 'blue' ? '📅' : '👤';
    return `<div class="feed-item">
      <div class="feed-icon ${cls}">${icon}</div>
      <div style="flex:1;min-width:0">
        <div class="feed-text">${API.esc(a.summary)}</div>
        <div class="feed-time">${API.esc(a.actor_name || 'System')} · ${API.fmtDateTime(a.created_at)}</div>
      </div>
    </div>`;
  }).join('') : '<div class="empty-state">No recent hiring activity yet.</div>';
}

function renderTeamPerformanceSections(sections, containerId) {
  const el = document.getElementById(containerId);
  if (!el) return;
  if (!sections || !sections.length) {
    el.innerHTML = '<div class="card empty-state">No team member performance records found in your scope yet.</div>';
    return;
  }
  el.innerHTML = sections.map(sec => {
    const s = sec.summary || {};
    const rows = (sec.members || []).map(m => {
      const latest = (m.recent_actions && m.recent_actions[0]) ? m.recent_actions[0].summary : 'No recent actions logged yet';
      const latestTime = (m.recent_actions && m.recent_actions[0]) ? API.fmtDateTime(m.recent_actions[0].created_at) : '';
      return `<tr>
        <td><div class="flex items-center gap-2"><div class="avatar sm">${API.esc(m.avatar_initials)}</div><div><strong>${API.esc(m.full_name)}</strong><div class="muted" style="font-size:11px">${API.esc(m.designation)} · ${API.esc(m.employee_id)}</div></div></div></td>
        <td><strong>${m.assigned_candidates}</strong><div class="muted" style="font-size:10.5px">${m.active_pipeline} active</div></td>
        <td>${m.screened}</td>
        <td><span class="badge badge-emerald">${m.interviews_taken} Taken</span>${m.interviews_pending > 0 ? `<div class="mt-1"><span class="badge badge-amber">${m.interviews_pending} Pending</span></div>` : ''}</td>
        <td>${m.pending_feedback > 0 ? `<span class="badge badge-rose">${m.pending_feedback}</span>` : '<span class="muted">0</span>'}</td>
        <td><span class="badge badge-emerald">${m.selected}</span></td>
        <td><span class="badge badge-rose">${m.rejected}</span></td>
        <td><span class="badge badge-amber">${m.on_hold}</span></td>
        <td><strong>${m.conversion_pct}%</strong></td>
        <td style="max-width:220px"><div style="font-size:11.5px;color:var(--slate-700)">${API.esc(latest)}</div>${latestTime ? `<div class="muted" style="font-size:10px">${latestTime}</div>` : ''}</td>
      </tr>`;
    }).join('');
    return `
      <div class="card mb-4">
        <div class="card-header" style="flex-wrap:wrap;gap:10px">
          <div>
            <div class="flex items-center gap-2"><h3 class="card-title">${API.esc(sec.section_title)}</h3><span class="badge badge-purple">${API.esc(sec.section_badge)}</span></div>
            <div class="card-sub">
              Candidates: <strong>${s.assigned_candidates || 0}</strong> · Screened: <strong>${s.screened || 0}</strong> ·
              Interviews Taken: <strong>${s.interviews_taken || 0}</strong> / ${s.interviews_assigned || 0} ·
              Pending FB: <strong>${s.pending_feedback || 0}</strong> · Selected: <strong>${s.selected || 0}</strong> · Rejected: <strong>${s.rejected || 0}</strong>
            </div>
          </div>
        </div>
        <div class="table-wrap"><table class="data-table"><thead><tr><th>HR Member</th><th>Assigned</th><th>Screened</th><th>Interviews</th><th>Pending FB</th><th>Selected</th><th>Rejected</th><th>Hold</th><th>Conv %</th><th>Latest Work Activity</th></tr></thead><tbody>${rows || '<tr><td colspan="10" class="empty-state">No members in this section yet.</td></tr>'}</tbody></table></div>
      </div>`;
  }).join('');
}
