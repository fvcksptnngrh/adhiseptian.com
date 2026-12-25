const PROFILE_URL = 'https://open.kattis.com/users/adhihi'
const CACHE_SECONDS = 6 * 60 * 60

function jsonResponse(data, status, cacheControl) {
  return new Response(JSON.stringify(data), {
    status: status || 200,
    headers: {
      'Content-Type': 'application/json',
      'Access-Control-Allow-Origin': '*',
      'Cache-Control': cacheControl || 'no-store'
    }
  })
}

function readStat(html, label) {
  const match = html.match(new RegExp('info_label">\\s*' + label + '\\s*</span>\\s*<span class="important_text">\\s*([\\d.,]+)\\s*<'))
  return match ? Number(match[1].replace(/,/g, '')) : null
}

export async function onRequest(context) {
  if (context.request.method !== 'GET') {
    return jsonResponse({ error: 'Method not allowed' }, 405)
  }

  // caches is only available on Cloudflare, not in local tests
  const cache = typeof caches !== 'undefined' ? caches.default : null
  const cacheKey = new Request(new URL('/api/kattis', context.request.url).toString())
  const cached = cache && await cache.match(cacheKey)
  if (cached) return cached

  try {
    const response = await fetch(PROFILE_URL, {
      headers: { 'User-Agent': 'portfolio-kattis-tracker', 'Accept': 'text/html' }
    })
    if (!response.ok) {
      return jsonResponse({ error: 'Kattis is unavailable right now', upstream_status: response.status }, 502)
    }

    const html = await response.text()
    const rank = readStat(html, 'Rank')
    const score = readStat(html, 'Score')

    // Never report made-up zeros when the page layout changes
    if (rank === null || score === null) {
      return jsonResponse({ error: 'Unable to read the Kattis profile' }, 502)
    }

    const result = jsonResponse(
      { rank: rank, score: score, profile_url: PROFILE_URL, fetched_at: new Date().toISOString() },
      200,
      'public, max-age=' + CACHE_SECONDS
    )
    if (cache) context.waitUntil(cache.put(cacheKey, result.clone()))
    return result
  } catch (err) {
    return jsonResponse({ error: 'Unable to reach Kattis' }, 502)
  }
}
