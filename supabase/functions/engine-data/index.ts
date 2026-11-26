// engine-data: serves the Idea Mine Engine web app its data without Claude. Each dataset is one fixed,
// read-only query from pages/engine/datasets (copied into queries.ts by scripts/build_web.py), so the browser
// can only ask for those by name, never send SQL.
//   URL:     https://vqcumbutmfeyealildby.supabase.co/functions/v1/engine-data
//   Method:  POST {"dataset": "<name>", "video": "<TikTok id, only for video and video_flags>"}
//   Header:  x-app-key: <Vault secret app_log_post_key> (the same key the Log a new post button uses)
// Deployed with verify_jwt = false, because the key above is the auth. Answers CORS so a browser page can call it.
import 'jsr:@supabase/functions-js/edge-runtime.d.ts'
import postgres from 'npm:postgres@3.4.5'
import { QUERIES } from './queries.ts'

const sql = postgres(Deno.env.get('SUPABASE_DB_URL')!, { prepare: false, max: 2, idle_timeout: 20, connect_timeout: 10 })

const CORS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'POST, OPTIONS',
  'Access-Control-Allow-Headers': 'content-type, x-app-key',
}
const reply = (body: unknown, status = 200) => Response.json(body, { status, headers: CORS })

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

  let name = '', video = ''
  try {
    const body = await req.json()
    name = String(body?.dataset ?? '')
    video = String(body?.video ?? '')
  } catch {
    return reply({ error: 'Send JSON: {"dataset": "..."}' }, 400)
  }
  const q = QUERIES[name]
  if (!q) return reply({ error: 'Unknown dataset' }, 400)
  const params: string[] = []
  if (q.video) {
    if (!/^[0-9]{1,25}$/.test(video)) return reply({ rows: [] })
    params.push(video)
  }
  try {
    // read-only: a fixed query, run in a read-only transaction
    const rows = await sql.begin('read only', (tx) => tx.unsafe(q.sql, params))
    return reply({ rows: [...rows] })
  } catch (err) {
    console.error(name, err)
    return reply({ error: 'Query failed' }, 500)
  }
})
