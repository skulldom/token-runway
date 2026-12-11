# 上下文

接续会话 `01a262e8-1bd9-7012-a397-3d44da642024`。仓库公开，当时只有 README 和 MIT 许可证。开发在 `dev` 分支。

## 已拍板

- 本机看板：剩余多少，按近期余额下降估计还能用多久。不重做 CC Switch。
- 不使用 tienne、kungf 两个 macOS 项目的代码。
- 公开仓库。账密、令牌、Cookie、办公室地址、用户 ID 不进 Git，也不写进计划正文。
- 天数以本程序自己的余额快照为准。不用 CC Switch 的标价美元去除站点余额。
- 第一版包含中转站 b.ai、sssaicode.com，以及公司 NewAPI、Grok。
- 2026-12-11：中转站由人提供网页账号和密码。密码只作本机用户数据，用 Windows DPAPI 加密。程序登录网站抓取剩余额度。
- 界面是 WebView2 小窗口（pywebview）。抓取用 Playwright 的 Chromium，因为 sssaicode 对普通 HTTP 会返回拦截页。
- 本机 Python 3.12.7，WebView2 已安装。

## 审核时改掉的三点

- 中转站不能再配 API Key 或 dashboard token。那和「用网页账密抓取」不一致。b.ai 的公开余额接口只在登录后的页面自己请求到时拿来读数。
- 示例配置里不能留密码字段，哪怕是空的。空字段容易被填上后误提交。
- 「这一版不做登录」只适用于供应商切换。中转站控制台登录要做，并且 15 分钟刷新复用 Cookie，不每次提交密码。

## 本机卡片和钱包

b.ai、sssaicode、公司额度在多个 CLI 里各配过一次。看板记的是网站账号，不改 CC Switch 的切换和代理。
