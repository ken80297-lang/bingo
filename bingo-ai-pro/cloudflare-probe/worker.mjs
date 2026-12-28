// Independent, read-only diagnostic. No database access, no automatic traffic.
const BASE = 'https://api.taiwanlottery.com/TLCAPIWeB/Lottery/';
const CACHE_TTL = 30_000;
const cache = new Map();
const inFlight = new Map();

function json(data, status = 200) {
  return Response.json(data, { status, headers: { 'Cache-Control': 'no-store' } });
}
function taipeiDay(ms = Date.now()) {
  return new Date(ms + 8 * 60 * 60 * 1000).toISOString().slice(0, 10);
}
function parseRow(row, kind) {
  if (!row || !/^\d{9}$/.test(String(row.drawTerm))) return null;
  const raw = row.bigShowOrder;
  if (!Array.isArray(raw) || raw.length !== 20 || !raw.every(x => /^(?:0?[1-9]|[1-7][0-9]|80)$/.test(String(x)))) return null;
  const numbers = raw.map(Number);
  const superNumber = Number(kind === 'latest' ? row.prizeNum?.bullEye ?? row.bullEyeTop : row.bullEyeTop);
  if (new Set(numbers).size !== 20 || !numbers.includes(superNumber)) return null;
  return { issue: String(row.drawTerm), numbers, super_number: superNumber,
    odd_even: row.oddEvenTop ?? null,
    raw_draw_date: row.dDate && !String(row.dDate).startsWith('0001-01-01') ? row.dDate : null };
}
async function probe(kind, colo, now = Date.now()) {
  const day = taipeiDay(now);
  const key = kind + ':' + day;
  const hit = cache.get(key);
  if (hit && (hit.denied || now - hit.at < CACHE_TTL)) {
    return {...hit.result, cache_hit: true, request_colo: colo};
  }
  if (inFlight.has(key)) return inFlight.get(key);
  const task = (async () => {
    const url = new URL(BASE + (kind === 'latest' ? 'LatestBingoResult' : 'BingoResult'));
    if (kind === 'daily') {
      url.searchParams.set('openDate', day);
      url.searchParams.set('pageNum', '1');
      url.searchParams.set('pageSize', '203');
    }
    const start = Date.now();
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 10_000);
    let result;
    try {
      const response = await fetch(url, {
        headers: {'Accept': 'application/json', 'User-Agent': 'BingoAIPro-ReadOnlyProbe/1.0'},
        signal: controller.signal, redirect: 'manual'
      });
      const received = () => new Date().toISOString();
      if (!response.ok) {
        result = {kind, date:day, upstream_status:response.status,
          status:'upstream_error', observed_at:received(), elapsed_ms:Date.now()-start,
          stop: response.status === 403 || response.status === 429};
      } else {
        const payload = await response.json();
        const content = payload?.content;
        const rows = kind === 'latest' ? [content?.lotteryBingoLatestPost] : content?.bingoQueryResult;
        if (String(payload?.rtCode) !== '0' || !Array.isArray(rows)) throw Error('unexpected_schema');
        const parsed = rows.map(row => parseRow(row, kind)).filter(Boolean);
        const distinct = new Map(parsed.map(row => [row.issue, row]));
        const sorted = [...distinct.values()].sort((a,b) => Number(b.issue)-Number(a.issue));
        result = {kind,date:day,upstream_status:response.status,
          status: parsed.length === rows.length && distinct.size === rows.length ? 'ok' : 'invalid_rows',
          observed_at:received(),elapsed_ms:Date.now()-start,
          total_rows: rows.length, valid_rows:distinct.size,
          latest: sorted[0] ?? null,
          upstream_date:response.headers.get('date'),
          upstream_age:response.headers.get('age')};
      }
    } catch (e) {
      result = {kind,date:day,status:controller.signal.aborted ? 'timeout' : 'error',
        observed_at:new Date().toISOString(),elapsed_ms:Date.now()-start};
    } finally { clearTimeout(timer); }
    result.request_colo = colo;
    // Cache is local to this isolate. Drop entries from older dates.
    for (const k of cache.keys()) if (!k.endsWith(':' + day)) cache.delete(k);
    cache.set(key,{at:Date.now(),result,denied:result.stop === true});
    return {...result,cache_hit:false};
  })();
  inFlight.set(key, task);
  try { return await task; } finally { inFlight.delete(key); }
}

export default {
  async fetch(req, env) {
    const path = new URL(req.url).pathname;
    const colo = req.cf?.colo ?? null;
    if (path === '/' || path === '/health') {
      return json({service:'bingo-official-readonly-probe',ready:!!env.PROBE_TOKEN,colo,
        automated_polling:false});
    }
    if (req.method !== 'POST' || !['/probe/latest','/probe/daily'].includes(path)) {
      return json({error:'not_found'},404);
    }
    if (!env.PROBE_TOKEN || req.headers.get('Authorization') !== 'Bearer ' + env.PROBE_TOKEN) {
      return json({error:'unauthorized'},401);
    }
    const result = await probe(path.endsWith('latest') ? 'latest' : 'daily', colo);
    console.log(JSON.stringify(result));
    return json(result);
  }
};
