// Свой HTTP-туннель через прокси аккаунта для undici (youtubei.js: проверка входа и загрузка YouTube).
//
// Почему не undici ProxyAgent: он шлёт прокси `CONNECT www.youtube.com:443` с заголовком `host: www.youtube.com`
// (без порта). С 30.11 по дороге от этого ПК до прокси что-то (DPI провайдера) ловит открытый текст
// `host: www.youtube.com` в CONNECT: прокси отвечает 200, а TLS через ~10 с обрывается (ECONNRESET). Тот же CONNECT
// с `Host: www.youtube.com:443` (так шлют Python urllib и curl) или вовсе без Host проходит. studio.youtube.com,
// google.com и прочие не задеты. Поменять Host у ProxyAgent нельзя — он перетирает его своим, поэтому туннель свой:
// net → CONNECT одним куском (Host с портом) → ждём 200 → tls.connect({socket, servername}) → сокет отдаём undici.
//
// Поддержан только http:// прокси (с Basic-входом или без). socks*:// и https:// идут прежним ProxyAgent.
import net from 'node:net';
import tls from 'node:tls';

/** Как у undici (connectTimeout по умолчанию): прокси + CONNECT + TLS — не дольше 10 с. */
export const DEFAULT_CONNECT_TIMEOUT_MS = 10_000;
const MAX_RESPONSE_HEAD = 16 * 1024;

export class ProxyTunnelError extends Error {
  constructor(message, { code = 'PROXY_TUNNEL', statusCode = null } = {}) {
    super(message);
    this.name = 'ProxyTunnelError';
    this.code = code;
    this.statusCode = statusCode;
  }
}

/** `[::1]` → `::1` (для net.connect / SNI); имена и IPv4 — как есть. */
function bareHost(hostname) {
  const value = String(hostname || '');
  return value.startsWith('[') && value.endsWith(']') ? value.slice(1, -1) : value;
}

/** host:port для строки CONNECT и заголовка Host; IPv6 — в скобках. */
export function authority(hostname, port) {
  const host = bareHost(hostname);
  return `${net.isIPv6(host) ? `[${host}]` : host}:${port}`;
}

/** Разбор адреса прокси: только http://; вход — из адреса (Basic). */
export function parseProxyUrl(proxyUrl) {
  const url = proxyUrl instanceof URL ? proxyUrl : new URL(String(proxyUrl));
  if (url.protocol !== 'http:') {
    throw new ProxyTunnelError(`unsupported proxy scheme ${url.protocol} (only http:// tunnels)`, { code: 'PROXY_SCHEME' });
  }
  let authorization = '';
  if (url.username || url.password) {
    const user = decodeURIComponent(url.username);
    const pass = decodeURIComponent(url.password);
    authorization = `Basic ${Buffer.from(`${user}:${pass}`).toString('base64')}`;
  }
  return { host: bareHost(url.hostname), port: Number(url.port || 80), authorization };
}

/** Байты CONNECT — одним куском, Host с портом (как Python / curl). */
export function connectRequest(targetHost, targetPort, authorization = '') {
  const target = authority(targetHost, targetPort);
  const lines = [`CONNECT ${target} HTTP/1.1`, `Host: ${target}`];
  if (authorization) lines.push(`Proxy-Authorization: ${authorization}`);
  return `${lines.join('\r\n')}\r\n\r\n`;
}

/**
 * Голова ответа прокси на CONNECT → { statusCode, statusText }; не 2xx — понятная ошибка
 * (407 — вход в прокси не принят, 403 — прокси не пускает к этому адресу).
 */
export function parseConnectResponse(head, target = '') {
  const statusLine = String(head).split('\r\n', 1)[0];
  const match = /^HTTP\/\d(?:\.\d)?\s+(\d{3})(?:\s+(.*))?$/.exec(statusLine);
  if (!match) {
    throw new ProxyTunnelError(`proxy sent a non-HTTP answer to CONNECT ${target}`.trim(), { code: 'PROXY_BAD_RESPONSE' });
  }
  const statusCode = Number(match[1]);
  const statusText = (match[2] || '').trim();
  if (statusCode >= 200 && statusCode < 300) return { statusCode, statusText };
  // Без «403»/«forbidden»/«unauthorized» в тексте: app/providers/youtube.py по этим словам решает «вход умер»,
  // а это отказ прокси, не YouTube. Код ответа — в statusCode.
  if (statusCode === 407) {
    throw new ProxyTunnelError('proxy rejected its login/password (proxy auth required, status 407)',
      { code: 'PROXY_AUTH', statusCode });
  }
  if (statusCode === 403) {
    throw new ProxyTunnelError(`proxy denied the tunnel to ${target} (proxy ACL)`, { code: 'PROXY_DENIED', statusCode });
  }
  throw new ProxyTunnelError(`proxy CONNECT to ${target} failed (proxy status ${statusCode})`,
    { code: 'PROXY_CONNECT', statusCode });
}

/**
 * Сырой туннель через http-прокси к host:port. Возвращает net.Socket сразу после 200
 * (данные, пришедшие вслед за головой ответа, возвращены в сокет).
 */
