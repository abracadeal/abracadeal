"""Pages publiques des annonces : référencement Google + aperçu de partage (WhatsApp / Facebook / SMS).

Exécuté par GitHub Actions (.github/workflows/share-pages.yml) toutes les 10 minutes environ.
Pour chaque annonce active, publique, non expirée (et qui n'est pas une révision en attente) :
  - annonce/<id>/index.html : vraie page lisible par Google sans JavaScript (titre, prix, ville, photos,
    description, caractéristiques, données structurées schema.org), indexable, avec un bouton vers la
    fiche complète https://abracadeal.fr/?annonce=<id> (contact, favoris, messagerie) ;
  - annonce/<id>/apercu.jpg : photo principale en JPEG (format lu par WhatsApp pour l'aperçu).
Génère aussi :
  - annonces/... : pages catégories / villes / catégorie + ville avec de vrais liens <a href> vers les annonces ;
  - sitemap-annonces.xml (annonces en ligne) et sitemap-categories.xml (pages catégories / villes non vides),
    tous deux référencés par sitemap.xml.
Annonce qui n'est plus en ligne :
  - vendue ou expirée : la page reste 30 jours en version « Annonce vendue / expirée » (noindex, hors sitemap,
    annonces similaires + bouton de dépôt), puis son dossier est supprimé (vraie 404) ;
  - supprimée par le vendeur, retirée par l'admin, refusée ou masquée : dossier supprimé immédiatement (404).
Chaque page annonce affiche aussi des « annonces similaires » (liens internes pour Google et les visiteurs).

Aucune donnée de contact (téléphone, e-mail) n'est publiée : elles restent réservées aux membres connectés.

Test hors ligne : ABRACA_FIXTURE=chemin/vers/annonces.json python scripts/build_share_pages.py
(liste des annonces telle que renvoyée par Supabase, ou {"listings": [...], "unavailable": [{"id", "reason",
"unavailable_at"}]} ; aucune photo n'est téléchargée).
"""
import base64
import datetime
import hashlib
import html
import io
import json
import os
import re
import shutil
import sys
import time
import unicodedata
import urllib.parse
import abraca_gzip  # noqa: F401  (21/11/2026 : lectures Supabase compressées)
import urllib.request

from PIL import Image

