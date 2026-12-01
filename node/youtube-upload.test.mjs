// Помощник загрузки YouTube без сети: клиент youtubei.js подменён (node --test node/youtube-upload.test.mjs).
import assert from 'node:assert/strict';
import test from 'node:test';

import {
  activeChannelFromMenu, brandUploadRequest, identitiesFromAccountsList, matchIdentity, parseChannelTarget
} from './youtube-channel.mjs';
import {
  clientFetch, errorDetail, isRetryableUploadError, metadataUpdate, metadataUpdateRequest, run, withRetry
} from './youtube-upload.mjs';

function fakeClient({ uploadErrors = [], metadataError = null, readError = null, audience = 'VIDEO_TARGETED_AUDIENCE_ALL' } = {}) {
  const calls = { upload: 0, metadata: [], thumbnails: [], reads: [] };
  const client = {
    studio: {
      async upload(file, metadata) {
        calls.upload += 1;
        calls.lastUpload = metadata;
        const error = uploadErrors.shift();
        if (error) throw error;
        return { data: { videoId: 'abc123XYZ' } };
      },
      // Миниатюра (16:9) — по-прежнему через studio.updateVideoMetadata.
      async updateVideoMetadata(videoId, update) {
        calls.thumbnails.push({ videoId, update });
        return {};
      }
    },
    actions: {
      async execute(path, body) {
        if (path === '/video_manager/metadata_update') {
          calls.metadata.push(body);
          if (metadataError) throw metadataError;
          return { success: true, status_code: 200, data: { responseContext: {} } };
        }
        if (path === '/creator/get_creator_videos') {
          calls.reads.push(body);
          if (readError) throw readError;
          return { data: { videos: [{ videoId: body.videoIds[0], category: 'CREATOR_VIDEO_CATEGORY_GADGETS',
            audienceRestriction: { selfRating: audience, imposer: 'VIDEO_TARGETED_AUDIENCE_IMPOSER_SELF' } }] } };
        }
        throw new Error(`unexpected ${path}`);
      }
    }
  };
  return { client, calls };
}

const base = { filePath: 'clip.mp4', title: 'T', description: 'D', privacy: 'PUBLIC', retries: 2, retrySeconds: 0 };
const readFile = async () => Buffer.from('video');
const sleep = async () => {};

test('upload sets audience and category after the video exists — Studio JSON, then reads it back', async () => {
  const { client, calls } = fakeClient();
  const result = await run({ ...base, madeForKids: false, categoryId: 20 }, { createClient: () => client, readFile, sleep });
  assert.equal(result.ok, true);
  assert.equal(result.videoId, 'abc123XYZ');
  assert.equal(result.uploadAttempts, 1);
  assert.deepEqual(calls.metadata, [{
    client: 'WEB_CREATOR',
    encryptedVideoId: 'abc123XYZ',
    madeForKids: { operation: 'MDE_MADE_FOR_KIDS_UPDATE_OPERATION_SET', newMfk: 'MDE_MADE_FOR_KIDS_TYPE_NOT_MFK' },
    category: { newCategoryId: 20 }
  }]);
  assert.deepEqual(result.metadataSet, { made_for_kids: false, category: 20 });
  assert.deepEqual(result.metadataCheck, {
    category: 'CREATOR_VIDEO_CATEGORY_GADGETS', audience: 'VIDEO_TARGETED_AUDIENCE_ALL', audienceBy: 'VIDEO_TARGETED_AUDIENCE_IMPOSER_SELF'
  });
  assert.deepEqual(calls.reads[0].videoIds, ['abc123XYZ']);
  assert.equal(calls.thumbnails.length, 0);
  assert.deepEqual(calls.lastUpload, { title: 'T', description: 'D', privacy: 'PUBLIC', is_draft: false });
});

test('no audience/category settings — no extra metadata call (old behaviour)', async () => {
  const { client, calls } = fakeClient();
  const result = await run(base, { createClient: () => client, readFile, sleep });
  assert.equal(calls.metadata.length, 0);
  assert.equal(calls.reads.length, 0);
  assert.equal(result.metadataSet, undefined);
});

