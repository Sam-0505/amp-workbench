import { useEffect, useState, type CSSProperties } from 'react';
import { api } from './api';
import { Empty, Icon, errorMessage } from './ui';
import type { Experiment, InfrastructureSpan, InfrastructureTraceData } from './types';

const active = new Set(['queued', 'running', 'cancelling']);
const serviceName = (service: string) => ({ 'amp-workbench-api': 'Experiment API', 'amp-workbench-worker': 'Execution worker', 'amp-execution': 'AMP runtime' }[service] ?? service);
const duration = (value: number | null | undefined) => value == null ? '—' : value === 0 ? '0s' : value < 0.001 ? '<1ms' : value < 1 ? `${Math.round(value * 1000)}ms` : value < 60 ? `${value.toFixed(2)}s` : `${(value / 60).toFixed(1)} min`;

export function InfrastructureTrace({ run }: { run: Experiment }) {
  const [data, setData] = useState<InfrastructureTraceData | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const [selectedId, setSelectedId] = useState('');

  useEffect(() => {
    let valid = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    setData(null);
    setError('');
    setLoading(true);
    async function load() {
      try {
        const result = await api<InfrastructureTraceData>(`/experiments/${run.id}/infrastructure`, { signal: controller.signal });
        if (valid) { setData(result); setError(''); }
      } catch (failure) {
        if (valid && !controller.signal.aborted) setError(errorMessage(failure));
      } finally {
        if (valid) {
          setLoading(false);
          if (active.has(run.status)) timer = setTimeout(() => void load(), 3000);
        }
      }
    }
    void load();
    return () => { valid = false; controller.abort(); if (timer) clearTimeout(timer); };
  }, [run.id, run.status, attempt]);

  const traceId = data?.trace_id ?? run.trace_id;
  const selected = data?.spans.find(span => span.id === selectedId) ?? data?.spans.find(span => span.status === 'error') ?? data?.spans.find(span => span.name === 'amp.execute') ?? data?.spans[0];
  const refresh = () => setAttempt(value => value + 1);

  return <section className="execution-view" aria-labelledby="execution-title">
    <div className="execution-heading"><div><span className="execution-kicker">INFRASTRUCTURE</span><h3 id="execution-title">Execution trace</h3><p>See where the experiment spent its time.</p></div><button className="button secondary small" onClick={refresh} disabled={loading}><Icon name="clock" size={16} />{loading ? 'Loading…' : 'Refresh trace'}</button></div>

    {loading && <div className="execution-loading" role="status"><span className="execution-loading-bar" /><strong>Loading execution timings</strong><p>Connecting the API, queue and AMP steps.</p></div>}
    {!loading && error && <div className="execution-state" role="alert"><Icon name="clock" size={24} /><h4>Couldn’t load the trace</h4><p>{error}</p><button className="button secondary" onClick={refresh}>Retry trace</button></div>}
    {!loading && !error && data && data.state !== 'ready' && <div className="execution-state">
      <Empty title={data.state === 'not_recorded' ? 'No infrastructure trace recorded' : data.state === 'pending' ? 'Waiting for execution timings' : 'This trace is unavailable'} icon="clock">
        {data.state === 'not_recorded' ? 'Historical imports keep their original agent records, but do not have an infrastructure trace. New experiments record one automatically.' : data.state === 'pending' ? 'Finished steps will appear here as the worker processes this experiment.' : 'The trace may have expired, or its storage is unavailable. Your experiment results and original AMP records are still separate.'}
      </Empty>
      {data.state !== 'not_recorded' && <button className="button secondary" onClick={refresh}>Check again</button>}
    </div>}

    {!loading && !error && data?.state === 'ready' && <>
      <div className="execution-stats">
        <TraceStat label="Total duration" value={duration(data.duration_s)} detail="Time covered by recorded steps" />
        <TraceStat label="Queue wait" value={duration(data.summary.queue_wait_s)} detail={data.summary.queue_wait_s == null ? 'Not recorded' : 'Before the worker received the job'} />
        <TraceStat label="AMP execution" value={duration(data.summary.amp_execution_s)} detail={data.summary.amp_execution_s == null ? 'Not recorded yet' : 'Includes AMP startup and shutdown'} />
        <TraceStat label="Model time" value={run.mode === 'preflight' ? 'Not run' : duration(data.summary.model_s)} detail={run.mode === 'preflight' ? 'Preflight makes no model calls' : data.summary.model_s == null ? 'No model spans recorded' : 'Sum of logical model requests'} />
      </div>

      <div className="execution-timeline-heading"><div><h4>What happened, and when</h4><p>{data.span_count} recorded steps across {data.service_count} services{active.has(run.status) ? ' · Updates automatically' : ''}</p></div><div className="execution-legend"><span><i className="execution-swatch queue" />Waiting</span><span><i className="execution-swatch execution" />Execution</span><span><i className="execution-swatch model" />Model</span></div></div>
      <div className="execution-chart" aria-label="Execution timing chart">
        <div className="execution-axis" aria-hidden="true"><span>STEP</span><div><span>0s</span><span>{duration((data.duration_s ?? 0) / 2)}</span><span>{duration(data.duration_s)}</span></div><span>TIME</span></div>
        {data.spans.map(span => <StageRow key={span.id} span={span} spans={data.spans} total={data.duration_s ?? 0} selected={selected?.id === span.id} onSelect={() => setSelectedId(span.id)} />)}
      </div>
      <p className="execution-chart-note">Select a step to inspect it. Nested steps can overlap; their durations do not add up to the total.</p>
      {data.truncated && <p className="execution-truncation">This view shows a limited number of steps. Open the full trace in Jaeger for further inspection.</p>}
      {selected && <StageDetails span={selected} />}
      {run.mode === 'preflight' && <div className="execution-preflight"><Icon name="check" size={18} /><p><strong>Configuration preflight.</strong> This validates the launch configuration without running a simulator or making model requests.</p></div>}
    </>}

    {traceId && /^[a-f0-9]{32}$/.test(traceId) && <footer className="execution-footer"><details><summary>Trace details</summary><dl><div><dt>Trace ID</dt><dd><code>{traceId}</code></dd></div><div><dt>Source</dt><dd>{data?.source === 'local' ? 'Local trace files' : data?.source === 'jaeger' ? 'Jaeger' : 'Not available'}</dd></div></dl></details><a href={`http://localhost:16686/trace/${traceId}`} target="_blank" rel="noopener noreferrer">Open in Jaeger</a></footer>}
  </section>;
}

