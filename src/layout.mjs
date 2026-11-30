// 三级布局管理：软件 → 分类 → 槽位。
// 配置里的 layout 决定面板与 CLI 怎么展示，sessions 决定谁绑在哪个槽位上。
//
// 为什么单独一层：一个软件的一个分类下可能要并行多个会话（work a、work b），
// 光靠 sessions 数组看不出「哪些槽位是空的」「顺序是什么」，所以用 layout 声明骨架。
// 槽位标识不许含短横线，因为队列文件名是 软件-类别-槽位.jsonl，用 - 分隔。
//
// 约束：
//   1. layout 里没声明的槽位不会被判为活跃，删掉的槽位不会自己复活。
//   2. 删分类前必须没有活跃会话、队列里没有待投递消息。
//   3. 删槽位只解绑会话并置停用，不删条目。

import { dirname, join } from 'node:path';
import { existsSync, readFileSync } from 'node:fs';
import { saveConfig, queueFileFor, BridgeError } from './config.mjs';

export function normSlot(v) {
  const s = String(v ?? '').trim().toLowerCase();
  return s === '' || s === 'default' ? '' : s;
}

export function layoutOf(cfg) {
  if (!cfg.layout) cfg.layout = {};
  return cfg.layout;
}

export function findCategory(cfg, software, category) {
  return (layoutOf(cfg)[software] || []).find((c) => c.category === category) || null;
}

export function ensureCategory(cfg, software, category, label) {
  const L = layoutOf(cfg);
  if (!L[software]) L[software] = [];
  let cat = L[software].find((c) => c.category === category);
  if (!cat) {
    cat = { category, label: label || `${software} ${category}`, slots: [] };
    L[software].push(cat);
  }
  if (!cat.slots) cat.slots = [];
  return cat;
}

export function ensureSlot(cfg, software, category, slot) {
  const cat = ensureCategory(cfg, software, category);
  const s = normSlot(slot);
  if (!cat.slots.some((x) => normSlot(x.slot) === s)) {
    cat.slots.push({ slot: s, label: s ? `${software} ${category} ${s}` : `${software} ${category}` });
    return true;
  }
  return false;
}

export function slotDeclared(cfg, software, category, slot) {
  const cat = findCategory(cfg, software, category);
  if (!cat) return false;
  return (cat.slots || []).some((x) => normSlot(x.slot) === normSlot(slot));
}

function defaultLabel(software, category, slot) {
  return slot ? `${software} ${category} ${slot}` : `${software} ${category}`;
}

// 会话说到底就是「哪个 alias 绑在哪个槽位」。发布包按 alias 给队列文件命名，
// 所以槽位是展示与分派层，alias 才是落地层。session.slot 显式写了就用它，
// 没写就按同分类下 sessions 数组的顺序对齐 layout 的槽位顺序。
export function sessionSlot(cfg, session) {
  if (session.slot !== undefined) return normSlot(session.slot);
  const bucket = (cfg.sessions || []).filter(
    (s) => s.software === session.software && s.category === session.category,
  );
  const idx = bucket.indexOf(session);
  const cat = findCategory(cfg, session.software, session.category);
  const slots = (cat?.slots || []).map((x) => normSlot(x.slot));
  if (slots.length && idx >= 0 && idx < slots.length) return slots[idx];
  return '';
}

// 会话是否在 layout 里被声明过。没声明的条目不该算活跃，
// 否则删掉的槽位会因为残留会话自己复活。
export function sessionDeclared(cfg, session) {
  return slotDeclared(cfg, session.software, session.category, sessionSlot(cfg, session));
}

function pendingInQueue(cfg, session) {
  let file;
  try {
    file = queueFileFor(cfg, session);
  } catch {
    return 0;
  }
  if (!existsSync(file)) return 0;
  let raw;
  try {
    raw = readFileSync(file, 'utf8');
  } catch {
    return 0;
  }
  let n = 0;
  for (const line of raw.split(/\r?\n/)) {
    if (!line.trim()) continue;
    try {
      if (JSON.parse(line).status === 'pending') n++;
    } catch {
      /* 坏行跳过 */
    }
  }
  return n;
}

function sessionsAt(cfg, software, category, slot) {
  return (cfg.sessions || []).filter(
    (s) =>
      s.software === software &&
      s.category === category &&
      sessionSlot(cfg, s) === normSlot(slot),
  );
}

function assertIdent(kind, v) {
  if (!/^[a-z0-9_]{1,20}$/i.test(v)) {
    throw new BridgeError(
      `${kind} 只能用字母、数字、下划线，最长 20 字符（不许短横线，队列文件名用 - 分隔）：${v}`,
    );
  }
}

