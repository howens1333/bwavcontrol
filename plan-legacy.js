(function () {
  var MICS = [];   // [{name, pack}], set in Control Server's Configuration; comes with the assignments
  var PAD_OPTIONS = ['Pad C','Pad C#/Db','Pad D','Pad D#/Eb','Pad E','Pad F','Pad F#/Gb','Pad G','Pad G#/Ab','Pad A','Pad A#/Bb','Pad B'];
  var STATUS = { c:['Confirmed','st-c'], d:['Declined','st-d'] };
  var items = [], teams = [], planId = 'no-plan', lastRaw = '', sharedTags = {}, openId = '';   // openId: the item whose mics and pads are showing
  var $ = function (id) { return document.getElementById(id); };
  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
    });
  }
  function request(method, url, payload, callback) {
    var xhr = new XMLHttpRequest();
    xhr.open(method, url, true);
    xhr.setRequestHeader('Cache-Control', 'no-cache');
    if (method === 'PUT') xhr.setRequestHeader('Content-Type', 'application/json');
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      if (xhr.status >= 200 && xhr.status < 300) {
        var data = null;
        try { data = xhr.responseText ? JSON.parse(xhr.responseText) : {}; } catch (e) {}
        callback(null, data, xhr.responseText);
      } else callback(new Error('HTTP ' + xhr.status));
    };
    xhr.onerror = function () { callback(new Error('Network error')); };
    xhr.send(payload ? JSON.stringify(payload) : null);
  }
  function toast(message, kind) {
    var node = $('toast');
    if (!node) {
      node = document.createElement('div');
      node.id = 'toast'; node.setAttribute('role','status'); node.setAttribute('aria-live','polite');
      document.body.appendChild(node);
    }
    node.className = 'toast show' + (kind ? ' ' + kind : '');
    node.textContent = message;
    window.setTimeout(function () { node.className = 'toast'; }, kind === 'err' ? 6000 : 3000);
  }
  function itemId(item, index) {
    return item.id !== undefined && item.id !== null && item.id !== '' ? String(item.id) : 'idx-' + index;
  }
  function clockTick() {
    var now = new Date();
    $('clockTime').textContent = now.toLocaleTimeString('en-US', {hour:'numeric',minute:'2-digit',timeZone:'America/Chicago'});
    $('clockDate').textContent = now.toLocaleDateString('en-US', {weekday:'long',month:'short',day:'numeric',timeZone:'America/Chicago'});
  }
  function showTab(name) {
    var plan = name === 'Plan';
    $('tabPlan').setAttribute('aria-selected', plan ? 'true' : 'false');
    $('tabTeam').setAttribute('aria-selected', plan ? 'false' : 'true');
    $('panePlan').hidden = !plan;
    $('paneTeam').hidden = plan;
    if (!plan && openId) closeSide();
  }
  function chipsFor(id) {
    var tags = sharedTags[id] || [], html = '<div class="group">Mics</div><div class="grid mics">';
    var i, x, on, mics = MICS.slice(0), known = {};
    for (i = 0; i < mics.length; i++) known['$' + mics[i].name] = true;
    // One that has left the list still shows here, so it can be taken off.
    for (i = 0; i < tags.length; i++) if (tags[i].indexOf('Pad ') !== 0 && !known['$' + tags[i]]) mics.push({name:tags[i],pack:''});
    for (i = 0; i < mics.length; i++) {
      x = mics[i].name; on = tags.indexOf(x) >= 0;
      html += '<button type="button" class="chip' + (on ? ' on' : '') + '" data-opt="' + esc(x) + '">' + esc(x) + (mics[i].pack ? '<small>' + esc(mics[i].pack) + '</small>' : '') + '</button>';
    }
    html += '</div><div class="group">Pad</div><div class="grid pads">';
    for (i = 0; i < PAD_OPTIONS.length; i++) {
      x = PAD_OPTIONS[i]; on = tags.indexOf(x) >= 0;
      html += '<button type="button" class="chip pad' + (on ? ' on' : '') + '" data-opt="' + esc(x) + '">' + esc(x.replace('Pad ','') ) + '</button>';
    }
    return html + '</div>';
  }
  function renderSide() {
    var i, found = null;
    for (i = 0; i < items.length; i++) if (openId && itemId(items[i],i) === openId && items[i].type !== 'header') found = items[i];
    if (!found) openId = '';
    $('side').hidden = !found;
    if (!found) return;
    $('sideTitle').textContent = found.title;
    $('sideOpts').innerHTML = chipsFor(openId);
  }
  function renderItems() {
    renderSide();
    var box = $('items'), html = '', i, it, id, song, bpm, tags, tagHtml, sub, key, ms, art, cls;
    if (!items.length) { box.innerHTML = '<div class="empty">No plan items yet.</div>'; return; }
    for (i = 0; i < items.length; i++) {
      it = items[i]; id = itemId(it,i); tags = sharedTags[id] || []; cls = openId === id ? ' open' : '';
      if (it.type === 'header') {
        html += '<div class="row section-heading"><div class="head"><span>' + esc(it.title) + '</span></div></div>';
        continue;
      }
      song = it.type === 'song'; bpm = Number(it.bpm); key = song && typeof it.key === 'string' ? it.key.replace(/^\s+|\s+$/g,'') : '';
      sub = '';
      if (song) {
        if (it.artist) sub += esc(it.artist);
        if (key) sub += (sub ? ' · ' : '') + '<span class="song-key">Key: ' + esc(key) + '</span>';
        if (bpm > 0) sub += (sub ? ' · ' : '') + esc(it.bpm) + ' BPM';
        else sub += (sub ? ' · ' : '') + '<span class="nobpm">no BPM set</span>';
      }
      tagHtml = '';
      for (var j = 0; j < tags.length; j++) tagHtml += '<span class="tag' + (tags[j].indexOf('Pad ') === 0 ? ' pad' : '') + '">' + esc(tags[j]) + '</span>';
      ms = song && bpm > 0 ? '<div class="ms"><b>' + Math.round(60000 / bpm) + '</b><span>ms</span></div>' : '';
      art = song ? (it.artwork ? '<div class="art"><img src="' + esc(it.artwork) + '" alt="" onerror="this.style.display=\'none\';this.parentNode.innerHTML=\'♪\';"></div>' : '<div class="art">♪</div>') : '';
      html += '<div class="row item' + (song ? ' song' : '') + cls + '" data-id="' + esc(id) + '"><button type="button" class="main" aria-expanded="' + (cls ? 'true' : 'false') + '">' + art +
        '<div class="text"><div class="title">' + esc(it.title) + '</div><div class="meta">' + (sub ? '<span class="sub">' + sub + '</span>' : '') + tagHtml + '</div></div>' + ms + '</button></div>';
    }
    box.innerHTML = html;
  }
  function statusOf(person) {
    var key = String(person.status || '').toLowerCase().charAt(0);
    return STATUS[key] || ['Pending','st-u'];
  }
  function addText(parent, tag, cls, value) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    node.textContent = value == null ? '' : String(value);
    parent.appendChild(node);
    return node;
  }
  function renderTeam() {
    var box = $('teamList'), active = {}, count = 0, i, j, team, person, status, col, head, row, textBox, pill;
    while (box.firstChild) box.removeChild(box.firstChild);
    if (!teams.length) { addText(box,'div','empty','No one is scheduled yet.'); $('teamCount').textContent = ''; return; }
    for (i = 0; i < teams.length; i++) {
      team = teams[i];
      for (j = 0; j < (team.people || []).length; j++) {
        person = team.people[j];
        if (statusOf(person)[0] !== 'Declined' && !active[person.name]) { active[person.name] = true; count++; }
      }
    }
    $('teamCount').textContent = count ? String(count) : '';
    for (i = 0; i < teams.length; i++) {
      team = teams[i]; col = document.createElement('section'); col.className = 'col';
      head = document.createElement('div'); head.className = 'col-head';
      addText(head,'span','col-name',team.name);
      addText(head,'span','col-n',String((team.people || []).length));
      col.appendChild(head);
      for (j = 0; j < (team.people || []).length; j++) {
        person = team.people[j]; status = statusOf(person);
        row = document.createElement('div'); row.className = 'person' + (status[0] === 'Declined' ? ' declined' : '');
        textBox = document.createElement('div'); textBox.className = 'p-text';
        addText(textBox,'div','p-name',person.name);
        if (person.role) addText(textBox,'div','p-role',person.role);
        row.appendChild(textBox); pill = addText(row,'span','status-pill ' + status[1],status[1] === 'st-c' ? '' : status[0]);
        if (status[1] === 'st-c') {
          pill.setAttribute('role','img'); pill.setAttribute('aria-label',status[0]); pill.title = status[0];
          pill.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17 19 7"/></svg>';
        }
        col.appendChild(row);
      }
      box.appendChild(col);
    }
  }
  function loadSharedTags() {
    if (!planId || planId === 'no-plan') return;
    request('GET','/api/plan-annotations?planId=' + encodeURIComponent(planId) + '&_=' + new Date().getTime(),null,function (err,data) {
      if (err) { if (!window._annotationReadWarned) { window._annotationReadWarned = true; toast('Could not load shared assignments from the Mac server.','err'); } return; }
      window._annotationReadWarned = false;
      var next = data.annotations || {}, changed = false, i, id, old, k;
      if (data.mics && JSON.stringify(data.mics) !== JSON.stringify(MICS)) { MICS = data.mics; changed = true; }
      for (i = 0; i < items.length; i++) {
        id = itemId(items[i],i);
        if (!Object.prototype.hasOwnProperty.call(next,id)) {
          try { old = JSON.parse(localStorage.getItem('pco-notes:' + planId + ':' + id) || '[]'); } catch (e) { old = []; }
          if (old && old.length) {
            next[id] = old.slice(0);
            saveSharedTags(id,old);
          }
        }
      }
      for (k in next) if (Object.prototype.hasOwnProperty.call(next,k)) {
        if (JSON.stringify(next[k]) !== JSON.stringify(sharedTags[k] || [])) changed = true;
      }
      if (changed || JSON.stringify(next) !== JSON.stringify(sharedTags)) {
        sharedTags = next;
        renderItems();
      }
    });
  }
  function saveSharedTags(id,tags) {
    request('PUT','/api/plan-annotations',{planId:planId,itemId:id,tags:tags},function (err,data) {
      if (err) { if (!window._annotationWriteWarned) { window._annotationWriteWarned = true; toast('Assignment could not be saved to the Mac server.','err'); } return; }
      sharedTags[id] = data.tags || tags;
      window._annotationWriteWarned = false;
    });
  }
  function loadPlan(manual) {
    var btn = $('refreshBtn');
    if (manual) { btn.disabled = true; btn.className += ' spin'; }
    request('GET','/api/pco/plan' + (manual ? '?fresh=1' : ''),null,function (err,data,raw) {
      if (manual) { btn.disabled = false; btn.className = btn.className.replace(/\bspin\b/g,''); }
      if (err) {
        if (manual) toast("Couldn't refresh from Planning Center.",'err');
        else if (!items.length) { $('planName').textContent = 'Plan unavailable'; $('items').innerHTML = '<div class="empty error">Could not load from Planning Center.</div>'; }
        return;
      }
      if (raw === lastRaw) return;
      lastRaw = raw; planId = data.planId || 'no-plan'; items = data.items || []; teams = data.teams || [];
      $('planName').textContent = data.planTitle || 'Services';
      $('planDate').textContent = data.date ? new Date(data.date + 'T12:00:00').toLocaleDateString([], {weekday:'long',month:'short',day:'numeric'}) : 'Next service';
      var count = 0, i;
      for (i = 0; i < items.length; i++) if (items[i].type !== 'header') count++;
      $('planCount').textContent = count ? String(count) : '';
      sharedTags = {};
      renderItems(); renderTeam(); loadSharedTags();
    });
  }
  function findParent(node, className, stop) {
    while (node && node !== stop) {
      if (node.classList && node.classList.contains(className)) return node;
      node = node.parentNode;
    }
    return null;
  }
  $('items').addEventListener('click',function (event) {
    var row = findParent(event.target,'item',$('items')), id;
    if (!row) return;
    id = row.getAttribute('data-id');
    openId = openId === id ? '' : id;
    renderItems();
  });
  $('sideOpts').addEventListener('click',function (event) {
    var chip = findParent(event.target,'chip',$('sideOpts')), id = openId, tags, opt, at;
    if (!chip || !id) return;
    tags = (sharedTags[id] || []).slice(0); opt = chip.getAttribute('data-opt'); at = tags.indexOf(opt);
    if (at >= 0) tags.splice(at,1); else tags.push(opt);
    sharedTags[id] = tags; renderItems(); saveSharedTags(id,tags);
  });
  function closeSide() { openId = ''; renderItems(); }
  $('sideClose').addEventListener('click',closeSide);
  document.addEventListener('keydown',function (event) { if (event.keyCode === 27 && openId) closeSide(); });
  $('tabPlan').addEventListener('click',function () { showTab('Plan'); });
  $('tabTeam').addEventListener('click',function () { showTab('Team'); });
  $('refreshBtn').addEventListener('click',function () { loadPlan(true); });
  var nav = document.querySelector('.bottom-nav [data-nav="plan"]');
  if (nav) nav.setAttribute('aria-current','page');
  clockTick(); window.setInterval(clockTick,1000);
  loadPlan(false);
  window.setInterval(function () { loadPlan(false); },300000);
  window.setInterval(loadSharedTags,4000);
}());