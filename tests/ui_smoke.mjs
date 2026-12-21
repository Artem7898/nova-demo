import {spawnSync} from 'node:child_process';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';
import {JSDOM, VirtualConsole} from 'jsdom';

const rendered = spawnSync('uv', ['run', '--locked', 'python', 'tests/render_ui_fixtures.py'], {encoding:'utf8',maxBuffer:4*1024*1024,env:{...process.env,DEMO_ALLOW_TEST_RUN:'true'}});
assert.equal(rendered.status,0,rendered.stderr);
const fixtures = JSON.parse(rendered.stdout);
const script = readFileSync('static/demo/app.js','utf8');
const tick = () => new Promise(resolve=>setTimeout(resolve,5));
function boot(path, language='ru', prepare = () => {}) {
  const localized = fixtures[language];
  const errors=[]; const calls=[]; const virtualConsole=new VirtualConsole();
  virtualConsole.on('jsdomError', e=>errors.push(e));
  const dom=new JSDOM(localized.pages[path],{url:`http://localhost${path}`,runScripts:'outside-only',virtualConsole});
  const w=dom.window;
  w.fetch=async(url,opts={})=>{
    calls.push({url,...opts});
    const payload = url.startsWith('/lab/api/run/') ? JSON.parse(opts.body) : {};
    let data = localized.api[url] || {id:999,name:'Created',price:'29.00'};
    if (url === '/lab/api/run/validation/' && payload.price === '-10.00') data = localized.rejected;
    if (url === '/lab/api/run/planner/' && payload.rows === 1) data = localized.one_row;
    return {ok:true,status:200,headers:{get:()=> 'application/json'},json:async()=>data};
  };
  w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};
  w.HTMLDialogElement.prototype.close=function(){this.open=false;};
  prepare(w);
  w.eval(localized.catalog);
  w.eval(script);
  return {dom,w,d:w.document,errors,calls};
}

test('lab renders 25 scenarios, sends CSRF, and displays real validation and cache results',async()=>{
  const {dom,d,errors,calls}=boot('/');
  try {
    assert.equal(d.querySelectorAll('[data-scenario]').length,25);
    d.querySelector('#run-scenario').click(); await tick();
    assert.equal(d.querySelector('#experiment-status').textContent,'Пройдено');
    assert.match(d.querySelector('#result-panel').textContent,/ACCEPTED/);
    assert.ok(calls.find(c=>c.method==='POST').headers['X-CSRFToken']);
    assert.equal(d.querySelector('#run-scenario').disabled,false);
    d.querySelector('[data-scenario=cache]').click();
    d.querySelector('#run-scenario').click();await tick();
    assert.match(d.querySelector('#result-panel').textContent,/0 SQL/);
    d.querySelector('[data-tab=json]').click();
    assert.equal(d.querySelector('#json-panel').hidden,false);
    assert.equal(d.querySelector('#result-panel').hidden,true);
    assert.equal(d.querySelector('#history-body').children.length,2);
    assert.equal(d.querySelector('#export-results').disabled,false);
    assert.deepEqual(errors,[]);
  } finally {dom.window.close();}
});

test('search, invalid JSON and presets work without submitting invalid input',async()=>{
  const {dom,d,w,calls,errors}=boot('/');
  try {
    d.querySelector('#invalid-preset').click();
    assert.equal(JSON.parse(d.querySelector('#payload').value).price,'-10.00');
    d.querySelector('#payload').value='invalid';
    d.querySelector('#run-scenario').click();await tick();
    assert.equal(calls.filter(c=>c.method==='POST').length,0);
    assert.match(d.querySelector('#toast').textContent,/JSON/);
    d.querySelector('#scenario-search').value='no such scenario';
    d.querySelector('#scenario-search').dispatchEvent(new w.Event('input'));
    assert.equal(d.querySelectorAll('[data-scenario]').length,0);
    assert.deepEqual(errors,[]);
  } finally {dom.window.close();}
});