test('metadata failure does not fail the upload, and nothing is read back', async () => {
  const { client, calls } = fakeClient({ metadataError: new Error('metadata_update 400') });
  const result = await run({ ...base, madeForKids: false }, { createClient: () => client, readFile, sleep });
  assert.equal(result.ok, true);
  assert.match(result.metadataError, /metadata_update 400/);
  assert.equal(result.metadataSet, undefined);
  assert.equal(calls.reads.length, 0);
});

test('read-back failure is reported but the update still counts', async () => {
  const { client } = fakeClient({ readError: new Error('get_creator_videos 500') });
  const result = await run({ ...base, categoryId: 24 }, { createClient: () => client, readFile, sleep });
  assert.deepEqual(result.metadataSet, { category: 24 });
  assert.match(result.metadataCheckError, /get_creator_videos 500/);
});

test('metadata update request builder', () => {
  assert.deepEqual(metadataUpdateRequest('v1', { made_for_kids: false }), {
    client: 'WEB_CREATOR', encryptedVideoId: 'v1',
    madeForKids: { operation: 'MDE_MADE_FOR_KIDS_UPDATE_OPERATION_SET', newMfk: 'MDE_MADE_FOR_KIDS_TYPE_NOT_MFK' }
  });
  assert.equal(metadataUpdateRequest('v1', { made_for_kids: true }).madeForKids.newMfk, 'MDE_MADE_FOR_KIDS_TYPE_MFK');
  assert.deepEqual(metadataUpdateRequest('v1', { category: 20 }), {
    client: 'WEB_CREATOR', encryptedVideoId: 'v1', category: { newCategoryId: 20 }
  });
  assert.equal(metadataUpdateRequest('v1', {}), null);
  assert.equal(metadataUpdateRequest('v1', { category: 0 }), null);
  // Связка с настройками: payload → metadataUpdate → тело запроса.
  assert.deepEqual(metadataUpdateRequest('v1', metadataUpdate({ madeForKids: false, categoryId: 20 })).category, { newCategoryId: 20 });
});

test('metadata error carries the server response body (InnertubeError.info)', async () => {
  const error = Object.assign(new Error('Request to https://www.youtube.com/youtubei/v1/video_manager/metadata_update failed with status code 400'), {
    info: '{"error":{"code":400, "message":"Request contains an invalid argument.","status":"INVALID_ARGUMENT"}}'
  });
  const { client } = fakeClient({ metadataError: error });
  const result = await run({ ...base, madeForKids: false }, { createClient: () => client, readFile, sleep });
  assert.equal(result.ok, true);
  assert.match(result.metadataError, /status code 400 \| .*INVALID_ARGUMENT/);
  assert.equal(errorDetail(new Error('plain')), 'plain');
  assert.match(errorDetail({ message: 'm', info: { a: 1 } }), /m \| \{"a":1\}/);
  assert.ok(errorDetail({ message: 'm', info: 'x'.repeat(5000) }).length < 1100);
});

test('pre-createvideo failures are retried, others are not', async () => {
  const flaky = fakeClient({ uploadErrors: [new Error('Could not upload video'), new Error('Could not get initial upload data')] });
  const ok = await run(base, { createClient: () => flaky.client, readFile, sleep });
  assert.equal(ok.uploadAttempts, 3);
  assert.equal(flaky.calls.upload, 3);

  const ambiguous = fakeClient({ uploadErrors: [new TypeError('fetch failed')] });
  await assert.rejects(run(base, { createClient: () => ambiguous.client, readFile, sleep }), /fetch failed/);
  assert.equal(ambiguous.calls.upload, 1);
});

test('retries stop at the limit', async () => {
  const broken = fakeClient({ uploadErrors: Array.from({ length: 5 }, () => new Error('Could not process video.')) });
  await assert.rejects(run(base, { createClient: () => broken.client, readFile, sleep }), /Could not process video/);
  assert.equal(broken.calls.upload, 3);
});

test('helpers', async () => {
  assert.equal(isRetryableUploadError(new Error('Could not upload video')), true);
  assert.equal(isRetryableUploadError(new Error('You must be signed in')), false);
  assert.deepEqual(metadataUpdate({ madeForKids: true, categoryId: 0 }), { made_for_kids: true });
  assert.deepEqual(metadataUpdate({}), {});
  let n = 0;
  assert.equal(await withRetry(async () => { n += 1; if (n < 2) throw new Error('x'); return 'ok'; }, { retries: 1, sleep }), 'ok');
});

