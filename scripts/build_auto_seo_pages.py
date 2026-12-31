"""Génère les hubs SEO Auto à partir des annonces publiques actives.
Phase 1 : marques, marque+modèle, énergie et budgets. Aucun contenu inventé.
"""
import datetime, html, json, os, re, shutil, sys, unicodedata, urllib.parse, urllib.request
import abraca_gzip  # noqa: F401  (21/11/2026 : lectures Supabase compressées)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_share_pages import CSS as SITE_CSS, FONTS, HEADER, HUMAN_LINKS  # même apparence que le reste du site

SITE="https://abracadeal.fr"
SUPABASE_URL="https://jplzvxmpbpjssyinozap.supabase.co"
SUPABASE_KEY="sb_publishable_lUCkpzyw0kQCs9AWraNjzw_2CoT0JeF"
BASE=os.path.join(os.path.dirname(os.path.abspath(__file__)),"..")
ROOT=os.path.join(BASE,"auto")
SITEMAP=os.path.join(BASE,"sitemap-auto.xml")
BUDGETS=[(5000,"moins-de-5000-euros"),(10000,"moins-de-10000-euros"),(12000,"moins-de-12000-euros"),(15000,"moins-de-15000-euros"),(20000,"moins-de-20000-euros")]  # 30/12/2026 : 12 000 et 15 000 € (requêtes Google « voiture occasion 12000 euros »)
FUELS={"diesel":"Diesel","essence":"Essence","electrique":"Électrique","électrique":"Électrique","hybride":"Hybride","hybride rechargeable":"Hybride rechargeable"}

def slug(s):
    s=unicodedata.normalize("NFKD",str(s or "")).encode("ascii","ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+","-",s).strip("-")

def fetch_listings():
    # 09/12/2026 (quota egress) : catalogue déjà lu par build_share_pages dans la même exécution (champs inclus).
    try:
        sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
        from build_share_pages import cached_active_listings
        keep=("id","title","price","city","vehicle_make","vehicle_model","vehicle_year","mileage","fuel","created_at","updated_at","description")
        rows=[{k:r.get(k) for k in keep} for r in cached_active_listings() if r.get("category")=="vehicules"]
        if rows: return rows
    except Exception as exc:
        print("cache catalogue indisponible :",exc)
    return fetch_listings_direct()

def fetch_listings_direct():
    now=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    fields="id,title,price,city,vehicle_make,vehicle_model,vehicle_year,mileage,fuel,created_at,updated_at,description"
    rows=[]; start=0
    while True:
        q=urllib.parse.urlencode({"select":fields,"status":"eq.active","visibility_scope":"eq.public","revision_of":"is.null","category":"eq.vehicules","or":f"(expires_at.is.null,expires_at.gt.{now})","order":"created_at.desc"})
        req=urllib.request.Request(f"{SUPABASE_URL}/rest/v1/listings?{q}",headers={"apikey":SUPABASE_KEY,"Range-Unit":"items","Range":f"{start}-{start+999}"})
        with urllib.request.urlopen(req,timeout=60) as r: data=json.loads(r.read())
        rows+=data
        if len(data)<1000: return rows
        start+=1000

def money(v):
    try:return f"{int(float(v)):,} €".replace(","," ")
    except:return ""


def offer(items):
    """19/11/2026 (SEO) : chiffres réels pour les titres/descriptions (nombre, prix mini/maxi, villes) → meilleur taux de clic dans Google."""
    prices=[]
    for x in items:
        try:
            v=float(x.get("price"))
            if v>0: prices.append(v)
        except: pass
    cities=[]
    for x in items:
        c=(x.get("city") or "").strip()
        if c and c not in cities: cities.append(c)
    n=len(items)
    lo=money(min(prices)) if prices else ""
    hi=money(max(prices)) if prices else ""
    rng=(f"à {lo}" if lo==hi else f"de {lo} à {hi}") if lo else ""
    return n,lo,rng,cities[:3]

def esc(s): return html.escape(str(s or ""),quote=True)