test('catalog modal opens and validation errors remain visible',async()=>{
  const {dom,d,w,errors}=boot('/catalog/');
  try {
    assert.equal(d.querySelectorAll('.product-card').length,8);
    d.querySelector('#new-product').click();
    assert.equal(d.querySelector('dialog').open,true);
    const form=d.querySelector('#product-form');
    form.elements.name.value='New item';form.elements.price.value='-1';
    w.fetch=async()=>({ok:false,status:400,headers:{get:()=> 'application/json'},json:async()=>({price:['Must be positive']})});
    form.dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await tick();
    assert.equal(d.querySelector('#form-errors').hidden,false);
    assert.match(d.querySelector('#form-errors').textContent,/Must be positive/);
    assert.equal(form.querySelector('[type=submit]').disabled,false);
    d.querySelector('.close-dialog').click();assert.equal(d.querySelector('dialog').open,false);
    assert.deepEqual(errors,[]);
  } finally {dom.window.close();}
});

test('schema switch and service status render API data',async()=>{
  for (const path of ['/schemas/','/integrations/']) {
    const {dom,d,w,errors}=boot(path);
    try {
      await tick();
      if(path==='/schemas/'){
        assert.ok(d.querySelectorAll('.field-row').length>0);
        d.querySelector('#schema-model').value='category';
        d.querySelector('#schema-model').dispatchEvent(new w.Event('change'));await tick();
        assert.match(d.querySelector('#schema-json').textContent,/slug/);
      } else assert.equal(d.querySelectorAll('.service-card').length,4);
      assert.deepEqual(errors,[]);
    } finally {dom.window.close();}
  }
});


test('English lab uses translated filters, validation, results and current-location language form',async()=>{
  const {dom,d,w,errors}=boot('/', 'en');
  try {
    assert.equal(d.documentElement.lang,'en');
    assert.equal(d.querySelector('#run-pytest').textContent,'Run tests (pytest)');
    assert.doesNotMatch(d.querySelector('#pytest-dialog').textContent,/[А-Яа-яЁё]/);
    assert.equal(d.querySelector('.language-switcher [value=en]').getAttribute('aria-pressed'),'true');
    assert.equal(d.querySelector('#run-scenario span').textContent,'Run scenario');
    d.querySelector('[data-group=performance]').click();
    assert.ok(d.querySelectorAll('[data-scenario]').length>0);
    assert.ok(d.querySelectorAll('[data-scenario]').length<25);
    d.querySelector('[data-scenario=cache]').click();
    d.querySelector('#run-scenario').click();await tick();
    assert.equal(d.querySelector('#experiment-status').textContent,'Passed');
    assert.match(d.querySelector('#result-panel').textContent,/The repeated read executes no SQL/);
    assert.doesNotMatch(d.querySelector('#result-panel').textContent,/[А-Яа-яЁё]/);
    const form=d.querySelector('.language-switcher');
    form.addEventListener('submit',e=>e.preventDefault());
    form.dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));
    assert.equal(form.elements.next.value,w.location.pathname+w.location.search+w.location.hash);
    assert.match(form.elements.next.value,/cache/);
    d.querySelector('[data-group=all]').click();
    d.querySelector('[data-scenario=validation]').click();
    d.querySelector('#payload').value='broken JSON';
    d.querySelector('#run-scenario').click();await tick();
    assert.equal(d.querySelector('#toast').textContent,'Enter a valid JSON object.');
    d.querySelector('#scenario-search').value='no matching scenario';
    d.querySelector('#scenario-search').dispatchEvent(new w.Event('input'));
    assert.equal(d.querySelector('.no-results').textContent,'No scenarios found. Try a different search.');
    assert.deepEqual(errors,[]);
  } finally {dom.window.close();}
});

