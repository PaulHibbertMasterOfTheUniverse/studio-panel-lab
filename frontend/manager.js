const displaySensor = 'sensor.studio_panel_lab_display';
const recoveryPrefix = 'automation.';
const pages = ['Room', 'Mac', 'Photos'];
const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (character) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[character]);

class StudioPanelLabManager extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode: 'open'});
    this.selection = {};
    this.pending = false;
    this.message = '';
    this.shadowRoot.addEventListener('change', ({target}) => {
      if (target.name) this.selection[target.name] = target.value;
    });
    this.shadowRoot.addEventListener('click', ({target}) => {
      const button = target.closest('button[data-action]');
      if (button) this.perform(button.dataset.action, button.dataset.target, button.dataset.kind, button.dataset.enabled);
    });
  }

  setConfig(config) {
    this.defaultEcho = config.default_echo;
    this.recovery = config.recovery || {};
    this.layoutDefaults = config.layout_defaults;
    this.render();
  }

  set hass(value) {
    this.home = value;
    this.render();
  }

  async perform(action, target, kind, enabled) {
    if (this.pending || !this.home) return;
    if (action === 'protection') { await this.editRecoveryProtection(); return; }
    if (action === 'doorbell') { await this.editDoorbell(); return; }
    if (action === 'voice') { await this.editVoiceControl(); return; }
    if (action === 'routines') { await this.editRoutines(); return; }
    if (action === 'layout') { await this.editLayout(target); return; }
    this.pending = true;
    this.message = '';
    this.render();
    try {
      if (action === 'retry-recovery') {
        await this.home.callWS({type:'studio_panel_lab/recovery', retry:target});
        this.message = 'Recovery checked. If the connection is healthy, enabled recovery will try again.';
      } else if (action === 'page') {
        await this.home.callService('studio_panel_lab', 'show_page', {
          echo_show: target, page: this.selection[target] || '1',
        });
        this.message = 'Page requested.';
      } else if (action === 'chime') {
        await this.home.callWS({
          type: 'studio_panel_lab/chime', echo_show: target, kind, enabled: enabled !== 'true',
        });
      } else if (action === 'recovery') {
        const state = this.home.states[target]?.state;
        if (!['on', 'off'].includes(state)) throw new Error('Recovery automation is unavailable.');
        await this.home.callService('automation', state === 'on' ? 'turn_off' : 'turn_on', {entity_id: target});
        this.message = state === 'on' ? 'Recovery disabled.' : 'Recovery enabled.';
      } else if (action === 'register') {
        const {echo, fingerprint} = this.selection;
        if (!echo || !fingerprint) throw new Error('Choose an Echo and its discovered display.');
        await this.home.callService('studio_panel_lab', 'register_display', {echo_show: echo, fingerprint});
        this.selection.fingerprint = '';
        this.message = 'Echo registered. Its status appears after the next check-in.';
      }
    } catch (error) {
      this.message = error?.message || 'Home Assistant could not complete this action.';
    } finally {
      this.pending = false;
      this.render();
    }
  }

  async editRecoveryProtection() {
    if (this.shadowRoot.querySelector('dialog')) return;
    const dialog = document.createElement('dialog');
    dialog.innerHTML = `<style>dialog{width:min(650px,90vw);max-height:85vh;background:var(--card-background-color);color:var(--primary-text-color);border-radius:14px;padding:22px}dialog::backdrop{background:#0009}label{display:block;margin:12px 0}input[type=url]{width:95%;padding:8px}button{margin:8px;padding:10px}</style>
      <h2>Recovery protection</h2><p>Connection failures pause automatic reopening without speaking on the Echo. Recovery resumes after two healthy silent checks. A failed launch pauses periodic retries; a fresh dashboard check-in, room entry, Echo reconnection or Retry recovery can rearm it. Startup waits for dependencies to settle.</p>
      <h3>Startup and room entry</h3><p>Select each Echo’s recovery automation to supervise it after startup. Choose an optional room presence sensor to retry when someone enters. The automation’s existing on/off switch is respected.</p><div class="recovery-rooms"></div>
      <h3>Phone alerts</h3><div class="phones"></div>
      <label>Public Home Assistant address (blank uses Nabu Casa or your configured external address)<input class="url" type="url" placeholder="https://your-home-assistant-address"></label>
      <label><input class="local" type="checkbox"> Check the local Skill Host app (turn off for AWS Lambda hosting)</label>
      <p class="problem"></p><div class="paused-displays"></div><p role="status">Loading…</p><button class="save">Save</button><button class="close">Close</button>`;
    this.shadowRoot.append(dialog);dialog.showModal();
    dialog.addEventListener('close',()=>{dialog.remove();this.render();});
    dialog.querySelector('.close').onclick=()=>dialog.close();
    const status=dialog.querySelector('[role=status]');
    try {
      const config=await this.home.callWS({type:'studio_panel_lab/recovery'});
      dialog.querySelector('.phones').innerHTML=config.available_phones.map(id=>`<label><input type="checkbox" value="${escapeHtml(id)}"${config.notify_services.includes(id)?' checked':''}> ${escapeHtml(id.replace('notify.mobile_app_','').replaceAll('_',' '))}</label>`).join('') || '<p>No Companion phone notification service is available. Add your phone with the Home Assistant Companion app. A Home Assistant notification is always created.</p>';
      const roomRows=dialog.querySelector('.recovery-rooms');
      const automationMap={...this.recovery,...config.recovery_automations};
      const presenceMap=config.presence_sensors || {};
      for (const echo of config.known_echoes || Object.keys(automationMap)) {
        const row=document.createElement('fieldset');row.dataset.echo=echo;
        const legend=document.createElement('legend');legend.textContent=this.home.states[echo]?.attributes.friendly_name || echo;row.append(legend);
        for (const [kind,domain,label,selected] of [['automation','automation.','Recovery automation',automationMap[echo]],['presence','binary_sensor.','Room presence sensor',presenceMap[echo]]]) {
          const field=document.createElement('label');field.textContent=label+' ';
          const select=document.createElement('select');select.className=kind;select.setAttribute('aria-label',label+' for '+legend.textContent);
          select.add(new Option('None',''));
          for (const [id,state] of Object.entries(this.home.states).filter(([id])=>id.startsWith(domain))) select.add(new Option(state.attributes.friendly_name || id,id));
          select.value=selected || '';field.append(select);row.append(field);
        }
        roomRows.append(row);
      }
      dialog.querySelector('.url').value=config.public_url;
      dialog.querySelector('.local').checked=config.check_local_host;
      dialog.querySelector('.problem').textContent=config.problem || (Object.keys(config.blocked).length ? 'One or more displays are paused; retry them below.' : 'No outage is currently recorded.');
      const paused=dialog.querySelector('.paused-displays');
      for (const [echo,reason] of Object.entries(config.blocked)) {
        const row=document.createElement('p');
        const label=this.home.states[echo]?.attributes?.friendly_name || echo;
        row.textContent=label + ': ' + reason + ' ';
        const retry=document.createElement('button');retry.textContent='Retry recovery for ' + label;
        retry.onclick=async()=>{
          retry.disabled=true;
          try {await this.home.callWS({type:'studio_panel_lab/recovery',retry:echo});row.textContent=label + ': recovery checked. Enabled recovery will try again when healthy.';}
          catch(error){status.textContent=error.message || 'Could not retry recovery.';retry.disabled=false;}
        };
        row.append(retry);paused.append(row);
      }
      status.textContent='Choose which phones receive one alert per outage. Phone delivery needs working internet access.';
      dialog.querySelector('.save').onclick=async()=>{
        try {await this.home.callWS({type:'studio_panel_lab/recovery',config:{recovery_automations:Object.fromEntries([...roomRows.children].filter(r=>r.querySelector('.automation').value).map(r=>[r.dataset.echo,r.querySelector('.automation').value])),presence_sensors:Object.fromEntries([...roomRows.children].filter(r=>r.querySelector('.presence').value).map(r=>[r.dataset.echo,r.querySelector('.presence').value])),notify_services:[...dialog.querySelectorAll('.phones input:checked')].map(x=>x.value),public_url:dialog.querySelector('.url').value.trim(),check_local_host:dialog.querySelector('.local').checked}});status.textContent='Saved.';} catch(error){status.textContent=error.message||'Could not save.';}
      };
    } catch(error){status.textContent=error.message||'Update the integration to use recovery protection.';}
  }

  async editVoiceControl() {
    if (this.shadowRoot.querySelector('dialog')) return;
    const dialog = document.createElement('dialog');
    dialog.innerHTML = `<style>dialog{width:min(760px,94vw);max-height:88vh;box-sizing:border-box;background:var(--card-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color);border-radius:14px;padding:20px}dialog::backdrop{background:#0009}.list{max-height:45vh;overflow:auto}.entity[hidden]{display:none!important}.entity{display:grid;grid-template-columns:24px 1fr;gap:6px;padding:8px;border-bottom:1px solid var(--divider-color)}.entity input.aliases{grid-column:2}input,select,button{font:inherit;padding:7px}input.aliases{width:95%;background:transparent;color:inherit}button{margin:6px}small{display:block}</style>
      <h2>Smart-home voice control</h2><p>Choose Home Assistant to control selected entities directly, or Alexa to use your existing Alexa devices and commands.</p>
      <label>Provider <select class="provider"><option value="alexa">Alexa</option><option value="home_assistant">Home Assistant directly</option></select></label>
      <p>Direct mode only controls selected entities. Unsupported or ambiguous commands fail without falling back to Alexa. Unlocking and disarming are excluded.</p>
      <button class="import" type="button">Add entities exposed to Alexa</button><button class="none" type="button">Clear selection</button>
      <label>Search entities <input class="search" type="search"></label><p class="count"></p><div class="list"></div>
      <p role="status">Loading…</p><button class="save" type="button">Save</button><button class="close" type="button">Close</button>`;
    this.shadowRoot.append(dialog);
    dialog.addEventListener('close', () => {dialog.remove(); this.render();});
    dialog.querySelector('.close').onclick = () => dialog.close();
    dialog.showModal();
    const status = dialog.querySelector('[role=status]');
    try {
      const settings = await this.home.callWS({type:'studio_panel_lab/voice_control'});
      const selected = new Set(settings.entities);
      dialog.querySelector('.provider').value = settings.provider;
      const rows = Object.entries(this.home.states).sort(([a,x],[b,y]) => (x.attributes.friendly_name||a).localeCompare(y.attributes.friendly_name||b));
      dialog.querySelector('.list').innerHTML = rows.map(([id,state])=>`<label class="entity" data-id="${escapeHtml(id)}"><input class="selected" type="checkbox"${selected.has(id)?' checked':''}><span>${escapeHtml(state.attributes.friendly_name||id)}<small>${escapeHtml(id)} · ${escapeHtml(state.state)}</small></span><input class="aliases" aria-label="Additional aliases for ${escapeHtml(id)}" placeholder="Additional aliases, separated by semicolons" value="${escapeHtml((settings.aliases[id]||[]).join('; '))}"></label>`).join('');
      const count = () => dialog.querySelector('.count').textContent = `${dialog.querySelectorAll('.selected:checked').length} entities selected`;
      dialog.querySelector('.list').onchange = count;
      dialog.querySelector('.search').oninput = ({target}) => {const query=target.value.toLowerCase();dialog.querySelectorAll('.entity').forEach(row=>row.hidden=!row.textContent.toLowerCase().includes(query));};
      dialog.querySelector('.none').onclick = () => {dialog.querySelectorAll('.selected').forEach(x=>x.checked=false);count();};
      dialog.querySelector('.import').onclick = async () => {
        try {
          const result = await this.home.callWS({type:'homeassistant/expose_entity/list'});
          let added=0;
          for (const row of dialog.querySelectorAll('.entity')) {
            if (result.exposed_entities?.[row.dataset.id]?.['cloud.alexa'] === true) {row.querySelector('.selected').checked=true;added++;}
          }
          status.textContent=`Imported ${added} explicitly Alexa-exposed Home Assistant entities. Alexa-only devices outside Home Assistant cannot be imported.`; count();
        } catch(error) { status.textContent=error.message||'Could not read Alexa exposure settings.'; }
      };
      dialog.querySelector('.save').onclick = async () => {
        const entities=[], aliases={};
        for (const row of dialog.querySelectorAll('.entity')) {
          if (!row.querySelector('.selected').checked) continue;
          entities.push(row.dataset.id);
          const names=row.querySelector('.aliases').value.split(';').map(x=>x.trim()).filter(Boolean);
          if(names.length) aliases[row.dataset.id]=names;
        }
        try {await this.home.callWS({type:'studio_panel_lab/voice_control',settings:{provider:dialog.querySelector('.provider').value,entities,aliases}});status.textContent='Saved. Changes apply immediately.';} catch(error){status.textContent=error.message||'Could not save settings.';}
      };
      count(); status.textContent='Additional aliases supplement Home Assistant entity aliases. Select specific devices or existing groups; selecting a group controls its members.';
    } catch(error) {status.textContent=error.message||'Could not load voice control settings.';dialog.querySelector('.save').disabled=true;}
  }

  async editDoorbell() {
    if (this.shadowRoot.querySelector('dialog')) return;
    const dialog = document.createElement('dialog');
    dialog.innerHTML = `<style>
      dialog{box-sizing:border-box;width:min(650px,96vw);max-height:88vh;border:1px solid var(--divider-color);
        background:var(--card-background-color);color:var(--primary-text-color);border-radius:16px;padding:22px}
      dialog::backdrop{background:#0009} form{display:grid;gap:16px}
      label{display:grid;gap:6px} .check{display:flex;gap:10px;align-items:center}
      fieldset{border:1px solid var(--divider-color);border-radius:10px;display:grid;gap:10px}
      input{font:inherit;padding:8px;color:inherit;background:transparent;border:1px solid var(--divider-color);border-radius:8px}
      .buttons{display:flex;gap:10px}
    </style><h1>Doorbell takeover</h1><p>Show a full-screen camera on a doorbell press, person detection, or both, then return to a dashboard page.</p>
      <p role="status">Loading settings…</p><form hidden>
      <label class="check"><input name="enabled" type="checkbox"> Enable doorbell takeover</label>
      <fieldset><legend>Open camera when</legend>
      <label class="check"><input name="ring_enabled" type="checkbox"> Doorbell pressed</label>
      <label>Doorbell trigger <select name="trigger"></select></label>
      <label>Trigger state <input name="trigger_state" value="on" maxlength="64" required></label>
      <small>For a binary sensor or helper, enter the ringing state (usually on). An event entity triggers on each new event.</small>
      <label class="check"><input name="person_enabled" type="checkbox"> Person detected</label>
      <label>Person-detection sensor <select name="person_trigger"></select></label>
      <small>Choose the camera’s person-detection sensor, rather than general motion. A new off-to-on detection opens the camera.</small></fieldset>
      <label>Camera <select name="camera"></select></label>
      <fieldset><legend>Target Echo Shows</legend><div class="targets"></div></fieldset>
      <label>Zoom (%) <input name="zoom" type="number" min="100" max="200" step="1" value="125" required></label>
      <label>Display duration (seconds) <input name="duration" type="number" min="5" max="300" step="1" value="30" required></label>
      <label>Return dashboard <select name="return_page">${pages.map((page,i)=>`<option value="${i+1}">${escapeHtml(page)}</option>`).join('')}</select></label>
      <small>Another selected trigger restarts the timer. Disable any older doorbell takeover automation when switching to these settings.</small>
      <div class="buttons"><button type="submit">Save settings</button><button class="secondary close" type="button">Close</button></div>
      </form>`;
    this.shadowRoot.append(dialog);
    dialog.addEventListener('close', () => {dialog.remove(); this.render();});
    dialog.querySelector('.close').onclick = () => dialog.close();
    dialog.showModal();
    const status = dialog.querySelector('[role=status]');
    const form = dialog.querySelector('form');
    const field = name => form.elements.namedItem(name);
    const ws = data => this.home.callWS({type:'studio_panel_lab/doorbell', ...data});
    try {
      const result = await ws({});
      const config = result.config;
      const picker = (name, domains) => {
        const selected = config[name];
        const entries = Object.entries(this.home.states).filter(([id]) => domains.includes(id.split('.')[0]));
        if(selected && !entries.some(([id])=>id===selected)) entries.push([selected,{attributes:{friendly_name:'Unavailable: '+selected}}]);
        field(name).innerHTML = '<option value="">Choose an entity</option>' + entries
          .sort(([,a],[,b])=>(a.attributes.friendly_name||'').localeCompare(b.attributes.friendly_name||''))
          .map(([id,state])=>`<option value="${escapeHtml(id)}">${escapeHtml(state.attributes.friendly_name||id)}</option>`).join('');
        field(name).value = selected || '';
      };
      picker('trigger',['binary_sensor','input_boolean','event']);
      picker('person_trigger',['binary_sensor','input_boolean']);
      picker('camera',['camera']);
      field('enabled').checked = config.enabled;
      field('ring_enabled').checked = config.ring_enabled !== false;
      field('person_enabled').checked = config.person_enabled === true;
      const updateTriggers = () => {
        const ring = field('ring_enabled').checked;
        const person = field('person_enabled').checked;
        field('trigger').disabled = !ring;
        field('trigger_state').disabled = !ring;
        field('trigger').required = ring && field('enabled').checked;
        field('person_trigger').disabled = !person;
        field('person_trigger').required = person && field('enabled').checked;
      };
      ['enabled','ring_enabled','person_enabled'].forEach(name=>field(name).onchange=updateTriggers);
      updateTriggers();
      ['trigger_state','zoom','duration','return_page'].forEach(name=>field(name).value=config[name]);
      dialog.querySelector('.targets').innerHTML = [...new Set([...result.targets,...config.targets])].map(id=>
        `<label class="check"><input type="checkbox" name="target" value="${escapeHtml(id)}"${config.targets.includes(id)?' checked':''}>
        ${escapeHtml(this.home.states[id]?.attributes.friendly_name||id)}</label>`).join('') || '<p>Register an Echo Show first.</p>';
      form.hidden = false;
      status.textContent = result.camera_allowed ? '' : 'Camera access is disabled in the integration configuration.';
      form.onsubmit = async event => {
        event.preventDefault();
        const save = form.querySelector('[type=submit]');
        save.disabled = true;
        try {
          if(field('enabled').checked && !field('ring_enabled').checked && !field('person_enabled').checked) {
            throw new Error('Select doorbell press, person detected, or both.');
          }
          await ws({config:{enabled:field('enabled').checked, trigger:field('trigger').value||null,
            ring_enabled:field('ring_enabled').checked, person_enabled:field('person_enabled').checked,
            person_trigger:field('person_trigger').value||null,
            trigger_state:field('trigger_state').value.trim(), camera:field('camera').value||null,
            targets:[...form.querySelectorAll('[name=target]:checked')].map(input=>input.value),
            zoom:Number(field('zoom').value), duration:Number(field('duration').value), return_page:Number(field('return_page').value)}});
          status.textContent = 'Doorbell settings saved.';
        } catch(error) {status.textContent = error?.message || 'Could not save doorbell settings.';}
        finally {save.disabled = false;}
      };
    } catch(error) {status.textContent = error?.message || 'Update the Studio Panel Lab integration to use doorbell settings.';}
  }

  async editRoutines() {
    if (this.shadowRoot.querySelector('dialog')) return;
    const actions = {
      input_button: {press: 'Press button'},
      input_boolean: {turn_on: 'Turn on', turn_off: 'Turn off'},
      light: {turn_on: 'Turn on', turn_off: 'Turn off', brightness: 'Set brightness'},
      switch: {turn_on: 'Turn on', turn_off: 'Turn off'},
      cover: {open_cover: 'Open', close_cover: 'Close', set_cover_position: 'Set position'},
      fan: {turn_on: 'Turn on', turn_off: 'Turn off'},
      scene: {turn_on: 'Activate scene'},
      script: {turn_on: 'Run script'},
    };
    const entities = Object.entries(this.home.states)
      .filter(([id]) => Object.hasOwn(actions, id.split('.')[0]))
      .sort(([a, x], [b, y]) => (x.attributes.friendly_name || a).localeCompare(y.attributes.friendly_name || b));
    const dialog = document.createElement('dialog');
    dialog.innerHTML = `<style>
      dialog{box-sizing:border-box;width:min(720px,96vw);max-height:88vh;border:1px solid var(--divider-color);
        background:var(--card-background-color);color:var(--primary-text-color);border-radius:16px;padding:22px}
      dialog::backdrop{background:#0009}
      form,.steps{display:grid;gap:10px} .routine-row,.routine-buttons{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
      .routine-row select{flex:1;min-width:125px} dialog input{font:inherit;color:inherit;background:transparent;
        border:1px solid var(--divider-color);border-radius:8px;padding:8px}
      dialog input[type=number]{width:5em}
    </style><h1>Routines</h1>
      <p>On your Echo, say “Alexa, run routine” followed by the trigger phrase.</p>
      <label>Saved routine <select class="saved"></select></label>
      <form>
        <label>Run on <select class="routine-echo"></select></label><p>Choose this Echo for room-specific actions. The same phrase can have different actions on each Echo. Shared routines apply to every Echo. Disable Alexa routines with the same trigger phrase if they intercept it.</p>
        <label>Trigger phrase <input class="phrase" required maxlength="100" placeholder="Chill out mode"></label>
        <div class="steps"></div>
        <div class="routine-buttons">
          <button type="button" class="secondary add">Add action</button>
          <button type="submit">Save routine</button>
          <button type="button" class="secondary delete" hidden>Delete routine</button>
          <button type="button" class="secondary close">Close</button>
        </div>
      </form><p role="status">Loading routines…</p>`;
    this.shadowRoot.append(dialog);
    dialog.addEventListener('close', () => { dialog.remove(); this.render(); });
    dialog.querySelector('.close').onclick = () => dialog.close();
    dialog.showModal();
    const form = dialog.querySelector('form');
    const saved = dialog.querySelector('.saved');
    const phrase = dialog.querySelector('.phrase');
    const scope = dialog.querySelector('.routine-echo');
    scope.replaceChildren(new Option('All Echo Shows (shared)', ''), ...Object.entries(this.home.states)
      .filter(([id])=>id.startsWith('media_player.')).map(([id,state])=>new Option(state.attributes.friendly_name || id,id)));
    const identity = r => JSON.stringify([r.phrase,r.echo_show || '']);
    const steps = dialog.querySelector('.steps');
    const status = dialog.querySelector('[role=status]');
    const remove = dialog.querySelector('.delete');
    const add = dialog.querySelector('.add');
    const ws = (data = {}) => this.home.callWS({type: 'studio_panel_lab/routines', ...data});
    let routines = [];
    const option = (value, name) => new Option(name, value);
    const addStep = (step = {}) => {
      if (steps.children.length >= 12) return;
      const row = document.createElement('div');
      row.className = 'routine-row';
      row.innerHTML = `<select aria-label="Device or scene" required></select>
        <select aria-label="Action" required></select>
        <input type="number" aria-label="Percentage" min="0" max="100" step="1">
        <button type="button" class="secondary">Remove action</button>`;
      const [entity, action, level, deleteStep] = row.children;
      entity.replaceChildren(option('', 'Choose a device, scene or script'),
        ...entities.map(([id, state]) => option(id, state.attributes.friendly_name ? `${state.attributes.friendly_name} (${id})` : id)));
      if (step.entity_id && !entities.some(([id]) => id === step.entity_id)) {
        entity.add(option(step.entity_id, step.entity_id + ' (unavailable)'));
      }
      const filter = document.createElement('input');
      filter.placeholder = 'Search entities';
      filter.setAttribute('aria-label', 'Search entities');
      row.prepend(filter);
      filter.oninput = () => {
        const selected = entity.value;
        const query = filter.value.trim().toLowerCase();
        const options = entities.filter(([id, state]) => id === selected ||
          id.includes(query) || (state.attributes.friendly_name || '').toLowerCase().includes(query));
        entity.replaceChildren(option('', 'Choose a device, scene or script'),
          ...options.map(([id, state]) => option(id, state.attributes.friendly_name ? `${state.attributes.friendly_name} (${id})` : id)));
        entity.value = selected;
      };
      entity.value = step.entity_id || '';
      const showLevel = () => {
        level.hidden = !['brightness', 'set_cover_position'].includes(action.value);
        level.required = !level.hidden;
      };
      const showActions = (selected) => {
        const choices = actions[entity.value.split('.')[0]] || {};
        action.replaceChildren(option('', 'Choose an action'),
          ...Object.entries(choices).map(([value, label]) => option(value, label)));
        action.value = selected || (Object.keys(choices).length === 1 ? Object.keys(choices)[0] : '');
        showLevel();
      };
      showActions(step.action);
      level.value = step.level ?? '';
      entity.onchange = () => { level.value = ''; showActions(); };
      action.onchange = showLevel;
      deleteStep.onclick = () => { row.remove(); add.disabled = false; };
      steps.append(row);
      add.disabled = steps.children.length >= 12;
    };
    const edit = () => {
      const routine = routines.find(r => identity(r) === saved.value);
      scope.value = routine?.echo_show || '';
      phrase.value = routine?.phrase || '';
      remove.hidden = !routine;
      steps.replaceChildren();
      add.disabled = false;
      for (const step of routine?.steps || [{}]) addStep(step);
    };
    const refresh = (items, selected = '') => {
      routines = items.sort((a, b) => a.phrase.localeCompare(b.phrase));
      saved.replaceChildren(option('', 'New routine'), ...routines.map(r => option(identity(r), r.phrase + ' — ' + (r.echo_show ? (this.home.states[r.echo_show]?.attributes.friendly_name || r.echo_show) : 'Shared'))));
      saved.value = selected;
      edit();
    };
    const update = async (data, selected, message) => {
      if (form.inert) return;
      form.inert = true;
      saved.disabled = true;
      try {
        refresh(await ws(data), selected);
        status.textContent = message;
      } catch (error) {
        status.textContent = error?.message || 'Home Assistant could not save the routine.';
      } finally {
        form.inert = false;
        saved.disabled = false;
      }
    };
    saved.onchange = edit;
    add.onclick = () => addStep();
    remove.onclick = () => {
      if (saved.value && confirm(`Delete “${saved.value}”?`)) {
        const [name,echo] = JSON.parse(saved.value);
        void update({delete: name, ...(echo ? {echo_show:echo} : {})}, '', 'Routine deleted.');
      }
    };
    form.onsubmit = (event) => {
      event.preventDefault();
      const name = phrase.value.trim();
      if (!name || !steps.children.length) {
        status.textContent = 'Enter a trigger phrase and add at least one action.';
        return;
      }
      const actionSteps = Array.from(steps.children, ({children: [, entity, action, level]}) => ({
        entity_id: entity.value, action: action.value, ...(level.hidden ? {} : {level: Number(level.value)}),
      }));
      void update({
        ...(saved.value ? {original: JSON.parse(saved.value)[0], ...(JSON.parse(saved.value)[1] ? {original_echo_show:JSON.parse(saved.value)[1]} : {})} : {}), routine: {phrase: name, steps: actionSteps, ...(scope.value ? {echo_show:scope.value} : {})},
      }, JSON.stringify([name,scope.value]), 'Routine saved.');
    };
    form.inert = true;
    saved.disabled = true;
    try {
      refresh(await ws());
      form.inert = false;
      saved.disabled = false;
      status.textContent = '';
    } catch (error) {
      form.inert = false;
      form.querySelectorAll('button:not(.close), input, select').forEach((control) => { control.disabled = true; });
      status.textContent = error?.message || 'Could not load routines.';
    }
  }

  async editLayout(echo) {
    if (this.shadowRoot.querySelector('dialog')) return;
    const dialog = document.createElement('dialog');
    dialog.innerHTML = `<style>
      dialog{box-sizing:border-box;width:min(730px,96vw);max-height:88vh;border:1px solid var(--divider-color);
        background:var(--card-background-color);color:var(--primary-text-color);border-radius:16px;padding:22px}
      dialog::backdrop{background:#0009} dialog h2{margin:16px 0 8px}
      dialog .row{display:flex;gap:8px;align-items:center;margin:7px 0;flex-wrap:wrap}
      dialog .row select{flex:2;min-width:120px} dialog input[type=text]{flex:1;min-width:110px;
        background:transparent;color:inherit;border:1px solid var(--divider-color);padding:9px;border-radius:8px}
      .entity-picker{position:relative;flex:2;min-width:140px;max-width:100%}
      .entity-picker summary{cursor:pointer;border:1px solid var(--divider-color);border-radius:10px;
        padding:10px 12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .picker-menu{padding:8px;border:1px solid var(--divider-color);border-radius:10px;margin-top:4px}
      .picker-menu input{box-sizing:border-box;width:100%;padding:8px;background:transparent;color:inherit;
        border:1px solid var(--divider-color);border-radius:8px}
      .picker-results{max-height:180px;overflow:auto;margin-top:5px}
      .picker-results button{display:block;width:100%;border-radius:5px;text-align:left;background:transparent;color:inherit}
      .picker-results button:is(:hover,:focus-visible,[aria-pressed=true]){background:var(--secondary-background-color)}
      dialog button{min-height:36px} dialog button:disabled{opacity:.35}
    </style><h1>Edit display layout</h1><div class="layout-fields">Loading layout…</div>
      <p role="status"></p><div class="row"><button type="button" class="save" disabled>Save layout</button>
      <button type="button" class="secondary reopen" disabled>Reopen on this Echo</button>
      <button type="button" class="secondary close">Close</button></div>`;
    this.shadowRoot.append(dialog);
    dialog.addEventListener('close', () => { dialog.remove(); this.render(); });
    dialog.querySelector('.close').onclick = () => dialog.close();
    const reopen = dialog.querySelector('.reopen');
    reopen.onclick = async () => {
      reopen.disabled = true;
      try {
        const result = await this.home.callWS({type: 'studio_panel_lab/layout', echo_show: echo, apply: true});
        dialog.querySelector('[role=status]').textContent = result.in_place
          ? 'Layout update queued on the Echo.' : 'Alexa launch requested.';
      } catch (error) {
        dialog.querySelector('[role=status]').textContent = error?.message || 'Could not reopen the display.';
      } finally {
        reopen.disabled = false;
      }
    };
    dialog.showModal();
    const fields = dialog.querySelector('.layout-fields');
    const status = dialog.querySelector('[role=status]');
    const request = {type: 'studio_panel_lab/layout', echo_show: echo};
    try {
      const config = await this.home.callWS(request);
      if (!config) throw new Error('This Echo has no saved configuration.');
      const layout = config;
      const states = this.home.states;
      const picker = (domains, current, empty, label, name = '') => {
        const title = current ? states[current]?.attributes.friendly_name || current : empty;
        return `<details class="entity-picker" data-domains="${domains.join(',')}" data-empty="${escapeHtml(empty)}">
          <summary aria-label="${escapeHtml(label)}">${escapeHtml(title)}</summary>
          <input type="hidden" name="${name}" value="${escapeHtml(current || '')}">
          <div class="picker-menu">
            <input type="search" aria-label="Search entities" placeholder="Search entities…" autocomplete="off">
            <div class="picker-results"></div>
          </div>
        </details>`;
      };
      const slots = (key, domains, length = 6) => Array.from({length}, (_, i) => {
        const slot = layout[key]?.[i] || {};
        return `<div class="row" data-slot="${key}">
          ${picker(domains,slot.entity_id,'Unused slot',`${key} slot ${i + 1}`)}
          <input type="text" aria-label="Slot label" maxlength="40" value="${escapeHtml(slot.label || '')}" placeholder="Name on Echo">
          ${key === 'quick_actions' ? `<fieldset data-lock-permissions${slot.entity_id?.startsWith('lock.') ? '' : ' hidden'}>
            <legend>Allow this Echo to</legend>
            <label><input type="checkbox" data-lock-action="lock"${slot.lock_permissions?.lock ? ' checked' : ''}> Lock</label>
            <label><input type="checkbox" data-lock-action="unlock"${slot.lock_permissions?.unlock ? ' checked' : ''}> Unlock</label>
          </fieldset>` : ''}
        </div>`;
      }).join('');
      const order = [...layout.pages, ...[1,2,3].filter(page=>!layout.pages.includes(page))];
      fields.innerHTML = `<p>${escapeHtml(states[echo]?.attributes.friendly_name || echo)}</p>
        ${config.inherited ? '<p>This display uses the shared layout. Saving here gives it its own layout.</p>' : ''}
        <h2>Room controls</h2>${slots('controls',['light','cover','switch'])}
        <h2>Quick buttons</h2>
        <p>Choose up to three actions above the camera. Choose Lock or Unlock permissions for each lock, then save the layout.</p>
        ${slots('quick_actions',['lock','script','scene','input_button'],3)}
        <h2>Playback and volume</h2>
        <label>Spotify playback</label>
        ${picker(['media_player'],layout.spotify_player,'This Echo Show','Spotify playback target','spotify_player')}
        <label>Spotify Connect name or ID <input name="spotify_connect_name" type="text" maxlength="128"
          value="${escapeHtml(layout.spotify_connect_name || '')}" placeholder="Use the selected player’s name"></label>
        <label>Volume slider</label>
        ${picker(['media_player'],layout.volume_player,'This Echo Show','Volume slider target','volume_player')}
        <h2>Camera</h2><div class="row">${picker(['camera'],layout.camera,'No camera','Camera','camera')}
        <select name="camera_rotation" aria-label="Camera rotation">${[
          ['auto','Auto rotation'],['0','0°'],['90','90° clockwise'],['180','180°'],['270','90° anticlockwise'],
        ].map(([value,label])=>`<option value="${value}"${value===(layout.camera_rotation||'auto')?' selected':''}>${label}</option>`).join('')}</select></div>
        <div class="row">
          <label><input type="checkbox" name="camera_dewarp"${layout.camera_dewarp?' checked':''}> Fisheye correction</label>
          <label><input type="checkbox" name="camera_fill_preview"${layout.camera_fill_preview?' checked':''}> Fill preview</label>
        </div>
        <h2>Shortcuts</h2>${slots('scripts',['script'])}
        <h2>Pages</h2><p>Page numbers stay fixed in automations.</p>
        <div class="page-order">${order.map(page=>`<div class="row" data-page="${page}">
        <label><input type="checkbox"${layout.pages.includes(page)?' checked':''}> Page ${page} · ${pages[page-1]}</label>
        <button type="button" class="secondary" data-move="up" aria-label="Move page ${page} up">↑</button>
        <button type="button" class="secondary" data-move="down" aria-label="Move page ${page} down">↓</button></div>`).join('')}</div>`;
      let openPicker;
      for (const menu of fields.querySelectorAll('.entity-picker')) {
        const filter = menu.querySelector('input[type=search]');
        const selected = menu.querySelector('input[type=hidden]');
        const results = menu.querySelector('.picker-results');
        const domains = menu.dataset.domains.split(',');
        const entities = Object.entries(states).filter(([id]) => domains.includes(id.split('.')[0]))
          .map(([id, entity]) => [id, entity.attributes.friendly_name || id])
          .sort((first, second) => first[1].localeCompare(second[1]));
        const draw = () => {
          const query = filter.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
          const choices = query.length ? entities.filter(([id, label]) =>
            query.every(term => `${label} ${id}`.toLowerCase().includes(term)))
            : [['', menu.dataset.empty], ...entities];
          results.replaceChildren();
          for (const [id, label] of choices) {
            const option = document.createElement('button');
            option.type = 'button';
            option.textContent = label;
            option.title = id;
            option.setAttribute('aria-pressed', String(id === selected.value));
            option.onclick = () => {
              const permissions = menu.closest('[data-slot]')?.querySelector('[data-lock-permissions]');
              if (permissions && selected.value !== id) {
                permissions.hidden = !id.startsWith('lock.');
                for (const checkbox of permissions.querySelectorAll('input')) checkbox.checked = false;
              }
              selected.value = id;
              menu.querySelector('summary').textContent = label;
              menu.open = false;
              menu.querySelector('summary').focus();
            };
            results.append(option);
          }
          if (!choices.length) results.textContent = 'No matching entities';
        };
        filter.addEventListener('input', draw);
        menu.addEventListener('toggle', () => {
          if (!menu.open) return;
          if (openPicker && openPicker !== menu) openPicker.open = false;
          openPicker = menu;
          filter.value = '';
          draw();
          filter.focus();
        });
        menu.addEventListener('keydown', event => {
          if (event.key !== 'Escape' || !menu.open) return;
          event.preventDefault();
          event.stopPropagation();
          menu.open = false;
          menu.querySelector('summary').focus();
        });
      }
      fields.querySelector('.page-order').onclick = ({target}) => {
        const move = target.dataset.move;
        const row = target.closest('[data-page]');
        if (move === 'up' && row.previousElementSibling) row.previousElementSibling.before(row);
        if (move === 'down' && row.nextElementSibling) row.nextElementSibling.after(row);
        if (move) target.focus();
      };
      const save = dialog.querySelector('.save');
      save.disabled = false;
      reopen.disabled = false;
      save.onclick = async () => {
        save.disabled = true;
        const readSlots = key => [...fields.querySelectorAll(`[data-slot="${key}"]`)].flatMap(row => {
          const id = row.querySelector('input[type=hidden]').value;
          if (!id) return [];
          const label = row.querySelector('input[type=text]').value.trim() || states[id]?.attributes.friendly_name || id;
          const slot = {entity_id:id,label:label.slice(0,40)};
          if (key === 'quick_actions' && id.startsWith('lock.')) {
            slot.lock_permissions = {
              lock: row.querySelector('[data-lock-action=lock]').checked,
              unlock: row.querySelector('[data-lock-action=unlock]').checked,
            };
          }
          return [slot];
        });
        const selectedPages = [...fields.querySelectorAll('[data-page]')].filter(row=>row.querySelector('input').checked)
          .map(row=>Number(row.dataset.page));
        try {
          if (!selectedPages.length) throw new Error('Keep at least one page.');
          await this.home.callWS({...request,layout:{
            controls:readSlots('controls'),scripts:readSlots('scripts'),quick_actions:readSlots('quick_actions'),
            camera:fields.querySelector('[name=camera]').value||null,
            spotify_player:fields.querySelector('[name=spotify_player]').value||null,
            spotify_connect_name:fields.querySelector('[name=spotify_connect_name]').value.trim(),
            volume_player:fields.querySelector('[name=volume_player]').value||null,
            camera_rotation:fields.querySelector('[name=camera_rotation]').value,
            camera_dewarp:fields.querySelector('[name=camera_dewarp]').checked,
            camera_fill_preview:fields.querySelector('[name=camera_fill_preview]').checked,
            pages:selectedPages,
          }});
          status.textContent = 'Saved. Choose Reopen on this Echo to apply the layout.';
          reopen.disabled = false;
        } catch(error) {
          status.textContent = error?.message || 'Could not save this display layout.';
        } finally { save.disabled = false; }
      };
    } catch (error) {
      fields.textContent = error?.message || 'Could not load the display layout.';
    }
  }

  render() {
    if (this.shadowRoot.querySelector('dialog') || !this.home || !this.defaultEcho || this.shadowRoot.activeElement?.tagName === 'SELECT') return;
    const states = this.home.states;
    const discovered = [];
    const devices = Object.entries(states).flatMap(([id, state]) => {
      if (id === displaySensor) return [{echo: this.defaultEcho, state}];
      if (!id.startsWith(displaySensor + '_')) return [];
      const suffix = id.slice(displaySensor.length + 1);
      if (/^[a-f0-9]{64}$/.test(suffix)) {
        discovered.push(state);
        return [];
      }
      return [{echo: 'media_player.' + suffix, state}];
    });
    // The default sensor also receives reports before enrolment. Only a
    // binding confirmed by the integration means a display is registered.
    const known = new Set(devices.filter(({echo, state}) =>
      state.attributes.registered_echo === echo)
      .map(({state}) => state.attributes.device_fingerprint));
    const unpaired = discovered.filter(({attributes}) =>
      attributes.device_fingerprint && !known.has(attributes.device_fingerprint));
    const echoes = Object.entries(states).filter(([id]) => id.startsWith('media_player.'))
      .sort(([, a], [, b]) => a.attributes.friendly_name?.localeCompare(b.attributes.friendly_name || '') || 0);
    const option = (value, label, selected) =>
      `<option value="${escapeHtml(value)}"${value === selected ? ' selected' : ''}>${escapeHtml(label)}</option>`;
    const disabled = this.pending ? ' disabled' : '';
    const cards = devices.map(({echo, state}) => {
      const automation = this.recovery[echo];
      const recovery = automation?.startsWith(recoveryPrefix) ? states[automation]?.state : undefined;
      const guard = states['sensor.studio_panel_lab_recovery'];
      const pauseReason = guard?.attributes.problem || guard?.attributes.paused_echoes?.[echo];
      const page = state.attributes.page;
      const chimes = state.attributes.chimes;
      const chimeButton = (kind, label) => {
        if (!chimes) return '';
        const enabled = chimes[kind] !== false;
        return `<button class="secondary" data-action="chime" data-kind="${kind}" data-target="${escapeHtml(echo)}"
          data-enabled="${enabled}" aria-pressed="${enabled}"${disabled}>${label} ${enabled ? 'on' : 'off'}</button>`;
      };
      const status = state.state === 'foreground' ? 'On screen' : state.state;
      return `<section>
        <h2>${escapeHtml(states[echo]?.attributes.friendly_name || echo)}</h2>
        <p>${escapeHtml(status)} · ${Number.isInteger(page) ? 'Page ' + (page + 1) : 'Page unknown'}</p>
        <div class="controls">
          <select name="${escapeHtml(echo)}" aria-label="Page">
            ${pages.map((title, i) => option(String(i + 1), `Page ${i + 1} · ${title}`, this.selection[echo] || '1')).join('')}
          </select>
          <button class="secondary" data-action="layout" data-target="${escapeHtml(echo)}"${disabled}>Edit layout</button>
          <button data-action="page" data-target="${escapeHtml(echo)}"${disabled}>Show page</button>
          ${pauseReason ? `<p>${escapeHtml(pauseReason)}</p><button class="secondary" data-action="retry-recovery" data-target="${escapeHtml(echo)}"${disabled}>Retry recovery</button>` : ''}
          ${chimeButton('music', 'Music chime')}
          ${chimeButton('smart_home', 'Smart-home chime')}
          ${['on','off'].includes(recovery) ? `<button class="secondary" data-action="recovery" data-target="${escapeHtml(automation)}"${disabled}>Recovery ${pauseReason && recovery === 'on' ? 'paused' : recovery}</button>` : ''}
        </div>
      </section>`;
    }).join('');
    this.shadowRoot.innerHTML = `<style>
      :host{display:block;color:var(--primary-text-color)}
      ha-card{padding:24px;background:var(--card-background-color);border-radius:16px}
      h1{font-size:1.65rem;margin:0 0 18px}h2{font-size:1.05rem;margin:0}
      p{color:var(--secondary-text-color);margin:6px 0 14px}section{padding:16px 0;border-top:1px solid var(--divider-color)}
      .controls{display:flex;gap:8px;flex-wrap:wrap}
      select,button{font:inherit;min-height:42px;border-radius:10px;padding:0 12px}
      select{max-width:100%;color:inherit;background:var(--card-background-color);border:1px solid var(--divider-color)}
      button{color:var(--text-primary-color,#fff);background:var(--primary-color);border:0;cursor:pointer}
      button.secondary{background:transparent;color:inherit;border:1px solid var(--divider-color)}
      button:disabled{opacity:.5;cursor:wait}
      [role=status]{min-height:1.3em;margin:4px 0 0}
    </style>
    <ha-card>
      <h1>Studio Panel Lab</h1>
      <button class="secondary" data-action="protection"${disabled}>Recovery protection and phone alerts</button>
      ${cards || '<p>No display has checked in yet.</p>'}
      <section>
        <h2>Doorbell</h2>
        <button class="secondary" data-action="doorbell"${disabled}>Configure doorbell takeover</button>
      </section>
      <section>
        <h2>Routines</h2>
        <button class="secondary" data-action="voice"${disabled}>Smart-home voice control</button>
        <button class="secondary" data-action="routines"${disabled}>Manage routines</button>
      </section>
      <section>
        <h2>Register an Echo Show</h2>
        <p>Open the skill on the new Echo first, then select its display and media player.</p>
        <div class="controls">
          <select name="echo" aria-label="Echo media player">
            ${option('', 'Choose an Echo', this.selection.echo)}
            ${echoes.map(([id, state]) => option(id, state.attributes.friendly_name || id, this.selection.echo)).join('')}
          </select>
          <select name="fingerprint" aria-label="Discovered display">
            ${option('', 'Choose a discovered display', this.selection.fingerprint)}
            ${unpaired.map(({attributes}) => option(attributes.device_fingerprint,
              'Display ' + attributes.device_fingerprint.slice(0, 10), this.selection.fingerprint)).join('')}
          </select>
          <button data-action="register"${disabled || (!unpaired.length ? ' disabled' : '')}>Register</button>
        </div>
      </section>
      <p role="status">${escapeHtml(this.message)}</p>
    </ha-card>`;
  }
}

if (!customElements.get('studio-panel-lab-manager')) {
  customElements.define('studio-panel-lab-manager', StudioPanelLabManager);
}
