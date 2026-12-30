const $ = selector => document.querySelector(selector);
const quick = $('#quick-add-form');
const edit = $('#edit-form');
const register = $('#register-form');
const create = $('#create-form');
const listSelect = $('#shopping-list-select');
const sortSelect = $('#sort');
const types = { consumable: '消耗品', equipment: '備品・家電', wishlist: 'ほしいもの' };
const aisles = new Map([
  ['野菜', 'veg'], ['魚', 'fish'], ['肉', 'meat'], ['卵・乳製品', 'egg'],
  ['その他食品', 'bread'], ['冷凍食品', 'frozen'], ['日用品', 'daily'], ['家電・備品', 'box'],
]);
let lists = new Map();
let locations = new Map();
let inventory = [];
let purchases = [];
let editing = null;
let inventoryType = '';
let noticeTimer;
let revision = 0;
let shoppingRevision = 0;
const byName = new Intl.Collator('ja', { numeric: true });
const saving = new Set();

for (const container of [$('#quick-details'), edit.querySelector('.fields')]) {
  container.append($('#purchase-fields').content.cloneNode(true));
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const use = document.createElementNS(svg.namespaceURI, 'use');
  svg.setAttribute('aria-hidden', 'true');
  use.setAttribute('href', '/static/icons.svg#' + name);
  svg.append(use);
  return svg;
}

