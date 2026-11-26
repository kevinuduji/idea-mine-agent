// engine-data: serves the Idea Mine Engine web app its data without Claude. Each dataset is one fixed,
// read-only query from pages/engine/datasets (copied into queries.ts by scripts/build_web.py), so the browser
// can only ask for those by name, never send SQL.
//   URL:     https://vqcumbutmfeyealildby.supabase.co/functions/v1/engine-data
//   Method:  POST {"dataset": "<name>", "video": "<TikTok id, only for video and video_flags>"}
// Public on purpose: the dashboard is meant to be open to anyone with the link, and these are fixed read-only
// queries. Writing (logging a post) stays behind the app key in log-post.
// Deployed with verify_jwt = false. Answers CORS so a browser page can call it.
import 'jsr:@supabase/functions-js/edge-runtime.d.ts'
import postgres from 'npm:postgres@3.4.5'
import { QUERIES } from './queries.ts'

const sql = postgres(Deno.env.get('SUPABASE_DB_URL')!, { prepare: false, max: 2, idle_timeout: 20, connect_timeout: 10 })

const CORS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'POST, OPTIONS',
  'Access-Control-Allow-Headers': 'content-type',
}
const reply = (body: unknown, status = 200) => Response.json(body, { status, headers: CORS })

Deno.serve(async (req) => {
  if (req.method === 'OPTIONS') return new Response(null, { status: 204, headers: CORS })
  if (req.method !== 'POST') return reply({ error: 'Use POST' }, 405)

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
