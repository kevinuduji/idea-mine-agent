// app-actions: writes from Kevin's own tools (no Claude in the loop), behind the same app key as log-post.
//   URL:     https://vqcumbutmfeyealildby.supabase.co/functions/v1/app-actions
//   Header:  x-app-key: <Vault secret app_log_post_key>
//   POST {"action": "import_saves", "list": "favorite" | "liked", "items": [{"id", "author", "desc", "photo"}]}
//        The Idea Mine Chrome extension: Favorites and Liked videos read in Kevin's logged-in browser.
//   POST {"action": "hide", "video": "<id or link>", "hidden": true | false}
//        The Remove / Restore buttons in the Engine and Idea Mine.
//   POST {"action": "star", "video": "<id or link>", "starred": true | false}
//        The Star button in the Engine's video viewer.
//   POST {"action": "watch", "kind": "creator" | "hashtag" | "keyword" | "video", "value": "..."}
//   POST {"action": "unwatch", "id": <watchlist id>}
//        "Teach Scout what you like" on the Engine's Overview.
// Deployed with verify_jwt = false, because the key above is the auth. Answers CORS so pages and the extension can call it.
import 'jsr:@supabase/functions-js/edge-runtime.d.ts'
import postgres from 'npm:postgres@3.4.5'

const sql = postgres(Deno.env.get('SUPABASE_DB_URL')!, { prepare: false, max: 1, idle_timeout: 20, connect_timeout: 10 })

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

  // deno-lint-ignore no-explicit-any
  let body: any
  try {
    body = await req.json()
  } catch {
    return reply({ error: 'Send JSON' }, 400)
  }

  try {
    if (body?.action === 'import_saves') {
      const items = Array.isArray(body.items) ? body.items.slice(0, 500) : []
      const [row] = await sql`select private.app_import_saves(${String(body.list ?? '')}::text, ${sql.json(items)}::jsonb) as r`
      return reply(row?.r ?? {})
    }
    if (body?.action === 'hide') {
      const [row] = await sql`select private.app_hide_video(${String(body.video ?? '')}::text, ${body.hidden !== false}::boolean) as r`
      return reply(row?.r ?? {})
    }
    if (body?.action === 'star') {
      const [row] = await sql`select private.app_star_video(${String(body.video ?? '')}::text, ${body.starred !== false}::boolean) as r`
      return reply(row?.r ?? {})
    }
    if (body?.action === 'watch') {
      const [row] = await sql`select private.app_watch(${String(body.kind ?? '')}::text, ${String(body.value ?? '')}::text) as r`
      return reply(row?.r ?? {})
    }
    if (body?.action === 'unwatch') {
      const [row] = await sql`select private.app_unwatch(${Number(body.id)}::bigint) as r`
      return reply(row?.r ?? {})
    }
    return reply({ error: 'action must be import_saves, hide, star, watch or unwatch' }, 400)
  } catch (err) {
    // deno-lint-ignore no-explicit-any
    return reply({ error: (err as any)?.message ?? String(err) }, 400)
  }
})
