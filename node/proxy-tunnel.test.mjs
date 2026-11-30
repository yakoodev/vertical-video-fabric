// node --test node/proxy-tunnel.test.mjs — свой туннель через http-прокси (node/proxy-tunnel.mjs):
// поддельный прокси на 127.0.0.1 (пишет, что прислали, отвечает 200 и пробрасывает к локальному TLS-серверу).
import assert from 'node:assert/strict';
import net from 'node:net';
import test from 'node:test';
import tls from 'node:tls';

import {
  authority,
  connectRequest,
  openTunnel,
  parseConnectResponse,
  parseProxyUrl,
  proxyDispatcher,
  ProxyTunnelError,
  tunnelConnector
} from './proxy-tunnel.mjs';

let undici = null;
try {
  undici = await import('undici');
} catch {
  undici = null;
}

// Самоподписанный сертификат только для тестов (CN/SAN = localhost, 100 лет).
const KEY = `-----BEGIN PRIVATE KEY-----
MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgiWy8vr/+6eDP9D7V
Keww886yMxCW+neHpPSi5/zV+aehRANCAAREAouRPqIIniorXxhGpJpkSPH8ITE9
4jJRuR8aRSNEys1U5MxKcWJpP+L99b7peJ8oJKq92JognHdQGdn9gk9D
-----END PRIVATE KEY-----
`;
const CERT = `-----BEGIN CERTIFICATE-----
MIIBljCCATugAwIBAgIUQEt5fVZvNZoVcFymNXIki3M29aIwCgYIKoZIzj0EAwIw
FDESMBAGA1UEAwwJbG9jYWxob3N0MCAXDTI2MTEzMDEyNDc0M1oYDzIxMjYxMTA2
MTI0NzQzWjAUMRIwEAYDVQQDDAlsb2NhbGhvc3QwWTATBgcqhkjOPQIBBggqhkjO
PQMBBwNCAAREAouRPqIIniorXxhGpJpkSPH8ITE94jJRuR8aRSNEys1U5MxKcWJp
P+L99b7peJ8oJKq92JognHdQGdn9gk9Do2kwZzAdBgNVHQ4EFgQURtGobpV409GN
H9wj+T8Z0jb5qA8wHwYDVR0jBBgwFoAURtGobpV409GNH9wj+T8Z0jb5qA8wDwYD
VR0TAQH/BAUwAwEB/zAUBgNVHREEDTALgglsb2NhbGhvc3QwCgYIKoZIzj0EAwID
SQAwRgIhANjEhCkhrbOquehHvlxANViY5BllVK2G4QWP7gvHCr/6AiEAmiCq5tTk
3LH0U4SszrhJNCADbBXheBqCwWpih0AnNMk=
-----END CERTIFICATE-----
`;

function listen(server) {
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve(server.address().port)));
}

/** Локальный HTTPS-сервер (HTTP/1.1 поверх tls): отвечает телом с SNI и ALPN. */
async function tlsOrigin() {
  const seen = [];
  const sockets = new Set();
  const server = tls.createServer({ key: KEY, cert: CERT, ALPNProtocols: ['http/1.1'] }, (socket) => {
    sockets.add(socket);
    socket.on('close', () => sockets.delete(socket));
    seen.push({ servername: socket.servername, alpn: socket.alpnProtocol });
    let buf = '';
    socket.on('data', (chunk) => {
      buf += chunk.toString('latin1');
      while (buf.includes('\r\n\r\n')) {
        const head = buf.slice(0, buf.indexOf('\r\n\r\n'));
        buf = buf.slice(buf.indexOf('\r\n\r\n') + 4);
        const path = head.split(' ')[1];
        const body = `ok ${path} sni=${socket.servername}`;
        socket.write(`HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nSet-Cookie: SIDCC=fresh; Path=/\r\n`
          + `Content-Length: ${Buffer.byteLength(body)}\r\n\r\n${body}`);
      }
    });
    socket.on('error', () => {});
  });
  const port = await listen(server);
  const close = () => {
    for (const socket of sockets) socket.destroy();
    server.close();
  };
  return { port, seen, close };
}