export function openTunnel({ proxy, host, port, timeout = DEFAULT_CONNECT_TIMEOUT_MS, signal = null }) {
  const { host: proxyHost, port: proxyPort, authorization } = typeof proxy === 'string' || proxy instanceof URL
    ? parseProxyUrl(proxy) : proxy;
  const target = authority(host, port);
  return new Promise((resolve, reject) => {
    const socket = net.connect({ host: proxyHost, port: proxyPort });
    let settled = false;
    let head = Buffer.alloc(0);
    const finish = (error) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      socket.removeListener('data', onData);
      socket.removeListener('error', onError);
      socket.removeListener('close', onClose);
      if (signal) signal.removeEventListener('abort', onAbort);
      if (error) {
        socket.destroy();
        reject(error);
      } else {
        resolve(socket);
      }
    };
    const onError = (error) => finish(new ProxyTunnelError(
      `proxy connection failed: ${error.code || error.message}`, { code: error.code || 'PROXY_SOCKET' }));
    const onClose = () => finish(new ProxyTunnelError(`proxy closed the connection before answering CONNECT ${target}`,
      { code: 'PROXY_CLOSED' }));
    const onAbort = () => finish(signal.reason instanceof Error ? signal.reason : new ProxyTunnelError('aborted', { code: 'ABORT_ERR' }));
    const onData = (chunk) => {
      head = Buffer.concat([head, chunk]);
      const end = head.indexOf('\r\n\r\n');
      if (end < 0) {
        if (head.length > MAX_RESPONSE_HEAD) {
          finish(new ProxyTunnelError('proxy answer to CONNECT is too long', { code: 'PROXY_BAD_RESPONSE' }));
        }
        return;
      }
      try {
        parseConnectResponse(head.subarray(0, end).toString('latin1'), target);
      } catch (error) {
        finish(error);
        return;
      }
      // Пауза: до подписки следующего читателя (TLS / undici) данные не теряются.
      socket.pause();
      const rest = head.subarray(end + 4);
      if (rest.length) socket.unshift(rest);
      finish(null);
    };
    const timer = setTimeout(() => finish(new ProxyTunnelError(
      `proxy CONNECT to ${target} timed out after ${timeout} ms`, { code: 'UND_ERR_CONNECT_TIMEOUT' })), timeout);
    if (signal) {
      if (signal.aborted) {
        onAbort();
        return;
      }
      signal.addEventListener('abort', onAbort, { once: true });
    }
    socket.setNoDelay(true);
    socket.on('error', onError);
    socket.on('close', onClose);
    socket.on('data', onData);
    socket.once('connect', () => socket.write(connectRequest(host, port, authorization)));
  });
}

/** TLS поверх готового туннеля; ALPN http/1.1 — undici здесь говорит HTTP/1.1, как и через ProxyAgent. */
export function tlsOverTunnel(socket, { servername, timeout = DEFAULT_CONNECT_TIMEOUT_MS, tlsOptions = {} }) {
  return new Promise((resolve, reject) => {
    const sni = servername && !net.isIP(servername) ? servername : undefined;
    const secure = tls.connect({ ALPNProtocols: ['http/1.1'], ...tlsOptions, socket, servername: sni });
    // openTunnel оставил сокет на паузе (чтобы ничего не потерять) — TLS читает тот же handle, снимаем.
    socket.resume();
    const timer = setTimeout(() => {
      secure.destroy();
      reject(new ProxyTunnelError(`TLS handshake with ${servername} timed out after ${timeout} ms`,
        { code: 'UND_ERR_CONNECT_TIMEOUT' }));
    }, timeout);
    secure.once('secureConnect', () => {
      clearTimeout(timer);
      secure.removeListener('error', onError);
      resolve(secure);
    });
    const onError = (error) => {
      clearTimeout(timer);
      secure.destroy();
      reject(error);
    };
    secure.once('error', onError);
  });
}

/** connect для undici `Agent`: (opts, callback) → туннель (+ TLS для https). */
export function tunnelConnector(proxyUrl, { timeout = DEFAULT_CONNECT_TIMEOUT_MS, tlsOptions = {} } = {}) {
  const proxy = parseProxyUrl(proxyUrl);
  return (opts, callback) => {
    const https = opts.protocol === 'https:';
    const host = bareHost(opts.hostname);
    const port = Number(opts.port) || (https ? 443 : 80);
    const started = Date.now();
    openTunnel({ proxy, host, port, timeout })
      .then((socket) => {
        if (!https) return socket;
        const left = Math.max(1, timeout - (Date.now() - started));
        return tlsOverTunnel(socket, { servername: opts.servername || host, timeout: left, tlsOptions })
          .catch((error) => {
            socket.destroy();
            throw error;
          });
      })
      .then((socket) => callback(null, socket), (error) => callback(error, null));
  };
}

/**
 * Диспетчер undici для прокси аккаунта: http:// — свой туннель (Agent + tunnelConnector);
 * socks*:// / https:// — прежний ProxyAgent; пусто — null (напрямую).
 */
export async function proxyDispatcher(proxyUrl, { undici = null, timeout = DEFAULT_CONNECT_TIMEOUT_MS } = {}) {
  const raw = String(proxyUrl || '').trim();
  if (!raw) return null;
  const lib = undici || await import('undici');
  if (new URL(raw).protocol === 'http:') {
    return new lib.Agent({ connect: tunnelConnector(raw, { timeout }) });
  }
  return new lib.ProxyAgent(raw);
}