# 19/11/2026 (SEO) : repères généraux sur les modèles que Google montre déjà (Search Console : Fabia 124 impressions,
# Corsa 103, DS 3 Crossback 100, Mokka 98, Crossland 97…). Faits connus et stables sur le modèle, rien sur les annonces.
MAKE_GUIDES={
 "abarth":"Abarth est la marque sportive de Fiat, connue pour ses versions musclées de la Fiat 500 (595, 695) et, depuis 2023, pour l’Abarth 500e électrique.",
 "alfa-romeo":"Alfa Romeo est la marque sportive italienne du groupe Stellantis, fondée en 1910 à Milan. Ses modèles phares en occasion : Giulietta, Giulia, Stelvio et le SUV compact Tonale.",
 "audi":"Audi est la marque premium du groupe Volkswagen, basée à Ingolstadt. Sa transmission intégrale quattro et ses gammes A (berlines), Q (SUV), S et RS (sportives) et e-tron (électriques) en font une valeur sûre en occasion.",
 "bmw-motorrad":"BMW Motorrad est la division moto de BMW, réputée pour ses bicylindres boxer et sa gamme GS de motos de voyage, parmi les plus vendues d’Europe.",
 "bmw":"BMW est le constructeur premium bavarois, connu pour ses berlines à propulsion (Séries 1 à 8), ses SUV X, ses sportives M et ses électriques i (i3, i4, iX).",
 "cadillac":"Cadillac est la marque de luxe américaine du groupe General Motors, rare en France : la plupart des modèles en occasion sont importés, avec de gros moteurs essence.",
 "chevrolet":"Chevrolet est la marque grand public de General Motors. Elle a quitté le marché européen en 2015 ; en France on trouve surtout des Spark, Aveo, Cruze, Captiva et des importations américaines comme la Camaro ou la Corvette.",
 "citroen":"Citroën est la marque française du groupe Stellantis, connue pour le confort de ses suspensions. Ses modèles les plus courants en occasion : C3, C4, C5 Aircross, Berlingo et les utilitaires Jumpy et Jumper.",
 "cupra":"Cupra, d’abord nom des versions sportives de Seat, est devenue une marque à part entière en 2018 : Formentor, Born (électrique), Leon et Ateca.",
 "dacia":"Dacia, marque roumaine du groupe Renault, propose les voitures neuves parmi les moins chères d’Europe : Sandero, Duster, Jogger, Spring (électrique). Simples et robustes, elles gardent bien leur valeur en occasion.",
 "dodge":"Dodge est une marque américaine du groupe Stellantis, connue pour ses muscle cars (Challenger, Charger) ; les modèles vendus en France sont surtout des importations.",
 "ds":"DS Automobiles est la marque premium française de Stellantis, issue de Citroën en 2015 : DS 3, DS 4, DS 7 et DS 9, avec de nombreuses versions hybrides rechargeables E-Tense.",
 "ducati":"Ducati est le constructeur de motos sportives italien, propriété d’Audi : Panigale, Monster, Multistrada et Scrambler.",
 "fiat":"Fiat est le constructeur italien du groupe Stellantis, connu pour ses citadines : 500, Panda, Tipo, et l’utilitaire Ducato, très utilisé pour les camping-cars.",
 "ford":"Ford est le constructeur américain présent en Europe depuis plus d’un siècle : Fiesta et Focus (arrêtées), Puma et Kuga, Mustang, et les utilitaires Transit et Ranger, parmi les plus vendus.",
 "harley-davidson":"Harley-Davidson est le constructeur de motos américain fondé en 1903, emblématique des customs à bicylindre en V : Sportster, Softail, Touring (Electra Glide, Street Glide).",
 "honda":"Honda est un constructeur japonais réputé pour sa fiabilité, en voiture (Jazz, Civic, CR-V, HR-V, en hybride) comme en moto (CB, Africa Twin, scooters).",
 "hummer":"Hummer était la marque de gros 4x4 de General Motors (H1, H2, H3), arrêtée en 2010 puis relancée en électrique sous le nom GMC Hummer EV. Les modèles en France sont des importations rares.",
 "hyundai":"Hyundai est le constructeur coréen, avec une gamme large et bien équipée : i10, i20, i30, Tucson, Kona et Ioniq 5 électrique. Sa garantie de 5 ans suit la voiture en cas de revente.",
 "iveco":"Iveco est le constructeur italien de véhicules utilitaires et de camions, dont le Daily, grand fourgon très répandu chez les artisans et pour les camping-cars.",
 "jaguar":"Jaguar est la marque de luxe britannique du groupe Tata, associée à Land Rover : XE, XF, F-Pace, F-Type et l’I-Pace électrique.",
 "jeep":"Jeep est la marque américaine de 4x4 du groupe Stellantis : Wrangler, Grand Cherokee, Compass, Renegade et Avenger.",
 "kawasaki":"Kawasaki est un constructeur japonais de motos, connu pour ses sportives Ninja, ses roadsters Z et ses trails Versys.",
 "keeway":"Keeway est une marque de motos et scooters à petit prix, surtout présente en 125 cm³.",
 "kia":"Kia est le constructeur coréen du groupe Hyundai : Picanto, Rio, Ceed, Sportage, Niro et EV6. Sa garantie de 7 ans (ou 150 000 km) suit la voiture en cas de revente, un vrai plus en occasion.",
 "land-rover":"Land Rover est la marque britannique de 4x4 de luxe du groupe Tata : Defender, Discovery et la gamme Range Rover (Evoque, Velar, Sport).",
 "lexus":"Lexus est la marque de luxe de Toyota, pionnière de l’hybride haut de gamme : CT, UX, NX, RX, réputées pour leur fiabilité.",
 "mazda":"Mazda est un constructeur japonais connu pour ses moteurs essence Skyactiv et son roadster MX-5 : Mazda2, Mazda3, CX-30, CX-5.",
 "mercedes":"Mercedes-Benz est le constructeur premium allemand : Classes A, C, E et S, SUV GLA à GLS, sportives AMG, électriques EQ et la Classe V, très prisée des chauffeurs VTC.",
 "mercedes-benz":"Mercedes-Benz est le constructeur premium allemand : Classes A, C, E et S, SUV GLA à GLS, sportives AMG, électriques EQ et la Classe V, très prisée des chauffeurs VTC.",
 "mg-motor":"MG, ancienne marque britannique aujourd’hui propriété du chinois SAIC, propose des voitures bien équipées à prix serrés : MG4 électrique, ZS, HS hybride rechargeable.",
 "mini":"Mini est la marque britannique du groupe BMW : Mini 3 et 5 portes, Cabrio, Clubman et Countryman, en essence, hybride et électrique.",
 "mitsubishi":"Mitsubishi est un constructeur japonais connu pour ses 4x4 et SUV (Outlander hybride rechargeable, Eclipse Cross, ASX) et son pick-up L200.",
 "nissan":"Nissan est le constructeur japonais allié à Renault : Micra, Juke, Qashqai (pionnier du SUV compact), X-Trail, Leaf électrique et la sportive GT-R.",
 "opel":"Opel est le constructeur allemand du groupe Stellantis depuis 2017 : Corsa, Astra, Mokka, Grandland et l’utilitaire Vivaro.",
 "peugeot":"Peugeot est le constructeur français du groupe Stellantis : 208, 2008, 308, 3008 et 5008, plus les utilitaires Partner et Expert, parmi les voitures les plus vendues en France.",
 "porsche":"Porsche est le constructeur de voitures de sport allemand du groupe Volkswagen : 911, 718 Boxster et Cayman, Cayenne, Macan, Panamera et Taycan électrique. Les Porsche gardent une très bonne cote en occasion.",
 "renault":"Renault est le premier constructeur français : Clio, Captur, Mégane, Austral, Scenic, Arkana et la R5 électrique, plus les utilitaires Kangoo, Trafic et Master.",
 "seat":"Seat est la marque espagnole du groupe Volkswagen : Ibiza, Leon, Arona, Ateca et Tarraco, qui partagent leurs moteurs avec Volkswagen et Skoda.",
 "shelby":"Shelby American, fondée par Carroll Shelby, prépare des Ford Mustang hautes performances (GT350, GT500) ; les modèles en France sont rares et recherchés.",
 "skoda":"Skoda est la marque tchèque du groupe Volkswagen, réputée pour son rapport prix / espace : Fabia, Octavia, Superb, Kamiq, Karoq, Kodiaq et Enyaq électrique.",
 "suzuki":"Suzuki est un constructeur japonais spécialiste des petites voitures et des 4x4 compacts (Swift, Ignis, Vitara, Jimny), ainsi que des motos (GSX, V-Strom).",
 "tesla":"Tesla est le constructeur américain de voitures 100 % électriques : Model 3, Model Y (fabriquée en Allemagne), Model S et Model X, avec mises à jour à distance et réseau de Superchargeurs.",
 "toyota":"Toyota est le premier constructeur mondial, pionnier de l’hybride avec la Prius : Yaris, Corolla, C-HR, RAV4, Land Cruiser et le pick-up Hilux, réputés pour leur fiabilité.",
 "volkswagen":"Volkswagen est le premier constructeur européen : Polo, Golf, T-Roc, Tiguan, Passat, ID.3 et ID.4 électriques, et les utilitaires Transporter et Caddy.",
 "volvo":"Volvo est le constructeur suédois, propriété du chinois Geely, réputé pour la sécurité : XC40, XC60, XC90, V60 et V90, avec de nombreuses versions hybrides rechargeables et électriques.",
 "diesel":"Le diesel reste intéressant pour les gros rouleurs (plus de 15 000 km par an) grâce à sa faible consommation. Vérifiez la vignette Crit’Air (2 pour les diesels récents) si vous roulez dans une zone à faibles émissions (ZFE).",
 "essence":"L’essence convient aux petits et moyens rouleurs et aux trajets urbains. Les moteurs récents (Crit’Air 1) sont autorisés dans toutes les zones à faibles émissions.",
 "electrique":"Une voiture électrique d’occasion coûte peu à l’usage et bénéficie de la vignette Crit’Air 0. Vérifiez l’état de santé de la batterie (SoH) et l’autonomie réelle avant d’acheter.",
 "hybride":"L’hybride (simple ou rechargeable) réduit la consommation en ville. Une hybride rechargeable n’est vraiment économique que si on la recharge souvent ; vérifiez la garantie de la batterie.",
 "moins-de-5000-euros":"Sous 5 000 €, privilégiez une voiture simple et bien entretenue, avec un contrôle technique de moins de 6 mois, un carnet d’entretien suivi et un rapport Histovec gratuit.",
 "moins-de-10000-euros":"Entre 5 000 et 10 000 €, on trouve des citadines et compactes récentes bien entretenues. Comparez le kilométrage, l’historique d’entretien et la vignette Crit’Air.",
 "moins-de-12000-euros":"Autour de 10 000 à 12 000 €, on trouve beaucoup de citadines et de compactes de 5 à 8 ans, souvent encore bien équipées. Comparez le kilométrage, les factures d’entretien et la date du prochain contrôle technique.",
 "moins-de-15000-euros":"Jusqu’à 15 000 €, les compactes récentes et les petits SUV deviennent accessibles, parfois en boîte automatique. Chez un garage, la garantie légale de conformité de 2 ans s’applique : demandez aussi ce que couvre la garantie commerciale.",
 "moins-de-20000-euros":"Sous 20 000 €, l’offre est large : SUV compacts, familiales récentes, hybrides. Vérifiez si la garantie constructeur court encore et demandez les factures d’entretien.",
}
MODEL_GUIDES={
 "nissan/qashqai":"Le Nissan Qashqai a lancé la mode des SUV compacts en Europe en 2007. La 2e génération (2014-2021) est très répandue en occasion ; la 3e (depuis 2021) est en hybride léger ou e-Power, où le moteur essence sert seulement à produire l’électricité.",
 "nissan/juke":"Le Nissan Juke est un petit SUV urbain au style marqué. La 1re génération (2010-2019) est la plus courante en occasion ; la 2e (depuis 2019) est plus spacieuse et existe en hybride.",
 "nissan/x-trail":"Le Nissan X-Trail est le grand SUV familial de Nissan, proposé selon les versions avec 7 places et transmission intégrale. La dernière génération est en hybride e-Power.",
 "volkswagen/t-roc":"Le Volkswagen T-Roc est un SUV compact lancé en 2017, entre le T-Cross et le Tiguan. Il existe en essence, diesel, en version sportive R et en cabriolet.",
 "volkswagen/touran":"Le Volkswagen Touran est un monospace compact, disponible en 5 ou 7 places. Pratique et robuste, c’est un classique des familles en occasion.",
 "volkswagen/caddy":"Le Volkswagen Caddy est un petit utilitaire et ludospace. En version fourgon pour les pros ou en version passagers pour les familles, c’est un modèle très demandé en occasion.",
 "volkswagen/california":"Le Volkswagen California est le van aménagé de Volkswagen, avec toit relevable et couchage, basé sur le Transporter puis le Multivan. Il garde une forte cote en occasion.",
 "volkswagen/id-4":"Le Volkswagen ID.4 est un SUV 100 % électrique lancé en 2021. Avant d’acheter, vérifiez la taille de la batterie de la version et son état de santé (SoH).",
 "toyota/yaris-cross":"Le Toyota Yaris Cross est le petit SUV dérivé de la Yaris, lancé en 2021, surtout vendu en hybride, une technologie réputée pour sa fiabilité et sa faible consommation en ville.",
 "toyota/corolla":"La Toyota Corolla est l’une des voitures les plus vendues au monde. Revenue en Europe en 2019 à la place de l’Auris, elle est surtout proposée en hybride, en berline, 5 portes ou break Touring Sports.",
 "toyota/auris":"La Toyota Auris est la compacte de Toyota de 2007 à 2019, remplacée ensuite par la Corolla. La version hybride est très recherchée en occasion pour sa fiabilité.",
 "renault/kadjar":"Le Renault Kadjar est un SUV compact produit de 2015 à 2022, cousin technique du Nissan Qashqai. Il a été remplacé par le Renault Austral.",
 "renault/austral":"Le Renault Austral est le SUV compact de Renault lancé en 2022 pour succéder au Kadjar. Il est proposé en hybride léger et en full hybride E-Tech.",
 "audi/q5":"L’Audi Q5 est le SUV premium de taille moyenne d’Audi, lancé en 2008. Souvent en transmission quattro, il existe aussi en hybride rechargeable et en version sportive SQ5.",
 "bmw/x5":"Le BMW X5 est le grand SUV premium de BMW, lancé en 1999. En occasion, on le trouve surtout en diesel et en hybride rechargeable, avec transmission intégrale xDrive.",
 "bmw/x6":"Le BMW X6 est la version coupé du X5, avec un toit fuyant. Lancé en 2008, il est presque toujours en transmission intégrale xDrive.",
 "bmw/x4":"Le BMW X4 est la version coupé du X3, lancée en 2014. Il partage sa mécanique et sa transmission intégrale xDrive avec le X3.",
 "mini/cooper":"La Mini Cooper est la version la plus connue de la Mini moderne, produite par BMW depuis 2001. Elle existe en 3 portes, 5 portes et cabriolet, en essence et en électrique (Cooper SE puis Cooper E).",
 "mercedes/vito":"Le Mercedes Vito est l’utilitaire moyen de Mercedes, en fourgon ou en version passagers (Tourer). Il partage sa base avec le Classe V, plus luxueux.",
 "mercedes/classe-s":"La Mercedes Classe S est la grande berline de luxe de Mercedes, souvent la première à recevoir les nouvelles technologies de la marque. En occasion, vérifiez bien l’historique d’entretien, coûteux sur ce type de voiture.",
 "peugeot/boxer":"Le Peugeot Boxer est le grand utilitaire de Peugeot, cousin du Citroën Jumper et du Fiat Ducato. Il existe en plusieurs longueurs et hauteurs, en fourgon, plateau ou base de camping-car.",
 "peugeot/e-2008":"Le Peugeot e-2008 est la version 100 % électrique du SUV 2008. Avant d’acheter, vérifiez la capacité de la batterie de la version et son état de santé (SoH).",
 "peugeot/traveller":"Le Peugeot Traveller est la version passagers de l’Expert, jusqu’à 8 ou 9 places selon les versions. Il est très utilisé par les familles nombreuses et les chauffeurs privés.",
 "fiat/panda":"La Fiat Panda est une petite citadine 5 portes simple et pratique, avec des versions 4x4 réputées. C’est une valeur sûre pour un petit budget.",
 "fiat/500x":"La Fiat 500X est le petit SUV qui reprend le style de la Fiat 500, lancé en 2014, cousin technique de la Jeep Renegade.",
 "jaguar/xe":"La Jaguar XE est la berline compacte premium de Jaguar, lancée en 2015 face à la BMW Série 3 et à la Mercedes Classe C. Sa structure est en grande partie en aluminium et elle a surtout reçu des 4 cylindres Ingenium diesel et essence. Restylée en 2019, elle n’est plus produite depuis 2024.",
 "bmw/z4":"Le BMW Z4 est le roadster deux places de BMW, lancé en 2002. La 3e génération (G29), sortie en 2019, a été développée avec la Toyota GR Supra, en 4 ou 6 cylindres essence.",
 "dacia/dokker":"Le Dacia Dokker est le ludospace de Dacia, vendu de 2012 à 2021 en version passagers et en fourgonnette utilitaire (Dokker Van). Simple et très logeable, il a été remplacé par le Dacia Jogger côté familial.",
 "porsche/boxster":"Le Porsche Boxster est le roadster à moteur central de Porsche, lancé en 1996, cousin découvrable du Cayman. Depuis 2016 (génération 982), il s’appelle 718 Boxster, avec des 4 cylindres turbo puis des 6 cylindres sur les versions GTS 4.0 et Spyder.",
 "honda/civic":"La Honda Civic est la compacte de Honda, produite depuis 1972. La 11e génération, en Europe depuis 2022, n’existe qu’en hybride e:HEV ; la Type R en est la version sportive.",
 "ford/ranger":"Le Ford Ranger est le pick-up de Ford, très répandu en Europe chez les artisans et à la campagne. La génération lancée en 2022 existe en simple, super et double cabine, avec une version sportive Raptor et une hybride rechargeable.",
 "suzuki/sx4-s-cross":"Le Suzuki SX4 S-Cross est un SUV compact vendu de 2013 à 2021, avec une transmission intégrale AllGrip en option, apprécié pour sa fiabilité. Il a été remplacé par le Suzuki S-Cross.",
 "bmw/serie-7":"La BMW Série 7 est la grande limousine de luxe de BMW depuis 1977. La 7e génération (G70), lancée en 2022, existe aussi en 100 % électrique sous le nom d’i7.",
 "mitsubishi/eclipse-cross":"Le Mitsubishi Eclipse Cross est un SUV compact lancé en 2018, surtout vendu en Europe en hybride rechargeable à quatre roues motrices. En 2025, son nom a été repris pour un SUV 100 % électrique dérivé du Renault Scenic.",
 "audi/a1":"L’Audi A1 est la citadine premium d’Audi, lancée en 2010. La 2e génération (2018) n’existe qu’en 5 portes Sportback et en essence, aussi en version surélevée A1 allstreet (ex-citycarver).",
 "bmw/m2":"La BMW M2 est le coupé sportif compact de BMW M, à propulsion et 6 cylindres en ligne. La 1re génération (F87) a été vendue de 2016 à 2021 ; la 2e (G87), lancée en 2023, dépasse les 450 ch.",
 "bmw/i3":"La BMW i3 est une citadine 100 % électrique vendue de 2013 à 2022, à carrosserie en fibre de carbone et portes arrière antagonistes. Elle a existé avec un petit moteur essence prolongateur d’autonomie (REx).",
 "ds/ds-7":"Le DS 7 (DS 7 Crossback jusqu’en 2022) est le SUV familial de la marque premium DS, lancé en 2018. Il existe en essence, diesel et hybride rechargeable E-Tense, jusqu’à 360 ch en quatre roues motrices.",
 "alfa-romeo/tonale":"L’Alfa Romeo Tonale est le SUV compact d’Alfa Romeo, lancé en 2022, en hybride léger et en hybride rechargeable Q4 à quatre roues motrices. Il partage sa base avec le Jeep Compass.",
 "citroen/c4-picasso":"Le Citroën C4 Picasso est le monospace compact de Citroën, vendu de 2006 à 2018 en 5 places et en Grand C4 Picasso 7 places, rebaptisés ensuite C4 SpaceTourer. Très lumineux grâce à son grand pare-brise panoramique.",
 "mini/mini":"La Mini est la citadine emblématique de la marque Mini (groupe BMW), relancée en 2001, en 3 portes, 5 portes ou cabriolet, avec des versions Cooper, Cooper S et John Cooper Works. Depuis 2024, la Mini Cooper existe aussi en 100 % électrique.",
 "volkswagen/nouvelle-coccinelle":"La Volkswagen New Beetle (1998-2011), puis la Coccinelle (2011-2019), sont les héritières modernes de la Coccinelle originale, en coupé ou cabriolet. Elles sont construites sur la base de la Golf de leur époque.",
 "harley-davidson/electra-glide":"La Harley-Davidson Electra Glide est la grande routière de la famille Touring de Harley-Davidson, avec carénage avant « batwing » et valises, produite depuis 1965. Elle est équipée du gros bicylindre en V Milwaukee-Eight depuis 2017.",
 "harley-davidson/softail":"La gamme Softail de Harley-Davidson regroupe des customs dont la suspension arrière est cachée sous la selle pour imiter un cadre rigide. Depuis 2018, Softail et Dyna ont été fusionnés sur un nouveau cadre, avec les modèles Fat Boy, Street Bob, Heritage, Low Rider…",
 "bmw/serie-2":"La BMW Série 2 regroupe plusieurs modèles : le coupé et le cabriolet à propulsion, le monospace Active Tourer et la berline Gran Coupé à traction. Le coupé de 2e génération (G42) est sorti en 2022.",
 "renault/rafale":"Le Renault Rafale est le SUV coupé haut de gamme de Renault, lancé en 2024, en hybride E-Tech de 200 ch puis en hybride rechargeable de 300 ch à quatre roues motrices.",
 "mercedes/classe-ml":"Le Mercedes Classe M (ML) est le grand SUV de Mercedes, produit de 1997 à 2015 aux États-Unis. Il a été rebaptisé GLE en 2015 ; les ML 250 et 350 BlueTEC diesel sont les plus répandus en occasion.",
 "suzuki/celerio":"La Suzuki Celerio est une petite citadine économique vendue en Europe de 2014 à 2020, avec un 3 cylindres essence 1.0. Simple et sobre, elle convient pour un premier véhicule ou la ville.",
 "renault/renault-5-e-tech":"La Renault 5 E-Tech est la citadine 100 % électrique de Renault, lancée en 2024 avec un style inspiré de la R5 de 1972. Elle a été élue Voiture de l’année 2025 et existe en version sportive Alpine A290.",
 "nissan/gt-r":"La Nissan GT-R (R35) est la supercar de Nissan, lancée en 2007, avec un V6 biturbo de 3,8 litres et quatre roues motrices. Sa production a pris fin en 2025, ce qui en fait un modèle recherché.",
 "mini/clubman":"La Mini Clubman est le break de Mini, reconnaissable à ses deux portes arrière battantes. La 2e génération, vendue de 2015 à 2024, n’a pas été remplacée.",
 "kia/rio":"La Kia Rio est la citadine de Kia. La 4e génération, vendue en Europe de 2017 à 2023, a existé en essence et en diesel. Elle bénéficie de la garantie Kia de 7 ans, qui suit la voiture en cas de revente.",
 "ford/kuga":"Le Ford Kuga est le SUV compact de Ford, lancé en 2008. La 3e génération, sortie en 2020, a été l’une des hybrides rechargeables les plus vendues en Europe ; elle existe aussi en hybride simple et en essence.",
 "bmw/serie-4":"La BMW Série 4 est la déclinaison coupé, cabriolet et Gran Coupé 5 portes de la Série 3, lancée en 2013. La 2e génération (2020) se reconnaît à sa grande calandre verticale ; la Gran Coupé existe en électrique (i4).",
 "dacia/sandero":"La Dacia Sandero est la citadine à petit prix de Dacia (groupe Renault), l’une des voitures les plus vendues en Europe. La 3e génération, lancée fin 2020, existe en essence TCe et en bicarburation essence-GPL (ECO-G), ainsi qu’en version Stepway au look baroudeur.",
 "peugeot/5008":"Le Peugeot 5008 est le SUV familial 7 places de Peugeot. Monospace de 2009 à 2016, il est devenu un SUV en 2017. La 3e génération, lancée en 2024, existe en hybride et en 100 % électrique (E-5008).",
 "audi/a3":"L’Audi A3 est la compacte premium d’Audi, proposée en Sportback 5 portes et en berline. La 4e génération est sortie en 2020, avec une version hybride rechargeable (TFSI e) et des versions sportives S3 et RS 3.",
 "mercedes/classe-c":"La Mercedes Classe C est la berline familiale premium de Mercedes, aussi vendue en break. La génération W205 (2014-2021) a été remplacée par la W206, dont tous les moteurs sont électrifiés (hybride léger ou rechargeable).",
 "mercedes/classe-e":"La Mercedes Classe E est la grande routière de Mercedes, en berline ou en break, très prisée des chauffeurs VTC et des taxis pour son confort. La génération W213 (2016-2023) a été remplacée en 2023 par la W214.",
 "bmw/serie-1":"La BMW Série 1 est la compacte de BMW. Elle était à propulsion jusqu’en 2019 ; la 3e génération (F40) passe à la traction. Une nouvelle génération, restylée en profondeur, est sortie en 2024.",
 "kia/sportage":"Le Kia Sportage est le SUV compact de Kia. La 5e génération, lancée en 2022, existe en essence, diesel, hybride et hybride rechargeable. La garantie constructeur Kia de 7 ans (ou 150 000 km) suit la voiture en cas de revente.",
 "volkswagen/t-cross":"Le Volkswagen T-Cross est le petit SUV de Volkswagen, dérivé de la Polo et lancé en 2019, uniquement en essence (1.0 TSI, 1.5 TSI). Sa banquette arrière coulissante permet de choisir entre place aux jambes et volume de coffre.",
 "renault/scenic":"Le Renault Scénic a été le monospace compact de référence de 1996 à 2022 (aussi en Grand Scénic 7 places). Depuis 2024, le Scenic E-Tech est un SUV 100 % électrique, élu Voiture de l’année 2024.",
 "renault/arkana":"Le Renault Arkana est un SUV au profil de coupé, lancé en Europe en 2021, en hybride E-Tech ou en essence à hybridation légère. Il est fabriqué en Corée du Sud.",
 "citroen/c4":"La Citroën C4 est la compacte de Citroën. La 3e génération, lancée en 2020 avec un style de crossover surélevé, existe en essence, diesel et 100 % électrique (ë-C4), ainsi qu’en version allongée C4 X.",
 "fiat/500":"La Fiat 500 est la citadine rétro de Fiat, relancée en 2007 sur le modèle de la 500 de 1957. Elle a existé en essence (dont une hybride légère 1.0 depuis 2020) et en cabriolet ; la 500e 100 % électrique est sortie en 2020.",
 "audi/q3":"L’Audi Q3 est le SUV compact premium d’Audi, lancé en 2011. La 2e génération (2018) existe aussi en Q3 Sportback au profil de coupé, et en hybride rechargeable ; une 3e génération a été présentée en 2025.",
 "audi/q2":"L’Audi Q2 est le plus petit SUV d’Audi, lancé en 2016 et restylé en 2020. Il partage sa base technique avec l’Audi A3 et la Volkswagen T-Roc.",
 "bmw/x1":"Le BMW X1 est le SUV compact de BMW. La 3e génération, lancée en 2022, existe en essence, diesel, hybride rechargeable et en 100 % électrique sous le nom d’iX1.",
 "citroen/c3-aircross":"Le Citroën C3 Aircross est le SUV urbain de Citroën. La 1re génération (2017-2024) a été remplacée par un modèle plus grand, disponible jusqu’à 7 places et en électrique (ë-C3 Aircross).",
 "citroen/c5-aircross":"Le Citroën C5 Aircross est le SUV familial de Citroën lancé en 2018, réputé pour son confort de suspension et ses trois sièges arrière indépendants. Il existe en essence, diesel et hybride rechargeable.",
 "seat/ateca":"Le Seat Ateca est le SUV compact de Seat, lancé en 2016, cousin des Skoda Karoq et Volkswagen Tiguan. Une version sportive a été vendue sous le nom de Cupra Ateca.",
 "ford/puma":"Le Ford Puma est le petit SUV de Ford, lancé en 2019, surtout en essence EcoBoost à hybridation légère. Son coffre cache un bac profond et lavable sous le plancher. Une version 100 % électrique, le Puma Gen-E, est sortie en 2025.",
 "skoda/octavia":"La Skoda Octavia est la grande compacte familiale de Skoda (groupe Volkswagen), en berline à hayon ou en break Combi, connue pour son très grand coffre. La 4e génération est sortie en 2020 ; la version sportive s’appelle RS.",
 "mercedes/glc":"Le Mercedes GLC est le SUV familial premium de Mercedes, aussi proposé en GLC Coupé. La 1re génération (2015-2022) a été remplacée par une 2e génération, avec de nombreuses versions hybrides rechargeables.",
 "mercedes/gla":"Le Mercedes GLA est le SUV compact de Mercedes, dérivé de la Classe A. La 2e génération est sortie en 2020 ; sa version 100 % électrique s’appelle EQA.",
 "mercedes/cla":"La Mercedes CLA est un coupé 4 portes dérivé de la Classe A, aussi proposé en break Shooting Brake. La 2e génération est sortie en 2019 ; une nouvelle génération, électrique ou hybride, est arrivée en 2025.",
 "porsche/macan":"Le Porsche Macan est le SUV compact de Porsche, lancé en 2014 et devenu son modèle le plus vendu. Depuis 2024, le nouveau Macan est 100 % électrique ; les versions essence ne sont plus vendues neuves en Europe, ce qui soutient leur cote en occasion.",
 "renault/trafic":"Le Renault Trafic est le fourgon utilitaire moyen de Renault, aussi décliné en minibus jusqu’à 9 places. La 3e génération, lancée en 2014, a été vendue sous d’autres noms : Nissan NV300 puis Primastar, Fiat Talento.",
 "nissan/nv300":"Le Nissan NV300 est un fourgon utilitaire moyen vendu de 2016 à 2021, jumeau du Renault Trafic (même moteurs diesel dCi), aussi en minibus. Il a été remplacé par le Nissan Primastar.",
 "volkswagen/transporter":"Le Volkswagen Transporter est l’utilitaire emblématique de Volkswagen depuis 1950 (le « Combi »). Les T5, T6 (2015) et T6.1 (2019) existent en fourgon, en minibus Caravelle et en van aménagé California. Le T7 de 2024 partage sa base avec le Ford Transit Custom.",
 "ford/transit":"Le Ford Transit est le grand fourgon utilitaire de Ford depuis 1965, l’un des plus vendus d’Europe, en fourgon, châssis-cabine ou minibus. Il existe aussi en 100 % électrique (E-Transit).",
 "opel/vivaro":"L’Opel Vivaro est le fourgon utilitaire moyen d’Opel. Depuis 2019, il partage sa base avec les Peugeot Expert, Citroën Jumpy et Toyota Proace, et existe en électrique (Vivaro Electric) ; le Vivaro précédent était un cousin du Renault Trafic.",
 "kia/ceed":"La Kia Ceed est la compacte de Kia, fabriquée en Slovaquie, aussi proposée en break SW et en ProCeed au profil de shooting brake. La 3e génération est sortie en 2018 ; la garantie Kia de 7 ans suit la voiture en cas de revente.",
 "mercedes/classe-b":"La Mercedes Classe B est le monospace compact de Mercedes, plus haut et plus logeable que la Classe A dont il dérive. La 3e génération est sortie en 2019, avec une version hybride rechargeable (B 250 e).",
 "ford/transit-connect-tourneo-connect":"Le Ford Transit Connect est le petit utilitaire de Ford ; sa version passagers s’appelle Tourneo Connect, jusqu’à 7 places. Depuis 2022, ils sont construits sur la base du Volkswagen Caddy.",
 "renault/kangoo":"Le Renault Kangoo est le ludospace et petit utilitaire de Renault depuis 1997. Trois générations se sont succédé (1997, 2008, 2021), en version familiale ou fourgonnette (Kangoo Van), avec des moteurs essence, diesel et une version 100 % électrique.",
 "toyota/yaris":"La Toyota Yaris est la citadine de Toyota depuis 1999, fabriquée en France à Onnaing (Nord) depuis 2001. La version hybride est apparue en 2012 sur la troisième génération ; la quatrième, lancée en 2020, est surtout vendue en hybride.",
 "peugeot/308":"La Peugeot 308 est la compacte de Peugeot depuis 2007, en berline 5 portes et en break SW. La deuxième génération (2013) a été élue Voiture de l’année 2014 ; la troisième, lancée en 2021, ajoute des versions hybrides rechargeables et une version électrique (e-308).",
 "citroen/c3":"La Citroën C3 est la citadine de Citroën depuis 2002. La troisième génération (2016) se reconnaît à ses protections latérales Airbump ; la quatrième, lancée en 2024, existe aussi en version 100 % électrique (ë-C3).",
 "volkswagen/tiguan":"Le Volkswagen Tiguan est le SUV compact de Volkswagen depuis 2007. La deuxième génération (2016) a été déclinée en version longue à sept places (Tiguan Allspace) ; la troisième est arrivée en 2024, en essence, diesel et hybride rechargeable.",
 "peugeot/108":"La Peugeot 108 est la petite citadine de Peugeot lancée en 2014 pour remplacer la 107. Construite en République tchèque avec ses jumelles Citroën C1 et Toyota Aygo, elle existe en 3 ou 5 portes et en version Top! à toit en toile, avec des moteurs essence trois cylindres (1.0 et 1.2 PureTech).",
 "peugeot/expert":"Le Peugeot Expert est le fourgon compact de Peugeot depuis 1995, jumeau du Citroën Jumpy. La troisième génération, lancée en 2016, existe en trois longueurs, en diesel et en électrique (e-Expert, depuis 2020) ; sa version transport de personnes s’appelle Traveller.",
 "ford/focus":"La Ford Focus est la compacte de Ford, lancée en 1998 pour succéder à l’Escort. Elle a connu quatre générations (la dernière en 2018), en 5 portes et en break SW, avec des versions sportives ST et RS ; sa production s’est arrêtée en 2025.",
 "dacia/spring":"La Dacia Spring est une petite citadine 100 % électrique lancée en 2021, parmi les voitures électriques les moins chères du marché. Conçue pour la ville, elle a reçu un moteur plus puissant de 65 ch sur la finition Extreme, puis a été profondément restylée en 2024.",
 "tesla/model-3":"La Tesla Model 3 est la berline 100 % électrique de Tesla, lancée en 2017 et livrée en Europe depuis 2019. Elle existe en propulsion et en transmission intégrale (Grande Autonomie, Performance) et a été restylée fin 2023.",
 "citroen/jumpy":"Le Citroën Jumpy est le fourgon compact de Citroën depuis 1994, jumeau du Peugeot Expert. La troisième génération, lancée en 2016, existe en trois longueurs (XS, M, XL), en diesel et en électrique (ë-Jumpy, depuis 2020) ; sa version transport de personnes s’appelle SpaceTourer.",
 "volkswagen/golf-plus":"La Volkswagen Golf Plus est le monospace compact dérivé de la Golf, plus haute et plus logeable, produite de 2005 à 2014. Elle a été restylée en 2009 sur la base de la Golf VI, puis remplacée par la Golf Sportsvan.",
 "mercedes/glb":"Le Mercedes GLB est un SUV compact lancé en 2019, de la même famille que la Classe A et la Classe B. Plus carré et plus long que le GLA, il peut recevoir une troisième rangée de sièges (7 places) ; sa version électrique s’appelle EQB.",
 "opel/zafira":"L’Opel Zafira est le monospace familial d’Opel, lancé en 1999 avec un système de 7 places escamotables. Après le Zafira B (2005) et le Zafira Tourer (2011), le nom est repris depuis 2019 par le Zafira Life, un grand monospace dérivé des utilitaires de Stellantis.",
 "nissan/navara":"Le Nissan Navara est le pick-up de Nissan, en diesel et en deux ou quatre roues motrices. La génération D40 (2005-2015) puis le NP300 Navara (à partir de 2015) existent en cabine simple, cabine approfondie King Cab ou double cabine.",
 "opel/astra":"L’Opel Astra est la compacte d’Opel, aussi proposée en break Sports Tourer. L’Astra K (2015-2021) a été élue Voiture de l’année 2016 ; l’Astra L, lancée en 2021 sur une base Stellantis, existe en essence, en diesel, en hybride rechargeable et en électrique.",
 "audi/a4":"L’Audi A4 est la berline familiale premium d’Audi, lancée en 1994 pour succéder à l’Audi 80. Elle existe aussi en break Avant, en version baroudeuse allroad et en transmission intégrale quattro ; depuis 2024, son successeur porte le nom d’A5.",
 "audi/a6":"L’Audi A6 est la grande routière d’Audi depuis 1994, héritière de l’Audi 100. Elle se décline en berline, en break Avant et en version surélevée allroad quattro ; la génération C8 a été lancée en 2018.",
 "bmw/serie-5":"La BMW Série 5 est la grande berline routière de BMW depuis 1972, aussi proposée en break Touring. La génération G30 (2017-2023) a été remplacée par la G60, qui existe pour la première fois en 100 % électrique (i5).",
 "bmw/x2":"Le BMW X2 est un SUV compact au profil de coupé, dérivé du BMW X1 et lancé en 2018. La 2e génération, sortie en 2023, existe aussi en électrique sous le nom d’iX2.",
 "skoda/fabia":"La Skoda Fabia est la citadine polyvalente de Skoda (groupe Volkswagen). La 4e génération, lancée en 2021, n’existe qu’en essence (1.0 TSI et 1.5 TSI). La génération précédente (2014-2021) existait aussi en diesel et en break Fabia Combi, apprécié pour son grand coffre.",
 "opel/corsa":"L’Opel Corsa est l’une des citadines les plus vendues en Europe. La Corsa F, depuis 2019, partage sa base technique avec la Peugeot 208 et existe aussi en 100 % électrique (Corsa-e, puis Corsa Electric). La Corsa E (2014-2019) reste une occasion économique très répandue.",
 "ds/ds-3-crossback":"Le DS 3 Crossback est le SUV urbain de la marque premium DS, vendu sous ce nom de 2019 à 2022 puis rebaptisé DS 3. Il a existé en essence PureTech, en diesel BlueHDi et en électrique E-Tense, avec une finition plus haut de gamme que ses cousins Peugeot et Opel.",
 "opel/mokka":"L’Opel Mokka est un SUV urbain. La 2e génération, lancée en 2020 sur une base Stellantis, existe en essence, en diesel et en électrique (Mokka-e). La première génération (2012-2019) a été vendue sous le nom de Mokka X à partir de 2016.",
 "opel/crossland":"L’Opel Crossland (Crossland X jusqu’en 2020) est un SUV compact familial lancé en 2017, cousin technique de la Peugeot 2008 de première génération et du Citroën C3 Aircross. Il a depuis été remplacé par l’Opel Frontera.",
 "peugeot/2008":"Le Peugeot 2008 est le SUV urbain de Peugeot. La 2e génération, lancée en 2019, existe en essence PureTech, en diesel BlueHDi, en hybride et en électrique (e-2008). La première génération (2013-2019) est une occasion recherchée pour son prix et sa sobriété.",
 "porsche/panamera":"La Porsche Panamera est la grande berline sportive de Porsche, à quatre portes. Trois générations se sont succédé (2009, 2016 et 2023), avec des versions hybrides rechargeables E-Hybrid et un break Sport Turismo sur la 2e génération.",
 "alfa-romeo/stelvio":"L’Alfa Romeo Stelvio est le premier SUV d’Alfa Romeo, lancé en 2017. Il partage sa plateforme Giorgio avec la berline Giulia, d’où un comportement routier très apprécié ; la version Quadrifoglio développe 510 ch.",
 "ds/ds-7-crossback":"Le DS 7 Crossback est le SUV familial de la marque DS, lancé en 2018 et rebaptisé DS 7 en 2022. Il existe en essence, en diesel et en hybride rechargeable E-Tense, dont des versions 4x4.",
 "ford/fiesta":"La Ford Fiesta a été l’une des citadines les plus vendues d’Europe, produite jusqu’en 2023. La dernière génération (2017-2023) roule surtout en essence EcoBoost, avec une version sportive ST.",
 "mini/one":"La Mini One est la version d’entrée de gamme de la Mini : même carrosserie que la Cooper, avec le moteur essence le moins puissant et un équipement plus simple, donc un prix d’achat plus doux.",
 "mercedes/marco-polo":"Le Mercedes Marco Polo est un van aménagé dérivé du Classe V : toit relevable, coin cuisine et banquette qui se transforme en lit. Il permet de voyager à quatre tout en restant utilisable au quotidien.",
 "porsche/911":"La Porsche 911 est la sportive emblématique de Porsche depuis 1964, avec son moteur six cylindres à plat à l’arrière. Les générations récentes sont la 991 (2011-2019) et la 992 (depuis 2019), en Carrera, Targa, Turbo ou GT3.",
 "renault/captur":"Le Renault Captur est le SUV urbain de Renault. La 2e génération, lancée en 2019, existe en essence, en diesel, en hybride E-Tech et en hybride rechargeable ; la première (2013-2019) reste une occasion répandue.",
 "renault/megane":"La Renault Mégane est la compacte de Renault. La 4e génération (à partir de 2016) existe en berline, en break Estate et en version sportive R.S. ; la Mégane E-Tech électrique a pris le relais à partir de 2022.",
 "audi/rs6-avant":"L’Audi RS6 Avant est le break sportif d’Audi Sport. La génération lancée en 2019 reçoit un V8 4.0 TFSI biturbo d’environ 600 ch et la transmission intégrale quattro.",
 "bmw/serie-6":"La BMW Série 6 est la grande GT de BMW. La 3e génération (2011-2018) a existé en Coupé, en Cabriolet et en Gran Coupé quatre portes, avec la M6 en version sportive.",
 "audi/sq2":"L’Audi SQ2 est la version sportive du petit SUV Q2, lancée en 2018 : moteur 2.0 TFSI d’environ 300 ch et transmission intégrale quattro.",
 "mercedes/classe-v":"Le Mercedes Classe V est le grand monospace haut de gamme de Mercedes (depuis 2014), jusqu’à 8 places, en trois longueurs (compact, long et extra-long). Il existe aussi en électrique (EQV). En version Extra-Long (environ 5,37 m), c’est le véhicule de référence des chauffeurs VTC et des navettes haut de gamme : jusqu’à 8 places et un grand coffre ; un modèle vendu par une société permet souvent de récupérer la TVA.",
 "citroen/spacetourer":"Le Citroën SpaceTourer est un grand monospace lancé en 2016, jusqu’à 9 places, cousin du Peugeot Traveller et du Toyota Proace Verso. Il existe aussi en électrique (ë-SpaceTourer).",
 "audi/a5":"L’Audi A5 est la famille coupé d’Audi, dérivée de l’A4 : Coupé, Cabriolet et Sportback cinq portes. La 2e génération a été vendue de 2016 à 2024, avec les sportives S5 et RS5.",
 "volkswagen/passat":"La Volkswagen Passat est la grande familiale de Volkswagen. La 8e génération (2014-2023) existait en berline et en break SW, dont une hybride rechargeable GTE ; la Passat actuelle n’existe plus qu’en break.",
 "hyundai/i10":"La Hyundai i10 est une petite citadine cinq portes, économique et facile à garer. La 3e génération, lancée en 2019, roule en essence (1.0 et 1.2).",
 "ford/transit-custom":"Le Ford Transit Custom est le fourgon utilitaire moyen de Ford, lancé en 2012, décliné en minibus sous le nom Tourneo Custom. La génération lancée en 2023 existe aussi en électrique (E-Transit Custom).",
 "opel/grandland":"L’Opel Grandland (Grandland X jusqu’en 2021) est le SUV compact d’Opel, lancé en 2017 et cousin du Peugeot 3008. Il existe aussi en hybride rechargeable ; une nouvelle génération est arrivée en 2024.",
 "dacia/duster":"Le Dacia Duster est le SUV de Dacia, réputé pour son rapport prix / équipement et ses versions 4x4. La 2e génération a été vendue de 2017 à 2023, la 3e (2024) existe aussi en hybride.",
 "jeep/renegade":"Le Jeep Renegade est le petit SUV de Jeep, lancé en 2014. Il existe en versions 4x4, dont la Trailhawk orientée tout-terrain, et en hybride rechargeable 4xe.",
 "mini/countryman":"La Mini Countryman est le plus grand modèle Mini, un SUV cinq portes. Elle existe en 4x4 (ALL4) et en hybride rechargeable ; la génération 2024 existe aussi en électrique.",
 "mercedes/classe-a":"La Mercedes Classe A est la compacte d’entrée de gamme de Mercedes. La 4e génération (2018) existe en cinq portes et en berline, avec les sportives AMG A 35 et A 45.",
 "ford/b-max":"Le Ford B-Max est un monospace citadin vendu de 2012 à 2017, dérivé de la Fiesta. Son originalité : des portes arrière coulissantes et l’absence de montant central, pour un accès très large à bord, pratique en famille.",
 "citroen/c1":"La Citroën C1 est une petite citadine produite de 2005 à 2022, jumelle des Peugeot 107/108 et de la Toyota Aygo. Deux générations se sont succédé (2005 et 2014), uniquement en essence avec de petits moteurs trois cylindres.",
 "toyota/aygo":"La Toyota Aygo est une petite citadine lancée en 2005, sœur des Citroën C1 et Peugeot 107/108 sur ses deux premières générations, avec un moteur essence 1.0 trois cylindres. Elle a été remplacée en 2022 par l’Aygo X, un petit crossover.",
 "bmw/serie-3":"La BMW Série 3 est la berline familiale de BMW, produite depuis 1975 et déclinée en break Touring. Les générations les plus courantes en occasion sont la E90 (à partir de 2005), la F30 (à partir de 2012) et la G20 (depuis 2019), en essence, en diesel et en hybride rechargeable (330e).",
 "hyundai/tucson":"Le Hyundai Tucson est le SUV compact de Hyundai. Il a succédé à l’ix35 en 2015 ; la génération lancée en 2020 se distingue par son style très anguleux et existe notamment en hybride et en hybride rechargeable.",
 "peugeot/508":"La Peugeot 508 est la grande berline de Peugeot, lancée en 2010 et déclinée en break SW. La 2e génération (2018), au profil de berline fastback, existe en essence, en diesel et en hybride rechargeable, avec une version sportive PSE.",
 "renault/clio":"La Renault Clio est la citadine polyvalente de Renault, lancée en 1990 pour succéder à la R5 et deux fois élue Voiture de l’année (1991 et 2006). La Clio V, lancée en 2019 et restylée en 2023, existe en essence, en GPL et en hybride E-Tech.",
 "peugeot/208":"La Peugeot 208 est la citadine de Peugeot, lancée en 2012 pour remplacer la 207. La deuxième génération, sortie en 2019 et élue Voiture de l’année 2020, existe en essence, en diesel et en 100 % électrique (e-208) ; elle a été restylée en 2023.",
 "volkswagen/polo":"La Volkswagen Polo est la citadine de Volkswagen depuis 1975, placée sous la Golf. La sixième génération, lancée en 2017 sur la plateforme MQB A0 et restylée en 2021, existe en essence et en version sportive GTI.",
 "volkswagen/golf":"La Volkswagen Golf est la compacte de Volkswagen depuis 1974, avec huit générations à ce jour et une version sportive GTI depuis 1976. La Golf 8, lancée en 2019 et restylée en 2024, existe aussi en break (Golf SW) et en hybride rechargeable.",
 "peugeot/3008":"Le Peugeot 3008 est le SUV compact de Peugeot. Lancé en 2009 comme crossover, il est devenu un vrai SUV avec la deuxième génération (2016), élue Voiture de l’année 2017 ; la troisième génération, sortie fin 2023, existe en hybride et en 100 % électrique (E-3008).",
 "renault/twingo":"La Renault Twingo est la petite citadine de Renault, lancée en 1993. Après la Twingo II (2007), la Twingo III (2014), à moteur arrière et conçue avec la Smart ForFour, existe en essence et en 100 % électrique depuis 2020.",
}
def google_seen():
    """19/11/2026 : pages que Google montre déjà (data/google-seen-pages.txt) → indexées dès 1 annonce."""
    try:
        with open(os.path.join(BASE,"data","google-seen-pages.txt"),encoding="utf-8") as f:
            return {l.strip().strip("/") for l in f if l.strip() and not l.startswith("#")}
    except OSError: return set()
