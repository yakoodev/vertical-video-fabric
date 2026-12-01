// Проверка входа YouTube без сети: клиент youtubei.js подменён (node --test node/youtube-session.test.mjs).
import assert from 'node:assert/strict';
import test from 'node:test';

import { check, loginFromMenu, trackingFlags } from './youtube-session.mjs';

const CHANNEL_A = 'UCaaaaaaaaaaaaaaaaaaaaaa';
const CHANNEL_B = 'UCbbbbbbbbbbbbbbbbbbbbbb';

const menu = (name, handle, channelId) => ({
  actions: [{ openPopupAction: { popup: { multiPageMenuRenderer: { header: { activeAccountHeaderRenderer: {
    accountName: { simpleText: name }, channelHandle: { simpleText: handle },
    manageAccountTitle: {
      runs: [{ text: 'View your channel', navigationEndpoint: { browseEndpoint: { browseId: channelId } } }]
    }
  } } } } } }]
});
const tracking = (key, value) => ({
  responseContext: { serviceTrackingParams: [{ service: 'CSI', params: [{ key: 'c', value: 'WEB' }, { key, value }] }] }
});
const switcher = (items) => ({
  actions: [{ updateChannelSwitcherPageAction: { page: { channelSwitcherPageRenderer: { contents: items.map((it) => ({
    accountItem: {
      accountName: { simpleText: it.name }, channelHandle: { simpleText: it.handle }, hasChannel: true,
      serviceEndpoint: { selectActiveIdentityEndpoint: { supportedTokens: [
        { offlineCacheKeyToken: { clientCacheKey: it.channelId.slice(2) } }
      ] } }
    }
  })) } } } }]
});

// Клиент понарошку: пишет все вызовы; что-то кроме чтения меню и списка каналов — нарушение.
function fakeClient({ menuData, menuError, rotate = {} } = {}) {
  const calls = [];
  const factory = async (jar) => {
    for (const [name, value] of Object.entries(rotate)) jar.set(name, value);
    const session = { account_index: 0 };
    const forbidden = (name) => async () => { calls.push(`FORBIDDEN ${name}`); };
    return {
      session,
      studio: { upload: forbidden('upload'), updateVideoMetadata: forbidden('updateVideoMetadata') },
      actions: {
        async execute(path) {
          calls.push(path);
          if (path === '/account/account_menu') {
            if (menuError) throw menuError;
            return { data: menuData };
          }
          if (path === '/account/accounts_list') {
            if (session.account_index > 0) throw new Error('Request failed with status code 403');
            return { data: switcher([{ name: 'Test Channel A', handle: '@test_channel_a', channelId: CHANNEL_A }]) };
          }
          calls.push(`FORBIDDEN ${path}`);
          return {};
        }
      }
    };
  };
  return { factory, calls };
}

test('logged in: the account menu header, rotated cookies come back, nothing but reads', async () => {
  const { factory, calls } = fakeClient({
    menuData: menu('Test Channel A', '@test_channel_a', CHANNEL_A), rotate: { '__Secure-1PSIDTS': 'new' }
  });
  const result = await check({ cookie: 'SID=1' }, { createClient: factory });
  assert.equal(result.ok, true);
  assert.equal(result.loggedIn, true);
  assert.equal(result.signal, 'menu');
  assert.equal(result.menuChannel, true);
  assert.equal(result.channel, null);
  assert.deepEqual(result.refreshedCookies, { '__Secure-1PSIDTS': 'new' });
  assert.deepEqual(calls, ['/account/account_menu']);
});

test('logged out: no header and yt_li=0', async () => {
  const { factory } = fakeClient({ menuData: tracking('yt_li', '0') });
  const result = await check({ cookie: 'SID=1' }, { createClient: factory });
  assert.equal(result.ok, true);
  assert.equal(result.loggedIn, false);
  assert.equal(result.signal, 'yt_li');
});