/**
 * Поддельный http-прокси: копит куски CONNECT как пришли; answer(head) → строка ответа
 * (по умолчанию 200) — и труба к 127.0.0.1:<порт из CONNECT>.
 */
async function fakeProxy({ answer = () => 'HTTP/1.1 200 Connection established\r\n\r\n', trailing = '' } = {}) {
  const connects = [];
  const sockets = new Set();
  const server = net.createServer((client) => {
    sockets.add(client);
    client.on('close', () => sockets.delete(client));
    client.on('error', () => {});
    const record = { chunks: [], head: '' };
    connects.push(record);
    let buf = Buffer.alloc(0);
    const onData = (chunk) => {
      record.chunks.push(chunk.toString('latin1'));
      buf = Buffer.concat([buf, chunk]);
      const end = buf.indexOf('\r\n\r\n');
      if (end < 0) return;
      client.removeListener('data', onData);
      record.head = buf.subarray(0, end + 4).toString('latin1');
      const reply = answer(record.head);
      if (!reply.startsWith('HTTP/1.1 200')) {
        client.end(reply);
        return;
      }
      const port = Number(/^CONNECT [^:\s]+:(\d+) /.exec(record.head)[1]);
      const upstream = net.connect(port, '127.0.0.1', () => {
        client.write(reply + trailing);
        const rest = buf.subarray(end + 4);
        if (rest.length) upstream.write(rest);
        client.pipe(upstream);
        upstream.pipe(client);
      });
      upstream.on('error', () => client.destroy());
      sockets.add(upstream);
      upstream.on('close', () => sockets.delete(upstream));
    };
    client.on('data', onData);
  });
  const port = await listen(server);
  const close = () => new Promise((resolve) => {
    for (const socket of sockets) socket.destroy();
    server.close(() => resolve());
  });
  return { port, connects, close };
}

test('CONNECT bytes: one chunk, Host with port, Basic auth from the URL', () => {
  const proxy = parseProxyUrl('http://us%40er:p%3Ass@127.0.0.1:3128');
  assert.equal(proxy.host, '127.0.0.1');
  assert.equal(proxy.port, 3128);
  assert.equal(proxy.authorization, `Basic ${Buffer.from('us@er:p:ss').toString('base64')}`);
  assert.equal(connectRequest('www.youtube.com', 443, proxy.authorization),
    'CONNECT www.youtube.com:443 HTTP/1.1\r\nHost: www.youtube.com:443\r\n'
    + `Proxy-Authorization: ${proxy.authorization}\r\n\r\n`);
  assert.equal(connectRequest('example.com', 80), 'CONNECT example.com:80 HTTP/1.1\r\nHost: example.com:80\r\n\r\n');
  assert.equal(authority('[::1]', 443), '[::1]:443');
  assert.equal(parseProxyUrl('http://127.0.0.1').port, 80);
  assert.equal(parseProxyUrl('http://127.0.0.1:8080').authorization, '');
});

test('only http:// proxies are tunnelled by hand', async () => {
  assert.throws(() => parseProxyUrl('socks5://127.0.0.1:1080'), (error) => error.code === 'PROXY_SCHEME');
  assert.throws(() => parseProxyUrl('https://127.0.0.1:443'), (error) => error.code === 'PROXY_SCHEME');
  const made = [];
  const lib = {
    Agent: class { constructor(opts) { made.push(['Agent', typeof opts.connect]); } },
    ProxyAgent: class { constructor(url) { made.push(['ProxyAgent', url]); } }
  };
  assert.equal(await proxyDispatcher('', { undici: lib }), null);
  assert.equal(await proxyDispatcher('   ', { undici: lib }), null);
  await proxyDispatcher('http://u:p@127.0.0.1:3128', { undici: lib });
  await proxyDispatcher('socks5://127.0.0.1:1080', { undici: lib });
  await proxyDispatcher('https://127.0.0.1:8443', { undici: lib });
  assert.deepEqual(made, [
    ['Agent', 'function'],
    ['ProxyAgent', 'socks5://127.0.0.1:1080'],
    ['ProxyAgent', 'https://127.0.0.1:8443']
  ]);
});

