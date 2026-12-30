// Touchwood World RMS — Luxury Hospitality Enterprise Shell
const ICONS = {
  dashboard: `<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/></svg>`,
  users: `<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>`,
  briefcase: `<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/></svg>`,
  calendar: `<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>`,
  sitemap: `<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="2" width="6" height="5" rx="1"/><rect x="2" y="17" width="6" height="5" rx="1"/><rect x="16" y="17" width="6" height="5" rx="1"/><path d="M12 7v5m0 0H5v5m7-5h7v5"/></svg>`,
  sparkles: `<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/></svg>`,
  chart: `<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg>`,
  bell: `<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>`,
  logout: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>`,
  user: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>`,
  chevron: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>`,
  search: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>`,
  menu: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="20" height="20"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>`,
  link: `<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>`,
};

function showToast(message, type = 'info') {
  let c = document.getElementById('toast-container');
  if (!c) { c = document.createElement('div'); c.id = 'toast-container'; c.className = 'toast-container'; document.body.appendChild(c); }
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = message;
  c.appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; setTimeout(() => el.remove(), 220); }, 3800);
}

function openModal(id) { const el = document.getElementById(id); if (el) el.classList.add('open'); }
function closeModal(id) { const el = document.getElementById(id); if (el) el.classList.remove('open'); }
function logout() { API.clearSession(); window.location.href = '/login.html'; }

function getGreeting() {
  const hr = new Date().getHours();
  if (hr < 12) return 'Good Morning';
  if (hr < 17) return 'Good Afternoon';
  return 'Good Evening';
}

function renderHeroBanner(user, iconEmoji, title, subtitle) {
  return `
    <div class="hero-banner">
      <div class="hero-icon-tile">${iconEmoji}</div>
      <div>
        <div class="hero-greeting">${getGreeting()}, ${API.esc(user.full_name)} 👋</div>
        <h1 class="hero-title">${API.esc(title)}</h1>
        <div class="hero-sub">${API.esc(subtitle)}</div>
        <div class="hero-tags">Hiring · Resorts · Hospitality · Service Excellence</div>
      </div>
    </div>
  `;
}

function initShell(activeNav, title, subtitle = '') {
  const user = API.requireAuth();
  if (!user) return null;

  const dashPath = API.getDashboardPath(user);
  const roleLabel = user.role_name || ['CEO', 'HR Head', 'Senior HR Manager', 'HR Executive'][user.hr_level] || 'HR User';
  const isDashboard = activeNav === 'dashboard';

  const navItems = [
    { id: 'dashboard', label: 'Dashboard', href: dashPath, icon: ICONS.dashboard },
    { section: 'Recruitment' },
    { id: 'candidates', label: 'Candidates', href: '/candidates/index.html', icon: ICONS.users },
    { id: 'jobs', label: 'Job Requisitions', href: '/candidates/jobs.html', icon: ICONS.briefcase },
    { id: 'interviews', label: 'Interviews', href: '/interviews/index.html', icon: ICONS.calendar },
    { id: 'apply', label: 'Public Apply Form', href: '/apply.html', icon: ICONS.link, target: '_blank' },
    { section: 'Operations' },
    { id: 'hierarchy', label: 'HR Team & Hierarchy', href: '/hierarchy/index.html', icon: ICONS.sitemap },
    { section: 'AI & Analytics' },
    { id: 'ai', label: 'AI Recruitment Studio', href: '/ai/index.html', icon: ICONS.sparkles, pill: 'AI' },
    { id: 'reports', label: 'Reports & Analytics', href: '/reports/index.html', icon: ICONS.chart },
    { id: 'notifications', label: 'Notifications', href: '/notifications/index.html', icon: ICONS.bell, badgeId: 'nav-notif-badge' },
  ];

  const navHtml = navItems.map(item => {
    if (item.section) return `<div class="nav-section-label">${item.section}</div>`;
    const active = item.id === activeNav ? 'active' : '';
    const target = item.target ? `target="${item.target}"` : '';
    const extra = item.badgeId
      ? `<span class="nav-badge" id="${item.badgeId}" style="display:none">0</span>`
      : item.pill ? `<span class="nav-pill-ai">${item.pill}</span>` : '';
    return `<a href="${item.href}" ${target} class="nav-item ${active}">${item.icon}<span>${item.label}</span>${extra}</a>`;
  }).join('');

  const shell = document.getElementById('app-shell');
  const existingMain = shell ? shell.innerHTML : '';

  const subpageHeader = isDashboard ? '' : `
    <div class="subpage-head">
      <div>
        <h1 class="subpage-title">${API.esc(title)}</h1>
        ${subtitle ? `<div class="subpage-sub">${API.esc(subtitle)}</div>` : ''}
      </div>
      <div class="flex gap-2">
        <a href="/apply.html" target="_blank" class="btn btn-soft btn-sm">Public Apply Link</a>
      </div>
    </div>
  `;

  shell.className = 'app-shell';
  shell.innerHTML = `
    <aside class="sidebar" id="sidebar">
      <div class="sidebar-brand">
        <div class="brand-mark">TW</div>
        <div>
          <div class="brand-title">Touchwood World<sup style="font-size:9px">®</sup></div>
          <div class="brand-sub">Resorts · Hospitality · People<br/>Recruitment Management</div>
        </div>
      </div>
      <nav class="sidebar-nav">${navHtml}</nav>
      <div class="sidebar-footer">
        <div class="sidebar-user" onclick="openMyProfile()" title="View My Profile">
          <div class="avatar sm">${API.esc(user.avatar_initials || user.full_name.slice(0,2).toUpperCase())}</div>
          <div style="min-width:0;flex:1">
            <div class="sidebar-user-name">${API.esc(user.full_name)}</div>
            <div class="sidebar-user-role">${API.esc(roleLabel)} (L${user.hr_level})</div>
          </div>
        </div>
        <button class="sidebar-logout-btn" onclick="logout()">${ICONS.logout}<span>Logout</span></button>
      </div>
    </aside>
    <div class="main-area">
      <header class="topbar">
        <div class="topbar-left">
          <button class="mobile-toggle" onclick="document.getElementById('sidebar').classList.toggle('open')">${ICONS.menu}</button>
          <form class="global-search" onsubmit="handleGlobalSearch(event)">
            ${ICONS.search}
            <input type="text" id="global-search-input" placeholder="Search candidates, jobs, departments, or resorts..." />
            <span class="kbd">Ctrl + K</span>
          </form>
        </div>
        <div class="topbar-right">
          ${user.hr_level <= 2 ? `<a href="/candidates/jobs.html" class="btn btn-primary btn-sm">+ Create Job</a>` : `<a href="/candidates/index.html" class="btn btn-primary btn-sm">+ Candidates</a>`}
          <a href="/notifications/index.html" class="icon-btn" title="Notification Centre">
            ${ICONS.bell}
            <span class="dot-badge" id="top-notif-badge" style="display:none">0</span>
          </a>
          <div class="profile-menu" id="profile-menu">
            <button type="button" class="profile-trigger" onclick="toggleProfileMenu(event)">
              <div class="avatar sm">${API.esc(user.avatar_initials || user.full_name.slice(0,2).toUpperCase())}</div>
              <div class="profile-trigger-meta">
                <div class="profile-trigger-name">${API.esc(user.full_name)}</div>
                <div class="profile-trigger-role">${API.esc(roleLabel)} (Level ${user.hr_level})</div>
              </div>
              ${ICONS.chevron}
            </button>
            <div class="profile-dropdown" id="profile-dropdown">
              <div class="profile-dd-head">
                <div style="font-weight:700;font-size:13.5px;color:var(--navy-900)">${API.esc(user.full_name)}</div>
                <div class="muted" style="font-size:11.5px;word-break:break-all">${API.esc(user.email)}</div>
                <div class="mt-2"><span class="badge badge-purple">${API.esc(roleLabel)} · L${user.hr_level}</span></div>
              </div>
              <button type="button" class="profile-dd-item" onclick="openMyProfile()">${ICONS.user}<span>My Profile</span></button>
              <button type="button" class="profile-dd-item danger" onclick="logout()">${ICONS.logout}<span>Sign Out / Logout</span></button>
            </div>
          </div>
        </div>
      </header>
      <main class="page-content" id="page-main">${subpageHeader}${existingMain}</main>
    </div>
    <div class="modal-backdrop" id="my-profile-modal">
      <div class="modal">
        <div class="modal-header"><h3 class="modal-title">My Profile</h3><button class="close-btn" onclick="closeModal('my-profile-modal')">×</button></div>
        <div class="modal-body" id="my-profile-body"><p class="muted">Loading profile...</p></div>
        <div class="modal-footer">
          <button type="button" class="btn btn-danger" onclick="logout()">Logout</button>
          <button type="button" class="btn btn-secondary" onclick="closeModal('my-profile-modal')">Close</button>
        </div>
      </div>
    </div>
  `;

  refreshUnreadBadge();
  document.addEventListener('click', (e) => {
    if (e.target.classList && e.target.classList.contains('modal-backdrop')) e.target.classList.remove('open');
    const menu = document.getElementById('profile-menu');
    const dd = document.getElementById('profile-dropdown');
    if (dd && menu && !menu.contains(e.target)) dd.classList.remove('open');
  });
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      const inp = document.getElementById('global-search-input');
      if (inp) inp.focus();
    }
  });
  return user;
}

function handleGlobalSearch(e) {
  e.preventDefault();
  const q = (document.getElementById('global-search-input')?.value || '').trim();
  window.location.href = `/candidates/index.html${q ? '?search=' + encodeURIComponent(q) : ''}`;
}

function toggleProfileMenu(e) {
  e.stopPropagation();
  const dd = document.getElementById('profile-dropdown');
  if (dd) dd.classList.toggle('open');
}

async function openMyProfile() {
  const dd = document.getElementById('profile-dropdown');
  if (dd) dd.classList.remove('open');
  openModal('my-profile-modal');
  const body = document.getElementById('my-profile-body');
  try {
    const me = await API.get('/api/auth/me');
    const roleLabel = me.role_name || ['CEO', 'HR Head', 'Senior HR Manager', 'HR Executive'][me.hr_level] || 'HR User';
    body.innerHTML = `
      <div class="flex items-center gap-3 mb-4">
        <div class="avatar lg">${API.esc(me.avatar_initials || me.full_name.slice(0,2).toUpperCase())}</div>
        <div>
          <h3 style="margin:0;color:var(--navy-900);font-size:19px">${API.esc(me.full_name)}</h3>
          <div class="muted" style="font-size:13px">${API.esc(me.designation)} · ${API.esc(roleLabel)}</div>
          <div class="mt-2">${API.statusBadge(me.account_status)} <span class="badge badge-slate">Level ${me.hr_level}</span></div>
        </div>
      </div>
      <div style="background:var(--lavender-50);border:1px solid var(--lavender-200);border-radius:12px;padding:14px;display:grid;gap:9px;font-size:13px">
        <div><strong>Employee ID:</strong> ${API.esc(me.employee_id)}</div>
        <div><strong>Email:</strong> ${API.esc(me.email)}</div>
        <div><strong>Phone:</strong> ${API.esc(me.phone)}</div>
        <div><strong>Department:</strong> ${API.esc(me.department || 'Human Resources')}</div>
        <div><strong>Reporting Manager:</strong> ${API.esc(me.reporting_manager_name || 'Top-Level Executive')}</div>
        <div><strong>Last Login:</strong> ${API.fmtDateTime(me.last_login_at)}</div>
      </div>
    `;
  } catch (err) {
    body.innerHTML = `<div class="alert alert-danger">${API.esc(err.message)}</div>`;
  }
}

async function refreshUnreadBadge() {
  try {
    const res = await API.get('/api/notifications/unread-count');
    const cnt = res.unread_count || 0;
    ['nav-notif-badge', 'top-notif-badge'].forEach(id => {
      const el = document.getElementById(id);
      if (!el) return;
      el.textContent = cnt > 99 ? '99+' : cnt;
      el.style.display = cnt > 0 ? (id.startsWith('top') ? 'grid' : 'inline-block') : 'none';
    });
  } catch {}
}
