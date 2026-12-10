"""Offline Roster tab. The packaged app embeds these assets with the main page."""

STYLES = '''<style>
.irm-heading,.irm-tools,.irm-actions,.irm-footer{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
.irm-heading{justify-content:space-between}.irm-heading h2,.irm-work h3{margin:0 0 5px}
.irm-actions{margin:16px 0}.irm-actions button[aria-pressed=false]{background:#fff;color:#334155;border-color:#E2E8F0}
.irm-body{border:1px solid #E2E8F0;border-radius:7px;display:grid;grid-template-columns:minmax(0,3fr) minmax(245px,1fr);overflow:hidden}
.irm-list,.irm-work{padding:16px;min-width:0}.irm-work{border-left:1px solid #E2E8F0;background:#F8FAFC}
.irm-body.irm-wide{display:block}.irm-wide .irm-work{border-left:0}.irm-tools{margin-bottom:10px;align-items:end}
.irm-tools .field{flex:1;min-width:125px}.irm-tools input,.irm-work input,.irm-work textarea{min-width:0;width:100%}
.irm-scroll{overflow:auto;max-height:385px}.irm-table{width:100%;border-collapse:collapse;text-align:left;font-size:13px}
.irm-table th,.irm-table td{padding:9px 8px;border-bottom:1px solid #E2E8F0;vertical-align:top;overflow-wrap:anywhere}
.irm-table th{background:#F8FAFC;color:#334155;position:sticky;top:0;z-index:1}.irm-table small{display:block;color:#475569}
.irm-table [type=checkbox],.irm-work [type=checkbox]{width:auto}.irm-description{color:#475569;margin:4px 0 12px}
.irm-work .field,.irm-work textarea,.irm-work details{margin-bottom:10px}.irm-work label.irm-check{display:block;margin:8px 0}
.irm-preview{border:1px solid #E2E8F0;border-radius:7px;margin-top:16px;padding:16px}.irm-preview h3{margin:0 0 6px}
.irm-footer{margin-top:10px}.irm-warning{color:#92400E}.irm-status{min-height:1.25em;margin:10px 0 0}.irm-error{color:#B91C1C}
.irm-addrow{display:grid;grid-template-columns:repeat(4,minmax(125px,1fr)) auto;gap:8px;align-items:end;margin-bottom:9px}
.irm-addrow .field{margin:0}.irm-controlset{border:0;padding:0;margin:0;min-width:0}.irm-card{padding:10px 0;border-bottom:1px solid #E2E8F0}
.irm-card p{margin:4px 0}.irm-count{font-family:Consolas,monospace}.irm-status:empty{margin:0;min-height:0}
#rosterManagement button:disabled{opacity:.6;cursor:default}#rosterManagement input[type=checkbox]{accent-color:#1D4ED8}
#rosterManagement [hidden]{display:none!important}
@media(max-width:920px){.irm-body{display:block}.irm-work{border-left:0;border-top:1px solid #E2E8F0}.irm-addrow{grid-template-columns:repeat(2,minmax(115px,1fr))}}
@media(max-width:410px){.irm-addrow{grid-template-columns:minmax(0,1fr)}.irm-tools .field{min-width:105px}.irm-list,.irm-work,.irm-preview{padding:12px}}
.irm-draft-feedback:not(:empty){margin:0 0 8px}
</style>'''

