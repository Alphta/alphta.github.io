/**
 * market-cron：Cloudflare Worker 定时触发 GitHub Actions。
 *
 * 为什么需要它：GitHub 自带的 schedule 在这个账号上被严重限流
 * （博客每小时 cron 实际 6–12 小时才跑一次，market 仓库的 cron 一次都没触发），
 * 所以改成由 Cloudflare 的 cron 准点调用 workflow_dispatch。
 *
 * 需要的机密（Worker Settings → Variables and Secrets）：
 *   GITHUB_TOKEN  fine-grained PAT，仅授权 Alphta/market 一个仓库，
 *                 Permissions: Actions = Read and write（Metadata 会自动带上 Read）
 *   TRIGGER_KEY   任意随机串，用于手动 GET /trigger?key=... 触发
 *
 * 需要的变量（明文即可）：
 *   REPO      Alphta/market
 *   WORKFLOW  daily.yml
 *   REF       main
 */

const json = (obj, status = 200) =>
  new Response(JSON.stringify(obj, null, 2), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });

async function dispatch(env) {
  const url =
    `https://api.github.com/repos/${env.REPO}` +
    `/actions/workflows/${env.WORKFLOW}/dispatches`;
  const res = await fetch(url, {
    method: "POST",
    headers: {
      authorization: `Bearer ${env.GITHUB_TOKEN}`,
      accept: "application/vnd.github+json",
      "content-type": "application/json",
      "user-agent": "market-cron-worker",
    },
    body: JSON.stringify({ ref: env.REF || "main" }),
  });
  const body = await res.text();
  console.log("dispatch", res.status, body.slice(0, 200));
  return { status: res.status, ok: res.ok, body: body.slice(0, 300) };
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(dispatch(env));
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/trigger") {
      const key = url.searchParams.get("key") || request.headers.get("x-trigger-key");
      if (!env.TRIGGER_KEY || key !== env.TRIGGER_KEY) {
        return json({ error: "forbidden" }, 403);
      }
      const r = await dispatch(env);
      return json(r, r.ok ? 200 : 502);
    }
    if (url.pathname === "/") {
      return json({
        ok: true,
        worker: "market-cron",
        repo: env.REPO,
        workflow: env.WORKFLOW,
        manual: "/trigger?key=<TRIGGER_KEY>",
      });
    }
    return json({ error: "not found" }, 404);
  },
};
