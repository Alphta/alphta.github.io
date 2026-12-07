# market-cron

用 Cloudflare 的 cron 触发 `Alphta/market` 的 `daily.yml`，绕开 GitHub 自带 schedule 的限流。

## 部署（网页版，不需要命令行）

1. Cloudflare 控制台 → **Workers & Pages** → **Create** → **Worker** → 名字填 `market-cron`。
2. **Edit code**，把 `src/index.js` 全文粘进去 → **Deploy**。
3. **Settings → Variables and Secrets**：
   - 明文变量：`REPO=Alphta/market`、`WORKFLOW=daily.yml`、`REF=main`
   - 机密：`GITHUB_TOKEN`（fine-grained PAT，只授权 Alphta/market，权限 Actions: Read and write）
   - 机密：`TRIGGER_KEY`（随便一串随机字符，用于手动触发）
4. **Settings → Triggers → Cron Triggers**，加两条：
   - `35 11 * * 1-5`（19:35 北京）
   - `35 13 * * 1-5`（21:35 北京）
5. 手动测试：浏览器打开 `https://market-cron.<你的子域>.workers.dev/trigger?key=<TRIGGER_KEY>`，
   返回 `{"status":204,"ok":true}` 即成功（204 表示 GitHub 已接受触发，没有响应体）。

## 部署（命令行）

```bash
cd workers/market-cron
npx wrangler deploy
npx wrangler secret put GITHUB_TOKEN
npx wrangler secret put TRIGGER_KEY
```
