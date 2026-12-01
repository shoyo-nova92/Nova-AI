// Contract-derived local stand-in. Synthetic tone, never a HeyGen voice sample.
const http = require('http');
let requests = [];
http.createServer((req, res) => {
  const url = new URL(req.url, 'http://localhost');
  if (req.method === 'GET' && url.pathname === '/requests') {
    res.setHeader('Content-Type', 'application/json');
    return res.end(JSON.stringify(requests));
  }
  if (req.method === 'DELETE' && url.pathname === '/requests') {
    requests = []; return res.end('{}');
  }
  if (req.method !== 'POST' || url.pathname !== '/api/v1/audio/speech') {
    res.writeHead(501); return res.end('Outside simulated contract');
  }
  let raw = '';
  req.on('data', data => raw += data);
  req.on('end', () => {
    let body;
    try { body = JSON.parse(raw); } catch { res.writeHead(400); return res.end('{}'); }
    requests.push({body, authorized: req.headers.authorization === 'Bearer simulation-only'});
    if (!body.input || !body.voice || !body.model || body.response_format !== 'pcm') {
      res.writeHead(400); return res.end('{}');
    }
    const status = Number(url.searchParams.get('status') || 200);
    const respond = () => {
      if (res.destroyed) return;
      if (status !== 200) {
        res.writeHead(status, {'Content-Type': 'application/json', 'Retry-After': '60'});
        return res.end(JSON.stringify({error: {message: 'Simulated provider failure', metadata: status === 429 ? {
          limit_source: 'openrouter_free_tier_daily',
          headers: {'X-RateLimit-Reset': String(Date.now() + 120000)}
        } : {}}}));
      }
      const shape = url.searchParams.get('shape');
      if (shape === 'json') { res.writeHead(200, {'Content-Type':'application/json'}); return res.end('{}'); }
      const rate = Number(url.searchParams.get('rate') || 44100);
      res.writeHead(200, {'Content-Type': `audio/pcm;rate=${rate};channels=1`, 'X-Generation-Id': 'simulated'});
      if (shape === 'empty') return res.end();
      if (shape === 'odd') return res.end(Buffer.from([1,2,3]));
      const pcm = Buffer.alloc(Math.floor(rate / 10) * 2);
      for (let i=0; i<pcm.length/2; i++) pcm.writeInt16LE(Math.round(1800*Math.sin(2*Math.PI*440*i/rate)), i*2);
      res.end(pcm);
    };
    if (body.input === 'Earlier progress') setTimeout(respond, 1800);
    else respond();
  });
}).listen(process.env.PORT || 4500);