// --- Канал: у одного входа Google несколько каналов (10.11 ролик ушёл не на тот) ---------------------- //

const CHANNEL_A = 'UCaaaaaaaaaaaaaaaaaaaaaa';
const CHANNEL_B = 'UCbbbbbbbbbbbbbbbbbbbbbb';
const PERSONAL = 'UCcccccccccccccccccccccc';

function accountItem({ name, handle, channelId, pageId, authUser, selected = false }) {
  const tokens = [];
  if (pageId) tokens.push({ pageIdToken: { pageId } });
  tokens.push({ accountStateToken: { hasChannel: true, isMerged: true, obfuscatedGaiaId: '1' } });
  tokens.push({ offlineCacheKeyToken: { clientCacheKey: channelId.slice(2) } });
  const signinUrl = `/signin?action_handle_signin=true&authuser=${authUser}${pageId ? `&pageid=${pageId}` : ''}&next=%2F`;
  tokens.push({ accountSigninToken: { signinUrl } });
  return {
    accountItemRenderer: {
      accountName: { simpleText: name }, isSelected: selected, hasChannel: true,
      channelHandle: { simpleText: handle },
      serviceEndpoint: { selectActiveIdentityEndpoint: { supportedTokens: tokens } }
    }
  };
}

// Ответ переключателя каналов, как пришёл 10.11 (только нужные поля): authuser=1 — 403.
const LOGINS = {
  0: [accountItem({ name: 'Test Channel A', handle: '@test_channel_a', channelId: CHANNEL_A, authUser: 0, selected: true })],
  2: [
    accountItem({ name: 'Тест Канал', handle: '@ТестКанал-о2ь', channelId: PERSONAL, authUser: 2, selected: true }),
    accountItem({ name: 'Test Channel B', handle: '@test_channel_b', channelId: CHANNEL_B, pageId: '113000', authUser: 2 })
  ]
};
const switcher = (items) => ({
  actions: [{ updateChannelSwitcherPageAction: { page: { channelSwitcherPageRenderer: { contents: items } } } }]
});
const menu = (name, handle, channelId) => ({
  actions: [{ openPopupAction: { popup: { multiPageMenuRenderer: { header: { activeAccountHeaderRenderer: {
    accountName: { simpleText: name }, channelHandle: { simpleText: handle },
    manageAccountTitle: { runs: [{ text: 'View your channel', navigationEndpoint: { browseEndpoint: { browseId: channelId } } }] }
  } } } } } }]
});
const CHANNELS = {
  [CHANNEL_A]: ['Test Channel A', '@test_channel_a'], [CHANNEL_B]: ['Test Channel B', '@test_channel_b'], [PERSONAL]: ['Тест Канал', '@ТестКанал-о2ь']
};

// Клиент youtubei.js понарошку: какой канал активен — по authuser + pageId, как у YouTube.
function channelClient({ accountIndex = 0, onBehalfOfUser, activeOverride } = {}, calls) {
  const session = { account_index: accountIndex };
  return {
    session,
    studio: {
      async upload() { calls.upload += 1; return { data: { videoId: 'abc123XYZ' } }; },
      async updateVideoMetadata() { return {}; }
    },
    actions: {
      async execute(path) {
        if (path === '/account/accounts_list') {
          const items = LOGINS[session.account_index];
          if (!items) throw new Error('Request failed with status code 403');
          return { data: switcher(items) };
        }
        if (path === '/account/account_menu') {
          let id = session.account_index === 2 ? PERSONAL : CHANNEL_A;
          if (onBehalfOfUser === '113000') id = CHANNEL_B;
          if (activeOverride) id = activeOverride;
          return { data: menu(...CHANNELS[id], id) };
        }
        throw new Error(`unexpected ${path}`);
      }
    }
  };
}

async function channelRun(payload, { activeOverride } = {}) {
  const calls = { upload: 0, created: [], read: 0 };
  const createClient = (_jar, options = {}) => {
    calls.created.push(options);
    return channelClient({ ...options, activeOverride: calls.created.length > 1 ? activeOverride : undefined }, calls);
  };
  const reader = async () => { calls.read += 1; return Buffer.from('video'); };
  const result = await run({ ...base, ...payload }, { createClient, readFile: reader, sleep });
  return { result, calls };
}

