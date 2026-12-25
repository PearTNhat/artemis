/** The notes the AI wrote, one row per step, for the list that jumps to a step. */
import { isActionFailed } from './action-formatter.util';
import { getSystemNotice } from './system-notice.util';

export interface StepNote {
  step: number;
  text: string;
  /** What the system did with that step, when it was not simply sent ("Hệ thống chặn"), or that it failed. */
  outcome: string;
}

export function collectStepNotes(steps: { step: number | null; blocks: { data?: any }[] }[]): StepNote[] {
  const notes: StepNote[] = [];
  for (const { step, blocks } of steps) {
    if (step === null) continue;
    for (const { data } of blocks) {
      const text = String(data?.operator_raw_thinking || '').trim();
      // A line that starts with "[system]" is written by the system, not by the AI.
      if (!text || text.startsWith('[system]')) continue;
      notes.push({ step, text, outcome: getSystemNotice(data)?.label || (isActionFailed(data.action_taken, data) ? 'Thao tác lỗi' : '') });
    }
  }
  return notes;
}
