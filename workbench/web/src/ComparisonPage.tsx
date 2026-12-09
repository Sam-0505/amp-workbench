import { useEffect, useRef, useState, type FormEvent } from 'react';
import { api } from './api';
import type { Comparison, Experiment } from './types';
import { Empty, Status, errorMessage, number, seconds, taskName } from './ui';

interface ComparisonPageProps {
  runs: Experiment[];
  onError: (message: string) => void;
  onClearError?: () => void;
  onLoadMore?: () => void | Promise<void>;
  hasMore?: boolean;
  loadingMore?: boolean;
  describeRun?: (run: Experiment) => string;
}

export function ComparisonPage({
  runs, onError, onClearError, onLoadMore, hasMore = false, loadingMore = false, describeRun,
}: ComparisonPageProps) {
  const available = runs.filter(run => run.mode === 'evaluation' && run.status === 'completed' && run.report);
  const [baseline, setBaseline] = useState('');
  const [candidate, setCandidate] = useState('');
  const [successDrop, setSuccessDrop] = useState('0');
  const [tokenIncrease, setTokenIncrease] = useState('25');
  const [result, setResult] = useState<Comparison | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const requestVersion = useRef(0);
  const controller = useRef<AbortController | null>(null);

  useEffect(() => () => {
    requestVersion.current += 1;
    controller.current?.abort();
  }, []);

  const invalidate = () => {
    // A generation check also rejects stale responses if a transport ignores abort.
    requestVersion.current += 1;
    controller.current?.abort();
    controller.current = null;
    setBusy(false);
    setResult(null);
    if (busy || result) setNotice('Settings changed. Compare again to update the result.');
  };

  const changeBaseline = (value: string) => {
    invalidate();
    setBaseline(value);
    if (candidate === value) setCandidate('');
  };

  const compare = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    controller.current?.abort();
    const activeController = new AbortController();
    controller.current = activeController;
    const version = ++requestVersion.current;
    const payload = {
      baseline_id: baseline,
      candidate_id: candidate,
      max_success_drop: Number(successDrop) / 100,
      max_token_increase: Number(tokenIncrease) / 100,
    };
    setBusy(true);
    setResult(null);
    setNotice('');
    try {
      const comparison = await api<Comparison>('/comparisons', {
        method: 'POST', body: JSON.stringify(payload), signal: activeController.signal,
      });
      if (version !== requestVersion.current || activeController.signal.aborted) return;
      setResult(comparison);
      onClearError?.();
    } catch (error) {
      if (version !== requestVersion.current || activeController.signal.aborted) return;
      onError(errorMessage(error));
    } finally {
      if (version === requestVersion.current) {
        controller.current = null;
        setBusy(false);
      }
    }
  };

  const optionLabel = (run: Experiment) => `${run.name}${describeRun ? ` · ${describeRun(run)}` : ''}`;
  const validSelection = available.some(run => run.id === baseline) && available.some(run => run.id === candidate) && baseline !== candidate;

  return <>
    <div className="page-heading">
      <div><span className="overline">CONFIGURATION CHECKS</span><h1>Compare runs</h1><p>Check a candidate against a baseline using explicit acceptance rules.</p></div>
    </div>
    <div className="comparison-layout">
      <section className="comparison-form panel">
        <h2>Choose evaluations</h2>
        <p className="muted">Both runs need the same task coverage, episode indices, simulator states, and recorded task protocol.</p>
        <p className="form-help">Showing {runs.length} loaded experiments; {available.length} completed evaluations available.</p>
        {hasMore && onLoadMore && <button className="button secondary full-width" type="button" disabled={loadingMore} onClick={() => void onLoadMore()}>
          {loadingMore ? 'Loading older experiments…' : 'Load older experiments'}
        </button>}
        <form onSubmit={compare}>
          <label className="field">Baseline
            <select required value={baseline} onChange={event => changeBaseline(event.target.value)}>
              <option value="" disabled>Select baseline evaluation</option>
              {available.map(run => <option key={run.id} value={run.id}>{optionLabel(run)}</option>)}
            </select>
          </label>
          <label className="field">Candidate
            <select required value={candidate} onChange={event => { invalidate(); setCandidate(event.target.value); }}>
              <option value="" disabled>Select candidate evaluation</option>
              {available.filter(run => run.id !== baseline).map(run => <option key={run.id} value={run.id}>{optionLabel(run)}</option>)}
            </select>
          </label>
          <div className="section-heading"><h3>Acceptance rules</h3></div>
          <label className="field">Allowed success-rate drop (percentage points)
            <input name="success" type="number" value={successDrop} min={0} max={100} step={0.1} required onChange={event => { invalidate(); setSuccessDrop(event.target.value); }} />
          </label>
          <label className="field">Allowed token increase (%)
            <input name="tokens" type="number" value={tokenIncrease} min={0} max={1000} step={0.1} required onChange={event => { invalidate(); setTokenIncrease(event.target.value); }} />
          </label>
          <p className="form-help">The candidate must also have zero recorded API errors. These are checks on observed episodes, not statistical proof or an automatic deployment.</p>
          <button className="button primary full-width" type="submit" disabled={busy || !validSelection}>{busy ? 'Comparing…' : 'Compare evaluations'}</button>
          {notice && <p className="form-help" role="status">{notice}</p>}
        </form>
        {available.length < 2 && <p className="inline-note">Import or complete at least two evaluations to compare them.</p>}
      </section>
      <section className="comparison-result panel" aria-busy={busy}>
        {result ? <>
          <div className="comparison-decision">
            <span className="overline">COMPARISON RESULT</span>
            <div><Status value={result.decision} /><h2>{result.decision === 'pass' ? 'Acceptance checks passed' : result.decision === 'fail' ? 'Acceptance checks failed' : 'Comparison blocked'}</h2></div>
            <p>{result.decision === 'blocked' ? 'Resolve the compatibility issues below before judging this change.' : 'The decision applies to these recorded episodes and your selected thresholds.'}</p>
          </div>
          {result.reasons.map(reason => <div className="run-message is-error" key={reason}><p>{reason}</p></div>)}
          {result.checks.length > 0 && <div className="table-scroll">
            <table><thead><tr><th>Check</th><th>Baseline</th><th>Candidate</th><th>Result</th></tr></thead>
              <tbody>{result.checks.map(check => <tr key={check.name}>
                <td><strong>{check.name}</strong><span className="cell-note">{check.rule}</span></td>
                <td>{check.name === 'Physical success rate' ? `${(check.baseline * 100).toFixed(1)}%` : number(check.baseline)}</td>
                <td>{check.name === 'Physical success rate' ? `${(check.candidate * 100).toFixed(1)}%` : number(check.candidate)}</td>
                <td><Status value={check.passed ? 'pass' : 'fail'} /></td>
              </tr>)}</tbody>
            </table>
          </div>}
          {result.configuration_changes && result.configuration_changes.length > 0 && <section className="configuration-changes" aria-label="Configuration changes"><div className="section-heading"><h3>What changed</h3></div><div className="table-scroll"><table><thead><tr><th>Setting</th><th>Baseline</th><th>Candidate</th></tr></thead><tbody>{result.configuration_changes.map(change => <tr key={change.field}><td>{change.name}</td><td>{String(change.baseline ?? 'Not recorded')}</td><td>{String(change.candidate ?? 'Not recorded')}</td></tr>)}</tbody></table></div></section>}
              <DetailedComparison result={result} />
          {result.paired_episodes && <>
            <div className="section-heading"><h3>Paired physical outcomes</h3></div>
            <div className="table-scroll"><table><thead><tr><th>Task</th><th>Episode</th><th>Baseline</th><th>Candidate</th></tr></thead>
              <tbody>{result.paired_episodes.map(row => <tr key={`${row.task}-${row.episode}`}>
                <td>{taskName(row.task)}</td><td>{row.episode}</td><td>{row.baseline_success ? 'Succeeded' : 'Failed'}</td><td>{row.candidate_success ? 'Succeeded' : 'Failed'}</td>
              </tr>)}</tbody>
            </table></div>
          </>}
          <p className="footnote">{result.scope ?? 'No acceptance decision was made.'}</p>
        </> : busy ? <div role="status"><Empty title="Comparing evaluations…" icon="compare">Waiting for the result for your current settings.</Empty></div> : <Empty title="See what changed" icon="compare">Choose a baseline and candidate to compare physical task success and reported model usage.</Empty>}
      </section>
    </div>
  </>;
}