test('English catalog, schema and service UI use the real Django JavaScript catalog',async()=>{
  for(const path of ['/catalog/','/schemas/','/integrations/']){
    const {dom,d,errors}=boot(path,'en');
    try{
      await tick();
      assert.equal(d.documentElement.lang,'en');
      if(path==='/catalog/'){
        d.querySelector('#new-product').click();
        assert.equal(d.querySelector('#dialog-title').textContent,'New product');
        assert.match(d.querySelector('dialog').textContent,/Save product/);
      }else if(path==='/schemas/'){
        assert.ok(d.querySelectorAll('.field-row').length>0);
      }else{
        assert.equal(d.querySelectorAll('.service-card').length,4);
        assert.match(d.querySelector('#service-grid').textContent,/Connected/);
      }
      assert.deepEqual(errors,[]);
    }finally{dom.window.close();}
  }
});

function pytestResponse(data, status = 200) {
  return {
    status,
    ok: status < 400,
    headers: {get: () => 'application/json'},
    json: async () => data
  };
}

test('pytest polls one session job, renders text safely and supports copy and retry', async () => {
  const {dom, d, w, errors} = boot('/');
  try {
    const dialog = d.querySelector('#pytest-dialog');
    const start = d.querySelector('#run-pytest');
    const again = d.querySelector('#pytest-again');
    const close = d.querySelector('#pytest-close');
    const copy = d.querySelector('#pytest-copy');
    const requests = [];
    const id = 'a747baa7-68f8-4ba5-b967-700e46ad61bd';
    const output = 'Traceback\n<svg onload="alert(1)">';
    const result = {
      id, status:'failed', passed:7, failed:1, skipped:2, errors:3, duration:1.25, output,
      failures:[{name:'test_example', reason:'<img src=x onerror=alert(1)>'}], truncated:true
    };
    const responses = [
      pytestResponse({id, status:'running'}, 202),
      pytestResponse({id, status:'running'}),
      pytestResponse(result),
      pytestResponse({id, status:'running'}, 202),
      pytestResponse({id, status:'passed', passed:13, failed:0, skipped:0, errors:0, duration:2, output:'OK'})
    ];
    let copied;
    w.navigator.clipboard = {writeText: async text => { copied = text; }};
    // Advance one poll at a time so the loading and retry states can be checked independently.
    const polls = [];
    const timeout = w.setTimeout;
    w.setTimeout = (callback, ms, ...args) => ms === 800 ? polls.push(callback) : timeout(callback, ms, ...args);
    w.fetch = async (url, options) => {
      requests.push({url, ...options});
      return responses.shift();
    };
    assert.equal(start.getAttribute('aria-controls'),dialog.id);
    start.click();
    await tick();
    assert.ok(dialog.open);
    assert.equal(d.querySelector('#pytest-status').textContent,'Выполняется');
    assert.ok(again.disabled && copy.disabled);
    assert.equal(requests[0].method,'POST');
    assert.ok(requests[0].headers['X-CSRFToken']);
    assert.equal(requests[0].body,undefined);
    again.click();
    close.dispatchEvent(new w.KeyboardEvent('keydown', {bubbles:true, ctrlKey:true, key:'Enter'}));
    close.click();
    assert.ok(!dialog.open);
    start.click();
    assert.equal(requests.length,1);
    polls.shift()();
    await tick();
    assert.equal(requests[1].url,'/lab/api/pytest/' + id + '/');
    assert.ok(again.disabled);
    close.click();
    polls.shift()();
    await tick();
    start.click();
    assert.equal(requests.length,3);
    assert.equal(d.querySelector('#pytest-status').textContent,'Ошибка');
    assert.deepEqual([...dialog.querySelectorAll('dd')].map(el => el.textContent), ['7','1','2','3']);
    assert.match(d.querySelector('#pytest-duration').textContent,/1,25/);
    assert.match(d.querySelector('#pytest-failures').textContent,/test_example\n<img/);
    assert.equal(d.querySelector('#pytest-output').textContent,output);
    assert.equal(dialog.querySelector('#pytest-failures img, #pytest-output svg'),null);
    assert.equal(d.querySelector('#pytest-truncated').hidden,false);
    copy.click();
    await tick();
    assert.equal(copied,output);
    assert.equal(d.querySelector('#pytest-copy-status').textContent,'Скопировано');
    again.click();
    await tick();
    assert.equal(requests[3].method,'POST');
    assert.equal(d.querySelector('#pytest-copy-status').textContent,'');
    assert.equal(d.querySelector('#pytest-problems').hidden,true);
    polls.shift()();
    await tick();
    assert.equal(d.querySelector('#pytest-status').textContent,'Пройдено');
    assert.equal(d.querySelector('#pytest-passed').textContent,'13');
    assert.equal(d.querySelector('#pytest-truncated').hidden,true);
    assert.deepEqual(errors,[]);
  } finally {dom.window.close();}
});

