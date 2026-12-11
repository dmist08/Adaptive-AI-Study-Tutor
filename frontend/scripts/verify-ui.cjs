const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const out = process.env.TUTOR_SCREEN_DIR || path.resolve(__dirname, '../../../RagLanggraph/prompts/screens');
const origin = process.env.TUTOR_UI_ORIGIN || 'http://127.0.0.1:5174';

// Start Vite, then run npm run verify:ui. Set TUTOR_UI_ORIGIN for another port and TUTOR_BROWSER_BINARY for an existing Chromium binary.
const user = { id: 'fixture-student', name: 'Mira Patel', username: 'mira', email: 'mira@example.test', standard: 'Std 10', school: 'Gujarat Secondary School', role: 'customer' };
const id = sign => '00000000-0000-4000-8000-0000000000' + sign;
const now = new Date();
const daysAgo = days => new Date(now.getTime() - days * 86400000).toISOString();
const sessions = [
  { id: id('01'), title: 'Reflection of light', updated_at: daysAgo(0) },
  { id: id('02'), title: 'Linear equations', updated_at: daysAgo(1) },
  { id: id('03'), title: 'Chemical reactions', updated_at: daysAgo(3) },
  { id: id('04'), title: 'Electric circuits', updated_at: daysAgo(11) },
];
const officialUrl = 'https://example.test/science.pdf';
const citation = { n: 1, document_id: 'std10-en-science', textbook_name: 'Science', standard: 10, subject: 'science', medium: 'en', page_number: 112,
  snippet: 'The angles of incidence and reflection are measured from the normal.', official_url: null };
const quiz = { topic: 'Reflection of light', standard: 10, subject: 'science', questions: [
  { id: 'q1', type: 'mcq', question: 'What are both angles measured from?', options: ['The mirror surface', 'The normal', 'The reflected ray'], answer: 'B', explanation: 'The normal is perpendicular to the mirror surface.', citation_n: 1 },
  { id: 'q2', type: 'short', question: 'What is the angle of reflection if the angle of incidence is 30°?', answer: '30°', explanation: 'The two angles are equal.', citation_n: 1 },
] };
const exampleAnswer = 'A light ray bounces back when it strikes a mirror. The **angle of incidence equals the angle of reflection**[1]. Both angles are measured from the normal, a line at right angles to the mirror. [1]\n\nFor example, an angle of incidence of $35^\\circ$ gives an angle of reflection of $35^\\circ$. [1]';
const documents = [
  { id: 'std10-en-science', textbook_name: 'Science', subject: 'science', standard: 10, medium: 'en', page_count: 251, official_url: officialUrl },
  { id: 'std10-gu-science', textbook_name: 'વિજ્ઞાન', subject: 'science', standard: 10, medium: 'gu', page_count: 249 },
  { id: 'std11-en-physics-p1', textbook_name: 'Physics, Part 1', subject: 'physics', standard: 11, medium: 'en', page_count: 190 },
  { id: 'std9-en-maths', textbook_name: 'Mathematics', subject: 'maths', standard: 9, medium: 'en', page_count: 225 },
];
const encode = (data) => Buffer.from(JSON.stringify(data)).toString('base64url');
const time = Math.floor(Date.now() / 1000);
const token = encode({ alg: 'none', typ: 'JWT' }) + '.' + encode({ sub: user.id, exp: time + 86400, iat: time, auth_time: time, email: user.email, firebase: { sign_in_provider: 'password' } }) + '.fixture';

