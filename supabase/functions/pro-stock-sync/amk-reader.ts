import {sDecode} from './smart-reader.ts';
import {eachDetailResumable, type CrawlMemory} from './resumable-crawl.ts';

const origin = new URL('https://www.amk-motors.fr/');
const catalogue = new URL('/shop/category/annonces-vehicules-d-occasion-6?ppg=200', origin);
const detailPath = /^\/shop\/(?:annonces-vehicules-d-occasion-6\/)?[a-z0-9-]+-(\d+)$/i;
type Fetcher = (url: URL) => Promise<{text: string; url: URL}>;
const text = (value: string) => sDecode(value.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '')
  .replace(/<br\s*\/?>|<\/(?:div|p|li)>/gi, '\n').replace(/<[^>]+>/g, ' '))
  .split('\n').map(line => line.replace(/\s+/g, ' ').trim()).filter(Boolean).join('\n');
const amount = (value: string) => Number(value.replace(/[\s\u00a0\u202f]/g, '').replace(',', '.'));
export const isAmk = (url: URL) => /^(?:www\.)?amk-motors\.fr$/i.test(url.hostname);

export function amkCatalogue(html: string, page: URL) {
  const cards = new Map<string, {id: string; url: string; title: string; price: number; status: string}>();
  let total = 0;
  for (const match of html.matchAll(/<form\b[^>]*class="[^"]*\boe_product_cart\b[^"]*"[^>]*>([\s\S]*?)<\/form>/gi)) {
    if (/data-publish="off"/i.test(match[0])) continue;
    const card = match[1];
    const heading = card.match(/<h[1-6]\b[^>]*class="[^"]*o_wsale_products_item_title[^"]*"[^>]*>([\s\S]*?)<\/h[1-6]>/i)?.[1];
    const href = heading?.match(/href="([^"]+)"/i)?.[1];
    if (!heading || !href) throw Error('Carte AMK incomplète');
    const url = new URL(sDecode(href), page);
    const id = detailPath.exec(url.pathname)?.[1];
    if (!id || !isAmk(url) || !url.pathname.startsWith('/shop/annonces-vehicules-d-occasion-6/')) throw Error('Carte AMK hors catégorie occasions');
    total++;
    const status = text(card.match(/<span\b[^>]*class="[^"]*\bo_ribbons\b[^"]*"[^>]*>([\s\S]*?)<\/span>/i)?.[1] || '');
    if (/vendu|réserv|reserv/i.test(status)) continue;
    const price = amount(text(card.match(/class="oe_currency_value"[^>]*>([^<]+)</i)?.[1] || ''));
    if (!(price > 0) || cards.has(id)) throw Error('Prix ou identité AMK incohérent');
    cards.set(id, {id, url: url.href, title: text(heading), price, status});
  }
  if (!total) throw Error('Catalogue occasions AMK non reconnu');
  const pages = new Set<string>();
  for (const link of html.matchAll(/<a\b[^>]*>/gi)) {
    if (!/class="[^"]*\bpage-link\b/.test(link[0])) continue;
    const href = link[0].match(/href="([^"]+)"/)?.[1];
    if (!href) continue;
    const next = new URL(sDecode(href), page);
    if (!isAmk(next) || !/^\/shop\/category\/(?:annonces-vehicules-d-occasion-6|6)(?:\/page\/\d+)?$/.test(next.pathname)) continue;
    next.searchParams.set('ppg', '200');
    if (next.href !== page.href) pages.add(next.href);
  }
  return {cards: [...cards.values()], total, pages: [...pages]};
}