test('channel id: switches to the brand channel of the other login and uploads there', async () => {
  const { result, calls } = await channelRun({ channel: CHANNEL_B });
  assert.equal(result.ok, true);
  assert.equal(calls.upload, 1);
  assert.deepEqual(calls.created.at(-1), { accountIndex: 2, onBehalfOfUser: '113000', channelId: CHANNEL_B });
  assert.deepEqual(result.channel, { id: CHANNEL_B, name: 'Test Channel B', handle: '@test_channel_b' });
});

test('handle and exact name match too; the default channel needs no new client', async () => {
  const byHandle = await channelRun({ channel: '@Test_Channel_B' });
  assert.equal(byHandle.result.channel.id, CHANNEL_B);
  const byName = await channelRun({ channel: 'test channel b' });
  assert.equal(byName.result.channel.id, CHANNEL_B);
  const own = await channelRun({ channel: CHANNEL_A });
  assert.equal(own.calls.created.length, 1);
  assert.equal(own.result.channel.id, CHANNEL_A);
});

test('unknown channel: no upload, clear error with what the login has', async () => {
  const { result, calls } = await channelRun({ channel: 'UCxxxxxxxxxxxxxxxxxxxxxx' });
  assert.equal(result.ok, false);
  assert.equal(result.channelError, true);
  assert.match(result.error, /канал UCxxxxxxxxxxxxxxxxxxxxxx не найден у этого входа/);
  assert.match(result.error, /Test Channel A/);
  assert.equal(calls.upload, 0);
  assert.equal(calls.read, 0);
  assert.ok(result.identities.length === 3 && result.identities.every((it) => !('pageId' in it)));
});

test('switch did not take: verification fails, nothing is uploaded', async () => {
  const { result, calls } = await channelRun({ channel: CHANNEL_B }, { activeOverride: CHANNEL_A });
  assert.equal(result.ok, false);
  assert.match(result.error, /активен другой канал: «Test Channel A» \(UCaaaaaaaaaaaaaaaaaaaaaa\), а нужен «Test Channel B»/);
  assert.equal(calls.upload, 0);
});

test('no channel set: old behaviour, the result tells where the video went', async () => {
  const { result, calls } = await channelRun({});
  assert.equal(result.ok, true);
  assert.equal(calls.created.length, 1);
  assert.equal(result.channel.id, CHANNEL_A);
});

test('dry run stops before reading or uploading the file', async () => {
  const { result, calls } = await channelRun({ channel: CHANNEL_B, dryRun: true, filePath: '/no/such/file' });
  assert.equal(result.ok, true);
  assert.equal(result.dryRun, true);
  assert.equal(result.channel.id, CHANNEL_B);
  assert.equal(calls.read, 0);
  assert.equal(calls.upload, 0);
  assert.deepEqual(result.identities.map((it) => it.channelId), [CHANNEL_A, PERSONAL, CHANNEL_B]);
  assert.deepEqual(result.refreshedCookies, {});
});

test('channel parsing helpers', () => {
  assert.deepEqual(parseChannelTarget(CHANNEL_B), { id: CHANNEL_B, label: CHANNEL_B });
  assert.equal(parseChannelTarget('@ТестКанал-о2ь').handle, 'тестканал-о2ь');
  assert.equal(parseChannelTarget('  '), null);
  const ids = identitiesFromAccountsList(switcher(LOGINS[2]), 5);
  assert.deepEqual(ids.map((it) => [it.channelId, it.authUser, it.pageId]), [[PERSONAL, 2, ''], [CHANNEL_B, 2, '113000']]);
  assert.equal(matchIdentity(ids, parseChannelTarget('@test_channel_b')).channelId, CHANNEL_B);
  assert.equal(matchIdentity(ids, parseChannelTarget('@nobody')), null);
  assert.deepEqual(activeChannelFromMenu(menu('Test Channel B', '@test_channel_b', CHANNEL_B)), { channelId: CHANNEL_B, name: 'Test Channel B', handle: '@test_channel_b' });
  assert.equal(activeChannelFromMenu({}), null);
});

// --- Загрузка на канал-бренд: 10.11 задание 117 — 401 у upload.youtube.com из-за X-Goog-PageId -------- //