SUPABASE_URL = "https://jplzvxmpbpjssyinozap.supabase.co"
SUPABASE_KEY = "sb_publishable_lUCkpzyw0kQCs9AWraNjzw_2CoT0JeF"  # clé publique du site
SITE = "https://abracadeal.fr"
BASE = os.environ.get("ABRACA_OUT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
ROOT = os.path.join(BASE, "annonce")
HUBS = os.path.join(BASE, "annonces")
SITEMAP = os.path.join(BASE, "sitemap-annonces.xml")
SITEMAP_HUBS = os.path.join(BASE, "sitemap-categories.xml")
FIXTURE = os.environ.get("ABRACA_FIXTURE")
DEFAULT_PHOTO = SITE + "/assets/default-listing-photo-20260921.jpg"
CATEGORIES = {"vehicules": "Véhicules", "immobilier": "Immobilier", "vacances": "Locations de vacances",
              "hightech": "High-tech", "maison": "Maison", "mode": "Mode", "emploi": "Emploi",
              "services": "Services", "autres": "Autres"}
MAX_IMAGE_BYTES = 280 * 1024  # WhatsApp n'affiche plus l'aperçu au-delà d'environ 300 Ko
MAX_PHOTOS = 8
MAX_HUB_LISTINGS = 120
MAX_SIMILAR = 6
UNAVAILABLE_DAYS = 30  # durée de vie de la page « vendue / expirée »
DEPOSIT_URL = SITE + "/?deposer=1"
VERSION = "19"  # 04/12/2026 : descriptions Google complétées (≥ 120 caractères)  # 27/11/2026 : plus de violet (textes noirs, badge champagne)  # 18/11/2026 : aperçus à 1200 px de large (Facebook)  # 14/11/2026 : émojis retirés des descriptions de pros  # 14/11/2026 (SEO auto) : pictogramme au lieu de l’émoji punaise, titres marque+modèle dédoublonnés  # 12/11/2026 (SEO auto) : titre Google raccourci (mentions commerciales retirées, prix retiré si trop long)  # 12/11/2026 : adresse d’origine gardée avant la redirection (provenance des visites)  # 11/11/2026 : 1re photo servie sous abracadeal.fr (apercu.jpg) pour Google Images  # 03/11/2026 : grande ville de l’agglomération dans le titre. À incrémenter pour forcer la régénération de toutes les pages
FIELDS = ("id,owner_id,title,description,price,city,postal_code,category,seller_type,source,item_condition,"
          "vehicle_make,vehicle_model,vehicle_year,mileage,fuel,transmission,crit_air,"
          "created_at,updated_at,expires_at,listing_photos(storage_path,position)")
# 02/11/2026 (référencement) : page publique du pro (garage/…, immo/…) créée par build_pro_pages.py → liée depuis chacune de ses annonces.
try:
    with open(os.path.join(BASE, "pro-pages.json"), encoding="utf-8") as _f:
        PRO_PAGES = {k: v for k, v in json.load(_f).items() if isinstance(v, dict) and v.get("active") and v.get("path")}
except Exception:
    PRO_PAGES = {}
MARKER = re.compile(r"^\[ABRACA_([A-Z_]+):([^\]]*)\]\s*", re.M)

# Pages catégories : (slug d'URL, nom, nom au pluriel pour les phrases, filtre, texte d'introduction)
HUB_CATEGORIES = [
    ("voitures-occasion", "Voitures d’occasion", "voitures d’occasion",
     lambda l, m: l.get("category") == "vehicules" and (m["sub"] == "voitures" or (not m["sub"] and bool(l.get("vehicle_make")))),
     "Citadines, berlines, SUV, breaks ou monospaces : retrouvez les voitures d’occasion vendues par des particuliers "
     "et des professionnels, avec marque, modèle, année, kilométrage, énergie et boîte de vitesses affichés sur chaque annonce."),
    ("motos", "Motos et scooters d’occasion", "motos et scooters d’occasion",
     lambda l, m: l.get("category") == "vehicules" and m["sub"] == "motos",
     "Roadsters, sportives, trails, customs et scooters : parcourez les deux-roues d’occasion à vendre, "
     "du 50 cm³ pour la ville à la grosse cylindrée pour la route."),
    ("utilitaires", "Utilitaires d’occasion", "utilitaires d’occasion",
     lambda l, m: l.get("category") == "vehicules" and m["sub"] == "utilitaires",
     "Fourgons, fourgonnettes, plateaux et camions benne : les véhicules utilitaires d’occasion pour les artisans, "
     "les entreprises et les particuliers."),
    ("vehicules", "Véhicules d’occasion", "véhicules d’occasion",
     lambda l, m: l.get("category") == "vehicules",
     "Toutes les annonces de véhicules : voitures, motos, utilitaires, camping-cars et caravanes, "
     "vendus par des particuliers et des professionnels."),
    # 07/11/2026 (Claude, référencement immobilier) : les gens cherchent « maison à vendre + ville / département ».
    ("maisons-a-vendre", "Maisons à vendre", "maisons à vendre",
     lambda l, m: l.get("category") == "immobilier" and m["sub"] == "vente-maison",
     "Maisons, villas, fermes et propriétés à vendre, avec surface, terrain, nombre de pièces, DPE et photos, "
     "publiées par des agences immobilières et des particuliers."),
    ("appartements-a-vendre", "Appartements à vendre", "appartements à vendre",
     lambda l, m: l.get("category") == "immobilier" and m["sub"] == "vente-appartement",
     "Studios, T2, T3 et grands appartements à vendre, avec surface, étage, charges, DPE et photos."),
    ("terrains-a-vendre", "Terrains à vendre", "terrains à vendre",
     lambda l, m: l.get("category") == "immobilier" and m["sub"] == "vente-terrain",
     "Terrains constructibles, agricoles et de loisirs à vendre, avec surface et localisation."),
    ("locations-immobilieres", "Locations immobilières", "logements à louer",
     lambda l, m: l.get("category") == "immobilier" and m["sub"] == "location",
     "Appartements et maisons à louer à l’année, avec loyer, charges, surface et photos."),
    ("immobilier", "Immobilier", "annonces immobilières",
     lambda l, m: l.get("category") == "immobilier",
     "Appartements, maisons, terrains et locaux : annonces immobilières à la vente et à la location, "
     "avec surface, nombre de pièces, DPE et photos."),
    ("locations-vacances", "Locations de vacances", "locations de vacances",
     lambda l, m: l.get("category") == "vacances",
     "Appartements, villas et studios à louer pour les vacances, au tarif à la nuit, directement auprès des hôtes."),
    ("high-tech", "High-tech d’occasion", "produits high-tech d’occasion",
     lambda l, m: l.get("category") == "hightech",
     "Smartphones, ordinateurs, consoles, TV et photo : le high-tech d’occasion à petit prix."),
    ("maison", "Maison et jardin", "articles pour la maison",
     lambda l, m: l.get("category") == "maison",
     "Meubles, électroménager, décoration, bricolage et jardin : équipez votre maison avec des articles d’occasion."),
    ("mode", "Mode", "articles de mode",
     lambda l, m: l.get("category") == "mode",
     "Vêtements, chaussures, sacs, montres et accessoires de mode d’occasion."),
    ("emploi", "Emploi", "offres d’emploi",
     lambda l, m: l.get("category") == "emploi",
     "Offres d’emploi, missions et recrutements publiés par les entreprises et les particuliers."),
    ("services", "Services", "annonces de services",
     lambda l, m: l.get("category") == "services",
     "Artisans, cours, aide à domicile, déménagement et prestations : trouvez un service près de chez vous."),
]
CORE_CATEGORIES = ("voitures-occasion", "motos", "immobilier")  # toujours publiées, même vides (en noindex)
CORE_CITIES = {"cannes": "Cannes", "nice": "Nice", "marseille": "Marseille"}
CITY_TEXT = {
    "cannes": "Cannes et ses environs (Le Cannet, Mandelieu-la-Napoule, Mougins, Vallauris), sur la Côte d’Azur, dans les Alpes-Maritimes.",
    "nice": "Nice et la métropole Nice Côte d’Azur (Saint-Laurent-du-Var, Cagnes-sur-Mer, Villefranche-sur-Mer).",
    "marseille": "Marseille et ses arrondissements, ainsi que les communes voisines des Bouches-du-Rhône.",
}
MIN_LISTINGS_FOR_CITY = 3  # une ville hors liste ci-dessus obtient sa page dès 3 annonces en ligne
# 03/11/2026 (Claude, demande d'Anthony « faire venir des acheteurs par Google ») : les gens cherchent « voiture occasion Angers »,
# pas « Les Ponts-de-Cé ». Une page de grande ville regroupe aussi les annonces des communes autour (même agglomération),
# en plus des pages de chaque commune. Communes par nom (comme city_key) ou codes postaux (préfixes).
AGGLOS = {
    "angers": ("Angers", ["Angers", "Les Ponts-de-Cé", "Avrillé", "Beaucouzé", "Bouchemaine", "Écouflant", "Montreuil-Juigné",
                          "Mûrs-Erigné", "Saint-Barthélemy-d'Anjou", "Sainte-Gemmes-sur-Loire", "Trélazé", "Verrières-en-Anjou",
                          "Loire-Authion", "Longuenée-en-Anjou", "Saint-Léger-de-Linières", "Cantenay-Épinard", "Briollay",
                          "Savennières", "Saint-Lambert-la-Potherie", "Feneu", "Écuillé", "Soulaire-et-Bourg"], [],
               "Angers et son agglomération (Les Ponts-de-Cé, Trélazé, Avrillé, Saint-Barthélemy-d’Anjou, Beaucouzé), en Maine-et-Loire."),
    "paris": ("Paris", ["Paris"], ["75", "92", "93", "94"],
              "Paris et la petite couronne (Hauts-de-Seine, Seine-Saint-Denis, Val-de-Marne)."),
    "cannes": ("Cannes", ["Cannes", "Le Cannet", "Mandelieu-la-Napoule", "Mougins", "Théoule-sur-Mer", "Vallauris"], [],
               CITY_TEXT["cannes"]),
    "nice": ("Nice", ["Nice", "Saint-Laurent-du-Var", "Cagnes-sur-Mer", "Villefranche-sur-Mer", "La Trinité", "Saint-André-de-la-Roche",
                      "Carros", "Vence", "Beaulieu-sur-Mer", "Èze"], [], CITY_TEXT["nice"]),
    "antibes": ("Antibes", ["Antibes", "Juan-les-Pins", "Biot", "Valbonne", "Villeneuve-Loubet", "Vallauris"], [],
                "Antibes Juan-les-Pins et ses environs (Biot, Valbonne Sophia-Antipolis, Villeneuve-Loubet), sur la Côte d’Azur."),
    "marseille": ("Marseille", ["Marseille", "Aubagne", "Allauch", "Plan-de-Cuques", "Septèmes-les-Vallons", "Les Pennes-Mirabeau",
                                "Marignane", "Cassis"], ["130"], CITY_TEXT["marseille"]),
    "perpignan": ("Perpignan", ["Perpignan", "Cabestany", "Canet-en-Roussillon", "Saint-Estève", "Bompas", "Rivesaltes", "Toulouges",
                                "Le Soler", "Pia", "Saint-Cyprien", "Saleilles", "Le Barcarès"], [],
                  "Perpignan et ses environs (Cabestany, Canet-en-Roussillon, Saint-Estève, Rivesaltes), dans les Pyrénées-Orientales."),
    "lyon": ("Lyon", ["Lyon", "Villeurbanne", "Vénissieux", "Caluire-et-Cuire", "Bron", "Vaulx-en-Velin", "Saint-Priest", "Oullins"], ["6900"],
             "Lyon et la métropole de Lyon (Villeurbanne, Vénissieux, Caluire, Bron)."),
    "bordeaux": ("Bordeaux", ["Bordeaux", "Mérignac", "Pessac", "Talence", "Bègles", "Le Bouscat", "Villenave-d'Ornon", "Cenon", "Lormont",
                              "Artigues-près-Bordeaux", "Floirac", "Bruges", "Eysines", "Gradignan", "Le Haillan", "Blanquefort",
                              "Saint-Médard-en-Jalles", "Bassens", "Ambarès-et-Lagrave", "Carbon-Blanc"], [],
                 "Bordeaux et sa métropole (Mérignac, Pessac, Talence, Bègles)."),
    "toulouse": ("Toulouse", ["Toulouse", "Blagnac", "Colomiers", "Tournefeuille", "Balma", "L'Union", "Ramonville-Saint-Agne", "Muret"], [],
                 "Toulouse et son agglomération (Blagnac, Colomiers, Tournefeuille, Balma)."),
    "nantes": ("Nantes", ["Nantes", "Saint-Herblain", "Rezé", "Saint-Sébastien-sur-Loire", "Orvault", "Vertou", "Carquefou"], [],
               "Nantes et sa métropole (Saint-Herblain, Rezé, Orvault, Vertou)."),
    "lille": ("Lille", ["Lille", "Roubaix", "Tourcoing", "Villeneuve-d'Ascq", "Marcq-en-Barœul", "Lambersart", "La Madeleine"], [],
              "Lille et la métropole lilloise (Roubaix, Tourcoing, Villeneuve-d’Ascq)."),
}
MIN_LISTINGS_FOR_AGGLO = 3
# 07/11/2026 (Claude, référencement) : page par département dès 5 annonces (ex. agence du Béarn avec des biens dans 40 villages).
MIN_LISTINGS_FOR_DEPT = 5
DEPTS = {
    "01": ("Ain", "dans l’Ain"), "02": ("Aisne", "dans l’Aisne"), "03": ("Allier", "dans l’Allier"),
    "04": ("Alpes-de-Haute-Provence", "dans les Alpes-de-Haute-Provence"), "05": ("Hautes-Alpes", "dans les Hautes-Alpes"),
    "06": ("Alpes-Maritimes", "dans les Alpes-Maritimes"), "07": ("Ardèche", "en Ardèche"), "08": ("Ardennes", "dans les Ardennes"),
    "09": ("Ariège", "en Ariège"), "10": ("Aube", "dans l’Aube"), "11": ("Aude", "dans l’Aude"), "12": ("Aveyron", "en Aveyron"),
    "13": ("Bouches-du-Rhône", "dans les Bouches-du-Rhône"), "14": ("Calvados", "dans le Calvados"), "15": ("Cantal", "dans le Cantal"),
    "16": ("Charente", "en Charente"), "17": ("Charente-Maritime", "en Charente-Maritime"), "18": ("Cher", "dans le Cher"),
    "19": ("Corrèze", "en Corrèze"), "21": ("Côte-d’Or", "en Côte-d’Or"), "22": ("Côtes-d’Armor", "dans les Côtes-d’Armor"),
    "23": ("Creuse", "dans la Creuse"), "24": ("Dordogne", "en Dordogne"), "25": ("Doubs", "dans le Doubs"), "26": ("Drôme", "dans la Drôme"),
    "27": ("Eure", "dans l’Eure"), "28": ("Eure-et-Loir", "en Eure-et-Loir"), "29": ("Finistère", "dans le Finistère"),
    "30": ("Gard", "dans le Gard"), "31": ("Haute-Garonne", "en Haute-Garonne"), "32": ("Gers", "dans le Gers"), "33": ("Gironde", "en Gironde"),
    "34": ("Hérault", "dans l’Hérault"), "35": ("Ille-et-Vilaine", "en Ille-et-Vilaine"), "36": ("Indre", "dans l’Indre"),
    "37": ("Indre-et-Loire", "en Indre-et-Loire"), "38": ("Isère", "en Isère"), "39": ("Jura", "dans le Jura"), "40": ("Landes", "dans les Landes"),
    "41": ("Loir-et-Cher", "dans le Loir-et-Cher"), "42": ("Loire", "dans la Loire"), "43": ("Haute-Loire", "en Haute-Loire"),
    "44": ("Loire-Atlantique", "en Loire-Atlantique"), "45": ("Loiret", "dans le Loiret"), "46": ("Lot", "dans le Lot"),
    "47": ("Lot-et-Garonne", "dans le Lot-et-Garonne"), "48": ("Lozère", "en Lozère"), "49": ("Maine-et-Loire", "en Maine-et-Loire"),
    "50": ("Manche", "dans la Manche"), "51": ("Marne", "dans la Marne"), "52": ("Haute-Marne", "en Haute-Marne"),
    "53": ("Mayenne", "en Mayenne"), "54": ("Meurthe-et-Moselle", "en Meurthe-et-Moselle"), "55": ("Meuse", "dans la Meuse"),
    "56": ("Morbihan", "dans le Morbihan"), "57": ("Moselle", "en Moselle"), "58": ("Nièvre", "dans la Nièvre"), "59": ("Nord", "dans le Nord"),
    "60": ("Oise", "dans l’Oise"), "61": ("Orne", "dans l’Orne"), "62": ("Pas-de-Calais", "dans le Pas-de-Calais"),
    "63": ("Puy-de-Dôme", "dans le Puy-de-Dôme"), "64": ("Pyrénées-Atlantiques", "dans les Pyrénées-Atlantiques"),
    "65": ("Hautes-Pyrénées", "dans les Hautes-Pyrénées"), "66": ("Pyrénées-Orientales", "dans les Pyrénées-Orientales"),
    "67": ("Bas-Rhin", "dans le Bas-Rhin"), "68": ("Haut-Rhin", "dans le Haut-Rhin"), "69": ("Rhône", "dans le Rhône"),
    "70": ("Haute-Saône", "en Haute-Saône"), "71": ("Saône-et-Loire", "en Saône-et-Loire"), "72": ("Sarthe", "dans la Sarthe"),
    "73": ("Savoie", "en Savoie"), "74": ("Haute-Savoie", "en Haute-Savoie"), "76": ("Seine-Maritime", "en Seine-Maritime"),
    "77": ("Seine-et-Marne", "en Seine-et-Marne"), "78": ("Yvelines", "dans les Yvelines"), "79": ("Deux-Sèvres", "dans les Deux-Sèvres"),
    "80": ("Somme", "dans la Somme"), "81": ("Tarn", "dans le Tarn"), "82": ("Tarn-et-Garonne", "dans le Tarn-et-Garonne"),
    "83": ("Var", "dans le Var"), "84": ("Vaucluse", "dans le Vaucluse"), "85": ("Vendée", "en Vendée"), "86": ("Vienne", "dans la Vienne"),
    "87": ("Haute-Vienne", "en Haute-Vienne"), "88": ("Vosges", "dans les Vosges"), "89": ("Yonne", "dans l’Yonne"),
    "90": ("Territoire de Belfort", "dans le Territoire de Belfort"), "91": ("Essonne", "dans l’Essonne"),
    "92": ("Hauts-de-Seine", "dans les Hauts-de-Seine"), "93": ("Seine-Saint-Denis", "en Seine-Saint-Denis"),
    "94": ("Val-de-Marne", "dans le Val-de-Marne"), "95": ("Val-d’Oise", "dans le Val-d’Oise"),
}
RESERVED_SLUGS = {h[0] for h in HUB_CATEGORIES}



def french_city(name):
    """02/11/2026 (référencement) : « Les Ponts-De-Cé » → « Les Ponts-de-Cé » (petits mots en minuscules, comme les noms officiels)."""
    small = {"de", "du", "des", "la", "le", "les", "sur", "sous", "en", "lès", "lez", "aux", "au", "et", "d", "l"}
    parts = re.split(r"([\s\-'’])", name.strip())
    out, first = [], True
    for p in parts:
        if not p or re.fullmatch(r"[\s\-'’]", p):
            out.append(p); continue
        low = p.lower()
        out.append(low if (not first and low in small) else low[:1].upper() + low[1:])
        first = False
    return "".join(out)

def fetch(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "abracadeal-share-pages", **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def load_fixture():
    with open(FIXTURE, encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {"listings": data, "unavailable": []}


def active_listings():
    if FIXTURE:
        return load_fixture()["listings"]
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows, start, page = [], 0, 1000
    while True:
        q = urllib.parse.urlencode({"select": FIELDS, "status": "eq.active", "visibility_scope": "eq.public",
                                    "revision_of": "is.null", "or": f"(expires_at.is.null,expires_at.gt.{now})",
                                    "order": "created_at.desc"})
        data = json.loads(fetch(f"{SUPABASE_URL}/rest/v1/listings?{q}", {
            "apikey": SUPABASE_KEY, "Range-Unit": "items", "Range": f"{start}-{start + page - 1}"}))
        rows += data
        if len(data) < page:
            _save_cache(rows)
            return rows
        start += page


# 09/12/2026 (quota Supabase « egress » dépassé) : le catalogue complet (avec descriptions) était relu 3 fois par passage
# (annonces, pages auto, vitrines pros). Lu une seule fois ici, puis repris par build_auto_seo_pages et build_pro_pages.
CACHE = os.environ.get("ABRACA_LISTINGS_CACHE") or "/tmp/abraca-active-listings.json"


def _save_cache(rows):
    try:
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump({"at": time.time(), "rows": rows}, f)
    except OSError:
        pass


def cached_active_listings(max_age=3600):
    """Catalogue lu par build_share_pages dans la même exécution (moins d'1 h), sinon nouvelle lecture."""
    try:
        with open(CACHE, encoding="utf-8") as f:
            d = json.load(f)
        if time.time() - float(d.get("at", 0)) < max_age and isinstance(d.get("rows"), list) and d["rows"]:
            return d["rows"]
    except (OSError, ValueError):
        pass
    return active_listings()


def unavailable_listings():
    """Annonces publiques vendues ou expirées depuis moins de UNAVAILABLE_DAYS jours : {id: (motif, date)}."""
    if FIXTURE:
        rows = load_fixture().get("unavailable", [])
    else:
        req = urllib.request.Request(f"{SUPABASE_URL}/rest/v1/rpc/seo_recently_unavailable_listings",
                                     data=json.dumps({"p_days": UNAVAILABLE_DAYS}).encode(), method="POST",
                                     headers={"User-Agent": "abracadeal-share-pages", "apikey": SUPABASE_KEY,
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            rows = json.loads(r.read())
    return {str(r["id"]): (r.get("reason") or "sold", str(r.get("unavailable_at") or "")[:10]) for r in rows}


def slugify(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def city_key(city):
    """« Marseille 8e », « MARSEILLE » et « Marseille 13008 » -> « marseille »."""
    c = re.sub(r"\b(cedex|arrondissement)\b.*$", "", str(city or ""), flags=re.I)
    c = re.sub(r"\s+\d+\s*(e|er|eme|ème)?\s*$", "", c.strip(), flags=re.I)
    return slugify(c)


def money(v):
    if v is None or v == "":
        return ""
    n = float(v)
    s = f"{n:,.2f}".rstrip("0").rstrip(".") if n % 1 else f"{int(n):,}"
    return s.replace(",", " ").replace(".", ",") + " €"


def number(v):
    try:
        return f"{int(float(v)):,}".replace(",", " ")
    except (TypeError, ValueError):
        return ""


def parse_description(raw, listing=None):
    """Sépare le texte libre des marqueurs internes ([ABRACA_SUB:...], [ABRACA_VMETA:...], ...)."""
    meta = {"sub": "", "equip": "", "vmeta": {}, "imeta": {}}
    for kind, value in MARKER.findall(raw or ""):
        if kind == "SUB":
            meta["sub"] = value
        elif kind == "EQUIP":
            meta["equip"] = value
        elif kind in ("VMETA", "IMETA"):
            try:
                meta[kind.lower()] = json.loads(urllib.parse.unquote(value))
            except Exception:
                pass
    text = MARKER.sub("", raw or "").strip()
    if listing is not None and re.search(r"^\[ABRACA_SOURCE:", raw or "", re.M):
        text = drop_imported_contradictions(text, listing)
    if listing is not None and listing.get("seller_type") == "professionnel":
        text = strip_emojis(text)
    return text, meta


# 14/11/2026 (accord d'Anthony) : pas d'émojis dans les descriptions des pros (« 📍 », « 💰 Prix : » des flux) ;
# le texte est gardé. Les annonces de particuliers restent telles quelles. Même règle sur le site (index-main.js).
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u23E9-\u23FA\u231A\u231B\uFE0F\u200D\u20E3]")


def strip_emojis(text):
    out = []
    for line in (text or "").split("\n"):
        had = bool(EMOJI.search(line))
        line = EMOJI.sub("", line)
        if had:
            line = re.sub(r"[ \t]{2,}", " ", line).strip()
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def drop_imported_contradictions(text, listing):
    """06/11/2026 : stock repris du site d'un pro — ne pas publier une ligne « Prix : … » / « Kilométrage : … »
    du texte libre qui contredit le prix / le kilométrage officiels de l'annonce (ex. BMW C600 4 390 € / 3 890 €)."""
    def num(v):
        d = re.sub(r"[^0-9]", "", str(v or ""))
        return int(d) if d and int(d) > 0 else None
    try:
        price = num(round(float(listing.get("price") or 0)))
    except Exception:
        price = None
    km = num(listing.get("mileage"))
    out = []
    for line in text.split("\n"):
        p = re.match(r"^[\W_]*(?:prix|tarif)[^:\d\n]{0,15}:?\s*(\d[\d \u00a0\u202f.]{0,10})\s*(?:€|eur)", line, re.I)
        k = re.match(r"^[\W_]*kilom[ée]trage[^:\d\n]{0,10}:?\s*(\d[\d \u00a0\u202f.]{0,10})\s*km", line, re.I)
        if (p and price and num(p.group(1)) != price) or (k and km and num(k.group(1)) != km):
            while out and not re.search(r"[^\W_]", out[-1]):
                out.pop()
            continue
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def photo_urls(listing):
    photos = sorted(listing.get("listing_photos") or [], key=lambda p: p.get("position") or 0)
    out = []
    for p in photos[:MAX_PHOTOS]:
        path = p.get("storage_path") or ""
        if not path:
            continue
        out.append(path if path.startswith("http") else
                   f"https://pub-9747954003f04922a082752db15aeeed.r2.dev/listing-images/{urllib.parse.quote(path)}")  # 11/11/2026 : photos sur Cloudflare R2
    return out


def to_jpeg(raw):
    img = Image.open(io.BytesIO(raw))
    img = img.convert("RGB")
    img.thumbnail((1200, 1200))
    # 18/11/2026 : Facebook n'affiche pas une photo de moins de 600 px de large en grand aperçu (il prend le logo à la place) :
    # les petites photos (ex. 480 px chez certains logiciels d'agence) sont agrandies à 1200 px de large.
    if img.width < 1200:
        img = img.resize((1200, round(img.height * 1200 / img.width)), Image.LANCZOS)
    for quality in (82, 74, 66, 58, 50):
        out = io.BytesIO()
        img.save(out, "JPEG", quality=quality, optimize=True, progressive=True)
        if out.tell() <= MAX_IMAGE_BYTES:
            break
    return out.getvalue(), img.size


def placeholder_jpeg():
    img = Image.new("RGB", (1200, 900), (111, 33, 140))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=80)
    return out.getvalue(), img.size


def label(s):
    s = str(s or "").replace("-", " ").replace("_", " ").strip()
    return s[:1].upper() + s[1:]


def specs_of(listing, meta):
    """Caractéristiques affichées (et lues par Google) : (libellé, valeur)."""
    vm, im = meta["vmeta"] or {}, meta["imeta"] or {}
    rows = []
    add = lambda k, v: rows.append((k, str(v))) if v not in (None, "", []) else None
    if listing.get("category") == "vehicules":
        add("Marque", listing.get("vehicle_make"))
        add("Modèle", listing.get("vehicle_model"))
        add("Version", vm.get("version"))
        add("Finition", vm.get("finish"))
        add("Année", listing.get("vehicle_year"))
        add("Mise en circulation", vm.get("firstRegistration"))
        km = number(listing.get("mileage"))
        add("Kilométrage", f"{km} km" if km else "")
        add("Énergie", listing.get("fuel"))
        add("Boîte de vitesses", listing.get("transmission"))
        add("Carrosserie", vm.get("body"))
        add("Puissance", f"{vm['dinPower']} ch" if vm.get("dinPower") else "")
        add("Puissance fiscale", f"{vm['fiscalPower']} CV" if vm.get("fiscalPower") else "")
        add("Couleur", vm.get("color"))
        add("Portes", vm.get("doors"))
        add("Places", vm.get("seats"))
        add("Crit'Air", listing.get("crit_air"))
        add("Équipement", meta["equip"])
    if listing.get("category") == "immobilier":
        add("Transaction", label(im.get("transaction")))
        add("Type de bien", label(im.get("propertyType")))
        add("Surface", f"{im['surface']} m²" if im.get("surface") else "")
        add("Terrain", f"{im['landSurface']} m²" if im.get("landSurface") else "")
        r = im.get("rooms")
        add("Pièces", f"{r} pièce{'s' if str(r) not in ('1', '1.0') else ''}" if r not in (None, "") else "")
        add("Chambres", im.get("bedrooms"))
        add("Salles de bain", im.get("bathrooms"))
        add("Étage", im.get("floor"))
        add("Meublé", im.get("furnished"))
        add("Année de construction", im.get("yearBuilt"))
        add("Chauffage", im.get("heating"))
        add("DPE", im.get("dpe"))
        add("GES", im.get("ges"))
        feats = im.get("features")
        add("Atouts", ", ".join(feats) if isinstance(feats, list) else feats)
    cond = (listing.get("item_condition") or "").strip()
    # 29/10/2026 (Anthony) : véhicules importés des garages : pas de « Bon état » (leur site dit seulement « Occasion »).
    if not (listing.get("category") == "vehicules" and str(listing.get("source") or "").startswith("feed:")
            and cond.lower() in ("bon état", "bon etat", "occasion", "used")):
        add("État", cond)
    if meta["sub"] and listing.get("category") not in ("immobilier",):
        add("Rubrique", label(meta["sub"]))
    return rows


def readable_title(t):
    """02/11/2026 (référencement) : titre tout en majuscules (« PEUGEOT 5008 1.5 BLUEHDI 130 ACTIVE BUSINESS ») → lisible
    dans Google (« Peugeot 5008 1.5 Bluehdi 130 Active Business »). Les sigles courts et les mots avec chiffres restent tels quels."""
    letters = [c for c in t if c.isalpha()]
    if not letters or sum(c.isupper() for c in letters) / len(letters) < 0.8:
        return t
    def w(x):
        core = re.sub(r"[^A-Za-zÀ-ÖØ-öø-ÿ]", "", x)
        if len(core) <= 3 or any(c.isdigit() for c in x):
            return x
        return "-".join(p[:1].upper() + p[1:].lower() for p in x.split("-"))
    return " ".join(w(x) for x in t.split(" "))


def _load_vehicle_words():
    """03/11/2026 : même dictionnaire que le site (assets/vehicle-title-20261103.js), une seule source."""
    try:
        js = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "vehicle-title-20261103.js"), encoding="utf-8").read()
        body = re.search(r"const VEH_WORDS=\{(.*?)\};", js, re.S).group(1)
        return {(a or b): c for a, b, c in re.findall(r"(?:'([^']+)'|([A-Za-zÀ-ÿ0-9&-]+)):'([^']*)'", body)}
    except Exception:
        return {}


VEH_WORDS = _load_vehicle_words()


def _veh_word(w, first):
    low = w.lower()
    if low in VEH_WORDS:
        v = VEH_WORDS[low]
        return v[:1].upper() + v[1:] if first and re.match(r"^[a-zà]", v) else v
    if re.fullmatch(r"(ii|iii|iv|vi|vii|viii)", w, re.I):
        return w.upper()
    if re.fullmatch(r"(bva|bvm|eat|edc|dsg)\d{1,2}", w, re.I):
        return w.upper()
    if re.fullmatch(r"[a-z]{1,2}\d{1,3}[a-z]?", w, re.I):
        return w.upper()
    if re.fullmatch(r"\d+[a-z]{1,2}", w, re.I):
        return low
    if re.search(r"\d", w):
        return w
    letters = re.sub(r"[^A-Za-zÀ-ÖØ-öø-ÿ]", "", w)
    if letters and not (letters == letters.upper() or letters == letters.lower()):
        return w
    return re.sub(r"(^|[-'’])([a-zà-öø-ÿ])", lambda m: m.group(1) + m.group(2).upper(), low)


# 14/11/2026 (SEO auto) : règle d'Anthony « pas d'émojis sur le site » → pictogramme SVG au lieu de l'émoji punaise.
PIN_SVG = ('<svg class="pin" aria-hidden="true" width="13" height="13" viewBox="0 0 24 24" fill="currentColor" '
           'style="vertical-align:-2px;margin-right:3px"><path d="M12 2a7 7 0 0 0-7 7c0 5.2 7 13 7 13s7-7.8 7-13a7 7 0 0 0-7-7zm0 9.5A2.5 2.5 0 1 1 12 6.5a2.5 2.5 0 0 1 0 5z"/></svg>')


def vehicle_title(t):
    """03/11/2026 : « DS DS 7 Crossback 2.0 BLUEHDI 180 » → « DS 7 Crossback 2.0 BlueHDi 180 » (comme sur le site)."""
    out = []
    for i, p in enumerate(str(t or "").split()):
        w = _veh_word(p, i == 0)
        # 01/12/2026 (nuit) : aussi les modèles en chiffres répétés (« Abarth 595 595 1.4 » → « Abarth 595 1.4 »)
        if out and out[-1].lower() == w.lower() and (re.search(r"[a-z]", w, re.I) or re.fullmatch(r"\d{3,4}", w)):
            continue
        out.append(w)
    # 14/11/2026 (SEO auto) : « Mercedes GLA Mercedes GLA 200 D » (flux WeeCars Brest) → « Mercedes GLA 200 D »
    for k in (3, 2):
        if len(out) > 2 * k and [x.lower() for x in out[:k]] == [x.lower() for x in out[k:2 * k]]:
            out = out[k:]
            break
    return " ".join(out)


def display_title(listing):
    t = (listing.get("title") or "Annonce").strip()
    desc = listing.get("description") or ""
    sub = (re.search(r"^\[ABRACA_SUB:([^\]]+)\]", desc, re.M) or [None, ""])[1]
    if listing.get("category") == "vehicules" and VEH_WORDS and not re.search(r"^\[ABRACA_EQUIP:", desc, re.M) \
            and not str(sub).startswith("equipement") and sub not in ("pieces-detachees", "velos"):
        return vehicle_title(t)
    return readable_title(t)


VEHICLE_EQUIP_SUBS = {"velos", "equipement-auto", "equipement-moto", "equipement-caravaning", "equipement-nautisme",
                      "equipement-velo", "pieces-detachees", "equipements"}


def near_city(listing):
    """03/11/2026 (Anthony : « quand on tape le modèle + Angers ça doit tomber sur nous ») : commune d'une agglomération
    (Les Ponts-de-Cé) → nom de la grande ville (Angers), ajouté au titre et à la description Google."""
    ck = city_key(listing.get("city"))
    pc = str(listing.get("postal_code") or "")
    for k, (aname, members, prefixes, _t) in AGGLOS.items():
        if ck and ck != k and (ck in {city_key(m) for m in members} or any(pc.startswith(px) for px in prefixes)):
            return aname
    return ""


def pres_de(name):
    return ("près d’" if name[:1].lower() in "aeiouyhâéèêîôû" else "près de ") + name


# 12/11/2026 (SEO auto, accord d'Anthony) : mentions commerciales retirées du titre Google (pas de la fiche) —
# personne ne les tape dans Google et elles poussent le modèle et la ville hors de la partie affichée.
SEO_TITLE_NOISE = re.compile(
    r"(?i)(\bavec\s+)?\bgarantie\s*(?:constructeur\s*)?\d*\s*(?:mois|ans?)?\b"
    r"|\btva\s+r[ée]cup[ée]rable\b"
    r"|\b(?:avec\s+)?cam[ée]ra(?:\s+de\s+recul)?\b"
    r"|\b(?:avec\s+)?attelage(?:\s+amovible)?\b"
    r"|\bporsche\s+approved(?:\s+\d+\s*mois)?\b"
    r"|\b1(?:[èe]re|re)\s+main\b")


def seo_clean_title(title):
    t = SEO_TITLE_NOISE.sub(" ", title)
    t = re.sub(r"\s*(?://+|\|)\s*|\s+/\s*|\s*/\s+", " ", t)  # « // », « | », « / » entre mots (pas « 120/70/15 »)
    t = re.sub(r"(?:\s*[-–]\s*){2,}", " - ", t)          # séparateurs en double après suppression
    t = re.sub(r"\s+-(?=\S)|(?<=\S)-\s+", " ", t)       # « Pdk- Porsche », « - Camera »
    t = re.sub(r"(?<!\S)\*+|\*+(?!\S)", " ", t)          # astérisques isolés (« BVA *tva… »)
    t = re.sub(r"\s{2,}", " ", t).strip(" -–,;:.·")
    return t if len(t) >= 8 else title


def seo_title(listing, meta):
    """Titre Google : titre du vendeur + infos clés absentes du titre (marque, modèle, version, année, km)."""
    title = seo_clean_title(display_title(listing))
    # 04/12/2026 (audit) : groupe de mots répété collé (« Range Rover Evoque Range Rover Evoque 2.0… ») → une seule fois,
    # et titre d'import très long (version complète) coupé proprement à ~60 caractères pour Google.
    for _ in range(3):
        t2 = re.sub(r"\b((?:\S+\s+){1,4}?\S+)\s+\1\b", r"\1", title, flags=re.I)
        if t2 == title:
            break
        title = t2
    if len(title) > 60:
        cut = title[:60].rsplit(" ", 1)[0].rstrip(" ,;:-–·/")
        title = cut if len(cut) >= 25 else title
    low = title.lower()
    extra = []
    vm = meta["vmeta"] or {}
    for v in (listing.get("vehicle_make"), listing.get("vehicle_model"), vm.get("version")):
        if v and slugify(v) not in slugify(low) and len(title) + len(" ".join(extra)) + len(str(v)) < 55:
            extra.append(str(v))
            low += " " + str(v).lower()
    if listing.get("vehicle_year") and str(listing["vehicle_year"]) not in low:
        extra.append(str(listing["vehicle_year"]))
    im = meta["imeta"] or {}
    if listing.get("category") == "immobilier" and im.get("surface") and "m²" not in low and "m2" not in low:
        extra.append(f"{im['surface']} m²")
    # 02/11/2026 (référencement) : les acheteurs cherchent « peugeot 5008 occasion » → le mot est ajouté aux véhicules.
    if listing.get("category") == "vehicules" and (meta.get("sub") or "") not in VEHICLE_EQUIP_SUBS and "occasion" not in low and not re.search(r"\bneu(f|ve)s?\b", low):
        extra.append("occasion")
    head = " ".join([title] + extra)
    price = money(listing.get("price"))
    if price and listing.get("category") == "vacances":
        price += " / nuit"
    city = listing.get("city") or ""
    dep = (listing.get("postal_code") or "")[:2]
    near = near_city(listing)
    where = f"{city}, {near} ({dep})" if city and near and dep else (f"{city} ({dep})" if city and dep else city)
    # 12/11/2026 (SEO auto, accord d'Anthony) : viser ≤ 65 caractères avec « | Abracadeal » (13) → 52 ici.
    # Les mots du vendeur et la ville sont toujours gardés ; le prix part en premier (il reste dans la
    # description et les données structurées), puis la ville proche (« Les Ponts-de-Cé, Angers » → « Les Ponts-de-Cé »).
    short_where = f"{city} ({dep})" if city and dep else city
    for cand in ([head, price, where], [head, price, short_where], [head, short_where]):
        t = " – ".join(x for x in cand if x)
        if len(t) <= 52:
            return t
    return " – ".join(x for x in (head, short_where) if x)


# Catégories qui ne sont pas des produits : pas de balisage Product/Offer (Google les traiterait
# comme des fiches marchand et réclamerait marque, livraison, retours, avis...).
NON_PRODUCT_CATEGORIES = ("immobilier", "vacances", "emploi", "services")

# Marques courantes repérées dans le titre (ou la description) quand le vendeur ne l'a pas saisie
# à part. Mots ambigus en français (Smart, Mini, Seat, Orange...) volontairement exclus.
KNOWN_BRANDS = [
    "Harley Davidson", "Harley-Davidson", "Land Rover", "Alfa Romeo", "Royal Enfield", "Moto Guzzi",
    "Mercedes", "BMW", "Audi", "Volkswagen", "Peugeot", "Renault", "Citroën", "Citroen", "Dacia", "Toyota",
    "Nissan", "Ford", "Opel", "Fiat", "Kia", "Hyundai", "Skoda", "Volvo", "Porsche", "Tesla", "Mazda", "Suzuki",
    "Honda", "Yamaha", "Kawasaki", "Ducati", "Triumph", "KTM", "Aprilia", "Piaggio", "Vespa", "Benelli",
    "Leoncino", "Kymco", "Sym", "MV Agusta", "Husqvarna", "Sherco",
    "Givi", "Shad", "Shark", "Arai", "Shoei", "AGV", "HJC", "Dainese", "Alpinestars", "Ixon", "Furygan",
    "Akrapovic", "NGK", "Michelin", "Pirelli", "Bridgestone", "Continental", "Dunlop", "Metzeler",
    "Brembo", "Bosch", "Valeo", "Herdegen", "Oxelo", "Decathlon", "Décathlon", "Btwin", "B'twin", "Xiaomi",
    "Dualtron", "Segway", "Ninebot", "Trek", "Specialized", "Cannondale", "Lapierre", 
    "Nike", "Adidas", "Puma", "Converse", "Vans", "Reebok", "New Balance", "Asics", "Lacoste", "Levi's",
    "Zara", "Gucci", "Louis Vuitton", "Chanel", "Dior", "Hermès", "Hermes", "Prada", "Rolex", "Omega",
    "Swatch", "Casio", "Ray-Ban", "Apple", "iPhone", "Samsung", "Sony", "PlayStation", "Nintendo", "Microsoft",
    "Xbox", "Huawei", "Oppo", "Google Pixel", "LG", "Philips", "Panasonic", "Canon", "Nikon", "Fujifilm",
    "GoPro", "DJI", "Dyson", "Moulinex", "Tefal", "Krups", "Delonghi", "De'Longhi", "Nespresso",
    "Thermomix", "Kitchenaid", "KitchenAid", "Ikea", "Lego", "Playmobil",
]
_BRAND_ALIASES = {"iPhone": "Apple", "PlayStation": "Sony", "Xbox": "Microsoft", "Google Pixel": "Google",
                  "Citroen": "Citroën", "Décathlon": "Decathlon", "Hermes": "Hermès", "B'twin": "Btwin",
                  "Harley-Davidson": "Harley Davidson", "De'Longhi": "Delonghi", "Kitchenaid": "KitchenAid",
                  "Leoncino": "Benelli"}
_BRAND_RE = [(b, re.compile(r"(?<![\w-])" + re.escape(b) + r"(?![\w-])", re.I))
             for b in sorted(KNOWN_BRANDS, key=len, reverse=True)]


def detect_brand(listing, desc=""):
    """Marque citée dans le titre (en priorité) puis dans la description ; None si aucune."""
    if listing.get("vehicle_make"):
        return str(listing["vehicle_make"]).strip()
    for text in ((listing.get("title") or ""), (desc or "")[:600]):
        for name, rx in _BRAND_RE:  # « de marque NGK » l'emporte sur « bougies BMW »
            if re.search(r"\bmarque\s+" + rx.pattern, text, re.I):
                return _BRAND_ALIASES.get(name, name)
        best = None
        for name, rx in _BRAND_RE:
            m = rx.search(text)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), name)
        if best:
            return _BRAND_ALIASES.get(best[1], best[1])
    return None


