/* みんなの声：お店ごとのコメント枠。index.html はMuseの更新で入れ替わるので、別のファイルにしてある */
(function(){
var API="https://script.google.com/macros/s/AKfycbyyj3PTDGlj29yTydEm6AhBrgS0AFMXkT2KtHvZ3SRpxFhKxJrQm3N6SsdEZH1M3SHCXQ/exec";
var MAX=100, all={}, ready=false;
var css=document.createElement('style');
css.textContent='.koe{border-top:1px dashed var(--line);padding-top:10px;font-size:14px}.koe .kh{font-weight:700;font-size:13px;color:var(--sub)}.koe .kh small{font-weight:500}.koe .it{background:var(--unkbg);border-radius:10px;padding:7px 10px;margin-top:6px;line-height:1.6;overflow-wrap:anywhere}.koe .it small{color:var(--sub);margin-left:8px;white-space:nowrap}.koe form{display:flex;gap:8px;margin-top:8px}.koe input{flex:1;min-width:0;font:inherit;font-size:16px;min-height:44px;padding:8px 10px;border:2px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink)}.koe button{font-family:inherit;font-weight:700;font-size:14px;cursor:pointer;min-height:44px;border-radius:10px;border:2px solid var(--red);background:var(--red);color:#fff;padding:0 16px}.koe button:disabled{opacity:.5}.koe .more{background:none;color:var(--ink);border-color:var(--line);min-height:36px;margin-top:6px}.koe .del{background:none;color:var(--sub);border:0;text-decoration:underline;min-height:32px;padding:0 6px;font-size:13px;margin-left:4px}.koe .msg{margin:6px 0 0;font-size:13px;font-weight:700}';
document.head.appendChild(css);
function el(t,c,x){var e=document.createElement(t);if(c)e.className=c;if(x)e.textContent=x;return e}
function me(){try{var i=localStorage.getItem('koe_id');if(!i){i=Math.random().toString(36).slice(2)+Date.now().toString(36);localStorage.setItem('koe_id',i)}return i}catch(e){return ''}}
function mine(){try{return JSON.parse(localStorage.getItem('koe_mine'))||{}}catch(e){return {}}}
function setMine(n,k){try{var m=mine();if(k)m[n]=k;else delete m[n];localStorage.setItem('koe_mine',JSON.stringify(m))}catch(e){}}
/* 自分が送ったコメントにだけ「消す」を出す。押しまちがい防止で2回押し */
function delBtn(box,key,c){
 var b=el('button','del','消す'),sure=0;b.type='button';b.setAttribute('aria-label','自分のコメントを消す');
 b.onclick=function(){if(!sure){sure=1;b.textContent='もう一度押すと消えます';setTimeout(function(){if(sure===1){sure=0;b.textContent='消す'}},5000);return}
  if(sure===2)return;sure=2;b.disabled=true;b.textContent='消しています…';
  post({del:mine()[c.n]}).then(function(r){if(!r.ok)throw 0;setMine(c.n);all[key]=(all[key]||[]).filter(function(x){return x.n!==c.n});draw(box,key)})
  .catch(function(){sure=0;b.disabled=false;b.textContent='消せませんでした（もう一度）'})};
 return b}
function post(o){return fetch(API,{method:'POST',headers:{'Content-Type':'text/plain;charset=utf-8'},body:JSON.stringify(o)}).then(function(r){return r.json()})}
/* 店名を直したお店は、前の名前で届いたコメントをそのまま引きつぐ（新しい名前:前の名前） */
var OLD={'らぁー麺や くろべい':'kurobei_ramen'};
function nameOf(card){var h=card.querySelector('h2');return h?h.textContent.trim():''}
function keyOf(card){var n=nameOf(card);return OLD[n]||n}
function draw(box,key){
 var ls=box.querySelector('.ls'),list=all[key]||[],open=box.dataset.open,own=mine();ls.textContent='';
 (open?list:list.slice(0,3)).forEach(function(c){var i=el('div','it',c.t);i.appendChild(el('small','',c.d));if(own[c.n])i.appendChild(delBtn(box,key,c));ls.appendChild(i)});
 if(!open&&list.length>3){var b=el('button','more','ほかの声も見る（あと'+(list.length-3)+'件）');b.type='button';b.onclick=function(){box.dataset.open=1;draw(box,key)};ls.appendChild(b)}
}
function attach(){
 document.querySelectorAll('#grid .card').forEach(function(card){
  if(card.querySelector('.koe'))return;
  var key=keyOf(card);if(!key)return;
  var box=el('div','koe'),h=el('div','kh','みんなの声 ');h.appendChild(el('small','','（お店の公式発表ではありません）'));box.appendChild(h);
  box.appendChild(el('div','ls'));
  var f=el('form'),t=el('input'),b=el('button','','送る'),m=el('p','msg');
  t.maxLength=MAX;t.placeholder='例）今日やってたよ';t.setAttribute('aria-label',nameOf(card)+'へのコメント');t.autocomplete='off';
  m.hidden=true;m.setAttribute('role','status');f.appendChild(t);f.appendChild(b);box.appendChild(f);box.appendChild(m);
  function say(x){m.textContent=x;m.hidden=!x}
  f.onsubmit=function(ev){ev.preventDefault();var s=t.value.trim();if(!s||b.disabled)return;
   b.disabled=true;say('送っています…');
   post({shop:key,text:s,id:me()}).then(function(r){
     if(!r.ok){say(r.message||'送れませんでした。時間をおいてもう一度お試しください。');return}
     setMine(r.item.n,r.key);(all[key]=all[key]||[]).unshift(r.item);t.value='';say('ありがとうございます！のせました。まちがえたときは「消す」で消せます。');draw(box,key)})
   .catch(function(){say('送れたか確認できませんでした。少し待ってページを開き直してみてください。')})
   .then(function(){b.disabled=false})};
  card.appendChild(box);if(ready)draw(box,key);
 });
}
/* 検索や日付をさわるとお店の欄が作り直される。書きかけの文字は残す */
var grid=document.getElementById('grid');if(!grid)return;
var drafts={};
grid.addEventListener('input',function(e){var c=e.target.closest&&e.target.closest('.card');if(c&&e.target.closest('.koe'))drafts[keyOf(c)]=e.target.value});
grid.addEventListener('submit',function(e){var c=e.target.closest('.card');if(c)delete drafts[keyOf(c)]});
new MutationObserver(function(ms){if(!ms.some(function(m){return m.target===grid}))return;attach();document.querySelectorAll('#grid .card').forEach(function(c){var d=drafts[keyOf(c)],i=c.querySelector('.koe input');if(d&&i&&!i.value)i.value=d})}).observe(grid,{childList:true});
attach();
fetch(API).then(function(r){return r.json()}).then(function(r){all=r.items||{};ready=true;document.querySelectorAll('#grid .card').forEach(function(c){var b=c.querySelector('.koe');if(b)draw(b,keyOf(c))})}).catch(function(){ready=true});
})();
