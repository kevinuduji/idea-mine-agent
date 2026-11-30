// Scout MCP server (M2): Claude reaches Scout through a custom connector.
//   URL:     https://vqcumbutmfeyealildby.supabase.co/functions/v1/scout-mcp
//   Header:  x-api-key: <Vault secret scout_mcp_key>   (or Authorization: Bearer <key>)
//            Claude's custom connectors only allow pre-approved header names, and x-api-key is one.
// Each tool wraps a private.mcp_* SQL function (supabase/migrations/20261119010000_mcp.sql), reached over
// SUPABASE_DB_URL. Deployed with verify_jwt = false, because the key above is the auth.
import 'jsr:@supabase/functions-js/edge-runtime.d.ts'
import { McpServer } from 'npm:@modelcontextprotocol/sdk@1.25.3/server/mcp.js'
import { WebStandardStreamableHTTPServerTransport } from 'npm:@modelcontextprotocol/sdk@1.25.3/server/webStandardStreamableHttp.js'
import { z } from 'npm:zod@4.1.13'
import postgres from 'npm:postgres@3.4.5'

const sql = postgres(Deno.env.get('SUPABASE_DB_URL')!, { prepare: false, max: 1, idle_timeout: 20, connect_timeout: 10 })

// Keys that checked out recently, so each MCP message doesn't go back to Vault.
const goodKeys = new Map<string, number>()

async function authorized(req: Request): Promise<boolean> {
  const key = (req.headers.get('x-api-key') ?? (req.headers.get('authorization') ?? '').replace(/^Bearer\s+/i, '')).trim()
  if (key.length < 32 || /\s/.test(key)) return false
  if ((goodKeys.get(key) ?? 0) > Date.now()) return true
  const [row] = await sql`select private.mcp_key_ok(${key}::text) as ok`
  if (!row?.ok) return false
  goodKeys.set(key, Date.now() + 10 * 60_000)
  return true
}

// deno-lint-ignore no-explicit-any
const text = (data: any, isError = false) => ({
  content: [{ type: 'text' as const, text: typeof data === 'string' ? data : JSON.stringify(data, null, 2) }],
  ...(isError ? { isError: true } : {}),
})

// deno-lint-ignore no-explicit-any
async function run(query: any, empty?: unknown) {
  try {
    const [row] = await query
    return text(row?.r ?? empty ?? null)
  } catch (err) {
    // deno-lint-ignore no-explicit-any
    return text((err as any)?.message ?? String(err), true)
  }
}

const COLLECT = { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: true }
const READ = { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false }

