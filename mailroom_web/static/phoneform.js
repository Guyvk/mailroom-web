/* Carbon copy of the script in the Mac's intake/index.html (the owner's iPhone form): same country picker, same
   "Saved as +…" line, same chips and date button, same project switch, same checks and messages. Only the backend
   call differs: it posts to this server (the guest link /hi/<token>, or /m/add for the signed-in owner) instead of
   Supabase, and there is no self-update check (this page is served fresh on every open). */
(function(){
const FIELDS_FORM = document.getElementById('f');
const POST_URL = FIELDS_FORM.dataset.post;
const OWNER = FIELDS_FORM.dataset.mode === 'owner';
const CSRF = FIELDS_FORM.dataset.csrf || '';
const PROJECT = ['project_title','project_organisation','project_next_step','project_notes'];
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const MAX_AHEAD_DAYS = 1095;      // mirrors the server's three years

/* [iso, name, calling code]. Netherlands first, then the places this
   archive's mail comes from, then the rest alphabetically. The picker itself starts on the browser's region
   (b7), or on "Country" when that is unknown: never on a guess. */
const COUNTRIES = [
  ['NL','Netherlands','31'],['PT','Portugal','351'],['GB','United Kingdom','44'],
  ['DE','Germany','49'],['BE','Belgium','32'],['FR','France','33'],['ES','Spain','34'],
  ['US','United States','1'],
  ['AR','Argentina','54'],['AU','Australia','61'],['AT','Austria','43'],['BR','Brazil','55'],
  ['BG','Bulgaria','359'],['CA','Canada','1'],['CL','Chile','56'],['CN','China','86'],
  ['CO','Colombia','57'],['HR','Croatia','385'],['CY','Cyprus','357'],['CZ','Czechia','420'],
  ['DK','Denmark','45'],['EE','Estonia','372'],['FI','Finland','358'],['GR','Greece','30'],
  ['HK','Hong Kong','852'],['HU','Hungary','36'],['IS','Iceland','354'],['IN','India','91'],
  ['ID','Indonesia','62'],['IE','Ireland','353'],['IL','Israel','972'],['IT','Italy','39'],
  ['JP','Japan','81'],['LV','Latvia','371'],['LT','Lithuania','370'],['LU','Luxembourg','352'],
  ['MT','Malta','356'],['MX','Mexico','52'],['MA','Morocco','212'],['NZ','New Zealand','64'],
  ['NG','Nigeria','234'],['NO','Norway','47'],['PL','Poland','48'],['RO','Romania','40'],
  ['RS','Serbia','381'],['SG','Singapore','65'],['SK','Slovakia','421'],['SI','Slovenia','386'],
  ['ZA','South Africa','27'],['KR','South Korea','82'],['SE','Sweden','46'],
  ['CH','Switzerland','41'],['TH','Thailand','66'],['TR','Türkiye','90'],['UA','Ukraine','380'],
  ['AE','United Arab Emirates','971'],['UY','Uruguay','598'],
];
/* Where the 0 in front is part of the number, not a trunk prefix. */
const KEEPS_ZERO = new Set(['IT']);

const flag = iso => String.fromCodePoint(...[...iso].map(c => 0x1F1E6 + c.charCodeAt(0) - 65));
const $ = id => document.getElementById(id);
const form = $('f'), err = $('err'), add = $('add'), cc = $('cc'), phone = $('phone');

/* Where the device is, read from its time zone: the browser's language says little (English browsers say US or GB
   everywhere, and a wrong country stores a wrong number). Only then the region of the language, never US or GB from
   the language alone; else no country is chosen. */
const ZONES = {'Europe/Amsterdam':'NL','Europe/Lisbon':'PT','Atlantic/Madeira':'PT','Atlantic/Azores':'PT','Europe/London':'GB',
  'Europe/Berlin':'DE','Europe/Brussels':'BE','Europe/Paris':'FR','Europe/Madrid':'ES','Atlantic/Canary':'ES','Europe/Rome':'IT',
  'Europe/Dublin':'IE','Europe/Vienna':'AT','Europe/Zurich':'CH','Europe/Copenhagen':'DK','Europe/Stockholm':'SE','Europe/Oslo':'NO',
  'Europe/Helsinki':'FI','Europe/Warsaw':'PL','America/New_York':'US','America/Detroit':'US','America/Chicago':'US','America/Denver':'US',
  'America/Phoenix':'US','America/Los_Angeles':'US','America/Anchorage':'US','Pacific/Honolulu':'US'};
function browserRegion(){
  let zone = '';
  try { zone = ZONES[Intl.DateTimeFormat().resolvedOptions().timeZone] || ''; } catch(e) { zone = ''; }
  if(zone && COUNTRIES.some(c => c[0] === zone)) return zone;
  const langs = (navigator.languages && navigator.languages.length) ? navigator.languages : [navigator.language || ''];
  for(const l of langs){
    const m = /^[A-Za-z]{2,3}[-_]([A-Za-z]{2})\b/.exec(l || '');
    const iso = m ? m[1].toUpperCase() : '';
    if(iso && iso !== 'US' && iso !== 'GB' && COUNTRIES.some(c => c[0] === iso)) return iso;
  }
  return '';
}
const START_COUNTRY = browserRegion();
/* An example number that fits the chosen country (invented, in the ranges kept free for fiction where there are any). */
const EXAMPLES = {NL:'06 1234 5678', PT:'912 345 678', GB:'07700 900123', DE:'01512 3456789', BE:'0470 12 34 56',
  FR:'06 12 34 56 78', ES:'612 34 56 78', US:'(555) 010-0123', CA:'(555) 010-0123', IT:'312 345 6789', IE:'085 123 4567'};
const NO_COUNTRY_EXAMPLE = '+44 7700 900123';
function showExample(){ phone.placeholder = cc.value ? (EXAMPLES[cc.value] || 'Phone number') : NO_COUNTRY_EXAMPLE; }
cc.innerHTML = '<option value="">Country</option>' + COUNTRIES.map(([iso, name, code]) =>
  `<option value="${iso}"${iso === START_COUNTRY ? ' selected' : ''}>${flag(iso)} +${code} · ${name}</option>`).join('');
/* Closed, the select shows only the flag and code; open, the whole name. */
function shortLabel(){
  for(const o of cc.options){
    if(!o.value) continue;
    const [iso, name, code] = COUNTRIES.find(c => c[0] === o.value);
    o.textContent = o.selected ? `${flag(iso)} +${code}` : `${flag(iso)} +${code} · ${name}`;
  }
}
cc.addEventListener('focus', () => { for(const o of cc.options){
  if(!o.value) continue;
  const [iso, name, code] = COUNTRIES.find(c => c[0] === o.value);
  o.textContent = `${flag(iso)} +${code} · ${name}`; } });
cc.addEventListener('blur', shortLabel);
cc.addEventListener('change', () => { shortLabel(); showSaved(); showExample(); });
shortLabel();

/* The one rule: what is stored is + and digits, ready to dial.
   Typed with + or 00 in front, it is taken as typed and the picker is
   ignored. Otherwise the picked code goes in front and the national 0
   comes off (Italy keeps it), so NL + 0625084017 is +31625084017. */
function e164(){
  const raw = phone.value.trim();
  let d = raw.replace(/[^\d+]/g, '');
  if(!d.replace(/\+/g, '')) return '';
  if(d.startsWith('+')) return '+' + d.slice(1).replace(/\+/g, '');
  d = d.replace(/\+/g, '');
  if(d.startsWith('00')) return '+' + d.slice(2);
  if(!cc.value) return '';          // a national number needs its country: the submit check says so
  const [iso, , code] = COUNTRIES.find(c => c[0] === cc.value);
  if(code === '1' && d.length === 11 && d.startsWith('1')) d = d.slice(1);
  else if(!KEEPS_ZERO.has(iso)) d = d.replace(/^0+/, '');
  return '+' + code + d;
}
function showSaved(){
  const n = e164();
  $('saved').innerHTML = n ? `Saved as <b>${n}</b>` : '';
}
phone.addEventListener('input', showSaved);
showExample();

/* When to catch up: a chip fills the date, the date can be picked
   directly, and pressing a lit chip again clears it. */
const today = () => { const t = new Date(); t.setHours(12,0,0,0); return t; };
const iso = d => d.getFullYear() + '-' + String(d.getMonth()+1).padStart(2,'0')
  + '-' + String(d.getDate()).padStart(2,'0');
/* A loose "next week" or "in a month" lands on the nearest Monday
   (2026-09-28), the same rule the Mac applies to a spoken one
   (intake.nearest_monday). A date picked in the calendar is kept. */
function monday(d){
  const back = (d.getDay() + 6) % 7;          // Monday is 0
  const out = new Date(d.getTime() + (back <= 3 ? -back : 7 - back)*864e5);
  while(out <= today()) out.setDate(out.getDate() + 7);
  return out;
}
const when = $('follow_up');
when.min = iso(today());
when.max = iso(new Date(today().getTime() + MAX_AHEAD_DAYS*864e5));
/* The button says the date whichever way it was set, so a chip's date is
   visible too; it is lit only when the date came from the calendar. */
function showPick(fromCalendar){
  const pick = $('pick'), lbl = $('picklbl');
  if(when.value){
    lbl.textContent = new Date(when.value + 'T12:00').toLocaleDateString('en-GB',
      {weekday:'long', day:'numeric', month:'long'});
    pick.classList.add('set');
  }else{
    lbl.textContent = 'Pick a date';
    pick.classList.remove('set');
  }
  pick.classList.toggle('lit', !!(fromCalendar && when.value));
}
document.querySelectorAll('.chip').forEach(b => b.addEventListener('click', () => {
  const on = b.getAttribute('aria-pressed') === 'true';
  document.querySelectorAll('.chip').forEach(x => x.setAttribute('aria-pressed','false'));
  when.value = on ? '' : iso(monday(new Date(today().getTime() + Number(b.dataset.days)*864e5)));
  if(!on) b.setAttribute('aria-pressed','true');
  showPick(false);
}));
/* On a desktop a click on a date field only focuses it; ask for the
   calendar explicitly where the browser can. A phone opens it on tap. */
when.addEventListener('click', () => { try{ when.showPicker(); }catch(e){} });
const picked = () => {
  document.querySelectorAll('.chip').forEach(x => x.setAttribute('aria-pressed','false'));
  showPick(true);
};
when.addEventListener('input', picked);
when.addEventListener('change', picked);
showPick(false);

/* The project: a switch that opens the fields, and their own date. */
const projOn = $('projon'), projDue = $('project_due');
projDue.min = when.min; projDue.max = when.max;
function showProject(){
  $('proj').hidden = !projOn.checked;
  $('projtoggle').classList.toggle('on', projOn.checked);
}
projOn.addEventListener('change', () => {
  showProject();
  if(projOn.checked) $('project_title').focus();
});
function showDue(){
  const lbl = $('picklbl2'), pick = $('pick2');
  lbl.textContent = projDue.value
    ? new Date(projDue.value + 'T12:00').toLocaleDateString('en-GB',
        {weekday:'long', day:'numeric', month:'long'})
    : 'Pick a date';
  pick.classList.toggle('set', !!projDue.value);
  pick.classList.toggle('lit', !!projDue.value);
}
projDue.addEventListener('click', () => { try{ projDue.showPicker(); }catch(e){} });
projDue.addEventListener('input', showDue);
projDue.addEventListener('change', showDue);
/* A filled project (typed before, or sent back by the server) opens the switch. */
if(PROJECT.some(k => $(k).value.trim()) || $('project_discipline').value || projDue.value){ projOn.checked = true; }
showProject(); showDue();
if(when.value) showPick(true);

function fail(msg, focus){
  err.textContent = msg; err.classList.add('show');
  if(focus) $(focus).focus();
  window.scrollTo(0, 0);
}

/* "Where we met" (the Mac's intake/index.html): asked for as soon as the page opens, while the owner still holds
   the phone, and again whenever it comes back into view. Never waited for: no position, a refusal or a timeout
   just means the contact goes without one. Owner's /m/add only; the guest form never asks. */
const MAX_ACCURACY_M = 100000;
const FIX_FRESH_MS = 30*60e3;
let FIX = null;
function locate(){
  if(!OWNER || !navigator.geolocation) return;
  navigator.geolocation.getCurrentPosition(p => {
    const {latitude, longitude, accuracy} = p.coords;
    if(!(accuracy >= 0 && accuracy <= MAX_ACCURACY_M)) return;
    FIX = {latitude, longitude, accuracy_m:Math.round(accuracy), at:Date.now()};
    const w = document.getElementById('where'); if(w) w.hidden = false;
  }, () => {}, {enableHighAccuracy:true, timeout:20000, maximumAge:120000});
}
const freshFix = () => FIX && Date.now() - FIX.at < FIX_FRESH_MS ? FIX : null;
locate();
document.addEventListener('visibilitychange', () => { if(document.visibilityState === 'visible') locate(); });

function read(){
  const v = {};
  for(const k of ['name','email','company','job_title','location','note']){
    const s = $(k).value.trim();
    if(s) v[k] = k === 'email' ? s.toLowerCase() : s;
  }
  const p = e164(); if(p) v.phone = p;
  if(when.value) v.follow_up = when.value;
  /* Sent whatever the switch says: it folds the fields away, it does
     not decide whether typing counts. */
  for(const k of PROJECT){ const s = $(k).value.trim(); if(s) v[k] = s; }
  if($('project_discipline').value.trim()) v.project_discipline = $('project_discipline').value.trim();
  if(projDue.value) v.project_due = projDue.value;
  const fix = OWNER ? freshFix() : null;
  if(fix){
    v.latitude = +fix.latitude.toFixed(5);
    v.longitude = +fix.longitude.toFixed(5);
    v.accuracy_m = fix.accuracy_m;
  }
  return v;
}

form.addEventListener('submit', async ev => {
  ev.preventDefault();
  err.classList.remove('show');
  const v = read();
  const typed = phone.value.trim().replace(/[^\d+]/g, '');
  if(typed.replace(/\+/g, '') && !cc.value && !typed.startsWith('+') && !typed.startsWith('00'))
    return fail('Choose the country for this phone number, or start the number with + and the country code.', 'cc');
  if(!v.name) return fail('Please fill in your name.', 'name');
  if(!v.email && !v.phone) return fail('Please leave an email or a phone number.', 'email');
  if(v.email && !EMAIL.test(v.email)) return fail('That email address does not look right.', 'email');
  if(v.phone && !/^\+\d{7,15}$/.test(v.phone))
    return fail('That phone number does not look complete — check the country and the number.', 'phone');
  if(v.follow_up && (v.follow_up < when.min || v.follow_up > when.max))
    return fail('Pick a catch-up date from today up to three years ahead.', 'follow_up');
  const hasProject = PROJECT.some(k => v[k]) || v.project_discipline || v.project_due;
  if(hasProject && !v.project_title){
    projOn.checked = true; showProject();
    return fail('Give the project a title — what it is, in one line.', 'project_title');
  }
  if(v.project_due && (v.project_due < projDue.min || v.project_due > projDue.max))
    return fail('Pick a project date from today up to three years ahead.', 'project_due');

  /* A filled trap is a bot: say thanks and send nothing. */
  if($('website').value) return showDone(v, {});

  add.disabled = true; add.textContent = 'Adding…';
  try{
    const body = new URLSearchParams(v);
    if(CSRF) body.set('csrf_token', CSRF);
    const r = await fetch(POST_URL, {
      method:'POST',
      headers:{'Content-Type':'application/x-www-form-urlencoded', 'X-Requested-With':'fetch', 'Accept':'application/json'},
      body,
      credentials:'same-origin',
    });
    let data = {};
    try{ data = await r.json(); }catch(e){}
    if(!r.ok){
      const e = new Error(data.error || ('HTTP ' + r.status));
      e.fromServer = !!data.error;
      throw e;
    }
    showDone(v, data);
  }catch(e){
    /* The typing stays in the boxes, so trying again costs nothing. */
    const offline = !navigator.onLine || e instanceof TypeError;
    fail(offline
      ? 'No connection just now. Your details are still here — try Add again in a moment.'
      : e.fromServer ? e.message
      : 'That did not go through (' + e.message + '). Your details are still here — try again.');
  }finally{
    add.disabled = false; add.textContent = 'Add';
  }
});

let LAST = null;
function showDone(v, data){
  const first = String(v.name || '').split(/\s+/)[0];
  $('thanks').textContent = first ? 'Thanks, ' + first + " — you're added." : "Thanks — you're added.";
  $('donewhen').textContent = v.follow_up
    ? 'Catch-up noted for ' + new Date(v.follow_up + 'T12:00').toLocaleDateString('en-GB',
        {weekday:'long', day:'numeric', month:'long', year:'numeric'}) + '.'
    : '';
  $('doneproj').textContent = v.project_title ? 'Project noted: ' + v.project_title + '.' : '';
  LAST = data || {};
  if(OWNER){
    const open = $('doneopen'), undo = $('doneundo');
    open.hidden = !LAST.open_url; if(LAST.open_url) open.href = LAST.open_url;
    undo.hidden = !LAST.undo_url; undo.disabled = false; undo.textContent = 'Undo';
  }
  form.reset();
  showProject(); showDue();
  document.querySelectorAll('.chip').forEach(x => x.setAttribute('aria-pressed','false'));
  showPick(false);
  cc.value = START_COUNTRY; shortLabel(); showSaved(); showExample();
  form.hidden = true; $('done').hidden = false;
  window.scrollTo(0, 0);
}

$('again').addEventListener('click', () => {
  $('done').hidden = true; form.hidden = false;
  err.classList.remove('show');
  $('name').focus();
});

if(OWNER) $('doneundo').addEventListener('click', async () => {
  if(!LAST || !LAST.undo_url) return;
  const b = $('doneundo'); b.disabled = true;
  try{
    const body = new URLSearchParams({csrf_token: CSRF, project: LAST.project_id || ''});
    const r = await fetch(LAST.undo_url, {method:'POST', body, credentials:'same-origin',
      headers:{'Content-Type':'application/x-www-form-urlencoded', 'X-Requested-With':'fetch', 'Accept':'application/json'}});
    let data = {}; try{ data = await r.json(); }catch(e){}
    if(!r.ok) throw new Error(data.error || ('HTTP ' + r.status));
    $('thanks').textContent = 'Taken back.';
    $('donewhen').textContent = 'Nothing was saved.'; $('doneproj').textContent = '';
    b.hidden = true; $('doneopen').hidden = true;
  }catch(e){
    $('donewhen').textContent = 'That could not be taken back (' + e.message + ').';
    b.disabled = false;
  }
});
})();
