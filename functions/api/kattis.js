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

function decodeEntities(text) {
  return text
    .replace(/&#(\d+);/g, function (_, n) { return String.fromCodePoint(Number(n)) })
    .replace(/&#x([0-9a-f]+);/gi, function (_, n) { return String.fromCodePoint(parseInt(n, 16)) })
    .replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&')
}

// Top 10 of the campus, plus my own row when it is further down
function readLeaderboard(html) {
  const users = []
  const rows = html.match(/<tr[\s\S]*?<\/tr>/g) || []
  rows.forEach(function (row) {
    const rank = row.match(/<td[^>]*>\s*(\d+)\s*<\/td>/)
    const user = row.match(/href="\/users\/([^"\/]+)"[^>]*>([^<]+)</)
    const score = row.match(/<td[^>]*>\s*([\d,]+\.\d+)\s*<\/td>/)
    if (!rank || !user || !score) return
    users.push({
      rank: Number(rank[1]),
      name: decodeEntities(user[2].trim()),
      score: Number(score[1].replace(/,/g, '')),
      me: user[1] === 'adhihi'
    })
  })
  return users.filter(function (u, i) { return i < 10 || u.me })
}

// Extra rankings are optional: a failure hides them instead of breaking the card
async function optionalPage(url) {
  try {
    const response = await fetchPage(url)
    return response.ok ? await response.text() : ''
  } catch (err) {
    return ''
  }
}

export async function onRequest(context) {
  if (context.request.method !== 'GET') {
    return jsonResponse({ error: 'Method not allowed' }, 405)
  }

  // caches is only available on Cloudflare, not in local tests
  const cache = typeof caches !== 'undefined' ? caches.default : null
  const cacheKey = new Request(new URL('/api/kattis?v=3', context.request.url).toString())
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
      optionalPage(CAMPUS_URL),
      optionalPage(PROVINCE_URL)
    ])

    const result = jsonResponse(
      { rank: rank, score: score, campus_rank: readRowRank(extra[0], '/users/adhihi'),
        campus_province_rank: readRowRank(extra[1], CAMPUS_PATH),
        leaderboard: readLeaderboard(extra[0]), profile_url: PROFILE_URL, fetched_at: new Date().toISOString() },
      200,
      'public, max-age=' + CACHE_SECONDS
    )
    if (cache) context.waitUntil(cache.put(cacheKey, result.clone()))
    return result
  } catch (err) {
    return jsonResponse({ error: 'Unable to reach Kattis' }, 502)
  }
}
