// Touchwood World RMS — API Client & Auth Helper
const API = {
  tokenKey: 'tw_rms_token',
  userKey: 'tw_rms_user',

  getToken() {
    return localStorage.getItem(this.tokenKey);
  },

  setSession(token, user) {
    localStorage.setItem(this.tokenKey, token);
    localStorage.setItem(this.userKey, JSON.stringify(user));
  },

  clearSession() {
    localStorage.removeItem(this.tokenKey);
    localStorage.removeItem(this.userKey);
  },

  getUser() {
    try {
      return JSON.parse(localStorage.getItem(this.userKey) || 'null');
    } catch {
      return null;
    }
  },

  getDashboardPath(user) {
    if (user && user.needs_setup && user.hr_level === 0) return '/ceo-setup.html';
    const lvl = user ? user.hr_level : 3;
    if (lvl === 0) return '/dashboards/ceo.html';
    if (lvl === 1) return '/dashboards/head.html';
    if (lvl === 2) return '/dashboards/manager.html';
    return '/dashboards/executive.html';
  },

  requireAuth() {
    const token = this.getToken();
    const user = this.getUser();
    if (!token || !user) {
      window.location.href = '/login.html';
      return null;
    }
    if (user.needs_setup && user.hr_level === 0 && !location.pathname.endsWith('/ceo-setup.html')) {
      window.location.href = '/ceo-setup.html';
      return null;
    }
    return user;
  },

  async request(path, options = {}) {
    const headers = options.headers ? { ...options.headers } : {};
    const token = this.getToken();
    if (token) headers['Authorization'] = `Bearer ${token}`;

    const isFormData = options.body instanceof FormData;
    if (!isFormData && options.body && typeof options.body === 'object' && !headers['Content-Type']) {
      headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(options.body);
    }

    const res = await fetch(path, { ...options, headers });
    if (res.status === 401 && !options.skipAuthRedirect) {
      this.clearSession();
      window.location.href = '/login.html';
      throw new Error('Session expired. Please sign in again.');
    }
    if (!res.ok) {
      let msg = `Request failed (${res.status})`;
      try {
        const err = await res.json();
        msg = err.detail || err.message || msg;
        if (Array.isArray(msg)) msg = msg.map(e => `${e.loc?.slice(-1)}: ${e.msg}`).join(', ');
      } catch {}
      throw new Error(msg);
    }
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) return res.json();
    return res;
  },

  get(path) { return this.request(path, { method: 'GET' }); },
  post(path, body, opts = {}) { return this.request(path, { method: 'POST', body, ...opts }); },
  put(path, body) { return this.request(path, { method: 'PUT', body }); },
  del(path) { return this.request(path, { method: 'DELETE' }); },

  async downloadFile(path, filename) {
    const res = await this.request(path, { method: 'GET' });
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },

  esc(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  },

  fmtDate(iso) {
    if (!iso) return '—';
    try {
      return new Date(iso).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
    } catch { return iso; }
  },

  fmtDateTime(iso) {
    if (!iso) return '—';
    try {
      return new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
    } catch { return iso; }
  },

  stageBadge(stage) {
    const map = {
      application_submitted: ['Submitted', 'badge-slate'],
      hr_screening: ['HR Screening', 'badge-blue'],
      shortlisted: ['Shortlisted', 'badge-purple'],
      interview_in_progress: ['Interviewing', 'badge-amber'],
      final_hr_round: ['Final HR Round', 'badge-purple'],
      selected: ['Selected', 'badge-emerald'],
      rejected: ['Rejected', 'badge-rose'],
      on_hold: ['On Hold', 'badge-amber'],
    };
    const [label, cls] = map[stage] || [stage || 'Unknown', 'badge-slate'];
    return `<span class="badge ${cls}">${API.esc(label)}</span>`;
  },

  statusBadge(status) {
    const map = {
      active: ['Active', 'badge-emerald'],
      pending: ['Pending', 'badge-amber'],
      approved: ['Approved', 'badge-emerald'],
      rejected: ['Rejected', 'badge-rose'],
      suspended: ['Suspended', 'badge-rose'],
      scheduled: ['Scheduled', 'badge-blue'],
      rescheduled: ['Rescheduled', 'badge-amber'],
      completed: ['Completed', 'badge-emerald'],
      cancelled: ['Cancelled', 'badge-rose'],
      pass: ['Pass', 'badge-emerald'],
      fail: ['Fail', 'badge-rose'],
      hold: ['Hold', 'badge-amber'],
      open: ['Open', 'badge-emerald'],
      paused: ['Paused', 'badge-amber'],
      closed: ['Closed', 'badge-slate'],
    };
    const [label, cls] = map[status] || [status || '—', 'badge-slate'];
    return `<span class="badge ${cls}">${API.esc(label)}</span>`;
  }
};