test('pytest handles a concurrent run, rate limit and timeout without leaving a disabled dialog', async () => {
  const {dom, d, w, errors} = boot('/');
  try {
    const again = d.querySelector('#pytest-again');
    const output = d.querySelector('#pytest-output');
    const replies = [
      pytestResponse({detail:'busy'},409), pytestResponse({detail:'limit'},429),
      pytestResponse({status:'timeout', duration:60, output:'Timeout'})
    ];
    w.fetch = async () => replies.shift();
    d.querySelector('#run-pytest').click();
    await tick();
    assert.match(output.textContent,/уже запущены/);
    again.click();
    await tick();
    assert.match(output.textContent,/через минуту/);
    again.click();
    await tick();
    assert.equal(d.querySelector('#pytest-status').textContent,'Время ожидания истекло');
    assert.equal(output.textContent,'Timeout');
    assert.equal(again.disabled,false);
    assert.deepEqual(errors,[]);
  } finally {dom.window.close();}
});

async function downloadResults(w) {
  let download;
  w.URL.createObjectURL = blob => { download = blob; return 'blob:demo'; };
  w.HTMLAnchorElement.prototype.click = function () {
    assert.equal(this.download,'nova-demo-results.json');
  };
  w.document.querySelector('#export-results').click();
  return new Promise((resolve, reject) => {
    const reader = new w.FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(reader.error);
    reader.readAsText(download);
  });
}

test('export contains actual scenario results without the package version', async () => {
  const {dom, d, w, errors} = boot('/');
  try {
    d.querySelector('#run-scenario').click();
    await tick();
    const json = await downloadResults(w);
    const data = JSON.parse(json);
    assert.deepEqual(Object.keys(data).sort(),['exported_at', 'results']);
    assert.equal(data.results[0].status,'passed');
    assert.doesNotMatch(json,/nova_version|(?:django[- ])?nova\s+v?\d+\.\d+\.\d+/i);
    assert.deepEqual(errors,[]);
  } finally {dom.window.close();}
});

const historyKey = 'nova-demo:history:v1';

