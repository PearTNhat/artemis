/**
 * Copyright 2026 Google LLC
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

export interface ModelInfo {
  name: string;
  id: string;
  provider: string;
  architecture?: string;
}

export interface PendingChoiceOption {
  id: string;
  label: string;
  detail?: string;
  /** Drawn dimmed on the phone (sold out / disabled): shown but not selectable. */
  unavailable?: boolean;
  /** The app had chosen it before the card was shown. */
  selected?: boolean;
  group?: string;
  group_rule?: string;
  group_multi_select?: boolean;
  group_max_select?: number | null;
  index?: number;
  kind?: 'auto' | 'custom' | 'manual';
}

export interface PendingChoiceGroup {
  id: string;
  title: string;
  rule?: string;
  required?: boolean;
  multi_select?: boolean;
  max_select?: number | null;
  option_ids: string[];
}

/** Note box / quantity stepper found on the form; absent when the app shows none. */
export interface PendingChoiceExtras {
  note?: { title?: string; hint?: string; value?: string };
  quantity?: { value: number };
  /** Text boxes the goal gives no value for (L-186). */
  fields?: ChoiceField[];
}

export interface ChoiceField {
  id: string;
  label: string;
  required?: boolean;
  skip_label?: string;
  /** The option that leaves this box out (L-251). */
  or_option?: string;
}

export interface PendingChoice {
  choice_id: string;
  session_id?: string | null;
  kind: 'pick_item' | 'stuck' | 'form_options' | 'confirm_rules' | 'confirm_tap';
  question: string;
  /** form_options: true for a checkbox group or multi-group form. */
  multi_select?: boolean;
  max_select?: number | null;
  groups?: PendingChoiceGroup[];
  extras?: PendingChoiceExtras;
  /** What answers each item the form marks as required; the server checks the same list (L-315). */
  required_answers?: Array<{ label: string; option_ids: string[]; field_ids: string[]; may_stay_empty?: boolean }>;
  options: PendingChoiceOption[];
  reason?: string;
  screenshot_path?: string | null;
  screenshot_url?: string | null;
  created_at?: number;
  waiting_seconds?: number;
}

export interface UserChoiceAnswer {
  choice_id?: string;
  type: 'option' | 'options' | 'auto' | 'custom' | 'manual' | 'cancelled' | string;
  option_id?: string;
  option_ids?: string[];
  label?: string;
  labels?: string[];
  detail?: string;
  details?: string[];
  group_selections?: Array<{
    id?: string;
    title?: string;
    rule?: string;
    option_ids: string[];
    labels?: string[];
    details?: string[];
  }>;
  text?: string;
  note?: string;
  quantity?: number;
  source?: string;
}

export interface UserChoiceHistoryItem {
  choice_id: string;
  session_id?: string | null;
  kind: 'pick_item' | 'stuck' | 'form_options' | 'confirm_rules' | 'confirm_tap' | string;
  question: string;
  reason?: string;
  options: PendingChoiceOption[];
  groups?: PendingChoiceGroup[];
  multi_select?: boolean;
  max_select?: number | null;
  screenshot_path?: string | null;
  screenshot_url?: string | null;
  created_at?: number | null;
  resolved_at?: number | null;
  waited_s?: number;
  status: 'resolved' | 'cancelled' | string;
  answer: UserChoiceAnswer;
  answer_summary?: string;
}

export interface TaskQueueItem {
  session_id: string;
  goal: string;
  profile?: string;
  status: 'pending' | 'running' | 'paused' | 'awaiting_user' | 'completed' | 'failed' | 'cancelled';
  created_at?: number;
  start_time?: number;
  device_serial?: string | null;
  device_id?: string | null;
}

export interface Session {
  session_id: string;
  initial_goal: string;
  start_time: number;
  end_time?: number;
  status?: string;
  awaiting_user?: boolean;
  pending_choice?: PendingChoice | null;
  video_url?: string;
  recording_status?: 'recording' | 'finalizing' | 'processing' | 'ready' | 'failed' | 'unavailable';
  model_info?: ModelInfo;
  device_serial?: string | null;
  device_id?: string | null;
  device_info?: any;
}

export interface AgentStatusResponse {
  status: 'idle' | 'running' | 'paused' | 'completed' | 'offline';
  awaiting_user?: boolean;
  pending_choice?: PendingChoice | null;
  session_id?: string | null;
  goal?: string | null;
  pid?: number | null;
  queue?: (TaskQueueItem | string)[];
  background_tasks?: any[];
  model_info?: ModelInfo | null;
  paused_error?: string | null;
}

/** Workflow execution / recording metadata persisted on `device_info.workflow`. */
export interface SessionWorkflowInfo {
  mode?: 'off' | 'record' | 'replay' | string | null;
  workflow_id?: string | null;
  package?: string | null;
  autopilot_steps?: number;
  selector_calls?: number;
  slots?: Record<string, string>;
  saved?: boolean;
}

/** Per-run Pro tuning persisted with the session (`device_info.run_tuning`). */
export interface SessionRunTuning {
  verification_level?: string | null;
  explorer_mode?: string | null;
}

/** `GET /api/sessions/{id}/usage`: session-wide LLM usage and the live executor context. */
export interface SessionUsage {
  session_id: string;
  llm_calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cached_tokens: number;
  /** Prompt size of the latest Operator / Flash runner call; null before the first call. */
  operator_context_tokens: number | null;
  operator_context_window_tokens: number;
  operator_context_updated_at?: number | null;
  profile?: string | null;
  run_tuning?: SessionRunTuning | null;
}

export type AgentStatus = 'idle' | 'running' | 'completed' | 'offline' | string;

export type TaskStatus = 'running' | 'paused' | 'awaiting_user' | 'completed' | 'pending' | 'failed' | 'cancelled';

