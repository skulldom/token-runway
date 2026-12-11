# token-runway
本机 AI 额度看板：看剩余，并按最近几天用量估计还能用多久。

第一版计划：[额度看板第一版含中转站](.planning/quick/2026-12-11-额度看板第一版含中转站_wallet-board/执行计划_PLAN.md)。网页账密和令牌加密存在本机用户目录，不进这个仓库。

二期计划：[各家最新模型变更提示](.planning/quick/2026-12-11-各家最新模型变更提示_model-watch/执行计划_PLAN.md)。低频查看模型名单，有新增或下架时提示。

## 运行

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium   # 第一次运行前装一次浏览器
python -m token_runway
```

也可以直接双击 `run.pyw`，这样不会显示命令行窗口。

## 第一次使用

1. 在「公司用量台」右边填入用量台地址，点保存。
2. 在每个网页账号的卡片上点「填写账号」，填好后点「保存并登录」。这时会弹出一个浏览器窗口，有验证码或二次验证就在这个窗口里完成。
3. 需要走代理才能打开这些网站时，在 `%USERPROFILE%\.token-runway\config.json` 里把 `browser_proxy` 填成代理地址。

之后看板每 15 分钟自己读一次，不会再次提交密码，除非登录状态失效。

## 数据放在哪里

都在 `%USERPROFILE%\.token-runway\` 下，不进仓库：

- `user-data\secrets.dpapi`：网页账号、密码、登录状态和用量台地址。用 Windows 当前用户的数据保护（DPAPI）加密，换一台电脑或换一个 Windows 用户都解不开。
- `user-data\snapshots.db`：每次读到的剩余额度，用来估算还能用几天，只保留 8 天。
- `logs\token-runway.log`：运行日志，不记录密码。

## 测试

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

测试全部用假的网站和假的用量台，不需要真实账号。`tests\test_browser_fake_site.py` 和 `tests\test_ui.py` 会打开本机的 Chromium，其中两条用例会短暂弹出浏览器窗口。