test('proxy answers: 2xx passes, 407 / 403 / others / garbage become clear errors', () => {
  assert.deepEqual(parseConnectResponse('HTTP/1.1 200 Connection established'), { statusCode: 200, statusText: 'Connection established' });
  assert.deepEqual(parseConnectResponse('HTTP/1.0 200'), { statusCode: 200, statusText: '' });
  const check = (head, code, statusCode, pattern) => assert.throws(
    () => parseConnectResponse(head, 'www.youtube.com:443'),
    (error) => error instanceof ProxyTunnelError && error.code === code && error.statusCode === statusCode
      && pattern.test(error.message));
  check('HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic', 'PROXY_AUTH', 407, /login\/password/);
  check('HTTP/1.1 403 Forbidden', 'PROXY_DENIED', 403, /denied the tunnel to www\.youtube\.com:443/);
  check('HTTP/1.1 502 Bad Gateway', 'PROXY_CONNECT', 502, /status 502/);
  check('SSH-2.0-OpenSSH', 'PROXY_BAD_RESPONSE', null, /non-HTTP/);
  // Отказ прокси не должен читаться как «вход YouTube умер» (app/providers/youtube.py: 403/forbidden/401…).
  for (const head of ['HTTP/1.1 407 Proxy Authentication Required', 'HTTP/1.1 403 Forbidden']) {
    try {
      parseConnectResponse(head, 'www.youtube.com:443');
    } catch (error) {
      assert.doesNotMatch(error.message.toLowerCase(), /sign in|signed in|cookie|401|403|unauthorized|forbidden/);
    }
  }
});

test('openTunnel: 407 and 403 from the proxy reject with the parsed error', async () => {
  for (const [reply, code] of [
    ['HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic realm="x"\r\nContent-Length: 0\r\n\r\n', 'PROXY_AUTH'],
    ['HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n', 'PROXY_DENIED']
  ]) {
    const proxy = await fakeProxy({ answer: () => reply });
    try {
      await assert.rejects(openTunnel({ proxy: `http://u:p@127.0.0.1:${proxy.port}`, host: 'www.youtube.com', port: 443 }),
        (error) => error.code === code);
    } finally {
      await proxy.close();
    }
  }
});

test('openTunnel: proxy closing, silence and dead port are reported, not hung', async () => {
  const silent = net.createServer((socket) => socket.on('error', () => {}));
  const silentPort = await listen(silent);
  const closing = net.createServer((socket) => socket.end());
  const closingPort = await listen(closing);
  try {
    await assert.rejects(openTunnel({ proxy: `http://127.0.0.1:${silentPort}`, host: 'a.test', port: 443, timeout: 150 }),
      (error) => error.code === 'UND_ERR_CONNECT_TIMEOUT');
    await assert.rejects(openTunnel({ proxy: `http://127.0.0.1:${closingPort}`, host: 'a.test', port: 443 }),
      (error) => error.code === 'PROXY_CLOSED');
  } finally {
    silent.close();
    closing.close();
  }
  // Порт, где никто не слушает: заняли и сразу освободили.
  const gone = net.createServer();
  const deadPort = await listen(gone);
  await new Promise((resolve) => gone.close(resolve));
  await assert.rejects(openTunnel({ proxy: `http://127.0.0.1:${deadPort}`, host: 'a.test', port: 443, timeout: 3000 }),
    (error) => error instanceof ProxyTunnelError && error.code === 'ECONNREFUSED' && /proxy connection failed/.test(error.message));
});