const BRAND = { authUser: 2, pageId: '113000', channelId: CHANNEL_B };

// Запрос, как его отдаёт в fetch HTTPClient youtubei.js: Request + init с Headers и телом.
function libRequest(url, headers, body) {
  return [new Request(url, { method: 'POST', body }), { body, headers: new Headers(headers), redirect: 'follow' }];
}
const AUTH = { Authorization: 'SAPISIDHASH 1_x', Cookie: 'SAPISID=s', 'X-Goog-Authuser': '2', 'X-Goog-PageId': '113000' };

test('brand upload: start goes as the Google login — no PageId, authuser in header and query', () => {
  const body = JSON.stringify({ frontendUploadId: 'innertube_android:x' });
  const [input, init] = libRequest('https://upload.youtube.com//upload/youtubei?prettyPrint=false&alt=json', {
    ...AUTH, 'Content-Type': 'application/x-www-form-urlencoded', 'x-goog-upload-command': 'start', 'x-goog-upload-protocol': 'resumable'
  }, body);
  const patched = brandUploadRequest(input, init, BRAND);
  const url = new URL(patched.url);
  assert.equal(url.hostname, 'upload.youtube.com');
  assert.equal(url.searchParams.get('authuser'), '2');
  assert.equal(url.searchParams.get('alt'), 'json');
  assert.equal(patched.init.method, 'POST');
  assert.equal(patched.init.body, body);
  const h = patched.init.headers;
  assert.equal(h.get('x-goog-pageid'), null);
  assert.equal(h.get('x-goog-authuser'), '2');
  assert.equal(h.get('authorization'), 'SAPISIDHASH 1_x');
  assert.equal(h.get('cookie'), 'SAPISID=s');
  assert.equal(h.get('x-goog-upload-command'), 'start');
  // Исходные заголовки клиента не испорчены (копия).
  assert.equal(init.headers.get('x-goog-pageid'), '113000');
});

test('brand upload: createvideo keeps PageId and names the channel', () => {
  const body = JSON.stringify({ context: { user: { onBehalfOfUser: '113000' } }, frontendUploadId: 'f', resourceId: { scottyResourceId: { id: 'r' } } });
  const [input, init] = libRequest('https://www.youtube.com/youtubei/v1/upload/createvideo?prettyPrint=false&alt=json', {
    ...AUTH, 'Content-Type': 'application/json'
  }, body);
  const patched = brandUploadRequest(input, init, BRAND);
  const sent = JSON.parse(patched.init.body);
  assert.equal(sent.channelId, CHANNEL_B);
  assert.equal(sent.context.user.onBehalfOfUser, '113000');
  assert.deepEqual(sent.resourceId, { scottyResourceId: { id: 'r' } });
  assert.equal(patched.init.headers.get('x-goog-pageid'), '113000');
  assert.equal(patched.init.method, 'POST');
});

test('brand upload: other requests and the default login go untouched', () => {
  const start = libRequest('https://upload.youtube.com//upload/youtubei', { ...AUTH, 'x-goog-upload-command': 'start' }, '{}');
  // Вход по умолчанию без бренда — путь, что работает: как есть.
  assert.equal(brandUploadRequest(...start, { authUser: 0 }), null);
  assert.equal(brandUploadRequest(...start, {}), null);
  // Передача файла: адрес с upload_id от start, свои заголовки — не трогаем.
  const chunk = ['https://upload.youtube.com/?upload_id=abc', {
    method: 'POST', headers: { 'x-goog-upload-command': 'upload, finalize' }, body: Buffer.from('v')
  }];
  assert.equal(brandUploadRequest(...chunk, BRAND), null);
  const menuReq = libRequest('https://www.youtube.com/youtubei/v1/account/account_menu', AUTH, '{}');
  assert.equal(brandUploadRequest(...menuReq, BRAND), null);
  // Без id канала тело createvideo не трогаем.
  const create = libRequest('https://www.youtube.com/youtubei/v1/upload/createvideo', AUTH, '{"a":1}');
  assert.equal(brandUploadRequest(...create, { authUser: 2, pageId: '113000' }), null);
  // Личный канал второго входа (без бренда): start всё равно с ?authuser.
  const own = brandUploadRequest(...start, { authUser: 2 });
  assert.equal(new URL(own.url).searchParams.get('authuser'), '2');
});

