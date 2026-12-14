/* 卡片上的模型名单：默认收起，点开看完整名单。有新增或下架时在标题里写出来，但也收着，点开才看名单。 */
(function () {
  'use strict';
  const tr = window.tokenRunway;
  const { esc } = tr.fmt;

  function modelsBlock(info) {
    if (!info || info.state === 'no_session') return '';  // 还没登录的卡已经在别处说明了，这里不重复
    if (!info.names.length) {
      return info.message ? `<p class="models">${esc(info.message)}</p>` : '';
    }
    const date = info.checked_at ? info.checked_at.slice(5, 10) : '';
    const changes = [
      info.added.length ? `<span class="added">新增 ${info.added.length} 个模型：${esc(info.added.join('、'))}</span>` : '',
      info.removed.length ? `<span class="removed">下架 ${info.removed.length} 个模型：${esc(info.removed.join('、'))}</span>` : '',
    ].filter(Boolean).join('；');
    // 这次没读到名单（没登录之外的原因）：先写明原因，上次的变化和名单放在下面
    const unread = ['failed', 'not_found', 'not_provided'].includes(info.state);
    let title = changes;
    if (unread) title = `${info.message || '这次没读到模型'}，先显示上次的名单（查于 ${date}）`;
    if (!title && info.baseline) title = `已记录当前模型（${info.names.length} 个）`;
    if (!title) title = `模型名单（${info.names.length} 个），查于 ${date}`;
    const names = info.names.map((name) => `<li>${esc(name)}</li>`).join('');
    const detail = changes && !title.includes(changes) ? `<p class="change">${changes}</p>` : '';
    return `<details class="models"><summary>${title}</summary>${detail}<ul>${names}</ul></details>`;
  }

  tr.modelsBlock = modelsBlock;
}());
