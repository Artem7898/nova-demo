'use strict';
(() => {
  const gettext = window.gettext || (message => message);
  const format = (message, values) => message.replace(/\{(\w+)\}/g, (_, key) => String(values[key]));
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const csrf = () => $('[name=csrfmiddlewaretoken]')?.value || '';
  const escape = value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
  const icon = name => `<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;
  $('.language-switcher')?.addEventListener('submit', e => { e.currentTarget.elements.next.value = location.pathname + location.search + location.hash; });
  let toastTimer;
  function toast(message) { const node = $('#toast'); node.textContent = message; node.classList.add('visible'); clearTimeout(toastTimer); toastTimer = setTimeout(() => node.classList.remove('visible'), 4500); }
  async function request(url, options = {}) {
    const response = await fetch(url, {...options, headers: {'X-CSRFToken': csrf(), 'Content-Type':'application/json', ...options.headers}});
    const type = response.headers.get('content-type') || '';
    const data = type.includes('application/json') ? await response.json() : {detail: format(gettext('HTTP {status}: сервер вернул неожиданный ответ.'), {status: response.status})};
    if (!response.ok) { const error = new Error(data.detail || JSON.stringify(data, null, 2)); error.status = response.status; error.data = data; throw error; }
    return data;
  }
  async function copy(value) { try { await navigator.clipboard.writeText(value); toast(gettext('Скопировано')); } catch { toast(gettext('Браузер не разрешил копирование. Выделите текст вручную.')); } }
  $$('[data-copy-target]').forEach(button => button.addEventListener('click', () => {
    const snippet = document.getElementById(button.dataset.copyTarget);
    if (snippet) copy(snippet.textContent);
  }));
  const menu = $('.mobile-menu');
  if (menu) {
    const sidebar = $('#sidebar');
    const mobile = window.matchMedia?.('(max-width: 700px)');
    function showMenu(open, moveFocus = true) {
      menu.setAttribute('aria-expanded', String(open));
      sidebar.classList.toggle('open', open);
      sidebar.inert = !open && (mobile?.matches ?? window.innerWidth <= 700);
      $('.app-shell').inert = open;
      $('#menu-shade').hidden = !open;
      if (moveFocus) (open ? $('#close-sidebar') : menu).focus();
    }
    menu.addEventListener('click', () => showMenu(true));
    $('#close-sidebar').addEventListener('click', () => showMenu(false));
    $('#menu-shade').addEventListener('click', () => showMenu(false));
    sidebar.addEventListener('click', event => {
      if (event.target.closest('a') && sidebar.classList.contains('open')) showMenu(false);
    });
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && sidebar.classList.contains('open')) showMenu(false);
    });
    mobile?.addEventListener?.('change', () => showMenu(false, false));
    showMenu(false, false);
  }
  let health;
  async function loadHealth() {
    try { health = await request('/lab/api/health/'); renderHealth(); return health; }
    catch (e) { if ($('#remote-status')) $('#remote-status').textContent = gettext('Нет ответа'); toast(e.message); }
  }
  function renderHealth() {
    const remote = ['redis','memcached'].filter(n => health.services[n].status === 'ready').length;
    if ($('#remote-status')) $('#remote-status').innerHTML = `${remote} / 2 <small>${remote ? gettext('подключены') : gettext('не подключены')}</small>`;
    if ($('#service-grid')) $('#service-grid').innerHTML = Object.entries(health.services).map(([id, service]) => {
      const ready = service.status === 'ready'; const label = ready ? gettext('Подключено') : service.status === 'not_configured' ? gettext('Не настроено') : gettext('Недоступно');
      return `<article class="service-card">${icon(id === 'memory' ? 'bolt' : 'db')}<h3>${escape(service.label)}</h3><span class="status-chip ${ready ? 'success' : 'warning'}">${label}</span><p>${id === 'memory' ? gettext('В пределах процесса') : id === 'database' ? gettext('Основная база демо') : gettext('Реальная интеграционная проверка')}</p></article>`;
    }).join('');
  }
  $('#refresh-health')?.addEventListener('click', loadHealth);
  if (['lab','integrations'].includes(document.body.dataset.page)) loadHealth();
  if ($('#scenario-data')) {
    const scenarios = JSON.parse($('#scenario-data').textContent);
    const results = new Map(); let busy = false; let group = 'all';
    let selected = scenarios.find(s => s.id === new URLSearchParams(location.search).get('scenario')) || scenarios[0];
    const labels = {passed:gettext('Пройдено'), failed:gettext('Ошибка'), skipped:gettext('Не выполнено'), running:gettext('Выполняется')};
    const classes = {passed:'success', failed:'failed', skipped:'warning', running:'running'};
    const icons = {basics:'shield',performance:'bolt',consistency:'db',execution:'code',adapters:'box',observability:'grid',infrastructure:'plug'};
    const byId = new Map(scenarios.map(s => [s.id, s]));
    const storageKey = 'nova-demo:history:v1';
    const lastInputs = new Map();
    // Only keep editable fields. The original response is exported unchanged.
    function rememberInput(id, input) {
      if (!input || typeof input !== 'object' || !['planner', 'validation'].includes(id)) return;
      const keys = Object.keys(byId.get(id).payload);
      lastInputs.set(id, Object.fromEntries(keys.filter(key => Object.hasOwn(input, key)).map(key => [key, input[key]])));
    }
    const emptyCounter = $('#session-pass').innerHTML;
    const runAllLabel = $('#run-all').innerHTML;
    const historyNote = $('#history-note').textContent;
    function validRun(r) {
      const measured = value => Number.isFinite(value) && value >= 0;
      return byId.has(r?.id) && ['passed', 'failed', 'skipped'].includes(r.status) &&
        measured(r.duration_ms) && Array.isArray(r.checks) && Array.isArray(r.steps) &&
        r.checks.every(c => typeof c?.label === 'string' && typeof c.passed === 'boolean') &&
        r.steps.every(step => typeof step?.label === 'string' && measured(step.duration_ms) &&
          Number.isSafeInteger(step.sql_count) && step.sql_count >= 0) &&
        r.output && typeof r.output === 'object' && !Array.isArray(r.output);
    }
    function restoreHistory() {
      try {
        const saved = JSON.parse(sessionStorage.getItem(storageKey) || '[]');
        if (Array.isArray(saved) && saved.length <= scenarios.length) {
          for (const entry of saved) {
            if (!validRun(entry)) continue;
            const {lastInput, ...result} = entry;
            results.set(result.id, result);
            rememberInput(result.id, lastInput);
          }
        }
      } catch {
        // A corrupt entry or a blocked storage API must not disable the lab.
      }
    }
    function saveHistory() {
      try {
        if (results.size) sessionStorage.setItem(storageKey, JSON.stringify(
          [...results.values()].map(result => ({...result, lastInput: lastInputs.get(result.id)}))
        ));
        else sessionStorage.removeItem(storageKey);
        $('#history-note').textContent = historyNote;
      } catch {
        $('#history-note').textContent = gettext('История доступна до перезагрузки страницы.');
      }
    }
    function reveal(node) {
      const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      node.focus({preventScroll: true});
      node.scrollIntoView?.({behavior: reduced ? 'instant' : 'smooth', block: 'start'});
    }
    function list() {
      const term = $('#scenario-search').value.toLowerCase();
      const filtered = scenarios.filter(s => `${s.title} ${s.group} ${s.description}`.toLowerCase().includes(term) && (group === 'all' || group === s.group_id || group === 'more' && !['basics','performance'].includes(s.group_id)));
      $('#scenario-list').innerHTML = filtered.length ? filtered.map(s => `<button class="scenario-card ${s.id===selected.id ? 'selected' : ''}" data-scenario="${s.id}" aria-pressed="${s.id===selected.id}"><span class="scenario-icon">${icon(icons[s.group_id] || 'code')}</span><span><span class="scenario-title">${escape(s.title)}</span><span class="scenario-subtitle">${escape(s.group)}${s.mode==='experimental' ? gettext(' · Эксперимент') : s.mode==='preview' ? ' · Preview' : s.requirement ? gettext(' · Нужен сервис') : ' · Live'}</span></span>${results.has(s.id) ? `<span class="card-check">${results.get(s.id).status==='passed' ? '✓' : results.get(s.id).status==='skipped' ? '—' : '!'}</span>` : icon('arrow').replace('<svg ', '<svg class="card-arrow" ')}</button>`).join('') : `<p class="no-results">${escape(gettext('Сценарии не найдены. Попробуйте другой запрос.'))}</p>`;
      $$('[data-scenario]').forEach(button => button.addEventListener('click', () => {
        if (busy) return;
        select(byId.get(button.dataset.scenario));
        if (window.innerWidth <= 980) reveal($('#experiment-title'));
      }));
    }
    function tab(name) { $$('.output-tab').forEach(n => {n.classList.toggle('active',n.dataset.tab===name);n.setAttribute('aria-selected',String(n.dataset.tab===name));}); ['result','code','json'].forEach(t => $(`#${t}-panel`).hidden = t!==name); }
    $$('.output-tab').forEach(n => n.addEventListener('click', () => tab(n.dataset.tab)));
    function select(s, {initial = false, defaults = false} = {}) {
      selected = s; $('#experiment-title').textContent = s.title; $('#experiment-group').textContent = s.group.toUpperCase();
      $('#experiment-description').textContent = s.description;
      $('#payload').value = JSON.stringify(defaults ? s.payload : lastInputs.get(s.id) ?? s.payload, null, 2);
      $('#payload').readOnly = !['validation','planner'].includes(s.id);
      $('#preset-actions').hidden = s.id!=='validation';
      $('#input-hint').textContent = ['validation','planner'].includes(s.id) ? gettext('Редактируйте JSON. Произвольный Python-код не принимается.') : gettext('У сценария фиксированные входные данные для воспроизводимой проверки.');
      $('#code-output').textContent = s.code.replaceAll('\\n','\n');
      const url = new URL(location.href);
      url.searchParams.set('scenario', s.id);
      if (!initial) url.hash = '';
      history.replaceState(null, '', url);
      showResult(results.get(s.id)); list();
    }
    function sqlComparison(result) {
      if (result.id !== 'planner' || result.steps.length !== 2) return '';
      const [before, after] = result.steps.map(step => step.sql_count);
      const scale = Math.max(before, after, 1);
      const bar = (series, label, count) => `
        <div class="sql-bar" data-series="${series}">
          <span>${escape(label)}</span><strong>${count} SQL</strong>
          <span class="sql-track" aria-hidden="true"><span style="width:${100 * count / scale}%"></span></span>
        </div>`;
      // The planner first checks that the projections match, then checks the query count.
      const savings = result.status === 'passed' && result.checks[0]?.passed && before > after ?
        format(gettext('На {percent}% меньше SQL-запросов'), {percent: Math.round(100 * (before - after) / before)}) : '';
      return `<div class="sql-comparison">
        ${bar('before', gettext('Без плана'), before)}
        ${bar('after', gettext('С планом Nova'), after)}
        ${savings ? `<p class="sql-savings">${escape(savings)}</p>` : ''}
      </div>`;
    }
    function validationSummary(result) {
      const {outcome, details} = result.output;
      if (result.id !== 'validation' || !['rejected', 'accepted'].includes(outcome)) return '';
      const accepted = outcome === 'accepted';
      const title = accepted ? gettext('ACCEPTED · Модель прошла валидацию') :
        gettext('REJECTED · Невалидная запись заблокирована');
      const notes = [];
      if (accepted) notes.push(gettext('Товар прошёл проверку. После записи тестовый товар удалён.'));
      else {
        notes.push(gettext('Данные отклонены. В базу ничего не записано.'));
        if (details?.price) notes.push(details.price === 'greater_than' ?
          gettext('Цена должна быть больше нуля.') :
          gettext('Укажите цену от 0,01 до 1 000 000 с точностью до двух знаков после запятой.'));
        if (details?.name) notes.push(gettext('Название должно содержать от 2 до 200 символов.'));
      }
      return `<div class="validation-summary"><strong>${escape(title)}</strong>
        <p>${escape(notes.join(' '))}</p></div>
        <details class="validation-details"><summary>${escape(gettext('Подробности валидации'))}</summary>
        <pre>${escape(JSON.stringify(result.output, null, 2))}</pre></details>`;
    }
    function showResult(result) {
      const status = $('#experiment-status'); status.className = `status-chip ${result ? classes[result.status] : 'neutral'}`; status.textContent = result ? labels[result.status] : gettext('Не запущен');
      $('#check-count').textContent = result?.checks.length ? result.checks.length : '';
      $('#run-time').textContent = result ? `${result.duration_ms.toFixed(1)} ms` : '—';
      $('#json-output').textContent = result ? JSON.stringify(result, null, 2) : gettext('// Запустите сценарий, чтобы получить ответ.');
      if (!result) { $('#result-panel').innerHTML = `<div class="empty-output"><span class="terminal-glyph">&gt;_</span><strong>${escape(gettext('Всё готово к первому запуску'))}</strong><p>${escape(gettext('Здесь появятся проверки, SQL-счётчики'))}<br>${escape(gettext('и фактический ответ Django Nova.'))}</p></div>`; return; }
      const validation = validationSummary(result);
      const sqlTotal = result.id === 'planner' ? '' :
        `<span>${escape(gettext('SQL в шагах'))}<strong>${result.steps.reduce((sum, step) => sum + step.sql_count, 0)}</strong></span>`;
      $('#result-panel').innerHTML = `<div class="result-summary"><span>${escape(gettext('Время запуска'))}<strong>${result.duration_ms.toFixed(1)} <small>ms</small></strong></span>${sqlTotal}<span>${escape(gettext('Проверки'))}<strong>${result.checks.filter(c=>c.passed).length}/${result.checks.length}</strong></span></div>` +
        sqlComparison(result) + validation +
        result.checks.map(c=>`<div class="check-line ${c.passed?'':'fail'}"><span class="check-symbol">${c.passed?'✓':'×'}</span><span>${escape(c.label)}</span></div>`).join('') +
        (!validation && typeof result.output.message === 'string' ? `<div class="result-message">${escape(result.output.message)}</div>` : '') +
        (result.steps.length ? `<div class="step-list">${result.steps.map(s=>`<div class="step-line"><span>${escape(s.label)}</span><strong>${s.sql_count} SQL · ${s.duration_ms.toFixed(2)} ms</strong></div>`).join('')}</div>` : '') +
        (typeof result.output.sql_note === 'string' ? `<div class="result-outcome">${escape(result.output.sql_note)}</div>` : '') +
        (selected.mode!=='live' ? `<div class="result-outcome">${escape(gettext('Preview / эксперимент. Подробные границы — во вкладке JSON.'))}</div>` : '');
    }
    function updateHistory() {
      $('#session-history').hidden = results.size===0; $('#export-results').disabled = results.size===0;
      const passed = [...results.values()].filter(r=>r.status==='passed').length;
      $('#session-pass').innerHTML = !results.size ? emptyCounter : `${passed} / ${results.size} <small>${escape(gettext('сценариев пройдено'))}</small>`;
      $('#history-body').innerHTML = [...results.entries()].map(([id,r])=>`<tr><td><a data-history="${id}" href="/?scenario=${encodeURIComponent(id)}#result-panel">${escape(byId.get(id).title)}</a></td><td><span class="status-chip ${classes[r.status]}">${labels[r.status]}</span></td><td>${r.checks.filter(c=>c.passed).length}/${r.checks.length}</td><td>${r.duration_ms.toFixed(1)} ms</td></tr>`).join('');
    }
    $('#history-body').addEventListener('click', e => {
      const link = e.target.closest('[data-history]');
      if (!link || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      if (busy) return;
      select(byId.get(link.dataset.history));
      tab('result');
      reveal($('#result-panel'));
    });
    $('#clear-history').addEventListener('click', () => {
      results.clear();
      lastInputs.clear();
      saveHistory();
      updateHistory();
      select(selected);
      reveal($('#scenario-search'));
    });
    $('#back-to-scenarios').addEventListener('click', e => {
      e.preventDefault();
      reveal($('#scenario-search'));
    });
    $$('[data-example]').forEach(link => link.addEventListener('click', e => {
      e.preventDefault();
      if (busy) return;
      select(byId.get(link.dataset.example));
      tab('result');
      reveal($('#experiment-title'));
    }));
    function setBusy(value) {
      busy = value;
      $$('#run-scenario, #run-all, #payload, #compare-sql, #clear-history, #preset-actions button')
        .forEach(node => { node.disabled = value; });
      $('#run-scenario span').textContent = value ? gettext('Выполняется…') : gettext('Запустить сценарий');
    }
    async function execute(s, payload) {
      $('#experiment-status').className = 'status-chip running';
      $('#experiment-status').textContent = gettext('Выполняется');
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 45000);
      try {
        const r = await request(`/lab/api/run/${s.id}/`, {
          method: 'POST', body: JSON.stringify(payload), signal: controller.signal
        });
        if (!validRun(r) || r.id !== s.id) throw new Error(gettext('Сервер вернул некорректный результат.'));
        rememberInput(s.id, payload);
        results.set(s.id, r);
        saveHistory();
        showResult(r);
        updateHistory();
        list();
        return r;
      } catch (error) {
        const message = error.name === 'AbortError' ?
          gettext('Сервер не ответил за 45 секунд. Запуск мог продолжиться; проверьте журнал.') : error.message;
        showResult();
        $('#experiment-status').className = 'status-chip failed';
        $('#experiment-status').textContent = labels.failed;
        $('#result-panel').textContent = message;
        throw new Error(message);
      } finally {
        clearTimeout(timer);
      }
    }
    async function runCurrent(scroll = false) {
      if (busy) return;
      let payload;
      try {
        payload = JSON.parse($('#payload').value);
        if (!payload || Array.isArray(payload) || typeof payload !== 'object') throw new Error();
      } catch {
        toast(gettext('Введите корректный JSON-объект.'));
        return;
      }
      setBusy(true);
      tab('result');
      try {
        await execute(selected, payload);
      } catch (error) {
        toast(error.message);
      } finally {
        setBusy(false);
        if (scroll || window.innerWidth <= 980) reveal($('#result-panel'));
      }
    }
    $('#run-scenario').addEventListener('click', () => runCurrent());
    $('#compare-sql').addEventListener('click', e => {
      e.preventDefault();
      if (busy) return;
      select(byId.get('planner'), {defaults: true});
      runCurrent(true);
    });
    $('#run-all').addEventListener('click', async () => {
      if (busy) return;
      setBusy(true);
      tab('result');
      let count = 0;
      let failed = 0;
      try {
        for (const s of scenarios) {
          select(s, {defaults: true});
          const progress = format(gettext('Проверка {current} / {total}'), {current: ++count, total: scenarios.length});
          $('#run-all').innerHTML = `${icon('refresh')} ${escape(progress)}`;
          const result = await execute(s, s.payload);
          if (result.status === 'failed') failed++;
        }
        toast(failed ? format(gettext('Не прошли проверку: {count}. Откройте результаты сеанса.'), {count: failed}) :
          gettext('Результаты запусков доступны ниже и в JSON.'));
      } catch (error) {
        toast(error.message);
      } finally {
        setBusy(false);
        $('#run-all').innerHTML = runAllLabel;
        reveal(results.size ? $('#session-history') : $('#result-panel'));
      }
    });
    $('#valid-preset').addEventListener('click',()=>{$('#payload').value=JSON.stringify({name:'Studio Headphones',price:'129.00'},null,2);});
    $('#invalid-preset').addEventListener('click',()=>{$('#payload').value=JSON.stringify({name:'Studio Headphones',price:'-10.00'},null,2);});
    $('#scenario-search').addEventListener('input',list);
    $$('.filter').forEach(n=>n.addEventListener('click',()=>{group=n.dataset.group;$$('.filter').forEach(t=>t.classList.toggle('active',t===n));list();}));
    $('.copy-output').addEventListener('click',()=>{const active=$('.output-tab.active').dataset.tab;copy(active==='code'?$('#code-output').textContent:JSON.stringify(results.get(selected.id)||{},null,2));});
    $('#export-results').addEventListener('click',()=>{const blob=new Blob([JSON.stringify({exported_at:new Date().toISOString(),results:[...results.values()]},null,2)],{type:'application/json'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='nova-demo-results.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
    document.addEventListener('keydown',e=>{if($('#pytest-dialog')?.open)return;if((e.ctrlKey||e.metaKey)&&e.key==='Enter'){e.preventDefault();runCurrent();}if(e.key==='/'&&!e.target.matches('input,textarea')){e.preventDefault();$('#scenario-search').focus();}});
    restoreHistory();
    updateHistory();
    select(selected, {initial: true});
  }
  if ($('#pytest-dialog')) {
    const dialog = $('#pytest-dialog');
    const status = $('#pytest-status');
    const duration = $('#pytest-duration');
    const output = $('#pytest-output');
    const failures = $('#pytest-failures');
    const copyButton = $('#pytest-copy');
    const copyStatus = $('#pytest-copy-status');
    const again = $('#pytest-again');
    const seconds = new Intl.NumberFormat(document.documentElement.lang, {
      style: 'unit', unit: 'second', minimumFractionDigits: 2, maximumFractionDigits: 2
    });
    let running = false;
    let unread = false;
    function render(result) {
      const pending = result.status === 'running';
      const passed = result.status === 'passed';
      status.className = 'status-chip ' + (pending ? 'running' : passed ? 'success' : 'failed');
      status.textContent = pending ? gettext('Выполняется') : passed ? gettext('Пройдено') :
        result.status === 'timeout' ? gettext('Время ожидания истекло') : gettext('Ошибка');
      duration.textContent = result.duration == null ? '—' : seconds.format(result.duration);
      for (const name of ['passed', 'failed', 'skipped', 'errors']) {
        $('#pytest-' + name).textContent = result[name] ?? '—';
      }
      failures.replaceChildren();
      for (const failure of result.failures || []) {
        const item = document.createElement('li');
        const name = document.createElement('strong');
        name.textContent = failure.name;
        item.append(name, '\n', failure.reason);
        failures.append(item);
      }
      $('#pytest-problems').hidden = !failures.children.length;
      output.setAttribute('aria-busy', String(pending));
      output.textContent = pending ? gettext('Выполняется…') : result.output || status.textContent;
      output.scrollTop = 0;
      $('#pytest-truncated').hidden = !result.truncated;
      copyButton.disabled = !result.output;
      copyStatus.textContent = '';
      again.disabled = pending;
    }
    async function runTests() {
      if (running) return;
      running = true;
      render({status: 'running'});
      const controller = new AbortController();
      const deadline = setTimeout(() => controller.abort(), 90000);
      const start = performance.now();
      const clock = setInterval(() => {
        duration.textContent = seconds.format((performance.now() - start) / 1000);
      }, 250);
      try {
        const options = {signal: controller.signal, cache: 'no-store'};
        let result = await request('/lab/api/pytest/', {...options, method: 'POST'});
        const url = '/lab/api/pytest/' + encodeURIComponent(result.id) + '/';
        while (result.status === 'running') {
          await new Promise(resolve => setTimeout(resolve, 800));
          result = await request(url, options);
        }
        render(result);
      } catch (error) {
        const messages = {
          403: gettext('Запуск тестов запрещён.'),
          409: gettext('Тесты уже запущены. Попробуйте позже.'),
          429: gettext('Слишком много запусков. Повторите через минуту.')
        };
        render({
          status: controller.signal.aborted ? 'timeout' : 'error',
          output: messages[error.status] || gettext('Не удалось получить результат тестов.')
        });
      } finally {
        clearInterval(clock);
        clearTimeout(deadline);
        running = false;
        unread = !dialog.open;
      }
    }
    $('#run-pytest').addEventListener('click', () => {
      dialog.showModal();
      // Dismissing the dialog leaves the server job running. Keep its first unread result.
      if (!unread) runTests();
      unread = false;
    });
    $('#pytest-close').addEventListener('click', () => dialog.close());
    again.addEventListener('click', () => {
      $('#pytest-close').focus();
      dialog.scrollTop = 0;
      runTests();
    });
    copyButton.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(output.textContent);
        copyStatus.textContent = gettext('Скопировано');
      } catch {
        copyStatus.textContent = gettext('Браузер не разрешил копирование. Выделите текст вручную.');
        output.focus();
        window.getSelection().selectAllChildren(output);
      }
    });
  }
  if ($('#product-dialog')) {
    const dialog=$('#product-dialog');const form=$('#product-form');
    function errors(data){$('#form-errors').textContent=typeof data==='string'?data:JSON.stringify(data,null,2);$('#form-errors').hidden=false;}
    function open(product) {form.reset();$('#form-errors').hidden=true;form.elements.id.value=product?.id||'';$('#dialog-title').textContent=product?gettext('Изменить товар'):gettext('Новый товар');$('#delete-product').hidden=!product;if(product){form.elements.name.value=product.name;form.elements.price.value=product.price;form.elements.category.value=product.category;form.elements.is_active.checked=product.is_active;}dialog.showModal();}
    $('#new-product').addEventListener('click',()=>open());$$('.close-dialog').forEach(n=>n.addEventListener('click',()=>dialog.close()));
    $$('.edit-product').forEach(n=>n.addEventListener('click',async()=>{try{open(await request(`/api/products/${n.dataset.id}/`));}catch(e){toast(e.message);}}));
    form.addEventListener('submit',async e=>{e.preventDefault();const id=form.elements.id.value;const button=$('[type=submit]',form);button.disabled=true;$('#form-errors').hidden=true;try{await request(`/api/products/${id?`${id}/`:''}`,{method:id?'PATCH':'POST',body:JSON.stringify({name:form.elements.name.value,price:form.elements.price.value,category:Number(form.elements.category.value),is_active:form.elements.is_active.checked})});location.reload();}catch(error){errors(error.data||error.message);}finally{button.disabled=false;}});
    $('#delete-product').addEventListener('click',async e=>{if(!confirm(gettext('Удалить этот товар из вашей песочницы?')))return;e.currentTarget.disabled=true;try{await request(`/api/products/${form.elements.id.value}/`,{method:'DELETE'});location.reload();}catch(error){errors(error.data||error.message);e.currentTarget.disabled=false;}});
  }
  if ($('#schema-model')) {
    async function loadSchema(){try{const result=await request(`/lab/api/schema/${$('#schema-model').value}/`);$('#schema-json').textContent=JSON.stringify(result.schema,null,2);$('#model-fields').innerHTML=result.fields.map(f=>`<div class="field-row"><strong>${escape(f.name)}${f.primary_key?' · PK':''}</strong><span>${escape(f.type)}${f.nullable?' ?':''}</span></div>`).join('');}catch(e){$('#schema-json').textContent=e.message;}}
    $('#schema-model').addEventListener('change',loadSchema);$('#copy-schema').addEventListener('click',()=>copy($('#schema-json').textContent));loadSchema();
  }
})();
