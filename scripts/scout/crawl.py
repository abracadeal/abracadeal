"""05/12/2026 — Claude : 3e passe — parcours générique des pages agences des réseaux auto.
Pour chaque réseau : page de départ rendue (Playwright), liens d'agences filtrés par motif, visite de chaque page agence,
relevé des e-mails, du titre et des liens de stock (auto-gestion, stock=, /vehicules, /occasion…)."""
import asyncio, json, os, re, sys
from urllib.parse import urljoin
from playwright.async_api import async_playwright
OUT = "out/scout"; os.makedirs(OUT, exist_ok=True)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.(?:fr|com|net|be|eu|org)\b")
STOCK = re.compile(r'href="([^"]*(?:auto-gestion\.net|stock=\d+|/vehicules|/voitures|/occasion|catalogue|nos-vehicules)[^"]*)"', re.I)
NETS = {
 "agencycar": ("https://www.agencycar.fr/260/agence/", r"agence_id=\d+|/260/agence/[^\"'?#]+"),
 "autoeasy": ("https://www.autoeasy.fr/reseau-agences-automobiles-autoeasy", r"autoeasy\.fr/(?:agence|agences)[-/][a-z0-9-]+|autoeasy-[a-z0-9-]+\.fr"),
 "simplicicar": ("https://www.simplicicar.fr/content/category/12-contacts", r"simplicicar[-.][a-z0-9-]+\.(?:fr|com)|/content/\d+-simplici[a-z0-9-]*|/content/\d+-agence[a-z0-9-]*"),
 "jevendsvotreauto": ("https://jevendsvotreauto.com/franchise", r"jevendsvotreauto\.com/(?:agence|agences|nos-agences)[^\"']*|jvva[a-z0-9-]*\.[a-z]+"),
}
async def render(p, url):
    try:
        await p.goto(url, wait_until="domcontentloaded", timeout=45000); await p.wait_for_timeout(2500)
        for _ in range(5): await p.mouse.wheel(0, 3000); await p.wait_for_timeout(400)
        return await p.content()
    except Exception as e:
        return f"ERROR {e}"
async def main():
    only = sys.argv[1:]
    res = {}
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        p = await b.new_page(user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36")
        # TransakAuto : vrai site de stock de chaque agence d'après sa page annonces.transakauto.com
        if not only or "transakauto" in only:
            tk = []
            try:
                r = await p.request.get("https://www.transakauto.com/wp-json/agences-locator/v2/search", timeout=60000)
                ag = (await r.json()).get("results", [])
            except Exception as e:
                print("transak api", e); ag = []
            for a in ag:
                h = await render(p, a.get("url", ""))
                sites = sorted(set(re.findall(r"https?://[a-z0-9.-]+\.auto-gestion\.net", h, re.I)))
                tk.append({"email": a.get("email"), "url": a.get("url"), "sites": sites, "emails": sorted(set(EMAIL.findall(h)))[:5]})
            res["transakauto"] = tk
            print("transakauto", len(tk), "avec site", sum(1 for x in tk if x["sites"]))
        for net, (start, pat) in NETS.items():
            if only and net not in only: continue
            h = await render(p, start)
            open(f"{OUT}/{net}_start.html", "w").write(h)
            cand = set()
            for href in re.findall(r'href="([^"]+)"', h):
                u = urljoin(start, href)
                if re.search(pat, u, re.I): cand.add(u.split("#")[0])
            items = []
            for u in sorted(cand)[:160]:
                t = await render(p, u)
                title = re.search(r"<title>(.*?)</title>", t, re.S)
                items.append({"url": u, "title": (title.group(1).strip() if title else "")[:120],
                              "emails": sorted(set(EMAIL.findall(t)))[:6], "stock": sorted(set(urljoin(u, s) for s in STOCK.findall(t)))[:8],
                              "start_emails": []})
            res[net] = {"start": start, "start_emails": sorted(set(EMAIL.findall(h)))[:80], "candidates": len(cand), "items": items}
            print(net, "candidats", len(cand), "avec email", sum(1 for x in items if x["emails"]))
        await b.close()
    json.dump(res, open(f"{OUT}/crawl.json", "w"), ensure_ascii=False, indent=1)
asyncio.run(main())
