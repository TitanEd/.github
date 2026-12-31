// Opens pages in Chrome, writes down what goes wrong on them, and takes a picture of each part.
// Input: {"views": [{"name", "address", "cookies", "width", "picture"}], "parts": "a selector", "pictures": "folder"}.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';

const AT_ONCE = 3; // pages
const LONGEST = 30_000; // milliseconds a page may take
const QUIET = 400; // milliseconds without a request: the page is ready
const DESKTOP = { width: 1366, height: 900 };
const STILL = `*, *::before, *::after { animation: none !important; transition: none !important;
  caret-color: transparent !important; scroll-behavior: auto !important; }
  #MathJax_Message { display: none !important; }`;
const FLAGS = [
  '--headless=new', '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--mute-audio',
  '--hide-scrollbars', '--force-color-profile=srgb', '--font-render-hinting=none', '--disable-lcd-text',
  '--disable-background-networking', '--disable-component-update', '--remote-debugging-pipe',
];

const { views, parts, pictures } = JSON.parse(fs.readFileSync(0, 'utf8'));
const axe = fs.readFileSync(createRequire(import.meta.url).resolve('axe-core/axe.min.js'), 'utf8');
const sleep = (time) => new Promise((resolve) => { setTimeout(resolve, time).unref(); });

/** Chrome, spoken to over its developer tools. */
class Chrome {
  #next = 1;

  #answers = new Map();

  #listeners = new Map();

  static async start() {
    const chrome = new Chrome();
    chrome.folder = fs.mkdtempSync(path.join(os.tmpdir(), 'pages-'));
    chrome.program = spawn(process.env.CHROME ?? 'google-chrome', [...FLAGS, `--user-data-dir=${chrome.folder}`], {
      stdio: ['ignore', 'ignore', 'pipe', 'pipe', 'pipe'],
    });
    const [, , errors, input, output] = chrome.program.stdio;
    let said = '';
    let rest = '';
    errors.on('data', (text) => { said = (said + text).slice(-500); });
    input.on('error', () => {}); // Chrome is gone; "exit" below says so
    output.setEncoding('utf8').on('data', (text) => {
      const messages = (rest + text).split('\0');
      rest = messages.pop();
      messages.forEach((message) => chrome.#receive(JSON.parse(message)));
    });
    chrome.input = input;
    await new Promise((resolve, reject) => {
      chrome.program.on('error', reject);
      chrome.program.on('exit', () => reject(new Error(`Chrome did not start: ${said}`)));
      chrome.send('Browser.getVersion').then(resolve);
    });
    return chrome;
  }

  #receive({ id, sessionId, method, params, result, error }) {
    if (id) {
      this.#answers.get(id)(error ? { error: error.message } : result);
      this.#answers.delete(id);
    } else {
      this.#listeners.get(sessionId)?.(method, params);
    }
  }

  send(method, params = {}, sessionId = undefined) {
    const id = this.#next;
    this.#next += 1;
    return new Promise((resolve) => {
      this.#answers.set(id, resolve);
      this.input.write(`${JSON.stringify({ id, method, params, sessionId })}\0`);
      setTimeout(() => resolve({ error: `${method} got no answer` }), LONGEST).unref();
    });
  }

  /** A window of its own, without the cookies of the others. */
  async open(listener) {
    const { browserContextId } = await this.send('Target.createBrowserContext');
    const { targetId } = await this.send('Target.createTarget', { url: 'about:blank', browserContextId });
    const { sessionId } = await this.send('Target.attachToTarget', { targetId, flatten: true });
    this.#listeners.set(sessionId, listener);
    return {
      send: (method, params) => this.send(method, params, sessionId),
      close: () => this.send('Target.disposeBrowserContext', { browserContextId }),
    };
  }

  async stop() {
    const stopped = new Promise((resolve) => { this.program.on('exit', resolve); });
    this.send('Browser.close');
    await Promise.race([stopped, sleep(5000)]);
    this.program.kill('SIGKILL');
    fs.rmSync(this.folder, { recursive: true, force: true, maxRetries: 5 });
  }
}

/** Nothing private may reach the log of a run. A file of a course has an @ in its name, too. */
const mask = (text) => String(text).replace(/[\w.+-]+@(?!\S+\.(?:gif|jpe?g|png|svg|webp)\b)[\w-]+\.[\w.]+/g, '<e-mail>')
  .replace(/[\w-]{32,}/g, '<long value>').replace(/\s+/g, ' ').slice(0, 240);

