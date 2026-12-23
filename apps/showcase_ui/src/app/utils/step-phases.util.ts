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

/** Where the time of one step went (L-274). Written by `artemis/utils/step_clock.py`. */
export interface StepPhases {
  total_s: number;
  seconds: Record<string, number>;
  counts: Record<string, number>;
}

export interface PhaseColumn {
  key: string;
  label: string;
  hint: string;
}

export interface PhaseShare extends PhaseColumn {
  seconds: number;
  count: number;
}

export const PHASE_COLUMNS: PhaseColumn[] = [
  { key: 'ai', label: 'AI', hint: 'Chờ model trả lời, gồm cả các câu hỏi phụ của hệ thống' },
  { key: 'action', label: 'Thao tác', hint: 'Bấm, vuốt, gõ chữ trên máy' },
  { key: 'wait', label: 'Chờ màn', hint: 'Chờ màn hình đứng yên, chưa tính thời gian chụp' },
  { key: 'capture', label: 'Chụp', hint: 'Chụp màn hình và chuyển ảnh về máy tính' },
  { key: 'read', label: 'Đọc màn', hint: 'Đọc chữ, nút, icon trong ảnh' },
  { key: 'user', label: 'Chờ bạn', hint: 'Chờ bạn trả lời thẻ' },
  { key: 'other', label: 'Khác', hint: 'Phần chưa đo riêng' }
];

export function phaseShares(phases: StepPhases | null | undefined): PhaseShare[] {
  if (!phases?.seconds) return [];
  return PHASE_COLUMNS
    .map((column) => ({
      ...column,
      seconds: Number(phases.seconds[column.key]) || 0,
      count: Number(phases.counts?.[column.key]) || 0
    }))
    .filter((share) => share.seconds >= 0.05);
}

/** The phases of all steps shown under one header, added up; null for runs recorded before L-274. */
export function sumPhases(steps: any[]): StepPhases | null {
  const all: StepPhases[] = steps.map((step) => step?.extra_metadata?.phases).filter((p) => p?.seconds);
  if (!all.length) return null;
  const add = (key: 'seconds' | 'counts') => all.reduce<Record<string, number>>((sum, phases) => {
    for (const [name, value] of Object.entries(phases[key] || {})) sum[name] = (sum[name] || 0) + Number(value);
    return sum;
  }, {});
  return { total_s: all.reduce((t, p) => t + p.total_s, 0), seconds: add('seconds'), counts: add('counts') };
}

/** The phase that took longest, to point at in a row. */
export function slowestPhase(phases: StepPhases | null | undefined): string {
  return phaseShares(phases).reduce((best, s) => (s.seconds > best.seconds ? s : best), { key: '', seconds: 0 }).key;
}