async function fixtures(context, sourceUrl = null) {
  const requests = [];
  let attempts = 2;
  let created = 0;
  let activeProfile = { ...user };
  await context.route('https://identitytoolkit.googleapis.com/**', async route => {
    const pathname = new URL(route.request().url()).pathname;
    if (pathname.includes(':lookup')) return route.fulfill({ json: { users: [{ localId: user.id, email: user.email, emailVerified: true, displayName: user.name, providerUserInfo: [{ providerId: 'password', rawId: user.email, email: user.email }] }] } });
    if (pathname.includes(':signInWithPassword')) return route.fulfill({ json: { localId: user.id, email: user.email, displayName: user.name, idToken: token, refreshToken: 'fixture', expiresIn: '86400', registered: true } });
    return route.fulfill({ json: {} });
  });
  await context.route(origin + '/api/**', async route => {
    const request = route.request();
    const name = new URL(request.url()).pathname;
    const body = request.postDataJSON();
    requests.push({ name, method: request.method(), body, headers: request.headers() });
    if (name === '/api/warmup') return route.fulfill({ status: 202 });
    if (name === '/api/auth/sync') return route.fulfill({ json: activeProfile });
    if (name === '/api/auth/profile') {
      activeProfile = { ...activeProfile, ...body };
      return route.fulfill({ json: activeProfile });
    }
    if (name === '/api/sessions' && request.method() === 'POST') return route.fulfill({ json: { id: id(String(++created + 4).padStart(2, '0')), title: 'New chat', updated_at: daysAgo(0) } });
    if (name === '/api/sessions') return route.fulfill({ json: sessions });
    if (name.endsWith('/history')) return route.fulfill({ json: [] });
    if (name === '/api/documents') return route.fulfill({ json: documents });
    if (name === '/api/progress/weak-topics') return route.fulfill({
      json: [{ standard: 10, subject: 'science', topic: 'Reflection of light', attempts, avg_score: attempts === 2 ? 0.4 : 0.6 },
        { standard: 10, subject: 'maths', topic: 'Linear equations', attempts: 3, avg_score: 0.63 }],
    });
    if (name === '/api/quiz/attempts') {
      attempts++;
      return route.fulfill({ status: 201, json: { id: id('99') } });
    }
    if (name === '/api/chat/stream') {
      const refusal = body.content.includes('dinosaurs');
      const citationList = body.content === 'Explain reflection again.';
      const listAnswer = '- Draw the normal.\n- [1], [3]\n- Compare the two angles.';
      const text = refusal ? 'I could not find that answer in your textbooks.' : {
        answer: citationList ? listAnswer : exampleAnswer,
        hint: 'Start by drawing a line perpendicular to the mirror. What are the two angles measured from? [1]',
        quiz: 'Try two questions about the reflection of light.',
        check_answer: 'The two angles are equal. Use the normal, which is perpendicular to the mirror, as the reference line for both angles. [1]',
      }[body.mode];
      const citations = refusal ? [] : [{ ...citation, official_url: sourceUrl }];
      if (citationList) citations.push({ ...citation, n: 3, page_number: 113 });
      const result = { citations, refused: refusal, session_title: { quiz: 'Reflection practice', check_answer: 'Checking reflection' }[body.mode] || 'Reflection of light', mode: body.mode,
        quiz: body.mode === 'quiz' ? quiz : null, verdict: body.mode === 'check_answer' ? 'partially_correct' : null };
      const events = body.mode === 'answer'
        ? ['data: ' + JSON.stringify({ event: 'token', data: { text } }), 'data: ' + JSON.stringify({ event: 'done', data: result })]
        : ['event: token\r\ndata: ' + JSON.stringify({ text }), 'event: done\r\ndata: ' + JSON.stringify(result)];
      return route.fulfill({ contentType: 'text/event-stream', body: events.join('\r\n\r\n') + '\r\n\r\n' });
    }
    return route.fulfill({ status: 404, json: { detail: 'Fixture route not found' } });
  });
  await context.route('https://example.test/**', route => route.fulfill({ body: 'Example textbook destination' }));
  await context.route(/https:\/\/.*\/__\/auth\/.*/, route => route.fulfill({ body: '' }));
  return requests;
}

async function signIn(page) {
  await page.getByLabel('Email', { exact: true }).fill(user.email);
  await page.getByLabel('Password', { exact: true }).fill('not-a-real-password');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.waitForURL('**/app/chat');
  await page.locator('.chat-page').waitFor();
}


const profiles = [
  { name: 'desktop', width: 1440, height: 1080 },
  { name: 'phone', width: 390, height: 844 },
  { name: 'tablet', width: 820, height: 1180 },
];

