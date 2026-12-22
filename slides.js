/* Sermon Slides page: turns a Word outline into a ProPresenter bundle, using a
   bundle from the current series as the pattern. From howens1333/docxtoprobundle.
   The conversion is Python (PY_SOURCES in slides-python.js) run in the browser. */
let pyodideReady = null;
let templateFile = null;
const serviceDate = document.getElementById('serviceDate');
const localToday = new Date();
serviceDate.value = [localToday.getFullYear(), String(localToday.getMonth()+1).padStart(2,'0'), String(localToday.getDate()).padStart(2,'0')].join('-');
function updateTitlePlaceholder(){ document.getElementById('titleField').placeholder = 'Sermon - ' + serviceDate.value; }
serviceDate.addEventListener('change', updateTitlePlaceholder);
updateTitlePlaceholder();
let docxFile = null;
let sourceMode = 'file';
let slideImageFiles = [];
let videoFile = null;

function setTemplateStatus(){
  const summary = document.getElementById('templateSummary');
  const failed = /could not|unavailable|may return/i.test(templateStorageMessage);
  const busy = /Saving|Removing|Loading/.test(templateStorageMessage);
  summary.textContent = failed ? templateStorageMessage : (templateFile ? templateFile.name + (busy ? ' · Saving…' : ' · Saved') : (busy ? 'Loading…' : 'None chosen yet'));
  summary.title = templateFile ? templateFile.name : '';
  summary.dataset.error = String(failed);
}

const runBtn = document.getElementById('runBtn');
const progressWrap = document.getElementById('progressWrap');
const progressFill = document.getElementById('progressFill');
const progressLabel = document.getElementById('progressLabel');
const progressPct = document.getElementById('progressPct');
const outputBox = document.getElementById('output');
const downloadLink = document.getElementById('downloadLink');
const outName = document.getElementById('outName');
const breakdownEl = document.getElementById('breakdown');

// Rough weight of each phase toward the overall bar, in percent.
const PHASES = [
  { label: 'Preparing converter\u2026',   pct: 8 },
  { label: 'Preparing converter\u2026',  pct: 22 },
  { label: 'Reading files\u2026',            pct: 34 },
  { label: 'Routing slides\u2026',           pct: 55 },
  { label: 'Checking output\u2026',          pct: 85 },
  { label: 'Writing .probundle\u2026',       pct: 95 },
];

function setProgress(phaseIdx, overridePct){
  progressWrap.classList.remove('err');
  progressWrap.classList.add('show');
  const phase = PHASES[phaseIdx];
  const pct = overridePct !== undefined ? overridePct : phase.pct;
  progressLabel.textContent = phase.label;
  progressPct.textContent = pct + '%';
  progressFill.style.width = pct + '%';
}

function setProgressDone(){
  progressLabel.textContent = 'Done';
  progressPct.textContent = '100%';
  progressFill.style.width = '100%';
}

function setProgressError(message){
  progressWrap.classList.add('err');
  progressLabel.textContent = message || 'Failed';
  progressPct.textContent = '';
}

function updateRunButton(){
  if ((sourceMode === 'text' ? document.getElementById('outlineText').value.trim() : docxFile) && templateFile){
    runBtn.disabled = false;
    runBtn.textContent = 'Convert';
  } else {
    runBtn.disabled = true;
    runBtn.textContent = 'Convert';
  }
}

function formatSize(bytes){
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
}