test('client fetch: patched request, proxy dispatcher and rotated cookies', async () => {
  const sent = [];
  const fetchImpl = async (url, options) => {
    sent.push({ input: url, url: typeof url === 'string' ? url : url.url, options });
    const headers = new Headers();
    headers.append('Set-Cookie', '__Secure-1PSIDTS=fresh; Path=/; Secure');
    headers.append('Set-Cookie', 'SIDCC=; Path=/');
    return new Response('{}', { status: 200, headers });
  };
  const jar = new Map();
  const agent = { proxy: true };
  const f = clientFetch({ cookieJar: jar, agent, target: BRAND, fetchImpl });
  await f(...libRequest('https://upload.youtube.com//upload/youtubei', { ...AUTH, 'x-goog-upload-command': 'start' }, '{}'));
  assert.match(sent[0].url, /authuser=2/);
  assert.equal(sent[0].options.headers.get('x-goog-pageid'), null);
  assert.equal(sent[0].options.dispatcher, agent);
  assert.deepEqual(Object.fromEntries(jar), { '__Secure-1PSIDTS': 'fresh' });
  // Обычный запрос уходит без изменений, тем же объектом.
  const plain = libRequest('https://www.youtube.com/youtubei/v1/account/account_menu', AUTH, '{}');
  await clientFetch({ cookieJar: jar, fetchImpl })(...plain);
  assert.equal(sent[1].input, plain[0]);
  assert.equal(sent[1].options, plain[1]);
});

// Настоящий youtubei.js без сети: сессия локально, fetch понарошку — что уходит на деле.
test('real youtubei.js studio.upload for the brand: start without PageId, createvideo names the channel', async () => {
  const { Innertube } = await import('youtubei.js');
  const sent = [];
  const fetchImpl = async (input, options = {}) => {
    const url = typeof input === 'string' ? input : input.url;
    const headers = new Headers(options.headers ?? (typeof input === 'string' ? {} : input.headers));
    sent.push({ url, headers, body: options.body });
    if (headers.get('x-goog-upload-command') === 'start') {
      return new Response('', { status: 200, headers: { 'x-goog-upload-url': 'https://upload.youtube.com/?upload_id=u1' } });
    }
    if (url.startsWith('https://upload.youtube.com/?upload_id=')) {
      return Response.json({ status: 'STATUS_SUCCESS', scottyResourceId: 'res1' });
    }
    return Response.json({ videoId: 'vid12345678' });
  };
  const client = (target) => Innertube.create({
    cookie: 'SAPISID=sap; SID=sid', account_index: 2, on_behalf_of_user: '113000',
    generate_session_locally: true, retrieve_player: false, retrieve_innertube_config: false, enable_session_cache: false,
    fetch: clientFetch({ cookieJar: new Map(), target, fetchImpl })
  });
  // Без поправки библиотека шлёт PageId и на сервер загрузки — отсюда 401 задания 117.
  await (await client({})).studio.upload(new Uint8Array([1]), { title: 'T' });
  assert.equal(sent[0].headers.get('x-goog-pageid'), '113000');
  assert.equal(JSON.parse(sent[2].body).channelId, undefined);
  sent.length = 0;

  await (await client(BRAND)).studio.upload(new Uint8Array([1, 2, 3]), { title: 'T', privacy: 'UNLISTED' });
  const [start, chunk, create] = sent;
  assert.equal(new URL(start.url).hostname, 'upload.youtube.com');
  assert.equal(new URL(start.url).searchParams.get('authuser'), '2');
  assert.equal(start.headers.get('x-goog-pageid'), null);
  assert.equal(start.headers.get('x-goog-authuser'), '2');
  assert.match(start.headers.get('authorization') || '', /^SAPISIDHASH /);
  assert.equal(chunk.url, 'https://upload.youtube.com/?upload_id=u1');
  assert.match(create.url, /\/upload\/createvideo/);
  assert.equal(create.headers.get('x-goog-pageid'), '113000');
  assert.equal(create.headers.get('x-goog-authuser'), '2');
  const body = JSON.parse(create.body);
  assert.equal(body.channelId, CHANNEL_B);
  assert.equal(body.context.user.onBehalfOfUser, '113000');
  assert.equal(body.resourceId.scottyResourceId.id, 'res1');
  assert.equal(body.initialMetadata.privacy.newPrivacy, 'UNLISTED');
});