async function capture(page, name, theme, profile) {
  await page.mouse.move(2, 2);
  await page.evaluate(() => document.fonts.ready);
  const { width, overflow } = await page.evaluate(() => {
    const elements = [
      document.documentElement,
      document.body,
      ...document.querySelectorAll('.app-main, .chat-scroll, .sidebar-history, .study-tools-menu, dialog[open]'),
    ];
    return {
      width: window.innerWidth,
      overflow: elements.filter(element => element.scrollWidth - element.clientWidth > 1)
        .map(element => element.className || element.tagName),
    };
  });
  assert.equal(width, profile.width);
  assert.deepEqual(overflow, [], profile.name + ' ' + name + ' has horizontal overflow');
  const prefix = profile.name === 'desktop' ? '' : profile.name + '-';
  await page.screenshot({ path: path.join(out, prefix + name + '-' + theme + '.png'), animations: 'disabled' });
}

const toggle = page => page.getByRole('button', { name: 'Toggle sidebar' });
const toolButton = page => page.getByRole('button', { name: 'Study tools', exact: true });
const sidebar = page => page.getByRole('complementary', { name: 'Study workspace' });
const composer = page => page.locator('#chat-message');

async function openSidebar(page) {
  if (!await sidebar(page).isVisible()) {
    await toggle(page).click();
    await sidebar(page).waitFor();
  }
}

async function navigate(page, name) {
  await openSidebar(page);
  await sidebar(page).getByRole('link', { name, exact: true }).click();
}

async function newChat(page) {
  await openSidebar(page);
  await sidebar(page).getByRole('button', { name: 'New chat', exact: true }).click();
  await page.getByRole('heading', { name: 'What are you studying today?', exact: true }).waitFor();
}

const toolNames = { Hint: 'Get a hint', Quiz: 'Quiz me', Check: 'Check my answer' };

async function send(page, text) {
  await composer(page).fill(text);
  await page.getByRole('button', { name: 'Send', exact: true }).click();
}

async function ask(page, mode, text) {
  if (mode === 'Answer') {
    const chip = page.getByRole('button', { name: /^Clear / });
    if (await chip.isVisible()) await chip.click();
  } else {
    await toolButton(page).click();
    await page.getByRole('menuitem', { name: toolNames[mode], exact: true }).click();
    await page.getByRole('button', { name: 'Clear ' + toolNames[mode], exact: true }).waitFor();
  }
  await send(page, text);
}

async function active(element) {
  return element.evaluate(node => document.activeElement === node);
}

async function verifyTools(page, theme, profile) {
  const toggle = toolButton(page);
  assert.equal(await toggle.getAttribute('aria-haspopup'), 'menu');
  assert.equal(await toggle.getAttribute('aria-expanded'), 'false');
  assert.equal(await page.getByRole('button', { name: /^Clear / }).count(), 0);
  assert.equal(await page.getByRole('radio').count(), 0);

  await toggle.focus();
  await page.keyboard.press('ArrowDown');
  const menu = page.getByRole('menu', { name: 'Study tools' });
  const hint = menu.getByRole('menuitem', { name: 'Get a hint' });
  const quiz = menu.getByRole('menuitem', { name: 'Quiz me' });
  const check = menu.getByRole('menuitem', { name: 'Check my answer' });
  await menu.waitFor();
  assert.equal(await toggle.getAttribute('aria-expanded'), 'true');
  assert.equal(await active(hint), true);
  await page.keyboard.press('ArrowDown');
  assert.equal(await active(quiz), true);
  await page.keyboard.press('End');
  assert.equal(await active(check), true);
  await page.keyboard.press('ArrowDown');
  assert.equal(await active(hint), true);
  await page.keyboard.press('Escape');
  await menu.waitFor({ state: 'hidden' });
  assert.equal(await active(toggle), true);
  assert.equal(await toggle.getAttribute('aria-expanded'), 'false');

  if (profile.name === 'phone') await toggle.tap();
  else await toggle.click();
  if (profile.name !== 'desktop') await capture(page, 'tools-menu', theme, profile);
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await page.getByRole('button', { name: 'Clear Quiz me' }).waitFor();
  assert.equal(await composer(page).getAttribute('placeholder'), 'Choose a topic for a quiz');
  await composer(page).press('Backspace');
  assert.equal(await composer(page).getAttribute('placeholder'), 'Ask a textbook question');
  assert.equal(await page.getByRole('button', { name: 'Clear Quiz me' }).count(), 0);

  await toggle.press('ArrowUp');
  assert.equal(await active(check), true);
  await page.keyboard.press('Shift+Tab');
  await menu.waitFor({ state: 'hidden' });
  assert.equal(await active(composer(page)), true);
}

