# Zero-Cookie Bilibili Extraction via Browser MCP (`chrome-devtools-mcp`)

When `chrome-devtools-mcp` is connected to the user's running Chrome or Microsoft Edge browser, you can extract logged-in Bilibili metadata, official chapters (`view_points`), AI/CC subtitles, and pinned UP-owner errata comments **without exporting or storing `SESSDATA` / cookies on disk**.

> **Security Rule**: Never read, log, or persist `document.cookie` or `SESSDATA`. All API calls below execute inside the already-authenticated Bilibili tab via `credentials: 'include'` and return only public video metadata, subtitles, and comments.

---

## 1. Locate or Open the Bilibili Tab

1. Call `list_pages` on `chrome-devtools` MCP to find an open Bilibili video tab.
2. If the user provided a URL that is not yet open, call `new_page` (optionally `background: true`) and wait for load completion with `wait_for`.

---

## 2. Extract Metadata & Active Part (`cid`) via `evaluate_script`

Run this function on the target `pageId` (supports multi-part `?p=N` videos):

```javascript
() => {
  const state = window.__INITIAL_STATE__ || {};
  const vd = state.videoData || {};
  const pages = Array.isArray(vd.pages) ? vd.pages : [];
  const pParam = Number(new URLSearchParams(location.search).get('p') || '1');
  const activePage = pages[Math.max(0, pParam - 1)] || pages[0] || {};
  return {
    bvid: vd.bvid || state.bvid || null,
    aid: vd.aid || state.aid || null,
    cid: activePage.cid || vd.cid || null,
    partIndex: pParam,
    partTitle: activePage.part || '',
    title: vd.title || document.title,
    uploader: vd.owner?.name || '',
    duration: activePage.duration || vd.duration || 0,
    desc: (vd.desc || '').slice(0, 1500),
    pagesCount: pages.length,
    pages: pages.slice(0, 50).map((p) => ({
      page: p.page,
      cid: p.cid,
      part: p.part,
      duration: p.duration,
    })),
  };
}
```

---

## 3. Fetch Logged-In AI / CC Subtitles & Chapters

### Option A: Reuse `list_network_requests`
Check `list_network_requests` for `/x/player/wbi/v2` or `aisubtitle.hdslb.com` responses captured during page load.

### Option B: In-Page WBI Signed `fetch` Fallback
If the network log does not contain the subtitle body, execute this self-contained script inside the Bilibili tab using `(aid, bvid, cid)` from Step 2:

