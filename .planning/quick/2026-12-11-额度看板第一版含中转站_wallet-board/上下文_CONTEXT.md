# 上下文

接续会话 `01a262e8-1bd9-7012-a397-3d44da642024`。仓库公开，开发在 `dev` 分支。

## 已拍板

- 本机看板看剩余，并估计还能用多久。不重做 CC Switch。
- 不使用 tienne、kungf 两个 macOS 项目的代码。
- 账密、Cookie、内网地址不进 Git，也不写进计划正文。
- 预充值的天数以本程序自己的余额快照为准。
- 中转站网页账号用 Windows DPAPI 加密，只留在本机用户目录。
- 界面是 WebView2 小窗口。网页登录用 Playwright 的 Chromium。

## 2026-12-11 按现有资源改范围

人列出的是：公司用量台、蚂蚁 Token Plan 规模版、b.ai、sssaicode、天翼云开通管理、claudeagent。随后补上 Grok，只要周额度。

公司那条内网页面标题是 Usage Desk，接口 `/api/snapshots` 已在查 MiniMax、智谱、火山、蚂蚁数科 Coding Plan。`/api/status` 不是 NewAPI。所以第一版不再写公司 NewAPI 的 `/api/user/self`，改为读用量台。用量台地址只放本机配置。

蚂蚁控制台 Token Plan（已用/总量/到期日）和用量台里的蚂蚁 Coding Plan 不是同一张卡。后者当时返回密钥无效。

天翼云和 claudeagent 是网页额度，走和 b.ai、sssaicode 相同的登录抓取。天翼云单位按页面上的百万 Tokens。有到期日的套餐，取「按下降的天数」和「距到期天数」里更短的一个。

## Grok

登录 [grok.com/dashboard](https://grok.com/dashboard)。官方说明这一页有周额度用了多少、下次重置，旁边还有预充值余额。看板只取周额度。预充值余额、按月账单、API 的每分钟限速都不进卡片。账密和其它网页账号一样加密留在本机。

## 仍不做

托盘、供应商切换。智谱、火山、MiniMax 只通过用量台显示，不另做网页登录。Grok 不显示周额度以外的数字。