for (const language of ['ru', 'en']) {
  test(`${language}: examples select a scenario and move focus without submitting it`, async () => {
    const {dom, d, w, calls, errors} = boot('/', language);
    try {
      const scenarios = JSON.parse(d.querySelector('#scenario-data').textContent);
      for (const id of ['planner', 'cache', 'validation']) {
        const scenario = scenarios.find(item => item.id === id);
        d.querySelector(`[data-example="${id}"]`).click();
        assert.equal(new URL(w.location.href).searchParams.get('scenario'), id);
        assert.equal(d.activeElement, d.querySelector('#experiment-title'));
        assert.equal(d.activeElement.textContent, scenario.title);
        assert.deepEqual(JSON.parse(d.querySelector('#payload').value), scenario.payload);
        assert.equal(d.querySelector('#payload').readOnly, id === 'cache');
        d.querySelector('#back-to-scenarios').click();
        assert.equal(d.activeElement, d.querySelector('#scenario-search'));
      }
      await tick();
      assert.ok(!calls.some(call => call.method === 'POST'));
      assert.equal(d.querySelector('#session-history').hidden, true);
      assert.deepEqual(errors, []);
    } finally {dom.window.close();}
  });

  test(`${language}: SQL comparison runs the planner and recalculates savings when rows change`, async () => {
    const {dom, d, calls, errors} = boot('/', language);
    try {
      const compare = d.querySelector('#compare-sql');
      compare.click();
      assert.ok(compare.disabled);
      compare.click();
      await tick();
      const posts = calls.filter(call => call.method === 'POST');
      assert.equal(posts.length, 1);
      assert.equal(posts[0].url, '/lab/api/run/planner/');
      assert.deepEqual(JSON.parse(posts[0].body), {rows: 5});
      assert.equal(compare.disabled, false);
      assert.equal(d.activeElement, d.querySelector('#result-panel'));

      function checkChart(before, savings) {
        const chart = d.querySelector('#result-panel .sql-comparison');
        assert.equal(chart.querySelector('[data-series="before"] strong').textContent, before + ' SQL');
        assert.equal(chart.querySelector('[data-series="after"] strong').textContent, '2 SQL');
        const [full, reduced] = [...chart.querySelectorAll('.sql-track > span')].map(bar => parseFloat(bar.style.width));
        assert.equal(full, 100);
        assert.equal(Math.round(100 - reduced), savings);
        const label = chart.querySelector('.sql-savings').textContent;
        assert.ok(label.includes(savings + '%'), label);
        assert.match(label, language === 'ru' ? /меньше SQL/ : /fewer SQL/i);
      }
      checkChart(11, 82);
      d.querySelector('#payload').value = '{"rows":1}';
      d.querySelector('#run-scenario').click();
      await tick();
      checkChart(3, 33);
      assert.equal(d.querySelectorAll('#history-body [data-history="planner"]').length, 1);
      d.querySelector('[data-scenario="cache"]').click();
      assert.equal(d.querySelector('.sql-comparison'), null);
      assert.deepEqual(errors, []);
    } finally {dom.window.close();}
  });

  test(`${language}: invalid price shows a localized summary with separate technical details`, async () => {
    const {dom, d, errors} = boot('/', language);
    try {
      d.querySelector('#invalid-preset').click();
      d.querySelector('#run-scenario').click();
      await tick();
      const summary = d.querySelector('.validation-summary').textContent;
      assert.match(summary, /REJECTED/);
      assert.match(summary, language === 'ru' ? /Цена должна быть больше нуля/ : /price.*(zero|positive|0)/i);
      assert.doesNotMatch(summary, /greater_than|ProductContract/);
      const details = d.querySelector('details.validation-details');
      assert.equal(details.open, false);
      details.querySelector('summary').click();
      assert.equal(details.open, true);
      assert.match(details.textContent, /greater_than/);
      assert.deepEqual(JSON.parse(d.querySelector('#json-output').textContent), fixtures[language].rejected);
      d.querySelector('#valid-preset').click();
      d.querySelector('#run-scenario').click();
      await tick();
      assert.match(d.querySelector('.validation-summary').textContent, /ACCEPTED/);
      assert.doesNotMatch(d.querySelector('#result-panel').textContent, /greater_than|REJECTED/);
      assert.deepEqual(errors, []);
    } finally {dom.window.close();}
  });
}