def json_ld(listing, meta, photos, page_url, desc, crumbs):
    if listing.get("category") in NON_PRODUCT_CATEGORIES:
        return ld_script(breadcrumb_ld(crumbs))
    price = listing.get("price")
    offer = {"@type": "Offer", "url": page_url, "priceCurrency": "EUR",
             "availability": "https://schema.org/InStock",
             "seller": {"@type": "Organization" if listing.get("seller_type") == "professionnel" else "Person",
                        "name": "Vendeur professionnel" if listing.get("seller_type") == "professionnel" else "Particulier"}}
    if price not in (None, ""):
        offer["price"] = f"{float(price):.2f}"
    cond = (listing.get("item_condition") or "").lower()
    offer["itemCondition"] = "https://schema.org/NewCondition" if cond.startswith("neuf") else "https://schema.org/UsedCondition"
    if listing.get("city"):
        offer["areaServed"] = {"@type": "City", "name": listing["city"]}
    data = {"@context": "https://schema.org", "@type": "Product", "name": display_title(listing),
            "description": desc[:5000], "url": page_url, "sku": listing["id"], "offers": offer}
    if photos:
        data["image"] = [page_url + "apercu.jpg"]  # 11/11/2026 (Anthony) : la 1re photo, sous notre adresse
    brand = detect_brand(listing, desc)
    if brand:
        data["brand"] = {"@type": "Brand", "name": brand}
    if listing.get("category") == "vehicules" and (listing.get("vehicle_make") or listing.get("mileage")):
        data["@type"] = ["Product", "Car"]
        if listing.get("vehicle_make"):
            data["brand"] = {"@type": "Brand", "name": listing["vehicle_make"]}
        if listing.get("vehicle_model"):
            data["model"] = listing["vehicle_model"]
        if listing.get("vehicle_year"):
            data["vehicleModelDate"] = str(listing["vehicle_year"])
        if listing.get("mileage") not in (None, ""):
            data["mileageFromOdometer"] = {"@type": "QuantitativeValue", "value": int(float(listing["mileage"])), "unitCode": "KMT"}
        if listing.get("fuel"):
            data["fuelType"] = listing["fuel"]
        if listing.get("transmission"):
            data["vehicleTransmission"] = listing["transmission"]
    return ld_script(data) + "\n" + ld_script(breadcrumb_ld(crumbs))


