// 年末年始ページ「みんなの声」：コメントを受け取り、表にためて、ページに返す（Google Apps Script）
// 消したいとき：表の「消す」の列に何か1文字入れる（1分以内にページから消える）
var HEAD = ['日時', 'お店', 'コメント', '消す', '端末の印', 'コメントの鍵'];
var NG = ['死ね', '殺す', '殺し', 'ころす', '馬鹿', 'バカ', 'ばか', 'アホ', 'あほ', 'クズ', 'ゴミ', 'カス', 'ブス', 'デブ', 'キモい', 'きもい', 'キチガイ', '詐欺', 'セックス', 'エロ', 'ちんこ', 'まんこ', '副業', '稼げ', 'LINE追加'];

function sheet_() {
  var p = PropertiesService.getScriptProperties(), id = p.getProperty('SHEET_ID');
  if (id) return SpreadsheetApp.openById(id).getSheets()[0];
  var ss = SpreadsheetApp.create('年末年始ページ みんなの声（コメント一覧）'), s = ss.getSheets()[0];
  s.getRange('A:F').setNumberFormat('@');
  s.getRange(1, 1, 1, HEAD.length).setValues([HEAD]).setFontWeight('bold');
  s.setFrozenRows(1);
  s.setColumnWidth(1, 130); s.setColumnWidth(2, 200); s.setColumnWidth(3, 420);
  p.setProperty('SHEET_ID', ss.getId());
  return s;
}
// 最初に1回だけ手で動かす：表を作って、許可をもらう
function setup() { Logger.log(sheet_().getParent().getUrl()); }

function json_(o) { return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON); }
function when_(s) { return String(s).replace(/^\d{4}\/0?(\d+)\/0?(\d+) (\d+:\d+).*$/, '$1/$2 $3'); }

function doGet() {
  var c = CacheService.getScriptCache(), hit = c.get('items');
  if (hit) return ContentService.createTextOutput(hit).setMimeType(ContentService.MimeType.JSON);
  var s = sheet_(), n = s.getLastRow() - 1, items = {};
  if (n > 0) {
    s.getRange(2, 1, n, 6).getDisplayValues().reverse().forEach(function (r) {
      if (!r[1] || !r[2] || String(r[3]).trim()) return;
      var a = items[r[1]] = items[r[1]] || [];
      if (a.length < 30) a.push({ t: r[2], d: when_(r[0]), n: r[5].split('-')[0] });
    });
  }
  var out = JSON.stringify({ ok: true, items: items });
  try { c.put('items', out, 45); } catch (e) {}
  return ContentService.createTextOutput(out).setMimeType(ContentService.MimeType.JSON);
}

function reject_(text) {
  var t = text.normalize('NFKC');
  if (/https?:|www\.|[a-z0-9-]+\.(com|net|jp|org|me|info|xyz|ly|co)\b/i.test(t)) return 'リンクは書けません。文字だけでお願いします。';
  if (/0\d{1,3}[-\s]?\d{2,4}[-\s]?\d{3,4}/.test(t) || /\S+@\S+/.test(t)) return '電話番号やメールアドレスは書けません。';
  if (NG.some(function (w) { return t.toLowerCase().indexOf(w.toLowerCase()) >= 0; })) return 'のせられない言葉が入っています。書き直してお試しください。';
  return '';
}

// 送った本人が消す：送ったときに本人だけに渡した鍵と、表の鍵が同じ行に「本人」と印を付ける（行は残る）
function remove_(key) {
  if (!/^[a-f0-9]{8}-[a-f0-9]{24}$/.test(key)) return { ok: false, message: '消せませんでした。' };
  var s = sheet_(), n = s.getLastRow() - 1;
  var keys = n > 0 ? s.getRange(2, 6, n, 1).getDisplayValues() : [];
  for (var i = 0; i < keys.length; i++) {
    if (keys[i][0] !== key) continue;
    var cell = s.getRange(i + 2, 4, 1, 1);
    if (!cell.getDisplayValues()[0][0]) cell.setValues([['本人']]);
    SpreadsheetApp.flush();
    CacheService.getScriptCache().remove('items');
    return { ok: true };
  }
  return { ok: false, message: '消せませんでした。' };
}

function doPost(e) {
  var no = function (m) { return json_({ ok: false, message: m }); };
  var d;
  try { d = JSON.parse(e.postData.contents); } catch (x) { return no('送れませんでした。'); }
  if (d.del) return json_(remove_(String(d.del)));
  var shop = String(d.shop || '').trim(), id = String(d.id || '').replace(/[^a-z0-9]/g, '').slice(0, 40);
  var text = String(d.text || '').replace(/[\u0000-\u001f\u007f\u200b-\u200f\u202a-\u202e]+/g, ' ').trim();
  if (!shop || shop.length > 80 || !text) return no('ひとことを書いてください。');
  if (text.length > 100) return no('100文字までにしてください。');
  var bad = reject_(text);
  if (bad) return no(bad);
  var c = CacheService.getScriptCache(), who = 'w' + (id || 'none');
  if (c.get(who)) return no('続けて送れるのは30秒に1回です。少し待ってからお願いします。');
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) return no('混み合っています。少し待ってからお願いします。');
  try {
    var m = 'm' + Math.floor(Date.now() / 60000), n = Number(c.get(m) || 0);
    if (n >= 40) return no('混み合っています。少し待ってからお願いします。');
    var s = sheet_(), last = s.getLastRow();
    if (last > 1) {
      var from = Math.max(2, last - 49), rows = s.getRange(from, 2, last - from + 1, 3).getDisplayValues();
      if (rows.some(function (r) { return r[0] === shop && r[1] === text && !r[2]; })) return no('同じコメントがもうのっています。');
    }
    var now = Utilities.formatDate(new Date(), 'Asia/Tokyo', 'yyyy/MM/dd HH:mm');
    var safe = function (v) { return /^[=+\-@']/.test(v) ? "'" + v : v; };   // 表の計算式として動かないようにする
    var row = s.getRange(last + 1, 1, 1, 6);
    var u = Utilities.getUuid().replace(/-/g, ''), key = u.slice(0, 8) + '-' + u.slice(8);
    row.setNumberFormat('@');
    row.setValues([[now, safe(shop), safe(text), '', id, key]]);
    SpreadsheetApp.flush();
    c.put(m, String(n + 1), 120); c.put(who, '1', 30); c.remove('items');
    return json_({ ok: true, item: { t: text, d: when_(now), n: key.split('-')[0] }, key: key });
  } finally { lock.releaseLock(); }
}