/** Runs in the page: what a person would see go wrong. */
function look(selector) {
  const problems = [];
  const name = (element) => {
    const own = element.id ? `#${element.id}` : [element.localName, ...element.classList].slice(0, 3).join('.');
    const part = selector && element.closest(selector)?.id;
    return part && part !== element.id ? `#${part} ${own}` : own;
  };
  document.querySelectorAll('img').forEach((image) => {
    const seen = image.getBoundingClientRect().width > 0;
    if (seen && image.complete && !image.naturalWidth && image.getAttribute('src')) {
      problems.push({ rule: 'broken-picture', where: name(image), text: image.getAttribute('src').slice(0, 120) });
    }
  });
  const width = document.documentElement.clientWidth;
  if (document.documentElement.scrollWidth > width + 1) {
    const wide = [...document.body.querySelectorAll('*')].filter((element) => {
      const box = element.getBoundingClientRect();
      return box.width > 0 && (box.right > width + 1 || box.left < -1);
    });
    const text = `the content does not fit into a window of ${width} pixels`;
    problems.push({ rule: 'wider-than-the-window', where: wide.length ? name(wide.at(-1)) : 'body', text });
  }
  const links = [...document.querySelectorAll('a[href]')].map((link) => link.href)
    .filter((address) => address.startsWith(`${window.location.origin}/`)).map((address) => address.split('#')[0]);
  return { problems, links: [...new Set(links)] };
}

/** Runs in the page, after axe: what keeps people out who cannot see well or use no mouse. */
async function accessibility() {
  const { violations } = await window.axe.run(document, {
    runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'], resultTypes: ['violations'],
  });
  return violations.filter(({ impact }) => impact === 'serious' || impact === 'critical').flatMap((rule) => (
    rule.nodes.map((node) => {
      const colours = rule.id === 'color-contrast' && node.any.find(({ data }) => data?.contrastRatio)?.data;
      const contrast = colours && `text ${colours.fgColor} on ${colours.bgColor} has a contrast of `
        + `${colours.contrastRatio}, it needs ${colours.expectedContrastRatio.replace(':1', '')}`;
      return { rule: rule.id, where: node.target.flat().join(' '), text: contrast || rule.help };
    })
  ));
}

/** Runs in the page: the places of the parts to take a picture of. */
function places(selector) {
  window.scrollTo(0, 0);
  const elements = selector ? [...document.querySelectorAll(selector)] : [document.documentElement];
  return elements.map((element, index) => {
    const { x, y, width, height } = element.getBoundingClientRect();
    const title = element.querySelector('h1, h2, h3, h4, legend')?.innerText;
    const size = selector ? { width, height } : { width: window.innerWidth, height: element.scrollHeight };
    return { name: element.id || `part-${index + 1}`, title: title || document.title, x, y, ...size };
  }).filter(({ width, height }) => width > 0 && height > 0);
}