async function verifySidebar(page, theme, profile) {
  assert.equal(await toggle(page).evaluate(node => Boolean(node.closest('header.app-top'))), true);
  if (profile.name !== 'phone') {
    await toggle(page).click();
    await sidebar(page).waitFor({ state: 'hidden' });
  }
  await openSidebar(page);
  await sidebar(page).getByText('Weak topics', { exact: true }).waitFor();
  const activeDelete = sidebar(page).getByRole('button', { name: 'Delete chat: Reflection of light' });
  const otherDelete = sidebar(page).getByRole('button', { name: 'Delete chat: Linear equations' });
  if (profile.name === 'phone') {
    assert.equal(await activeDelete.isVisible(), true);
    assert.equal(await otherDelete.count(), 0);
    await capture(page, 'sidebar', theme, profile);
    await activeDelete.focus();
    assert.equal(await active(activeDelete), true);
    await page.keyboard.press('Escape');
    await sidebar(page).waitFor({ state: 'hidden' });
    assert.equal(await active(toggle(page)), true);
  } else {
    await page.mouse.move(2, 2);
    assert.equal(await otherDelete.evaluate(node => getComputedStyle(node).opacity), '0');
    const history = sidebar(page).getByRole('button', { name: 'Linear equations', exact: true });
    await history.hover();
    assert.equal(await otherDelete.evaluate(node => getComputedStyle(node).opacity), '1');
    await page.mouse.move(2, 2);
    await history.focus();
    await page.keyboard.press('Tab');
    assert.equal(await active(otherDelete), true);
    assert.equal(await otherDelete.evaluate(node => getComputedStyle(node).opacity), '1');
    await toggle(page).focus();
    if (profile.name === 'tablet') await capture(page, 'sidebar', theme, profile);
  }
}

async function verifyCitationWrap(page) {
  assert(await page.locator('.answer-text .citation-group .katex').count(), 'Expected an inline formula with a citation');
  const split = await page.locator('.answer-text').first().evaluate(answer => {
    const markers = [...answer.querySelectorAll('a[href^="#source-"]')];
    const previousWidth = answer.style.maxWidth;
    for (let width = 165; width <= 360; width += 7) {
      answer.style.maxWidth = width + 'px';
      for (const marker of markers) {
        const walker = document.createTreeWalker(marker.parentNode, NodeFilter.SHOW_TEXT);
        let preceding;
        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
          if (!(marker.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_PRECEDING)) continue;
          const text = node.data.replace(/[\s\u2060]+$/, '');
          if (text) preceding = { node, text };
        }
        if (!preceding) continue;
        const { node, text } = preceding;
        const range = document.createRange();
        range.setStart(node, text.search(/\S+$/));
        range.setEnd(node, text.length);
        const formula = marker.closest('.citation-group')?.querySelector('.katex');
        const word = formula?.getBoundingClientRect() || [...range.getClientRects()].at(-1);
        const link = marker.getBoundingClientRect();
        if (word && (word.bottom <= link.top || link.bottom <= word.top)) {
          answer.style.maxWidth = previousWidth;
          return { width, text, marker: marker.textContent };
        }
      }
    }
    answer.style.maxWidth = previousWidth;
    return null;
  });
  assert.equal(split, null, 'Citation split from preceding text: ' + JSON.stringify(split));
}

async function copyResponse(page, reply, isPhone) {
  const copy = reply.getByRole('button', { name: 'Copy response', exact: true });
  assert.equal(await copy.count(), 1);
  if (isPhone) await copy.tap();
  else await copy.press('Enter');
  await reply.getByRole('status').filter({ hasText: 'Response copied.' }).waitFor({ state: 'attached' });
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  return copied.replace(/\r\n/g, '\n');
}