function escapeHtml(s){
  return s.replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function classifyFile(file){
  const ext = (/\.([A-Za-z0-9]+)$/.exec(file.name) || [null, ''])[1].toLowerCase();
  if (ext === 'probundle') return 'template';
  if (ext === 'docx') return 'docx';
  if (['png', 'jpg', 'jpeg'].includes(ext) || file.type === 'image/png' || file.type === 'image/jpeg') return 'img';
  if (['mp4', 'mov', 'm4v'].includes(ext) || file.type === 'video/mp4' || file.type === 'video/quicktime') return 'video';
  return null;
}

const fileListEl = document.getElementById('fileList');

function renderFileList(){
  fileListEl.innerHTML = '';
  const items = [];
  if (docxFile && sourceMode === 'file') items.push({ file: docxFile, kind: 'docx', icon: 'DOC', label: 'Slide text', index: -1 });
  if (videoFile) items.push({ file: videoFile, kind: 'video', icon: 'VID', label: 'Bumper video', index: -1 });
  slideImageFiles.forEach((file, i) => {
    items.push({ file, kind: 'img', icon: 'IMG', label: 'Slide image ' + (i + 1), index: i });
  });

  items.forEach(({ file, kind, icon, label, index }) => {
    const div = document.createElement('div');
    div.className = 'file-item';
    div.innerHTML =
      '<span class="file-item-icon">' + icon + '</span>' +
      '<div class="file-item-info">' +
        '<div class="file-item-name">' + escapeHtml(file.name) + '</div>' +
        '<div class="file-item-meta">' + formatSize(file.size) + '</div>' +
      '</div>' +
      '<button type="button" class="file-item-remove" aria-label="Remove file" data-kind="' + kind + '" data-index="' + index + '">&times;</button>';
    fileListEl.appendChild(div);
  });

  fileListEl.querySelectorAll('.file-item-remove').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const kind = btn.getAttribute('data-kind');
      if (kind === 'docx') {
        docxFile = null;
      } else if (kind === 'img') {
        const idx = parseInt(btn.getAttribute('data-index'), 10);
        slideImageFiles.splice(idx, 1);
      } else if (kind === 'video') {
        videoFile = null;
      }
      renderFileList();
      updateRunButton();
    });
  });
}

function handleIncomingFiles(fileListArg){
  Array.from(fileListArg).forEach(file => {
    const kind = classifyFile(file);
    if (kind === 'template') {
      selectSeriesTemplate(file);
    }
    else if (kind === 'docx') docxFile = file;
    else if (kind === 'img') slideImageFiles.push(file);
    else if (kind === 'video') videoFile = file;
  });
  renderFileList();
  updateRunButton();
}

function wireCombinedDrop(){
  const drop = document.getElementById('dropCombined');
  const input = document.getElementById('fileCombined');

  drop.addEventListener('click', (e) => {
    if (e.target !== input) {
      e.preventDefault();
      input.click();
    }
  });
  drop.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      input.click();
    }
  });
  input.addEventListener('change', () => {
    if (input.files.length) handleIncomingFiles(input.files);
    input.value = '';
  });
  ['dragenter', 'dragover'].forEach(evt => {
    drop.addEventListener(evt, (e) => {
      e.preventDefault();
      e.stopPropagation();
      drop.classList.add('drag-over');
    });
  });
  ['dragleave', 'dragend'].forEach(evt => {
    drop.addEventListener(evt, (e) => {
      e.preventDefault();
      e.stopPropagation();
      drop.classList.remove('drag-over');
    });
  });
  drop.addEventListener('drop', (e) => {
    e.preventDefault();
    e.stopPropagation();
    drop.classList.remove('drag-over');
    if (e.dataTransfer.files && e.dataTransfer.files.length) handleIncomingFiles(e.dataTransfer.files);
  });
}