// 12.11: studio.updateVideoMetadata (protobuf ANDROID) — 400 INVALID_ARGUMENT; JSON WEB_CREATOR — 200.
test('real youtubei.js: audience/category go as Studio JSON from WEB_CREATOR, on behalf of the brand', async () => {
  const { Innertube } = await import('youtubei.js');
  const sent = [];
  const fetchImpl = async (input, options = {}) => {
    const url = typeof input === 'string' ? input : input.url;
    const headers = new Headers(options.headers ?? (typeof input === 'string' ? {} : input.headers));
    sent.push({ url, headers, body: options.body });
    if (url.includes('/creator/get_creator_videos')) {
      return Response.json({ videos: [{ videoId: 'vid12345678', category: 'CREATOR_VIDEO_CATEGORY_GADGETS',
        audienceRestriction: { selfRating: 'VIDEO_TARGETED_AUDIENCE_ALL', imposer: 'VIDEO_TARGETED_AUDIENCE_IMPOSER_SELF' } }] });
    }
    if (headers.get('x-goog-upload-command') === 'start') {
      return new Response('', { status: 200, headers: { 'x-goog-upload-url': 'https://upload.youtube.com/?upload_id=u1' } });
    }
    if (url.startsWith('https://upload.youtube.com/?upload_id=')) {
      return Response.json({ status: 'STATUS_SUCCESS', scottyResourceId: 'res1' });
    }
    return Response.json({ videoId: 'vid12345678' });
  };
  const createClient = () => Innertube.create({
    cookie: 'SAPISID=sap; SID=sid', account_index: 2, on_behalf_of_user: '113000',
    generate_session_locally: true, retrieve_player: false, retrieve_innertube_config: false, enable_session_cache: false,
    fetch: clientFetch({ cookieJar: new Map(), target: BRAND, fetchImpl })
  });
  const result = await run({ ...base, madeForKids: false, categoryId: 20 }, { createClient, readFile, sleep });
  assert.equal(result.videoId, 'vid12345678');
  assert.equal(result.metadataError, undefined);
  assert.equal(result.metadataCheck.audience, 'VIDEO_TARGETED_AUDIENCE_ALL');
  const update = sent.find((it) => it.url.includes('/video_manager/metadata_update'));
  assert.equal(new URL(update.url).hostname, 'www.youtube.com');
  assert.equal(update.headers.get('content-type'), 'application/json');
  assert.equal(update.headers.get('x-goog-pageid'), '113000');
  assert.equal(update.headers.get('x-goog-authuser'), '2');
  assert.match(update.headers.get('authorization') || '', /^SAPISIDHASH /);
  const body = JSON.parse(update.body);
  assert.equal(body.context.client.clientName, 'WEB_CREATOR');
  assert.equal(body.context.user.onBehalfOfUser, '113000');
  assert.equal(body.client, undefined);
  assert.equal(body.encryptedVideoId, 'vid12345678');
  assert.deepEqual(body.madeForKids, { operation: 'MDE_MADE_FOR_KIDS_UPDATE_OPERATION_SET', newMfk: 'MDE_MADE_FOR_KIDS_TYPE_NOT_MFK' });
  assert.deepEqual(body.category, { newCategoryId: 20 });
  const read = JSON.parse(sent.find((it) => it.url.includes('/creator/get_creator_videos')).body);
  assert.deepEqual(read.videoIds, ['vid12345678']);
  assert.equal(read.context.client.clientName, 'WEB_CREATOR');
});

test('rotated cookies reach the caller even when the upload throws', async () => {
  const jar = new Map();
  const createClient = (cookieJar) => {
    cookieJar.set('__Secure-3PSIDTS', 'rotated');
    return { studio: { async upload() { throw new Error('Request to https://upload.youtube.com failed with status code 401'); } } };
  };
  await assert.rejects(run(base, { createClient, readFile, sleep, cookieJar: jar }), /401/);
  assert.deepEqual(Object.fromEntries(jar), { '__Secure-3PSIDTS': 'rotated' });
});