def already_indexable():
    """07/12/2026 (Search Console : Tesla Model Y, DS 7 E-Tense, Tiguan Allspace… passés en « noindex » le 04/12 en
    retombant sous 3 annonces) : une page /auto/ déjà en « index,follow » (déjà proposée à Google) le reste dès 1 annonce."""
    out=set()
    for dp,_,files in os.walk(ROOT):
        if "index.html" in files:
            try:
                with open(os.path.join(dp,"index.html"),encoding="utf-8") as f: head=f.read(4000)
            except OSError: continue
            if '<meta name="robots" content="index,follow"' in head:
                out.add(os.path.relpath(dp,BASE).replace(os.sep,"/").strip("/"))
    return out
def alert_cta(q=None,cat="vehicules",prix=None,label=""):
    """21/11/2026 (Anthony : « il faut inciter à s'inscrire ») : bouton « Prévenez-moi » → /?alerte=1… (inscription puis alerte pré-remplie)."""
    params={"alerte":"1","cat":cat}
    if q: params["q"]=q
    if prix: params["prix"]=str(prix)
    url="/?"+urllib.parse.urlencode(params)
    return (f'<p style="margin:18px 0;padding:14px 16px;border-radius:14px;background:#2b1548;color:#fff">'
            f'Recevez chaque matin les nouvelles annonces {esc(label)} par e-mail. '
            f'<a href="{esc(url)}" style="display:inline-block;margin-top:8px;padding:9px 16px;border-radius:999px;background:#ec409d;color:#fff;font-weight:700;text-decoration:none">Créer une alerte gratuite</a></p>')