def ld_script(d):
    return '<script type="application/ld+json">' + json.dumps(d, ensure_ascii=False).replace("<", "\\u003c") + "</script>"


def breadcrumb_ld(crumbs):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [dict({"@type": "ListItem", "position": i + 1, "name": n}, **({"item": u} if u else {}))
                                for i, (n, u) in enumerate(crumbs)]}


def crumbs_html(crumbs):
    e = lambda s: html.escape(str(s), quote=True)
    parts = [f'<a href="{e(u)}">{e(n)}</a>' for n, u in crumbs[:-1]]
    return '<nav class="crumbs" aria-label="Fil d’Ariane">' + " › ".join(parts + [e(crumbs[-1][0])]) + "</nav>"


FONTS = (''
         ''
         '<link href="/assets/fonts-20261117.css" rel="stylesheet">')
# Robots (Google, Bing, aperçus WhatsApp/Facebook…) : ils lisent la page statique.
BOT_RE = ("bot|crawl|spider|slurp|google|bing|yandex|baidu|duckduck|qwant|ecosia|seznam|petal|facebookexternalhit|"
          "facebot|whatsapp|twitter|linkedin|telegram|discord|skype|slack|pinterest|embedly|preview|lighthouse|"
          "pagespeed|headless|ahrefs|semrush|applebot|validator")
# 09/12/2026 (quota Supabase dépassé, API coupée) : si la fiche dynamique ne peut pas charger l'annonce, elle renvoie ici avec
# ?static=1 (et sessionStorage abraca_static 30 min) → la page statique reste affichée au lieu d'un écran vide.
# Visiteurs réels : ouverts directement dans la vraie fiche du site (même affichage que le reste d'Abracadeal).
# Même contenu que la page statique (rendu dynamique), pas de cloaking.
HUMAN_TO_APP = ("<script>(function(){try{if(/" + BOT_RE + "/i.test(navigator.userAgent))return;"
                "if(/[?&]static=1/.test(location.search))return;try{var d=+sessionStorage.getItem('abraca_static')||0;if(Date.now()-d<1800000)return;}catch(e){}"
                "document.documentElement.style.visibility='hidden';try{sessionStorage.setItem('abraca_entry_ref',document.referrer||'')}catch(e){}"
                "location.replace('/?annonce='+encodeURIComponent('{lid}'));}catch(e){}})();</script>")
HUMAN_LINKS = ("<script>(function(){try{if(/" + BOT_RE + "/i.test(navigator.userAgent))return;"
                "if(/[?&]static=1/.test(location.search))return;try{var d=+sessionStorage.getItem('abraca_static')||0;if(Date.now()-d<1800000)return;}catch(e){}"
               "document.addEventListener('DOMContentLoaded',function(){var a=document.querySelectorAll('a[href^=\"/annonce/\"]');"
               "for(var i=0;i<a.length;i++){var m=a[i].getAttribute('href').match(/^\\/annonce\\/([0-9a-f-]{36})\\/$/i);"
               "if(m)a[i].setAttribute('href','/?annonce='+m[1]);}});}catch(e){}})();</script>")
# Pages catégories / villes : les visiteurs réels ouvrent l'accueil du site déjà filtré
# (même affichage que le menu Catégories) ; les robots lisent la page statique.
HUB_TO_APP = {"voitures-occasion": ("vehicules", "voitures"), "motos": ("vehicules", "motos"),
              "utilitaires": ("vehicules", "utilitaires"), "vehicules": ("vehicules", ""),
              "immobilier": ("immobilier", ""), "maisons-a-vendre": ("immobilier", "vente-maison"),
              "appartements-a-vendre": ("immobilier", "vente-appartement"), "terrains-a-vendre": ("immobilier", "vente-terrain"),
              "locations-immobilieres": ("immobilier", "location"), "high-tech": ("hightech", ""), "maison": ("maison", ""),
              "mode": ("mode", ""), "emploi": ("emploi", ""), "services": ("services", "")}


def app_target(cat_slug=None, city_name=None):
    if cat_slug == "locations-vacances":
        return "/vacances.html"
    q = []
    if cat_slug in HUB_TO_APP:
        c, sub = HUB_TO_APP[cat_slug]
        q.append(("categorie", c))
        if sub:
            q.append(("sous", sub))
    if city_name:
        q.append(("ville", city_name))
    return "/" + ("?" + urllib.parse.urlencode(q) if q else "")


def human_redirect(target):
    return ("<script>(function(){try{if(/" + BOT_RE + "/i.test(navigator.userAgent))return;"
            "document.documentElement.style.visibility='hidden';try{sessionStorage.setItem('abraca_entry_ref',document.referrer||'')}catch(e){}"
            "location.replace(" + json.dumps(target) + ");}catch(e){}})();</script>")


