// log-post: the Idea Mine web app's "Log a post" button. Starts a Post Mortem for one of Kevin's TikToks without
// going through Claude: the same private.mcp_log_post the log_my_post MCP tool uses (checks now, 24h and 72h).
//   URL:     https://vqcumbutmfeyealildby.supabase.co/functions/v1/log-post
//   Method:  POST {"url": "<TikTok link>", "note": "<optional>"}
//   Header:  x-app-key: <Vault secret app_log_post_key>
// Deployed with verify_jwt = false, because the key above is the auth. Answers CORS so a browser page can call it.
import 'jsr:@supabase/functions-js/edge-runtime.d.ts'
import postgres from 'npm:postgres@3.4.5'

const sql = postgres(Deno.env.get('SUPABASE_DB_URL')!, { prepare: false, max: 1, idle_timeout: 20, connect_timeout: 10 })

const CORS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'POST, OPTIONS',
  'Access-Control-Allow-Headers': 'content-type, x-app-key',
}
const reply = (body: unknown, status = 200) => Response.json(body, { status, headers: CORS })

// Keys that checked out recently, so repeat clicks don't go back to Vault.
const goodKeys = new Map<string, number>()

async function authorized(req: Request): Promise<boolean> {
  const key = (req.headers.get('x-app-key') ?? '').trim()
  if (key.length < 32 || /\s/.test(key)) return false
  if ((goodKeys.get(key) ?? 0) > Date.now()) return true
  const [row] = await sql`select private.app_key_ok(${key}::text) as ok`
  if (!row?.ok) return false
  goodKeys.set(key, Date.now() + 10 * 60_000)
  return true
}

Deno.serve(async (req) => {
  if (req.method === 'OPTIONS') return new Response(null, { status: 204, headers: CORS })
  if (req.method !== 'POST') return reply({ error: 'Use POST' }, 405)

  let ok = false
  try {
    ok = await authorized(req)
  } catch (err) {
    console.error('auth check failed', err)
    return reply({ error: 'Database unavailable, try again in a minute' }, 503)
  }
  if (!ok) return reply({ error: 'Wrong or missing app key' }, 401)

  let url = '', note: string | null = null
  try {
    const body = await req.json()
    url = String(body?.url ?? '').trim()
    note = body?.note ? String(body.note).slice(0, 500) : null
  } catch {
    return reply({ error: 'Send JSON: {"url": "...", "note": "..."}' }, 400)
  }
  if (!url) return reply({ error: 'Paste the link to your TikTok' }, 400)

  try {
    const [row] = await sql`select private.mcp_log_post(${url}::text, ${note}::text) as r`
    return reply(row?.r ?? {})
  } catch (err) {
    // mcp_log_post raises plain-language errors (not a TikTok link, not your account); pass them through.
    // deno-lint-ignore no-explicit-any
    return reply({ error: (err as any)?.message ?? String(err) }, 400)
  }
})