test('no signals at all — unknown, not «logged out»', () => {
  assert.deepEqual(loginFromMenu({}), { loggedIn: null, signal: '', menuChannel: null });
  assert.deepEqual(loginFromMenu(tracking('logged_in', '1')), { loggedIn: true, signal: 'logged_in', menuChannel: null });
  assert.deepEqual(trackingFlags(tracking('yt_li', '1')), { yt_li: '1' });
});

test('channel: only listed (no switching), missing channel does not make the login dead', async () => {
  const found = fakeClient({ menuData: menu('Test Channel A', '@test_channel_a', CHANNEL_A) });
  const ok = await check({ cookie: 'SID=1', channel: '@test_channel_a' }, { createClient: found.factory });
  assert.deepEqual(ok.channel, { found: true, label: '@test_channel_a' });
  assert.deepEqual(found.calls, ['/account/account_menu', '/account/accounts_list']);
  const missing = fakeClient({ menuData: menu('Test Channel A', '@test_channel_a', CHANNEL_A) });
  const other = await check({ cookie: 'SID=1', channel: CHANNEL_B }, { createClient: missing.factory });
  assert.equal(other.loggedIn, true);
  assert.deepEqual(other.channel, { found: false, label: CHANNEL_B });
  assert.ok(missing.calls.every((path) => !path.startsWith('FORBIDDEN')));
});

test('request failure: error text and the cookies Google already rotated', async () => {
  const { factory } = fakeClient({
    menuError: new Error('Request to /account/account_menu failed with status code 401'), rotate: { SIDCC: 'x' }
  });
  const result = await check({ cookie: 'SID=1' }, { createClient: factory });
  assert.equal(result.ok, false);
  assert.match(result.error, /401/);
  assert.deepEqual(result.refreshedCookies, { SIDCC: 'x' });
});

// Клиент понарошку с другим ответом списка каналов (остальное — как у fakeClient).
function withAccountsList(answer) {
  const base = fakeClient({ menuData: menu('Test Channel A', '@test_channel_a', CHANNEL_A) });
  const factory = async (jar) => {
    const yt = await base.factory(jar);
    const execute = yt.actions.execute;
    yt.actions.execute = async (path, args) => (path === '/account/accounts_list' ? answer() : execute(path, args));
    return yt;
  };
  return { factory, calls: base.calls };
}

test('listChannels: count of channels for the login (empty list = dead login), only reads', async () => {
  const live = fakeClient({ menuData: menu('Test Channel A', '@test_channel_a', CHANNEL_A) });
  const ok = await check({ cookie: 'SID=1', listChannels: true }, { createClient: live.factory });
  assert.deepEqual(ok.channels, { count: 1 });
  assert.equal(ok.channel, null);
  assert.deepEqual(live.calls, ['/account/account_menu', '/account/accounts_list']);
  // Меню отвечает, а каналов у входа ни одного (12–16.11).
  const empty = withAccountsList(async () => ({ data: switcher([]) }));
  const none = await check({ cookie: 'SID=1', listChannels: true }, { createClient: empty.factory });
  assert.deepEqual(none.channels, { count: 0 });
});

test('listChannels: the first login did not answer — unknown, not «no channels»', async () => {
  const broken = withAccountsList(async () => { throw new Error('Request failed with status code 500'); });
  const result = await check({ cookie: 'SID=1', listChannels: true }, { createClient: broken.factory });
  assert.equal(result.loggedIn, true);
  assert.equal(result.channels, null);
});

test('login without a YouTube channel (download account): header without UC…, menuChannel=false', async () => {
  // 30.11, «для скачивания»: у аккаунта Google нет канала — шапка меню есть, ссылки на канал нет.
  const { factory } = fakeClient({ menuData: menu('Test User', '', '') });
  const result = await check({ cookie: 'SID=1', listChannels: true }, { createClient: factory });
  assert.equal(result.loggedIn, true);
  assert.equal(result.signal, 'menu');
  assert.equal(result.menuChannel, false);
});
