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


import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, computed, effect, inject, input, output, signal, viewChild } from '@angular/core';
import { AgentService, StepDebug, StepDebugAction } from '../../services/agent.service';
import { guardReason } from '../../utils/system-notice.util';

const TIMES: [string, string][] = [
  ['llm_s', 'AI trả lời'], ['action_s', 'Thao tác'], ['observe_s', 'Đọc lại màn'], ['user_wait_s', 'Chờ bạn'],
  ['prep_s', 'Chuẩn bị'], ['other_s', 'Việc khác'], ['total_s', 'Tổng']
];

const EVENTS: Record<string, string> = {
  model_requested: 'Hỏi AI', model_replied: 'AI trả lời', action_done: 'Có kết quả', turn_finished: 'Xong lượt'
};

const ROLES: Record<string, string> = {
  system: 'Luật chung', screen: 'Yêu cầu / màn hình', ai: 'AI đã trả lời', result: 'Kết quả thao tác'
};

const FORM_LEVELS: Record<string, string> = {
  VERIFIED: 'Đã xác nhận đủ', CONTRADICTED: 'Có ô chưa được tick', UNKNOWN: 'Chưa đủ bằng chứng'
};

/** One step of a run, opened from the list of notes: what the AI got, what stopped it, what came of it. */
@Component({
  selector: 'app-step-debug',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './step-debug.component.html',
  styleUrl: './step-debug.component.scss'
})
export class StepDebugComponent implements AfterViewInit {
  private readonly agent = inject(AgentService);

  readonly sessionId = input.required<string>();
  readonly step = input.required<number>();
  /** The steps the arrows go through. */
  readonly steps = input<number[]>([]);
  readonly stepChange = output<number>();
  readonly closed = output<void>();

  private readonly dialog = viewChild.required<ElementRef<HTMLDialogElement>>('dialog');

  readonly data = signal<StepDebug | null>(null);
  readonly error = signal('');

  readonly previous = computed(() => this.steps().filter((s) => s < this.step()).at(-1) ?? null);
  readonly next = computed(() => this.steps().find((s) => s > this.step()) ?? null);
  readonly times = computed(() => TIMES
    .map(([key, label]) => ({ label, value: this.data()?.times[key] }))
    .filter((t): t is { label: string; value: number } => typeof t.value === 'number' && t.value >= 0.05));
  /** The newest message is the one the AI answered; the rest is history. */
  readonly screen = computed(() => this.data()?.messages.at(-1)?.text ?? '');
  readonly history = computed(() => this.data()?.messages.slice(0, -1) ?? []);

  readonly roleLabel = (role: string): string => ROLES[role] || role;
  readonly eventLabel = (event: string): string => EVENTS[event] || event;
  readonly formLabel = (level: string): string => FORM_LEVELS[level] || level;
  readonly guardReason = guardReason;

  constructor() {
    effect((onCleanup) => {
      this.data.set(null);
      this.error.set('');
      const request = this.agent.fetchStepDebug(this.sessionId(), this.step()).subscribe({
        next: (d) => this.data.set(d),
        error: () => this.error.set('Không đọc được dữ liệu của step này. Nếu vừa cập nhật code, hãy khởi động lại server.')
      });
      onCleanup(() => request.unsubscribe());
    });
  }

  /** The browser's top layer: the side column of the page has its own stacking and covers a plain overlay. */
  ngAfterViewInit(): void {
    this.dialog().nativeElement.showModal();
  }

  close(): void {
    this.closed.emit();
  }

  image(name: string): string {
    return `/api/images/${encodeURIComponent(name.replace(/\.jpg$/, ''))}.jpg`;
  }

  result(a: StepDebugAction): { kind: 'ok' | 'stopped' | 'changed' | 'same'; label: string } {
    if (a.status !== 'success') return { kind: 'stopped', label: a.guard ? 'Bị chặn' : 'Lỗi' };
    if (a.guard) return { kind: 'changed', label: 'Hệ thống làm thay' };
    return a.no_effect ? { kind: 'same', label: 'Màn không đổi' } : { kind: 'ok', label: 'Đã thực hiện' };
  }

  args(a: StepDebugAction): string {
    return Object.entries(a.args || {})
      .filter(([key]) => key !== 'note')
      .map(([key, value]) => `${key}: ${typeof value === 'string' ? value : JSON.stringify(value)}`)
      .join('\n');
  }
}
