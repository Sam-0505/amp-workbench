import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { api, artifactUrl } from './api';
import { ConfigurationModal, ExperimentModal, architectureName } from './LaunchForms';
import { ComparisonPage } from './ComparisonPage';
import { InfrastructureTrace } from './InfrastructureTrace';
import { Icon, Status, Empty, Modal, number, seconds, date, taskName, errorMessage } from './ui';
import type { Artifact, Catalog, Configuration, Episode, Experiment, ExperimentStats, Health, ImportCandidate, RunEvent, TraceEvent } from './types';

const terminal = new Set(['completed', 'failed', 'cancelled', 'interrupted']);
const active = new Set(['queued', 'running', 'cancelling']);
export default function App() {
  const [page, setPage] = useState<'experiments' | 'configurations' | 'compare'>('experiments');
  const [health, setHealth] = useState<Health | null>(null);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [runs, setRuns] = useState<Experiment[]>([]);
  const [configs, setConfigs] = useState<Configuration[]>([]);
  const [imports, setImports] = useState<ImportCandidate[]>([]);
  const [selectedId, setSelectedId] = useState(new URLSearchParams(location.search).get('run') ?? '');
  const [modal, setModal] = useState<'configuration' | 'experiment' | 'import' | null>(null);
  const [actionError, setActionError] = useState('');
  const actionErrorOwner = useRef('');
  const reportActionError = (owner: string, message: string) => {
    actionErrorOwner.current = owner;
    setActionError(message);
  };
  const clearActionError = (owner: string) => {
    if (actionErrorOwner.current === owner) setActionError('');
  };
  const [connectionError, setConnectionError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [stats, setStats] = useState<ExperimentStats | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [selectedRemote, setSelectedRemote] = useState<Experiment | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');
  const nextOffset = useRef(0);
  const moreBusy = useRef(false);
  const selectedIdRef = useRef(selectedId);
  const refreshVersion = useRef(0);
  const detailPanel = useRef<HTMLElement>(null);
  const focusPending = useRef(false);
  selectedIdRef.current = selectedId;
  const mergeRuns = (previous: Experiment[], incoming: Experiment[]) => {
    const records = new Map(previous.map(run => [run.id, run]));
    incoming.forEach(run => records.set(run.id, run));
    return [...records.values()].sort((left, right) => right.created_at - left.created_at || right.id.localeCompare(left.id));
  };
  const refresh = useCallback(async () => {
    const version = ++refreshVersion.current;
    try {
      const [h, r, c, totals, options] = await Promise.all([
        api<Health>('/health'), api<Experiment[]>('/experiments?limit=100&offset=0'),
        api<Configuration[]>('/configurations'), api<ExperimentStats>('/experiments/stats'), api<Catalog>('/catalog'),
      ]);
      if (version !== refreshVersion.current) return;
      setHealth(h); setConfigs(c); setStats(totals); setCatalog(options); setConnectionError('');
      setRuns(previous => mergeRuns(previous, r));
      nextOffset.current = Math.max(nextOffset.current, r.length);
      setSelectedId(current => current || r[0]?.id || '');
      const currentId = selectedIdRef.current;
      if (currentId) {
        const recent = r.find(run => run.id === currentId);
        if (recent) { setSelectedRemote(recent); setDetailError(''); }
        else {
          try {
            const older = await api<Experiment>(`/experiments/${encodeURIComponent(currentId)}`);
            if (version === refreshVersion.current && selectedIdRef.current === currentId) {
              setSelectedRemote(older); setDetailError('');
            }
          } catch (error) {
            if (version === refreshVersion.current && selectedIdRef.current === currentId) setDetailError(errorMessage(error));
          }
        }
      }
    } catch (error) { if (version === refreshVersion.current) setConnectionError(errorMessage(error)); }
    finally { if (version === refreshVersion.current) setLoading(false); }
  }, []);
  useEffect(() => {
    void refresh();
    const timer = setInterval(() => { void refresh(); }, 3000);
    return () => { clearInterval(timer); refreshVersion.current += 1; };
  }, [refresh]);
  useEffect(() => {
    if (!selectedId) return;
    const controller = new AbortController();
    setDetailLoading(true); setDetailError('');
    api<Experiment>(`/experiments/${encodeURIComponent(selectedId)}`, { signal: controller.signal })
      .then(run => { if (!controller.signal.aborted) setSelectedRemote(run); })
      .catch(error => { if (!controller.signal.aborted) setDetailError(errorMessage(error)); })
      .finally(() => { if (!controller.signal.aborted) setDetailLoading(false); });
    return () => controller.abort();
  }, [selectedId]);
  useEffect(() => {
    if (modal !== 'import') return;
    let valid = true;
    api<ImportCandidate[]>('/imports').then(rows => { if (valid) { setImports(rows); clearActionError('imports'); } }).catch(error => { if (valid) reportActionError('imports', errorMessage(error)); });
    return () => { valid = false; };
  }, [modal]);
  const loadMore = async () => {
    if (moreBusy.current) return;
    moreBusy.current = true; setLoadingMore(true);
    try {
      const offset = nextOffset.current;
      const page = await api<Experiment[]>(`/experiments?limit=100&offset=${offset}`);
      setRuns(previous => mergeRuns(previous, page));
      nextOffset.current = offset + page.length;
      clearActionError('history');
    } catch (error) { reportActionError('history', `Could not load older experiments: ${errorMessage(error)}`); }
    finally { moreBusy.current = false; setLoadingMore(false); }
  };
  useEffect(() => {
    const url = new URL(location.href);
    if (selectedId) url.searchParams.set('run', selectedId); else url.searchParams.delete('run');
    history.replaceState(null, '', url);
  }, [selectedId]);
  const selected = selectedRemote?.id === selectedId ? selectedRemote : runs.find(run => run.id === selectedId);
  const knownRuns = selected && !runs.some(run => run.id === selected.id) ? [selected, ...runs] : runs;
  const hasMore = stats != null && runs.length < stats.total;
  useEffect(() => {
    if (!focusPending.current || !selected || page !== 'experiments' || !window.matchMedia('(max-width: 800px)').matches) return;
    const frame = requestAnimationFrame(() => {
      detailPanel.current?.focus({ preventScroll: true });
      detailPanel.current?.scrollIntoView({ block: 'start', behavior: 'instant' });
      focusPending.current = false;
    });
    return () => cancelAnimationFrame(frame);
  }, [selected?.id, page]);
  const selectRun = (runId: string) => {
    focusPending.current = true;
    setSelectedId(runId);
    if (runId === selectedId && window.matchMedia('(max-width: 800px)').matches) {
      detailPanel.current?.focus({ preventScroll: true });
      detailPanel.current?.scrollIntoView({ block: 'start', behavior: 'instant' });
      focusPending.current = false;
    }
  };
  const configFor = (run: Experiment) => configs.find(config => config.id === run.config_id);
  const modelFor = (run: Experiment) => {
    const config = configFor(run);
    if (config?.snapshot.routing?.policy === 'staged') return 'GPT-5.4 + GPT-4.1';
    return catalog?.models.find(m => m.id === config?.snapshot.model)?.name ?? config?.snapshot.served_model?.replace('protected.', '') ?? config?.snapshot.model ?? 'Recorded configuration';
  };
  const visibleRuns = knownRuns.filter(run => (filter === 'all' || filter === 'active' && active.has(run.status) || filter === 'completed' && run.status === 'completed' || filter === 'issues' && ['failed', 'interrupted'].includes(run.status)) && `${run.name} ${modelFor(run)} ${run.spec.tasks.join(' ')}`.toLowerCase().includes(search.toLowerCase()));
  const goRun = async (run: Experiment, message: string) => { focusPending.current = true; setSelectedRemote(run); setRuns(previous => mergeRuns(previous, [run])); setSelectedId(run.id); setPage('experiments'); setModal(null); setNotice(message); await refresh(); };

  return <div className="app-shell">
    <aside className="sidebar">
      <a href="/" className="brand" aria-label="AMP Workbench home"><div className="brand-mark"><Icon name="robot" size={25} /></div><span>AMP<span className="brand-sub">Workbench</span></span></a>
      <div className="workspace-label">LOCAL WORKSPACE</div>
      <nav aria-label="Main navigation">{(['experiments', 'configurations', 'compare'] as const).map(item => <button key={item} className={page === item ? 'nav-item selected' : 'nav-item'} onClick={() => setPage(item)}><Icon name={item} />{item === 'compare' ? 'Compare runs' : item[0].toUpperCase() + item.slice(1)}{item === 'experiments' && <span className="nav-count">{stats?.total ?? runs.length}</span>}</button>)}</nav>
      <div className="environment"><span className="overline">EXECUTION ENVIRONMENT</span><div><Icon name="robot" size={18} /><strong>Original AMP agent</strong></div><p>Robosuite · WSL</p><div className="environment-rule" /><p>1 local execution slot</p><p>Models served through TAMU</p></div>
      <div className="sidebar-footer"><span className="avatar">L</span><div><strong>Local workspace</strong><span>Private development</span></div></div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><span className="breadcrumb">Workspace <span>/</span> <strong>{page === 'compare' ? 'Compare runs' : page[0].toUpperCase() + page.slice(1)}</strong></span><div className="topbar-right"><span className={`connection ${health?.worker === 'ready' ? 'online' : ''}`}><span />{health?.worker === 'ready' ? 'Worker ready' : health ? 'Worker offline' : 'Connecting'}</span><a href="/docs" target="_blank" rel="noreferrer">API docs</a><span className="version">v{health?.version ?? '0.1.0'}</span></div></header>
      <main>
        {connectionError && <div className="alert alert-error connection-error" role="alert"><strong>Connection issue</strong><span>{connectionError}</span><button onClick={() => void refresh()}>Retry connection</button></div>}
        {actionError && <div className="alert alert-error action-error" role="alert"><strong>Action failed</strong><span>{actionError}</span><button onClick={() => setActionError('')} aria-label="Dismiss action error">Dismiss</button></div>}
        {notice && <div className="alert alert-success" role="status"><Icon name="check" size={18} /><span>{notice}</span><button className="icon-button" aria-label="Dismiss notification" onClick={() => setNotice('')}><Icon name="close" size={16} /></button></div>}
        {page === 'experiments' && <>
          <div className="page-heading"><div><span className="overline">AGENT EVALUATION</span><h1>Experiments</h1><p>Run robot tasks. Inspect agent behavior. Track what changed.</p></div><div className="actions"><button className="button secondary" onClick={() => setModal('import')}><Icon name="import" size={18} />Import AMP run</button><button className="button primary" onClick={() => setModal('experiment')}><Icon name="plus" size={18} />New experiment</button></div></div>
          <div className="stats-grid">
            <Stat label="Experiments" value={number(stats?.total)} detail={`${number(stats?.imported)} imported from existing records`} />
            <Stat label="In progress" value={stats ? number(stats.queued + stats.running + stats.cancelling) : '—'} detail={`${number(stats?.queued)} queued · ${number(stats?.running)} running`} />
            <Stat label="Scored episodes" value={number(stats?.scored_episodes)} detail="Physical outcomes recorded by AMP" />
            <Stat label="Reported model requests" value={number(stats?.model_requests)} detail="Includes imported evaluation requests" />
          </div>
          <div className="experiment-workspace"><section className="run-panel" aria-label="Experiment list"><div className="run-panel-heading"><h2>Run history <span>{stats?.total ?? runs.length}</span></h2><p className="history-scope">{number(runs.length)} of {number(stats?.total)} experiments loaded. Search and filters apply to loaded history.</p><div className="search"><Icon name="search" size={17} /><input aria-label="Search experiments" placeholder="Search experiments" value={search} onChange={e => setSearch(e.target.value)} /></div><div className="filter-tabs" aria-label="Filter experiments">{['all', 'active', 'completed', 'issues'].map(item => <button key={item} className={filter === item ? 'current' : ''} onClick={() => setFilter(item)}>{item[0].toUpperCase() + item.slice(1)}</button>)}</div></div><div className="run-list">{loading ? <Empty title="Loading experiments…" /> : visibleRuns.length ? visibleRuns.map(run => <button className={`run-card ${run.id === selectedId ? 'selected' : ''}`} key={run.id} onClick={() => selectRun(run.id)}><div className="run-card-top"><span className="run-model">{modelFor(run)}</span><Status value={run.status} /></div><h3>{run.name}</h3><p>{run.spec.tasks.map(taskName).join(', ')}</p><div className="run-meta"><span>{run.mode === 'preflight' ? 'Preflight' : `${run.report?.summary.episodes ?? run.spec.tasks.length * run.spec.episodes} episodes`}{run.origin === 'imported' ? ' · Imported' : ''}</span><time>{date(run.created_at)}</time></div></button>) : <Empty title={search || filter !== 'all' ? 'No matching experiments' : 'Your first experiment starts here'}>{search || filter !== 'all' ? 'Try a different search or filter.' : 'Import an existing AMP run, or create a configuration and run a preflight.'}</Empty>}</div>{hasMore && <div className="history-pagination"><button className="button secondary" disabled={loadingMore} onClick={() => void loadMore()}>{loadingMore ? 'Loading older experiments…' : 'Load older experiments'}</button></div>}</section>
          <section ref={detailPanel} tabIndex={-1} className="detail-panel" aria-label="Experiment details">{selected ? <RunDetail key={selected.id} run={selected} config={configFor(selected)} model={modelFor(selected)} onRefresh={refresh} onError={message => reportActionError(`experiment:${selected.id}`, message)} onClearError={() => clearActionError(`experiment:${selected.id}`)} /> : detailLoading ? <Empty title="Loading selected experiment…" /> : detailError ? <div className="inline-error" role="alert">{detailError}</div> : <Empty title="Select an experiment" icon="robot">Its physical outcomes, agent trace, and artifacts will appear here.</Empty>}</section></div>
        </>}
        {page === 'configurations' && <>
          <div className="page-heading"><div><span className="overline">REPRODUCIBLE EXECUTION</span><h1>Configurations</h1><p>Immutable snapshots of the model, budgets, prompt, and AMP source.</p></div><button className="button primary" onClick={() => setModal('configuration')}><Icon name="plus" size={18} />New configuration</button></div>
          <div className="info-banner"><Icon name="file" /><div><strong>Every configuration has a fingerprint</strong><p>Saved configurations stay unchanged. Create a new version when changing models or budgets. The original AMP1 prompt is tracked by its hash.</p></div></div>
          <div className="config-grid">{configs.map(config => <section className="configuration-card" key={config.id}><div className="card-title"><span className="model-icon"><Icon name="configurations" /></span><span className="tag">{config.snapshot.provenance === 'historical_recorded' ? 'Historical · read-only' : 'Immutable'}</span></div><h2>{config.name}</h2><p>{catalog?.models.find(m => m.id === config.snapshot.model)?.name ?? config.snapshot.model ?? 'Recorded model'}</p><dl><div><dt>Model requests / episode</dt><dd>{number(config.snapshot.routing?.episode_max_model_calls)}</dd></div><div><dt>Output tokens / request</dt><dd>{number(config.snapshot.routing?.max_tokens)}</dd></div><div><dt>Episode time budget</dt><dd>{seconds(config.snapshot.episode_timeout_s)}</dd></div><div><dt>Architecture</dt><dd>{architectureName(config, catalog)}</dd></div><div><dt>Harness</dt><dd>{config.snapshot.harness ?? 'Not recorded'}</dd></div></dl><div className="fingerprint"><span>CONFIGURATION SHA256</span><code title={config.fingerprint}>{config.fingerprint.slice(0, 24)}…</code></div><details><summary>View full snapshot</summary><pre>{JSON.stringify(config.snapshot, null, 2)}</pre></details></section>)}{!configs.length && <Empty title="No configurations yet" icon="configurations">Choose a model and execution budgets to save your first version.</Empty>}</div>
        </>}
        {page === 'compare' && <ComparisonPage runs={knownRuns} onError={message => reportActionError('comparison', message)} onClearError={() => clearActionError('comparison')} onLoadMore={loadMore} hasMore={hasMore} loadingMore={loadingMore} describeRun={modelFor} />}
      </main>
      <footer className="main-footer"><span>Powered by original AMP execution and task grading</span><span>Agent behavior + physical outcomes</span></footer>
    </div>
    {modal === 'configuration' && <ConfigurationModal catalog={catalog} onClose={() => setModal(null)} onSaved={async () => { setModal(null); setNotice('Configuration saved with an immutable fingerprint.'); await refresh(); }} />}
    {modal === 'experiment' && <ExperimentModal configs={configs.filter(c => c.snapshot.provenance !== 'historical_recorded')} catalog={catalog} onClose={() => setModal(null)} onCreateConfig={() => setModal('configuration')} onSaved={run => goRun(run, run.mode === 'preflight' ? 'Preflight queued. No model calls will be made.' : 'Evaluation queued for the local execution worker.')} />}
    {modal === 'import' && <ImportModal candidates={imports} onClose={() => setModal(null)} onSaved={run => goRun(run, 'Existing AMP results imported. No new model requests were made.')} />}
  </div>;
}

function Stat({ label, value, detail }: { label: string; value: string; detail: string }) {
  return <div className="stat"><span>{label}</span><strong>{value}</strong><p>{detail}</p></div>;
}

function RunDetail({ run, config, model, onRefresh, onError, onClearError }: { run: Experiment; config?: Configuration; model: string; onRefresh: () => Promise<void>; onError: (message: string) => void; onClearError: () => void }) {
  const [tab, setTab] = useState(new URLSearchParams(location.search).get('view') === 'execution' ? 'execution' : 'overview');
  const selectTab = (value: string) => {
    setTab(value);
    const address = new URL(location.href);
    if (value === 'execution') address.searchParams.set('view', value);
    else address.searchParams.delete('view');
    history.replaceState(null, '', address);
  };
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [cancelling, setCancelling] = useState(false);
  const [artifactError, setArtifactError] = useState('');
  const [artifactsLoading, setArtifactsLoading] = useState(true);
  const [artifactAttempt, setArtifactAttempt] = useState(0);
  useEffect(() => {
    let valid = true;
    api<RunEvent[]>(`/experiments/${run.id}/events`).then(rows => { if (valid) setEvents(rows); }).catch(e => { if (valid) onError(errorMessage(e)); });
    const source = new EventSource(`/api/experiments/${run.id}/stream`);
    source.onmessage = event => {
      const row = JSON.parse(event.data) as RunEvent;
      if (valid) setEvents(current => current.some(e => e.id === row.id) ? current : [...current, row].sort((a, b) => a.id - b.id));
    };
    source.addEventListener('finished', () => { source.close(); void onRefresh(); });
    source.onerror = () => { if (terminal.has(run.status)) source.close(); };
    return () => { valid = false; source.close(); };
  }, [run.id]);
  useEffect(() => {
    let valid = true;
    setArtifactError('');
    if (run.status === 'queued') {
      setArtifacts([]); setArtifactsLoading(false);
      return () => { valid = false; };
    }
    setArtifactsLoading(true);
    api<Artifact[]>(`/experiments/${run.id}/artifacts`)
      .then(rows => { if (valid) setArtifacts(rows); })
      .catch(error => { if (valid) setArtifactError(errorMessage(error)); })
      .finally(() => { if (valid) setArtifactsLoading(false); });
    return () => { valid = false; };
  }, [run.id, run.status, artifactAttempt]);
  const cancelRun = async () => {
    setCancelling(true);
    try { await api(`/experiments/${run.id}/cancel`, { method: 'POST' }); onClearError(); await onRefresh(); }
    catch (e) { onError(errorMessage(e)); }
    finally { setCancelling(false); }
  };
  const summary = run.report?.summary;
  const tabs = ['overview', 'execution', 'episodes', 'timeline', 'artifacts', 'configuration'];
  return <>
    <div className="detail-header"><div className="detail-eyebrow"><span>{run.origin === 'imported' ? 'IMPORTED EVALUATION' : run.mode === 'preflight' ? 'CONFIGURATION PREFLIGHT' : 'ROBOT EVALUATION'}</span><Status value={run.status} /></div><h2>{run.name}</h2><div className="detail-subtitle"><span>{model}</span><span>·</span><span>{date(run.created_at)}</span>{active.has(run.status) && <button className="button danger small" disabled={cancelling || run.status === 'cancelling'} onClick={() => void cancelRun()}>{cancelling || run.status === 'cancelling' ? 'Cancelling…' : 'Cancel run'}</button>}</div><div className="detail-tabs" role="tablist" aria-label="Experiment views">{tabs.map(item => <button key={item} role="tab" aria-selected={tab === item} className={tab === item ? 'current' : ''} onClick={() => selectTab(item)}>{item[0].toUpperCase() + item.slice(1)}{item === 'episodes' && summary ? <span>{summary.episodes}</span> : null}</button>)}</div></div>
    <div className="detail-body">
      {tab === 'overview' && <>
        {run.message && <div className={`run-message ${['failed', 'interrupted'].includes(run.status) ? 'is-error' : ''}`}><Icon name={run.status === 'completed' ? 'check' : 'clock'} size={18} /><p>{run.message}</p></div>}
        {run.trace_id && <div className="infrastructure-trace"><button className="button secondary small" onClick={() => selectTab('execution')}><Icon name="clock" size={16} />View execution</button><p>See queue wait, AMP execution, and individual steps in one timeline.</p></div>}
        {run.mode === 'preflight' && <div className="preflight-explanation"><h3>Configuration validation only</h3><p>A preflight checks the AMP launch configuration. It does not run the simulator, make model requests, or measure robot task success.</p></div>}
        {summary ? <>
          <div className="result-grid"><Stat label="Physical task success" value={`${summary.succeeded} / ${summary.scored}`} detail={summary.success_rate == null ? 'No scored outcomes' : `${(summary.success_rate * 100).toFixed(1)}% of scored episodes`} /><Stat label="Reported model requests" value={number(summary.model_requests)} detail="Counted from AMP routing events" /><Stat label="Reported tokens" value={number(summary.total_tokens)} detail={`${number(summary.input_tokens)} in · ${number(summary.output_tokens)} out`} /><Stat label="Agent execution time" value={seconds(summary.completed_agent_wall_seconds)} detail="Sum across completed agent processes" /></div>
          <div className="section-heading"><h3>Physical outcomes by task</h3><span>{summary.episodes} recorded episodes</span></div><div className="task-results">{Object.entries(run.report!.tasks).map(([task, row]) => <div className="task-result" key={task}><div><strong>{taskName(task)}</strong><span>{row.succeeded} of {row.episodes} succeeded</span></div><div className="progress-track"><span style={{ width: `${row.succeeded / row.episodes * 100}%` }} /></div><strong>{Math.round(row.succeeded / row.episodes * 100)}%</strong></div>)}</div>
          <div className="section-heading"><h3>Agent diagnostics</h3></div><div className="diagnostics"><div><span>Tool errors</span><strong>{number(summary.tool_error_events)}</strong></div><div><span>API errors</span><strong>{number(summary.api_error_events)}</strong></div><div><span>Budget stops</span><strong>{number(summary.budget_exhaustion_events)}</strong></div><div><span>Unscored episodes</span><strong>{number(summary.unscored)}</strong></div></div>
          <p className="footnote">A completed job can contain failed robot tasks. Token counts cover reported usage; TAMU pricing is unavailable.</p>{summary.incomplete_trace && <p className="inline-error">This run has incomplete trace data. Usage comparisons will be blocked.</p>}
        </> : run.mode !== 'preflight' && <Empty title={active.has(run.status) ? 'Evaluation is in progress' : 'No scored episode report'} icon="robot">{active.has(run.status) ? 'Physical scores and model usage appear when AMP writes its final episode records. Follow progress in the timeline.' : 'Inspect the timeline and worker log for execution details.'}</Empty>}
        <div className="section-heading"><h3>Latest activity</h3><button className="text-button" onClick={() => selectTab('timeline')}>View timeline</button></div><EventList events={events.slice(-4)} compact />
      </>}
      {tab === 'episodes' && <EpisodeView run={run} />}
      {tab === 'execution' && <InfrastructureTrace run={run} />}
      {tab === 'timeline' && <><div className="section-heading"><h3>Execution timeline</h3><span>{active.has(run.status) ? 'Live updates' : 'Recorded events'}</span></div><EventList events={events} /></>}
      {tab === 'artifacts' && <>
        <div className="section-heading"><h3>Run artifacts</h3><span>{artifactsLoading ? 'Loading…' : `${artifacts.length} files`}</span></div>
        {artifactsLoading ? <p className="artifact-loading" role="status">Loading artifacts…</p> : artifactError ?
          <div className="inline-error" role="alert"><p>{artifactError}</p><button className="button secondary" onClick={() => setArtifactAttempt(value => value + 1)}>Retry artifacts</button></div> :
          artifacts.length ? <>
            {artifacts.filter(artifact => artifact.kind === 'video').map(artifact => <figure className="video" key={artifact.path}><video controls src={artifactUrl(run.id, artifact.path)} /><figcaption>{artifact.path.split('/').pop()}</figcaption></figure>)}
            {!artifacts.some(artifact => artifact.kind === 'video') && <p className="muted">No video was recorded for this run. Available observation images are shown in Episodes.</p>}
            <div className="artifact-list">{artifacts.filter(artifact => artifact.kind !== 'image').map(artifact =>
              <a key={artifact.path} href={artifactUrl(run.id, artifact.path)} target="_blank" rel="noreferrer"><Icon name="file" size={19} /><div><strong>{artifact.path.split('/').pop()}</strong><span>{artifact.path}</span></div><span>{artifact.size < 1024 ? `${artifact.size} B` : `${(artifact.size / 1024).toFixed(1)} KB`}</span></a>
            )}</div>
          </> : <Empty title="No artifacts yet" icon="file">{run.status === 'queued' ? 'Files will appear after the worker begins this experiment.' : 'No downloadable artifacts are available for this experiment.'}</Empty>}
      </>}
      {tab === 'configuration' && <><div className="section-heading"><h3>Execution snapshot</h3><span className="tag">Read-only</span></div>{config ? <><dl className="snapshot-details"><div><dt>Configuration</dt><dd>{config.name}</dd></div><div><dt>Configuration fingerprint</dt><dd><code>{config.fingerprint}</code></dd></div><div><dt>Original prompt fingerprint</dt><dd><code>{config.snapshot.prompt_sha256 ?? 'Not recorded in this historical run'}</code></dd></div><div><dt>AMP execution fingerprint</dt><dd><code>{config.snapshot.execution_sha256 ?? 'Not recorded'}</code></dd></div></dl><details><summary>Full configuration JSON</summary><pre>{JSON.stringify(config.snapshot, null, 2)}</pre></details></> : <p>Configuration is loading.</p>}<details><summary>Experiment specification</summary><pre>{JSON.stringify(run.spec, null, 2)}</pre></details></>}
    </div>
  </>;
}

function EventList({ events, compact = false }: { events: RunEvent[]; compact?: boolean }) {
  return events.length ? <ol className={`event-list ${compact ? 'compact' : ''}`}>{events.map(event => <li key={event.id}><span className="event-dot" /><div><div className="event-title"><strong>{event.kind.replaceAll('.', ' · ')}</strong><time>{date(event.created_at)}</time></div><p>{event.message}</p></div></li>)}</ol> : <p className="muted">Waiting for execution events.</p>;
}

function EpisodeView({ run }: { run: Experiment }) {
  const [selectedIndex, setSelectedIndex] = useState(0);
  const episodes = run.report?.episodes ?? [];
  const selected = episodes[selectedIndex];
  if (!episodes.length) return <Empty title="No episode records yet" icon="robot">{run.mode === 'preflight' ? 'Preflights validate configuration without executing robot tasks.' : 'AMP writes physical outcomes after each episode completes.'}</Empty>;
  return <><label className="field">Episode<select value={selectedIndex} onChange={e => setSelectedIndex(Number(e.target.value))}>{episodes.map((episode, i) => <option value={i} key={`${episode.task}-${episode.episode}`}>{taskName(episode.task)} · episode {episode.episode} · {episode.success === true ? 'Succeeded' : episode.success === false ? 'Failed' : 'Unscored'}</option>)}</select></label>{selected && <EpisodeDetail runId={run.id} episode={selected} key={`${selected.task}-${selected.episode}`} />}</>;
}

function EpisodeDetail({ runId, episode }: { runId: string; episode: Episode }) {
  const [trace, setTrace] = useState<TraceEvent[]>([]);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(false);
  const [exhausted, setExhausted] = useState(false);
  const [error, setError] = useState('');
  const loadTrace = async () => {
    if (!episode.trace_path) return;
    setLoading(true);
    try {
      const data = await api<{ events: TraceEvent[]; next_offset: number }>(`/experiments/${runId}/trace?path=${encodeURIComponent(episode.trace_path)}&offset=${offset}&limit=40`);
      setTrace(current => [...current, ...data.events]); setOffset(data.next_offset); setExhausted(data.events.length < 40); setError('');
    } catch (e) { setError(errorMessage(e)); }
    finally { setLoading(false); }
  };
  return <><div className="episode-summary"><Status value={episode.success === true ? 'succeeded' : episode.success === false ? 'failed' : 'unscored'} /><span>{seconds(episode.agent_wall_s)} agent time</span><span>{number(Object.values(episode.model_calls).reduce((a, b) => a + b, 0))} model requests</span></div><dl className="episode-metadata"><div><dt>Termination</dt><dd>{episode.end_reason ?? 'Not recorded'}</dd></div><div><dt>Initial state fingerprint</dt><dd><code title={episode.initial_fingerprint}>{episode.initial_fingerprint?.slice(0, 24) ?? 'Not recorded'}{episode.initial_fingerprint ? '…' : ''}</code></dd></div></dl><div className="section-heading"><h3>Robot observations</h3><span>{episode.images.length} available images</span></div>{episode.images.length ? <div className="image-grid">{episode.images.map((path, i) => <a href={artifactUrl(runId, path)} key={path} target="_blank" rel="noreferrer"><img src={artifactUrl(runId, path)} loading="lazy" alt={`${taskName(episode.task)} observation ${i + 1}`} /><span>{path.split('/').pop()?.replace(/_/g, ' ')}</span></a>)}</div> : <p className="muted">No observation images were recorded.</p>}<div className="section-heading"><h3>Agent trace</h3><span>{number(episode.trace_events)} recorded events</span></div><p className="muted">Inspect model requests, tool calls, and results in their recorded order. Large event details are shortened in this viewer.</p>{error && <p role="alert" className="inline-error">{error}</p>}<div className="trace-list">{trace.map(event => <details key={event.index}><summary><span className="trace-index">{event.index}</span><code>{event.kind}</code>{event.time && <time>{new Date(event.time * 1000).toLocaleTimeString()}</time>}</summary><pre>{prettyDetail(event.detail)}{event.truncated ? '\n[Details truncated in viewer; download the trace for the full record.]' : ''}</pre></details>)}</div>{episode.trace_path && !exhausted && <button className="button secondary" disabled={loading} onClick={() => void loadTrace()}>{loading ? 'Loading events…' : trace.length ? 'Load next 40 events' : 'Load first 40 events'}</button>}{exhausted && <p className="muted">End of recorded trace.</p>}</>;
}

function prettyDetail(value: string) { try { return JSON.stringify(JSON.parse(value), null, 2); } catch { return value; } }

function ImportModal({ candidates, onClose, onSaved }: { candidates: ImportCandidate[]; onClose: () => void; onSaved: (run: Experiment) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError('');
    const data = new FormData(event.currentTarget);
    try { await onSaved(await api<Experiment>('/imports', { method: 'POST', body: JSON.stringify({ relative_path: data.get('path'), name: data.get('name') }) })); }
    catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  };
  return <Modal title="Import an AMP run" subtitle="Bring existing robot evaluations into the workbench." onClose={onClose}><form className="modal-form" onSubmit={submit}><div className="info-banner small"><Icon name="import" size={19} /><p>Imports saved scores, model usage, traces, and observations. This makes no new model requests and does not rerun the robot.</p></div><label className="field">Run directory<select name="path" required defaultValue=""><option value="" disabled>Select an existing run</option>{candidates.map(candidate => <option key={candidate.relative_path} value={candidate.relative_path}>{candidate.relative_path} · {candidate.episodes} episodes</option>)}</select></label><label className="field">Display name<input name="name" placeholder="e.g. GPT-4.1 · held-out cube tasks" required maxLength={100} /></label>{!candidates.length && <p className="muted">Looking for AMP records under the project's runs directory. No available runs have loaded yet.</p>}{error && <p className="inline-error" role="alert">{error}</p>}<div className="modal-footer"><button className="button secondary" type="button" onClick={onClose}>Cancel</button><button className="button primary" type="submit" disabled={busy || !candidates.length}>{busy ? 'Importing…' : 'Import results'}</button></div></form></Modal>;
}
