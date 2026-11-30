// Проверка входа YouTube без браузера (зовёт app/session_keepalive.py): тот же youtubei.js, cookie и прокси,
// что у загрузки (node/youtube-upload.mjs), — так Google видит одного и того же клиента.
//
// Почему не браузер: у сервиса только cookie youtube.com, без accounts.google.com. Настоящая страница YouTube
// сверяет вход с Google, не находит его и сама стирает вход youtube.com — ложное «вылетел» (11.11, «vtubika»),
// а Google видит браузер, который теряет вход. youtubei.js ходит теми же cookie, что загрузка, и с ними работает.
//
// Только чтение: /account/account_menu (меню аккаунта) и, если задан канал, /account/accounts_list
// (переключатель каналов). Ни загрузок, ни правок, ни переключений канала.
//
// node node/youtube-session.mjs < {"cookie","proxyUrl","channel","listChannels"}
// Ответ — JSON в stdout: {"ok":true,"loggedIn":true|false|null,"signal":"menu"|"yt_li"|"logged_in"|"",
// "menuChannel":true|false|null,"channel":{"found":bool,"label":"…"}|null,"channels":{"count":N}|null,
// "refreshedCookies":{имя: значение}};
// menuChannel — шапка меню ведёт на канал (UC…): false — вход есть, а канала у аккаунта нет (аккаунт «для
// скачивания»), null — шапки нет.
// сбой — {"ok":false,"error",…}. channels — только при listChannels (проверка после продления cookie Google).
// Свежие cookie — и при сбое: Google мог уже сменить __Secure-*PSIDTS (Python пишет их обратно).
import { realpathSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { activeChannelFromMenu, listIdentities, matchIdentity, parseChannelTarget } from './youtube-channel.mjs';
import { proxyDispatcher } from './proxy-tunnel.mjs';
import { clientFetch, errorDetail } from './youtube-upload.mjs';

async function readStdin() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  return Buffer.concat(chunks).toString('utf8');
}

/** Признаки входа из responseContext: CSI yt_li и GFEEDBACK logged_in («1» / «0»). */
export function trackingFlags(data) {
  const out = {};
  const services = data?.responseContext?.serviceTrackingParams;
  if (!Array.isArray(services)) return out;
  for (const service of services) {
    for (const param of Array.isArray(service?.params) ? service.params : []) {
      if (param && (param.key === 'yt_li' || param.key === 'logged_in') && typeof param.value === 'string') {
        out[param.key] = param.value;
      }
    }
  }
  return out;
}

/**
 * Вход по ответу меню аккаунта: шапка activeAccountHeaderRenderer есть только у вошедшего;
 * без неё — по yt_li / logged_in. Ничего из этого нет — null (не знаем; не повод писать «вылетел»).
 */
export function loginFromMenu(data) {
  const header = activeChannelFromMenu(data);
  if (header) return { loggedIn: true, signal: 'menu', menuChannel: !!header.channelId };
  const flags = trackingFlags(data);
  for (const key of ['yt_li', 'logged_in']) {
    if (flags[key] === '1') return { loggedIn: true, signal: key, menuChannel: null };
  }
  for (const key of ['yt_li', 'logged_in']) {
    if (flags[key] === '0') return { loggedIn: false, signal: key, menuChannel: null };
  }
  return { loggedIn: null, signal: '', menuChannel: null };
}

export async function check(payload, { createClient, cookieJar = new Map(), log = () => {} } = {}) {
  const refreshed = () => Object.fromEntries(cookieJar);
  try {
    const yt = await createClient(cookieJar);
    const response = await yt.actions.execute('/account/account_menu', { client: 'WEB' });
    const login = loginFromMenu(response?.data ?? response);
    let channel = null;
    let channels = null;
    const target = parseChannelTarget(payload.channel);
    if (login.loggedIn && (target || payload.listChannels)) {
      // Канал аккаунта виден у этого входа? Только список, без переключения. Не нашёлся — вход всё равно жив.
      // listChannels — весь список (сколько каналов у входа): пустой список — вход умер (12–16.11).
      try {
        // Хватает первого непустого ответа (каналы есть) или найденного канала аккаунта.
        const until = target ? (found) => !!matchIdentity(found, target) : (found) => found.length > 0;
        // Первый вход (authuser=0) не ответил — «каналов нет» не знаем, это не «вход умер».
        let firstFailed = false;
        const listLog = (line) => {
          if (String(line).startsWith('accounts_list authuser=0:')) firstFailed = true;
          log(line);
        };
        const identities = await listIdentities(yt, { log: listLog, until });
        const count = Array.isArray(identities) ? identities.length : 0;
        if (target) channel = { found: !!matchIdentity(identities, target), label: target.label };
        if (payload.listChannels && !(firstFailed && count === 0)) channels = { count };
      } catch (error) {
        log(`channel list failed: ${errorDetail(error).slice(0, 160)}`);
      }
    }
    return { ok: true, ...login, channel, channels, refreshedCookies: refreshed() };
  } catch (error) {
    return { ok: false, error: errorDetail(error), refreshedCookies: refreshed() };
  }
}

async function main(cookieJar) {
  const payload = JSON.parse(await readStdin());
  const { Innertube } = await import('youtubei.js');
  // Прокси аккаунта — свой туннель (node/proxy-tunnel.mjs): ProxyAgent режет DPI на www.youtube.com.
  const agent = await proxyDispatcher(payload.proxyUrl);
  const result = await check(payload, {
    cookieJar,
    createClient: (jar) => Innertube.create({ cookie: payload.cookie, fetch: clientFetch({ cookieJar: jar, agent }) }),
    log: (line) => process.stderr.write(`${line}\n`)
  });
  process.stdout.write(JSON.stringify(result));
}

function isMain() {
  if (!process.argv[1]) return false;
  try {
    return realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url));
  } catch {
    return false;
  }
}

if (isMain()) {
  const cookieJar = new Map();
  main(cookieJar).catch((error) => {
    process.stdout.write(JSON.stringify({
      ok: false, error: String(error && error.message ? error.message : error).slice(0, 300),
      refreshedCookies: Object.fromEntries(cookieJar)
    }));
    process.exitCode = 1;
  });
}