def stats_html(items):
    """Repères chiffrés tirés des annonces en ligne (années, kilométrages, énergies)."""
    ys=sorted({int(x["vehicle_year"]) for x in items if str(x.get("vehicle_year") or "").isdigit() and 1950<int(x["vehicle_year"])<2100})
    km=[]
    for x in items:
        try:
            v=int(float(x.get("mileage")))
            if v>0: km.append(v)
        except: pass
    fu=sorted({str(x.get("fuel")).strip().capitalize() for x in items if x.get("fuel")})
    parts=[]
    if ys: parts.append(f"année {ys[0]}" if len(ys)==1 else f"années {ys[0]} à {ys[-1]}")
    if km: parts.append((f"{min(km):,} km" if len(km)==1 else f"de {min(km):,} à {max(km):,} km").replace(","," "))
    if fu: parts.append(", ".join(fu).lower())
    return f"<p>Dans les annonces en ligne : {esc(' · '.join(parts))}.</p>" if parts else ""

def faq_html(name,items,guide=""):
    """29/11/2026 (GEO, Anthony : « fais ça maintenant ») : questions fréquentes visibles + FAQPage JSON-LD,
    tirées des annonces en ligne (chiffres réels, mis à jour à chaque passage) — format que reprennent les IA."""
    qa=[]; _d=datetime.date.today()
    # mois/année seulement : la page ne « change » pas tous les jours pour Google (dates de mise à jour stables)
    today=["janvier","février","mars","avril","mai","juin","juillet","août","septembre","octobre","novembre","décembre"][_d.month-1]+f" {_d.year}"
    prices=[]
    for x in items:
        try:
            v=float(x.get("price"))
            if v>0: prices.append(v)
        except: pass
    km=[]
    for x in items:
        try:
            v=int(float(x.get("mileage")))
            if v>0: km.append(v)
        except: pass
    ys=sorted({int(x["vehicle_year"]) for x in items if str(x.get("vehicle_year") or "").isdigit() and 1950<int(x["vehicle_year"])<2100})
    fu=sorted({str(x.get("fuel")).strip().lower() for x in items if x.get("fuel")})
    cities=[]
    for x in items:
        c=(x.get("city") or "").strip()
        if c and c not in cities: cities.append(c)
    def med(v):
        v=sorted(v); n=len(v); return v[n//2] if n%2 else (v[n//2-1]+v[n//2])/2
    nb=len(items); pl="s" if nb>1 else ""
    if not items:
        qa.append((f"Y a-t-il des {name} d’occasion en vente sur Abracadeal ?",
                   f"Pas en ce moment ({today}). Créez une alerte gratuite sur Abracadeal : vous recevrez par e-mail les prochaines annonces {name} dès leur publication."))
    if prices:
        a=(f"Sur Abracadeal, en {today}, {'la seule ' + name + ' en vente est affichée à ' + money(prices[0]) if len(prices)==1 else f'les {len(prices)} {name} d’occasion en vente vont de {money(min(prices))} à {money(max(prices))}, pour un prix médian de {money(med(prices))}'}."
           " Le prix dépend surtout de l’année, du kilométrage, de la finition et de l’entretien.")
        qa.append((f"Combien coûte une {name} d’occasion ?",a))
    if km:
        a=(f"{'L’annonce en ligne affiche ' + f'{km[0]:,} km'.replace(',',' ') if len(km)==1 else ('Dans les annonces en ligne, le kilométrage va de ' + f'{min(km):,}'.replace(',',' ') + ' à ' + f'{max(km):,}'.replace(',',' ') + ' km (médiane : ' + f'{int(med(km)):,}'.replace(',',' ') + ' km)')}."
           " Au-delà du compteur, vérifiez le carnet d’entretien, le contrôle technique et l’historique (rapport Histovec gratuit).")
        qa.append((f"Quel kilométrage pour une {name} d’occasion ?",a))
    if ys or fu:
        bits=[]
        if ys: bits.append(f"année {ys[0]}" if len(ys)==1 else f"années {ys[0]} à {ys[-1]}")
        if fu: bits.append("motorisation " + ", ".join(fu))
        qa.append((f"Quelles années et motorisations trouve-t-on ?", (f"Dans les {nb} annonces en ligne : " if nb>1 else "Dans l’annonce en ligne : ") + " ; ".join(bits) + "."))
    if cities:
        qa.append((f"Où trouver une {name} d’occasion ?",
                   f"Les {name} en vente sur Abracadeal se trouvent notamment à {', '.join(cities[:5])}. Chaque annonce indique la ville du vendeur, particulier ou professionnel, que vous contactez directement, sans commission."))
    if guide:
        qa.append((f"Que faut-il savoir sur la {name} ?",guide))
    if items:
        qa.append(("Comment être prévenu des nouvelles annonces ?",
                   f"Créez une alerte gratuite sur Abracadeal : chaque matin, vous recevez par e-mail les nouvelles annonces {name} publiées."))
    if len(qa)<2: return ""
    ld={"@context":"https://schema.org","@type":"FAQPage","mainEntity":[{"@type":"Question","name":q,"acceptedAnswer":{"@type":"Answer","text":a}} for q,a in qa]}
    body="".join(f'<details style="margin:8px 0;padding:12px 14px;border:1px solid #ebe4ef;border-radius:14px;background:#fff"><summary style="font-weight:700;cursor:pointer">{esc(q)}</summary><p style="margin:8px 0 0">{esc(a)}</p></details>' for q,a in qa)
    return f'<h2>Questions fréquentes : {esc(name)} d’occasion</h2>{body}<script type="application/ld+json">{json.dumps(ld,ensure_ascii=False)}</script>'

def card(l):
    return f'<li><a href="/annonce/{esc(l["id"])}/"><strong>{esc(l.get("title") or "Annonce automobile")}</strong><span>{esc(money(l.get("price")))}</span><small>{esc(l.get("city"))}</small></a></li>'

def page(title,h1,desc,url,items,related,robots="index,follow",canonical=None,extra=""):
    schema={"@context":"https://schema.org","@type":"ItemList","numberOfItems":len(items),"itemListElement":[{"@type":"ListItem","position":i+1,"url":f'{SITE}/annonce/{x["id"]}/'} for i,x in enumerate(items[:120])]}
    crumbs={"@context":"https://schema.org","@type":"BreadcrumbList","itemListElement":[{"@type":"ListItem","position":1,"name":"Accueil","item":SITE+"/"},{"@type":"ListItem","position":2,"name":"Auto","item":SITE+"/auto/"},{"@type":"ListItem","position":3,"name":h1,"item":url}]}
    rel=''.join(f'<li><a href="{esc(u)}">{esc(n)}</a></li>' for n,u in related[:40])
    listings=''.join(card(x) for x in items[:120])
    # 14/11/2026 (SEO auto) : meta description ≤ 155 caractères (le texte complet reste en intro) + balises Open Graph
    md=desc if len(desc)<=155 else desc[:154].rsplit(" ",1)[0].rstrip(" ,;:.–-")+"…"
    og=(f'<meta property="og:type" content="website"><meta property="og:site_name" content="Abracadeal">'
        f'<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(md)}">'
        f'<meta property="og:url" content="{esc(url)}"><meta property="og:image" content="{SITE}/icon-512.png">')
    head_extra=og+FONTS+'<style>'+SITE_CSS+'.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:12px;padding:0;list-style:none}.grid li a{display:grid;gap:4px;background:#fff;border:1px solid #ebe4ef;padding:14px 16px;border-radius:16px;box-shadow:0 7px 20px rgba(35,17,48,.055);text-decoration:none;color:#26122f}.grid span{font-weight:800;color:#1c1222}.grid small{color:#756a7e}nav.top{font-size:.85rem;color:#756a7e;margin:4px 0 12px}nav.top a{color:#756a7e}</style>'+HUMAN_LINKS
    return f'''<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)}</title><meta name="description" content="{esc(md)}"><meta name="robots" content="{robots}"><link rel="canonical" href="{esc(canonical or url)}"><script type="application/ld+json">{json.dumps(crumbs,ensure_ascii=False)}</script><script type="application/ld+json">{json.dumps(schema,ensure_ascii=False)}</script>{head_extra}</head><body>{HEADER}<main><nav class="top"><a href="/">Accueil</a> › <a href="/auto/">Auto</a> › {esc(h1)}</nav><h1>{esc(h1)}</h1><p class="intro">{esc(desc)}</p>{f"<p><strong>{len(items)} annonce{'s' if len(items)>1 else ''} en ligne.</strong></p><ul class='grid'>{listings}</ul>" if items else ""}{extra}{f'<h2>Explorer aussi</h2><ul class="links">{rel}</ul>' if rel else ''}</main><footer><a href="/">Abracadeal</a> — petites annonces en France · Site réalisé par <a href="https://mycreativesite.fr/">MyCreativeSite</a></footer></body></html>'''

def write(path,content):
    os.makedirs(os.path.dirname(path),exist_ok=True)
    old=open(path,encoding="utf-8").read() if os.path.exists(path) else None
    if old!=content:
        with open(path,"w",encoding="utf-8") as f:f.write(content)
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

# 25/11/2026 : « Mercedes-Benz » regroupé avec « Mercedes » (une seule page par modèle ; /auto/mercedes-benz/ créé le jour même, jamais vu par Google).
# 15/11/2026 (audit SEO, accord d'Anthony) : vrais noms de marques dans les titres (« BMW » et non « Bmw »), motos annoncées
# comme motos (et non « annonces auto ») ; pages de moins de MIN_INDEX annonces en noindex et hors sitemap ;
# modèle identique à sa marque (un seul modèle) ou budget identique au budget supérieur : la page la plus large reste, l'autre pointe vers elle.
NICE_MAKES={"bmw":"BMW","bmw motorrad":"BMW Motorrad","citroen":"Citroën","ds":"DS","harley davidson":"Harley-Davidson",
            "mg motor":"MG Motor","mercedes-benz":"Mercedes","mercedes benz":"Mercedes","mg":"MG","ktm":"KTM","vw":"Volkswagen","land rover":"Land Rover","alfa romeo":"Alfa Romeo"}
MOTO_MAKES={"bmw motorrad","ducati","harley davidson","harley-davidson","kawasaki","keeway","ktm","triumph","royal enfield","piaggio","kymco","sym","aprilia","moto guzzi","mv agusta","indian","yamaha"}
MIXED_MAKES={"honda","suzuki"}
MIN_INDEX=3

def _soft_caps(txt):
    """30/12/2026 : « VOLKSWAGEN GOLF » → « Volkswagen Golf » à l'affichage (les sigles courts et les codes à chiffres restent : BMW, C3, X5, GTI)."""
    return " ".join(w.capitalize() if (w.isalpha() and w.isupper() and len(w)>3) else w for w in str(txt or "").split())

def nice_make(mk):
    k=re.sub(r"\s+"," ",str(mk or "").strip()).lower()
    return NICE_MAKES.get(k) or _soft_caps(str(mk or "").strip())

def full_name(mk,md):
    """21/11/2026 : « DS » + « Ds 7 Crossback » → « DS 7 Crossback » (pas « DS Ds 7 Crossback »). Affichage seulement, l'URL ne change pas."""
    w=_soft_caps(md).split()
    if w and w[0].lower()==str(mk).lower(): return " ".join([mk]+w[1:])
    return f"{mk} {' '.join(w)}"

def make_kind(mk):
    k=str(mk or "").strip().lower()
    return "annonces moto" if k in MOTO_MAKES else ("annonces auto et moto" if k in MIXED_MAKES else "annonces auto")

def main():
    rows=[x for x in fetch_listings() if x.get("vehicle_make")]
    makes={}
    for l in rows:
        mk=nice_make(l.get("vehicle_make")); md=(l.get("vehicle_model") or "").strip()
        makes.setdefault(mk,{}).setdefault(md,[]).append(l)
    pages={}; specs={}; EXTRA={}; SEEN=google_seen(); STICKY=already_indexable(); ALERT={"":alert_cta(label="de voitures d’occasion")}
    # 21/11/2026 : lien vers le guide d'achat depuis l'accueil Auto
    EXTRA[""]=('<h2>Conseils</h2><ul><li><a href="/conseils/acheter-voiture-occasion.html">Acheter une voiture d’occasion : les 10 points à vérifier</a></li><li><a href="/conseils/garantie-voiture-occasion-garage.html">Voiture d’occasion chez un garage : vos garanties</a></li><li><a href="/conseils/vendre-voiture-particulier.html">Vendre sa voiture à un particulier : papiers et démarches</a></li><li><a href="/conseils/eviter-arnaques-petites-annonces.html">Repérer les arnaques et payer sans risque</a></li><li><a href="/conseils/voiture-electrique-occasion.html">Voiture électrique d’occasion : vérifier la batterie</a></li><li><a href="/conseils/utilitaire-occasion-professionnel.html">Acheter un utilitaire d’occasion pour son activité</a></li></ul>',False)
    make_links=[(m,f"/auto/{slug(m)}/") for m in sorted(makes)]
    root_desc="Voitures d’occasion publiées sur Abracadeal : parcourez les annonces par marque, modèle, énergie et budget, auprès de particuliers et de professionnels."
    specs[""]=("root",rows,"Voitures d'occasion par marque, modèle et budget | Abracadeal","Voitures d’occasion",root_desc,SITE+"/auto/",rows,make_links+[(v,f"/auto/{slug(k)}/") for k,v in FUELS.items() if k==slug(k)])
    for mk,models in makes.items():
        its=[x for arr in models.values() for x in arr]; ms=slug(mk)
        model_links=[(full_name(mk,md),f"/auto/{ms}/{slug(md)}/") for md in sorted(models) if md]
        n,lo,rng,cts=offer(its); pl='s' if n>1 else ''
        desc=(f"{n} {mk} d’occasion en ligne sur Abracadeal{', '+rng if rng else ''}{' — '+', '.join(cts) if cts else ''}. "
              f"Annonces de particuliers et de professionnels, sans commission : comparez modèles, prix et kilométrages.")
        ALERT[ms]=alert_cta(q=mk,label=f"{mk} d’occasion")
        _mg=MAKE_GUIDES.get(ms,"")
        EXTRA[ms]=((f"<h2>{esc(mk)} : à savoir</h2><p>{esc(_mg)}</p>" if _mg else "")+faq_html(mk,its),False)  # 29/11 FAQ, 30/11 repère marque
        specs[ms]=("make",its,(f"{mk} d'occasion dès {lo} : {n} annonce{pl} | Abracadeal" if lo else f"{mk} d'occasion : {make_kind(mk)} | Abracadeal"),f"{mk} d’occasion",desc,SITE+f"/auto/{ms}/",its,model_links+make_links)
        for md,sub in models.items():
            if not md: continue
            p=f"{ms}/{slug(md)}"; n,lo,rng,cts=offer(sub); pl='s' if n>1 else ''; fn=full_name(mk,md)
            desc=(f"{n} {fn} d’occasion en ligne{', '+rng if rng else ''}{' — '+', '.join(cts) if cts else ''}. "
                  f"Annonces de particuliers et de professionnels sur Abracadeal : prix, année, kilométrage et ville sur chaque annonce.")
            guide=MODEL_GUIDES.get(p,"")
            others=[x for k2,arr in models.items() if k2!=md for x in arr][:8] if len(sub)<6 else []
            extra=(f"<h2>{esc(fn)} : à savoir</h2><p>{esc(guide)}</p>" if guide else "")+stats_html(sub)+\
                  (f'<h2>Autres {esc(mk)} d’occasion</h2><ul class="grid">'+''.join(card(x) for x in others)+'</ul>' if others else "")+\
                  faq_html(fn,sub,guide)
            EXTRA[p]=(extra,bool(guide))
            ALERT[p]=alert_cta(q=fn,label=f"{fn} d’occasion")
            specs[p]=("model",sub,(f"{fn} d'occasion dès {lo} | Abracadeal" if lo else f"{fn} d'occasion | Abracadeal"),f"{fn} d’occasion",desc,SITE+f"/auto/{p}/",sub,[(f"Toutes les {mk}",f"/auto/{ms}/")]+model_links)
    for key,label in FUELS.items():
        if key!=slug(key): continue
        sub=[x for x in rows if slug(x.get("fuel"))==key]
        if sub:
            desc=f"Parcourez les voitures d’occasion {label.lower()} actuellement disponibles sur Abracadeal, avec prix, marque, modèle et localisation."
            specs[key]=("fuel",sub,f"Voitures {label.lower()} d'occasion | Abracadeal",f"Voitures {label.lower()} d’occasion",desc,SITE+f"/auto/{key}/",sub,make_links)
            if MAKE_GUIDES.get(key) and key not in EXTRA: EXTRA[key]=(f"<h2>Voitures {esc(label.lower())} : à savoir</h2><p>{esc(MAKE_GUIDES[key])}</p>"+faq_html(f"voiture {label.lower()}",sub),False)
    for ceiling,p in BUDGETS:
        sub=[]
        for x in rows:
            try:
                if float(x.get("price"))<=ceiling: sub.append(x)
            except: pass
        if sub:
            cs=f"{ceiling:,}".replace(","," ")
            label=f"Voitures d’occasion à moins de {cs} €"
            # 30/12/2026 (SEO) : nombre d'annonces et marques réelles dans le titre et la description (meilleur taux de clic que le texte générique)
            topm=[m for m,_ in __import__("collections").Counter(nice_make(x.get("vehicle_make")) for x in sub if x.get("vehicle_make")).most_common(4)]
            n=len(sub)
            desc=(f"{n} voiture{'s' if n>1 else ''} d’occasion à moins de {cs} € sur Abracadeal"+(f" : {', '.join(topm)}…" if topm else "")+
                  " Annonces de garages vérifiés et de particuliers, prix, kilométrage et ville affichés, contact direct.")
            ALERT[p]=alert_cta(prix=ceiling,label=f"à moins de {cs} €")
            specs[p]=("budget",sub,f"Voiture d'occasion à moins de {cs} € : {n} annonce{'s' if n>1 else ''} | Abracadeal",label,desc,SITE+f"/auto/{p}/",sub,make_links)
            if p not in EXTRA:
                g=MAKE_GUIDES.get(p,"")
                EXTRA[p]=((f"<h2>Acheter à moins de {cs} € : à savoir</h2><p>{esc(g)}</p>" if g else "")+stats_html(sub)+faq_html(f"voiture d’occasion à moins de {cs} €",sub,g)+
                          '<h2>Conseils</h2><ul><li><a href="/conseils/acheter-voiture-occasion.html">Les 10 points à vérifier avant d’acheter</a></li><li><a href="/conseils/garantie-voiture-occasion-garage.html">Vos garanties chez un garage</a></li></ul>',bool(g))
    # 25/11/2026 (SEO) : une page que Google montre déjà (data/google-seen-pages.txt) ne disparaît plus quand le modèle est vendu
    # (avant : page supprimée → erreur 404 → position perdue, ex. Opel Crossland 92 affichages, 6e sur « crossland occasion nantes »).
    # Elle reste en ligne avec : « aucune en vente en ce moment », les repères, d'autres voitures proches et « Prévenez-moi ».
    by_make={slug(m):m for m in makes}
    def pretty(sl):
        w=sl.split("-")
        return " ".join(x.upper() if (len(x)<=3 and not x.isdigit() and x not in ("de","du","la","le")) else x.capitalize() for x in w)
    for seen_path in sorted(SEEN):
        if not seen_path.startswith("auto/"): continue
        r=seen_path[5:].strip("/")
        if not r or r in specs or r.startswith("moins-de-") or r in FUELS: continue
        parts=r.split("/")
        if len(parts)>2: continue
        mk=by_make.get(parts[0]) or pretty(parts[0])
        name=mk if len(parts)==1 else full_name(mk,pretty(parts[1]))
        others=[x for arr in makes.get(mk,{}).values() for x in arr][:8] or sorted(rows,key=lambda x:str(x.get("created_at","")),reverse=True)[:8]
        guide=MODEL_GUIDES.get(r,"")
        ALERT[r]=alert_cta(q=name,label=f"{name} d’occasion")
        # 30/11/2026 : contre le « soft 404 » de Google, la page commence par du vrai contenu (voitures proches, repères),
        # et la mention « pas en vente en ce moment » devient une phrase d'alerte plus bas.
        EXTRA[r]=((f'<h2>{"Autres "+esc(mk)+" d’occasion à vendre" if makes.get(mk) else "Voitures d’occasion à vendre"}</h2><ul class="grid">'+''.join(card(x) for x in others)+'</ul>' if others else "")
                  +(f"<h2>{esc(name)} : à savoir</h2><p>{esc(guide)}</p>" if guide else "")
                  +f'<p>Les annonces {esc(name)} partent vite : créez une alerte gratuite pour recevoir les prochaines par e-mail dès leur publication.</p>'
                  +faq_html(name,[],guide),True)
        rel_links=[(f"Toutes les {mk}",f"/auto/{slug(mk)}/")] if (len(parts)==2 and makes.get(mk)) else []
        specs[r]=("empty",[],f"{name} d'occasion | Abracadeal",f"{name} d’occasion",
                  f"{name} d’occasion sur Abracadeal : repères sur le modèle, prix et conseils, voitures proches à vendre et alerte gratuite pour recevoir les prochaines annonces.",
                  SITE+f"/auto/{r}/",[],rel_links+make_links)
    ids={r:frozenset(str(x["id"]) for x in v[1]) for r,v in specs.items()}
    # Doublons seulement dans la même famille (intentions de recherche différentes sinon) :
    # modèle identique à sa marque → la marque ; budget identique au budget supérieur → le budget supérieur.
    canon={}
    for r,(kind,*_) in specs.items():
        if kind=="model":
            mk=r.split("/")[0]
            # 27/11/2026 : un modèle que Google montre déjà garde sa propre page (pas de renvoi vers la marque)
            if mk in specs and ids[mk]==ids[r] and ("auto/"+r) not in SEEN: canon[r]=mk
    budgets=[p for _,p in BUDGETS if p in specs]
    for i,b in enumerate(budgets):
        for hi in reversed(budgets[i+1:]):
            if ids[hi]==ids[b]: canon[b]=hi; break
    indexable={}
    for r,(kind,its,*args) in specs.items():
        robots,can="index,follow",None
        ex,has_guide=EXTRA.get(r,("",False))
        # 19/11/2026 (SEO) : une page modèle avec repères (guide) reste indexée dès 1 annonce (Google la montre déjà : Fabia, B-Max…)
        seen=("auto/"+r) in SEEN or ("auto/"+r) in STICKY
        if kind=="empty": pass  # page vue par Google, gardée indexée (voir plus haut)
        elif kind!="root" and len(its)<MIN_INDEX and not ((has_guide or seen) and its): robots="noindex,follow"
        elif r in canon: can=f'{SITE}/auto/{canon[r]+"/" if canon[r] else ""}'
        indexable[r]=robots=="index,follow" and not can
        pages[r]=page(*args,robots=robots,canonical=can,extra=ALERT.get(r,alert_cta(label="de voitures d’occasion"))+ex)
    # Liens internes : pas de lien vers une page fusionnée (la page principale est déjà dans la liste)
    for r in list(pages):
        for d in canon:
            pages[r]=re.sub(r'<li><a href="/auto/'+re.escape(d)+r'/">[^<]*</a></li>','',pages[r])
    keep,changed=set(),{}
    old_lm=old_lastmods(SITEMAP)
    for rel,content in pages.items():
        folder=os.path.join(ROOT,*rel.split("/")) if rel else ROOT; keep.add(os.path.normpath(folder)); changed[rel]=write(os.path.join(folder,"index.html"),content)
    if os.path.isdir(ROOT):
        for d,dirs,files in os.walk(ROOT,topdown=False):
            if os.path.normpath(d) not in keep and "index.html" in files:
                # 30/11/2026 (Anthony : plus de « page introuvable ») : redirection vers la marque, sinon /auto/, au lieu d'une 404
                idx=os.path.join(d,"index.html")
                if "<!-- gone -->" not in open(idx,encoding="utf-8").read():
                    rel=os.path.relpath(d,ROOT).replace(os.sep,"/"); par="/".join(rel.split("/")[:-1])
                    while par and par not in pages: par="/".join(par.split("/")[:-1])
                    tgt=f'{SITE}/auto/{par+"/" if par else ""}'
                    write(idx,'<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Page déplacée | Abracadeal</title>'
                              f'<link rel="canonical" href="{tgt}"><meta http-equiv="refresh" content="0; url={tgt}"><script>location.replace("{tgt}")</script></head>'
                              f'<body><p>Cette page n’est plus disponible. <a href="{tgt}">Voir les voitures d’occasion</a></p></body></html>\n<!-- gone -->\n')
            if d!=ROOT and os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    lines=['<?xml version="1.0" encoding="UTF-8"?>','<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for rel in sorted(pages):
        if not indexable[rel]: continue
        loc=f'{SITE}/auto/{rel+"/" if rel else ""}'
        lines.append(f'  <url><loc>{loc}</loc>{lastmod_tag(loc,changed[rel],old_lm)}</url>')
    lines.append('</urlset>'); write(SITEMAP,"\n".join(lines)+"\n")
    print(f"SEO Auto: {len(rows)} annonces, {len(pages)} pages, {sum(indexable.values())} indexables")
if __name__=="__main__": main()
