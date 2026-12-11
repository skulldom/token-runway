# 执行计划：本机额度看板第一版

打开一个 Windows 小窗口，把现在这几笔额度放在一起看：还剩多少，以及按近几天的实际下降还能撑几天。有到期日或重置时间的，用那个时间和下降天数里更短的一个。不做供应商切换，不重做 CC Switch，也不重做公司已经在跑的用量台。

Grok 只看周额度。智谱、火山、MiniMax 不单独做网页登录，它们已经在用量台里。

不改、不合并 [tienne/tokenRunway](https://github.com/tienne/tokenRunway) 和 [kungf/token-runway](https://github.com/kungf/token-runway)。

## 两类数据

**公司用量台。** 本机内网有一个 Coding Plan 监控页，接口是 `/api/snapshots`。它已经在查四家，并给出每个时间窗口的已用、总量、剩余比例、下次重置：

- MiniMax Coding Plan
- 智谱 GLM Coding Plan
- 火山方舟 Coding Plan
- 蚂蚁数科 Coding Plan（当前返回密钥无效，卡片照实显示失败，不在本程序里另配一把 Key）

地址只写在本机配置。仓库和这份计划都不写内网地址。看板每 15 分钟读一次这个接口。某一家失败，只标在那一张卡上。

这些是 5 小时、周、月这类窗口。天数用接口里的重置倒计时，不用近 7 天去除。

**网页账号。** 用量台里没有的，用网页账号登录后读剩余。账密加密存在本机，规则见下文。

| 钱包 | 登录后读什么 | 天数 |
| --- | --- | --- |
| b.ai | [chat.b.ai](https://chat.b.ai/) 上的剩余。积分不换算成美元 | 看本机快照的下降 |
| sssaicode | [sssaicode.com](https://www.sssaicode.com/) 上的剩余和它自己的单位 | 看本机快照的下降 |
| claudeagent | [claudeagent.com.cn](https://claudeagent.com.cn/) 上的剩余美元 | 看本机快照的下降 |
| 蚂蚁 Token Plan | [规模版控制台](https://maas.antdigital.com/console/token-plan-agent) 上的已用、总量、剩余比例、到期日 | 下降估出来的天数和距到期天数，取更短的 |
| 天翼云 | [开通管理](https://console.teleai.com.cn/model-service-web/system-management/activation-management) 上的已用和总量，单位按页面（百万 Tokens） | 页面有到期日就和蚂蚁同一规则；没有就按 Tokens 的下降估天数 |
| Grok | [grok.com/dashboard](https://grok.com/dashboard) 上的周额度：已用多少、下次重置。预充值余额、按月账单、每分钟限速都不显示 | 用下次重置的倒计时。本周快照够的话，再注明重置前会不会用完 |

蚂蚁 Token Plan 和用量台里的「蚂蚁数科 Coding Plan」先分成两张卡。前者是控制台上的总额和到期日，后者是用量台那条目前失败的接口。两边数字以后若确认是同一笔，再合成一张。

CC Switch 里同一个网站会在多个软件里各有一张卡。看板按网站账号显示一行，不逐张读推理密钥。

## 网页抓取

用真实浏览器（Playwright 的 Chromium）登录。普通 HTTP 客户端会被部分站点的拦截页挡住。

- 人在看板里填写网站账号和密码，各站一次。程序立刻加密写入用户数据，日志和报错里不出现密码。
- 登录成功后，Cookie 一并加密保存。之后每 15 分钟用登录态看余额，不重新提交密码。
- 优先读登录后页面自己请求到的余额数据。没有清楚的数字时，再读页面上的余额文本。都读不到，这张卡写明「页面上没找到剩余额度」。
- 出现验证码或二次验证：弹出可见浏览器，让人完成这一次。完成前这张卡停在「等待验证」，不循环重试。
- 登录态失效：再用已保存的密码登录一次。仍然失败，卡片写明原因。

看板窗口用系统自带的 WebView2（pywebview）。登录和验证用另一个浏览器窗口。

b.ai 若在登录后自己请求了公开的余额接口，就读那份结果，不为它再存一把 API Key。

Grok 登录后如果同时返回周额度、预充值余额或按月账单，只留下周额度。没有周额度就写「没找到周额度」，不用别的数字顶上。

## 用户数据

网页账密、Cookie，以及用量台地址，只放本机：

`%USERPROFILE%\.token-runway\user-data\secrets.dpapi`

用 Windows 当前用户的数据保护（DPAPI）加密。仓库里不放解密密钥。文件拷到别的电脑或别的 Windows 用户下解不开，需要重新填写。

仓库里的示例没有任何密码，用量台地址留空：

```json
{
  "refresh_minutes": 15,
  "usage_desk_base_url": "",
  "wallets": [
    { "id": "b-ai", "kind": "web", "login_url": "https://chat.b.ai/" },
    { "id": "sssaicode", "kind": "web", "login_url": "https://www.sssaicode.com/" },
    { "id": "claudeagent", "kind": "web", "login_url": "https://claudeagent.com.cn/" },
    { "id": "ant-token-plan", "kind": "web", "login_url": "https://maas.antdigital.com/console/token-plan-agent" },
    { "id": "teleai", "kind": "web", "login_url": "https://console.teleai.com.cn/model-service-web/system-management/activation-management" },
    { "id": "grok", "kind": "web", "login_url": "https://grok.com/dashboard", "window": "weekly" }
  ]
}
```

`.gitignore` 忽略 `user-data/` 和 `*.dpapi`。

## 天数

不拿 CC Switch 里的标价美元去除站点余额。

预充值（b.ai、sssaicode、claudeagent）记余额快照，默认 15 分钟一次。

- 快照不足 24 小时：只显示剩余，天数处写「还没有够用的消耗记录」。
- 近 7 天只把下降加总。余额变多视为充值，不记成消耗。
- 日均下降 = 下降合计 / 首尾快照相隔的天数。预计天数 = 当前剩余 / 日均下降。
- 日均下降为 0：写「近 7 天没有下降」。
- 有到期日：再和距到期天数比较，取更短的，并写明是「按消耗」还是「按到期」。
- 用量台的窗口：显示剩余比例和重置倒计时，不按 7 天去除。
- Grok 只看本周这一池。天数是距下次重置还有多久；本周内的快照能算出消耗时，再写重置前会不会用完。上一周的下降不带进这一周。

## 做到哪算完

1. 还没填写时窗口能打开。用量台连不上时，网页卡显示「未配置」，用量台那一块写明连不上。
2. 加密文件用文本打开看不到账号和密码。
3. 用量台四家能显示窗口和重置时间。蚂蚁 Coding Plan 仍失败时，卡片写密钥无效。
4. 蚂蚁 Token Plan 的已用、总量、剩余比例、到期日和网站一致。
5. 天翼云的已用、总量和网站一致，单位是页面上的百万 Tokens。
6. b.ai、sssaicode、claudeagent 的剩余和网站一致。登录态还在时，刷新不再次提交密码。
7. Grok 卡片只有周额度的已用情况和下次重置，没有预充值余额，也没有每分钟限速。
8. `git status` 和仓库内容里没有账密、Cookie、内网地址。

## 实现顺序

1. 示例配置和 `.gitignore`。
2. DPAPI 读写测试：用假密码加密再解密，密文里搜不到原文。
3. 用假的用量台响应和假的网页响应测试取数。Grok 的假数据里同时放周额度和预充值余额，结果里只能有周额度。真实登录放在最后人工看。
4. 快照和天数。覆盖充值、到期日早于消耗天数、用量台窗口只用重置时间、Grok 不把上一周的下降算进本周。
5. WebView2 窗口。某一张失败，其它卡照常显示。
6. 本机填入用量台地址和真实网页账密，对照网站看剩余。

## 这一版不做

供应商切换、代理、托盘、开机启动，以及用量台以外再单独接智谱、火山、MiniMax。Grok 的预充值余额和 API 限速不显示。手填剩余留到下一版。
