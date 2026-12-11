/* 额度看板界面：向程序要状态、画卡片、处理按钮和表单。 */
(function () {
  'use strict';
  const tr = window.tokenRunway;
  const { clock } = tr.fmt;
  const rendered = new Map();   // 卡片 id → 上次画的内容。内容没变就不重画，正在填的表单不会被清掉
  const openForms = new Set();  // 展开了填写表单的钱包
  let current = null;

  // 调程序里的方法。程序没连上或出错时，统一返回 { ok: false, error }
  function call(name, ...args) {
    const bridge = window.pywebview && window.pywebview.api;
    if (!bridge) return Promise.resolve({ ok: false, error: '界面还没连上程序，请用启动脚本打开看板。' });
    return bridge[name](...args).catch((error) => ({ ok: false, error: `这个操作没有完成：${error}` }));
  }

  function showError(key, message) {
    const target = document.querySelector(`[data-key="${CSS.escape(key)}"] .error`);
    if (target) {
      target.textContent = message;
      target.hidden = false;
    }
  }

  // 按 id 逐张更新：内容变了的卡重画，没变的保留，已经不存在的移除
  function draw(container, items, build, extra) {
    const keep = new Set();
    items.forEach((item) => {
      const key = item.id || item.key;
      keep.add(key);
      const signature = JSON.stringify([item, extra ? extra(key) : null]);
      const old = container.querySelector(`[data-key="${CSS.escape(key)}"]`);
      if (rendered.get(key) === signature && old) return;
      rendered.set(key, signature);
      const wrap = document.createElement('div');
      wrap.innerHTML = build(item, extra ? extra(key) : undefined).trim();
      if (old) old.replaceWith(wrap.firstElementChild);
      else container.appendChild(wrap.firstElementChild);
    });
    Array.from(container.children).forEach((node) => {
      if (!keep.has(node.dataset.key)) {
        node.remove();
        rendered.delete(node.dataset.key);
      }
    });
  }

  function updateCountdowns() {
    document.querySelectorAll('[data-reset-at]').forEach((node) => {
      node.textContent = tr.countdown(node.dataset.resetAt);
    });
  }

  function update(state) {
    if (!state || !state.wallets) return;
    current = state;
    document.getElementById('refresh-btn').disabled = Boolean(state.refreshing);
    document.getElementById('refresh-line').textContent = state.last_refresh_at
      ? `${clock(state.last_refresh_at)} 更新 · 下次 ${clock(state.next_refresh_at)}${state.refreshing ? '（正在读取）' : ''}`
      : '正在读取第一轮数据';
    document.querySelector('#desk-form input').placeholder = state.desk_configured
      ? '用量台地址已保存，可以更换' : '公司用量台地址';
    const deskItems = state.providers.length ? state.providers
      : [{ key: '__desk_empty', message: state.desk_error || (state.refreshing ? '正在读取用量台…' : '用量台没有返回数据') }];
    draw(document.getElementById('desk'), deskItems,
      (item) => (item.windows ? tr.providerCard(item) : tr.deskPlaceholder(item.message)));
    const walletSection = document.getElementById('wallet-title').closest('section');
    const toggle = document.getElementById('hide-wallets');
    walletSection.classList.toggle('collapsed', Boolean(state.hide_wallets));
    toggle.checked = Boolean(state.hide_wallets);
    const grid = document.getElementById('wallets');
    if (state.hide_wallets) {  // 收起来：把卡片从页面上拿掉，并忘掉它们的记录，展开时会重新画
      grid.innerHTML = '';
      state.wallets.forEach((card) => rendered.delete(card.id));
    } else {
      draw(grid, state.wallets, tr.walletCard, (key) => openForms.has(key));
    }
    updateCountdowns();
  }
  tr.update = update;

  function repaint() {
    if (current) update(current);
  }

  function focusForm(key) {
    const input = document.querySelector(`[data-key="${CSS.escape(key)}"] input[name="username"]`);
    if (input) input.focus();
  }

  document.getElementById('hide-wallets').addEventListener('change', async (event) => {
    // 隐藏中转站：只收起这一块，后台照常读取，数据都留着；取消勾选就展开
    const result = await call('set_hide_wallets', event.target.checked);
    if (!result.ok) showError('__desk_empty', result.error);
  });

  document.addEventListener('click', (event) => {
    const button = event.target.closest('[data-action]');
    if (!button) return;
    const action = button.dataset.action;
    const card = button.closest('[data-key]');
    const key = card ? card.dataset.key : '';
    if (action === 'refresh') {
      call('refresh_now');
    } else if (action === 'open-form') {
      openForms.add(key);
      repaint();
      focusForm(key);
    } else if (action === 'close-form') {
      openForms.delete(key);
      repaint();
    } else if (action === 'login') {
      call('start_login', key).then((result) => { if (!result.ok) showError(key, result.error); });
    } else if (action === 'forget' && window.confirm('清除这个网站的账号、密码、登录态和消耗记录？')) {
      openForms.delete(key);
      call('forget', key).then((result) => { if (!result.ok) showError(key, result.error); });
    }
  });

  document.addEventListener('submit', async (event) => {
    const form = event.target;
    event.preventDefault();
    if (form.id === 'desk-form') {
      const result = await call('set_desk_url', form.elements.url.value);
      if (result.ok) {
        form.elements.url.value = '';
        document.getElementById('desk-error').hidden = true;
      } else {
        const target = document.getElementById('desk-error');
        target.textContent = result.error;
        target.hidden = false;
      }
      return;
    }
    const key = form.dataset.wallet;
    const result = await call('save_and_login', key, form.elements.username.value.trim(), form.elements.password.value);
    form.elements.password.value = '';  // 密码交出去后马上从界面清掉
    if (result.ok) {
      openForms.delete(key);
      repaint();
    } else {
      showError(key, result.error);
    }
  });

  async function init() {
    update(await call('get_state'));
  }
  // 每 30 秒做两件事：重算倒计时；再向程序取一次状态（推送万一没送到，这里能补上）
  setInterval(() => {
    if (!current) return;
    updateCountdowns();
    call('get_state').then(update);
  }, 30000);
  if (window.pywebview) init();
  else window.addEventListener('pywebviewready', init);
}());