test('reloading a tab restores results for inspection and export, then clearing forgets only that history', async () => {
  const first = boot('/');
  let stored, emptyCounter;
  try {
    emptyCounter = first.d.querySelector('#session-pass').textContent;
    first.d.querySelector('#compare-sql').click();
    await tick();
    first.d.querySelector('[data-scenario="cache"]').click();
    first.d.querySelector('#run-scenario').click();
    await tick();
    stored = first.w.sessionStorage.getItem(historyKey);
    assert.ok(stored);
    assert.equal(first.w.localStorage.getItem(historyKey), null);
    assert.deepEqual(first.errors, []);
  } finally {first.dom.window.close();}

  const {dom, d, w, calls, errors} = boot('/', 'ru', win => {
    win.sessionStorage.setItem(historyKey, stored);
    win.sessionStorage.setItem('unrelated', 'keep');
  });
  try {
    assert.equal(d.querySelector('#session-history').hidden, false);
    assert.match(d.querySelector('#session-pass').textContent, /2\s*\/\s*2/);
    assert.equal(d.querySelector('#export-results').disabled, false);
    d.querySelector('#history-body [data-history="planner"]').click();
    assert.equal(new URL(w.location.href).searchParams.get('scenario'), 'planner');
    assert.match(d.querySelector('.sql-savings').textContent, /82%/);
    const planner = fixtures.ru.api['/lab/api/run/planner/'];
    assert.deepEqual(JSON.parse(d.querySelector('#json-output').textContent), planner);
    const {results} = JSON.parse(await downloadResults(w));
    assert.deepEqual(results.sort((a, b) => a.id.localeCompare(b.id)), [
      fixtures.ru.api['/lab/api/run/cache/'], planner
    ]);
    assert.ok(!calls.some(call => call.method === 'POST'));
    d.querySelector('#clear-history').click();
    assert.equal(w.sessionStorage.getItem(historyKey), null);
    assert.equal(w.sessionStorage.getItem('unrelated'), 'keep');
    assert.equal(d.querySelector('#session-pass').textContent, emptyCounter);
    assert.equal(d.querySelector('#history-body').children.length, 0);
    assert.equal(d.querySelector('#export-results').disabled, true);
    assert.equal(d.querySelector('#session-history').hidden, true);
    assert.equal(d.querySelector('.sql-comparison'), null);
    assert.deepEqual(errors, []);
  } finally {dom.window.close();}
});

test('unavailable or malformed session storage still permits a run, export and clear', async () => {
  for (const prepare of [
    w => Object.defineProperty(w, 'sessionStorage', {
      get() { throw new w.DOMException('Storage disabled', 'SecurityError'); }
    }),
    w => { w.sessionStorage.setItem(historyKey, '{invalid'); },
    w => { w.Storage.prototype.setItem = () => { throw new w.DOMException('Full', 'QuotaExceededError'); }; }
  ]) {
    const {dom, d, w, errors} = boot('/', 'en', prepare);
    try {
      d.querySelector('#run-scenario').click();
      await tick();
      assert.equal(d.querySelector('#experiment-status').textContent, 'Passed');
      assert.deepEqual(JSON.parse(await downloadResults(w)).results, [fixtures.en.api['/lab/api/run/validation/']]);
      d.querySelector('#clear-history').click();
      assert.equal(d.querySelector('#session-history').hidden, true);
      assert.deepEqual(errors, []);
    } finally {dom.window.close();}
  }
});

test('quick start copies the installation command and the complete Python example', async () => {
  const {dom, d, w, errors} = boot('/', 'en');
  try {
    const copies = [];
    w.navigator.clipboard = {writeText: async value => copies.push(value)};
    d.querySelector('[data-copy-target="quick-install"]').click();
    d.querySelector('.quick-details summary').click();
    d.querySelector('[data-copy-target="quick-python"]').click();
    await tick();
    assert.deepEqual(copies, [
      'python -m pip install django-nova',
      d.querySelector('#quick-python').textContent
    ]);
    assert.match(copies[1], /django\.setup\(\)/);
    assert.deepEqual(errors, []);
  } finally {dom.window.close();}
});

test('mobile sidebar returns focus on close and scenario selection focuses the editor', async () => {
  const {dom, d, w, errors} = boot('/', 'ru', win => { win.innerWidth = 390; });
  try {
    const menu = d.querySelector('.mobile-menu');
    const sidebar = d.querySelector('#sidebar');
    const shade = d.querySelector('#menu-shade');
    const close = d.querySelector('#close-sidebar');
    for (const dismiss of [
      () => close.click(),
      () => shade.click(),
      () => close.dispatchEvent(new w.KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))
    ]) {
      menu.click();
      assert.equal(menu.getAttribute('aria-expanded'), 'true');
      assert.equal(shade.hidden, false);
      assert.ok(sidebar.classList.contains('open'));
      assert.equal(sidebar.inert, false);
      assert.equal(d.querySelector('.app-shell').inert, true);
      assert.equal(d.activeElement, close);
      dismiss();
      assert.equal(menu.getAttribute('aria-expanded'), 'false');
      assert.equal(shade.hidden, true);
      assert.ok(!sidebar.classList.contains('open'));
      assert.equal(sidebar.inert, true);
      assert.equal(d.querySelector('.app-shell').inert, false);
      assert.equal(d.activeElement, menu);
    }
    d.querySelector('[data-scenario="cache"]').click();
    assert.equal(d.activeElement, d.querySelector('#experiment-title'));
    d.querySelector('#run-scenario').click();
    await tick();
    assert.equal(d.activeElement, d.querySelector('#result-panel'));
    assert.deepEqual(errors, []);
  } finally {dom.window.close();}
});