function TraceStat({ label, value, detail }: { label: string; value: string; detail: string }) {
  return <div className="execution-stat"><span>{label}</span><strong>{value}</strong><p>{detail}</p></div>;
}

function StageRow({ span, spans, total, selected, onSelect }: { span: InfrastructureSpan; spans: InfrastructureSpan[]; total: number; selected: boolean; onSelect: () => void }) {
  let parent = span.parent_id;
  let depth = 0;
  const visited = new Set([span.id]);
  while (parent && depth < 3 && !visited.has(parent)) {
    visited.add(parent);
    const entry = spans.find(item => item.id === parent);
    if (!entry) break;
    depth += 1;
    parent = entry.parent_id;
  }
  const left = total > 0 ? Math.min(100, Math.max(0, span.start_offset_s / total * 100)) : 0;
  const width = total > 0 ? Math.min(100 - left, Math.max(0.5, span.duration_s / total * 100)) : 100;
  return <button className={`execution-stage ${selected ? 'selected' : ''} ${span.status === 'error' ? 'has-error' : ''}`} onClick={onSelect} aria-pressed={selected} aria-label={`${span.label}, ${duration(span.duration_s)}${span.status === 'error' ? ', error' : ''}`}>
    <span className="execution-stage-label" style={{ '--stage-depth': depth } as CSSProperties}><span className={`execution-stage-marker ${span.category}`} /><span><strong title={span.label}>{span.label}</strong><small>{serviceName(span.service)}</small></span></span>
    <span className="execution-stage-track" aria-hidden="true"><span className={`execution-stage-bar ${span.status === 'error' ? 'error' : span.category}`} style={{ left: `${left}%`, width: `${width}%` }} /></span>
    <span className="execution-stage-duration">{span.status === 'error' && <span className="execution-error-mark" aria-hidden="true">!</span>}{duration(span.duration_s)}</span>
  </button>;
}

function StageDetails({ span }: { span: InfrastructureSpan }) {
  const model = span.attributes['gen_ai.request.model'] ?? span.attributes['amp.model'];
  const errorType = span.attributes['error.type'];
  const tool = span.attributes['amp.tool.name'];
  return <section className="execution-inspector" aria-label="Selected execution step"><div className="execution-inspector-title"><div><span>SELECTED STEP</span><h4>{span.label}</h4></div><span className={`execution-step-status ${span.status === 'error' ? 'error' : ''}`}>{span.status === 'error' ? 'Error recorded' : 'Recorded'}</span></div><dl><div><dt>Duration</dt><dd>{duration(span.duration_s)}</dd></div><div><dt>Started after</dt><dd>{duration(span.start_offset_s)}</dd></div><div><dt>Service</dt><dd>{serviceName(span.service)}</dd></div>{model != null && <div><dt>Model</dt><dd>{String(model)}</dd></div>}{tool != null && <div><dt>Tool</dt><dd>{String(tool)}</dd></div>}{errorType != null && <div><dt>Error type</dt><dd>{String(errorType)}</dd></div>}</dl><details><summary>Technical name</summary><code>{span.name}</code></details></section>;
}