async function open(chrome, view) {
  const found = { name: view.name, why: view.why, problems: [], console: [], links: [], parts: [], status: 0, type: '' };
  const running = new Map();
  let loaded = false;
  let arrive;
  const arrived = new Promise((resolve) => { arrive = resolve; });
  let changed = Date.now();
  const note = (rule, text, where = '') => found.problems.push({ rule, where: mask(where), text: mask(text) });
  const short = (address) => address.replace(new URL(view.address).origin, '').split('?')[0];
  // Studio and the apps have names of their own on this computer, and do not run.
  const isOtherService = (address) => {
    const { hostname } = new URL(address);
    return hostname.endsWith('.localhost') && hostname !== new URL(view.address).hostname;
  };
  const page = await chrome.open((method, params) => {
    if (method === 'Network.requestWillBeSent') {
      running.set(params.requestId, params.request.url);
      changed = Date.now();
    } else if (method === 'Network.responseReceived') {
      const { status, url, mimeType } = params.response;
      if (params.type === 'Document' && !found.status) {
        Object.assign(found, { status, type: mimeType });
      } else if (status >= 400 && short(url) !== '/favicon.ico') { // Chrome asks for it when the page names no icon
        note('file-missing', `${short(url)} answers ${status}`, short(url));
      }
    } else if (method === 'Network.loadingFinished' || method === 'Network.loadingFailed') {
      const address = running.get(params.requestId) ?? '';
      const failed = params.errorText && !params.canceled && params.errorText !== 'net::ERR_ABORTED';
      if (failed && address.startsWith('http') && !isOtherService(address)) {
        note('file-missing', `${short(address)}: ${params.errorText}`, short(address));
      }
      running.delete(params.requestId);
      changed = Date.now();
    } else if (method === 'Runtime.exceptionThrown') {
      const { exception, text, url, lineNumber } = params.exceptionDetails;
      const said = (exception?.description ?? exception?.value ?? text).toString().split('\n')[0];
      note('script-error', said, url ? `${short(url)}:${lineNumber + 1}` : '');
    } else if (method === 'Runtime.consoleAPICalled') {
      found.console.push(params.args.map(({ value, description, type }) => value ?? description ?? type).join(' '));
    } else if (method === 'Page.loadEventFired') {
      loaded = true;
      arrive({});
    } else if (method === 'Page.javascriptDialogOpening') {
      page.send('Page.handleJavaScriptDialog', { accept: false });
    }
  });
  const run = async (code, ...values) => {
    const expression = `(${code})(${values.map((value) => JSON.stringify(value)).join(', ')})`;
    const answer = await page.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (answer.error || answer.exceptionDetails) {
      note('page-not-readable', answer.error ?? answer.exceptionDetails.exception?.description ?? 'unknown');
      return undefined;
    }
    return answer.result?.value;
  };
  const ready = async () => {
    const end = Date.now() + LONGEST;
    while (Date.now() < end && (!loaded || (running.size && Date.now() - changed < 5000) || Date.now() - changed < QUIET)) {
      await sleep(50); // eslint-disable-line no-await-in-loop -- it waits for the page
    }
    if (!loaded) { note('page-too-slow', `not ready after ${LONGEST / 1000} seconds`); }
  };

  await Promise.all(['Page', 'Runtime', 'Network'].map((domain) => page.send(`${domain}.enable`)));
  const width = view.width ?? DESKTOP.width;
  const screen = { width, height: DESKTOP.height, deviceScaleFactor: 1, mobile: width < 600 };
  await page.send('Emulation.setDeviceMetricsOverride', screen);
  await page.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] });
  const cookies = Object.entries(view.cookies ?? {}).map(([name, value]) => ({ name, value, url: view.address }));
  if (cookies.length) { await page.send('Network.setCookies', { cookies }); }
  // A page that changes its own address while it loads gets no answer here.
  const { errorText } = await Promise.race([page.send('Page.navigate', { url: view.address }), arrived]);
  if (errorText === 'net::ERR_ABORTED') { // a file to download
    await page.close();
    return found;
  }
  if (errorText) { note('page-broken', errorText); }
  await ready();
  if (found.status < 400 && !errorText) {
    // Pictures further down load when somebody scrolls to them.
    await run(async () => {
      for (let place = 0; place < document.documentElement.scrollHeight; place += 800) {
        window.scrollTo(0, place);
        await new Promise((resolve) => { setTimeout(resolve, 20); }); // eslint-disable-line no-await-in-loop -- in turn
      }
      await document.fonts.ready;
    });
    await ready();
    await run((text) => { document.head.append(Object.assign(document.createElement('style'), { textContent: text })); }, STILL);
    const { problems, links } = await run(look, parts) ?? { problems: [], links: [] };
    problems.forEach(({ rule, text, where }) => note(rule, text, where));
    found.links = links;
    await page.send('Runtime.evaluate', { expression: `${axe};0` });
    (await run(accessibility) ?? []).forEach(({ rule, where, text }) => note(`accessibility-${rule}`, text, where));
    if (view.picture) {
      for (const { name, title, ...place } of await run(places, parts) ?? []) {
        const clip = { ...place, height: Math.min(place.height, 12_000), scale: 1 };
        const options = { format: 'png', clip, captureBeyondViewport: true };
        const { data, error } = await page.send('Page.captureScreenshot', options); // eslint-disable-line no-await-in-loop
        const file = `${view.name}--${name}.png`.replace(/[^\w.-]+/g, '-');
        if (error) { note('no-picture', error, name); } else {
          fs.writeFileSync(path.join(pictures, file), Buffer.from(data, 'base64'));
          found.parts.push({ name, title: title.trim().slice(0, 80), file });
        }
      }
    }
  }
  found.console = [...new Set(found.console)];
  await page.close();
  return found;
}

const chrome = await Chrome.start();
try {
  const answers = [];
  const waiting = [...views.entries()];
  const work = async () => {
    for (let next = waiting.shift(); next; next = waiting.shift()) {
      const [index, view] = next;
      const start = Date.now();
      const found = await open(chrome, view); // eslint-disable-line no-await-in-loop -- one after the other
      answers[index] = { ...found, seconds: (Date.now() - start) / 1000 };
    }
  };
  await Promise.all(Array.from({ length: AT_ONCE }, work));
  process.stdout.write(JSON.stringify(answers));
} finally {
  await chrome.stop();
}
