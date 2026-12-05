/* Independent staging UI: never calls printer-control endpoints. */
(() => {
  'use strict';
  const el = id => document.getElementById('stl-' + id);
  const MAX = 50 * 1024 * 1024;
  const headers = {'X-Staging-Request': '1'};
  let busy = false;
  const size = n => n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KiB` : `${(n / 1048576).toFixed(2)} MiB`;
  function status(message, error = false) {
    el('status').textContent = message;
    el('status').style.color = error ? 'var(--bad)' : 'var(--mut)';
  }
  async function json(response) {
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.error || 'Request failed.');
    return data;
  }
  async function refresh() {
    const data = await json(await fetch('/api/stl', {cache: 'no-store'}));
    el('list').replaceChildren();
    let total = 0;
    for (const file of data.files) {
      total += file.size;
      const row = document.createElement('li'); row.className = 'stl-item';
      const meta = document.createElement('div'); meta.className = 'stl-meta';
      const name = document.createElement('strong'); name.textContent = file.name;
      const detail = document.createElement('div'); detail.className = 'mut';
      const date = new Intl.DateTimeFormat('en-US', {timeZone: 'America/Chicago', dateStyle: 'medium', timeStyle: 'short'}).format(new Date(file.uploaded_at));
      detail.textContent = `${size(file.size)} · ${date} (America/Chicago)`;
      meta.append(name, detail);
      const download = document.createElement('a'); download.textContent = 'Download';
      download.href = '/api/stl/' + encodeURIComponent(file.id); download.setAttribute('download', file.name);
      const remove = document.createElement('button'); remove.textContent = 'Delete'; remove.className = 'd';
      remove.disabled = busy;
      remove.setAttribute('aria-label', `Delete ${file.name}`);
      remove.onclick = async () => {
        if (busy || !window.confirm(`Delete the staged copy of ${file.name}? This does not change the printer or your original file.`)) return;
        remove.disabled = true;
        try {
          await json(await fetch(download.href, {method: 'DELETE', headers}));
          await refresh(); status('Staged model deleted.');
        } catch (e) { status(e.message, true); remove.disabled = false; }
      };
      row.append(meta, download, remove); el('list').append(row);
    }
    el('count').textContent = data.files.length ? `${data.files.length} staged model${data.files.length === 1 ? '' : 's'} · ${size(total)} used` : 'No staged models yet.';
  }
  function send(file, prefix) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/stl'); xhr.setRequestHeader('X-Staging-Request', '1'); xhr.timeout = 180000;
      xhr.upload.onprogress = event => {
        if (event.lengthComputable) {
          el('progress').value = Math.round(event.loaded / event.total * 100);
          status(`${prefix} ${file.name}: ${el('progress').value}% transferred${event.loaded === event.total ? ' — validating and saving…' : ''}`);
        }
      };
      xhr.onload = () => {
        try { const data = JSON.parse(xhr.responseText); if (xhr.status < 200 || xhr.status >= 300 || !data.ok) throw new Error(data.error || 'Upload failed.'); resolve(data); }
        catch (e) { reject(e); }
      };
      xhr.onerror = () => reject(new Error('Network error. Refresh the file list before retrying.'));
      xhr.ontimeout = () => reject(new Error('Upload timed out. Refresh the file list before retrying.'));
      const form = new FormData(); form.append('file', file); xhr.send(form);
    });
  }
  async function stage(fileList) {
    if (busy) return;
    const files = Array.from(fileList);
    if (!files.length) return status('Choose one or more STL files first.', true);
    for (const f of files) {
      if (!/\.stl$/i.test(f.name)) return status(`${f.name}: only .stl files are accepted.`, true);
      if (!f.size || f.size > MAX) return status(`${f.name}: file must be nonempty and no larger than 50 MiB.`, true);
    }
    busy = true;
    el('picker').disabled = el('upload').disabled = el('refresh').disabled = true;
    el('list').querySelectorAll('button').forEach(b => { b.disabled = true; });
    el('progress').hidden = false;
    let saved = 0, failure = null;
    try {
      for (const file of files) {
        el('progress').value = 0; status(`Uploading ${file.name}…`);
        await send(file, `[${saved + 1}/${files.length}]`); saved++;
      }
      el('picker').value = '';
    } catch (e) { failure = e.message; }
    finally {
      busy = false;
      el('picker').disabled = el('upload').disabled = el('refresh').disabled = false;
      el('progress').hidden = true;
      try { await refresh(); } catch (e) { failure = [failure, `Could not refresh files: ${e.message}`].filter(Boolean).join(' '); }
      status(failure ? `${saved} staged. ${failure}` : `${saved} model${saved === 1 ? '' : 's'} staged locally for slicing. Nothing sent to the printer.`, !!failure);
    }
  }
  el('upload').onclick = () => stage(el('picker').files);
  el('picker').onchange = () => status(`${el('picker').files.length} file(s) selected. Click “Stage selected models” to upload.`);
  el('refresh').onclick = () => refresh().then(() => status('File list refreshed.')).catch(e => status(e.message, true));
  const drop = el('drop');
  for (const event of ['dragenter', 'dragover']) drop.addEventListener(event, e => {e.preventDefault(); if (!busy) drop.classList.add('drag');});
  for (const event of ['dragleave', 'drop']) drop.addEventListener(event, e => {e.preventDefault(); drop.classList.remove('drag');});
  drop.addEventListener('drop', e => stage(e.dataTransfer.files));
  // Prevent navigation if a model is accidentally dropped outside the target.
  window.addEventListener('dragover', e => e.preventDefault());
  window.addEventListener('drop', e => e.preventDefault());
  refresh().then(() => status('Ready for STL models. Uploads stay local until you slice and transfer G-code yourself.')).catch(e => status(e.message, true));
})();