HEADER = ('<header class="site"><div class="in"><a class="brand" href="/" aria-label="Accueil Abracadeal">'
          '<img src="/icon-192.png" alt="Logo Abracadeal" width="38" height="38"><span><strong>Abracadeal</strong><small>Achetez - Vendez</small></span></a>'
          '<a class="dep" href="/?deposer=1" rel="nofollow">Déposer une annonce</a></div></header>')


CSS = """*{box-sizing:border-box}body{margin:0;background:#faf7fd;color:#22162f;font-family:'DM Sans',system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;line-height:1.55}
a{color:#1c1222}
header.site{position:sticky;top:0;z-index:20;background:rgba(27,13,45,.96);border-bottom:1px solid rgba(255,255,255,.08)}
header.site .in{max-width:1180px;margin:0 auto;padding:0 14px;min-height:62px;display:flex;align-items:center;justify-content:space-between;gap:12px}
header.site .brand{color:#fff;text-decoration:none;display:inline-flex;align-items:center;gap:10px}
header.site .brand img{width:38px;height:38px;border-radius:12px}
header.site .brand strong{display:block;font-family:Fraunces,Georgia,serif;font-size:1.3rem;line-height:1.05}
header.site .brand small{display:block;color:#cfa8ef;font-size:.72rem;font-weight:600}
header.site .dep{display:inline-flex;align-items:center;min-height:40px;padding:0 16px;border-radius:13px;background:linear-gradient(135deg,#ec409d,#ff69bd);color:#fff;font-weight:700;text-decoration:none;font-size:.92rem;white-space:nowrap}
main{max-width:1180px;margin:0 auto;padding:16px 14px}
nav.crumbs{font-size:.85rem;color:#756a7e;margin:4px 0 12px}nav.crumbs a{color:#756a7e}
.gallery{display:flex;gap:8px;overflow-x:auto;scroll-snap-type:x mandatory;-webkit-overflow-scrolling:touch;margin:0 -14px 16px;padding:0 14px;scrollbar-width:thin}
.gallery img{flex:0 0 86%;width:86%;height:min(58vh,440px);object-fit:contain;border-radius:16px;background:#1b0d2d;scroll-snap-align:center}
.gallery img:only-child{flex-basis:100%;width:100%}
@media(min-width:700px){.gallery{margin:0 0 16px;padding:0}.gallery img{flex-basis:62%;width:62%}}
.gallery-hint{font-size:.8rem;color:#756a7e;margin:-10px 0 14px}
h1{font-family:Fraunces,Georgia,serif;font-size:1.65rem;line-height:1.2;margin:0 0 6px;color:#26122f}.price{font-size:1.6rem;font-weight:700;color:#1c1222;margin:0}
.where{color:#756a7e;margin:4px 0 14px}.card{background:#fff;border:1px solid #ebe4ef;border-radius:16px;padding:16px;margin:14px 0;box-shadow:0 7px 20px rgba(35,17,48,.055)}
.cta{display:block;text-align:center;background:linear-gradient(135deg,#ec409d,#ff69bd);color:#fff;font-weight:700;padding:14px;border-radius:14px;text-decoration:none;margin:14px 0}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:7px 4px;border-bottom:1px solid #ece6f1;vertical-align:top}th{color:#756a7e;font-weight:600;width:45%}
.desc{white-space:pre-line;overflow-wrap:anywhere}h2{font-family:Fraunces,Georgia,serif;font-size:1.2rem;margin:0 0 8px;color:#26122f}footer{text-align:center;font-size:.8rem;color:#756a7e;padding:24px 16px}
.badge{display:inline-block;background:#f6ecd6;color:#1c1222;font-weight:700;font-size:.78rem;padding:3px 10px;border-radius:999px;margin-bottom:8px}
.intro{color:#756a7e;margin:0 0 14px}.list{list-style:none;padding:0;margin:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:14px}
@media(max-width:620px){.list{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}h1{font-size:1.4rem}}
.list a{display:flex;flex-direction:column;background:#fff;border:1px solid #ebe4ef;border-radius:16px;overflow:hidden;text-decoration:none;color:#26122f;box-shadow:0 7px 20px rgba(35,17,48,.055);height:100%}
.list img{width:100%;aspect-ratio:4/3;object-fit:cover;background:#f5eff7}.list .t{font-weight:700;padding:10px 12px 2px;line-height:1.25;font-size:.95rem}.list .p{color:#1c1222;font-weight:800;padding:2px 12px 0}.list .c{color:#756a7e;font-size:.82rem;padding:2px 12px 12px}
.links{display:flex;flex-wrap:wrap;gap:8px;padding:0;list-style:none;margin:0}.links a{display:inline-block;background:#fff;border:1px solid #e4d6ec;border-radius:999px;padding:7px 13px;text-decoration:none;font-size:.9rem;color:#4e2c62;font-weight:600}"""


def page_head(title, desc, url, robots="index,follow,max-image-preview:large", og_image=None, extra="", redirect=None):
    e = lambda s: html.escape(str(s), quote=True)
    # 14/11/2026 (SEO auto) : meta description ≤ 155 caractères (pages catégories / villes / pros)
    desc = str(desc or "")
    if len(desc) > 155:
        desc = desc[:154].rsplit(" ", 1)[0].rstrip(" ,;:.–-") + "…"
    if len(desc) < 120:  # 04/12/2026 (audit Bing) : complément pour atteindre une longueur utile
        desc = (desc.rstrip("… ") + ". Comparez les prix et contactez directement les vendeurs sur Abracadeal.").replace("..", ".")
        if len(desc) > 158:
            desc = desc[:154].rsplit(" ", 1)[0].rstrip(" ,;:.–-") + "…"
    og = (f'<meta property="og:image" content="{e(og_image)}">\n'
          f'<meta name="twitter:card" content="summary_large_image">\n') if og_image else ""
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
{human_redirect(redirect) if redirect else ''}
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="{robots}">
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<link rel="canonical" href="{e(url)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Abracadeal">
<meta property="og:locale" content="fr_FR">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(url)}">
{og}<link rel="icon" href="/favicon.ico?v=3" sizes="any">
{FONTS}
<style>{CSS}</style>
{HUMAN_LINKS}
{extra}
</head><body>
{HEADER}
<main>
"""


PAGE_FOOT = """</main>
<footer>Abracadeal — petites annonces partout en France · <a href="/annonces/">Toutes les catégories et villes</a> · <a href="/conseils/">Conseils</a> · <a href="/">Accueil</a> · Site réalisé par <a href="https://mycreativesite.fr/">MyCreativeSite</a></footer>
</body></html>
"""


def similar_section(similar, title="Annonces similaires"):
    if not similar:
        return ""
    return f'<section class="card"><h2>{html.escape(title)}</h2><ul class="list">' + "".join(listing_card(it) for it in similar) + "</ul></section>"


def snapshot(it):
    """Résumé de l'annonce gardé dans la page, pour produire la version « vendue » sans relire la base."""
    l = it["listing"]
    d = {k: l.get(k) for k in ("id", "title", "price", "city", "postal_code", "category", "seller_type")}
    d.update(cats=it["cats"], city_key=it["city_key"], crumbs=it["crumbs"][:-1])
    return base64.b64encode(json.dumps(d, ensure_ascii=False).encode()).decode()


def read_snapshot(index):
    m = re.search(r"<!-- snap:([A-Za-z0-9+/=]+) -->", open(index, encoding="utf-8").read())
    return json.loads(base64.b64decode(m.group(1))) if m else None


