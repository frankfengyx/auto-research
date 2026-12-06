export type AgentId = 'codex' | 'qwen' | 'kimi' | 'workbuddy'
export interface RuntimeConfig { agent: AgentId; model: string | null; provider: string | null; effort: string | null }
export interface RuntimeModel { id: string; name: string; provider: string | null; efforts: string[]; default_effort?: string | null }
export interface ExecutionInfo {
  backend?: string; ready?: boolean; gpu?: boolean;
  gpu_details?: {
    mode: 'auto' | 'off' | 'host'; physical_present: boolean; devices: string[];
    driver: { available: boolean; device_count: number; error?: string };
    framework: { python?: string; status?: string; torch_version?: string; cuda_version?: string; cuda_available: boolean; compute_ok: boolean; device_name?: string; error?: string };
  }
}
export interface RuntimeInfo { execution?: ExecutionInfo; id: AgentId; name: string; installed: boolean; ready: boolean; version?: string | null; error?: string | null; default_model?: string | null; default_provider?: string | null; default_effort?: string | null; models: RuntimeModel[]; capabilities: Record<string, unknown> }
export interface Project { id: string; language?: 'zh' | 'en'; name: string; goal?: string; status: string; current_stage?: string; mode?: string; is_demo?: boolean; created_at?: string; runtime?: RuntimeConfig; batch_runtime?: RuntimeConfig | null; [key: string]: unknown }
export interface Message { id: string; role: string; content: string; created_at?: string; agent_role?: string; [key: string]: unknown }
export interface Artifact { id: string; title?: string; name?: string; filename?: string; kind?: string; mime_type?: string; stage?: string; version?: number; created_at?: string; validation_status?: string; [key: string]: unknown }
export interface DecisionOption { id: string; label: string; description?: string; recommended?: boolean }
export interface Decision { id: string; type?: string; kind?: string; title: string; description?: string; status: string; options: DecisionOption[]; selected_option_id?: string; created_at?: string; [key: string]: unknown }
export interface Reference { id: string; mime_type?: string; name?: string; filename?: string; size?: number; created_at?: string; [key: string]: unknown }
export interface Run { id: string; role?: string; agent_role?: string; status: string; summary?: string; stage?: string; requested_runtime?: RuntimeConfig | null; resolved_runtime?: RuntimeConfig | null; is_demo?: boolean; [key: string]: unknown }
export interface Event { id?: string; type?: string; content?: string; message?: string; created_at?: string; [key: string]: unknown }
export interface ProjectDetail { project: Project; messages: Message[]; artifacts: Artifact[]; decisions: Decision[]; runs: Run[]; references: Reference[]; events: Event[]; interactions?: NativeInteraction[] }
export interface Status { ready?: boolean; codex_available?: boolean; authenticated?: boolean; status?: string; message?: string; [key: string]: unknown }
export type ActivityKind = 'stage' | 'tool' | 'command' | 'file' | 'web' | 'commentary' | 'plan' | 'retry'
export type ActivityState = 'running' | 'completed' | 'failed' | 'cancelled' | 'interrupted' | 'info'
export interface ActivityItem { id: string; kind: ActivityKind; status: ActivityState; label: string; detail?: string; command?: string; exit_code?: number; started_at?: string; finished_at?: string }
export interface RunActivityData { run_id: string; items: ActivityItem[]; updated_at: string | null; source: 'live' | 'history' | 'empty'; truncated: boolean; catching_up?: boolean }

export interface WorkspaceFile { path: string; name: string; size: number; mime_type: string; mtime: string | number; category: string; editable: boolean }
export interface FileContent { path: string; text: string | null; sha256: string | null; mime_type: string; size: number; previewable: boolean; editable: boolean; deleted?: boolean; version?: FileVersion }
export interface FileVersion { id: string; sha256: string | null; size: number; created_at: string; actor: string; run_id: string | null; deleted: boolean }
export interface ProjectPreferences { mode: 'autonomous' | 'collaborative'; max_minutes: number | null }

export interface NativeInteraction { id: string; agent: string; method: string; params: Record<string, unknown>; status: string }
