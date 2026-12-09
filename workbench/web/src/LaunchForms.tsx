import { useRef, useState, type FormEvent } from 'react';
import { api } from './api';
import type { Catalog, Configuration, Experiment } from './types';
import { Empty, Icon, Modal, errorMessage, number, taskName } from './ui';

function integerInRange(value: string, minimum: number, maximum: number) {
  return value.trim() !== '' && Number.isInteger(Number(value)) && Number(value) >= minimum && Number(value) <= maximum;
}

function modelName(configuration: Configuration, catalog: Catalog | null) {
  return catalog?.models.find(model => model.id === configuration.snapshot.model)?.name
    ?? configuration.snapshot.served_model?.replace(/^protected\./, '')
    ?? configuration.snapshot.model
    ?? 'Model not recorded';
}

export function architectureName(configuration: Configuration, catalog: Catalog | null) {
  return configuration.snapshot.architecture?.name
    ?? catalog?.presets?.find(preset => preset.harness === configuration.snapshot.harness)?.name
    ?? configuration.snapshot.harness ?? 'Historical architecture';
}

export function ConfigurationModal({ catalog, onClose, onSaved }: {
  catalog: Catalog | null;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [name, setName] = useState('');
  const [model, setModel] = useState('');
  const [presetId, setPresetId] = useState('');
  const [calls, setCalls] = useState('16');
  const [tokens, setTokens] = useState('4096');
  const [timeout, setTimeout] = useState('300');
  const selectedModel = catalog?.models.find(option => option.id === model);
  const selectedPreset = catalog?.presets?.find(option => option.id === presetId);
  const valid = name.trim().length > 0 && name.trim().length <= 100 && !!selectedModel && !!selectedPreset
    && integerInRange(calls, 1, 64) && integerInRange(tokens, 256, 8192) && integerInRange(timeout, 30, 600);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!valid || busy) return;
    setBusy(true);
    setError('');
    try {
      await api('/configurations', {
        method: 'POST',
        body: JSON.stringify({ name: name.trim(), model, preset_id: presetId, max_model_calls: Number(calls), max_output_tokens: Number(tokens), episode_timeout_s: Number(timeout) }),
      });
      await onSaved();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return <Modal title="New configuration" subtitle="Save a model and execution budgets as an immutable version." onClose={onClose}>
    <form onSubmit={submit} className="modal-form">
      <label className="field">Configuration name
        <input name="name" value={name} onChange={event => setName(event.target.value)} required maxLength={100} placeholder="e.g. Cube lifting baseline v1" autoFocus />
      </label>
      <label className="field">Model
        <select name="model" required value={model} onChange={event => setModel(event.target.value)}>
          <option value="" disabled>{catalog ? 'Choose the model to run' : 'Loading models…'}</option>
          {(catalog?.models ?? []).map(option => <option value={option.id} key={option.id}>{option.name}</option>)}
        </select>
      </label>
      <p className="form-help">The model selected above controls execution. The configuration name is only a label.</p>
      <label className="field">Architecture preset
        <select name="preset" required value={presetId} onChange={event => setPresetId(event.target.value)}>
          <option value="" disabled>Choose an AMP architecture</option>
          {(catalog?.presets ?? []).map(option => <option value={option.id} key={option.id}>{option.name}</option>)}
        </select>
      </label>
      {selectedPreset && <div className="architecture-description"><strong>{selectedPreset.name}</strong><p>{selectedPreset.description}</p><p><strong>Perception:</strong> {selectedPreset.perception}</p></div>}
      <p className="form-help">These presets use AMP's original harnesses. Memory and additional camera setups are not enabled in this version.</p>
      <div className="form-columns">
        <label className="field">Model requests per episode
          <input name="calls" type="number" value={calls} onChange={event => setCalls(event.target.value)} min={1} max={64} step={1} required />
        </label>
        <label className="field">Output tokens per request
          <input name="tokens" type="number" value={tokens} onChange={event => setTokens(event.target.value)} min={256} max={8192} step={1} required />
        </label>
      </div>
      <label className="field">Episode time budget (seconds)
        <input name="timeout" type="number" value={timeout} onChange={event => setTimeout(event.target.value)} min={30} max={600} step={1} required />
      </label>
      <section className="configuration-summary" aria-label="Configuration summary" aria-live="polite">
        <h3>Configuration summary</h3>
        <p className="summary-model"><strong>Actual model: {selectedModel?.name ?? 'Choose a model above'}</strong></p>
        <p><strong>Architecture: {selectedPreset?.name ?? 'Choose an architecture above'}</strong></p>
        <dl className="summary-grid">
          <div><dt>Requests / episode</dt><dd>{integerInRange(calls, 1, 64) ? number(Number(calls)) : 'Enter 1–64'}</dd></div>
          <div><dt>Output tokens / request</dt><dd>{integerInRange(tokens, 256, 8192) ? number(Number(tokens)) : 'Enter 256–8192'}</dd></div>
          <div><dt>Time / episode</dt><dd>{integerInRange(timeout, 30, 600) ? `${timeout} seconds` : 'Enter 30–600 seconds'}</dd></div>
        </dl>
      </section>
      <div className="info-banner small"><Icon name="file" size={19} /><p>Uses the original AMP1 prompt and the selected AMP harness. Architecture, grading and execution fingerprints are saved with this configuration.</p></div>
      {error && <p className="inline-error" role="alert">{error}</p>}
      <div className="modal-footer">
        <button className="button secondary" type="button" onClick={onClose}>Cancel</button>
        <button className="button primary" disabled={busy || !valid} type="submit">{busy ? 'Saving…' : 'Save configuration'}</button>
      </div>
    </form>
  </Modal>;
}

export function ExperimentModal({ configs, catalog, onClose, onCreateConfig, onSaved }: {
  configs: Configuration[];
  catalog: Catalog | null;
  onClose: () => void;
  onCreateConfig: () => void;
  onSaved: (run: Experiment) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [name, setName] = useState('');
  const [configurationId, setConfigurationId] = useState('');
  const [mode, setMode] = useState<'preflight' | 'evaluation'>('preflight');
  const [tasks, setTasks] = useState<string[]>([]);
  const [episodes, setEpisodes] = useState('1');
  const [start, setStart] = useState('0');
  const requestKey = useRef(crypto.randomUUID());
  const lastBody = useRef('');
  const configuration = configs.find(option => option.id === configurationId);
  const total = tasks.length * Number(episodes);
  const valid = name.trim().length > 0 && name.trim().length <= 100 && !!configuration && tasks.length > 0
    && integerInRange(episodes, 1, 5) && integerInRange(start, 0, 94) && total <= 20;

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!valid || busy) return;
    setBusy(true);
    setError('');
    const body = JSON.stringify({ name: name.trim(), config_id: configurationId, tasks, episodes: Number(episodes), episode_start: Number(start), mode });
    if (lastBody.current && lastBody.current !== body) requestKey.current = crypto.randomUUID();
    lastBody.current = body;
    try {
      const run = await api<Experiment>('/experiments', { method: 'POST', body, headers: { 'Idempotency-Key': requestKey.current } });
      await onSaved(run);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return <Modal title="New experiment" subtitle="Run a saved configuration through original AMP execution." onClose={onClose}>
    {!configs.length ? <div className="modal-form">
      <Empty title="Create a configuration first" icon="configurations">Choose a model and budgets before submitting an experiment.</Empty>
      <div className="modal-footer"><button className="button primary" onClick={onCreateConfig}>Create configuration</button></div>
    </div> : <form onSubmit={submit} className="modal-form">
      <label className="field">Experiment name
        <input name="name" value={name} onChange={event => setName(event.target.value)} required maxLength={100} placeholder="e.g. Cube lifting · baseline check" autoFocus />
      </label>
      <label className="field">Configuration
        <select name="config" required value={configurationId} onChange={event => setConfigurationId(event.target.value)}>
          <option value="" disabled>Choose a saved configuration</option>
          {configs.map(option => <option key={option.id} value={option.id}>{modelName(option, catalog)} — {option.name} · {option.fingerprint.slice(0, 8)}</option>)}
        </select>
      </label>
      {configuration && <section className="configuration-summary" aria-label="Selected configuration">
        <p><strong>Architecture: {architectureName(configuration, catalog)}</strong></p>
        <p className="form-help">Harness: {configuration.snapshot.harness ?? 'Not recorded'}</p>
        <p className="summary-model"><strong>Actual model: {modelName(configuration, catalog)}</strong></p>
        {configuration.snapshot.served_model && <p className="form-help">Provider model: {configuration.snapshot.served_model}</p>}
        <dl className="summary-grid">
          <div><dt>Requests / episode</dt><dd>{number(configuration.snapshot.routing?.episode_max_model_calls)}</dd></div>
          <div><dt>Output tokens / request</dt><dd>{number(configuration.snapshot.routing?.max_tokens)}</dd></div>
          <div><dt>Time / episode</dt><dd>{configuration.snapshot.episode_timeout_s == null ? 'Not recorded' : `${configuration.snapshot.episode_timeout_s} seconds`}</dd></div>
        </dl>
      </section>}
      <fieldset className="mode-picker"><legend>Execution mode</legend>
        <label className={mode === 'preflight' ? 'chosen' : ''}>
          <input type="radio" name="mode" value="preflight" checked={mode === 'preflight'} onChange={() => setMode('preflight')} />
          <span><strong>Preflight</strong><small>Validate configuration · no model calls</small></span>
        </label>
        <label className={mode === 'evaluation' ? 'chosen' : ''}>
          <input type="radio" name="mode" value="evaluation" checked={mode === 'evaluation'} onChange={() => setMode('evaluation')} />
          <span><strong>Robot evaluation</strong><small>Runs simulator and uses your TAMU API key</small></span>
        </label>
      </fieldset>
      <fieldset className="task-picker"><legend>Robot tasks</legend>
        {(catalog?.tasks ?? []).map(task => <label key={task}>
          <input type="checkbox" checked={tasks.includes(task)} onChange={event => setTasks(current => event.target.checked ? [...current, task] : current.filter(selected => selected !== task))} />
          {taskName(task)}
        </label>)}
      </fieldset>
      {!tasks.length && <p className="form-help">Choose the tasks to run. No task is selected automatically.</p>}
      <div className="form-columns">
        <label className="field">Episodes per task
          <input name="episodes" type="number" value={episodes} onChange={event => setEpisodes(event.target.value)} min={1} max={5} step={1} required />
        </label>
        <label className="field">Starting episode index
          <input name="start" type="number" value={start} onChange={event => setStart(event.target.value)} min={0} max={94} step={1} required />
        </label>
      </div>
      <p className="form-help">Use the same tasks and episode indices to compare configurations. Maximum 20 episodes per experiment.</p>
      <section className="launch-summary" aria-label="Launch summary" aria-live="polite">
        <h3>Before you submit</h3>
        <p><strong>Architecture: {configuration ? architectureName(configuration, catalog) : 'Choose a configuration above'}</strong></p>
        <p className="summary-model"><strong>Actual model: {configuration ? modelName(configuration, catalog) : 'Choose a configuration above'}</strong></p>
        <p className="summary-tasks">Selected tasks: {tasks.length ? tasks.map(taskName).join(', ') : 'None'}</p>
        <p className="launch-count">{integerInRange(episodes, 1, 5)
          ? `${tasks.length} ${tasks.length === 1 ? 'task' : 'tasks'} × ${episodes} ${Number(episodes) === 1 ? 'episode' : 'episodes'} = ${total} ${total === 1 ? 'attempt' : 'attempts'}`
          : 'Enter 1–5 episodes per task.'}</p>
        <p>{mode === 'preflight' ? 'Preflight only: validates these launch settings. No robot attempts or model calls will execute.' : 'Robot evaluation: executes the attempts above and makes live model requests.'}</p>
        {total > 20 && <p className="inline-error" role="alert">Reduce tasks or episodes: an experiment can contain at most 20 attempts.</p>}
      </section>
      {error && <p className="inline-error" role="alert">{error}</p>}
      <div className="modal-footer">
        <button className="button secondary" type="button" onClick={onClose}>Cancel</button>
        <button className="button primary" type="submit" disabled={busy || !valid}>{busy ? 'Submitting…' : mode === 'preflight' ? 'Queue preflight' : 'Queue evaluation'}</button>
      </div>
    </form>}
  </Modal>;
}