export function runLayout(cfg, { positional, flags }) {
  const sub = positional[0] || 'show';

  if (sub === 'show') {
    const L = layoutOf(cfg);
    for (const sw of Object.keys(L)) {
      console.log(`\n[${sw}]`);
      for (const cat of L[sw]) {
        console.log(`  ${cat.category}${cat.label ? '  (' + cat.label + ')' : ''}`);
        for (const sl of cat.slots || []) {
          const slot = normSlot(sl.slot);
          const bound = sessionsAt(cfg, sw, cat.category, slot);
          const on = bound.find((s) => s.enabled !== false);
          const state = on ? `启用 ${on.alias} (${on.id})` : bound.length ? `${bound.length} 个已停用` : '未绑定会话';
          console.log(`    ${(sl.label || defaultLabel(sw, cat.category, slot)).padEnd(20)} [${slot || '默认'}]  ${state}`);
        }
      }
    }
    return 0;
  }

  const sw = String(flags.get('software') || positional[1] || '');
  const category = String(flags.get('category') || positional[2] || '');
  if (!sw) throw new BridgeError('需要 --software <id>', '先运行 postgull layout show 看现有结构。');
  if (!cfg.software.some((s) => s.id === sw)) {
    throw new BridgeError(`没有这个软件：${sw}`, `可用：${cfg.software.map((s) => s.id).join(', ')}`);
  }
  if (category) assertIdent('分类', category);
  // archived 是删除分类时的回收站，用户不能再建同名分类，否则撞名分不清。
  if (category === 'archived' && sub !== 'show') {
    throw new BridgeError('archived 是删除分类时的回收站，不能作为自定义分类名');
  }

  if (sub === 'add-category') {
    if (findCategory(cfg, sw, category)) throw new BridgeError(`${sw} 下已有分类 ${category}`);
    const label = flags.get('label') ? String(flags.get('label')) : undefined;
    const cat = ensureCategory(cfg, sw, category, label);
    ensureSlot(cfg, sw, category, '');
    saveConfig(cfg, cfg.__file);
    console.log(`已在 ${sw} 下新增分类 ${category}（含默认槽位，共 ${cat.slots.length} 个槽位）`);
    return 0;
  }

  if (sub === 'del-category') {
    const cat = findCategory(cfg, sw, category);
    if (!cat) throw new BridgeError(`没有分类 ${sw}/${category}`);
    const active = sessionsAt2(cfg, sw, category).filter((s) => s.enabled !== false);
    if (active.length) {
      throw new BridgeError(
        `不能删：${sw}/${category} 下还有 ${active.length} 个启用的会话（${active.map((s) => s.alias).join(', ')}）`,
        '先 postgull session off --alias <别名> 停用，或把会话迁到别的分类。',
      );
    }
    const blocked = [];
    for (const sl of cat.slots || []) {
      for (const s of sessionsAt(cfg, sw, category, normSlot(sl.slot))) {
        const n = pendingInQueue(cfg, s);
        if (n > 0) blocked.push(`${s.alias} 有 ${n} 条待投递`);
      }
    }
    if (blocked.length) {
      throw new BridgeError(`不能删：${sw}/${category} 队列里还有待投递消息`, blocked.join('；') + '。先 flush。');
    }
    cfg.layout[sw] = cfg.layout[sw].filter((c) => c.category !== category);
    // 历史会话不能带着被删的分类留着，否则 list 会把它重新拉出来。
    let moved = 0;
    for (const s of cfg.sessions || []) {
      if (s.software === sw && s.category === category) {
        s.category = 'archived';
        s.enabled = false;
        moved++;
      }
    }
    saveConfig(cfg, cfg.__file);
    console.log(`已删除分类 ${sw}/${category}。${moved} 个会话改归 archived 并停用，条目保留。`);
    return 0;
  }

  if (sub === 'rename-category') {
    const cat = findCategory(cfg, sw, category);
    if (!cat) throw new BridgeError(`没有分类 ${sw}/${category}`);
    const label = String(flags.get('label') || positional[3] || '');
    if (!label) throw new BridgeError('需要新名称：--label <名称>');
    cat.label = label;
    saveConfig(cfg, cfg.__file);
    console.log(`分类 ${sw}/${category} 显示名改为 ${label}`);
    return 0;
  }

  const slot = normSlot(flags.get('slot') ?? positional[3] ?? '');
  const cat = findCategory(cfg, sw, category);

  if (sub === 'add-slot') {
    if (!cat) throw new BridgeError(`没有分类 ${sw}/${category}`, '先 layout add-category。');
    if (!slot) throw new BridgeError('新增槽位必须给标识：--slot a');
    assertIdent('槽位', slot);
    if (cat.slots.some((x) => normSlot(x.slot) === slot)) {
      throw new BridgeError(`${sw}/${category} 已有槽位 ${slot}`);
    }
    const label = flags.get('label') ? String(flags.get('label')) : defaultLabel(sw, category, slot);
    cat.slots.push({ slot, label });
    saveConfig(cfg, cfg.__file);
    console.log(`已在 ${sw}/${category} 下新增槽位 ${slot}（${label}）`);
    return 0;
  }

  if (sub === 'del-slot') {
    if (!cat) throw new BridgeError(`没有分类 ${sw}/${category}`);
    const bound = sessionsAt(cfg, sw, category, slot).filter((s) => s.enabled !== false);
    if (bound.length) {
      throw new BridgeError(
        `不能删：槽位 ${slot || '默认'} 上有启用会话 ${bound.map((s) => s.alias).join(', ')}`,
        '先 session off --alias <别名>。',
      );
    }
    const blocked = [];
    for (const s of sessionsAt(cfg, sw, category, slot)) {
      const n = pendingInQueue(cfg, s);
      if (n > 0) blocked.push(`${s.alias} 有 ${n} 条待投递`);
    }
    if (blocked.length) {
      throw new BridgeError(`不能删：槽位队列里还有待投递消息`, blocked.join('；') + '。先 flush。');
    }
    cat.slots = (cat.slots || []).filter((x) => normSlot(x.slot) !== slot);
    let unbound = 0;
    for (const s of sessionsAt(cfg, sw, category, slot)) {
      s.enabled = false;
      delete s.slot;
      unbound++;
    }
    saveConfig(cfg, cfg.__file);
    console.log(`已删除槽位 ${slot || '默认'}。${unbound} 个会话已解绑并停用，条目保留。`);
    return 0;
  }

  if (sub === 'rename-slot') {
    if (!cat) throw new BridgeError(`没有分类 ${sw}/${category}`);
    const sl = (cat.slots || []).find((x) => normSlot(x.slot) === slot);
    if (!sl) throw new BridgeError(`没有槽位 ${sw}/${category}/${slot || '默认'}`);
    const label = String(flags.get('label') || positional[4] || '');
    if (!label) throw new BridgeError('需要新名称：--label <名称>');
    sl.label = label;
    saveConfig(cfg, cfg.__file);
    console.log(`槽位 ${slot || '默认'} 显示名改为 ${label}`);
    return 0;
  }

  if (sub === 'set-count') {
    if (!cat) throw new BridgeError(`没有分类 ${sw}/${category}`);
    const n = Number(flags.get('count') ?? positional[3]);
    if (!Number.isInteger(n) || n < 1 || n > 26) throw new BridgeError('数量必须是 1 到 26 的整数');
    // 保留已有命名槽位（含自定义名），不够按字母补，多了从尾部删。
    // 之前按字母重建会把自定义槽位吞掉。
    const cur = (cat.slots || []).filter((x) => normSlot(x.slot) !== '');
    const keep = cur.slice(0, n);
    const removed = cur.slice(n);
    const used = new Set(keep.map((x) => normSlot(x.slot)));
    for (const L of 'abcdefghijklmnopqrstuvwxyz') {
      if (keep.length >= n) break;
      if (used.has(L)) continue;
      keep.push({ slot: L, label: defaultLabel(sw, category, L) });
      used.add(L);
    }
    const blocked = [];
    for (const rm of removed) {
      const sl = normSlot(rm.slot);
      const act = sessionsAt(cfg, sw, category, sl).filter((s) => s.enabled !== false);
      if (act.length) blocked.push(`${sl} 有启用会话 ${act.map((s) => s.alias).join(',')}`);
      for (const s of sessionsAt(cfg, sw, category, sl)) {
        const p = pendingInQueue(cfg, s);
        if (p > 0) blocked.push(`${sl} 有 ${p} 条待投递`);
      }
    }
    if (blocked.length) {
      throw new BridgeError(`不能减到 ${n} 个`, blocked.join('；') + '。先停用或 flush。');
    }
    cat.slots = keep;
    for (const rm of removed) {
      for (const s of sessionsAt(cfg, sw, category, normSlot(rm.slot))) {
        s.enabled = false;
        delete s.slot;
      }
    }
    saveConfig(cfg, cfg.__file);
    console.log(
      `${sw}/${category} 槽位数量设为 ${n}：${keep.map((x) => normSlot(x.slot)).join(', ')}` +
        (removed.length ? `，移除 ${removed.map((x) => normSlot(x.slot)).join(', ')}` : ''),
    );
    return 0;
  }

  throw new BridgeError(`未知 layout 子命令：${sub}`, '可用：show / add-category / del-category / rename-category / add-slot / del-slot / rename-slot / set-count');
}

// 某分类下所有会话，不看槽位。
function sessionsAt2(cfg, sw, category) {
  return (cfg.sessions || []).filter((s) => s.software === sw && s.category === category);
}