async function verifyViewport(browser, theme, profile) {
  const isPhone = profile.name === 'phone';
  const viewport = { width: profile.width, height: profile.height };
  const context = await browser.newContext({ viewport, isMobile: isPhone, hasTouch: isPhone, deviceScaleFactor: 1, timezoneId: 'Asia/Kolkata', permissions: ['clipboard-read', 'clipboard-write'] });
  const requests = await fixtures(context);
  await context.addInitScript(theme => {
    if (!sessionStorage.getItem('fixture-started')) {
      localStorage.setItem('study-tutor-theme', theme);
      sessionStorage.setItem('fixture-started', '1');
    }
  }, theme);
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => { errors.push(error.message); console.log('Page error:', error.message); });
  page.setDefaultTimeout(45_000);
  page.on('requestfailed', request => { if (request.url().startsWith(origin)) console.log('Request failed:', new URL(request.url()).pathname, request.failure().errorText); });
  await page.goto(origin, { waitUntil: 'domcontentloaded', timeout: 60_000 });
  await page.getByRole('heading', { name: 'Study your Gujarat Board textbooks' }).waitFor();
  await page.getByRole('link', { name: isPhone ? 'Study Tutor' : 'Adaptive AI Study Tutor', exact: true }).waitFor();
  const signInLink = page.getByRole('link', { name: 'Sign in', exact: true });
  assert.equal(await signInLink.evaluate(node => getComputedStyle(node).whiteSpace), 'nowrap');
  await capture(page, 'landing', theme, profile);
  await page.getByRole('link', { name: 'Sign in', exact: true }).click();
  await page.getByRole('button', { name: 'Continue with Google' }).waitFor();
  await capture(page, 'login', theme, profile);
  await page.getByRole('button', { name: 'Forgot password?' }).click();
  await page.getByRole('heading', { name: 'Reset your password' }).waitFor();
  await page.getByRole('button', { name: 'Back to sign in' }).click();
  assert.equal(requests.filter(({ name }) => name === '/api/warmup').length, 0);
  await signIn(page);
  const colors = await page.locator('#chat-message').evaluate(node => [getComputedStyle(node, '::placeholder').color, getComputedStyle(node).getPropertyValue('--muted').trim()]);
  assert.equal(colors[0], colors[1].match(/\w\w/g).map(component => parseInt(component, 16)).join(', ').replace(/^/, 'rgb(') + ')');
  assert.equal(await page.getByRole('combobox').count(), 0);
  await ask(page, 'Answer', 'What does the law of reflection say?');
  const firstAnswer = page.getByRole('article', { name: 'Tutor message', exact: true }).first();
  const question = page.getByRole('article', { name: 'Your message', exact: true }).first();
  const sources = firstAnswer.locator('details.answer-sources');
  const sourceSummary = sources.locator('summary');
  await sourceSummary.waitFor();
  assert.equal(await sourceSummary.textContent(), '1 source');
  assert.equal(await question.getByRole('heading').count(), 0);
  assert.equal(await firstAnswer.getByRole('heading', { name: 'Answer', exact: true }).count(), 0);
  assert.equal(await question.evaluate(node => getComputedStyle(node).justifySelf), 'end');
  assert.match(await firstAnswer.locator('.answer-text').evaluate(node => getComputedStyle(node).fontFamily), /Inter Variable.*Noto Sans Gujarati Variable/);
  assert.equal(await sources.evaluate(node => node.open), false);
  assert.equal(await sources.getByRole('button', { name: 'Read excerpt', exact: true }).count(), 0);
  await sourceSummary.focus();
  await sourceSummary.press('Enter');
  assert.equal(await sources.evaluate(node => node.open), true);
  await sourceSummary.press('Enter');
  assert.equal(await sources.evaluate(node => node.open), false);
  assert.equal(await page.getByRole('link', { name: 'Open page 112 of Science' }).count(), 0);
  const marker = firstAnswer.locator('.answer-text').getByRole('link', { name: '[1]', exact: true }).first();
  assert.equal(await marker.getAttribute('href'), '#' + await sources.locator('li').first().getAttribute('id'));
  await marker.focus();
  if (isPhone) await marker.tap();
  else await marker.press('Enter');
  await checkExcerpt(page, marker);
  assert.equal(await sources.evaluate(node => node.open), true);
  const sourceButton = sources.getByRole('button', { name: 'Read excerpt', exact: true });
  await sourceButton.click();
  await checkExcerpt(page, sourceButton);
  await sourceSummary.click();
  await page.locator('.katex').first().waitFor();
  await page.evaluate(() => document.fonts.ready);
  await verifyCitationWrap(page);
  await capture(page, profile.name === 'desktop' ? 'chat-citations' : 'chat', theme, profile);
  assert.equal(await question.getByRole('button', { name: 'Copy response', exact: true }).count(), 0);
  assert.equal(await copyResponse(page, firstAnswer, isPhone), exampleAnswer);
  await verifySidebar(page, theme, profile);
  await verifyTools(page, theme, profile);
  const answer = requests.find(({ name }) => name === '/api/chat/stream');
  assert.deepEqual(answer.body, { session_id: sessions[0].id, content: 'What does the law of reflection say?', mode: 'answer' });
  assert.match(answer.headers.authorization, /^Bearer /);
  assert.equal(requests.filter(({ name }) => name === '/api/auth/sync').length, 1);
  assert.equal(requests.filter(({ name }) => name === '/api/warmup').length, 1);
  await navigate(page, 'Settings');
  const setting = page.getByRole('combobox', { name: 'Your standard', exact: true });
  await setting.waitFor();
  assert.equal(await setting.inputValue(), '');
  assert.deepEqual(await setting.locator('option').allTextContents(), ['Not set', 'Std 9', 'Std 10', 'Std 11', 'Std 12']);
  await setting.selectOption('10');
  assert.equal(await page.evaluate(() => localStorage.getItem('study-tutor-standard')), '10');
  await page.reload({ waitUntil: 'domcontentloaded' });
  await setting.waitFor();
  assert.equal(await setting.inputValue(), '10');
  await navigate(page, 'Chat');
  await composer(page).waitFor();
  assert.equal(await page.getByRole('combobox').count(), 0);
  await ask(page, 'Hint', 'How do I measure the angles?');
  await page.getByText('Start by drawing a line perpendicular', { exact: false }).waitFor();
  await page.getByRole('heading', { name: 'Hint', exact: true }).waitFor();
  const hint = requests.find(({ name, body }) => name === '/api/chat/stream' && body.mode === 'hint');
  assert.deepEqual(hint.body, { session_id: sessions[0].id, content: 'How do I measure the angles?', mode: 'hint', scope: { standard: 10 } });
  await send(page, 'Where do I measure from?');
  await page.getByText('Start by drawing a line perpendicular', { exact: false }).nth(1).waitFor();
  assert.equal(requests.find(({ name, body }) => name === '/api/chat/stream' && body.content === 'Where do I measure from?').body.mode, 'hint');
  await newChat(page);
  await ask(page, 'Quiz', 'Quiz me on reflection of light.');
  await page.locator('.quiz-card').waitFor();
  const quizReply = page.getByRole('article', { name: 'Tutor message', exact: true }).last();
  const copiedQuiz = await copyResponse(page, quizReply, isPhone);
  assert(copiedQuiz.includes(quiz.questions[0].question));
  assert(copiedQuiz.includes('   - The normal'));
  assert(!copiedQuiz.includes(quiz.questions[0].explanation));
  assert.deepEqual(requests.find(({ name, body }) => name === '/api/chat/stream' && body.mode === 'quiz').body.scope, { standard: 10 });
  await page.getByRole('radio', { name: 'The normal', exact: true }).check();
  await page.getByRole('textbox', { name: 'Answer to question 2' }).fill(' 30°. ');
  await page.getByRole('button', { name: 'Check answers' }).click();
  await page.getByText('Score 2/2', { exact: true }).waitFor();
  await openSidebar(page);
  await page.getByText('60%', { exact: true }).waitFor();
  if (isPhone) {
    await sidebar(page).getByRole('button', { name: 'Close sidebar' }).click();
    await sidebar(page).waitFor({ state: 'hidden' });
  }
  const { responses: quizResponses, ...attempt } = requests.find(({ name }) => name === '/api/quiz/attempts').body;
  assert.deepEqual(attempt, {
    session_id: id('05'), standard: 10, subject: 'science', topic: 'Reflection of light', score: 2, total: 2,
  });
  assert.equal(Object.keys(quizResponses).length, 2);
  await page.locator('.quiz-card').evaluate(node => node.scrollIntoView({ block: 'center' }));
  await capture(page, 'quiz', theme, profile);
  await newChat(page);
  await ask(page, 'Check', 'Question: How are the angles measured? Answer: From the mirror surface.');
  await page.getByText('Partially correct', { exact: true }).waitFor();
  await page.getByRole('heading', { name: 'Check', exact: true }).waitFor();
  if (profile.name === 'desktop') await capture(page, 'check-verdict', theme, profile);
  assert.deepEqual(requests.find(({ name, body }) => name === '/api/chat/stream' && body.mode === 'check_answer').body.scope, { standard: 10 });
  await ask(page, 'Answer', 'What were the biggest dinosaurs?');
  const refusal = page.locator('p.answer-text.refusal').getByText('I could not find that answer in your textbooks.');
  await refusal.waitFor();
  assert.equal(await refusal.evaluate(node => getComputedStyle(node).backgroundColor), 'rgba(0, 0, 0, 0)');
  const refusedReply = page.getByRole('article', { name: 'Tutor message', exact: true }).last();
  assert.equal(await copyResponse(page, refusedReply, isPhone), await refusal.textContent());
  await navigate(page, 'Library');
  await page.getByRole('heading', { name: 'Textbook library' }).waitFor();
  await page.getByText('વિજ્ઞાન', { exact: true }).waitFor();
  await capture(page, 'library', theme, profile);
  await page.getByLabel('Subject', { exact: true }).selectOption('physics');
  assert.equal(await page.locator('.library-row').count(), 1);
  await navigate(page, 'Settings');
  await page.getByRole('heading', { name: 'Settings', exact: true }).waitFor();
  await capture(page, 'settings', theme, profile);
  await page.getByRole('button', { name: 'Edit profile' }).click();
  await page.getByLabel('School', { exact: true }).fill('Fixture school');
  await page.getByRole('button', { name: 'Save profile' }).click();
  await page.getByText('Profile saved.').waitFor();
  await page.getByText('Fixture school', { exact: true }).waitFor();
  assert.equal(Object.hasOwn(requests.find(({ name }) => name === '/api/auth/profile').body, 'standard'), false);
  await setting.selectOption('');
  assert.equal(await page.evaluate(() => localStorage.getItem('study-tutor-standard')), null);
  await navigate(page, 'Chat');
  await ask(page, 'Answer', 'Explain reflection again.');
  const listReply = page.getByRole('article', { name: 'Tutor message', exact: true }).last();
  await listReply.locator('summary').getByText('2 sources', { exact: true }).waitFor();
  const bullets = listReply.locator('.answer-text li');
  assert.equal(await bullets.count(), 2);
  assert.equal(await bullets.first().getByRole('link', { name: '[3]', exact: true }).count(), 1);
  assert.equal(await bullets.last().textContent(), 'Compare the two angles.');
  assert.equal(Object.hasOwn(requests.find(({ name, body }) => name === '/api/chat/stream' && body.content === 'Explain reflection again.').body, 'scope'), false);
  await navigate(page, 'Settings');
  await page.getByLabel('Theme', { exact: true }).selectOption(theme === 'dark' ? 'light' : 'dark');
  assert.equal(await page.evaluate(() => document.documentElement.classList.contains('dark')), theme !== 'dark');
  await page.getByRole('button', { name: 'Sign out' }).click();
  await page.waitForURL('**/login');
  const warmups = requests.filter(({ name }) => name === '/api/warmup');
  assert.deepEqual(warmups.map(({ method }) => method), ['POST', 'POST']);
  for (const { headers } of warmups) assert.match(headers.authorization, /^Bearer /);
  assert.deepEqual(errors, []);
  await context.close();
  console.log('Verified and captured ' + profile.name + ' ' + theme + ' (' + profile.width + '×' + profile.height + ').');
}

