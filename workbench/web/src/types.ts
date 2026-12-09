export interface ArchitecturePreset {
  id: string;
  name: string;
  harness: string;
  motion: string;
  perception: string;
  description: string;
  overlay_tags: string[];
  version: number;
}

export interface Configuration {
  id: string;
  name: string;
  fingerprint: string;
  created_at: number;
  snapshot: {
    model?: string;
    served_model?: string;
    episode_timeout_s?: number;
    prompt_sha256?: string;
    execution_sha256?: string;
    harness?: string;
    preset_id?: string;
    architecture?: ArchitecturePreset;
    provenance?: string;
    routing?: { policy?: string; episode_max_model_calls?: number; max_tokens?: number; cheap_model?: string; strong_model?: string };
    [key: string]: unknown;
  };
}

export interface Episode {
  task: string;
  episode: number;
  success: boolean | null;
  status?: string;
  end_reason?: string;
  agent_wall_s: number | null;
  model_calls: Record<string, number>;
  initial_fingerprint?: string;
  trace_events: number;
  trace_path?: string;
  images: string[];
}

export interface Summary {
  episodes: number;
  scored: number;
  succeeded: number;
  unscored: number;
  success_rate: number | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  model_requests: number;
  completed_agent_wall_seconds: number;
  tool_error_events: number;
  api_error_events: number;
  budget_exhaustion_events: number;
  incomplete_trace: boolean;
}

export interface Experiment {
  id: string;
  trace_id?: string | null;
  name: string;
  config_id: string;
  status: string;
  mode: 'preflight' | 'evaluation';
  origin: string;
  spec: { tasks: string[]; episodes: number; episode_start?: number };
  created_at: number;
  started_at: number | null;
  finished_at: number | null;
  heartbeat_at: number | null;
  message: string | null;
  report: {
    summary: Summary;
    tasks: Record<string, { episodes: number; succeeded: number; mean_agent_s: number | null }>;
    episodes: Episode[];
    scope: string;
  } | null;
}

export interface Health {
  database: string;
  broker: string;
  worker: string;
  execution_slots: number;
  version: string;
}

export interface ExperimentStats {
  total: number;
  imported: number;
  queued: number;
  running: number;
  cancelling: number;
  scored_episodes: number;
  model_requests: number;
}

export interface Catalog {
  presets: ArchitecturePreset[];
  models: { id: string; name: string }[];
  tasks: string[];
  prompt: string;
  billing: string;
}

export interface ImportCandidate { relative_path: string; episodes: number }
export interface RunEvent { id: number; created_at: number; kind: string; message: string }
export interface Artifact { path: string; size: number; kind: string }
export interface TraceEvent { index: number; kind: string; time: number; detail: string; truncated: boolean }
export interface InfrastructureSpan {
  id: string;
  parent_id: string | null;
  name: string;
  label: string;
  service: string;
  category: string;
  start_offset_s: number;
  duration_s: number;
  status: 'ok' | 'error' | 'unset';
  attributes: Record<string, string | number | boolean>;
}
export interface InfrastructureTraceData {
  trace_id: string | null;
  state: 'ready' | 'pending' | 'unavailable' | 'not_recorded';
  source: 'jaeger' | 'local' | null;
  duration_s: number | null;
  span_count: number;
  service_count: number;
  truncated: boolean;
  spans: InfrastructureSpan[];
  summary: { queue_wait_s: number | null; gpu_wait_s: number | null; amp_execution_s: number | null; simulator_s: number | null; model_s: number | null; tool_s: number | null };
}
export interface Comparison {
  decision: 'pass' | 'fail' | 'blocked';
  reasons: string[];
  checks: { name: string; baseline: number; candidate: number; passed: boolean; rule: string }[];
  baseline?: { id: string; name: string; model: string; configuration: string; architecture?: string; harness?: string };
  candidate?: { id: string; name: string; model: string; configuration: string; architecture?: string; harness?: string };
  configuration_changes?: { field: string; name: string; baseline: string | number | null; candidate: string | number | null }[];
  metrics?: { key: string; name: string; description: string; unit: 'seconds' | 'count'; baseline: number | null; candidate: number | null; delta: number | null; change_percent: number | null }[];
  paired_episodes?: { task: string; episode: number; baseline_success: boolean; candidate_success: boolean }[];
  scope?: string;
}