export function parseAmk(html: string, card: ReturnType<typeof amkCatalogue>['cards'][number]) {
  const identity = html.match(/class="[^"]*product_template_id"[^>]*name="product_template_id"[^>]*value="(\d+)"/i)?.[1];
  const content = html.split('<div id="product_details"')[1]?.split('</form>')[0] || '';
  const title = text(content.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i)?.[1] || '');
  const price = amount(text(content.match(/class="oe_price"[^>]*>[\s\S]*?class="oe_currency_value"[^>]*>([^<]+)</i)?.[1] || ''));
  if (identity !== card.id || title !== card.title || price !== card.price) throw Error('Identité ou prix de fiche AMK incohérent');
  const descriptionHtml = content.split('</h1>')[1]?.split(/<div\b[^>]*class="[^"]*o_wsale_product_details_content_section_price[^"]*"/i)[0] || '';
  const description = text(descriptionHtml);
  const date = description.match(/Mise en circulation\s*:\s*(\d{2}\/((?:19|20)\d{2}))/i);
  const mileage = description.match(/Kilom[ée]trage\s*:\s*([\d ]+)\s*km/i);
  const fuel = description.match(/[ÉE]nergie\s*:\s*([^\n]+)/i)?.[1];
  if (!date || !mileage || !description) throw Error('Caractéristiques AMK absentes');
  const gallery = html.split('id="product_details"')[0].split('id="product_detail"')[1] || '';
  const photos = new Map<string, string>();
  for (const image of gallery.matchAll(/<img\b[^>]*src="([^"]+)"[^>]*>/gi)) {
    if (!/\bproduct_detail_img\b/.test(image[0])) continue;
    const src = new URL(sDecode(image[1]), origin);
    const path = src.pathname.match(/^\/web\/image\/(product\.product|product\.image)\/(\d+)\/image_\d+/);
    if (!isAmk(src) || !path || (path[1] === 'product.product' && path[2] !== card.id)) continue;
    const key = path[1] + '/' + path[2];
    if (!photos.has(key)) photos.set(key, src.href);
  }
  if (!photos.size) throw Error('Galerie propre à la fiche AMK absente');
  return {reference: card.id, url: card.url, titre: title, prix: price, type: 'voiture', etat: 'occasion',
    marque: title.split(' ')[0], description: [card.status, description].filter(Boolean).join('\n\n'),
    annee: date[2], mise_en_circulation: date[1], kilometrage: Number(mileage[1].replace(/ /g, '')),
    carburant: fuel, puissance_din: description.match(/Puissance\s*:\s*(\d+)\s*ch/i)?.[1],
    boite: /\bBVA\b|\be-DCS6\b|\bDSG\b|\bDCT\b|\bS[- ]TRONIC\b/i.test(title) ? 'Automatique' :
      description.match(/Bo[iî]te(?: de vitesses?)?\s*:\s*([^\n]+)/i)?.[1],
    photos: [...photos.values()].join('|'), ville: 'Lille', code_postal: '59000',
    contact_nom: 'AMK Motors (garage)', contact_telephone: '0768582214'};
}

export async function readAmk(fetchPage: Fetcher, digest: (url: string) => Promise<string | null>, memory?: CrawlMemory) {
  const home = await fetchPage(new URL('/nos-vehicules-d-occasions', origin));
  if (!isAmk(home.url) || !/annonces-vehicules-d-occasion-6/.test(home.text) ||
      !/59000\s+Lille/.test(text(home.text)) || !/tel:\+33768582214/.test(home.text)) throw Error('Catalogue ou coordonnées AMK non confirmés');
  const queue = [catalogue.href], seen = new Set<string>(), cards = new Map<string, ReturnType<typeof amkCatalogue>['cards'][number]>();
  let sourceTotal = 0;
  while (queue.length) {
    if (seen.size >= 30) throw Error('Pagination AMK trop longue');
    const link = queue.shift()!;
    if (seen.has(link)) continue;
    seen.add(link);
    const page = await fetchPage(new URL(link));
    if (!isAmk(page.url)) throw Error('Catalogue AMK redirigé');
    const parsed = amkCatalogue(page.text, page.url);
    sourceTotal += parsed.total;
    for (const card of parsed.cards) {
      if (cards.has(card.id)) throw Error('Annonce AMK répétée entre les pages');
      cards.set(card.id, card);
    }
    for (const next of parsed.pages) if (!seen.has(next) && !queue.includes(next)) queue.push(next);
  }
  if (!cards.size) throw Error('Aucune occasion disponible dans le catalogue AMK');
  const fingerprint = [...cards.values()].map(card => card.id + ':' + card.price + ':' + card.status).join('|');
  const scope = 'amk-v1:' + fingerprint;
  const byUrl = new Map([...cards.values()].map(card => [card.url, card]));
  const rows: any = await eachDetailResumable(scope, [...byUrl.keys()], async link => {
    const page = await fetchPage(new URL(link));
    if (!isAmk(page.url) || !detailPath.test(page.url.pathname)) throw Error('Fiche AMK redirigée hors catalogue');
    const row = parseAmk(page.text, byUrl.get(link)!);
    const unique = new Map<string, string>(), photos = row.photos.split('|');
    for (let offset = 0; offset < photos.length; offset += 4) {
      const batch = photos.slice(offset, offset + 4), hashes = await Promise.all(batch.map(digest));
      for (const [index, hash] of hashes.entries()) {
        if (!hash) throw Error('Photo AMK inaccessible');
        if (!unique.has(hash)) unique.set(hash, batch[index]);
      }
    }
    return {...row, photos: [...unique.values()].join('|')};
  }, memory, 2);
  return Object.assign(rows, {platform: 'AMK Motors (Odoo occasions)', sector: 'vehicules', total: cards.size,
    stats: {...rows.stats, pages: seen.size, expected_total: cards.size, source_total: sourceTotal}});
}
