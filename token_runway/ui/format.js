/* 画卡片用的小工具：文字转义、数字和时间的人话写法、每张卡的 HTML。 */
(function () {
  'use strict';
  const tr = (window.tokenRunway = window.tokenRunway || {});

  const STATE = {
    pending: '等待读取', need_credentials: '未配置', waiting_login: '登录中', session_expired: '登录已失效',
    need_verification: '等待验证', login_failed: '登录没成功', not_found: '没读到剩余额度', error: '读取失败',
  };
  const LEVEL = { ok: '正常', warn: '偏紧', danger: '告急' };
  const BASIS = { consumption: '按消耗', expiry: '按到期', reset: '按重置' };
  const ICON = {
    none: '<svg viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="4" fill="none" stroke="currentColor"/></svg>',
    ok: '<svg viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="5" fill="currentColor"/></svg>',
    warn: '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M6 1 11.3 10.6H.7Z" fill="currentColor"/></svg>',
    danger: '<svg viewBox="0 0 12 12" aria-hidden="true"><rect x="1" y="1" width="10" height="10" rx="2" fill="currentColor"/></svg>',
  };
  const SOURCE = { json_paths: '指定字段', '页面元素': '页面元素', '页面文字': '页面文字' };
  const FAILED = ['session_expired', 'need_verification', 'login_failed', 'not_found', 'error'];
  const CAN_LOGIN = ['need_credentials', 'session_expired', 'need_verification', 'login_failed'];

  const esc = (value) => String(value == null ? '' : value).replace(/[&<>"']/g, (ch) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  const num = (value) => (value == null ? '—' : Number(value).toLocaleString('zh-CN', { maximumFractionDigits: 2 }));
  const clock = (iso) => (iso ? new Date(iso).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }) : '');
  tr.fmt = { esc, num, clock };

  // 距某个时间还有多久。窗口每 30 秒重算一次，所以不依赖看板刷新。
  function countdown(iso) {
    if (!iso) return '';
    const left = new Date(iso).getTime() - Date.now();
    if (!(left > 0)) return '即将重置';
    const hours = Math.floor(left / 3600000);
    if (hours >= 24) return `${Math.floor(hours / 24)} 天 ${hours % 24} 小时后重置`;
    if (hours >= 1) return `${hours} 小时 ${Math.floor((left % 3600000) / 60000)} 分后重置`;
    return `${Math.max(1, Math.floor(left / 60000))} 分钟后重置`;
  }
  tr.countdown = countdown;

  // 天数的人话写法：不到一天说小时，100 天以上只说「100 天以上」
  function span(days) {
    if (days == null) return null;
    if (days >= 100) return { value: '100+', unit: '天' };
    if (days >= 10) return { value: String(Math.round(days)), unit: '天' };
    if (days >= 1) return { value: days.toFixed(1), unit: '天' };
    return { value: String(Math.max(0, Math.round(days * 24))), unit: '小时' };
  }

  function meter(ratio) {
    if (ratio == null || !Number.isFinite(ratio)) return '';
    const width = (Math.max(0, Math.min(1, ratio)) * 100).toFixed(1);
    return `<div class="meter" aria-hidden="true"><span class="meter-fill" style="width:${width}%"></span>`
      + '<i></i><i></i><i></i></div>';
  }

  function toneOf(card) {
    if (card.status === 'ok') return card.level === 'none' ? 'none' : card.level;
    return FAILED.includes(card.status) ? 'danger' : 'none';
  }

  function stateTag(card) {
    const tone = toneOf(card);
    const label = card.status === 'ok' ? (LEVEL[card.level] || '') : (STATE[card.status] || card.status);
    return `<span class="state" data-tone="${tone}">${ICON[tone]}${esc(label)}</span>`;
  }

  // 还能用多久，以及这个数字是按什么算出来的
  function runway(card) {
    const part = span(card.days);
    const notes = [];
    if (card.used != null && card.total != null) notes.push(`已用 ${num(card.used)} / 共 ${num(card.total)}`);
    else if (card.daily_drop != null) notes.push(`近 7 天每天降 ${num(card.daily_drop)}`);
    if (card.points_per_usd > 0 && card.unit === '积分' && card.remaining != null) {
      notes.push(`约 ${(card.remaining / card.points_per_usd).toFixed(2)} 美元`);  // 比如 b.ai：100 万积分 = 1 美元
    }
    if (card.basis === 'expiry') notes.push(`到期日 ${card.expires_at.slice(0, 10)}`);
    else if (card.basis === 'reset') {
      if (card.exhaust_before_reset === true) notes.push('按本周用量，重置前会用完');
      else if (card.exhaust_before_reset === false) notes.push('按本周用量，重置前用不完');
      else notes.push(card.note);
    } else if (card.basis !== 'consumption') notes.push(card.note);
    let line = '';
    if (part) {
      const verb = card.basis === 'reset' ? '后重置' : '还能用';
      const basis = BASIS[card.basis] ? `<span class="basis">${BASIS[card.basis]}</span>` : '';
      line = `<div class="runway"><b>${part.value}</b><span>${part.unit}${verb}</span>${basis}</div>`;
    }
    return `${line}<p class="note">${esc(notes.join(' · '))}</p>`;
  }

  function walletActions(card, formOpen) {
    if (formOpen) {
      return `<form class="form" data-wallet="${esc(card.id)}">
        <input name="username" placeholder="账号（邮箱或手机号）" autocomplete="off" required>
        <input name="password" type="password" placeholder="密码" autocomplete="off" required>
        <div class="row"><button class="btn primary" type="submit">保存并登录</button>
        <button class="btn" type="button" data-action="close-form">取消</button></div>
        <p class="hint">会弹出浏览器窗口完成登录。账号和密码加密后只保存在这台电脑的当前用户下。用 Google 等第三方账号授权登录的网站，不用填这里，点「取消」后用「用浏览器登录」。</p>
      </form>`;
    }
    const buttons = [];
    if (card.status === 'need_credentials') {
      // 两种登录方式：填账号密码让程序自动登录；或者直接用浏览器登录（适合用 Google 等第三方账号授权的网站）
      buttons.push('<button class="btn primary" type="button" data-action="open-form">填写账号</button>');
      buttons.push('<button class="btn" type="button" data-action="login">用浏览器登录</button>');
    } else if (CAN_LOGIN.includes(card.status)) {
      buttons.push(`<button class="btn primary" type="button" data-action="login">${card.has_credentials ? '登录' : '用浏览器登录'}</button>`);
    }
    return buttons.length ? `<div class="row">${buttons.join('')}</div>` : '';
  }

  function walletCard(card, formOpen) {
    const hasReading = card.remaining != null;
    const ratio = card.total && hasReading ? card.remaining / card.total : null;
    const meta = card.status === 'ok'
      ? `${SOURCE[card.source] || '登录后的接口'} · ${clock(card.updated_at)} 更新`
      : (hasReading ? `这是上次读到的数字（${clock(card.updated_at)}）` : '');
    const clear = (card.has_credentials || card.has_session) && card.status !== 'waiting_login'
      ? `<button class="link" type="button" data-action="forget">${card.has_credentials ? '清除账号' : '清除登录状态'}</button>`
      : '';
    const footer = meta || clear ? `<p class="meta"><span>${esc(meta)}</span>${clear}</p>` : '';
    return `<article class="card" data-key="${esc(card.id)}" data-level="${card.level}">
      <div class="card-top"><span class="card-title">${esc(card.title)}</span>${stateTag(card)}</div>
      ${hasReading ? `<div class="value"><span class="value-label">${card.weekly ? '本周剩' : '剩'}</span><b>${num(card.remaining)}</b>`
        + `<span class="unit">${esc(card.unit)}</span>${ratio != null ? `<span class="value-share">剩 ${Math.round(ratio * 1000) / 10}%</span>` : ''}</div>${meter(ratio)}${runway(card)}` : ''}
      ${card.status !== 'ok' ? `<p class="notice">${esc(card.message)}</p>` : ''}
      ${tr.modelsBlock(card.models)}
      ${walletActions(card, formOpen)}
      <p class="error" role="alert" hidden></p>
      ${footer}
    </article>`;
  }

  function providerCard(provider) {
    const tone = provider.ok ? (provider.level === 'none' ? 'none' : provider.level) : 'danger';
    const label = provider.ok ? (LEVEL[provider.level] || '') : '读取失败';
    const windows = provider.windows.map((win) => `<div class="window" data-tone="${win.level === 'none' ? 'none' : win.level}">
      <span class="window-label">${esc(win.label)}</span>
      <span class="window-share">${win.ratio == null ? '—' : `剩 ${Math.round(win.ratio * 100)}%`}</span>
      ${meter(win.ratio)}
      <span class="window-meta">${esc(win.used != null && win.total ? `已用 ${num(win.used)} / 共 ${num(win.total)}` : '')}</span>
      <span class="window-meta" data-reset-at="${esc(win.reset_at)}">${esc(countdown(win.reset_at))}</span>
    </div>`).join('');
    return `<article class="card" data-key="${esc(provider.key)}" data-level="${provider.level}">
      <div class="card-top"><span class="card-title">${esc(provider.name)}</span>
      <span class="state" data-tone="${tone}">${ICON[tone]}${esc(label)}</span></div>
      ${provider.ok ? '' : `<p class="notice">${esc(provider.error || '用量台没有返回这一家的数据')}</p>`}
      ${windows}${tr.modelsBlock(provider.models)}</article>`;
  }

  function deskPlaceholder(message) {
    return `<div class="card empty" data-key="__desk_empty"><p class="notice">${esc(message)}</p></div>`;
  }

  tr.walletCard = walletCard;
  tr.providerCard = providerCard;
  tr.deskPlaceholder = deskPlaceholder;
}());