async function checkExcerpt(page, opener) {
  const drawer = page.getByRole('dialog', { name: 'Science', exact: true });
  await drawer.getByText(citation.snippet, { exact: true }).waitFor();
  assert.equal(await drawer.getByRole('link', { name: 'Open page 112' }).count(), 0);
  assert.equal(await drawer.evaluate(node => node.scrollWidth <= node.clientWidth + 1), true);
  await page.keyboard.press('Escape');
  await drawer.waitFor({ state: 'hidden' });
  assert.equal(await active(opener), true);
}

async function verifyExcerpt(browser, theme) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
    permissions: ['clipboard-read', 'clipboard-write'],
  });
  await context.addInitScript(theme => localStorage.setItem('study-tutor-theme', theme), theme);
  await fixtures(context, officialUrl);
  const page = await context.newPage();
  await page.goto(origin + '/login', { waitUntil: 'domcontentloaded' });
  await signIn(page);
  await ask(page, 'Answer', 'What does the law of reflection say?');
  const sources = page.locator('details.answer-sources');
  await sources.locator('summary').click();
  const openPage = sources.getByRole('link', { name: 'Open page 112 of Science', exact: true });
  assert.equal(await openPage.getAttribute('href'), officialUrl + '#page=112');
  const excerpt = sources.getByRole('button', { name: 'Read excerpt', exact: true });
  await excerpt.click();
  const drawer = page.getByRole('dialog', { name: 'Science' });
  await drawer.getByText(citation.snippet, { exact: true }).waitFor();
  assert.equal(await drawer.getByRole('link', { name: 'Open page 112' }).getAttribute('href'), officialUrl + '#page=112');
  await drawer.getByRole('button', { name: 'Copy excerpt' }).click();
  await drawer.getByText('Excerpt copied.').waitFor();
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), citation.snippet);
  await page.keyboard.press('Escape');
  await drawer.waitFor({ state: 'hidden' });
  assert.equal(await active(excerpt), true);
  await context.close();
  console.log('Verified the citation excerpt in ' + theme + '.');
}

