const PROFILE_URL = 'https://open.kattis.com/users/adhihi'
const CAMPUS_PATH = '/affiliations/uksw.edu'
const CAMPUS_URL = 'https://open.kattis.com' + CAMPUS_PATH
const PROVINCE_URL = 'https://open.kattis.com/countries/IDN/JT'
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

function fetchPage(url) {
  return fetch(url, {
    headers: { 'User-Agent': 'portfolio-kattis-tracker', 'Accept': 'text/html' }
  })
}

// Rank column of the first table row that links to the given path
function readRowRank(html, path) {
  const rows = html.match(/<tr[\s\S]*?<\/tr>/g) || []
  const row = rows.find(function (r) {
    // user rows also link to the campus, so skip them when looking for the campus itself
    return r.includes('href="' + path + '"') && (path.startsWith('/users/') || !r.includes('href="/users/'))
  })
  const match = row && row.match(/<td[^>]*>\s*(\d+)\s*<\/td>/)
  return match ? Number(match[1]) : null
}

// Extra rankings are optional: a failure hides them instead of breaking the card
async function optionalRank(url, path) {
  try {
    const response = await fetchPage(url)
    return response.ok ? readRowRank(await response.text(), path) : null
  } catch (err) {
    return null
  }
}

export async function onRequest(context) {
  if (context.request.method !== 'GET') {
    return jsonResponse({ error: 'Method not allowed' }, 405)
  }

  // caches is only available on Cloudflare, not in local tests
  const cache = typeof caches !== 'undefined' ? caches.default : null
  const cacheKey = new Request(new URL('/api/kattis?v=5', context.request.url).toString())
  const cached = cache && await cache.match(cacheKey)
  if (cached) return cached

  try {
    const response = await fetchPage(PROFILE_URL)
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

    const extra = await Promise.all([
      optionalRank(CAMPUS_URL, '/users/adhihi'),
      optionalRank(PROVINCE_URL, CAMPUS_PATH)
    ])

    const result = jsonResponse(
      { rank: rank, score: score, campus_rank: extra[0], campus_province_rank: extra[1], profile_url: PROFILE_URL, fetched_at: new Date().toISOString() },
      200,
      // browsers revalidate quickly; Cloudflare keeps it longer, unless a ranking is missing
      'public, max-age=60, s-maxage=' + (extra[0] && extra[1] ? CACHE_SECONDS : 60)
    )
    if (cache) context.waitUntil(cache.put(cacheKey, result.clone()))
    return result
  } catch (err) {
    return jsonResponse({ error: 'Unable to reach Kattis' }, 502)
  }
}