def page_html(listing, size, crumbs, ref_suffix="", similar=()):
    lid = listing["id"]
    e = lambda s: html.escape(str(s), quote=True)
    text, meta = parse_description(listing.get("description"), listing)
    title = display_title(listing)
    price = money(listing.get("price"))
    if price and listing.get("category") == "vacances":
        price += " / nuit"
    place = listing.get("city") or ""
    if place and listing.get("postal_code"):
        place += f" ({listing['postal_code']})"
    if place and near_city(listing):
        place += ", " + pres_de(near_city(listing))
    cat = CATEGORIES.get(listing.get("category"), "Annonces")
    page_url = f"{SITE}/annonce/{lid}/"
    app_url = f"{SITE}/?annonce={urllib.parse.quote(lid)}"
    head_title = seo_title(listing, meta) + ref_suffix
    specs = specs_of(listing, meta)
    key = {"Année", "Kilométrage", "Énergie", "Boîte de vitesses", "Surface", "Pièces", "Type de bien", "Transaction", "État"}
    spec_txt = ", ".join(v for k, v in specs if k in key)
    desc_src = " ".join(text.split())
    meta_desc = " · ".join(x for x in (title, price, place, spec_txt, desc_src) if x)
    meta_desc = (meta_desc[:155].rsplit(" ", 1)[0] + "…") if len(meta_desc) > 158 else meta_desc
    if len(meta_desc) < 120:  # 04/12/2026 (audit Bing : descriptions trop courtes) : complément quand l'annonce a peu de texte
        meta_desc += f". {cat} sur Abracadeal : photos, détails et contact direct avec le vendeur."
    if ref_suffix:
        meta_desc = (meta_desc[:140].rsplit(" ", 1)[0] if len(meta_desc) > 140 else meta_desc) + ref_suffix
    photos = photo_urls(listing)
    og_title = f"{title} - {price}" if price else title
    og_desc = " · ".join(x for x in (place, cat, "Abracadeal") if x)
    image = f"{page_url}apercu.jpg"
    seller = "Professionnel" if listing.get("seller_type") == "professionnel" else "Particulier"
    pro = PRO_PAGES.get(str(listing.get("owner_id") or "")) if listing.get("seller_type") == "professionnel" else None
    pro_link = (f'<p class="where">Vendu par <a href="/{e(pro["path"])}/">{e(pro.get("name") or "ce professionnel")}</a>'
                f'{" · voir ses " + str(int(pro["count"])) + " annonces" if int(pro.get("count") or 0) > 1 else ""}</p>') if pro else ""
    lazy = ' loading="lazy"'
    # 11/11/2026 (Anthony) : la 1re photo est servie sous abracadeal.fr (apercu.jpg), les suivantes restent chez le pro / R2
    gallery = "".join(f'<img src="{e(image if i == 0 else u)}" alt="{e(title)} – photo {i + 1}"{lazy if i else ""} width="800" height="600">'
                      for i, u in enumerate(photos))
    rows = "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in specs)
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
{HUMAN_TO_APP.replace("{lid}", e(lid))}
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="index,follow,max-image-preview:large">
<title>{e(head_title)} | Abracadeal</title>
<meta name="description" content="{e(meta_desc)}">
<link rel="canonical" href="{e(page_url)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Abracadeal">
<meta property="og:locale" content="fr_FR">
<meta property="og:title" content="{e(og_title)}">
<meta property="og:description" content="{e(og_desc)}">
<meta property="og:url" content="{e(page_url)}">
<meta property="og:image" content="{e(image)}">
<meta property="og:image:secure_url" content="{e(image)}">
<meta property="og:image:type" content="image/jpeg">
<meta property="og:image:width" content="{size[0]}">
<meta property="og:image:height" content="{size[1]}">
<meta property="og:image:alt" content="{e(title)}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{e(og_title)}">
<meta name="twitter:description" content="{e(og_desc)}">
<meta name="twitter:image" content="{e(image)}">
<link rel="icon" href="/favicon.ico?v=3" sizes="any">
{FONTS}
<style>{CSS}</style>
{HUMAN_LINKS}
{json_ld(listing, meta, photos, page_url, desc_src or head_title, crumbs)}
</head><body>
{HEADER}
<main>
{crumbs_html(crumbs)}
{f'<div class="gallery">{gallery}</div>' if gallery else ''}
{f'<p class="gallery-hint">{len(photos)} photos · faites glisser pour les voir</p>' if len(photos) > 1 else ''}
<span class="badge">{e(seller)} · {e(cat)}</span>
<h1>{e(title)}</h1>
{f'<p class="price">{e(price)}</p>' if price else ''}
{f'<p class="where">{PIN_SVG}{e(place)}</p>' if place else ''}
{pro_link}
<a class="cta" href="{e(app_url)}" rel="nofollow">Contacter le vendeur sur Abracadeal</a>
{f'<section class="card"><h2>Caractéristiques</h2><table>{rows}</table></section>' if rows else ''}
{f'<section class="card"><h2>Description</h2><div class="desc">{e(text)}</div></section>' if text else ''}
<a class="cta" href="{e(app_url)}" rel="nofollow">Voir l’annonce complète et contacter le vendeur</a>
{similar_section(similar)}
</main>
<footer>Annonce publiée sur <a href="{SITE}/">Abracadeal</a> — petites annonces partout en France · <a href="{SITE}/annonces/">Toutes les catégories et villes</a> · <a href="{SITE}/conseils/">Conseils pour acheter et vendre</a>. Les coordonnées du vendeur sont réservées aux membres connectés. · Site réalisé par <a href="https://mycreativesite.fr/">MyCreativeSite</a></footer>
</body></html>
"""


# ---------- Pages catégories / villes ----------

def hub_url(cat_slug=None, city_slug=None):
    return SITE + "/annonces/" + "".join(f"{s}/" for s in (cat_slug, city_slug) if s)


def listing_card(item):
    e = lambda s: html.escape(str(s), quote=True)
    l, photos = item["listing"], item["photos"]
    price = money(l.get("price"))
    if price and l.get("category") == "vacances":
        price += " / nuit"
    img = photos[0] if photos else DEFAULT_PHOTO
    if photos and os.path.exists(os.path.join(ROOT, str(l["id"]), "apercu.jpg")):
        img = f"/annonce/{l['id']}/apercu.jpg"  # 11/11/2026 : 1re photo sous notre adresse
    title = display_title(l)
    return (f'<li><a href="/annonce/{e(l["id"])}/"><img src="{e(img)}" alt="{e(title)}" loading="lazy" width="400" height="300">'
            f'<span class="t">{e(title)}</span>{f"<span class=p>{e(price)}</span>" if price else ""}'
            f'<span class="c">{e(l.get("city") or "")}</span></a></li>')


def hub_price_floor(sub, vehicles_only=False):
    """19/11/2026 : prix le plus bas des annonces d'une page (texte « 4 990 € »), vide si aucun prix.
    Rubrique véhicules : seules les annonces de vrais véhicules (marque renseignée) comptent, pas les pièces."""
    vals = []
    for it in sub:
        if vehicles_only and not (it["listing"].get("vehicle_make") or "").strip():
            continue
        try:
            v = float(it["listing"].get("price"))
            if v > 0:
                vals.append(v)
        except (TypeError, ValueError):
            pass
    if not vals:
        return ""
    vals.sort()
    med = vals[len(vals) // 2]
    vals = [v for v in vals if v >= med * 0.1] or vals  # pas de « dès 15 € » à cause d'une pièce détachée au milieu des véhicules
    return money(vals[0])


def hub_faq(h1, items):
    """29/11/2026 (GEO) : questions fréquentes + FAQPage JSON-LD sur les pages catégorie / ville, chiffres réels des annonces."""
    e = lambda s: html.escape(str(s), quote=True)
    qa = []
    vals = []
    for it in items:
        if it["listing"].get("category") == "vacances":
            continue
        try:
            v = float(it["listing"].get("price"))
            if v > 0:
                vals.append(v)
        except (TypeError, ValueError):
            pass
    cats = {it["listing"].get("category") for it in items}
    if len(cats) != 1 or "immobilier" in cats:  # pas de fourchette qui mélange ventes, locations ou rubriques différentes
        vals = []
    if len(vals) >= 3:
        vals.sort()
        med = vals[len(vals) // 2]
        vals = [v for v in vals if v >= med * 0.1] or vals
        qa.append((f"Quels sont les prix des annonces « {h1} » ?",
                   f"Sur Abracadeal, les {len(vals)} annonces avec un prix vont de {money(vals[0])} à {money(vals[-1])}, pour un prix médian de {money(vals[len(vals)//2])}. Les prix évoluent à chaque nouvelle annonce."))
    cities = []
    for it in items:
        c = (it["listing"].get("city") or "").strip()
        if c and c not in cities:
            cities.append(c)
    if len(cities) >= 2:
        qa.append((f"Dans quelles villes trouve-t-on ces annonces ?",
                   f"Notamment à {', '.join(cities[:6])}. Chaque annonce indique la ville du vendeur."))
    qa.append(("Comment contacter un vendeur ?",
               "Ouvrez l’annonce et utilisez la messagerie d’Abracadeal ou le téléphone du vendeur, particulier ou professionnel. Il n’y a pas de commission : la transaction se fait directement entre vous."))
    qa.append(("Publier une annonce sur Abracadeal, c’est payant ?",
               "Non, la publication d’une annonce est gratuite pour les particuliers. Les professionnels peuvent aussi diffuser leur stock gratuitement avec l’offre Pros Fondateurs."))
    if len(qa) < 3:
        return ""
    ld = {"@context": "https://schema.org", "@type": "FAQPage",
          "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in qa]}
    return ('<section class="card"><h2>Questions fréquentes</h2>'
            + "".join(f"<h3>{e(q)}</h3><p>{e(a)}</p>" for q, a in qa) + "</section>"
            + ld_script(ld))


def hub_guide_facts(h1, items):
    """21/12/2026 (SEO/AdSense) : bloc « En bref » propre à chaque page (chiffres réels des annonces) + guides utiles, pour que chaque page ville/rubrique ait un contenu unique et utile."""
    e = lambda s: html.escape(str(s), quote=True)
    ls = [it["listing"] for it in items]
    cats = {l.get("category") for l in ls}
    veh = [l for l in ls if l.get("vehicle_make")]
    parts = []
    if len(veh) >= 3 and len(veh) >= len(ls) * 0.6:
        from collections import Counter
        mk = Counter((lambda m: m.upper() if m.lower() in ("bmw", "ds", "mg", "byd", "vw", "gmc") else m.title())(str(l.get("vehicle_make")).strip()) for l in veh if l.get("vehicle_make")).most_common(5)
        fu = Counter(str(l.get("fuel") or "").strip().lower() for l in veh if l.get("fuel")).most_common(4)
        yrs = sorted(int(l["vehicle_year"]) for l in veh if str(l.get("vehicle_year") or "").isdigit() and 1950 < int(l["vehicle_year"]) < 2100)
        kms = sorted(int(float(l["mileage"])) for l in veh if l.get("mileage") not in (None, "") and str(l.get("mileage")).replace(".", "", 1).isdigit())
        auto = sum(1 for l in veh if "auto" in str(l.get("transmission") or "").lower())
        pro = sum(1 for l in ls if l.get("seller_type") == "professionnel")
        li = []
        if mk:
            li.append("Marques les plus présentes : " + ", ".join(f"{m} ({n})" for m, n in mk) + ".")
        if fu:
            li.append("Énergies : " + ", ".join(f"{f} ({n})" for f, n in fu) + ".")
        if len(yrs) >= 3:
            li.append(f"Années : de {yrs[0]} à {yrs[-1]} (année médiane {yrs[len(yrs)//2]}).")
        if len(kms) >= 3:
            li.append(f"Kilométrage médian : {kms[len(kms)//2]:,} km".replace(",", " ") + f" ; {sum(1 for k in kms if k <= 50000)} véhicule(s) à moins de 50 000 km.")
        if auto:
            li.append(f"{auto} véhicule(s) en boîte automatique.")
        li.append(f"{pro} annonce(s) de professionnels vérifiés (SIRET) et {len(ls) - pro} de particuliers.")
        parts.append('<section class="card"><h2>En bref</h2><ul>' + "".join(f"<li>{e(x)}</li>" for x in li) + "</ul></section>")
        guides = [("Acheter une voiture d’occasion : les 10 points à vérifier", "/conseils/acheter-voiture-occasion.html"),
                  ("Vos garanties quand vous achetez chez un garage", "/conseils/garantie-voiture-occasion-garage.html"),
                  ("Vendre sa voiture à un particulier : papiers et démarches", "/conseils/vendre-voiture-particulier.html"),
                  ("Repérer les arnaques et payer sans risque", "/conseils/eviter-arnaques-petites-annonces.html")]
    elif "immobilier" in cats and len(cats) == 1:
        guides = [("Vendre un logement : les diagnostics obligatoires", "/conseils/diagnostics-vente-immobiliere.html"),
                  ("Repérer les arnaques et payer sans risque", "/conseils/eviter-arnaques-petites-annonces.html")]
    else:
        guides = [("Repérer les arnaques et payer sans risque", "/conseils/eviter-arnaques-petites-annonces.html"),
                  ("Tous nos conseils pour acheter et vendre", "/conseils/")]
    parts.append('<section class="card"><h2>Nos conseils</h2><ul class="links">' + "".join(f'<li><a href="{u}">{e(n)}</a></li>' for n, u in guides) + "</ul></section>")
    return "\n".join(parts)

def hub_page(title, h1, intro, desc, url, crumbs, items, links_title, links, redirect=None):
    e = lambda s: html.escape(str(s), quote=True)
    robots = "index,follow" if items else "noindex,follow"
    shown = items[:MAX_HUB_LISTINGS]
    item_list = {"@context": "https://schema.org", "@type": "ItemList", "numberOfItems": len(shown),
                 "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f'{SITE}/annonce/{it["listing"]["id"]}/'}
                                     for i, it in enumerate(shown)]}
    extra = ld_script(breadcrumb_ld(crumbs)) + ("\n" + ld_script(item_list) if shown else "")
    body = [crumbs_html(crumbs), f"<h1>{e(h1)}</h1>", f'<p class="intro">{e(intro)}</p>']
    if shown:
        n = len(items)
        body.append(f'<p class="intro"><strong>{n} annonce{"s" if n > 1 else ""} en ligne.</strong></p>')
        body.append('<ul class="list">' + "".join(listing_card(it) for it in shown) + "</ul>")
    else:
        body.append('<p class="card">Aucune annonce en ligne pour le moment dans cette rubrique. '
                    '<a href="/">Découvrir toutes les annonces sur Abracadeal</a> ou <a href="/">déposer une annonce</a>.</p>')
    if shown:
        body.append(hub_guide_facts(h1, items))
        body.append(hub_faq(h1, items))
    if links:
        body.append(f'<section class="card"><h2>{e(links_title)}</h2><ul class="links">'
                    + "".join(f'<li><a href="{e(u)}">{e(n)}</a></li>' for n, u in links) + "</ul></section>")
    return page_head(title, desc, url, robots=robots, extra=extra, redirect=redirect) + "\n".join(body) + "\n" + PAGE_FOOT


def build_hubs(items):
    """Retourne {chemin relatif: (html, indexable)} et, pour chaque annonce, ses liens de fil d'Ariane."""
    for it in items:
        it["city_key"] = city_key(it["listing"].get("city"))
        it["cats"] = [h[0] for h in HUB_CATEGORIES if h[3](it["listing"], it["meta"])]

    # Villes : noms d'affichage les plus fréquents, villes « cœur » toujours présentes
    counts, names = {}, {}
    for it in items:
        k = it["city_key"]
        if not k or k in RESERVED_SLUGS:
            continue
        counts[k] = counts.get(k, 0) + 1
        names.setdefault(k, {})
        c = re.sub(r"\s+\d+\s*(e|er|eme|ème)?\s*$", "", (it["listing"].get("city") or "").strip(), flags=re.I)
        names[k][c] = names[k].get(c, 0) + 1
    cities = dict(CORE_CITIES)
    for k, n in counts.items():
        if n >= MIN_LISTINGS_FOR_CITY and k not in cities:
            cities[k] = french_city(max(names[k].items(), key=lambda kv: (kv[1], kv[0]))[0])

    cat_info = {h[0]: h for h in HUB_CATEGORIES}
    by_cat = {h[0]: [it for it in items if h[0] in it["cats"]] for h in HUB_CATEGORIES}
    by_city = {k: [it for it in items if it["city_key"] == k] for k in cities}
    # Agglomérations : la page de la grande ville reprend aussi les annonces des communes voisines.
    agglo_text = {}
    for k, (aname, members, prefixes, atext) in AGGLOS.items():
        keys = {city_key(m) for m in members}
        its = [it for it in items if it["city_key"] in keys or
               any(str(it["listing"].get("postal_code") or "").startswith(px) for px in prefixes)]
        if len(its) >= MIN_LISTINGS_FOR_AGGLO or k in CORE_CITIES:
            cities[k] = aname
            by_city[k] = its
            agglo_text[k] = atext
    # Départements (hors Paris, déjà regroupé) : « Immobilier dans les Pyrénées-Atlantiques », « Maisons à vendre en Gironde »…
    loc = {}
    for code, (dname, dphrase) in DEPTS.items():
        if code == "75":
            continue
        k = city_key(dname)
        if not k or k in cities or k in RESERVED_SLUGS:
            continue
        its = [it for it in items if str(it["listing"].get("postal_code") or "").strip()[:2] == code]
        if len(its) >= MIN_LISTINGS_FOR_DEPT:
            cities[k] = f"{dname} ({code})"
            by_city[k] = its
            loc[k] = dphrase
            agglo_text[k] = f"{dphrase[0].upper()}{dphrase[1:]} ({code}), dans toutes les communes du département."
    at = lambda k: loc.get(k) or f"à {cities[k]}"
    cats = [h[0] for h in HUB_CATEGORIES if h[0] in CORE_CATEGORIES or by_cat[h[0]]]

    pages, meta = {}, {}
    ids_of = lambda its: frozenset(str(it["listing"]["id"]) for it in its)
    kind_of = lambda k: "dept" if k in loc else ("agglo" if k in agglo_text and k in AGGLOS else "commune")
    home = ("Accueil", SITE + "/")
    root = ("Toutes les annonces", hub_url())
    city_links = lambda cat=None: [(f"{cat_info[cat][1]} {at(k)}" if cat else f"Annonces {at(k)}",
                                    hub_url(cat, k)) for k in sorted(cities, key=lambda k: cities[k])
                                   if (not cat and (k in CORE_CITIES or by_city[k])) or
                                   (cat and (cat in CORE_CATEGORIES and k in CORE_CITIES or any(cat in it["cats"] for it in by_city[k])))]

    # Page racine /annonces/
    links = [(cat_info[c][1], hub_url(c)) for c in cats] + city_links()
    pages[""] = (hub_page("Petites annonces par catégorie et par ville | Abracadeal",
                          "Petites annonces par catégorie et par ville",
                          "Toutes les annonces en ligne sur Abracadeal, classées par catégorie et par ville : voitures d’occasion, "
                          "motos, immobilier, locations de vacances, high-tech et bien plus, publiées par des particuliers et des professionnels.",
                          "Parcourez les petites annonces Abracadeal par catégorie (voitures d’occasion, motos, immobilier...) et par ville (Cannes, Nice, Marseille...).",
                          hub_url(), [home, root], items, "Catégories et villes", links, redirect=app_target()), bool(items))
    meta[""] = (ids_of(items), "root")

    # Catégories
    for c in cats:
        slug, name, plural, _, intro = cat_info[c]
        its = by_cat[c]
        pages[c] = (hub_page(f"{name} : annonces entre particuliers et pros | Abracadeal", f"{name}",
                             intro, f"{name} : {len(its)} annonce{'s' if len(its) > 1 else ''} en ligne sur Abracadeal. {intro[:110].rsplit(' ', 1)[0]}…",
                             hub_url(c), [home, root, (name, hub_url(c))], its, f"{name} par ville", city_links(c), redirect=app_target(c)), bool(its))
        meta[c] = (ids_of(its), "cat")

    # Villes et catégorie + ville
    for k, cname in cities.items():
        A = at(k)
        app_city = None if k in loc else cname
        its = by_city[k]
        if not its and k not in CORE_CITIES:
            continue
        ctext = agglo_text.get(k) or CITY_TEXT.get(k, f"{cname} et ses environs.")
        cat_links = [(f"{cat_info[c][1]} {A}", hub_url(c, k)) for c in cats
                     if (c in CORE_CATEGORIES and k in CORE_CITIES) or any(c in it["cats"] for it in its)]
        pages[k] = (hub_page(f"Petites annonces {A} : auto, moto, immobilier | Abracadeal",
                             f"Petites annonces {A}",
                             (f"Achetez et vendez près de chez vous : toutes les petites annonces publiées {A}, dans toutes les communes du département." if k in loc else f"Achetez et vendez près de chez vous : toutes les petites annonces publiées à {ctext}"),
                             f"Petites annonces {A} : {len(its)} annonce{'s' if len(its) > 1 else ''} de particuliers et de professionnels "
                             f"(voitures, motos, immobilier, high-tech...) sur Abracadeal.",
                             hub_url(None, k), [home, root, (f"Annonces {A}", hub_url(None, k))], its,
                             f"Rubriques {A}", cat_links, redirect=app_target(None, app_city)), bool(its))
        meta[k] = (ids_of(its), kind_of(k))
        for c in cats:
            sub = [it for it in its if c in it["cats"]]
            if not sub and not (c in CORE_CATEGORIES and k in CORE_CITIES):
                continue
            slug, name, plural, _, intro = cat_info[c]
            lo = hub_price_floor(sub, vehicles_only=(c == "vehicules"))  # 19/11/2026 (SEO) : « dès X € » dans le titre et la description → meilleur taux de clic
            pages[f"{c}/{k}"] = (hub_page(
                f"{name} {A}{' dès ' + lo if lo else ''} | Abracadeal", f"{name} {A}",
                f"Les {plural} {A}, dans toutes les communes du département. {intro}" if k in loc else f"Les {plural} à {ctext} {intro}",
                f"{name} {A} : {len(sub)} annonce{'s' if len(sub) > 1 else ''} de {plural}{' dès ' + lo if lo else ''}, publiée{'s' if len(sub) > 1 else ''} "
                f"par des particuliers et des professionnels sur Abracadeal, sans commission.",
                hub_url(c, k), [home, root, (name, hub_url(c)), (cname, hub_url(c, k))], sub,
                f"Autres rubriques {A}", [(n, u) for n, u in cat_links if u != hub_url(c, k)], redirect=app_target(c, app_city)), bool(sub))
            meta[f"{c}/{k}"] = (ids_of(sub), "cat+" + kind_of(k))

    # Fil d'Ariane de chaque annonce : catégorie la plus précise, puis ville si elle a sa page
    for it in items:
        l = it["listing"]
        crumbs = [home]
        main_cat = it["cats"][0] if it["cats"] else None
        if main_cat:
            crumbs.append((cat_info[main_cat][1], hub_url(main_cat)))
            if f"{main_cat}/{it['city_key']}" in pages:
                crumbs.append((cities[it["city_key"]], hub_url(main_cat, it["city_key"])))
        elif it["city_key"] in pages and it["city_key"] in cities:
            crumbs.append((f"Annonces à {cities[it['city_key']]}", hub_url(None, it["city_key"])))
        crumbs.append((display_title(l), f"{SITE}/annonce/{l['id']}/"))
        it["crumbs"] = crumbs
    canon = dedupe_hubs(pages, meta)
    # Fil d'Ariane des annonces : directement vers la page principale (et non vers une page fusionnée)
    by_url = {hub_rel_url(r): hub_rel_url(k) for r, k in canon.items()}
    label_of = lambda k: cities.get(k.split("/")[-1], "") if "/" in k else ""
    for it in items:
        fixed = []
        for name, url in it["crumbs"]:
            if url in by_url:
                k = next(k for r, k in canon.items() if hub_rel_url(r) == url)
                name, url = (label_of(k) or name), by_url[url]
            if not fixed or fixed[-1][1] != url:
                fixed.append((name, url))
        it["crumbs"] = fixed
    return pages