SECTION = '''<section id="rosterManagement" class="view panel" aria-labelledby="irmTitle">
  <div class="irm-heading">
    <div><h2 id="irmTitle">Roster management</h2><div id="irmEvent" class="muted">Choose an event to manage its roster.</div></div>
    <button type="button" id="irmUndo" class="secondary" hidden>Undo last roster change</button>
  </div>
  <div id="irmStatusHome"><div id="irmStatus" class="irm-status" role="status" aria-live="polite" tabindex="-1"></div></div>
  <div id="irmContent" hidden>
    <nav class="irm-actions" aria-label="Roster actions">
      <button type="button" data-irm="correct">Correct data</button><button type="button" data-irm="add">Add participants</button>
      <button type="button" data-irm="duplicates">Find duplicates</button><button type="button" data-irm="view">Filter and sort</button>
      <button type="button" data-irm="normalize">Normalize data</button><button type="button" data-irm="archive">Archive participants</button>
    </nav>
    <fieldset id="irmFields" class="irm-controlset">
      <div id="irmBody" class="irm-body">
        <div id="irmList" class="irm-list">
          <div class="irm-tools">
            <label class="field">Search<input type="search" id="irmSearch" placeholder="Name, student ID or email"></label>
            <label class="field">Program<select id="irmProgram"></select></label>
            <label class="field">Status<select id="irmFilter"><option value="">All statuses</option><option>READY</option><option>FLAGGED</option><option>SKIPPED</option></select></label>
            <label class="field" id="irmOrderLabel">Sort view<select id="irmOrder"><option value="">Saved order</option><option value="name-asc">Name A–Z</option><option value="name-desc">Name Z–A</option><option value="student_id-asc">Student ID A–Z</option><option value="program-asc">Program A–Z</option></select></label>
          </div>
          <div class="irm-tools"><span id="irmSelection" class="muted"></span><button type="button" id="irmSelectVisible" class="secondary">Select visible</button><button type="button" id="irmClear" class="secondary">Clear selection</button></div>
          <div class="irm-scroll"><table class="irm-table"><thead><tr id="irmColumns"></tr></thead><tbody id="irmRows"></tbody></table></div>
        </div>
        <div id="irmWork" class="irm-work"></div>
      </div>
      <form id="irmPreview" class="irm-preview" hidden>
        <h3>Review proposed changes</h3><p id="irmCounts" class="muted"></p>
        <div class="irm-scroll"><table class="irm-table"><thead><tr><th scope="col">Participant</th><th scope="col">Before</th><th scope="col">After</th></tr></thead><tbody id="irmDiff"></tbody></table></div>
        <p id="irmWarnings" class="irm-warning" hidden></p>
        <div id="irmApproval" class="irm-footer"><label><input type="checkbox" id="irmApproved"> I reviewed these roster changes.</label><button type="submit" id="irmApply" disabled>Apply approved changes</button></div>
      </form>
    </fieldset>
  </div>
</section>'''