```javascript
async (aid, bvid, cid) => {
  function md5(str) {
    const utf8 = new TextEncoder().encode(str);
    const words = [];
    for (let i = 0; i < utf8.length; i++) {
      words[i >> 2] |= utf8[i] << ((i % 4) * 8);
    }
    const bitLen = utf8.length * 8;
    words[utf8.length >> 2] |= 0x80 << ((utf8.length % 4) * 8);
    words[(((utf8.length + 8) >> 6) << 4) + 14] = bitLen;
    const K = Array.from({ length: 64 }, (_, i) => Math.floor(Math.abs(Math.sin(i + 1)) * 4294967296));
    const S = [
      7,12,17,22,7,12,17,22,7,12,17,22,7,12,17,22,
      5,9,14,20,5,9,14,20,5,9,14,20,5,9,14,20,
      4,11,16,23,4,11,16,23,4,11,16,23,4,11,16,23,
      6,10,15,21,6,10,15,21,6,10,15,21,6,10,15,21,
    ];
    let a0 = 0x67452301, b0 = 0xefcdab89, c0 = 0x98badcfe, d0 = 0x10325476;
    const add = (x, y) => (x + y) >>> 0;
    const rotl = (x, n) => ((x << n) | (x >>> (32 - n))) >>> 0;
    for (let i = 0; i < words.length; i += 16) {
      let A = a0, B = b0, C = c0, D = d0;
      for (let j = 0; j < 64; j++) {
        let f, g;
        if (j < 16) { f = (B & C) | (~B & D); g = j; }
        else if (j < 32) { f = (D & B) | (~D & C); g = (5 * j + 1) % 16; }
        else if (j < 48) { f = B ^ C ^ D; g = (3 * j + 5) % 16; }
        else { f = C ^ (B | ~D); g = (7 * j) % 16; }
        const tmp = D;
        D = C;
        C = B;
        B = add(B, rotl(add(add(A, f), add(K[j], words[i + g] || 0)), S[j]));
        A = tmp;
      }
      a0 = add(a0, A); b0 = add(b0, B); c0 = add(c0, C); d0 = add(d0, D);
    }
    return [a0, b0, c0, d0].map((v) =>
      [0, 8, 16, 24].map((s) => ((v >>> s) & 0xff).toString(16).padStart(2, '0')).join('')
    ).join('');
  }

  const MIXIN = [
    46,47,18,2,53,8,23,32,15,50,10,31,58,3,45,35,27,43,5,49,33,9,42,19,29,28,14,39,12,38,41,13,
    37,48,7,16,24,55,40,61,26,17,0,1,60,51,30,4,22,25,54,21,56,59,6,63,57,62,11,36,20,34,44,52,
  ];
  const navRes = await fetch('https://api.bilibili.com/x/web-interface/nav', { credentials: 'include' }).then((r) => r.json());
  const wbiImg = navRes?.data?.wbi_img || {};
  const imgKey = (wbiImg.img_url || '').split('/').pop().split('.')[0];
  const subKey = (wbiImg.sub_url || '').split('/').pop().split('.')[0];
  const rawKey = imgKey + subKey;
  const mixinKey = MIXIN.map((i) => rawKey[i] || '').join('').slice(0, 32);

  const params = new URLSearchParams({
    aid: String(aid),
    bvid: String(bvid),
    cid: String(cid),
    wts: String(Math.floor(Date.now() / 1000)),
  });
  const sorted = [...params.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  const query = sorted
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v.replace(/[!'()*]/g, ''))}`)
    .join('&');
  const wRid = md5(query + mixinKey);
  const playerUrl = `https://api.bilibili.com/x/player/wbi/v2?${query}&w_rid=${wRid}`;
  const playerData = await fetch(playerUrl, { credentials: 'include' }).then((r) => r.json());
  const subs = playerData?.data?.subtitle?.subtitles || [];
  const viewPoints = playerData?.data?.view_points || [];
  if (!subs.length) {
    return { hasSubtitles: false, viewPoints, subtitles: [] };
  }
  const preferred =
    subs.find((s) => /zh/i.test(s.lan || '') && !/ai/i.test(s.lan || '')) ||
    subs.find((s) => /zh/i.test(s.lan || '')) ||
    subs[0];
  const subUrl = preferred.subtitle_url.startsWith('//') ? 'https:' + preferred.subtitle_url : preferred.subtitle_url;
  const subJson = await fetch(subUrl).then((r) => r.json());
  return {
    hasSubtitles: true,
    lan: preferred.lan,
    lan_doc: preferred.lan_doc,
    viewPoints,
    subtitleJson: subJson,
  };
}
```

Save `subtitleJson` to a temporary `subtitle.json` file and pass `--subtitle-file <path>` to `video_prep.py prepare` (or run `video_prep.py format-subtitles`).

---

## 4. Fetch Pinned & Top Comments (Errata / Source Links)

```javascript
async (aid) => {
  const res = await fetch(
    `https://api.bilibili.com/x/v2/reply/main?type=1&oid=${aid}&mode=3&ps=10`,
    { credentials: 'include' }
  ).then((r) => r.json());
  const top = res?.data?.top_replies || [];
  const hot = (res?.data?.replies || []).slice(0, 5);
  const pick = (r) => ({
    uname: r.member?.uname,
    like: r.like,
    message: r.content?.message,
  });
  return { top: top.map(pick), hot: hot.map(pick) };
}
```