function link(url, label) {
  if (!url || !/^https?:\/\//i.test(url)) return null;
  const anchor = element('a', 'product-link', label || '商品ページ');
  anchor.href = url;
  anchor.target = '_blank';
  anchor.rel = 'noopener noreferrer';
  anchor.append(icon('link'));
  return anchor;
}

function notify(message, undo) {
  clearTimeout(noticeTimer);
  const notice = $('#notice');
  (document.querySelector('dialog[open]') || document.body).append(notice);
  notice.replaceChildren(message);
  if (undo) {
    const button = element('button', '', '元に戻す');
    button.onclick = () => {
      notice.hidden = true;
      undo();
    };
    notice.append(button);
  }
  notice.hidden = false;
  noticeTimer = setTimeout(() => { notice.hidden = true; }, undo ? 6000 : 3500);
}

async function request(path, method = 'GET', body) {
  const response = await fetch(path, {
    method,
    headers: body && { 'Content-Type': 'application/json' },
    body: body && JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`${method} ${path}: ${response.status}`);
  return response.json();
}

function fillSelect(select, entries, first) {
  const selected = select.value;
  select.replaceChildren(...(first ? [new Option(first, '')] : []));
  for (const [id, name] of entries) select.add(new Option(name, id));
  if (entries.has(selected)) select.value = selected;
}

function showLists() {
  fillSelect(listSelect, lists, 'すべてのリスト');
  for (const form of [quick, edit]) {
    const select = form.elements.list_id;
    const previous = select.value;
    fillSelect(select, lists);
    if (!lists.has(previous)) select.value = destination();
  }
  sortSelect.disabled = false;
  quick.querySelector('.primary').disabled = false;
}

function destination() {
  return listSelect.value || 'list_default';
}

function showDate() {
  $('#today').textContent = new Intl.DateTimeFormat('ja-JP', {
    year: 'numeric', month: 'long', day: 'numeric', weekday: 'short',
  }).format(new Date());
}

async function refresh() {
  const current = ++revision;
  const snapshot = shoppingRevision;
  $('#refresh').disabled = true;
  showDate();
  try {
    const [names, entries, items, tree, categories] = await Promise.all([
      request('/shopping-lists'), request('/shopping-checklist'), request('/items'),
      request('/locations/tree'), request('/categories'),
    ]);
    if (current !== revision) return;
    lists = new Map(names.map(list => [list.id, list.name]));
    inventory = items;
    if (snapshot === shoppingRevision) purchases = entries;
    locations = new Map();
    $('#locations').replaceChildren(...locationTree(tree));
    fillSelect(register.elements.location_id, locations, '指定なし');
    fillSelect(create.elements.parent_id, locations, 'なし（最上位）');
    fillSelect(register.elements.category_id, new Map(categories.map(c => [c.id, c.name])), '指定なし');
    showLists();
    renderShopping();
    renderInventory();
    $('#load-error').hidden = true;
  } catch (error) {
    if (current !== revision) return;
    console.error(error);
    $('#load-error').hidden = false;
    if (!lists.size) $('#count').textContent = '未接続';
  } finally {
    if (current === revision) $('#refresh').disabled = false;
  }
}

function navigate() {
  const page = ['inventory', 'register'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'shopping';
  for (const section of document.querySelectorAll('main > section')) section.hidden = section.id !== page;
  for (const anchor of document.querySelectorAll('nav a')) {
    if (anchor.hash === '#' + page) anchor.setAttribute('aria-current', 'page');
    else anchor.removeAttribute('aria-current');
  }
  document.title = $('#' + page + '-title').textContent + ' | Shopping & Inventory';
  window.scrollTo(0, 0);
}

// Shopping checklist
function purchaseRow(item) {
  const done = item.status === 'purchased';
  const row = element('li', 'purchase');
  const label = element('label', 'check');
  const checkbox = element('input');
  checkbox.type = 'checkbox';
  checkbox.checked = done;
  checkbox.disabled = saving.has(item.id);
  checkbox.setAttribute('aria-label', item.item_name);
  checkbox.onchange = () => {
    checkbox.disabled = pencil.disabled = true;
    changeStatus(item, checkbox.checked ? 'purchased' : 'pending');
  };
  label.append(checkbox);

  const info = element('div', 'info');
  const title = element('label', 'item-title');
  checkbox.id = 'item-' + item.id;
  title.htmlFor = checkbox.id;
  title.append(element('span', 'item-name', item.item_name));
  if (item.quantity !== 1) title.append(element('span', 'quantity', '× ' + item.quantity));
  info.append(title);
  const meta = element('div', 'meta');
  if (!listSelect.value && lists.size > 1 && item.list_id !== 'list_default') {
    const source = element('span', '', lists.get(item.list_id));
    source.prepend(icon('list'));
    meta.append(source);
  }
  const product = link(item.custom_url || item.default_url, item.target_store);
  if (product) meta.append(product);
  else if (item.target_store) meta.append(element('span', '', item.target_store));
  if (item.memo) meta.append(element('span', 'memo', item.memo));
  if (meta.childElementCount) info.append(meta);

  const aisle = aisles.get(item.category_name) || 'box';
  const category = element('span', 'category ' + aisle, item.category_name || '未分類');
  category.prepend(icon(aisle));
  const pencil = element('button', 'icon-button edit');
  pencil.setAttribute('aria-label', item.item_name + 'を編集');
  pencil.disabled = checkbox.disabled;
  pencil.append(icon('pencil'));
  pencil.onclick = () => openEditor(item);
  row.append(label, info, category, pencil);
  return row;
}

function renderShopping() {
  $('#list-name').textContent = listSelect.selectedOptions[0].text;
  $('#sort-name').textContent = sortSelect.selectedOptions[0].text;
  const current = purchases.filter(item => !listSelect.value || item.list_id === listSelect.value);
  const pending = current.filter(item => item.status === 'pending');
  const done = current.filter(item => item.status === 'purchased');
  const compare = {
    aisle: (a, b) => a.category_sort_order - b.category_sort_order,
    new: (a, b) => b.created_at.localeCompare(a.created_at),
    name: (a, b) => byName.compare(a.item_name, b.item_name),
    store: (a, b) => Number(!a.target_store) - Number(!b.target_store)
      || byName.compare(a.target_store || '', b.target_store || ''),
  };
  pending.sort((a, b) => compare[sortSelect.value](a, b) || compare.aisle(a, b) || compare.name(a, b));
  done.sort((a, b) => (b.purchased_at || '').localeCompare(a.purchased_at || ''));
  $('#progress').max = current.length || 1;
  $('#progress').value = done.length;
  $('#count').textContent = current.length && !pending.length ? 'すべて購入済み' : `残り ${pending.length} 品`;
  $('#no-purchases').hidden = current.length > 0;
  $('#pending').replaceChildren(...pending.map(purchaseRow));
  $('#purchased').hidden = !done.length;
  $('#done-count').textContent = done.length;
  $('#purchased ul').replaceChildren(...done.map(purchaseRow));
}

// Mutations return the saved row. Keep a slow refresh from overwriting newer changes.
function applyPurchase(saved) {
  shoppingRevision++;
  purchases = purchases.filter(item => item.id !== saved.id);
  if (saved.status !== 'skipped') purchases.unshift(saved);
  renderShopping();
}

async function changeStatus(item, status) {
  if (saving.has(item.id)) return;
  saving.add(item.id);
  if (status === 'skipped') edit.inert = true;
  let saved;
  try {
    saved = await request('/purchase-items/' + encodeURIComponent(item.id) + '/status?status=' + status, 'PATCH');
    if (status === 'skipped') {
      $('#editor').close();
      notify('買い物を見送りました', () => changeStatus(saved, item.status));
    }
    if (status === 'purchased') $('#purchased').open = true;
  } catch (error) {
    console.error(error);
    notify('購入状態を更新できませんでした。もう一度お試しください。');
  } finally {
    saving.delete(item.id);
    if (status === 'skipped') edit.inert = false;
    if (saved) applyPurchase(saved);
    else renderShopping();
  }
}

function selectList(id) {
  listSelect.value = id;
  quick.elements.list_id.value = destination();
  renderShopping();
}

function expandQuick(expanded) {
  $('#quick-details').hidden = !expanded;
  $('#options').setAttribute('aria-expanded', String(expanded));
}

listSelect.onchange = () => selectList(listSelect.value);
sortSelect.onchange = renderShopping;
$('#options').onclick = () => expandQuick($('#quick-details').hidden);
quick.elements.custom_url.oninvalid = () => expandQuick(true);
for (const button of document.querySelectorAll('[data-step]')) {
  button.onclick = () => quick.elements.quantity.stepUp(Number(button.dataset.step));
}

function openEditor(item, fromInventory = false) {
  editing = fromInventory ? { item_id: item.id } : item;
  const fields = edit.elements;
  edit.reset();
  fields.custom_name.value = fromInventory ? item.name : item.item_name;
  fields.custom_name.readOnly = Boolean(editing.item_id);
  fields.quantity.value = editing.quantity || 1;
  fields.list_id.value = editing.list_id || destination();
  fields.target_store.value = editing.target_store || '';
  fields.custom_url.value = editing.custom_url || '';
  fields.custom_url.placeholder = item.default_url || 'https://';
  fields.memo.value = editing.memo || '';
  $('#editor-title').textContent = fromInventory ? '買い物リストに追加' : '買い物の編集';
  $('#skip').hidden = fromInventory;
  edit.querySelector('.primary').textContent = fromInventory ? '追加' : '保存';
  $('#editor').showModal();
}

$('#skip').onclick = () => changeStatus(editing, 'skipped');

// Inventory and storage
function locationTree(nodes, path = []) {
  return nodes.map(node => {
    const names = [...path, node.name];
    locations.set(node.id, names.join(' › '));
    const li = element('li', '', node.name);
    if (node.description) li.title = node.description;
    if (node.children.length) {
      const children = element('ul');
      children.append(...locationTree(node.children, names));
      li.append(children);
    }
    return li;
  });
}

function inventoryRow(item) {
  const row = element('li', 'inventory-row');
  const info = element('div', 'info');
  info.append(element('strong', '', item.name));
  const spec = Object.entries(item.spec || {}).map(([key, value]) => {
    const name = { model: '型番', maker: 'メーカー' }[key] || key;
    return name + ' ' + (typeof value === 'object' ? JSON.stringify(value) : value);
  });
  info.append(element('p', '', [types[item.item_type], ...spec].join('  /  ')));
  if (item.notes) info.append(element('p', '', item.notes));
  if (item.location_id) {
    const path = element('p', 'path', locations.get(item.location_id));
    path.prepend(icon('pin'));
    info.append(path);
  }
  const product = link(item.default_url);
  if (product) info.append(product);
  const add = element('button', 'text-button', '買い物');
  add.prepend(icon('plus'));
  add.onclick = () => openEditor(item, true);
  row.append(info, add);
  return row;
}

function renderInventory() {
  const items = inventory.filter(i => !inventoryType || i.item_type === inventoryType);
  for (const button of document.querySelectorAll('[data-type]')) {
    button.setAttribute('aria-pressed', String(inventoryType === button.dataset.type));
  }
  $('#inventory-items').replaceChildren(...items.map(inventoryRow));
  $('#no-inventory').hidden = items.length > 0;
}

for (const button of document.querySelectorAll('[data-type]')) {
  button.onclick = () => {
    inventoryType = button.dataset.type;
    renderInventory();
  };
}

// Forms and dialogs
function submit(form, save) {
  form.onsubmit = async event => {
    event.preventDefault();
    if (form.inert) return;
    const fields = Object.fromEntries(new FormData(form));
    for (const key in fields) fields[key] = fields[key].trim() || null;
    if (fields.quantity) fields.quantity = Number(fields.quantity);
    const name = form.elements.namedItem('custom_name') || form.elements.namedItem('name');
    if (!name.value.trim()) {
      name.focus();
      notify('名前を入力してください。');
      return;
    }
    form.inert = true;
    try {
      await save(fields);
    } catch (error) {
      console.error(error);
      notify('保存できませんでした。入力内容と接続を確認してください。');
    } finally {
      form.inert = false;
    }
  };
}

submit(quick, async fields => {
  const saved = await request('/purchase-items', 'POST', fields);
  quick.reset();
  if (listSelect.value) listSelect.value = fields.list_id;
  quick.elements.list_id.value = destination();
  expandQuick(false);
  applyPurchase(saved);
});

submit(edit, async fields => {
  if (editing.item_id) fields.custom_name = null;
  const saved = editing.id
    ? await request('/purchase-items/' + encodeURIComponent(editing.id) + '/details', 'PUT', fields)
    : await request('/purchase-items', 'POST', { ...fields, item_id: editing.item_id });
  $('#editor').close();
  if (!editing.id) notify('「' + lists.get(fields.list_id) + '」に追加しました');
  if (listSelect.value && listSelect.value !== fields.list_id) selectList(fields.list_id);
  applyPurchase(saved);
});

submit(register, async fields => {
  let spec;
  try {
    spec = fields.spec ? JSON.parse(fields.spec) : {};
    if (!spec || typeof spec !== 'object' || Array.isArray(spec)) throw new Error();
  } catch {
    notify('その他の仕様はJSONオブジェクトで入力してください。');
    return;
  }
  const { maker, model, ...item } = fields;
  if (maker) spec.maker = maker;
  if (model) spec.model = model;
  item.spec = Object.keys(spec).length ? spec : null;
  await request('/items', 'POST', item);
  register.reset();
  inventoryType = '';
  await refresh();
  location.hash = 'inventory';
  notify('品目を登録しました');
});

function openCreator(isLocation) {
  create.reset();
  $('#creator-title').textContent = isLocation ? '保管場所を追加' : '新しいリストを作成';
  $('#name-label').textContent = isLocation ? '場所の名前' : 'リスト名';
  $('#parent-field').hidden = !isLocation;
  $('#creator').showModal();
}

$('#new-list').onclick = () => openCreator(false);
$('#new-location').onclick = () => openCreator(true);
submit(create, async ({ name, parent_id }) => {
  if ($('#parent-field').hidden) {
    const list = await request('/shopping-lists', 'POST', { name });
    lists.set(list.id, list.name);
    showLists();
    selectList(list.id);
  } else {
    await request('/locations', 'POST', { name, parent_id });
  }
  $('#creator').close();
  await refresh();
});

for (const button of document.querySelectorAll('[data-close]')) {
  button.onclick = () => button.closest('dialog').close();
}
$('#refresh').onclick = refresh;
$('#load-error button').onclick = refresh;
window.addEventListener('hashchange', navigate);
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && !document.querySelector('dialog[open]')) refresh();
});
navigate();
refresh();
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(error => console.warn(error));
}