# 15/11/2026 (audit SEO, accord d'Anthony) : Google ne doit pas voir plusieurs pages avec exactement les mêmes annonces
# (ex. « Angers », « Les Ponts-de-Cé », « Maine-et-Loire » et « Voitures d'occasion à Angers » = les 120 mêmes voitures),
# ni des pages quasi vides. Pages de moins de MIN_HUB_INDEX annonces : noindex + hors sitemap.
# Pages identiques : une seule reste (la plus recherchée : catégorie + grande ville > catégorie + commune > catégorie + département
# > grande ville > commune > département) ; les autres pointent vers elle (canonical) et sortent du sitemap.
MIN_HUB_INDEX = 3
# 19/11/2026 (SEO) : l'audit du 15/11 avait sorti de Google des pages qu'il montrait déjà (Terrains Pyrénées-Atlantiques
# 216 impressions, Véhicules à Cannes 4 clics…). Les pages listées dans data/google-seen-pages.txt restent indexées dès 1 annonce.
def _google_seen():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "google-seen-pages.txt"), encoding="utf-8") as f:
            return {l.strip().strip("/") for l in f if l.strip() and not l.startswith("#")}
    except OSError:
        return set()

def _already_indexable(subdir):
    """07/12/2026 (Search Console : Tesla Model Y, DS 7 E-Tense, voitures à Cannes… passées en « noindex » le 04/12 en
    retombant sous 3 annonces) : une page déjà proposée à Google (fichier actuel en « index,follow ») le reste tant
    qu'elle a au moins 1 annonce. Anthony : ne jamais retirer de Google une page qu'il a déjà vue."""
    out = set()
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    for dp, _, files in os.walk(os.path.join(root, subdir)):
        if "index.html" in files:
            try:
                with open(os.path.join(dp, "index.html"), encoding="utf-8") as f:
                    head = f.read(4000)
            except OSError:
                continue
            if '<meta name="robots" content="index,follow"' in head:
                out.add(os.path.relpath(dp, root).replace(os.sep, "/").strip("/"))
    return out
GOOGLE_SEEN = _google_seen()
STICKY_INDEX = _already_indexable("annonces")
HUB_PRIORITY = {"root": 100, "cat": 90, "cat+agglo": 70, "cat+commune": 60, "cat+dept": 50, "agglo": 45, "commune": 40, "dept": 30}


def hub_rel_url(rel):
    return f"{SITE}/annonces/{rel + '/' if rel else ''}"


def dedupe_hubs(pages, meta):
    groups = {}
    for rel, (ids, kind) in meta.items():
        if rel in pages and pages[rel][1] and ids and kind not in ("root",):
            groups.setdefault(ids, []).append(rel)
    canon = {}
    for ids, rels in groups.items():
        if len(rels) < 2:
            continue
        # à égalité, la catégorie la plus précise gagne (« Voitures d'occasion » avant « Véhicules »)
        catsize = lambda r: len(meta.get(r.split("/")[0], (frozenset(), ""))[0]) if "/" in r else 10 ** 9
        catpos = lambda r: next((i for i, h in enumerate(HUB_CATEGORIES) if h[0] == r.split("/")[0]), 99) if "/" in r else 99
        rels.sort(key=lambda r: (-HUB_PRIORITY.get(meta[r][1], 0), catsize(r), catpos(r), len(r), r))
        for r in rels[1:]:
            # 27/11/2026 : une page que Google montre déjà (data/google-seen-pages.txt) n'est jamais fusionnée dans une autre
            # (ex. « terrains à vendre Pyrénées-Atlantiques » : 145 impressions, était renvoyée vers « terrains à vendre »).
            if meta[r][1] != "cat" and ("annonces/" + r) not in GOOGLE_SEEN:  # une catégorie entière reste toujours indexable
                canon[r] = rels[0]
    for rel, (ids, kind) in meta.items():
        if rel not in pages or kind == "root":
            continue
        content, indexable = pages[rel]
        if not indexable:
            continue
        if len(ids) < MIN_HUB_INDEX and not (ids and (("annonces/" + rel) in GOOGLE_SEEN or ("annonces/" + rel) in STICKY_INDEX)):
            content = content.replace('<meta name="robots" content="index,follow">', '<meta name="robots" content="noindex,follow">', 1)
            pages[rel] = (content, False)
        elif rel in canon:
            content = content.replace(f'<link rel="canonical" href="{hub_rel_url(rel)}">',
                                      f'<link rel="canonical" href="{hub_rel_url(canon[rel])}">', 1)
            pages[rel] = (content, False)
    # Liens internes : plus aucune liste ne pointe vers une page fusionnée (on garde le lien vers la page principale).
    dead = {hub_rel_url(r) for r in canon if r in pages and not pages[r][1]}
    for rel in list(pages):
        content, indexable = pages[rel]
        for u in dead:
            content = re.sub(r'<li><a href="' + re.escape(u) + r'">[^<]*</a></li>', "", content)
        pages[rel] = (content, indexable)
    return {r: k for r, k in canon.items() if r in pages and not pages[r][1]}


# 30/11/2026 (Anthony : « je veux plus voir page non trouvée, problème d'indexation ») : plus aucune adresse publiée
# ne renvoie d'erreur 404. Une page qui n'a plus lieu d'être (annonce supprimée ou vendue depuis 30 jours, page ville vidée)
# devient une redirection immédiate vers la page la plus proche : Google la classe « page avec redirection » (normal),
# plus « introuvable (404) ». Ces petites pages restent définitivement (marque GONE_MARK).
GONE_MARK = "<!-- gone -->"


def gone_html(target, label):
    e = lambda s: html.escape(str(s), quote=True)
    return ('<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Page déplacée | Abracadeal</title>'
            f'<link rel="canonical" href="{e(target)}"><meta http-equiv="refresh" content="0; url={e(target)}">'
            f'<script>location.replace({json.dumps(target)})</script></head><body>'
            f'<p>Cette page n’est plus disponible. <a href="{e(target)}">{e(label)}</a></p></body></html>\n{GONE_MARK}\n')


def is_gone(path):
    try:
        with open(path, encoding="utf-8") as f:
            return GONE_MARK in f.read()
    except OSError:
        return False


def write_if_changed(path, content):
    old = open(path, encoding="utf-8").read() if os.path.exists(path) else None
    if old != content:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return True
    return False


def old_lastmods(path):
    """14/11/2026 (SEO auto) : <lastmod> des pages catégories / Auto / pros = date du dernier vrai changement de la page
    (gardée d'un passage à l'autre tant que la page ne change pas)."""
    try:
        txt = open(path, encoding="utf-8").read()
    except OSError:
        return {}
    return dict(re.findall(r"<loc>([^<]+)</loc><lastmod>([^<]+)</lastmod>", txt))


def lastmod_tag(loc, changed, old):
    d = old.get(loc) if not changed else None
    return f"<lastmod>{d or datetime.date.today().isoformat()}</lastmod>"


def write_hubs(pages):
    keep, changed = set(), {}
    old_lm = old_lastmods(SITEMAP_HUBS)
    for rel, (content, _) in pages.items():
        folder = os.path.join(HUBS, *rel.split("/")) if rel else HUBS
        keep.add(os.path.normpath(folder))
        changed[rel] = write_if_changed(os.path.join(folder, "index.html"), content)
    # Pages catégories / villes qui n'ont plus lieu d'être : redirection vers la page parente (plus de 404, 30/11/2026)
    for dirpath, dirnames, filenames in os.walk(HUBS, topdown=False):
        norm = os.path.normpath(dirpath)
        if norm not in keep and "index.html" in filenames:
            idx = os.path.join(dirpath, "index.html")
            if not is_gone(idx):
                rel = os.path.relpath(dirpath, HUBS).replace(os.sep, "/")
                parts = rel.split("/")
                parent = "/".join(parts[:-1])
                while parent and parent not in pages:
                    parent = "/".join(parent.split("/")[:-1])
                write_if_changed(idx, gone_html(hub_rel_url(parent), "Voir les annonces"))
        if norm != os.path.normpath(HUBS) and not os.listdir(dirpath):
            os.rmdir(dirpath)
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for rel in sorted(pages):
        if pages[rel][1]:
            loc = f"{SITE}/annonces/{rel + '/' if rel else ''}"
            lines.append(f"  <url><loc>{loc}</loc>{lastmod_tag(loc, changed[rel], old_lm)}</url>")
    lines.append("</urlset>")
    write_if_changed(SITEMAP_HUBS, "\n".join(lines) + "\n")