// Keep large template blobs in IndexedDB rather than localStorage.
let templateRevision = 0;
let templateStorageMessage = 'Loading saved template…';
let templateWriteQueue = Promise.resolve();
function openTemplateDatabase(){
  return new Promise((resolve, reject) => {
    if (!globalThis.indexedDB) return reject(new Error('Browser storage is unavailable'));
    const request = indexedDB.open('sermon-slide-converter', 1);
    let abandoned = false;
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains('templates')) request.result.createObjectStore('templates');
    };
    request.onsuccess = () => {
      if (abandoned) { request.result.close(); return; }
      resolve(request.result);
    };
    request.onerror = () => reject(request.error || new Error('Could not open template storage'));
    request.onblocked = () => { abandoned = true; reject(new Error('Template storage is blocked')); };
  });
}
async function templateStorageOperation(mode, operation){
  const db = await openTemplateDatabase();
  return new Promise((resolve, reject) => {
    let transaction;
    let request;
    try {
      transaction = db.transaction('templates', mode);
      request = operation(transaction.objectStore('templates'));
    } catch (error) { db.close(); reject(error); return; }
    transaction.oncomplete = () => { db.close(); resolve(request.result); };
    transaction.onabort = transaction.onerror = () => {
      db.close(); reject(transaction.error || request.error || new Error('Template storage failed'));
    };
  });
}
function showTemplateSelection(){
  document.getElementById('removeTemplate').hidden = !templateFile;
  document.getElementById('chooseCurrentTemplate').textContent = templateFile ? 'Replace…' : 'Choose…';
  setTemplateStatus();
  updateRunButton();
}
function selectSeriesTemplate(file){
  templateFile = file;
  const revision = ++templateRevision;
  templateStorageMessage = file ? 'Saving for next time…' : 'Removing saved template…';
  showTemplateSelection();
  // Serialize writes so rapid replacement/removal cannot restore an old template.
  templateWriteQueue = templateWriteQueue.catch(() => {}).then(async () => {
    try {
      if (file) {
        await templateStorageOperation('readwrite', store => store.put({
          name: file.name, type: file.type, lastModified: file.lastModified, blob: file
        }, 'current-series'));
      } else {
        await templateStorageOperation('readwrite', store => store.delete('current-series'));
      }
      if (revision === templateRevision) {
        templateStorageMessage = file ? 'Saved in this browser — ready next time.' : 'Choose a current series export once to get started.';
      }
    } catch (error) {
      if (revision === templateRevision) {
        templateStorageMessage = file
          ? 'Could not save template. Available for this session.'
          : 'Could not remove saved template. It may return after reloading.';
      }
    }
    if (revision === templateRevision) showTemplateSelection();
  });
  return templateWriteQueue;
}
async function restoreSeriesTemplate(){
  const revision = templateRevision;
  try {
    const saved = await templateStorageOperation('readonly', store => store.get('current-series'));
    if (revision !== templateRevision) return;
    if (saved) {
      if (!(saved.blob instanceof Blob) || !saved.name) throw new Error('Invalid saved template');
      templateFile = new File([saved.blob], saved.name, {type: saved.type || '', lastModified: saved.lastModified || Date.now()});
      templateStorageMessage = 'Saved in this browser — ready to use.';
    } else {
      templateStorageMessage = 'Choose a current series export once to get started.';
    }
  } catch (error) {
    if (revision !== templateRevision) return;
    templateStorageMessage = 'Saved template unavailable. Choose a template.';
  }
  showTemplateSelection();
}

const templateInput = document.getElementById('fileTemplate');
document.getElementById('chooseCurrentTemplate').addEventListener('click', () => templateInput.click());
templateInput.addEventListener('change', () => { if (templateInput.files[0]) selectSeriesTemplate(templateInput.files[0]); });
document.getElementById('removeTemplate').addEventListener('click', () => { templateInput.value = ''; selectSeriesTemplate(null); });
wireCombinedDrop();
function setSourceMode(mode){
  sourceMode = mode;
  document.getElementById('pastePanel').hidden = mode !== 'text';
  document.getElementById('fileMode').setAttribute('aria-selected', String(mode === 'file'));
  document.getElementById('textMode').setAttribute('aria-selected', String(mode === 'text'));
  document.querySelector('#dropCombined .dz-text').textContent = mode === 'text' ? 'Add images or a video (optional)' : 'Drop the Word outline here';
  renderFileList(); updateRunButton();
}
document.getElementById('fileMode').addEventListener('click', () => setSourceMode('file'));
document.getElementById('textMode').addEventListener('click', () => setSourceMode('text'));
document.getElementById('outlineText').addEventListener('input', updateRunButton);
restoreSeriesTemplate();

// Python runs in the browser. It is downloaded the first time it is needed, so
// opening the page costs nothing and works without internet.
function loadPython(){
  if (window.loadPyodide) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'https://cdn.jsdelivr.net/pyodide/v0.26.1/full/pyodide.js';
    script.onload = resolve;
    script.onerror = () => { script.remove(); reject(new Error('The converter needs internet to start. Check the connection and try again.')); };
    document.head.appendChild(script);
  });
}
async function ensurePyodide(){
  if (pyodideReady) return pyodideReady;
  pyodideReady = (async () => {
    setProgress(0);
    await loadPython();
    const pyodide = await loadPyodide();

    setProgress(1);
    await pyodide.loadPackage(['micropip']);
    const micropip = pyodide.pyimport('micropip');
    await micropip.install('python-docx');

    for (const [name, src] of Object.entries(PY_SOURCES)){
      pyodide.FS.writeFile('/' + name, src);
    }
    pyodide.runPython('import sys\nif "/" not in sys.path: sys.path.insert(0, "/")');
    return pyodide;
  })();
  pyodideReady.catch(() => { pyodideReady = null; });     // let the next try start over
  return pyodideReady;
}

