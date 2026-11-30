"""Minimal Supabase REST + Storage client (plain requests, no SDK)."""
import json

import requests


class SupabaseError(RuntimeError):
    pass


class Supabase:
    def __init__(self, url, key, timeout=30):
        if not url or not key:
            raise SupabaseError("SUPABASE_URL and SUPABASE_SECRET_KEY must be set "
                                "(GitHub: Settings > Secrets and variables > Actions)")
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.s = requests.Session()
        # Works for new sb_secret_ keys (the gateway swaps in a service_role JWT) and legacy service_role JWTs.
        self.s.headers.update({"apikey": key, "Authorization": f"Bearer {key}"})

    def _req(self, method, path, **kw):
        r = self.s.request(method, f"{self.url}{path}", timeout=self.timeout, **kw)
        if r.status_code >= 400:
            raise SupabaseError(f"{method} {path.split('?')[0]} -> {r.status_code}: {r.text[:300]}")
        return r

    def _json(self, method, path, body, prefer=None, params=None):
        headers = {"Content-Type": "application/json"}
        if prefer:
            headers["Prefer"] = prefer
        return self._req(method, path, params=params, headers=headers, data=json.dumps(body, default=str))

    def select(self, table, **params):
        return self._req("GET", f"/rest/v1/{table}", params=params).json()

    def insert(self, table, rows, returning=False):
        r = self._json("POST", f"/rest/v1/{table}", rows,
                       prefer="return=representation" if returning else "return=minimal")
        return r.json() if returning else None

    def upsert(self, table, rows, on_conflict, chunk=200):
        """Merge on conflict. Only the keys present in the rows are written, so partial rows are safe."""
        for i in range(0, len(rows), chunk):
            self._json("POST", f"/rest/v1/{table}", rows[i:i + chunk], params={"on_conflict": on_conflict},
                       prefer="resolution=merge-duplicates,return=minimal")

    def insert_ignore(self, table, rows, on_conflict, chunk=200):
        """Insert rows, skipping any that would conflict on on_conflict (existing rows stay as they are)."""
        for i in range(0, len(rows), chunk):
            self._json("POST", f"/rest/v1/{table}", rows[i:i + chunk], params={"on_conflict": on_conflict},
                       prefer="resolution=ignore-duplicates,return=minimal")

    def update(self, table, match, values):
        params = {k: f"eq.{v}" for k, v in match.items()}
        self._json("PATCH", f"/rest/v1/{table}", values, params=params, prefer="return=minimal")

    def update_in(self, table, column, values_in, values, chunk=100, **filters):
        """PATCH every row whose column is in values_in (chunked to keep URLs short). Extra PostgREST filters
        (like found_via="is.null") narrow it further."""
        values_in = list(values_in)
        for i in range(0, len(values_in), chunk):
            part = ",".join(str(x) for x in values_in[i:i + chunk])
            self._json("PATCH", f"/rest/v1/{table}", values, params={column: f"in.({part})", **filters},
                       prefer="return=minimal")

    def rpc(self, fn, **args):
        r = self._json("POST", f"/rest/v1/rpc/{fn}", args)
        return r.json() if r.content else None

    def upload(self, bucket, path, data, content_type):
        self._req("POST", f"/storage/v1/object/{bucket}/{path}", data=data,
                  headers={"Content-Type": content_type, "x-upsert": "true", "cache-control": "max-age=31536000"})
        return path

    def public_url(self, bucket, path):
        return f"{self.url}/storage/v1/object/public/{bucket}/{path}"