function buildServer() {
  const server = new McpServer(
    { name: 'scout', version: '1.3.0' },
    {
      instructions:
        "Scout collects TikTok videos (metadata, transcript, thumbnail and candidate flags) into Kevin's Idea Mine " +
        'database every Monday morning, and on demand through the collect_* tools. outlier_score = views divided by the ' +
        "creator's median views, so 3 means three times their usual. Collection runs on GitHub Actions and takes a " +
        'few minutes; scout_status shows progress, and get_video shows the result. After every collection the Analyst ranks ' +
        'which candidate flags separate outliers from flops (get_flag_ranking), and tests expert claims from ' +
        'Kallaway, Hormozi, Adrian Per and Ali Abdaal against them (get_claims). When Kevin says he posted a TikTok, ' +
        'call log_my_post: Post Mortem checks it 24 and 72 hours after it went up and updates which claims and ' +
        'flags hold for him (get_my_posts). When Kevin likes or dislikes a collected video, call rate_video: it ' +
        'steers which watchlist seeds Scout collects more of.',
    },
  )

  server.registerTool('collect_video', {
    title: 'Collect a TikTok video',
    description:
      'Queue one TikTok video for collection now: metadata, transcript, thumbnail and candidate flags. ' +
      'Starts a Scout run; the result lands in about 3 to 10 minutes (check with get_video or scout_status).',
    inputSchema: { url: z.string().describe('TikTok video link, like https://www.tiktok.com/@handle/video/7400000000000000000') },
    annotations: COLLECT,
  }, ({ url }) => run(sql`select private.mcp_collect('video', ${url}::text, false) as r`))

  server.registerTool('collect_creator', {
    title: 'Collect a TikTok creator',
    description:
      "Refresh a creator's latest 30 posts (views, median, outlier scores) and collect their 5 newest uncollected " +
      'videos. Set watch to true to also add them to the weekly watchlist.',
    inputSchema: {
      handle: z.string().describe('TikTok handle: @name, name, or a profile link'),
      watch: z.boolean().optional().describe('Also add to the weekly watchlist (default false)'),
    },
    annotations: COLLECT,
  }, ({ handle, watch }) => run(sql`select private.mcp_collect('creator', ${handle}::text, ${watch ?? false}::boolean) as r`))

  server.registerTool('collect_hashtag', {
    title: 'Collect a TikTok hashtag',
    description:
      "List a hashtag's top posts and collect the 5 most viewed ones Scout doesn't have yet. " +
      'Set watch to true to also add it to the weekly watchlist.',
    inputSchema: {
      tag: z.string().describe('Hashtag: #tag, tag, or a tiktok.com/tag link'),
      watch: z.boolean().optional().describe('Also add to the weekly watchlist (default false)'),
    },
    annotations: COLLECT,
  }, ({ tag, watch }) => run(sql`select private.mcp_collect('hashtag', ${tag}::text, ${watch ?? false}::boolean) as r`))

  server.registerTool('get_new_outliers', {
    title: 'Get new outliers',
    description:
      "Recent posts that beat their creator's median views the most (outlier_score = views / creator median), " +
      'highest first. has_transcript false means Scout only listed the post; call collect_video for its transcript ' +
      'and flags. Posts under 3 days old are still gaining views.',
    inputSchema: {
      days: z.number().int().min(1).max(365).optional().describe('Posted within this many days (default 7)'),
      min_score: z.number().min(0).optional().describe('Minimum outlier score (default 2)'),
      limit: z.number().int().min(1).max(50).optional().describe('How many to return (default 15, max 50)'),
      creator: z.string().optional().describe('Only this creator'),
    },
    annotations: READ,
  }, ({ days, min_score, limit, creator }) =>
    run(sql`select private.mcp_outliers(${days ?? 7}::int, ${min_score ?? 2}::numeric, ${limit ?? 15}::int,
                                        ${creator ?? null}::text) as r`, []))

  server.registerTool('get_video', {
    title: 'Get a video',
    description:
      'Everything Scout has on one post: counts, outlier score, caption, transcript, hook, first sentence, ending, ' +
      'thumbnail and candidate flags (with the reasons for LLM-judged flags).',
    inputSchema: { video: z.string().describe('TikTok video link or id') },
    annotations: READ,
  }, ({ video }) =>
    run(sql`select private.mcp_video(${video}::text) as r`,
      { found: false, next: 'Scout does not have this video yet. Call collect_video with its link.' }))

  server.registerTool('get_flag_ranking', {
    title: 'Get the flag ranking',
    description:
      "The Analyst's latest ranking of candidate flags: which ones separate outliers (2x+ the creator's median views) " +
      'from flops (below it), with evidence like "true in 72% of outliers vs 31% of flops", a verdict for the night ' +
      '(signal, weak, noise, too_few), each flag\'s status (candidate, core, retired) and for_you (Kevin\'s own posts ' +
      'with and without it). Flags with too little data are left out unless include_all is true.',
    inputSchema: { include_all: z.boolean().optional().describe('Also list flags with too little data (default false)') },
    annotations: READ,
  }, ({ include_all }) => run(sql`select private.mcp_flag_ranking(${include_all ?? false}::boolean) as r`))

  server.registerTool('get_claims', {
    title: 'Get expert claims',
    description:
      'Claims the Scholar pulled from Kallaway, Alex Hormozi, Adrian Per and Ali Abdaal (podcasts and newsletters), ' +
      'each with its quote and source, the flag that tests it, and what the data says so far: supported, ' +
      'contradicted, no_difference, untested or not_testable. confidence (0 to 1) blends that market test with ' +
      "Kevin's own posts (for_you: his posts that follow the claim against the ones that don't).",
    inputSchema: {
      status: z.enum(['supported', 'contradicted', 'no_difference', 'untested', 'not_testable']).optional()
        .describe('Only claims with this status'),
      expert: z.enum(['kallaway', 'hormozi', 'adrian_per', 'ali_abdaal']).optional().describe('Only this expert'),
      limit: z.number().int().min(1).max(100).optional().describe('How many (default 30)'),
    },
    annotations: READ,
  }, ({ status, expert, limit }) =>
    run(sql`select private.mcp_claims(${status ?? null}::text, ${expert ?? null}::text, ${limit ?? 30}::int) as r`))

  server.registerTool('log_my_post', {
    title: 'Log one of my posts',
    description:
      "Kevin just posted a TikTok on his own account: start its Post Mortem. Scout collects it now (transcript, " +
      'flags) and refreshes his profile, then checks views, likes, comments, shares, saves and his follower count ' +
      '24 and 72 hours after it went up. At 72h the post counts toward which expert claims and flags hold for him, ' +
      'and their confidence updates. Results: get_my_posts.',
    inputSchema: {
      url: z.string().describe('Link to the TikTok post'),
      note: z.string().optional().describe("Anything worth keeping with it, like the idea or what he's testing"),
    },
    annotations: COLLECT,
  }, ({ url, note }) => run(sql`select private.mcp_log_post(${url}::text, ${note ?? null}::text) as r`))

  server.registerTool('rate_video', {
    title: 'Rate a collected video',
    description:
      "Kevin's like (1) or dislike (-1) on a video Scout collected; 0 clears it. Each rating moves the weight of the " +
      'watchlist seed (creator, hashtag or keyword) that found the video by 0.25, so seeds that bring in videos he ' +
      'likes get more of their videos collected each week. Returns the seed and its new weight.',
    inputSchema: {
      video: z.string().describe('TikTok video link or id'),
      rating: z.number().int().min(-1).max(1).describe('1 = like, -1 = dislike, 0 = clear'),
      note: z.string().optional().describe('Why, if he said'),
    },
    annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: false },
  }, ({ video, rating, note }) =>
    run(sql`select private.mcp_rate_video(${video}::text, ${rating}::int, ${note ?? null}::text) as r`))

  server.registerTool('get_my_posts', {
    title: 'Get my Post Mortems',
    description:
      "Kevin's logged posts with their checks (when logged, and 24h and 72h after posting) and Post Mortem reports: " +
      'views against his median, engagement against his usual, followers gained per 1,000 views, and at 72h the ' +
      'claims the post followed or went against with their confidence before and after it. Also his baseline ' +
      '(median views, followers) and the claims his posts have moved the most.',
    inputSchema: { limit: z.number().int().min(1).max(50).optional().describe('How many posts (default 10)') },
    annotations: READ,
  }, ({ limit }) => run(sql`select private.mcp_my_posts(${limit ?? 10}::int) as r`))

  server.registerTool('scout_status', {
    title: 'Scout status',
    description:
      'Recent Scout runs, the open queue, recent on-demand requests and whether GitHub accepted them, ' +
      'plus database totals.',
    inputSchema: {},
    annotations: READ,
  }, () => run(sql`select private.mcp_status() as r`))

  return server
}

Deno.serve(async (req) => {
  let ok = false
  try {
    ok = await authorized(req)
  } catch (err) {
    console.error('auth check failed', err)
    return Response.json({ jsonrpc: '2.0', error: { code: -32603, message: 'Scout database unavailable' }, id: null },
      { status: 503 })
  }
  if (!ok) {
    return Response.json(
      { jsonrpc: '2.0', error: { code: -32001, message: 'Unauthorized: send the header x-api-key: <scout_mcp_key>' }, id: null },
      { status: 401 })
  }
  const server = buildServer()
  const transport = new WebStandardStreamableHTTPServerTransport({ sessionIdGenerator: undefined, enableJsonResponse: true })
  await server.connect(transport)
  return transport.handleRequest(req)
})