async function verifyDevMock(browser, theme) {
  const context = await browser.newContext({ viewport: { width: 1200, height: 900 } });
  await context.addInitScript(theme => localStorage.setItem('study-tutor-theme', theme), theme);
  const requests = await fixtures(context);
  const page = await context.newPage();
  await page.goto(origin + '/login', { waitUntil: 'domcontentloaded' });
  await signIn(page);
  await navigate(page, 'Settings');
  await page.getByRole('combobox', { name: 'Your standard' }).selectOption('12');
  await navigate(page, 'Chat');
  await ask(page, 'Quiz', 'Quiz me on reflection.');
  await page.getByText('Science · Std 12 · p. 112', { exact: true }).waitFor();
  await page.getByRole('radio', { name: 'The normal', exact: true }).check();
  await page.getByRole('textbox', { name: 'Answer to question 2' }).fill('90°');
  await page.getByRole('button', { name: 'Check answers' }).click();
  await page.getByText('Score 1/2', { exact: true }).waitFor();
  await page.getByText('50%', { exact: true }).waitFor();
  await ask(page, 'Check', 'Are the two angles equal? Yes.');
  await page.getByText('Partially correct', { exact: true }).waitFor();
  assert.equal(requests.filter(({ name }) => ['/api/chat/stream', '/api/progress/weak-topics', '/api/quiz/attempts'].includes(name)).length, 0);
  await context.close();
  console.log('Verified development mock with Std 12 in ' + theme + '.');
}

(async () => {
  await fs.mkdir(out, { recursive: true });
  const browser = await chromium.launch({
    executablePath: process.env.TUTOR_BROWSER_BINARY,
    headless: true,
    args: ['--disable-background-networking', '--no-first-run', '--no-proxy-server'],
  });
  try {
    if (process.env.TUTOR_MOCK_ONLY === '1') {
      await verifyDevMock(browser, 'light');
      await verifyDevMock(browser, 'dark');
      return;
    }
    for (const profile of profiles) {
      for (const theme of ['light', 'dark']) await verifyViewport(browser, theme, profile);
    }
    for (const theme of ['light', 'dark']) await verifyExcerpt(browser, theme);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