async function runConversion(){
  outputBox.classList.remove('show');
  setProgress(0);
  try {
    const pyodide = await ensurePyodide();

    setProgress(2);
    if (!templateFile) throw new Error('Choose a current series .probundle template first.');
    const templateBytes = new Uint8Array(await templateFile.arrayBuffer());
    const pastedOutline = sourceMode === 'text' ? document.getElementById('outlineText').value : null;
    if (pastedOutline !== null && !pastedOutline.trim()) throw new Error('Paste an outline first.');
    const docxBytes = pastedOutline === null ? new Uint8Array(await docxFile.arrayBuffer()) : null;
    pyodide.FS.writeFile('/template.probundle', templateBytes);
    if (docxBytes) pyodide.FS.writeFile('/input.docx', docxBytes);
    pyodide.globals.set('pasted_outline_js', pastedOutline);

    setProgress(3);
    if (!serviceDate.value) throw new Error('Choose a presentation date.');
    const title = document.getElementById('titleField').value.trim() || ('Sermon - ' + serviceDate.value);

    const imageEntries = [];
    for (let i = 0; i < slideImageFiles.length; i++) {
      const f = slideImageFiles[i];
      const bytes = new Uint8Array(await f.arrayBuffer());
      const fname = '/slide_image_' + i + '.img';
      pyodide.FS.writeFile(fname, bytes);
      const extMatch = /\.([A-Za-z0-9]+)$/.exec(f.name);
      let ext = extMatch ? extMatch[1].toLowerCase() : (f.type === 'image/jpeg' ? 'jpg' : 'png');
      if (ext === 'jpeg') ext = 'jpg';
      imageEntries.push([fname, ext]);
    }

    let videoEntry = null;
    if (videoFile) {
      const bytes = new Uint8Array(await videoFile.arrayBuffer());
      const fname = '/bumper_video';
      pyodide.FS.writeFile(fname, bytes);
      const extMatch = /\.([A-Za-z0-9]+)$/.exec(videoFile.name);
      let ext = extMatch ? extMatch[1].toLowerCase() : (videoFile.type === 'video/quicktime' ? 'mov' : 'mp4');
      videoEntry = [fname, ext];
    }

    pyodide.globals.set('title_js', title.length ? title : pyodide.globals.get('None'));
    pyodide.globals.set('image_entries_js', imageEntries);
    pyodide.globals.set('video_entry_js', videoEntry);

    const pyRunner = `
import json
import slide_router as sr

if pasted_outline_js is not None:
    import docx
    _document = docx.Document()
    for _line in str(pasted_outline_js).splitlines():
        _document.add_paragraph(_line)
    _document.save('/input.docx')

_image_files = []
for _fname, _ext in image_entries_js.to_py():
    with open(_fname, 'rb') as _f:
        _image_files.append((_f.read(), _ext))

_video_file = None
if video_entry_js is not None:
    _vf, _ve = video_entry_js.to_py()
    if _vf:
        with open(_vf, 'rb') as _f:
            _video_file = (_f.read(), _ve)

_result = sr.convert_template('/input.docx', '/template.probundle', '/output.probundle',
                              new_title=title_js,
                              image_files=_image_files if _image_files else None,
                              video_file=_video_file)
json.dumps(_result)
`;
    const resultJson = await pyodide.runPythonAsync(pyRunner);
    const result = JSON.parse(resultJson);
    setProgress(4);
    setProgress(5);

    const outBytes = pyodide.FS.readFile('/output.probundle');
    setProgressDone();

    const blob = new Blob([outBytes], {type:'application/zip'});
    const url = URL.createObjectURL(blob);
    const sanitizedTitle = title.length ? title.replace(/[\\/:*?"<>|]+/g, '').trim() : '';
    const outFilename = (sanitizedTitle.length ? sanitizedTitle : (docxFile ? docxFile.name.replace(/\.docx$/i, '') : 'Sermon')) + '.probundle';
    downloadLink.href = url;
    downloadLink.setAttribute('download', outFilename);
    outName.textContent = outFilename;

    const breakdown = result.num_slides + ' slides';
    breakdownEl.textContent = breakdown;

    progressWrap.classList.remove('show');
    outputBox.classList.add('show');
    downloadLink.click();
  } catch (err) {
    // Python errors arrive as a whole traceback; the last line is the useful one.
    const lines = String(err && err.message || err).trim().split('\n');
    setProgressError(lines[lines.length - 1].replace(/^\w*(Error|Exception):\s*/, ''));
    console.error(err);
  }
}

runBtn.addEventListener('click', () => {
  runBtn.disabled = true;
  runConversion().finally(() => { updateRunButton(); });
});