test('tunnelConnector: one-write CONNECT, then TLS with SNI over the tunnel', async () => {
  const origin = await tlsOrigin();
  const proxy = await fakeProxy();
  try {
    const connect = tunnelConnector(`http://user:secret@127.0.0.1:${proxy.port}`, { tlsOptions: { ca: CERT } });
    const socket = await new Promise((resolve, reject) => connect(
      { protocol: 'https:', hostname: 'localhost', host: `localhost:${origin.port}`, port: String(origin.port), servername: null },
      (error, sock) => (error ? reject(error) : resolve(sock))));
    assert.equal(socket.alpnProtocol, 'http/1.1');
    socket.write('GET /robots.txt HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n');
    const answer = await new Promise((resolve) => {
      let text = '';
      socket.on('data', (chunk) => {
        text += chunk;
        if (text.includes('sni=')) resolve(text);
      });
      socket.on('close', () => resolve(text));
    });
    socket.destroy();
    assert.match(answer, /^HTTP\/1\.1 200 OK/);
    assert.match(answer, /ok \/robots\.txt sni=localhost/);
    assert.equal(proxy.connects.length, 1);
    const [record] = proxy.connects;
    assert.equal(record.chunks.length, 1, 'CONNECT must go out in one write');
    assert.equal(record.head, `CONNECT localhost:${origin.port} HTTP/1.1\r\nHost: localhost:${origin.port}\r\n`
      + `Proxy-Authorization: Basic ${Buffer.from('user:secret').toString('base64')}\r\n\r\n`);
    assert.deepEqual(origin.seen, [{ servername: 'localhost', alpn: 'http/1.1' }]);
  } finally {
    await proxy.close();
    origin.close();
  }
});

test('tunnelConnector: bytes the proxy sends right after 200 are not lost (plain http target)', async () => {
  const proxy = await fakeProxy({ trailing: 'HELLO' });
  const echo = net.createServer((socket) => socket.on('error', () => {}));
  const port = await listen(echo);
  try {
    const connect = tunnelConnector(`http://127.0.0.1:${proxy.port}`);
    const socket = await new Promise((resolve, reject) => connect(
      { protocol: 'http:', hostname: 'localhost', port: String(port) },
      (error, sock) => (error ? reject(error) : resolve(sock))));
    // Как читает undici (client-h1): 'readable' + read() — сокет на паузе этому не мешает.
    const first = await new Promise((resolve) => socket.once('readable', () => resolve(String(socket.read()))));
    socket.destroy();
    assert.equal(first, 'HELLO');
    assert.equal(proxy.connects[0].head, `CONNECT localhost:${port} HTTP/1.1\r\nHost: localhost:${port}\r\n\r\n`);
  } finally {
    await proxy.close();
    echo.close();
  }
});

test('undici Agent + global fetch through the tunnel (as clientFetch uses it), proxy errors surface as cause',
  { skip: undici ? false : 'undici is not installed here' }, async () => {
    const origin = await tlsOrigin();
    const proxy = await fakeProxy();
    const agent = new undici.Agent({ connect: tunnelConnector(`http://u:p@127.0.0.1:${proxy.port}`, { tlsOptions: { ca: CERT } }) });
    try {
      for (const path of ['/robots.txt', '/account']) {
        const res = await fetch(`https://localhost:${origin.port}${path}`, { dispatcher: agent });
        assert.equal(res.status, 200);
        assert.equal(await res.text(), `ok ${path} sni=localhost`);
        assert.match(res.headers.get('set-cookie'), /SIDCC=fresh/);
      }
      // Каждый туннель — тем же CONNECT одним куском (сколько их, решает пул undici — как и у ProxyAgent).
      assert.ok(proxy.connects.length >= 1);
      for (const record of proxy.connects) {
        assert.equal(record.chunks.length, 1);
        assert.match(record.head, new RegExp(`^CONNECT localhost:${origin.port} HTTP/1\\.1\\r\\nHost: localhost:${origin.port}\\r\\n`));
      }
    } finally {
      await agent.close();
      await proxy.close();
    }
    const refusing = await fakeProxy({ answer: () => 'HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n' });
    const bad = new undici.Agent({ connect: tunnelConnector(`http://u:wrong@127.0.0.1:${refusing.port}`) });
    try {
      await assert.rejects(fetch(`https://localhost:${origin.port}/robots.txt`, { dispatcher: bad }),
        (error) => error.message === 'fetch failed' && error.cause?.code === 'PROXY_AUTH');
    } finally {
      await bad.close();
      await refusing.close();
      origin.close();
    }
  });
