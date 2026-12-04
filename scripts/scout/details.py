"""04/12/2026 — Claude : 2e passe — pages agence (e-mail + adresse du stock) pour Agency Car (Spider VO) et BH Car."""
import asyncio, json, os, re
from playwright.async_api import async_playwright
OUT = "out/scout"; os.makedirs(OUT, exist_ok=True)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}")
async def page_text(p, url):
    try:
        await p.goto(url, wait_until="domcontentloaded", timeout=45000)
        await p.wait_for_timeout(1500)
        return await p.content()
    except Exception as e:
        return f"ERROR {e}"
async def main():
    res = {"agencycar": [], "bhcar": []}
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        p = await b.new_page(user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36")
        # Agency Car : liste « Nos agences » (stock=N) sur la page véhicules, puis page agence
        h = await page_text(p, "https://www.agencycar.fr/260/vehicules/")
        open(f"{OUT}/agencycar_vehicules.html", "w").write(h)
        stocks = sorted(set(re.findall(r"stock=(\d+)", h)))
        ids = sorted(set(re.findall(r"agence_id=(\d+)", h)))
        for i in ids:
            t = await page_text(p, f"https://www.agencycar.fr/260/agence/?agence_id={i}")
            title = re.search(r"<title>(.*?)</title>", t, re.S)
            res["agencycar"].append({"agence_id": i, "title": title.group(1).strip() if title else "", "emails": sorted(set(EMAIL.findall(t))),
                                     "stocks": sorted(set(re.findall(r"stock=(\d+)", t)))})
        res["agencycar_stocks_menu"] = stocks
        # BH Car : pages agence d'après le slug de l'API
        try:
            api = json.load(open("out/scout_prev/bhcar.json"))
        except Exception:
            api = []
        if not api:
            try:
                r = await p.request.get("https://bhcar.fr/api/agencies-map", timeout=60000)
                api = await r.json()
            except Exception as e:
                print("bhcar api", e); api = []
        for a in api:
            slug = a.get("slug"); out = {"name": a.get("commercialName"), "slug": slug, "city": a.get("locality"), "cp": a.get("postalCode")}
            for url in (f"https://www.bhcar.fr/agence/{slug}", f"https://www.bhcar.fr/nos-agences/{slug}", f"https://www.bhcar.fr/{slug}"):
                t = await page_text(p, url)
                if t.startswith("ERROR") or "404" in (re.search(r"<title>(.*?)</title>", t, re.S) or [None, ""])[1]:
                    continue
                out.update({"url": url, "emails": sorted(set(EMAIL.findall(t))), "links": sorted(set(re.findall(r'href="([^"]*(?:vehicul|stock|occasion)[^"]*)"', t)))[:20]})
                break
            res["bhcar"].append(out)
        await b.close()
    json.dump(res, open(f"{OUT}/details.json", "w"), ensure_ascii=False, indent=1)
    print("agencycar", len(res["agencycar"]), "bhcar", len(res["bhcar"]), "bh avec email", sum(1 for x in res["bhcar"] if x.get("emails")))
asyncio.run(main())