function DetailedComparison({ result }: { result: Comparison }) {
  if (!result.metrics?.length) return null;
  const format = (value: number | null, unit: string) => value == null ? 'Not recorded' : unit === 'seconds' ? seconds(value) : number(value);
  return <section className="detailed-comparison" aria-label="Detailed model metrics">
    <div className="section-heading"><h3>Detailed metrics</h3></div>
    <p className="muted">Change means candidate minus baseline. These measurements help explain the result; acceptance uses the rules above.</p>
    {result.baseline && result.candidate && <div className="comparison-identities">
      <div><strong>Baseline: {result.baseline.name}</strong><span>Recorded model: {result.baseline.model}</span><span>Architecture: {result.baseline.architecture ?? result.baseline.harness ?? 'Not recorded'}</span></div>
      <div><strong>Candidate: {result.candidate.name}</strong><span>Recorded model: {result.candidate.model}</span><span>Architecture: {result.candidate.architecture ?? result.candidate.harness ?? 'Not recorded'}</span></div>
    </div>}
    <div className="table-scroll"><table aria-label="Detailed metrics comparison">
      <thead><tr><th>Metric</th><th>Baseline</th><th>Candidate</th><th>Change</th></tr></thead>
      <tbody>{result.metrics.map(metric => <tr key={metric.key}>
        <td><strong>{metric.name}</strong><span className="cell-note">{metric.description}</span></td>
        <td>{format(metric.baseline, metric.unit)}</td><td>{format(metric.candidate, metric.unit)}</td>
        <td>{metric.delta == null ? 'Not recorded' : metric.delta === 0 ? 'No change' : `${metric.delta > 0 ? '+' : '−'}${format(Math.abs(metric.delta), metric.unit)}`}
          {metric.delta != null && metric.delta !== 0 && metric.change_percent != null && <span className="cell-note">{metric.change_percent > 0 ? '+' : ''}{metric.change_percent.toFixed(1)}%</span>}
        </td>
      </tr>)}</tbody>
    </table></div>
    <p className="footnote">Times and errors are recorded observations. Tool errors can occur even when the robot eventually succeeds. Dollar cost is unavailable without TAMU pricing.</p>
  </section>;
}