test('a rate limit interrupts run-all without erasing the successful run or error message', async () => {
  const {dom, d, w, errors} = boot('/', 'en');
  try {
    const button = d.querySelector('#run-all');
    const original = button.textContent;
    const message = 'Too many runs. Please wait.';
    const requests = [];
    w.fetch = async url => {
      requests.push(url);
      return url === '/lab/api/run/validation/'
        ? pytestResponse(fixtures.en.api[url])
        : pytestResponse({detail: message}, 429);
    };
    button.click();
    await tick();
    assert.equal(requests.length, 2);
    assert.equal(d.querySelector('#toast').textContent, message);
    assert.equal(d.querySelector('#result-panel').textContent, message);
    assert.equal(button.disabled, false);
    assert.equal(button.textContent, original);
    assert.deepEqual(JSON.parse(await downloadResults(w)).results, [fixtures.en.api['/lab/api/run/validation/']]);
    assert.deepEqual(errors, []);
  } finally {dom.window.close();}
});

test('history ignores malformed runs and never claims SQL savings when results differ', async () => {
  const planner = structuredClone(fixtures.en.api['/lab/api/run/planner/']);
  planner.status = 'failed';
  planner.checks = [{label: '<img src=x> mismatch', passed: false}];
  const {dom, d, w, errors} = boot('/', 'en', win => {
    win.sessionStorage.setItem(historyKey, JSON.stringify([
      null, {id: 'cache'}, {...planner, id: 'unknown'}, planner
    ]));
  });
  try {
    assert.equal(d.querySelector('#history-body').children.length, 1);
    d.querySelector('[data-history="planner"]').click();
    assert.equal(d.querySelector('.sql-savings'), null);
    assert.equal(d.querySelector('#result-panel img'), null);
    assert.match(d.querySelector('#result-panel').textContent, /<img src=x> mismatch/);
    assert.deepEqual(JSON.parse(await downloadResults(w)).results, [planner]);
    assert.deepEqual(errors, []);
  } finally {dom.window.close();}
});

test('stored planner results reopen with the measured row count and comparison resets to five', async () => {
  const first = boot('/');
  let stored;
  try {
    first.d.querySelector('[data-scenario="planner"]').click();
    first.d.querySelector('#payload').value = '{"rows":1,"unrelated":"omit-me"}';
    first.d.querySelector('#run-scenario').click();
    await tick();
    stored = first.w.sessionStorage.getItem(historyKey);
    assert.ok(stored);
    assert.ok(!stored.includes('omit-me'));
  } finally {first.dom.window.close();}

  const {dom, d, w, calls, errors} = boot('/', 'ru', win => win.sessionStorage.setItem(historyKey, stored));
  try {
    d.querySelector('[data-history="planner"]').click();
    assert.deepEqual(JSON.parse(d.querySelector('#payload').value), {rows:1});
    assert.match(d.querySelector('.sql-savings').textContent, /33%/);
    assert.deepEqual(JSON.parse(await downloadResults(w)).results, [fixtures.ru.one_row]);
    d.querySelector('#compare-sql').click();
    await tick();
    assert.deepEqual(JSON.parse(calls.find(call=>call.method==='POST').body), {rows:5});
    assert.match(d.querySelector('.sql-savings').textContent, /82%/);
    assert.deepEqual(errors, []);
  } finally {dom.window.close();}
});
