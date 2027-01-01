(() => {
  'use strict';
  const state = {
    meta: null, apps: [], pack: null, submissions: [], view: 'inicio', selectedFile: null,
    source: 'forja', systemData: null, devInfo: null, devName: '', account: null,
    token: localStorage.getItem('forja_token') || '', home: null, wishlist: new Set(), payments: null,
  };
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const money = (cents) => `$${Math.round((Number(cents) || 0) / 100)} MXN`;
  const toast = (msg, tone = 'ok') => {
    const root = $('#toast-root'); if (!root) return;
    const el = document.createElement('div'); el.className = `toast${tone === 'error' ? ' error' : ''}`; el.textContent = String(msg || ''); root.appendChild(el);
    setTimeout(() => el.remove(), 4200);
  };
  async function api(path, options = {}) {
    const init = { method: options.method || 'GET', headers: { Accept: 'application/json' } };
    if (options.body !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(options.body); }
    const resp = await fetch(path, init);
    let data = null; try { data = await resp.json(); } catch (e) { data = null; }
    if (!resp.ok) throw new Error((data && data.error) || `Error ${resp.status}`);
    return data;
  }
  function switchView(name) {
    state.view = name;
    $$('.view').forEach((v) => { v.hidden = v.id !== `view-${name}`; });
    $$('.nav-link').forEach((a) => { a.classList.toggle('is-active', a.dataset.nav === name); });
    if (name === 'inicio') loadHome();
    if (name === 'catalogo') loadApps();
    if (name === 'cuenta') renderAccount();
    if (name === 'publicar') { loadSubmissions(); loadDeveloperInfo(); }
    if (name === 'desarrollador') {
      if (!state.token) { toast('Inicia sesión para usar el modo desarrollador.', 'error'); switchView('cuenta'); return; }
      loadDeveloper();
    }
  }
  function appBySlug(slug) {
    const pools = [state.apps, (state.home && state.home.featured) || [], (state.home && state.home.top_rated) || [], (state.home && state.home.on_sale) || [], (state.home && state.home.recommended) || [], (state.pack && state.pack.apps) || [], (state.devInfo && state.devInfo.apps) || []];
    for (const pool of pools) { const found = (pool || []).find((x) => x.slug === slug); if (found) return found; }
    return null;
  }
  function syncWishlistFromAccount() {
    state.wishlist = new Set(((state.account && state.account.wishlist) || []).map((x) => x.app_slug));
  }
  function updateNavForAccount() {
    const acct = state.account && state.account.account;
    const dev = !!(acct && acct.developer_mode);
    const nav = $('#nav-dev'); if (nav) nav.hidden = !dev;
    const pubDev = $('#pub-dev');
    if (pubDev && acct && acct.developer_mode) {
      pubDev.value = acct.developer_name || acct.name || '';
      pubDev.readOnly = true;
    } else if (pubDev) {
      pubDev.readOnly = false;
    }
  }
  function isOwnApp(a) {
    const acct = state.account && state.account.account;
    if (!acct || !a) return false;
    if (acct.is_owner) return true;
    return !!(acct.developer_mode && a.developer && String(acct.developer_name || '').toLowerCase() === String(a.developer).toLowerCase());
  }
  function hasAddon(slug) {
    return !!(state.account && (state.account.addons || []).some((x) => x.app_slug === slug));
  }
  function starsText(rating, count) {
    const r = Number(rating) || 0;
    const rounded = Math.round(r);
    return `${'★'.repeat(rounded)}${'☆'.repeat(5 - rounded)}`;
  }
  function starsHtml(a) {
    const r = Number(a.rating) || 0, c = Number(a.reviews_count) || 0;
    if (r <= 0) return `<button type="button" class="star-btn" data-reviews="${esc(a.slug)}">☆ Reseñar</button>`;
    return `<button type="button" class="star-btn" data-reviews="${esc(a.slug)}"><span class="stars">${starsText(r)}</span> ${r.toFixed(1)} (${c})</button>`;
  }
  function priceHtml(a) {
    if (isOwnApp(a)) return `<span class="pill official">Tu app · Desarrollador</span>`;
    if (a.discount_active && Number(a.discount_pct_effective) > 0) {
      return `<span class="pill price sale">${esc(a.price_label)}</span><span class="old-price">${esc(a.original_price_label)}</span><span class="pill discount">−${Number(a.discount_pct_effective)} %</span>`;
    }
    return `<span class="pill price">${esc(a.price_label)}</span>`;
  }
  function cardHtml(a, compact = false) {
    const logo = a.logo ? `<img class="app-logo" src="${esc(a.logo)}" alt="">` : `<div class="app-logo"></div>`;
    const platforms = (a.platforms || []).map((p) => `<span class="pill">${esc(p)}</span>`).join('');
    const accent = a.accent ? ` style="--accent:${esc(a.accent)}"` : '';
    const banner = a.banner ? `<div class="app-banner" style="background-image:url('${esc(a.banner)}')"></div>` : '';
    const wished = state.wishlist.has(a.slug);
    const inPack = packSlugs().has(a.slug);
    const own = isOwnApp(a);
    const btnLabel = own ? 'Descargar' : (Number(a.final_price_cents || a.price_cents || 0) > 0 ? 'Comprar' : 'Obtener');
    const addonPill = a.addon_name && Number(a.addon_price_cents) > 0 ? `<span class="pill">${esc(a.addon_name)} ${esc(a.addon_price_label)}</span>` : '';
    return `<article class="app-card${compact ? ' compact' : ''}"${accent}>
      ${banner}
      <div class="app-head">${logo}<div><div class="app-name">${esc(a.name)}</div><div class="app-dev">por ${esc(a.developer)} · v${esc(a.version)}</div></div></div>
      <div class="pills">${a.is_official ? '<span class="pill official">Oficial LuisTheKing</span>' : '<span class="pill">Comunidad</span>'}${platforms}${addonPill}</div>
      <p class="app-summary">${esc(a.summary || a.description)}</p>
      <div class="app-foot">${starsHtml(a)}${priceHtml(a)}${inPack && !a.discount_active ? '<span class="pill official">En Pack Esencial</span>' : ''}</div>
      <div class="app-foot">
        <button type="button" class="btn primary sm" data-buy="${esc(a.slug)}">${btnLabel}</button>
        <button type="button" class="btn secondary sm" data-detail="${esc(a.slug)}">Ver ficha</button>
        <button type="button" class="wish-btn${wished ? ' is-active' : ''}" data-wish="${esc(a.slug)}" title="Lista de deseos" aria-label="Lista de deseos">${wished ? '♥' : '♡'}</button>
      </div>
    </article>`;
  }
  function heroHtml(featured) {
    const main = featured[0];
    if (!main) return '<div class="card muted">Aún no hay apps publicadas.</div>';
    const accent = main.accent || '#ea580c';
    const bg = main.banner ? `background-image:linear-gradient(120deg,rgba(23,16,12,.88),rgba(23,16,12,.45)),url('${esc(main.banner)}')` : `background:linear-gradient(135deg,${esc(accent)}ee,#1c120c 78%)`;
    const side = featured.slice(1, 3).map((a) => `<button type="button" class="hero-mini" data-detail="${esc(a.slug)}">
      ${a.logo ? `<img src="${esc(a.logo)}" alt="">` : ''}
      <div><strong>${esc(a.name)}</strong><small>${starsText(a.rating, a.reviews_count)} ${Number(a.rating || 0).toFixed(1)} · ${esc(a.price_label)}</small></div>
    </button>`).join('');
    return `<section class="home-hero" style="${bg}">
      <div class="home-hero-copy">
        <p class="eyebrow">Destacada automáticamente</p>
        <div class="hero-title-row">${main.logo ? `<img class="hero-logo" src="${esc(main.logo)}" alt="">` : ''}<h2>${esc(main.name)}</h2></div>
        <p class="sub">${esc(main.summary || main.description)}</p>
        <div class="hero-meta">${starsHtml(main)} ${priceHtml(main)}<span class="pill">${esc(main.category_label || main.category)}</span></div>
        <div class="hero-actions">
          <button type="button" class="btn primary" data-buy="${esc(main.slug)}">${isOwnApp(main) ? 'Descargar' : (Number(main.final_price_cents || main.price_cents || 0) > 0 ? 'Comprar' : 'Obtener gratis')}</button>
          <button type="button" class="btn light" data-detail="${esc(main.slug)}">Ver ficha</button>
          <button type="button" class="wish-btn light${state.wishlist.has(main.slug) ? ' is-active' : ''}" data-wish="${esc(main.slug)}">${state.wishlist.has(main.slug) ? '♥ En deseos' : '♡ Añadir a deseos'}</button>
        </div>
      </div>
      ${side ? `<div class="hero-side">${side}</div>` : ''}
    </section>`;
  }
  function renderHome() {
    const data = state.home; if (!data) return;
    $('#home-hero').innerHTML = heroHtml(data.featured || []);
    const top = $('#home-top'); top.innerHTML = (data.top_rated || []).map((a) => cardHtml(a, true)).join('') || '<div class="card muted">Sin datos aún.</div>';
    const offersSection = $('#home-offers-section');
    if ((data.on_sale || []).length) {
      offersSection.hidden = false;
      $('#home-offers').innerHTML = data.on_sale.map((a) => cardHtml(a, true)).join('');
    } else {
      offersSection.hidden = true;
    }
    $('#home-reco').innerHTML = (data.recommended || []).map((a) => cardHtml(a, true)).join('') || '<div class="card muted">Sin recomendaciones por ahora.</div>';
    $('#home-reco-title').textContent = data.personalized ? 'Recomendadas para ti' : 'Recomendadas de la comunidad';
    $('#home-reco-note').textContent = data.personalized ? `Según tu biblioteca (${data.account_email})` : 'Entra con tu correo para personalizarlas';
  }
  async function loadHome() {
    try {
      const data = await api('/api/home' + (state.token ? '?token=' + encodeURIComponent(state.token) : ''));
      state.home = data;
      const total = (data.top_rated || []).length;
      if (total) {
        // refrescar estrellas en la lista general si ya se cargó
      }
      renderHome();
    } catch (e) { $('#home-hero').innerHTML = `<div class="card muted">No se pudo cargar el inicio: ${esc(e.message)}</div>`; }
  }
  function renderMeta() {
    const stats = $('#stats');
    if (stats) stats.innerHTML = [
      ['Apps publicadas', state.meta.apps_total],
      ['Oficiales', state.meta.official_apps],
      ['Comunidad', state.meta.community_apps],
      ['Comisión inicial', `${state.meta.commission_pct} %`],
    ].map(([k, v]) => `<div class="hero-stat"><span>${esc(k)}</span><strong>${esc(v)}</strong></div>`).join('');
    const cat = $('#filter-category');
    if (cat) cat.innerHTML = `<option value="">Todas las categorías</option>` + (state.meta.categories || []).map((c) => `<option value="${esc(c.id)}">${esc(c.label)}</option>`).join('');
    const plat = $('#filter-platform');
    if (plat) plat.innerHTML = `<option value="">Todas las plataformas</option>` + (state.meta.platforms || []).map((p) => `<option value="${esc(p.id)}">${esc(p.label)}</option>`).join('');
    const pubCat = $('#pub-category');
    if (pubCat) pubCat.innerHTML = (state.meta.categories || []).map((c) => `<option value="${esc(c.id)}">${esc(c.label)}</option>`).join('');
    const pubPlat = $('#pub-platforms');
    if (pubPlat) pubPlat.innerHTML = (state.meta.platforms || []).map((p) => `<label><input type="checkbox" value="${esc(p.id)}"${['linux', 'web'].includes(p.id) ? ' checked' : ''}> ${esc(p.label)}</label>`).join('');
    const env = state.meta.environment || {};
    const envPill = $('#env-pill');
    if (envPill && env.os) {
      const tools = Object.entries(env.tools || {}).filter(([, v]) => v).map(([k]) => k).join(', ');
      envPill.hidden = false;
      envPill.textContent = `Entorno: ${env.os}${tools ? ' · ' + tools : ''}`;
    }
  }
  function packSlugs() { return new Set((state.pack && state.pack.app_slugs) || []); }
  function renderApps(list) {
    const root = $('#apps');
    if (!list.length) { root.innerHTML = `<div class="card muted">No hay apps que coincidan con tu búsqueda.</div>`; return; }
    root.innerHTML = list.map((a) => cardHtml(a, false)).join('');
  }
  function renderSystemApps(data) {
    const root = $('#apps');
    const items = data.items || [];
    const note = $('#source-note');
    note.hidden = !data.note; note.textContent = data.note || '';
    if (!items.length) {
      root.innerHTML = `<div class="card muted">${esc(data.note || 'No se encontraron apps en esta vista.')}</div>`;
      return;
    }
    root.innerHTML = items.map((a) => {
      const initial = esc(String(a.name || '?').trim().slice(0, 1).toUpperCase());
      const logo = `<div class="app-logo sys-logo">${initial}</div>`;
      const version = a.version ? ` · v${esc(a.version)}` : '';
      const canInstall = ['flathub', 'msstore', 'homebrew', 'flatpak'].includes(a.source) || a.install_source;
      let action = '';
      if (a.installed) {
        const source = a.install_source || a.source;
        action = `<span class="pill price">Instalada ✓</span>` + (source && ['flatpak', 'flathub', 'msstore', 'homebrew'].includes(source)
          ? `<button type="button" class="btn secondary sm" data-sys-uninstall data-source="${esc(source)}" data-id="${esc(a.id)}" data-name="${esc(a.name)}">Desinstalar</button>` : '');
      } else if (canInstall) {
        const source = a.install_source || (a.source === 'flathub' ? 'flathub' : a.source === 'msstore' ? 'msstore' : a.source === 'homebrew' ? 'homebrew' : 'flathub');
        action = `<button type="button" class="btn primary sm" data-sys-install data-source="${esc(source)}" data-id="${esc(a.id)}" data-name="${esc(a.name)}">Instalar</button>` + (a.url ? ` <a class="btn secondary sm" href="${esc(String(a.url).startsWith('https://flathub.org/') ? a.url : '#')}" target="_blank" rel="noopener">Ver en Flathub</a>` : '');
      } else {
        action = `<span class="pill price">Instalada ✓</span>`;
      }
      return `<article class="app-card">
        <div class="app-head">${logo}<div><div class="app-name">${esc(a.name)}</div><div class="app-dev">${esc(a.source_label || a.source || '')}${version}</div></div></div>
        <div class="pills"><span class="pill">${esc((a.platforms || []).join(' · '))}</span>${a.id ? `<span class="pill">${esc(a.id)}</span>` : ''}</div>
        <p class="app-summary">${esc(a.summary || 'Sin descripción disponible.')}</p>
        <div class="app-foot">${action}</div>
      </article>`;
    }).join('') + (Number(data.total_available) > Number(data.returned) ? `<div class="card muted small">Mostrando ${Number(data.returned)} de ${Number(data.total_available)} apps. Escribe en la búsqueda para filtrar.</div>` : '');
  }
  async function loadApps() {
    const q = $('#search').value.trim(); const c = $('#filter-category').value; const p = $('#filter-platform').value;
    if (state.source === 'forja') {
      $('#source-note').hidden = true;
      $('#refresh-system').hidden = true;
      const params = new URLSearchParams();
      if (q) params.set('q', q); if (c) params.set('category', c); if (p) params.set('platform', p);
      try { const data = await api(`/api/apps?${params.toString()}`); state.apps = data.items || []; renderApps(state.apps); }
      catch (e) { $('#apps').innerHTML = `<div class="card muted">No se pudo cargar el catálogo: ${esc(e.message)}</div>`; }
      return;
    }
    $('#refresh-system').hidden = false;
    const params = new URLSearchParams({ source: state.source });
    if (q) params.set('q', q);
    if (state.source === 'local') params.set('refresh', '1');
    try {
      const data = await api(`/api/system?${params.toString()}`);
      state.systemData = data; renderSystemApps(data);
    } catch (e) {
      $('#apps').innerHTML = `<div class="card muted">No se pudo leer el catálogo del sistema: ${esc(e.message)}</div>`;
    }
  }
  function renderPack() {
    const p = state.pack; if (!p) return;
    $('#pack-content').innerHTML = `<div class="card pack-card">
      <div class="pack-head">
        <div style="max-width:700px"><p class="kicker" style="color:#fdba74">Pack curado</p><h2 style="font-size:30px;letter-spacing:-.03em">${esc(p.name)}</h2><p class="sub" style="margin-top:8px">${esc(p.description)}</p></div>
        <div style="text-align:right"><div class="pack-price">${esc(p.price_label)}</div><div class="pack-old">${esc(p.individual_total_label)} por separado</div><div class="pack-save">Ahorras ${esc(p.savings_label)} (${Number(p.savings_pct).toFixed(0)} %)</div></div>
      </div>
      <div class="pack-apps">${p.apps.map((a) => `<div class="pack-app"><img src="${esc(a.logo)}" alt=""><div><strong>${esc(a.name)}</strong><small>${esc(a.summary)}</small></div></div>`).join('')}</div>
      <div style="display:flex;gap:9px;flex-wrap:wrap;align-items:center"><button class="btn primary" id="buy-pack">Comprar Pack Esencial (7 apps) · ${esc(p.price_label)}</button><span class="small" style="color:#e7cfbf">${esc(p.note)}</span></div>
      <p class="small" style="color:#e7cfbf;margin-top:12px">Incluye KanBan ($39) y Gestor de Widgets (gratis) sin subir el precio. Brawlhalla Coach, VozMedia y Escalador Local se venden aparte porque son para otro público: gaming, creadores de contenido y edición de imagen.</p>
    </div>`;
    $('#buy-pack')?.addEventListener('click', () => toast('Pack Esencial: $149 MXN pago único. El cobro real se conecta con Mercado Pago/Clip/Ko-fi y el comprobante llega por Gmail. En local puedes simular la compra de cada app desde su ficha.'));
  }
  async function refreshPack() {
    try { state.pack = await api('/api/pack'); renderPack(); } catch (e) { /* ignorar */ }
  }
  async function loadSubmissions() {
    try {
      const data = await api('/api/submissions?limit=20'); state.submissions = data.items || [];
      $('#submissions').innerHTML = state.submissions.length ? state.submissions.map((s) => {
        const badge = s.scan_status === 'limpio' ? '✅ limpio' : s.scan_status === 'revisar' ? '⚠️ revisar' : '⛔ bloqueado';
        return `<div class="sub-item"><strong>${esc(s.name)}</strong><small>${esc(s.developer)} · ${esc(s.version)} · ${money(s.price_cents)} · ${esc(badge)} · ${esc(s.status)}</small></div>`;
      }).join('') : '<p class="muted small">Todavía no hay envíos. ¡Publica la primera app de la comunidad!</p>';
    } catch (e) { $('#submissions').innerHTML = `<p class="muted small">No se pudieron cargar los envíos.</p>`; }
  }
  /* ---------------- Cuenta y biblioteca ---------------- */
  function renderAccount() {
    const root = $('#account-panel'); if (!root) return;
    if (!state.account && state.twoFactorChallenge) {
      const smsChallenge = state.twoFactorMethod === 'sms';
      const localCode = state.twoFactorLocalCode || '';
      root.innerHTML = `<div class="account-grid"><section class="card form-grid">
        <div class="span2"><p class="kicker">Verificación en 2 pasos</p><h3>Escribe tu código de 6 dígitos</h3>
          <p class="small muted">${smsChallenge ? `Enviamos un código por SMS al teléfono vinculado. Escríbelo para entrar con <strong>${esc(state.lastAccountEmail || '')}</strong>.` : `Abre tu app de autenticación (Google Authenticator, Aegis, 1Password…) y escribe el código de Forja para <strong>${esc(state.lastAccountEmail || '')}</strong>. También puedes usar un código de recuperación.`}</p>
          ${localCode ? `<div class="warn-card card" style="margin-top:8px"><p class="kicker">SMS simulado (local)</p><p class="small">En este equipo el SMS no sale a la red; tu código es <code>${esc(localCode)}</code>. En internet se envía de verdad a tu teléfono.</p></div>` : ''}
        </div>
        <label class="field span2"><span>${smsChallenge ? 'Código SMS' : 'Código de verificación o recuperación'}</span><input id="tfa-code" maxlength="12" autocomplete="one-time-code" placeholder="123456" autofocus></label>
        <div class="span2 form-actions"><button type="button" class="btn primary" id="tfa-verify">Verificar y entrar</button><button type="button" class="btn secondary" id="tfa-cancel">Cancelar</button><span id="tfa-status" class="small muted"></span></div>
      </section></div>`;
      const submit = async () => {
        const code = $('#tfa-code').value.trim();
        if (!code) { $('#tfa-status').textContent = 'Escribe el código.'; return; }
        const btn = $('#tfa-verify'); btn.disabled = true; $('#tfa-status').textContent = 'Verificando…';
        try {
          const res = await api('/api/account/2fa/verify', { method: 'POST', body: { challenge_token: state.twoFactorChallenge, code } });
          state.twoFactorChallenge = ''; state.lastAccountEmail = ''; state.twoFactorLocalCode = ''; state.twoFactorMethod = '';
          applyAccount(res); toast('Verificación correcta. Sesión iniciada.'); renderAccount();
          await Promise.all([loadHome(), loadApps()]);
        } catch (e) { $('#tfa-status').textContent = e.message || 'Código incorrecto.'; btn.disabled = false; }
      };
      $('#tfa-verify')?.addEventListener('click', submit);
      $('#tfa-code')?.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') { ev.preventDefault(); submit(); } });
      $('#tfa-cancel')?.addEventListener('click', () => { state.twoFactorChallenge = ''; state.twoFactorLocalCode = ''; state.twoFactorMethod = ''; renderAccount(); });
      return;
    }
    if (!state.account) {
      const mode = state.authMode || 'login';
      const isReg = mode === 'register';
      root.innerHTML = `<div class="account-grid">
        <section class="card">
          <div class="auth-tabs">
            <button type="button" class="source-btn${isReg ? '' : ' is-active'}" data-auth-mode="login">Iniciar sesión</button>
            <button type="button" class="source-btn${isReg ? ' is-active' : ''}" data-auth-mode="register">Crear cuenta</button>
          </div>
          <form id="account-form" class="form-grid" novalidate style="margin-top:14px">
            <div class="span2"><p class="kicker">${isReg ? 'Cuenta nueva' : 'Bienvenido de vuelta'}</p><h3>${isReg ? 'Crea tu cuenta con correo y contraseña' : 'Entra con tu correo y contraseña'}</h3>
              <p class="small muted">Tu cuenta guarda biblioteca, lista de deseos, licencias y comprobantes para usarlos en tus dispositivos.</p></div>
            <label class="field span2"><span>Correo electrónico</span><input id="acc-email" type="email" maxlength="120" required placeholder="tucorreo@gmail.com" autocomplete="email" value="${esc(state.lastAccountEmail || '')}"></label>
            <label class="field span2" id="acc-name-field"${isReg ? '' : ' hidden'}><span>Nombre de usuario</span><input id="acc-name" maxlength="60" placeholder="Ej. LuisTheKing" autocomplete="nickname" value="${esc(state.lastAccountName || '')}"></label>
            <label class="field span2"><span>Contraseña <small>mínimo 6 caracteres</small></span><input id="acc-password" type="password" maxlength="128" required autocomplete="${isReg ? 'new-password' : 'current-password'}" placeholder="••••••••"></label>
            <label class="field span2" id="acc-confirm-field"${isReg ? '' : ' hidden'}><span>Confirmar contraseña</span><input id="acc-confirm" type="password" maxlength="128" autocomplete="new-password" placeholder="Repite tu contraseña"></label>
            <div class="span2 form-actions"><button type="submit" class="btn primary" id="acc-submit">${isReg ? 'Crear mi cuenta' : 'Iniciar sesión'}</button><span id="acc-status" class="small muted"></span></div>
            <p class="span2 small muted">${isReg ? '¿Ya tienes cuenta? Toca «Iniciar sesión». Si antes entraste solo con correo, crea tu contraseña aquí con el mismo correo.' : '¿Primera vez? Toca «Crear cuenta».'}</p>
          </form>
        </section>
        <aside class="card account-info"><p class="kicker">Cómo funciona</p><ul class="small">
          <li>Tu correo es tu identidad: si cambias de laptop, entras con el mismo correo y contraseña y recuperas tus apps.</li>
          <li>La contraseña se guarda cifrada con PBKDF2-SHA256; nadie puede leerla, ni siquiera Forja.</li>
          <li>Al comprar recibes licencia y comprobante; el recibo también se envía a tu correo.</li>
          <li>No pedimos tarjeta, contraseñas bancarias ni datos de tarjeta dentro de Forja.</li>
          <li>En internet se añadirá verificación por Gmail (magic link) además de la contraseña.</li>
        </ul></aside>
      </div>`;
      root.querySelectorAll('[data-auth-mode]').forEach((b) => b.addEventListener('click', () => {
        state.lastAccountEmail = $('#acc-email') ? $('#acc-email').value.trim() : '';
        state.lastAccountName = $('#acc-name') ? $('#acc-name').value.trim() : '';
        state.authMode = b.dataset.authMode; renderAccount();
      }));
      $('#account-form')?.addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const email = $('#acc-email').value.trim(); const password = $('#acc-password').value;
        const name = $('#acc-name')?.value.trim() || '';
        if (!email) { toast('Escribe tu correo.', 'error'); return; }
        if (!password) { toast('Escribe tu contraseña.', 'error'); return; }
        const btn = $('#acc-submit'); btn.disabled = true; $('#acc-status').textContent = isReg ? 'Creando cuenta…' : 'Entrando…';
        try {
          let res;
          if (isReg) {
            const confirm = $('#acc-confirm').value;
            if (password.length < 6) throw new Error('La contraseña debe tener al menos 6 caracteres.');
            if (password !== confirm) throw new Error('Las contraseñas no coinciden.');
            res = await api('/api/account/register', { method: 'POST', body: { email, name, password, password_confirm: confirm } });
            toast('Cuenta creada. Ya puedes usar tu contraseña en cualquier dispositivo.');
          } else {
            res = await api('/api/account/login', { method: 'POST', body: { email, password } });
            if (res.two_factor_required) {
              state.twoFactorChallenge = res.challenge_token;
              state.twoFactorMethod = res.method || 'totp';
              state.twoFactorLocalCode = res.local_code || '';
              state.lastAccountEmail = email;
              $('#acc-status').textContent = '';
              renderAccount();
              setTimeout(() => { const inp = $('#tfa-code'); if (inp) inp.focus(); }, 50);
              return;
            }
            toast('Sesión iniciada. Bienvenido, ' + (res.account.name || res.account.email));
          }
          state.lastAccountEmail = ''; state.lastAccountName = '';
          applyAccount(res); renderAccount();
          await Promise.all([loadHome(), loadApps()]);
        } catch (e) { $('#acc-status').textContent = e.message || 'No se pudo completar.'; btn.disabled = false; }
      });
      return;
    }
    const acc = state.account;
    const acct = acc.account;
    const owned = acc.owned || [], wish = acc.wishlist || [], purchases = acc.purchases || [], outbox = acc.outbox || [];
    const addons = acc.addons || [];
    const addonsBlock = addons.length ? `<div style="margin-top:10px"><p class="kicker">Módulos activados</p>${addons.map((x) => `<div class="account-item"><div style="flex:1"><strong>${esc(x.app.name)} · ${esc(x.app_slug === 'brawlhalla-coach' ? 'Análisis con IA' : 'Módulo')}</strong><small>Código: <code>${esc(x.license_key)}</code></small></div><button type="button" class="btn secondary sm" data-detail="${esc(x.app_slug)}">Ver app</button></div>`).join('')}</div>` : '';
    const ownedHtml = (owned.length ? owned.map((x) => `<div class="account-item"><img src="${esc(x.app.logo || '/static/icon.svg')}" alt=""><div><strong>${esc(x.app.name)}</strong><small>Licencia: <code>${esc(x.license_key || '—')}</code></small></div><button type="button" class="btn secondary sm" data-detail="${esc(x.app_slug)}">Ver ficha</button></div>`).join('') : '<p class="muted small">Aún no tienes apps. Explora el inicio o el catálogo.</p>') + addonsBlock;
    const wishHtml = wish.length ? wish.map((x) => `<div class="account-item"><img src="${esc(x.app.logo || '/static/icon.svg')}" alt=""><div><strong>${esc(x.app.name)}</strong><small>${esc(x.app.price_label || '')} · ${esc(x.app.developer || '')}</small></div><button type="button" class="btn secondary sm" data-detail="${esc(x.app_slug)}">Ver</button><button type="button" class="btn secondary sm" data-wish="${esc(x.app_slug)}">Quitar</button></div>`).join('') : '<p class="muted small">Tu lista de deseos está vacía. Toca ♡ en cualquier app.</p>';
    const receiptsHtml = purchases.length ? purchases.map((p) => `<div class="account-item receipt-item"><div style="flex:1"><strong>${esc(p.app.name)} · ${esc(p.reference)}</strong><small>${esc(p.created_at.slice(0, 16).replace('T', ' '))} · Pagado ${money(p.amount_cents)} · Licencia <code>${esc(p.license_key)}</code></small></div><button type="button" class="btn secondary sm" data-receipt='${esc(JSON.stringify({ purchase: { reference: p.reference, license_key: p.license_key, amount_cents: p.amount_cents, fee_cents: p.fee_cents, payout_cents: p.payout_cents, receipt: p.receipt } }))}'>Comprobante</button></div>`).join('') : '<p class="muted small">Cuando compres una app verás aquí tu comprobante y correo.</p>';
    const mailHtml = outbox.length ? outbox.slice(0, 5).map((m) => `<details class="mail-item"><summary>✉️ ${esc(m.subject)} <span class="muted">· ${esc(m.to_email)} · ${esc(m.provider)}</span></summary><pre class="terms-pre">${esc(m.body)}</pre></details>`).join('') : '<p class="muted small">Sin correos generados aún.</p>';
    const pwdTitle = acct.has_password ? 'Cambiar contraseña' : 'Tu cuenta aún no tiene contraseña';
    const pwdNote = acct.has_password ? 'Tu acceso está protegido con contraseña (PBKDF2-SHA256).' : 'Crea una contraseña ahora para poder iniciar sesión con ella en otros dispositivos.';
    if (!acct.has_password) state.showPwdForm = true;
    const contactHtml = `<div class="form-grid" style="gap:10px">
      <div>
        <p class="small" style="margin:0"><strong>Correo:</strong> ${esc(acct.email)} ${acct.email_verified ? '<span class="pill official">Verificado ✓</span>' : '<span class="pill discount">Sin verificar</span>'}</p>
        ${acct.email_verified ? '' : (state.emailLocalCode ? `<p class="small" style="margin:6px 0">Código local (demo): <code>${esc(state.emailLocalCode)}</code></p><div class="form-actions" style="gap:6px"><input id="email-code" maxlength="6" placeholder="Código de 6 dígitos" style="max-width:150px"><button type="button" class="btn primary sm" id="email-verify-btn">Confirmar correo</button></div>` : `<div style="margin-top:6px"><button type="button" class="btn secondary sm" id="email-send-btn">Verificar mi correo</button></div>`)}
      </div>
      <div>
        <p class="small" style="margin:0"><strong>Teléfono:</strong> ${acct.phone ? esc(acct.phone) : 'sin vincular'} ${acct.phone_verified ? '<span class="pill official">Verificado ✓</span>' : ''}</p>
        ${acct.phone_verified ? '' : `<div class="form-actions" style="gap:6px;flex-wrap:wrap;margin-top:6px"><input id="phone-input" maxlength="20" placeholder="+52 33 1234 5678" value="${esc(acct.phone || '')}" style="max-width:200px"><button type="button" class="btn secondary sm" id="phone-send-btn">Enviar código SMS</button></div>${state.phoneLocalCode ? `<p class="small" style="margin:6px 0">SMS local (demo): <code>${esc(state.phoneLocalCode)}</code></p><div class="form-actions" style="gap:6px"><input id="phone-code" maxlength="6" placeholder="Código de 6 dígitos" style="max-width:150px"><button type="button" class="btn primary sm" id="phone-verify-btn">Confirmar teléfono</button></div>` : ''}`}
      </div>
      <p class="small muted" style="margin:0">El correo verificado recibe tus comprobantes y sirve para recuperar la cuenta. El teléfono verificado sirve para la verificación en 2 pasos por SMS.</p>
    </div>`;
    let tfa = '';
    if (acct.two_factor_enabled) {
      const isSms = (acct.two_factor_method || 'totp') === 'sms';
      const methodLabel = isSms ? ('SMS al ' + esc(acct.phone || 'teléfono vinculado')) : 'App de autenticación (TOTP)';
      tfa = `<p class="small"><span class="pill official">2FA activada</span> Método: <strong>${methodLabel}</strong></p>`;
      if (state.tfaDisableOpen) {
        tfa += `<form id="tfa-disable-form" class="form-grid" novalidate style="margin-top:8px">
          <label class="field span2"><span>Confirma tu contraseña</span><input id="tfa-off-pass" type="password" maxlength="128" autocomplete="current-password" required></label>
          <label class="field span2"><span>${isSms ? 'Código SMS' : 'Código actual o de recuperación'}</span><input id="tfa-off-code" maxlength="12" autocomplete="one-time-code" required placeholder="123456"></label>
          ${isSms ? `<div class="span2"><button type="button" class="btn secondary sm" id="tfa-send-disable">Enviar código SMS</button> ${state.smsDisableCode ? `<span class="small"> · Código local (demo): <code>${esc(state.smsDisableCode)}</code></span>` : ''}</div>` : ''}
          <div class="span2 form-actions"><button type="submit" class="btn primary sm" id="tfa-off-submit">Desactivar 2FA</button><span id="tfa-off-status" class="small muted"></span></div>
        </form>`;
      } else {
        tfa += `<div style="margin-top:8px"><button type="button" class="btn secondary sm" id="tfa-open-disable">Desactivar verificación en 2 pasos</button></div>`;
      }
    } else if (state.tfaSetup) {
      tfa = `<div class="tfa-setup"><p class="small">1) Añade esta clave en tu app de autenticación (Google Authenticator, Aegis, 1Password…).</p><div class="secret-box"><code>${esc(state.tfaSetup.secret)}</code></div><p class="small" style="margin-top:6px"><a href="${esc(state.tfaSetup.otpauth_url)}">Abrir en app de autenticación (otpauth://)</a></p><p class="small">2) Escribe el código de 6 dígitos que genera la app:</p><div class="form-actions" style="gap:8px;flex-wrap:wrap"><input id="tfa-enable-code" maxlength="6" inputmode="numeric" placeholder="123456" style="max-width:130px"><button type="button" class="btn primary sm" id="tfa-enable-btn">Activar 2FA</button><button type="button" class="btn secondary sm" id="tfa-cancel-setup">Cancelar</button></div><p id="tfa-enable-status" class="small muted"></p></div>`;
    } else {
      tfa = `<p class="small muted">Elige cómo quieres el segundo factor. Además de tu contraseña, Forja te pedirá un código.</p>
        <div style="margin-top:10px">
          <strong>App de autenticación (TOTP)</strong>
          <p class="small muted">Google Authenticator, Aegis, 1Password… Sin necesidad de teléfono.</p>
          <button type="button" class="btn primary sm" id="tfa-setup-btn">Activar con app (TOTP)</button>
        </div>
        <hr style="border:0;border-top:1px dashed var(--line);margin:12px 0">
        <div>
          <strong>Por SMS al teléfono</strong>
          <p class="small muted">${acct.phone_verified ? `Se enviará un código de 6 dígitos a ${esc(acct.phone)}.` : 'Primero vincula y verifica tu teléfono arriba.'}</p>
          ${state.smsEnableCode ? `<p class="small">SMS local (demo): <code>${esc(state.smsEnableCode)}</code></p><div class="form-actions" style="gap:6px"><input id="tfa-sms-code" maxlength="6" placeholder="123456" style="max-width:130px"><button type="button" class="btn primary sm" id="tfa-sms-enable-btn">Activar 2FA por SMS</button></div>` : `<button type="button" class="btn secondary sm" id="tfa-sms-send-btn"${acct.phone_verified ? '' : ' disabled'}>Activar 2FA por SMS</button>`}
        </div>`;
    }
    const recovery = state.tfaRecoveryCodes && state.tfaRecoveryCodes.length ? `<div class="tfa-recovery"><p class="small"><strong>Guarda estos códigos de recuperación</strong> (cada uno sirve una sola vez):

</p><div class="secret-box"><code>${state.tfaRecoveryCodes.map((c) => esc(c)).join(' · ')}</code></div><button type="button" class="btn secondary sm" id="tfa-hide-recovery" style="margin-top:8px">Ya los guardé</button></div>` : '';
    const devCard = acct.developer_mode
      ? `<p class="small"><span class="pill official">Modo desarrollador activo</span></p><p class="small" style="margin-top:8px">Cuenta vinculada como <strong>${esc(acct.developer_name)}</strong>${acct.is_owner ? ' · <span class="pill official">Dueño de Forja y de las apps oficiales</span>' : ''}. Solo tú ves tus ventas, ingresos y estadísticas.</p><div class="form-actions" style="margin-top:10px;flex-wrap:wrap;gap:8px"><button type="button" class="btn primary sm" data-goto="desarrollador">Abrir mi modo desarrollador</button>${acct.is_owner ? '' : '<button type="button" class="btn secondary sm" id="dev-deactivate">Desactivar modo desarrollador</button>'}</div>`
      : `<p class="small muted">Activa el modo desarrollador para publicar apps y ver tus ventas, ingresos, reseñas y estadísticas. Tu cuenta queda vinculada como desarrollador; nadie más puede ver tus números.</p><form id="dev-activate-form" class="form-grid" novalidate style="margin-top:8px"><label class="field span2"><span>Nombre de desarrollador (público en tus apps)</span><input id="dev-activate-name" maxlength="80" required placeholder="Tu alias o marca" value="${esc(acct.name || '')}"></label><div class="span2 form-actions"><button type="submit" class="btn primary sm" id="dev-activate-btn">Activar modo desarrollador</button><span id="dev-activate-status" class="small muted"></span></div></form>`;
    const pwdForm = state.showPwdForm ? `<form id="pwd-form" class="form-grid" novalidate>
        ${acct.has_password ? `<label class="field span2"><span>Contraseña actual</span><input id="pwd-current" type="password" maxlength="128" autocomplete="current-password" required></label>` : ''}
        <label class="field"><span>Nueva contraseña</span><input id="pwd-new" type="password" maxlength="128" autocomplete="new-password" required placeholder="Mínimo 6 caracteres"></label>
        <label class="field"><span>Confirmar nueva contraseña</span><input id="pwd-confirm" type="password" maxlength="128" autocomplete="new-password" required></label>
        <div class="span2 form-actions"><button type="submit" class="btn primary sm" id="pwd-submit">${acct.has_password ? 'Actualizar contraseña' : 'Guardar contraseña'}</button><span id="pwd-status" class="small muted"></span></div>
      </form>` : '';
    root.innerHTML = `<div class="account-head card">
        <div><p class="kicker">Sesión activa</p><h3>${esc(acct.name)} · <span class="muted">${esc(acct.email)}</span></h3><p class="small muted">${esc(acc.note || '')}</p></div>
        <div class="pills" style="margin:0"><span class="pill ${acct.has_password ? 'official' : 'discount'}">${acct.has_password ? 'Contraseña activada' : 'Sin contraseña'}</span><span class="pill ${acct.two_factor_enabled ? 'official' : ''}">${acct.two_factor_enabled ? '2FA activada' : '2FA desactivada'}</span>${acct.developer_mode ? '<span class="pill official">Desarrollador</span>' : ''}${acct.is_owner ? '<span class="pill official">Dueño</span>' : ''}<button type="button" class="btn secondary sm" id="acc-logout">Cerrar sesión</button></div>
      </div>
      ${!acct.has_password ? `<div class="card warn-card"><p class="kicker">Protege tu cuenta</p><p class="small">Tu cuenta se creó antes con solo correo. <strong>Crea tu contraseña</strong> para iniciar sesión con ella en cualquier dispositivo.</p></div>` : ''}
      ${state.tfaRecoveryCodes && state.tfaRecoveryCodes.length ? `<div class="card ok-card"><p class="kicker">Verificación en 2 pasos activada</p>${recovery}</div>` : ''}
      <div class="account-stats">
        <div class="dev-stat"><span>Apps en biblioteca</span><strong>${owned.length}</strong></div>
        <div class="dev-stat"><span>Lista de deseos</span><strong>${wish.length}</strong></div>
        <div class="dev-stat"><span>Compras</span><strong>${purchases.length}</strong></div>
      </div>
      <div class="account-grid2">
        <section class="card"><div class="card-head"><div><p class="kicker">Biblioteca</p><h3>Mis apps</h3></div></div>${ownedHtml}</section>
        <section class="card"><div class="card-head"><div><p class="kicker">Seguridad</p><h3>${pwdTitle}</h3></div>${acct.has_password ? `<button type="button" class="btn secondary sm" id="pwd-toggle">${state.showPwdForm ? 'Ocultar' : 'Cambiar'}</button>` : ''}</div><p class="small muted">${pwdNote}</p>${pwdForm}</section>
      </div>
      <div class="account-grid2">
        <section class="card" id="contact-card"><div class="card-head"><div><p class="kicker">Contacto</p><h3>Correo y teléfono</h3></div></div>${contactHtml}</section>
        <section class="card" id="twofa-card"><div class="card-head"><div><p class="kicker">Seguridad extra</p><h3>Verificación en 2 pasos</h3></div></div>${tfa}</section>
      </div>
      <section class="card" id="dev-link-card" style="margin-top:14px"><div class="card-head"><div><p class="kicker">Cuenta de desarrollador</p><h3>Modo desarrollador</h3></div></div>${devCard}</section>
      <div class="account-grid2">
        <section class="card"><div class="card-head"><div><p class="kicker">Guardadas</p><h3>Lista de deseos</h3></div></div>${wishHtml}</section>
        <section class="card"><div class="card-head"><div><p class="kicker">Pagos</p><h3>Comprobantes</h3></div></div>${receiptsHtml}</section>
      </div>
      <section class="card" style="margin-top:14px"><div class="card-head"><div><p class="kicker">Gmail / correo</p><h3>Correos enviados</h3></div></div>${mailHtml}<p class="small muted" style="margin-top:8px">En local los correos se guardan en la bandeja simulada. En internet se envían automáticamente a tu Gmail con el comprobante y la licencia.</p></section>`;
    $('#acc-logout')?.addEventListener('click', () => {
      state.account = null; state.token = ''; state.showPwdForm = false; state.authMode = 'login';
      state.tfaSetup = null; state.tfaRecoveryCodes = null; state.tfaDisableOpen = false; state.devInfo = null; state.twoFactorChallenge = '';
      state.emailLocalCode = ''; state.phoneLocalCode = ''; state.smsEnableCode = ''; state.smsDisableCode = ''; state.twoFactorLocalCode = ''; state.twoFactorMethod = '';
      localStorage.removeItem('forja_token'); syncWishlistFromAccount(); updateNavForAccount();
      toast('Sesión cerrada.'); loadHome(); renderAccount(); loadApps();
      if (state.view === 'desarrollador') { switchView('inicio'); history.replaceState(null, '', '#inicio'); }
    });
    $('#pwd-toggle')?.addEventListener('click', () => { state.showPwdForm = !state.showPwdForm; renderAccount(); });
    $('#pwd-form')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const newPwd = $('#pwd-new').value; const confirm = $('#pwd-confirm').value;
      if (newPwd.length < 6) { $('#pwd-status').textContent = 'Mínimo 6 caracteres.'; return; }
      if (newPwd !== confirm) { $('#pwd-status').textContent = 'Las contraseñas no coinciden.'; return; }
      const btn = $('#pwd-submit'); btn.disabled = true; $('#pwd-status').textContent = 'Guardando…';
      try {
        const body = { token: state.token, new_password: newPwd, new_password_confirm: confirm };
        if (acct.has_password) body.current_password = $('#pwd-current').value;
        const res = await api('/api/account/password', { method: 'POST', body });
        applyAccount(res); state.showPwdForm = false;
        toast(acct.has_password ? 'Contraseña actualizada.' : 'Contraseña creada. Ya puedes iniciar sesión con ella.');
        renderAccount();
      } catch (e) { $('#pwd-status').textContent = e.message || 'No se pudo guardar.'; btn.disabled = false; }
    });
    $('#tfa-setup-btn')?.addEventListener('click', async () => {
      try {
        const res = await api('/api/account/2fa/setup', { method: 'POST', body: { token: state.token } });
        state.tfaSetup = res; state.tfaRecoveryCodes = null; renderAccount();
      } catch (e) { toast(e.message || 'No se pudo generar la clave 2FA.', 'error'); }
    });
    $('#tfa-cancel-setup')?.addEventListener('click', () => { state.tfaSetup = null; renderAccount(); });
    $('#tfa-enable-btn')?.addEventListener('click', async () => {
      const code = $('#tfa-enable-code').value.trim();
      if (!code) { $('#tfa-enable-status').textContent = 'Escribe el código de 6 dígitos.'; return; }
      const btn = $('#tfa-enable-btn'); btn.disabled = true; $('#tfa-enable-status').textContent = 'Activando…';
      try {
        const res = await api('/api/account/2fa/enable', { method: 'POST', body: { token: state.token, code, method: 'totp' } });
        state.tfaSetup = null; state.tfaRecoveryCodes = res.recovery_codes || []; state.tfaDisableOpen = false;
        applyAccount(res); toast('Verificación en 2 pasos activada.');
        renderAccount();
      } catch (e) { $('#tfa-enable-status').textContent = e.message || 'Código incorrecto.'; btn.disabled = false; }
    });
    $('#email-send-btn')?.addEventListener('click', async () => {
      try { const res = await api('/api/account/email/send-code', { method: 'POST', body: { token: state.token } }); state.emailLocalCode = res.local_code || ''; toast('Código enviado al correo (en local se muestra en pantalla).'); renderAccount(); }
      catch (e) { toast(e.message || 'No se pudo enviar el código.', 'error'); }
    });
    $('#email-verify-btn')?.addEventListener('click', async () => {
      try { const res = await api('/api/account/email/verify', { method: 'POST', body: { token: state.token, code: $('#email-code').value.trim() } }); state.emailLocalCode = ''; applyAccount(res); toast('Correo verificado ✓'); renderAccount(); }
      catch (e) { toast(e.message || 'Código incorrecto.', 'error'); }
    });
    $('#phone-send-btn')?.addEventListener('click', async () => {
      try { const res = await api('/api/account/phone/send-code', { method: 'POST', body: { token: state.token, phone: $('#phone-input').value.trim() } }); state.phoneLocalCode = res.local_code || ''; toast('Te enviamos un código por SMS (en local se muestra en pantalla).'); renderAccount(); }
      catch (e) { toast(e.message || 'No se pudo enviar el SMS.', 'error'); }
    });
    $('#phone-verify-btn')?.addEventListener('click', async () => {
      try { const res = await api('/api/account/phone/verify', { method: 'POST', body: { token: state.token, code: $('#phone-code').value.trim() } }); state.phoneLocalCode = ''; applyAccount(res); toast('Teléfono vinculado y verificado ✓'); renderAccount(); }
      catch (e) { toast(e.message || 'Código incorrecto.', 'error'); }
    });
    $('#tfa-sms-send-btn')?.addEventListener('click', async () => {
      try { const res = await api('/api/account/2fa/send-code', { method: 'POST', body: { token: state.token, purpose: 'enable' } }); state.smsEnableCode = res.local_code || ''; toast('Código SMS enviado (en local se muestra en pantalla).'); renderAccount(); }
      catch (e) { toast(e.message || 'No se pudo enviar el SMS.', 'error'); }
    });
    $('#tfa-sms-enable-btn')?.addEventListener('click', async () => {
      try { const res = await api('/api/account/2fa/enable', { method: 'POST', body: { token: state.token, method: 'sms', code: $('#tfa-sms-code').value.trim() } }); state.smsEnableCode = ''; applyAccount(res); toast('Verificación en 2 pasos por SMS activada.'); renderAccount(); }
      catch (e) { toast(e.message || 'Código incorrecto.', 'error'); }
    });
    $('#tfa-send-disable')?.addEventListener('click', async () => {
      try { const res = await api('/api/account/2fa/send-code', { method: 'POST', body: { token: state.token, purpose: 'disable' } }); state.smsDisableCode = res.local_code || ''; toast('Código SMS enviado.'); renderAccount(); }
      catch (e) { toast(e.message || 'No se pudo enviar el SMS.', 'error'); }
    });
    $('#tfa-hide-recovery')?.addEventListener('click', () => { state.tfaRecoveryCodes = null; renderAccount(); });
    $('#tfa-open-disable')?.addEventListener('click', () => { state.tfaDisableOpen = true; state.smsDisableCode = ''; renderAccount(); });
    $('#tfa-disable-form')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const btn = $('#tfa-off-submit'); btn.disabled = true; $('#tfa-off-status').textContent = 'Desactivando…';
      try {
        const res = await api('/api/account/2fa/disable', { method: 'POST', body: { token: state.token, password: $('#tfa-off-pass').value, code: $('#tfa-off-code').value.trim() } });
        state.tfaDisableOpen = false; state.tfaRecoveryCodes = null; applyAccount(res); toast('Verificación en 2 pasos desactivada.');
        renderAccount();
      } catch (e) { $('#tfa-off-status').textContent = e.message || 'No se pudo desactivar.'; btn.disabled = false; }
    });
    $('#dev-activate-form')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const btn = $('#dev-activate-btn'); btn.disabled = true; $('#dev-activate-status').textContent = 'Activando…';
      try {
        const res = await api('/api/developer/activate', { method: 'POST', body: { token: state.token, developer_name: $('#dev-activate-name').value.trim() } });
        applyAccount(res); toast('Modo desarrollador activado. Ya puedes publicar y ver tus ventas.');
        renderAccount(); await loadHome();
      } catch (e) { $('#dev-activate-status').textContent = e.message || 'No se pudo activar.'; btn.disabled = false; }
    });
    $('#dev-deactivate')?.addEventListener('click', async () => {
      if (!window.confirm('¿Desactivar el modo desarrollador? Tus apps seguirán publicadas, pero dejarás de ver el panel hasta reactivarlo.')) return;
      try {
        const res = await api('/api/developer/deactivate', { method: 'POST', body: { token: state.token } });
        applyAccount(res); toast('Modo desarrollador desactivado.'); renderAccount();
      } catch (e) { toast(e.message || 'No se pudo desactivar.', 'error'); }
    });
  }
  function applyAccount(res) {
    state.account = res; state.token = res.account.token; localStorage.setItem('forja_token', state.token);
    syncWishlistFromAccount(); updateNavForAccount(); loadDeveloperInfo();
  }
  async function loadAccount() {
    if (!state.token) { syncWishlistFromAccount(); return; }
    try { applyAccount(await api('/api/account/me?token=' + encodeURIComponent(state.token))); }
    catch (e) { state.token = ''; state.account = null; localStorage.removeItem('forja_token'); syncWishlistFromAccount(); updateNavForAccount(); }
  }
  function configuredPaymentProviders() {
    const providers = (state.payments && state.payments.providers) || {};
    return Object.keys(providers).filter((key) => providers[key] && providers[key].configured);
  }
  function pickPaymentProvider() {
    const options = configuredPaymentProviders();
    if (!options.length) return '';
    if (options.length === 1) return options[0];
    return window.confirm('¿Pagar con Stripe? Acepta para Stripe o cancela para Mercado Pago.') ? 'stripe' : 'mercadopago';
  }
  async function startRealCheckout(kind, slug, provider, extra = {}) {
    const res = await api('/api/payments/checkout', {
      method: 'POST',
      body: { token: state.token, app_slug: slug, provider, kind, ...extra },
    });
    const label = provider === 'stripe' ? 'Stripe' : 'Mercado Pago';
    toast(`Pago abierto con ${label}. Referencia ${res.reference}. Al confirmarse recibirás licencia y recibo.`);
    if (res.checkout_url) {
      const opened = window.open(res.checkout_url, '_blank', 'noopener');
      if (!opened) window.location.href = res.checkout_url;
    }
    closeModal();
  }
  async function buyApp(slug) {
    const app = appBySlug(slug);
    const own = isOwnApp(app);
    if (!state.account) {
      toast('Entra con tu correo en Mi cuenta para comprar y guardar la app.', 'error');
      switchView('cuenta'); history.replaceState(null, '', '#cuenta');
      return;
    }
    const name = app ? app.name : slug;
    const provider = own ? '' : pickPaymentProvider();
    if (!own && !window.confirm(`¿Confirmar compra de ${name} por ${app ? app.price_label : ''}?`)) return;
    if (provider) {
      try { await startRealCheckout('app', slug, provider); }
      catch (e) { toast(e.message || 'No se pudo iniciar el pago.', 'error'); }
      return;
    }
    try {
      const res = await api('/api/account/purchase', { method: 'POST', body: { token: state.token, app_slug: slug } });
      state.account = res; syncWishlistFromAccount();
      if (own) {
        toast(`${name}: descarga lista como desarrollador (sin costo).`);
        await Promise.all([loadHome(), loadApps(), refreshPack()]);
        if (state.view === 'cuenta') renderAccount();
        closeModal();
        return;
      }
      toast(`Compra registrada: ${name}. Comprobante guardado.`);
      showReceipt(res);
      await Promise.all([loadHome(), loadApps(), refreshPack()]);
      if (state.view === 'cuenta') renderAccount();
      closeModal();
    } catch (e) { toast(e.message || 'No se pudo completar la compra.', 'error'); }
  }
  async function buyAddon(slug) {
    const app = appBySlug(slug);
    if (!state.account) {
      toast('Entra con tu correo en Mi cuenta para comprar el módulo.', 'error');
      switchView('cuenta'); history.replaceState(null, '', '#cuenta');
      return;
    }
    const name = app ? app.name : slug;
    const label = app && app.addon_name ? app.addon_name : 'Análisis con IA';
    const price = app && app.addon_price_label ? app.addon_price_label : '$30 MXN';
    const provider = pickPaymentProvider();
    if (!window.confirm(`¿Comprar ${label} para ${name} por ${price}? Es un pago único.`)) return;
    if (provider) {
      try { await startRealCheckout('addon', slug, provider, { addon_key: 'ai' }); }
      catch (e) { toast(e.message || 'No se pudo iniciar el pago del módulo.', 'error'); }
      return;
    }
    try {
      const res = await api('/api/account/purchase-addon', { method: 'POST', body: { token: state.token, app_slug: slug } });
      state.account = res; syncWishlistFromAccount();
      toast(`Módulo ${label} activado. Tu código está en el comprobante y el correo.`);
      showReceipt(res);
      await Promise.all([loadHome(), loadApps(), refreshPack()]);
      if (state.view === 'cuenta') renderAccount();
    } catch (e) { toast(e.message || 'No se pudo comprar el módulo.', 'error'); }
  }
  function showReceipt(res) {
    const p = res.purchase || {};
    const mail = res.email_queued || {};
    const r = p.receipt || {};
    const root = $('#modal-root');
    root.innerHTML = `<div class="modal-backdrop"><div class="modal-card"><div class="modal-head"><div><p class="kicker">Comprobante de compra</p><h3>${esc(r.app || 'Compra en Forja')}</h3></div><button type="button" class="icon-btn" data-close-modal>✕</button></div>
      <div class="receipt-box">
        <p><strong>Referencia:</strong> ${esc(p.reference || '')}</p>
        <p><strong>Importe:</strong> ${money(p.amount_cents)}</p>
        <p><strong>Licencia:</strong> <code>${esc(p.license_key || '')}</code></p>
        <p><strong>Desarrollador:</strong> ${esc(r.developer || '')}</p>
        <p><strong>Fecha:</strong> ${esc(r.date || '')}</p>
        ${r.addon_name ? `<p><strong>Módulo:</strong> ${esc(r.addon_name)}</p>` : ''}
        ${r.note ? `<p class="small muted">${esc(r.note)}</p>` : ''}
      </div>
      <div class="card" style="margin-top:12px"><p class="kicker">Correo al comprador</p><p class="small"><strong>Para:</strong> ${esc(mail.to || '')}<br><strong>Asunto:</strong> ${esc(mail.subject || '')}</p><pre class="terms-pre">${esc(mail.body || '')}</pre></div>
      <p class="small muted" style="margin-top:10px">En local el correo queda en la bandeja simulada. En internet se envía automáticamente por Gmail (o Resend usando tu Gmail como remitente) al recibir el pago.</p>
      <div class="form-actions"><button type="button" class="btn primary sm" data-close-modal>Cerrar</button></div>
    </div></div>`;
    root.querySelector('.modal-backdrop').addEventListener('mousedown', (e) => { if (e.target === e.currentTarget) closeModal(); });
  }
  async function toggleWish(slug) {
    if (!state.account) {
      toast('Entra con tu correo para usar tu lista de deseos.', 'error');
      switchView('cuenta'); history.replaceState(null, '', '#cuenta');
      return;
    }
    try {
      const res = await api('/api/account/wishlist', { method: 'POST', body: { token: state.token, app_slug: slug, action: 'toggle' } });
      state.account = res; syncWishlistFromAccount();
      if (state.view === 'cuenta') renderAccount();
      await loadHome(); loadApps();
      toast(state.wishlist.has(slug) ? 'Añadida a tu lista de deseos.' : 'Quitada de tu lista de deseos.');
    } catch (e) { toast(e.message || 'No se pudo actualizar la lista.', 'error'); }
  }
  /* ---------------- Ficha y reseñas ---------------- */
  function openAppDetail(slug) {
    const root = $('#modal-root');
    root.innerHTML = `<div class="modal-backdrop"><div class="modal-card detail-card"><div class="modal-head"><div><p class="kicker">Ficha de la app</p><h3 id="detail-name">Cargando…</h3></div><button type="button" class="icon-btn" data-close-modal>✕</button></div><div id="detail-body"><p class="muted">Cargando…</p></div></div></div>`;
    root.querySelector('.modal-backdrop').addEventListener('mousedown', (e) => { if (e.target === e.currentTarget) closeModal(); });
    api(`/api/apps/${encodeURIComponent(slug)}`).then((a) => {
      const wished = state.wishlist.has(a.slug);
      const own = isOwnApp(a);
      const addonHtml = (a.addon_name && Number(a.addon_price_cents) > 0)
        ? `<div class="addon-box"><p class="kicker">Módulo opcional</p><strong>${esc(a.addon_name)} · ${esc(a.addon_price_label)}</strong><p class="small muted">La app es gratis; este módulo se paga una sola vez.</p>${hasAddon(a.slug) ? '<span class="pill official">Módulo activado ✓</span>' : `<button type="button" class="btn primary sm" data-buy-addon="${esc(a.slug)}">Comprar ${esc(a.addon_name)} · ${esc(a.addon_price_label)}</button>`}</div>`
        : '';
      const shots = (a.screenshots || []).map((s) => `<a href="${esc(s)}" target="_blank" rel="noopener"><img class="detail-shot" src="${esc(s)}" alt="Captura"></a>`).join('');
      const tags = (a.tags || []).map((t) => `<span class="pill">${esc(t)}</span>`).join('');
      $('#detail-name').textContent = a.name;
      const accent = a.accent || '#ea580c';
      const banner = a.banner ? `background-image:linear-gradient(120deg,${esc(accent)}cc,rgba(20,14,10,.55)),url('${esc(a.banner)}')` : `background:linear-gradient(135deg,${esc(accent)}dd,#1c120c)`;
      $('#detail-body').innerHTML = `<div class="detail-hero" style="${banner}">
          ${a.logo ? `<img class="hero-logo" src="${esc(a.logo)}" alt="">` : ''}
          <div><strong style="font-size:20px">${esc(a.name)}</strong><div class="small">por ${esc(a.developer)} · v${esc(a.version)} · ${esc(a.category_label || a.category)}</div></div>
        </div>
        <div class="hero-meta">${starsHtml(a)}${priceHtml(a)}${a.is_official ? '<span class="pill official">Oficial LuisTheKing</span>' : '<span class="pill">Comunidad</span>'}</div>
        <p class="sub" style="margin-top:10px">${esc(a.summary || '')}</p>
        <p class="small" style="white-space:pre-wrap">${esc(a.description || '')}</p>
        ${tags ? `<div class="pills" style="margin-top:8px">${tags}</div>` : ''}
        ${shots ? `<div class="detail-shots">${shots}</div>` : ''}
        ${a.trailer_url ? `<p class="small" style="margin-top:8px"><a href="${esc(a.trailer_url)}" target="_blank" rel="noopener">▶ Ver video</a></p>` : ''}
        <div class="pills" style="margin-top:10px">${(a.platforms || []).map((p) => `<span class="pill">${esc(p)}</span>`).join('')}</div>
        ${addonHtml}
        <div class="form-actions" style="margin-top:14px;flex-wrap:wrap;gap:8px">
          <button type="button" class="btn primary" data-buy="${esc(a.slug)}">${own ? 'Descargar' : (Number(a.final_price_cents || 0) > 0 ? 'Comprar · ' + esc(a.price_label) : 'Obtener gratis')}</button>
          <button type="button" class="wish-btn${wished ? ' is-active' : ''}" data-wish="${esc(a.slug)}">${wished ? '♥ En deseos' : '♡ Lista de deseos'}</button>
          <button type="button" class="btn secondary" data-reviews="${esc(a.slug)}">Ver reseñas (${Number(a.reviews_count) || 0})</button>
        </div>`;
    }).catch((e) => { $('#detail-body').innerHTML = `<div class="card muted">${esc(e.message || 'No se pudo cargar la ficha.')}</div>`; });
  }
  async function openPreview(slug) {
    const root = $('#modal-root');
    root.innerHTML = `<div class="modal-backdrop"><div class="modal-card detail-card"><div class="modal-head"><div><p class="kicker">Vista previa de desarrollador</p><h3>Así ve el usuario tu app</h3></div><button type="button" class="icon-btn" data-close-modal>✕</button></div><div id="preview-body"><p class="muted">Cargando vista previa…</p></div></div></div>`;
    root.querySelector('.modal-backdrop').addEventListener('mousedown', (e) => { if (e.target === e.currentTarget) closeModal(); });
    try {
      const [a, rev] = await Promise.all([
        api(`/api/apps/${encodeURIComponent(slug)}`),
        api(`/api/apps/${encodeURIComponent(slug)}/reviews?limit=3`).catch(() => ({ items: [] })),
      ]);
      const accent = a.accent || '#ea580c';
      const banner = a.banner ? `background-image:linear-gradient(120deg,${esc(accent)}cc,rgba(20,14,10,.55)),url('${esc(a.banner)}')` : `background:linear-gradient(135deg,${esc(accent)}dd,#1c120c)`;
      const shots = (a.screenshots || []).map((s) => `<img class="detail-shot" src="${esc(s)}" alt="Captura">`).join('');
      const tags = (a.tags || []).map((t) => `<span class="pill">${esc(t)}</span>`).join('');
      const revs = (rev.items || []).map((r) => `<div class="review-item"><strong>${esc(r.author)}</strong> <span class="stars">${starsText(r.rating)}</span><div>${esc(r.comment || 'Sin comentario')}</div></div>`).join('');
      const addon = a.addon_name && Number(a.addon_price_cents) > 0 ? `<div class="addon-box"><p class="kicker">Módulo opcional</p><strong>${esc(a.addon_name)} · ${esc(a.addon_price_label)}</strong><p class="small muted">La app es gratis; el módulo se paga una sola vez.</p></div>` : '';
      $('#preview-body').innerHTML = `<div class="preview-note">👁️ Estás viendo una <strong>vista previa</strong>: los botones no compran ni modifican nada. Así aparece tu ficha para los usuarios en Forja.</div>
        <div class="detail-hero" style="${banner}">
          ${a.logo ? `<img class="hero-logo" src="${esc(a.logo)}" alt="">` : ''}
          <div><strong style="font-size:20px">${esc(a.name)}</strong><div class="small">por ${esc(a.developer)} · v${esc(a.version)} · ${esc(a.category_label || a.category)}</div></div>
        </div>
        <div class="hero-meta" style="margin-top:12px">${starsHtml(a)}${priceHtml(a)}${a.is_official ? '<span class="pill official">Oficial LuisTheKing</span>' : '<span class="pill">Comunidad</span>'}${(a.platforms || []).map((p) => `<span class="pill">${esc(p)}</span>`).join('')}</div>
        <p class="sub" style="margin-top:10px">${esc(a.summary || '')}</p>
        <p class="small" style="white-space:pre-wrap">${esc(a.description || '')}</p>
        ${tags ? `<div class="pills" style="margin-top:8px">${tags}</div>` : ''}
        ${shots ? `<div class="detail-shots">${shots}</div>` : ''}
        ${a.trailer_url ? `<p class="small" style="margin-top:8px"><a href="${esc(a.trailer_url)}" target="_blank" rel="noopener">▶ Ver video</a></p>` : ''}
        ${addon}
        <div class="form-actions" style="margin-top:14px;flex-wrap:wrap;gap:8px">
          <button type="button" class="btn primary" disabled>${isOwnApp(a) ? 'Descargar (vista previa)' : (Number(a.final_price_cents || 0) > 0 ? 'Comprar · ' + esc(a.price_label) : 'Obtener gratis') + ' (vista previa)'}</button>
          <button type="button" class="wish-btn" disabled>♡ Lista de deseos</button>
          <button type="button" class="btn secondary" disabled>Ver reseñas (${Number(a.reviews_count) || 0})</button>
        </div>
        <div class="card" style="margin-top:14px"><div class="card-head"><div><p class="kicker">Reseñas</p><h3>${Number(a.rating) || 0} ★ · ${Number(a.reviews_count) || 0} reseña(s)</h3></div></div>${revs || '<p class="small muted">Aún no hay reseñas. Los usuarios verán aquí las suyas.</p>'}</div>`;
    } catch (e) { $('#preview-body').innerHTML = `<div class="card muted">${esc(e.message || 'No se pudo cargar la vista previa.')}</div>`; }
  }
  async function openReviews(app) {
    const root = $('#modal-root');
    root.innerHTML = `<div class="modal-backdrop"><div class="modal-card"><div class="modal-head"><div><p class="kicker">Reseñas de la comunidad</p><h3>${esc(app.name)}</h3></div><button type="button" class="icon-btn" data-close-modal>✕</button></div><div id="reviews-body">Cargando reseñas…</div></div></div>`;
    root.querySelector('.modal-backdrop').addEventListener('mousedown', (e) => { if (e.target === e.currentTarget) closeModal(); });
    try {
      const data = await api(`/api/apps/${encodeURIComponent(app.slug)}/reviews`);
      const items = data.items || [];
      const body = $('#reviews-body');
      body.innerHTML = `<p class="small"><span class="stars">${starsText(data.rating || 0)}</span> ${Number(data.rating) || 0} / 5 · ${Number(data.reviews_count) || 0} reseña(s)</p>
        <div style="margin-top:10px">${items.length ? items.map((r) => `<div class="review-item"><strong>${esc(r.author)}</strong> <span class="stars">${starsText(r.rating)}</span><div>${esc(r.comment || 'Sin comentario')}</div><small>${esc(String(r.created_at || '').slice(0, 16).replace('T', ' '))}</small></div>`).join('') : '<p class="muted small">Aún no hay reseñas. ¡Sé el primero en opinar!</p>'}</div>
        <form id="review-form" class="review-form">
          <div class="grid2" style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
            <label class="field"><span>Tu nombre</span><input id="rev-author" maxlength="60" placeholder="Anónimo" value="${esc((state.account && state.account.account.name) || '')}"></label>
            <label class="field"><span>Estrellas</span><select id="rev-rating"><option value="5">★★★★★ 5</option><option value="4">★★★★☆ 4</option><option value="3">★★★☆☆ 3</option><option value="2">★★☆☆☆ 2</option><option value="1">★☆☆☆☆ 1</option></select></label>
          </div>
          <label class="field"><span>Comentario</span><textarea id="rev-comment" maxlength="500" placeholder="Qué te gustó o qué mejorarías…"></textarea></label>
          <div class="form-actions"><button type="submit" class="btn primary sm">Publicar reseña</button><span id="rev-status" class="small muted"></span></div>
        </form>`;
      $('#review-form').addEventListener('submit', async (ev) => {
        ev.preventDefault();
        try {
          await api(`/api/apps/${encodeURIComponent(app.slug)}/reviews`, { method: 'POST', body: { author: $('#rev-author').value.trim() || 'Anónimo', rating: Number($('#rev-rating').value), comment: $('#rev-comment').value.trim() } });
          toast('Reseña publicada. ¡Gracias!');
          await Promise.all([loadApps(), loadHome()]);
          if (state.view === 'desarrollador' && state.token) loadDeveloper();
          openReviews(app);
        } catch (e) { $('#rev-status').textContent = e.message || 'No se pudo publicar.'; }
      });
    } catch (e) { $('#reviews-body').textContent = e.message || 'No se pudieron cargar las reseñas.'; }
  }
  function closeModal() { $('#modal-root').innerHTML = ''; }
  /* ---------------- Modo desarrollador ---------------- */
  function commissionPctForNewApp() {
    const count = Number(state.devInfo?.stats?.apps_count) || 0;
    return Math.max(0.5, 5 - (count + 1));
  }
  function updateFeePreview() {
    const monetize = $('#pub-monetize') ? $('#pub-monetize').checked : true;
    const priceField = $('#pub-price-field'); if (priceField) priceField.hidden = !monetize;
    if (!monetize) {
      $('#fee-preview').textContent = 'App gratuita: comisión 0 % · Forja no cobra nada · Recibes $0 (app gratis)';
      const pc = $('#pub-commission'); if (pc) pc.textContent = '0 % · app gratis';
      return;
    }
    const pct = commissionPctForNewApp();
    const price = Math.max(0, Number($('#pub-price').value) || 0);
    const priceCents = Math.round(price * 100);
    const fee = Math.round(priceCents * pct / 100);
    $('#fee-preview').textContent = `Comisión Forja ${pct.toFixed(2).replace(/\.00$/, '')} %: ${money(fee)} · Recibes ${money(priceCents - fee)} por venta · Pago único para el usuario.`;
    const pc = $('#pub-commission'); if (pc) pc.textContent = `${pct.toFixed(2).replace(/\.00$/, '')} % (baja 1 % por cada app nueva, mínimo 0.5 %)`;
  }
  async function loadDeveloperInfo() {
    if (!state.token) { state.devInfo = null; updateFeePreview(); return; }
    try {
      state.devInfo = await api('/api/developer?token=' + encodeURIComponent(state.token));
    } catch (e) { state.devInfo = null; }
    updateFeePreview();
  }
  async function loadDeveloper() {
    const panel = $('#dev-panel'); const bar = $('#dev-account-bar');
    const acct = state.account && state.account.account;
    if (!state.token || !acct) {
      if (bar) bar.hidden = true;
      panel.innerHTML = `<div class="card muted">Inicia sesión con tu cuenta para ver tu modo desarrollador. <button type="button" class="btn primary sm" data-goto="cuenta" style="margin-left:8px">Ir a Mi cuenta</button></div>`;
      return;
    }
    if (!acct.developer_mode) {
      if (bar) bar.hidden = true;
      panel.innerHTML = `<div class="card muted"><p class="kicker">Modo desarrollador desactivado</p><p class="small">Tu cuenta (<strong>${esc(acct.email)}</strong>) todavía no está vinculada como desarrollador. Actívalo desde Mi cuenta para publicar apps y ver tus ventas, ingresos y estadísticas sin buscar tu nombre.</p><button type="button" class="btn primary sm" data-goto="cuenta">Activar en Mi cuenta</button></div>`;
      return;
    }
    if (bar) {
      bar.hidden = false;
      bar.innerHTML = `<div style="display:flex;gap:10px;align-items:center;justify-content:space-between;flex-wrap:wrap"><div><p class="kicker">Cuenta vinculada</p><strong>${esc(acct.developer_name)}</strong> <span class="muted small">· ${esc(acct.email)}</span>${acct.is_owner ? ' <span class="pill official">Dueño de Forja</span>' : ''}</div><span class="pill official">Solo tú ves estos datos</span></div>`;
    }
    panel.innerHTML = `<div class="card muted">Cargando panel…</div>`;
    try {
      const data = await api('/api/developer?token=' + encodeURIComponent(state.token));
      state.devInfo = data;
      const s = data.stats || {};
      const ach = (data.achievements || []).map((a) => `<div class="achievement ${a.unlocked ? 'unlocked' : ''}"><div class="ach-icon">${a.unlocked ? '🏆' : '🔒'}</div><div style="flex:1"><strong>${esc(a.name)}</strong><small>${esc(a.desc)} · ${Number(a.progress)}/${Number(a.goal)}</small><div class="bar" style="margin-top:5px;height:6px"><span style="width:${Math.min(100, Math.round((Number(a.progress) / Math.max(1, Number(a.goal))) * 100))}%"></span></div></div></div>`).join('');
      const apps = (data.apps || []).map((a) => {
        const sug = a.discount_suggestion;
        const sugHtml = sug ? `<span class="pill ${sug.active ? 'official' : 'discount'}">${sug.active ? 'Descuento activo ' + Number(sug.pct) + ' %' : 'Sugerencia: ' + Number(sug.pct) + ' % de descuento'}</span>` : '';
        return `<div class="dev-app">
          <div style="min-width:220px;flex:1"><strong>${esc(a.name)}</strong><small>v${esc(a.version)} · ${esc(a.original_price_label)}${a.discount_active ? ' → ' + esc(a.price_label) + ' (−' + Number(a.discount_pct_effective) + ' %)' : ''} · ${a.rating ? a.rating + '★ (' + a.reviews_count + ')' : 'Sin reseñas'} · Ventas: ${Number(a.sales_count) || 0} · ${esc(a.status)}</small><div class="pills" style="margin-top:5px">${sugHtml}${a.tags && a.tags.length ? a.tags.map((t) => `<span class="pill">${esc(t)}</span>`).join('') : ''}</div></div>
          <div class="pills" style="margin:0"><button type="button" class="btn primary sm" data-preview="${esc(a.slug)}">Vista previa</button><button type="button" class="btn secondary sm" data-edit-app="${esc(a.slug)}">Editar ficha</button><button type="button" class="btn secondary sm" data-reviews="${esc(a.slug)}">Reseñas</button></div>
        </div>`;
      }).join('');
      panel.innerHTML = `<div class="dev-stats">
          <div class="dev-stat"><span>Apps publicadas</span><strong>${Number(s.apps_count) || 0}</strong></div>
          <div class="dev-stat"><span>Comisión actual</span><strong>${Number(s.effective_commission_pct ?? 0)} %</strong></div>
          <div class="dev-stat"><span>Ventas</span><strong>${Number(s.sales_count) || 0}</strong></div>
          <div class="dev-stat"><span>Ingresos</span><strong>${money(s.gross_cents || 0)}</strong></div>
          <div class="dev-stat"><span>Reseñas recibidas</span><strong>${Number(s.reviews_count) || 0}</strong></div>
          <div class="dev-stat"><span>Valoración media</span><strong>${Number(s.rating) || 0} ★</strong></div>
        </div>
        <div class="card"><p class="kicker">Siguiente meta</p><p class="sub">${esc(s.next_step || 'Sigue creando apps para bajar tu comisión.')}</p><p class="small muted">Las apps gratuitas tienen 0 % de comisión. Solo se cobra comisión si decides lucrar con tu app. Este panel solo es visible para la cuenta vinculada.</p></div>
        <div class="card"><div class="card-head"><div><p class="kicker">Logros</p><h3>Tu progreso en Forja</h3></div></div><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:9px">${ach || '<p class="muted small">Aún sin logros.</p>'}</div></div>
        <div class="card"><div class="card-head"><div><p class="kicker">Tus apps</p><h3>Publicadas en la tienda</h3></div><span class="pill">${(data.apps || []).length}</span></div>${apps || '<p class="muted small">Todavía no tienes apps publicadas. Sube tu primera app en «Publicar app».</p>'}</div>`;
      updateFeePreview();
    } catch (e) { panel.innerHTML = `<div class="card muted">${esc(e.message || 'No se pudo cargar el panel.')}</div>`; }
  }
  function openEditApp(slug) {
    const app = ((state.devInfo && state.devInfo.apps) || []).find((x) => x.slug === slug);
    if (!app) return;
    const sug = app.discount_suggestion;
    const endVal = app.discount_ends_at ? String(app.discount_ends_at).slice(0, 16) : '';
    const root = $('#modal-root');
    root.innerHTML = `<div class="modal-backdrop"><div class="modal-card"><div class="modal-head"><div><p class="kicker">Personalizar app</p><h3>${esc(app.name)}</h3></div><button type="button" class="icon-btn" data-close-modal>✕</button></div>
      ${sug ? `<div class="card" style="margin-bottom:12px"><p class="kicker">Recomendación de Forja</p><p class="small">${esc(sug.text)}</p>${sug.active ? '' : `<button type="button" class="btn secondary sm" id="use-suggestion" data-pct="${Number(sug.pct)}">Usar sugerencia: ${Number(sug.pct)} % de descuento</button>`}</div>` : ''}
      <form id="edit-app-form" class="form-grid" novalidate>
        <label class="field span2"><span>Resumen corto</span><input id="edit-summary" maxlength="200" value="${esc(app.summary || '')}"></label>
        <label class="field span2"><span>Descripción</span><textarea id="edit-description" maxlength="1500">${esc(app.description || '')}</textarea></label>
        <label class="field"><span>Precio (MXN)</span><input id="edit-price" type="number" min="0" step="1" value="${Math.round(Number(app.price_cents || 0) / 100)}"></label>
        <label class="field"><span>Color de acento</span><input id="edit-accent" type="text" maxlength="7" value="${esc(app.accent || '#ea580c')}" placeholder="#ea580c"></label>
        <label class="field span2"><span>Banner (URL https:// o ruta local /...)</span><input id="edit-banner" maxlength="500" value="${esc(app.banner || '')}" placeholder="https://…/banner.jpg"></label>
        <label class="field"><span>Descuento (%)</span><input id="edit-discount" type="number" min="0" max="90" step="1" value="${Number(app.discount_pct) || 0}"></label>
        <label class="field"><span>Fin del descuento (opcional)</span><input id="edit-discount-end" type="datetime-local" value="${esc(endVal)}"></label>
        <label class="field span2"><span>Etiquetas (separadas por coma, máx. 8)</span><input id="edit-tags" maxlength="200" value="${esc((app.tags || []).join(', '))}"></label>
        <label class="field span2"><span>Capturas (una URL por línea, máx. 6)</span><textarea id="edit-shots" maxlength="1200" placeholder="https://…/captura1.png">${esc((app.screenshots || []).join('\n'))}</textarea></label>
        <label class="field span2"><span>Video (URL https://, opcional)</span><input id="edit-trailer" maxlength="500" value="${esc(app.trailer_url || '')}"></label>
        <div class="span2 form-actions"><button type="submit" class="btn primary" id="edit-save">Guardar cambios</button><span id="edit-status" class="small muted"></span></div>
      </form>
    </div></div>`;
    root.querySelector('.modal-backdrop').addEventListener('mousedown', (e) => { if (e.target === e.currentTarget) closeModal(); });
    $('#use-suggestion')?.addEventListener('click', (ev) => { $('#edit-discount').value = ev.currentTarget.dataset.pct; toast('Sugerencia aplicada; pulsa Guardar cambios.'); });
    $('#edit-app-form')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const btn = $('#edit-save'); btn.disabled = true; $('#edit-status').textContent = 'Guardando…';
      const body = {
        token: state.token,
        summary: $('#edit-summary').value.trim(), description: $('#edit-description').value.trim(),
        price_cents: Math.round((Number($('#edit-price').value) || 0) * 100),
        accent: $('#edit-accent').value.trim(), banner: $('#edit-banner').value.trim(),
        discount_pct: Number($('#edit-discount').value) || 0, discount_ends_at: $('#edit-discount-end').value || '',
        tags: $('#edit-tags').value, screenshots: $('#edit-shots').value.split(/\n+/).map((x) => x.trim()).filter(Boolean),
        trailer_url: $('#edit-trailer').value.trim(),
      };
      try {
        await api(`/api/developer/apps/${encodeURIComponent(slug)}`, { method: 'POST', body });
        toast('Ficha actualizada.');
        closeModal();
        await Promise.all([loadDeveloper(), loadHome(), loadApps(), refreshPack(), refreshMeta()]);
      } catch (e) { $('#edit-status').textContent = e.message || 'No se pudo guardar.'; btn.disabled = false; }
    });
  }
  /* ---------------- Publicar app ---------------- */
  function readFileBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || '').split(',').pop());
      reader.onerror = () => reject(new Error('No se pudo leer el archivo.'));
      reader.readAsDataURL(file);
    });
  }
  async function submitApp(ev) {
    ev.preventDefault();
    const btn = $('#pub-submit'); const status = $('#pub-status'); const out = $('#pub-result');
    const file = $('#pub-file').files && $('#pub-file').files[0];
    if (!file) { toast('Adjunta el archivo de tu app.', 'error'); return; }
    if (file.size > (state.meta.max_package_mb || 25) * 1024 * 1024) { toast(`El paquete supera ${state.meta.max_package_mb || 25} MB.`, 'error'); return; }
    const platforms = $$('#pub-platforms input:checked').map((x) => x.value);
    if (!platforms.length) { toast('Elige al menos una plataforma.', 'error'); return; }
    btn.disabled = true; status.textContent = 'Leyendo y analizando el paquete…'; out.hidden = true;
    try {
      const b64 = await readFileBase64(file);
      const monetize = $('#pub-monetize') ? $('#pub-monetize').checked : true;
      const payload = {
        name: $('#pub-name').value.trim(), developer: $('#pub-dev').value.trim(),
        token: (state.account && state.account.account.developer_mode) ? state.token : undefined,
        version: $('#pub-version').value.trim() || '0.1.0', summary: $('#pub-summary').value.trim(),
        description: $('#pub-desc').value.trim(), category: $('#pub-category').value,
        platforms, monetize, price_cents: monetize ? Math.round((Number($('#pub-price').value) || 0) * 100) : 0,
        package_name: file.name, package_base64: b64,
      };
      const res = await api('/api/submissions', { method: 'POST', body: payload });
      const scan = res.scan || {};
      out.hidden = false;
      out.className = `scan-result ${esc(scan.status || 'revisar')}`;
      const findings = (scan.findings || []).map((f) => `<li><strong>${esc(f.severity)}:</strong> ${esc(f.message)}</li>`).join('');
      const title = res.published ? '✅ App publicada en Forja' : res.status === 'rechazada' ? '⛔ Paquete rechazado por seguridad' : '⚠️ En revisión manual';
      const commTxt = res.price_cents > 0 ? `Comisión ${res.commission_pct}% = ${money(res.fee_cents)} · Recibes ${money(res.payout_cents)}` : 'App gratuita · comisión 0 % · Recibes $0';
      out.innerHTML = `<h4>${title}</h4><p class="small">Estado del análisis: <strong>${esc(scan.status || '—')}</strong> · Motor: ${esc(scan.engine || '—')} · SHA-256: <code>${esc(String(scan.sha256 || '').slice(0, 16))}…</code></p><p class="small">Precio ${money(res.price_cents)} · ${commTxt}.</p>${findings ? `<ul>${findings}</ul>` : '<p class="small">Sin hallazgos de riesgo en el análisis automático.</p>'}<p class="small muted">${esc(scan.note || '')}</p>`;
      status.textContent = '';
      toast(res.published ? '¡Tu app ya está publicada!' : res.status === 'rechazada' ? 'El paquete fue bloqueado.' : 'Tu app quedó en revisión.', res.status === 'rechazada' ? 'error' : 'ok');
      if (res.published) {
        $('#publish-form').reset();
        $('#pub-version').value = '0.1.0';
        updateFeePreview();
        await Promise.all([loadApps(), loadHome(), refreshMeta(), refreshPack()]);
      }
      await loadSubmissions();
    } catch (e) { status.textContent = ''; toast(e.message || 'No se pudo enviar la app.', 'error'); }
    finally { btn.disabled = false; }
  }
  async function systemAction(action, btn) {
    const source = btn.dataset.source || ''; const appId = btn.dataset.id || ''; const name = btn.dataset.name || '';
    if (!appId) return;
    if (action === 'uninstall' && !window.confirm(`¿Desinstalar ${name || appId} de tu sistema?`)) return;
    const original = btn.textContent;
    btn.disabled = true; btn.textContent = action === 'install' ? 'Instalando…' : 'Desinstalando…';
    try {
      const res = await api(`/api/system/${action}`, { method: 'POST', body: { source, app_id: appId, name } });
      toast(action === 'install' ? `${name || appId} instalada correctamente.` : `${name || appId} desinstalada.`);
      if (res && res.output) console.log(res.output);
      await loadApps();
    } catch (e) { toast(e.message || 'No se pudo completar la operación.', 'error'); btn.disabled = false; btn.textContent = original; }
  }
  async function openTerms() {
    const root = $('#modal-root');
    root.innerHTML = `<div class="modal-backdrop"><div class="modal-card"><div class="modal-head"><div><p class="kicker">Forja</p><h3>Términos y condiciones</h3></div><button type="button" class="icon-btn" data-close-modal>✕</button></div><pre id="terms-body" class="terms-pre">Cargando…</pre></div></div>`;
    root.querySelector('.modal-backdrop').addEventListener('mousedown', (e) => { if (e.target === e.currentTarget) closeModal(); });
    try { const res = await api('/api/terms'); $('#terms-body').textContent = res.text || 'Sin términos disponibles.'; }
    catch (e) { $('#terms-body').textContent = 'No se pudieron cargar los términos.'; }
  }
  async function refreshMeta() {
    state.meta = await api('/api/meta'); renderMeta();
  }
  async function init() {
    try {
      const [meta, pack, payStatus] = await Promise.all([api('/api/meta'), api('/api/pack'), api('/api/payments/status')]);
      state.meta = meta; state.pack = pack; state.payments = payStatus;
      renderMeta(); renderPack(); updateFeePreview();
      await loadAccount();
      updateNavForAccount(); await loadDeveloperInfo();
      await Promise.all([loadHome(), loadApps(), loadSubmissions()]);
    } catch (e) { toast(e.message || 'No se pudo abrir Forja.', 'error'); }
    $$('.nav-link').forEach((a) => a.addEventListener('click', (ev) => {
      ev.preventDefault(); switchView(a.dataset.nav); history.replaceState(null, '', `#${a.dataset.nav}`);
    }));
    const hash = (location.hash || '').replace('#', '');
    if (['inicio', 'catalogo', 'pack', 'cuenta', 'publicar', 'desarrollador'].includes(hash)) switchView(hash);
    let t = null;
    $('#search').addEventListener('input', () => { clearTimeout(t); t = setTimeout(loadApps, 200); });
    $('#filter-category').addEventListener('change', loadApps);
    $('#filter-platform').addEventListener('change', loadApps);
    $('#pub-price').addEventListener('input', updateFeePreview);
    $('#pub-monetize')?.addEventListener('change', updateFeePreview);
    $('#publish-form').addEventListener('submit', submitApp);
    $('#terms-btn')?.addEventListener('click', openTerms);
    $$('#source-tabs .source-btn').forEach((btn) => btn.addEventListener('click', () => {
      state.source = btn.dataset.source;
      $$('#source-tabs .source-btn').forEach((b) => b.classList.toggle('is-active', b === btn));
      $('#filter-category').hidden = state.source !== 'forja';
      $('#filter-platform').hidden = state.source !== 'forja';
      $('#search').placeholder = state.source === 'forja' ? 'Buscar app, desarrollador, categoría…' : (state.source === 'flatpak' ? 'Buscar en Flathub (ej. firefox, gimp, obs)…' : 'Buscar en tus apps instaladas…');
      loadApps();
    }));
    $('#refresh-system').addEventListener('click', () => {
      if (state.source === 'local') loadApps();
      else if (state.source === 'flatpak') {
        const params = new URLSearchParams({ source: 'flatpak', refresh: '1' });
        const q = $('#search').value.trim(); if (q) params.set('q', q);
        api(`/api/system?${params.toString()}`).then((data) => { state.systemData = data; renderSystemApps(data); }).catch((e) => toast(e.message || 'No se pudo recargar Flathub.', 'error'));
      }
    });
    document.addEventListener('click', async (ev) => {
      const close = ev.target.closest('[data-close-modal]');
      if (close) { closeModal(); return; }
      const goto = ev.target.closest('[data-goto]');
      if (goto) { ev.preventDefault(); const target = goto.dataset.goto; switchView(target); history.replaceState(null, '', `#${target}`); return; }
      const detail = ev.target.closest('[data-detail]');
      if (detail) { openAppDetail(detail.dataset.detail); return; }
      const buy = ev.target.closest('[data-buy]');
      if (buy) { await buyApp(buy.dataset.buy); return; }
      const addonBuy = ev.target.closest('[data-buy-addon]');
      if (addonBuy) { await buyAddon(addonBuy.dataset.buyAddon); return; }
      const prev = ev.target.closest('[data-preview]');
      if (prev) { openPreview(prev.dataset.preview); return; }
      const wish = ev.target.closest('[data-wish]');
      if (wish) { await toggleWish(wish.dataset.wish); return; }
      const rev = ev.target.closest('[data-reviews]');
      if (rev) { const app = appBySlug(rev.dataset.reviews) || { slug: rev.dataset.reviews, name: rev.dataset.reviews }; openReviews(app); return; }
      const edit = ev.target.closest('[data-edit-app]');
      if (edit) { openEditApp(edit.dataset.editApp); return; }
      const receiptBtn = ev.target.closest('[data-receipt]');
      if (receiptBtn) {
        try { showReceipt(JSON.parse(receiptBtn.dataset.receipt)); } catch (e) { toast('No se pudo abrir el comprobante.', 'error'); }
        return;
      }
      const inst = ev.target.closest('[data-sys-install]');
      if (inst) { await systemAction('install', inst); return; }
      const unin = ev.target.closest('[data-sys-uninstall]');
      if (unin) { await systemAction('uninstall', unin); return; }
    });
    document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') closeModal(); });
    if (window.matchMedia && window.matchMedia('(max-width: 620px)').matches) {
      $$('#pub-platforms input').forEach((c) => { if (['android', 'ios'].includes(c.value)) c.checked = true; });
    }
    if ('serviceWorker' in navigator) window.addEventListener('load', () => { navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {}); });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
