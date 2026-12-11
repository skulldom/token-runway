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

## 模型名单（二期）

看板会记录每家现在有哪些模型，名单有新增或下架时提示一次。

- 默认每天查一次，不和 15 分钟的余额刷新一起做。打开看板时，距上次查询不到一天就直接用上次的名单。
- 第一次读到只记录当前的模型，不会把它们全部报成新增。
- 之后多出来的算新增，消失的算下架，两者分开写。某一次没读到名单时保留上一份，不报下架。
- 有变化时，那张卡上会写明「新增几个模型：名字」并列出名单，同时发一条 Windows 通知。点通知会回到看板。同一次变化只通知一次。
- 用量台的快照里如果没有模型名单，那四张卡会写「用量台没给模型」。

模型名单默认从登录后的那个页面读取。某个网站读不到时，在 `%USERPROFILE%\.token-runway\config.json` 里给对应的网站加上 `models_url`（放模型名单的页面地址）。还可以用 `models_json_path`（接口返回里名单的位置）或 `models_selector`（页面上放名单的元素）指定从哪里读。

## 数据放在哪里

都在 `%USERPROFILE%\.token-runway\` 下，不进仓库：

- `user-data\secrets.dpapi`：网页账号、密码、登录状态和用量台地址。用 Windows 当前用户的数据保护（DPAPI）加密，换一台电脑或换一个 Windows 用户都解不开。
- `user-data\snapshots.db`：每次读到的剩余额度，用来估算还能用几天，只保留 8 天。
- `user-data\models.json`：每家上次看到的模型名单，以及还没提示过的变化。
- `logs\token-runway.log`：运行日志，不记录密码。

## 测试

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

测试全部用假的网站和假的用量台，不需要真实账号。`tests\test_browser_fake_site.py` 和 `tests\test_ui.py` 会打开本机的 Chromium，其中两条用例会短暂弹出浏览器窗口。
