# token-runway

本机 AI 额度看板：把公司用量台和几家 AI 中转站的剩余额度放在一起看，并按最近几天的用量估计还能用多久。同时记录每家现在有哪些模型，名单有新增或下架时提示一次。

- [额度看板第一版含中转站](.planning/quick/2026-12-11-额度看板第一版含中转站_wallet-board/执行计划_PLAN.md)
- [各家最新模型变更提示](.planning/quick/2026-12-11-各家最新模型变更提示_model-watch/执行计划_PLAN.md)

账号、密码、登录状态和用量台地址都只存在本机用户目录下，不进这个仓库。

## 安装和运行

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium   # 第一次运行前装一次浏览器
python -m token_runway
```

也可以直接双击 `run.pyw`，这样不显示命令行窗口。关掉看板窗口，程序就结束了。

需要 Windows 10 或 11（用到系统自带的 WebView2 显示界面）。

## 第一次使用

1. **填用量台地址**（可选）。在「公司用量台」右边填入用量台地址，点保存。用量台要现查各家才返回，可能要等十几秒。
2. **登录网站**。在网页账号的卡片上，用下面两种方式之一：
   - 点「填写账号」，填好后点「保存并登录」。程序会自动填写账号密码并提交。
   - 点「用浏览器登录」。不填账号密码，在弹出的窗口里自己登录。适合用 Google 等第三方账号授权的网站。登录成功后只保存登录状态，不保存密码。

登录窗口用的是本机安装的 Chrome，配一个看板专用的配置。在这个窗口里各做一次下面的操作，以后每次登录都能接着用：

- 登录 Google 账号并打开密码同步，之后密码能自动填充；
- 装上二次验证器插件。

它和平时的 Chrome 互不影响，不需要退出平时的 Chrome。登录窗口一次只能开一个：一个网站登录完、窗口关掉之后，才能登录下一个。

之后看板每 15 分钟自己读一次余额，不会再次提交密码，除非登录状态失效。

## 余额

| 卡片 | 读什么 | 怎么读 |
|---|---|---|
| 公司用量台 | MiniMax、智谱、火山方舟、蚂蚁数科各自的时间窗口 | 用量台的 `/api/snapshots` 接口 |
| b.ai、sssaicode、claudeagent | 剩余额度 | 登录后，用保存的登录状态打开网页读取 |
| 蚂蚁 Token Plan | 已用、总量、剩余、到期日 | 登录后读取 |
| 天翼云 | 已用和总量 | 登录后读取 |
| Grok | 本周额度还剩百分之几 | 装了 Grok Build 就不需要登录，见下面的「Grok」 |

- **天数怎么算**：预充值的网站（b.ai、sssaicode、claudeagent）按近 7 天的余额下降估算还能用几天，充值不算消耗。有到期日的（蚂蚁 Token Plan），「按消耗还能用几天」和「距到期几天」取较短的一个。
- **快照不足 24 小时**：只显示剩余，天数处写「还没有够用的消耗记录」。
- **读不到时**：卡片会写明原因，并继续显示上一次读到的数字。某一家读不到不影响其它卡片。
- **用量台里的某一家不想看**：写进配置的 `desk_hidden`，比如 `["ant"]`。

## 模型名单

看板记录每家现在有哪些模型。名单里有新增或下架时，那张卡上写明「新增几个模型：名字」并列出名单，同时发一条 Windows 通知。点通知会回到看板。同一次变化只通知一次。

- 默认每天查一次，不和 15 分钟的余额刷新一起做。打开看板时，距上次查询不到一天就直接用上次的名单。
- 第一次读到只记录当前的模型，不会把它们都报成新增。
- 之后多出来的算新增，消失的算下架，两者分开写。某一次没读到名单时保留上一份，不报下架，卡片上写明这次没读到。
- 用量台的快照里如果没有模型名单，那几张卡会写「用量台没给模型」。

模型名单按下面的顺序取，前面的取到了就不用后面的：

1. **用接口密钥向网站查询**（默认开启）。程序到本机 CC Switch 的配置里找到这一家的接口地址和密钥，向网站查询它当前提供的全部模型。密钥只在内存里用一下，不写日志，也不存进看板的任何文件。
2. **Grok**：用本机 Grok Build 留下的登录信息查询，见下面的「Grok」。
3. **用保存的登录状态打开网页读取**。前两种都取不到时才用。默认打开登录后的那个页面；某个网站读不到时，在配置里给它加上 `models_url`（放模型名单的页面地址）。也可以用 `models_json_path`（接口返回里名单的位置）或 `models_selector`（页面上放名单的元素）指定从哪里读。

不想用 CC Switch 或本机 Grok 的登录信息时，在配置里把 `use_ccswitch` 或 `use_grok_login` 设为 `false`。

## Grok

装了 Grok Build（`grok` 命令行工具）并且登录过的话，Grok 这张卡不需要网页登录：

- **本周额度**：看板在后台的一个隐藏终端里启动一次 Grok Build，读它界面上的「Weekly limit left」。屏幕上不会出现窗口，也不会影响正在使用的 Grok Build 会话。读到的结果用一个小时，不会每次刷新都启动。
- **模型名单**：用 Grok Build 留在 `~/.grok/auth.json` 里的登录信息查询。

两点限制：

- 这种方式只能读到「本周还剩百分之几」，读不到下次重置的时间。需要重置时间的话，点「用浏览器登录」在网页上读取。做过网页登录后，看板会优先用网页的方式。
- Grok Build 的登录信息由它自己续期，你正常使用时一直是有效的。连续约 6 小时没用 Grok Build，这份登录信息会过期，Grok 卡片会写明没读到模型；下次用 Grok Build 后，看板会自己恢复。看板不会替它续期。

第一次读取时，Grok Build 会问「是否信任这个目录」。看板用的是它自己的一个空目录（`.token-runway\user-data\grok-cli`），并会替你回答「信任」，以后不再问。

## 配置

看板第一次启动时，会在 `%USERPROFILE%\.token-runway\config.json` 生成配置。仓库里的 `config.example.json` 是示例。

常用的设置项：

| 设置项 | 作用 |
|---|---|
| `refresh_minutes` | 余额多久读一次，默认 15 分钟 |
| `verification_wait_minutes` | 登录窗口里等人完成登录或验证的时间，默认 30 分钟 |
| `browser_proxy` | 浏览器访问网站要走的代理。系统代理已经开启时不用填 |
| `desk_hidden` | 用量台里不显示的那几家 |
| `use_ccswitch`、`use_grok_login` | 是否用本机 CC Switch 和 Grok Build 的登录信息查模型名单 |
| `ccswitch_db` | CC Switch 数据库的位置，留空用默认位置 |
| `wallets` 里每个网站的 `needs_window` | 这个网站会拦后台浏览器时打开。改用放在屏幕外的带窗口浏览器读取，任务栏上会短暂多出一个浏览器图标 |
| `wallets` 里每个网站的 `drop_verification_cookies` | 每次读取时不带旧的人机验证结果。保存下来的验证结果和当时的浏览器绑定，带着它反而通不过 |

每个网站还可以设置 `api_host`（在 CC Switch 里按这个域名找密钥）、`login_url`（登录后打开的页面）、`models_url`，以及余额的精确位置 `json_paths`、`dom_selectors`。写法见 `config.example.json`。

## 数据放在哪里

都在 `%USERPROFILE%\.token-runway\` 下，不进仓库：

- `config.json`：配置。
- `user-data\secrets.dpapi`：网页账号、密码、登录状态和用量台地址。用 Windows 当前用户的数据保护（DPAPI）加密，换一台电脑或换一个 Windows 用户都解不开。
- `user-data\snapshots.db`：每次读到的剩余额度，用来估算还能用几天，只保留 8 天。
- `user-data\models.json`：每家上次看到的模型名单，以及还没提示过的变化。
- `user-data\browser-profile`：登录窗口专用的 Chrome 配置。里面的登录状态和插件会一直保留。
- `user-data\grok-cli`：读取 Grok 本周额度时启动 Grok Build 用的空目录。
- `logs\token-runway.log`：运行日志。不记录密码、密钥和 Cookie。

清除某个网站的账号：点那张卡右下角的「清除账号」。它会删掉这个网站保存的账号、密码、登录状态、消耗记录和模型名单。

## 测试

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

测试全部用假的网站和假的用量台，不需要真实账号，也不会读本机真实的 CC Switch 或 Grok 登录信息。`tests\test_browser_fake_site.py` 和 `tests\test_ui.py` 会打开本机的 Chromium，其中几条用例会短暂弹出浏览器窗口。

`tests\test_browser_fake_site.py` 里有两条会弹出登录窗口的用例，在机器很忙的时候偶尔会失败，单独重跑可以通过。