SCRIPT = r'''
const rosterManager = (() => {
    const el = id => document.getElementById(`irm${id}`);
    const actions = [...document.querySelectorAll('[data-irm]')];
    const fields = [['name','Name'],['student_id','Student ID'],['program','Program'],['email','Explicit email']];
    const compare = new Intl.Collator(undefined, {sensitivity:'base'}).compare;
    let eventId = null, state = null, mode = 'correct', picked = new Set(), preview = null;
    let busy = false, epoch = 0, draft = 0, draftRejected = false;
    const participantWord = n => n === 1 ? 'participant' : 'participants';

    function status(message = '', error = false, nearby = false, focus = false) {
        const notice = el('Status');
        (nearby && el('DraftFeedback') || el('StatusHome')).append(notice);
        notice.textContent = message;
        notice.classList.toggle('irm-error', error);
        if (focus) notice.focus();
    }

    function draftIssue() {
        if (mode === 'add') {
            const missing = [...el('AddRows').children].findIndex(row =>
                !row.querySelector('[data-add="name"]').value.trim() ||
                !row.querySelector('[data-add="student_id"]').value.trim());
            return missing >= 0 ? `Enter a name and student ID on row ${missing + 1}.` : '';
        }
        if (!picked.size) return 'Select at least one participant.';
        if (state.rows.some(row => picked.has(row.recipient_id) && row.delivery_protection)) {
            return 'A selected participant has live delivery history or an in-flight attempt. Clear protected participants from the selection to continue.';
        }
        if (mode === 'correct' && el('Field').value === 'name' && !el('Value').value.trim()) return 'Enter the exact replacement name.';
        if (mode === 'normalize' && !el('Work').querySelector('[data-normalize]:checked')) return 'Choose at least one normalization rule.';
        if (mode === 'archive' && !el('ArchiveIntent').checked) return 'Confirm that you want to archive the selected participants.';
        return '';
    }

    function updateDraft() {
        if (!el('Draft')) return;
        const issue = draftIssue();
        el('Draft').querySelector('[type=submit]').disabled = !!issue || draftRejected;
        if (!draftRejected) status(issue, false, !!issue);
    }

    function lock(flag) {
        busy = flag;
        el('Fields').disabled = flag;
        el('Undo').disabled = flag;
        for (const action of actions) action.disabled = flag;
    }

    function invalidate() {
        draft++;
        draftRejected = false;
        preview = null;
        el('Preview').hidden = true;
        el('Approved').checked = false;
        el('Apply').disabled = true;
    }

    function clear() {
        epoch++;
        eventId = state = null;
        picked.clear();
        mode = 'correct';
        el('Search').value = el('Filter').value = el('Order').value = '';
        el('Event').textContent = 'Choose an event to manage its roster.';
        el('Content').hidden = el('Undo').hidden = true;
        invalidate();
        lock(false);
        status();
    }

    async function load() {
        if (!current) { clear(); return; }
        if (current.id !== eventId) clear();
        eventId = current.id;
        const expected = ++epoch;
        invalidate();
        lock(true);
        el('Event').textContent = current.name;
        status('Loading roster…');
        try {
            const data = await api(`/api/events/${eventId}/roster/state`);
            if (expected !== epoch) return;
            state = data;
            const available = new Set(data.rows.map(row => row.recipient_id));
            picked = new Set([...picked].filter(id => available.has(id)));
            const previousProgram = el('Program').value;
            el('Program').replaceChildren(new Option('All programs', ''), ...[...new Set(data.rows.map(row => row.program).filter(Boolean))]
                .sort(compare).map(program => new Option(program, program)));
            if ([...el('Program').options].some(option => option.value === previousProgram)) el('Program').value = previousProgram;
            el('Event').textContent = `${current.name} · ${data.rows.length} active ${participantWord(data.rows.length)}`;
            el('Content').hidden = false;
            el('Undo').hidden = !data.undo_revision;
            status();
            renderAction();
        } catch (error) {
            if (expected === epoch) {
                el('Content').hidden = el('Undo').hidden = true;
                status(error.message, true);
            }
        } finally {
            if (expected === epoch) lock(false);
        }
    }

    function visibleRows() {
        const q = el('Search').value.trim().toLowerCase(), program = el('Program').value, filter = el('Filter').value;
        const rows = state.rows.filter(row => (!program || row.program === program) && (!filter || row.status === filter)
            && `${row.name} ${row.student_id} ${row.email} ${row.selected_email}`.toLowerCase().includes(q));
        const [field, direction] = (mode === 'view' ? el('Order').value : '').split('-');
        if (field) rows.sort((a, b) => (direction === 'desc' ? -1 : 1) * compare(a[field], b[field]));
        return rows;
    }

    function renderRows() {
        if (!state || el('List').hidden) return;
        const rows = visibleRows(), selectable = mode !== 'view';
        el('Columns').innerHTML = `${selectable ? '<th scope="col">Select</th>' : ''}<th scope="col">Participant</th><th scope="col">Program</th><th scope="col">Status</th>`;
        el('Rows').innerHTML = rows.map(row => `<tr>${selectable ? `<td><input type="checkbox" data-participant="${row.recipient_id}" aria-label="Select ${esc(row.name)} (${esc(row.student_id)})" ${picked.has(row.recipient_id) ? 'checked' : ''}></td>` : ''}
            <td><strong>${esc(row.name)}</strong><small class="mono">${esc(row.student_id || 'No student ID')}</small></td>
            <td>${esc(row.program || '—')}</td><td>${esc(row.status)}${row.reason ? `<small>${esc(row.reason)}</small>` : ''}${row.delivery_protection ? `<small class="delivery-protection">Delivery protected · ${esc(row.delivery_protection)}</small>` : ''}</td></tr>`).join('')
            || `<tr><td colspan="${selectable ? 4 : 3}">No participants match this view.</td></tr>`;
        const hidden = picked.size - rows.filter(row => picked.has(row.recipient_id)).length;
        el('Selection').textContent = selectable ? `${picked.size} selected${hidden ? ` (${hidden} outside this view)` : ''} · ${rows.length} visible`
            : `${rows.length} of ${state.rows.length} ${participantWord(state.rows.length)} shown`;
        el('SelectVisible').disabled = !rows.length;
        el('Clear').disabled = !picked.size;
        const fieldSelect = el('Field');
        if (fieldSelect) {
            for (const option of fieldSelect.options) option.disabled = option.value !== 'program' && picked.size !== 1;
            if (fieldSelect.selectedOptions[0].disabled) fieldSelect.value = 'program';
            fillCorrection();
        }
    }

    function addRow(values = {}) {
        if (el('AddRows').childElementCount >= 500) throw Error('A batch can add up to 500 participants.');
        el('AddRows').insertAdjacentHTML('beforeend', `<div class="irm-addrow">${fields.map(([key, label]) =>
            `<label class="field">${label}<input data-add="${key}" maxlength="${key === 'student_id' ? 64 : 254}" ${key === 'name' || key === 'student_id' ? 'required' : ''} value="${esc(values[key] || '')}"></label>`).join('')}
            <button type="button" class="secondary" data-remove-draft aria-label="Remove draft participant">Remove</button></div>`);
    }

    const form = html => `<form id="irmDraft">${html}<div id="irmDraftFeedback" class="irm-draft-feedback"></div>
        <button type="submit" aria-describedby="irmStatus">Preview changes</button></form>`;

    function fillCorrection() {
        const selection = state.rows.find(row => row.recipient_id === [...picked][0]);
        const field = el('Field').value, value = el('Value');
        const binding = `${field}:${picked.size === 1 ? selection?.recipient_id : ''}`;
        if (value.dataset.binding !== binding) {
            value.value = picked.size === 1 ? selection?.[field] || '' : '';
            value.dataset.binding = binding;
        }
    }

    function renderAction() {
        for (const action of actions) action.setAttribute('aria-pressed', String(action.dataset.irm === mode));
        const needsList = !['add', 'duplicates'].includes(mode);
        el('List').hidden = !needsList;
        el('Body').classList.toggle('irm-wide', !needsList);
        el('SelectVisible').hidden = el('Clear').hidden = mode === 'view';
        el('OrderLabel').hidden = mode !== 'view';
        const workflows = {
            correct: ['Correct data', 'Select one participant to edit a name or email, or select several to set their program.', form(`
                <label class="field">Field<select id="irmField"><option value="name">Name</option><option value="program">Program</option><option value="email">Explicit email</option></select></label>
                <label class="field">Replacement value<input id="irmValue" maxlength="254"></label>`)],
            add: ['Add participants', 'Add individual entries or paste several rows. Student IDs keep their exact text.', form(`
                <div id="irmAddRows"></div><div class="irm-tools"><button type="button" class="secondary" data-add-row>Add another row</button></div>
                <details><summary>Paste spreadsheet rows</summary><label class="field">Tab-separated rows in this order: Name, Student ID, Program, Explicit email<textarea id="irmPaste" rows="3" placeholder="Paste rows without a header"></textarea></label>
                <button type="button" class="secondary" data-paste-rows>Load pasted rows</button></details>`)],
            duplicates: ['Find duplicates', 'Matches use student IDs and addresses across the active roster.', `<div id="irmConflicts"></div>`],
            view: ['Filter and sort', 'This temporary view leaves saved roster order, participants, certificates, and delivery approvals unchanged.', ''],
            normalize: ['Normalize data', 'Choose formatting rules for the selected participants. Use Correct data for exact replacement values.', form(`
                <label class="irm-check"><input type="checkbox" data-normalize="name_capitalization"> Standardize name capitalization</label>
                <label class="irm-check"><input type="checkbox" data-normalize="email_whitespace"> Trim outer email spaces</label>`)],
            archive: ['Archive participants', 'Archived participants leave the active roster. Their IDs and delivery records are retained.', form(`
                <label class="irm-check"><input type="checkbox" id="irmArchiveIntent" required> I want to archive the selected participants.</label>`)],
        };
        const [title, description, controls] = workflows[mode];
        el('Work').innerHTML = `<h3>${title}</h3><p class="irm-description">${description}</p>${controls}`;
        if (mode === 'add') addRow();
        if (mode === 'duplicates') {
            el('Conflicts').innerHTML = state.conflicts.map(conflict => `<article class="irm-card">
                <strong>${conflict.field === 'student_id' ? 'Student ID' : 'Email'} · ${esc(conflict.value)}</strong>
                <p>${conflict.participants.map(row => `${esc(row.name)} <span class="mono">(${esc(row.student_id)})</span>`).join(', ')}</p></article>`).join('')
                || '<p>No duplicate student IDs or shared addresses found.</p>';
        }
        renderRows();
        updateDraft();
    }

    function command() {
        if (mode === 'add') {
            const participants = [...el('AddRows').children].map(row => Object.fromEntries([...row.querySelectorAll('[data-add]')].map(input => [input.dataset.add, input.value.trim()])));
            return {action: 'add', participants};
        }
        if (!picked.size) throw Error('Select at least one participant.');
        const payload = {action: mode, participant_ids: [...picked]};
        if (mode === 'correct') return {...payload, field: el('Field').value, value: el('Value').value.trim()};
        if (mode === 'archive') return {...payload, confirmed_intent: el('ArchiveIntent').checked};
        const fields = [...el('Work').querySelectorAll('[data-normalize]:checked')].map(input => input.dataset.normalize);
        if (!fields.length) throw Error('Choose at least one normalization rule.');
        return {...payload, fields};
    }

    function summaryCell(row) {
        if (!row) return '—';
        return `<strong>${esc(row.name)}</strong><small>${esc(row.program || 'No program')}</small>
            <small>Explicit email · ${esc(row.email || '—')}</small><small>Selected address · ${esc(row.selected_email || '—')}</small>
            <small>${esc(row.status)}${row.reason ? ` · ${esc(row.reason)}` : ''}</small>`;
    }

    function showPreview(result) {
        preview = result;
        const before = new Map(result.before.map(row => [row.recipient_id, row]));
        const after = new Map(result.after.filter(row => row.recipient_id != null).map(row => [row.recipient_id, row]));
        const pairs = result.before.map(row => [row, after.get(row.recipient_id)])
            .filter(([previous, next]) => JSON.stringify(previous) !== JSON.stringify(next));
        for (const row of result.after) if (!before.has(row.recipient_id)) pairs.push([null, row]);
        const {updated, added, removed, total} = result.counts;
        el('Counts').textContent = `${updated} updated · ${added} added · ${removed} archived · ${total} active after apply`;
        el('Diff').innerHTML = pairs.map(([previous, next]) => `<tr><th scope="row" class="mono">${esc((previous || next).student_id || 'No ID')}</th><td>${summaryCell(previous)}</td><td>${next ? summaryCell(next) : '<strong>Archived</strong><small>Delivery records and student ID retained</small>'}</td></tr>`).join('')
            || '<tr><td colspan="3">This action would leave the roster unchanged.</td></tr>';
        const warnings = pairs.filter(([, row]) => row?.reason).length;
        el('Warnings').hidden = !warnings;
        el('Warnings').textContent = `${warnings} affected ${participantWord(warnings)} ${warnings === 1 ? 'has' : 'have'} a review flag. Details appear in the After column.`;
        el('Preview').hidden = false;
        el('Approval').hidden = !pairs.length;
        el('Preview').scrollIntoView({block:'nearest'});
    }

    function request(path, body) {
        return api(`/api/events/${eventId}/roster/${path}`, {method:'POST', body:JSON.stringify(body)});
    }

    async function change(operation) {
        const id = eventId, expected = epoch;
        lock(true);
        status('Updating the roster…');
        let updated = false;
        try {
            await operation();
            if (expected !== epoch) return;
            updated = true;
            picked.clear();
            invalidate();
            $('#approvalCheck').checked = false;
            const previous = selected?.database_id;
            await loadEvent(id);
            if (eventId !== id) return;
            if (previous && current.recipients.some(row => row.database_id === previous)) selectRecipient(previous);
            else if (previous) {
                selected = qproposal = null;
                $('#recipientDetail').classList.add('hidden');
                $('#empty').classList.remove('hidden');
                $('#pdf').src = 'about:blank';
                renderRoster();
            }
            if (!el('Content').hidden) status('Roster updated.');
        } catch (error) {
            if (expected === epoch || (updated && eventId === id)) {
                invalidate();
                status(updated ? `Roster was saved. Reload the event to refresh the display. ${error.message}` : error.message, true);
            }
        } finally {
            if (expected === epoch) lock(false);
        }
    }

    for (const button of actions) button.onclick = () => {
        mode = button.dataset.irm;
        picked.clear();
        invalidate();
        status();
        renderAction();
    };
    for (const id of ['Search','Program','Filter','Order']) el(id).oninput = renderRows;
    el('SelectVisible').onclick = () => {
        const next = new Set([...picked, ...visibleRows().map(row => row.recipient_id)]);
        if (next.size > 500) { status('Select at most 500 participants per operation.', true); return; }
        picked = next;
        invalidate();
        renderRows();
        updateDraft();
    };
    el('Clear').onclick = () => { picked.clear(); invalidate(); renderRows(); updateDraft(); };
    el('Rows').onchange = event => {
        const id = Number(event.target.dataset.participant);
        if (!id) return;
        if (event.target.checked && picked.size >= 500) { event.target.checked = false; status('Select at most 500 participants per operation.', true); return; }
        if (event.target.checked) picked.add(id);
        else picked.delete(id);
        invalidate();
        renderRows();
        updateDraft();
        el('Rows').querySelector(`[data-participant="${id}"]`)?.focus();
    };
    el('Work').oninput = event => {
        if (event.target.id === 'irmField') fillCorrection();
        invalidate();
        updateDraft();
    };
    el('Work').onclick = event => {
        try {
            if (event.target.matches('[data-add-row]')) addRow();
            else if (event.target.matches('[data-remove-draft]')) {
                event.target.closest('.irm-addrow').remove();
                if (!el('AddRows').childElementCount) addRow();
            } else if (event.target.matches('[data-paste-rows]')) {
                const lines = el('Paste').value.replaceAll('\r\n', '\n').split('\n').filter(line => line.trim());
                const data = lines.map(line => line.split('\t'));
                if (!data.length || data.length > 500 || data.some(row => row.length < 2 || row.length > 4 || !row[0].trim() || !row[1].trim())) {
                    throw Error('Paste 1–500 tab-separated rows with a name and student ID on each row.');
                }
                const existing = [...el('AddRows').querySelectorAll('input')].some(input => input.value.trim());
                if (existing && !confirm('Replace the current draft rows with the pasted rows?')) return;
                el('AddRows').replaceChildren();
                for (const values of data) addRow(Object.fromEntries(fields.map(([name], i) => [name, values[i]?.trim()])));
            } else return;
            invalidate();
            updateDraft();
        } catch (error) { status(error.message, true, true, true); }
    };
    el('Work').onsubmit = async event => {
        event.preventDefault();
        if (!state || busy || draftRejected || draftIssue()) return;
        invalidate();
        const expected = epoch, expectedDraft = draft;
        try {
            const payload = command();
            lock(true);
            status('Preparing preview…');
            const result = await request('controls/preview', {version:state.version, command:payload});
            if (expected === epoch && expectedDraft === draft) { showPreview(result); status(); }
        } catch (error) {
            if (expected === epoch) {
                draftRejected = error.status === 422 || error.status === 400;
                updateDraft();
                status(error.message, true, true, true);
            }
        } finally { if (expected === epoch) lock(false); }
    };
    el('Approved').onchange = () => { el('Apply').disabled = !el('Approved').checked; };
    el('Preview').onsubmit = event => {
        event.preventDefault();
        if (busy || !preview || !el('Approved').checked) return;
        const {preview_id, version} = preview;
        change(() => request(`previews/${preview_id}/apply`, {approved:true, version}));
    };
    el('Undo').onclick = () => {
        if (busy || !state?.undo_revision || !confirm('Undo the last roster change for this event?')) return;
        const {undo_revision, version} = state;
        change(() => request(`revisions/${undo_revision}/undo`, {approved:true, version}));
    };
    return {load, clear};
})();
'''