def write_sitemap(entries):
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">']
    for lid, lastmod, photos in entries:
        # 11/11/2026 (Anthony) : une seule image par annonce, sous notre adresse (aperçu = 1re photo)
        img = f"<image:image><image:loc>{SITE}/annonce/{lid}/apercu.jpg</image:loc></image:image>" if photos and os.path.exists(os.path.join(ROOT, lid, "apercu.jpg")) else ""
        lines.append(f"  <url><loc>{SITE}/annonce/{lid}/</loc><lastmod>{lastmod}</lastmod>{img}</url>")
    lines.append("</urlset>")
    write_if_changed(SITEMAP, "\n".join(lines) + "\n")


RETRY_IMG = set()
_LOGO_MD5 = None


def logo_jpg(folder):
    """05/12/2026 : vrai si apercu.jpg est le logo par défaut (photo de l'annonce pas récupérée)."""
    global _LOGO_MD5
    jpg = os.path.join(folder, "apercu.jpg")
    if not os.path.exists(jpg):
        return False
    if _LOGO_MD5 is None:
        try:
            _LOGO_MD5 = hashlib.md5(to_jpeg(fetch(DEFAULT_PHOTO))[0]).hexdigest()
        except Exception:
            _LOGO_MD5 = "aa135a1f17b37e92992d160d72499651"
    return hashlib.md5(open(jpg, "rb").read()).hexdigest() in (_LOGO_MD5, "aa135a1f17b37e92992d160d72499651")


def jpeg_for(lid, src, folder, img_sig):
    """Réutilise l'aperçu existant si la photo principale n'a pas changé (évite de le retélécharger)."""
    index, jpg = os.path.join(folder, "index.html"), os.path.join(folder, "apercu.jpg")
    if os.path.exists(index) and os.path.exists(jpg) and f"<!-- img:{img_sig} -->" in open(index, encoding="utf-8").read():
        with Image.open(jpg) as im:
            return None, im.size
    if FIXTURE:
        return placeholder_jpeg()
    # 05/12/2026 : 171 annonces avaient le logo en photo principale (photo R2 momentanément illisible au moment du build,
    # jamais retentée). 3 essais espacés ; en cas d'échec, logo provisoire marqué « img:retry » → nouvel essai au build suivant.
    last = None
    for attempt in range(3):
        try:
            if attempt:
                time.sleep(attempt)
            return to_jpeg(fetch(src))
        except Exception as exc:
            last = exc
    print(f"photo {lid}: {last}", file=sys.stderr)
    RETRY_IMG.add(lid)
    return to_jpeg(fetch(DEFAULT_PHOTO))


def similar_for(cats, ckey, items, exclude=None, n=MAX_SIMILAR):
    """Annonces en ligne proches : même catégorie + même ville, puis même catégorie, puis même ville, puis récentes."""
    main_cat = cats[0] if cats else None
    tiers = [lambda it: main_cat and main_cat in it["cats"] and ckey and it["city_key"] == ckey,
             lambda it: main_cat and main_cat in it["cats"],
             lambda it: ckey and it["city_key"] == ckey,
             lambda it: True]
    out, seen = [], {exclude}
    for test in tiers:
        for it in items:
            lid = str(it["listing"]["id"])
            if lid not in seen and test(it):
                out.append(it)
                seen.add(lid)
                if len(out) >= n:
                    return out
    return out


def sold_page_html(snap, reason, since, size, similar):
    e = lambda s: html.escape(str(s), quote=True)
    lid = snap["id"]
    title = (snap.get("title") or "Annonce").strip()
    page_url = f"{SITE}/annonce/{lid}/"
    state = "vendue" if reason == "sold" else "expirée"
    city = snap.get("city") or ""
    cats = snap.get("cats") or []
    cat_name = next((h[1] for h in HUB_CATEGORIES if cats and h[0] == cats[0]), CATEGORIES.get(snap.get("category"), "Annonces"))
    crumbs = [tuple(c) for c in (snap.get("crumbs") or [("Accueil", SITE + "/")])] + [(title, page_url)]
    more = [(f"Toutes les annonces : {cat_name}", hub_url(cats[0]))] if cats else []
    if cats and snap.get("city_key"):
        more.insert(0, (f"{cat_name} à {city}", hub_url(cats[0], snap["city_key"])))
    more.append(("Toutes les catégories et villes", hub_url()))
    image = f"{page_url}apercu.jpg"
    desc = f"Cette annonce ({title}{', ' + city if city else ''}) est {state}. Découvrez des annonces similaires sur Abracadeal."
    head = page_head(f"Annonce {state} : {title} | Abracadeal", desc, page_url, robots="noindex,follow", extra=(
        f'<meta property="og:image" content="{e(image)}">\n<meta property="og:image:width" content="{size[0]}">\n'
        f'<meta property="og:image:height" content="{size[1]}">\n<meta name="twitter:card" content="summary_large_image">'))
    links = "".join(f'<li><a href="{e(u)}">{e(n)}</a></li>' for n, u in more)
    return head + f"""{crumbs_html(crumbs)}
<span class="badge">Annonce {e(state)}</span>
<h1>{e(title)}</h1>
<p class="where">{PIN_SVG + e(city) + ' · ' if city else ''}{e(cat_name)}</p>
<div class="gallery"><img src="apercu.jpg" alt="{e(title)}" width="{size[0]}" height="{size[1]}" style="filter:grayscale(.6);opacity:.8"></div>
<section class="card"><h2>Cette annonce n’est plus disponible</h2>
<p>{'Le vendeur a indiqué que cet article est vendu.' if reason == 'sold' else 'Cette annonce a expiré et n’est plus en ligne.'}
Voici des annonces proches qui pourraient vous intéresser.</p></section>
{similar_section(similar)}
<section class="card"><h2>Continuer la recherche</h2><ul class="links">{links}</ul></section>
<section class="card"><h2>Vous avez quelque chose à vendre ?</h2>
<p>Publiez votre annonce gratuitement sur Abracadeal, en quelques minutes.</p>
<a class="cta" href="{e(DEPOSIT_URL)}" rel="nofollow">Déposer une annonce gratuitement</a></section>
""" + PAGE_FOOT


def main():
    listings = active_listings()
    unavailable = unavailable_listings()
    os.makedirs(ROOT, exist_ok=True)
    existing = [n for n in os.listdir(ROOT) if os.path.isdir(os.path.join(ROOT, n)) and not is_gone(os.path.join(ROOT, n, "index.html"))]
    # Garde-fou : si Supabase renvoie soudain beaucoup moins d'annonces (panne, règle d'accès modifiée),
    # on ne supprime pas tout le site d'un coup. Forcer avec ABRACA_ALLOW_MASS_REMOVAL=1.
    still = len(listings) + len(set(unavailable) & set(existing))
    if len(existing) >= 20 and still < len(existing) * 0.5 and not os.environ.get("ABRACA_ALLOW_MASS_REMOVAL"):
        sys.exit(f"Arrêt de sécurité : {still} annonces à garder contre {len(existing)} pages existantes.")

    items = []
    for listing in listings:
        lid = str(listing["id"])
        if not re.fullmatch(r"[0-9a-fA-F-]{36}", lid):
            continue
        text, meta = parse_description(listing.get("description"), listing)
        items.append({"listing": listing, "meta": meta, "photos": photo_urls(listing)})

    pages = build_hubs(items)
    titles = {}
    for it in items:
        t = seo_title(it["listing"], it["meta"])
        titles[t] = titles.get(t, 0) + 1

    keep, made, failed, entries = set(), 0, 0, []
    for it in items:
        listing, photos = it["listing"], it["photos"]
        lid = str(listing["id"])
        keep.add(lid)
        folder = os.path.join(ROOT, lid)
        src = photos[0] if photos else DEFAULT_PHOTO
        lastmod = (listing.get("updated_at") or listing.get("created_at") or datetime.date.today().isoformat())[:10]
        entries.append((lid, lastmod, photos))
        ref = f" · réf. {lid[:8]}" if titles[seo_title(listing, it["meta"])] > 1 else ""
        similar = similar_for(it["cats"], it["city_key"], items, exclude=lid)
        sim_sig = [(s["listing"]["id"], s["listing"].get("title"), s["listing"].get("price"), s["listing"].get("city"), s["photos"][:1])
                   for s in similar]
        payload = {k: v for k, v in listing.items() if k not in ("listing_photos", "updated_at", "expires_at")}
        sig = hashlib.sha256(json.dumps([VERSION, photos, payload, it["crumbs"], ref, sim_sig, PRO_PAGES.get(str(listing.get("owner_id") or ""))], sort_keys=True, default=str).encode()).hexdigest()[:16]
        img_sig = hashlib.sha256(("w1200|" + src).encode()).hexdigest()[:16]  # 18/11/2026 : « w1200| » = aperçus refaits à 1200 px de large
        index = os.path.join(folder, "index.html")
        if os.path.exists(index):
            cur = open(index, encoding="utf-8").read()
            retry = "<!-- img:retry -->" in cur or bool(photos and logo_jpg(folder))
            if f"<!-- sig:{sig} -->" in cur and not retry:
                continue
            if retry and f"<!-- img:{img_sig} -->" in cur:  # logo à la place de la photo : on retélécharge
                open(index, "w", encoding="utf-8").write(cur.replace(f"<!-- img:{img_sig} -->", "<!-- img:retry -->"))
        try:
            jpeg, size = jpeg_for(lid, src, folder, img_sig)
        except Exception as exc:
            print(f"defaut {lid}: {exc}", file=sys.stderr)
            failed += 1
            continue
        os.makedirs(folder, exist_ok=True)
        if jpeg is not None:
            with open(os.path.join(folder, "apercu.jpg"), "wb") as f:
                f.write(jpeg)
        with open(index, "w", encoding="utf-8") as f:
            f.write(page_html(listing, size, it["crumbs"], ref, similar)
                    + f"<!-- sig:{sig} -->\n<!-- img:{'retry' if lid in RETRY_IMG else img_sig} -->\n<!-- snap:{snapshot(it)} -->\n")
        made += 1

    # Annonces vendues / expirées depuis moins de 30 jours : page « plus disponible » (noindex), hors sitemap
    sold = 0
    for lid, (reason, since) in unavailable.items():
        folder = os.path.join(ROOT, lid)
        index, jpg = os.path.join(folder, "index.html"), os.path.join(folder, "apercu.jpg")
        if lid in keep or not re.fullmatch(r"[0-9a-fA-F-]{36}", lid) or not os.path.exists(index) or not os.path.exists(jpg):
            continue
        try:
            snap = read_snapshot(index)
        except Exception:
            snap = None
        if not snap:
            continue
        similar = similar_for(snap.get("cats") or [], snap.get("city_key"), items, exclude=lid)
        sig = hashlib.sha256(json.dumps([VERSION, reason, [s["listing"]["id"] for s in similar], snap], sort_keys=True,
                                        default=str).encode()).hexdigest()[:16]
        keep.add(lid)
        if f"<!-- unavailable:{sig} -->" in open(index, encoding="utf-8").read():
            continue
        with Image.open(jpg) as im:
            size = im.size
        with open(index, "w", encoding="utf-8") as f:
            f.write(sold_page_html(snap, reason, since, size, similar)
                    + f"<!-- unavailable:{sig} -->\n<!-- snap:{base64.b64encode(json.dumps(snap, ensure_ascii=False).encode()).decode()} -->\n")
        sold += 1

    removed = 0
    for name in os.listdir(ROOT):
        folder = os.path.join(ROOT, name)
        if not os.path.isdir(folder) or name in keep:
            continue
        index = os.path.join(folder, "index.html")
        if is_gone(index):
            continue  # redirection déjà en place, gardée
        # 30/11/2026 : plus de 404 — l'adresse redirige vers la page catégorie (+ ville) la plus proche
        target, label = SITE + "/", "Voir les annonces sur Abracadeal"
        try:
            snap = read_snapshot(index) if os.path.exists(index) else None
        except Exception:
            snap = None
        if snap:
            ck = snap.get("city_key")
            for c in (snap.get("cats") or []):
                if ck and f"{c}/{ck}" in pages and pages[f"{c}/{ck}"][1]:
                    target, label = hub_url(c, ck), "Voir les annonces similaires"; break
            else:
                for c in (snap.get("cats") or []):
                    if c in pages:
                        target, label = hub_url(c), "Voir les annonces similaires"; break
        if re.fullmatch(r"[0-9a-fA-F-]{36}", name):
            shutil.rmtree(folder)
            os.makedirs(folder, exist_ok=True)
            with open(index, "w", encoding="utf-8") as f:
                f.write(gone_html(target, label))
        else:
            shutil.rmtree(folder)
        removed += 1
    active_ids = {str(it["listing"]["id"]) for it in items}
    write_sitemap([e for e in entries if e[0] in active_ids and os.path.exists(os.path.join(ROOT, e[0], "index.html"))])
    write_hubs(pages)
    print(f"{len(listings)} annonces en ligne · {made} pages (re)générées · {sold} pages « vendue/expirée » mises à jour · "
          f"{removed} supprimées · {failed} échecs · {len(pages)} pages catégories/villes "
          f"({sum(1 for p in pages.values() if p[1])} indexables)")


if __name__ == "__main__":
    main()
