"""04/12/2026 — Claude : capture des listes d'agences des réseaux auto (pages chargées en JavaScript).
Ouvre chaque page dans Chromium (Playwright), enregistre le HTML rendu et toutes les réponses JSON reçues."""
import asyncio, json, os, re, sys
from playwright.async_api import async_playwright
PAGES = {
 "transakauto": "https://www.transakauto.com/concessionnaire-voiture-occasion/",
 "agence-automobiliere": "https://www.agenceautomobiliere.com/agences/",
 "bhcar": "https://www.bhcar.fr/nos-agences",
 "jevendsvotreauto": "https://www.jevendsvotreauto.com/nos-agences/",
 "autoeasy": "https://www.autoeasy.fr/nos-agences/",
 "agencycar": "https://www.agencycar.fr/nos-agences/",
 "viaautomobile": "https://www.via-automobile.fr/nos-agences/",
 "simplicicar": "https://www.simplicicar.fr/agences/",
}
OUT = "out/scout"
async def grab(pw, name, url):
    b = await pw.chromium.launch()
    p = await b.new_page(user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36")
    got = []
    async def on_resp(r):
        try:
            ct = r.headers.get("content-type", "")
            if "json" in ct and r.status == 200:
                t = await r.text()
                if len(t) > 200: got.append({"url": r.url, "body": t[:2_000_000]})
        except Exception: pass
    p.on("response", on_resp)
    try:
        await p.goto(url, wait_until="networkidle", timeout=60000)
        for label in ["Voir toutes les agences", "Toutes les agences", "Voir plus", "Afficher plus"]:
            try:
                await p.get_by_text(label, exact=False).first.click(timeout=3000); await p.wait_for_timeout(3000)
            except Exception: pass
        for _ in range(8):
            await p.mouse.wheel(0, 4000); await p.wait_for_timeout(600)
        html = await p.content()
    except Exception as e:
        html = f"ERROR {e}"
    os.makedirs(f"{OUT}/{name}", exist_ok=True)
    open(f"{OUT}/{name}/page.html", "w").write(html)
    json.dump(got, open(f"{OUT}/{name}/json.json", "w"))
    links = sorted(set(re.findall(r'href="([^"]+)"', html)))
    open(f"{OUT}/{name}/links.txt", "w").write("\n".join(links))
    print(name, len(html), "json:", len(got), "links:", len(links))
    await b.close()
async def main():
    async with async_playwright() as pw:
        for n, u in PAGES.items():
            if len(sys.argv) > 1 and n not in sys.argv[1:]: continue
            await grab(pw, n, u)
asyncio.run(main())
