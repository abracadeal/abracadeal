"""21/11/2026 (quota Supabase « Egress » : 3,3 Go sur 5 en 10 jours) : les scripts de pages lisaient toutes les annonces
sans compression, toutes les 30 min (≈ 10 Mo par passage). Ce module demande les réponses compressées (gzip) à toutes
les lectures urllib des scripts, et les décompresse de façon transparente. Si le serveur ne compresse pas, rien ne change."""
import atexit
import gzip
import io
import sys
import urllib.request

# 12/12/2026 (audit quota) : chaque script affiche à la fin ce qu'il a réellement téléchargé depuis Supabase
# (octets transférés, compressés ou non) → visible dans les journaux GitHub Actions.
_STATS = {"req": 0, "wire": 0, "plain": 0, "gzip": 0}

_orig_urlopen = urllib.request.urlopen


class _Resp(io.BytesIO):
    def __init__(self, data, resp):
        super().__init__(data)
        self.headers = resp.headers
        self.status = getattr(resp, "status", 200)

    def getcode(self):
        return self.status


def _urlopen(req, *args, **kwargs):
    if isinstance(req, str):
        req = urllib.request.Request(req)
    if not req.has_header("Accept-encoding"):
        req.add_header("Accept-Encoding", "gzip")
    resp = _orig_urlopen(req, *args, **kwargs)
    url = req.full_url if hasattr(req, "full_url") else str(req)
    if "supabase.co" not in url:
        return resp
    gz = (resp.headers.get("Content-Encoding") or "").lower() == "gzip"
    with resp:
        raw = resp.read()
    data = gzip.decompress(raw) if gz else raw
    _STATS["req"] += 1; _STATS["wire"] += len(raw); _STATS["plain"] += len(data); _STATS["gzip"] += int(gz)
    return _Resp(data, resp)


@atexit.register
def _report():
    if _STATS["req"]:
        print(f"[egress Supabase] {sys.argv[0]} : {_STATS['req']} requêtes, {_STATS['wire']/1e6:.2f} Mo transférés "
              f"({_STATS['plain']/1e6:.2f} Mo décompressés, {_STATS['gzip']}/{_STATS['req']} compressées)", file=sys.stderr)


if urllib.request.urlopen is _orig_urlopen:
    urllib.request.urlopen = _urlopen
