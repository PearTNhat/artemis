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

import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  HostListener,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { AiIoLogResponse, SystemService } from '../../services/system.service';

@Component({
  selector: 'app-ai-log-modal',
  standalone: true,
  imports: [CommonModule, FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (isOpen()) {
      <div class="ai-log-backdrop" (click)="close()" role="dialog" aria-modal="true" aria-label="Session AI I/O Log">
        <div class="ai-log-dialog" (click)="$event.stopPropagation()">
          <!-- Header -->
          <div class="ai-log-header">
            <div class="ai-log-title-group">
              <span class="material-symbols-outlined title-icon">terminal</span>
              <span class="ai-log-title">AI I/O Log</span>
              @if (shortSessionId()) {
                <span class="ai-log-sid-pill" [title]="sessionId() || ''">{{ shortSessionId() }}</span>
              }
            </div>
            <div class="ai-log-header-actions">
              <button
                type="button"
                class="log-btn"
                [class.active]="autoRefresh()"
                (click)="toggleAutoRefresh()"
                [title]="autoRefresh() ? 'Tắt tự động làm mới (2.5s)' : 'Bật tự động làm mới mỗi 2.5s'"
              >
                <span class="material-symbols-outlined">{{ autoRefresh() ? 'sync' : 'sync_disabled' }}</span>
                <span>Auto</span>
              </button>
              <button
                type="button"
                class="log-btn"
                (click)="loadLog()"
                [disabled]="isLoading()"
                title="Tải lại log"
              >
                <span class="material-symbols-outlined" [class.spinning]="isLoading()">refresh</span>
                <span>Tải lại</span>
              </button>
              <button
                type="button"
                class="log-btn"
                (click)="copyLogContent()"
                [disabled]="!logData()?.content"
                title="Copy toàn bộ nội dung log đang hiển thị"
              >
                <span class="material-symbols-outlined">{{ copiedContent() ? 'check' : 'content_copy' }}</span>
                <span>{{ copiedContent() ? 'Đã copy' : 'Copy log' }}</span>
              </button>
              <button
                type="button"
                class="log-btn btn-close"
                (click)="close()"
                title="Đóng (Esc)"
                aria-label="Đóng"
              >
                <span class="material-symbols-outlined">close</span>
              </button>
            </div>
          </div>

          <!-- Session Path Bar -->
          <div class="ai-log-path-bar">
            <span class="path-label">
              <span class="material-symbols-outlined">folder_open</span>
              File:
            </span>
            <code class="path-value" [title]="logData()?.path || ''">{{ logData()?.path || 'Đang tải đường dẫn...' }}</code>
            <div class="path-actions">
              <button
                type="button"
                class="path-copy-btn"
                (click)="copyPath('file')"
                [disabled]="!logData()?.path"
                title="Copy đường dẫn file ai_io.log"
              >
                <span class="material-symbols-outlined">{{ copiedPathKind() === 'file' ? 'check' : 'content_copy' }}</span>
                <span>{{ copiedPathKind() === 'file' ? 'Đã copy file' : 'Copy file' }}</span>
              </button>
              <button
                type="button"
                class="path-copy-btn"
                (click)="copyPath('dir')"
                [disabled]="!logData()?.session_dir"
                title="Copy đường dẫn thư mục session"
              >
                <span class="material-symbols-outlined">{{ copiedPathKind() === 'dir' ? 'check' : 'folder_copy' }}</span>
                <span>{{ copiedPathKind() === 'dir' ? 'Đã copy thư mục' : 'Copy thư mục' }}</span>
              </button>
            </div>
          </div>

          <!-- Filter & Line Limit Bar -->
          <div class="ai-log-toolbar">
            <div class="search-box">
              <span class="material-symbols-outlined search-icon">search</span>
              <input
                type="text"
                class="search-input"
                placeholder="Lọc dòng log (vd: Turn 3, OUTPUT AI, GUARD)..."
                [ngModel]="searchQuery()"
                (ngModelChange)="searchQuery.set($event)"
              />
              @if (searchQuery()) {
                <button type="button" class="clear-search-btn" (click)="searchQuery.set('')" title="Xoá bộ lọc">
                  <span class="material-symbols-outlined">close</span>
                </button>
              }
            </div>

            <div class="toolbar-right">
              <label class="lines-select-wrap">
                <span>Hiển thị:</span>
                <select
                  class="lines-select"
                  [ngModel]="lineLimit()"
                  (ngModelChange)="onLineLimitChange($event)"
                >
                  <option [ngValue]="300">300 dòng cuối</option>
                  <option [ngValue]="800">800 dòng cuối</option>
                  <option [ngValue]="2000">2000 dòng cuối</option>
                  <option [ngValue]="0">Toàn bộ file</option>
                </select>
              </label>

              <button
                type="button"
                class="log-btn subtle"
                (click)="scrollToBottom()"
                [disabled]="!logData()?.exists"
                title="Cuộn xuống cuối log"
              >
                <span class="material-symbols-outlined">vertical_align_bottom</span>
                <span>Cuối</span>
              </button>
            </div>
          </div>

          <!-- Log Content Body -->
          <div class="ai-log-body" #logContainer>
            @if (errorMessage()) {
              <div class="ai-log-state error">
                <span class="material-symbols-outlined">error</span>
                <span>{{ errorMessage() }}</span>
              </div>
            } @else if (!logData() && isLoading()) {
              <div class="ai-log-state">
                <span class="material-symbols-outlined spinning">sync</span>
                <span>Đang tải ai_io.log...</span>
              </div>
            } @else if (logData() && !logData()!.exists) {
              <div class="ai-log-state empty">
                <span class="material-symbols-outlined">description</span>
                <div class="empty-title">Session này chưa có file <code>ai_io.log</code></div>
                <div class="empty-hint">
                  File sẽ được ghi riêng vào thư mục session khi <b>Debug AI I/O</b> đang BẬT.
                </div>
                @if (!systemService.isDebugAiIo()) {
                  <button
                    type="button"
                    class="enable-debug-btn"
                    [disabled]="systemService.isTogglingDebugAiIo()"
                    (click)="enableDebugAiIo()"
                  >
                    <span class="material-symbols-outlined">bug_report</span>
                    <span>Bật Debug AI I/O ngay</span>
                  </button>
                }
              </div>
            } @else {
              <pre class="ai-log-pre">{{ filteredContent() }}</pre>
            }
          </div>

          <!-- Footer -->
          <div class="ai-log-footer">
            @if (logData(); as data) {
              <div class="footer-meta">
                @if (data.exists) {
                  <span>{{ formatBytes(data.size_bytes) }}</span>
                  <span class="dot">·</span>
                  <span>
                    {{ data.returned_lines.toLocaleString() }} / {{ data.total_lines.toLocaleString() }} dòng
                    @if (data.truncated) {
                      (cắt cuối)
                    }
                  </span>
                  @if (searchQuery().trim()) {
                    <span class="dot">·</span>
                    <span class="match-count">Khớp {{ matchedLineCount().toLocaleString() }} dòng</span>
                  }
                } @else {
                  <span>Chưa có file log</span>
                }
              </div>
            }
            @if (lastUpdated()) {
              <div class="footer-updated">Cập nhật: {{ lastUpdated() }}</div>
            }
          </div>
        </div>
      </div>
    }
  `,
  styles: [`
    .ai-log-backdrop {
      position: fixed;
      inset: 0;
      z-index: 1200;
      background: rgba(10, 12, 18, 0.62);
      backdrop-filter: blur(4px);
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 20px;
    }

    .ai-log-dialog {
      width: min(1120px, 94vw);
      height: min(84vh, 860px);
      background: #13161d;
      color: #e2e8f0;
      border: 1px solid rgba(255, 255, 255, 0.12);
      border-radius: 14px;
      box-shadow: 0 24px 64px rgba(0, 0, 0, 0.55);
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }

    .ai-log-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 12px 16px;
      background: #191d27;
      border-bottom: 1px solid rgba(255, 255, 255, 0.08);
      flex-shrink: 0;
    }

    .ai-log-title-group {
      display: flex;
      align-items: center;
      gap: 8px;
      min-width: 0;
    }

    .title-icon {
      font-size: 20px;
      color: #60a5fa;
    }

    .ai-log-title {
      font-size: 14px;
      font-weight: 600;
      color: #f8fafc;
    }

    .ai-log-sid-pill {
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 11px;
      padding: 2px 8px;
      border-radius: 999px;
      background: rgba(96, 165, 250, 0.15);
      color: #93c5fd;
      border: 1px solid rgba(96, 165, 250, 0.25);
    }

    .ai-log-header-actions {
      display: flex;
      align-items: center;
      gap: 6px;
      flex-shrink: 0;
    }

    .log-btn {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 5px 10px;
      border-radius: 7px;
      border: 1px solid rgba(255, 255, 255, 0.12);
      background: rgba(255, 255, 255, 0.05);
      color: #cbd5e1;
      font-size: 12px;
      cursor: pointer;
      transition: background 0.15s, border-color 0.15s, color 0.15s;

      .material-symbols-outlined {
        font-size: 16px;
      }

      &:hover:not(:disabled) {
        background: rgba(255, 255, 255, 0.11);
        color: #fff;
      }

      &:disabled {
        opacity: 0.45;
        cursor: not-allowed;
      }

      &.active {
        background: rgba(34, 197, 94, 0.18);
        border-color: rgba(34, 197, 94, 0.45);
        color: #86efac;
      }

      &.btn-close {
        padding: 5px 7px;
      }
    }

    .ai-log-path-bar {
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 8px 16px;
      background: #0f1218;
      border-bottom: 1px solid rgba(255, 255, 255, 0.07);
      flex-shrink: 0;
      flex-wrap: wrap;
    }

    .path-label {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      font-size: 11px;
      font-weight: 600;
      color: #94a3b8;
      flex-shrink: 0;

      .material-symbols-outlined {
        font-size: 15px;
        color: #f59e0b;
      }
    }

    .path-value {
      flex: 1;
      min-width: 180px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 11.5px;
      color: #e2e8f0;
      background: rgba(255, 255, 255, 0.04);
      padding: 4px 8px;
      border-radius: 6px;
      border: 1px solid rgba(255, 255, 255, 0.07);
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      user-select: all;
    }

    .path-actions {
      display: flex;
      align-items: center;
      gap: 6px;
      flex-shrink: 0;
    }

    .path-copy-btn {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 4px 8px;
      border-radius: 6px;
      border: 1px solid rgba(255, 255, 255, 0.12);
      background: rgba(255, 255, 255, 0.05);
      color: #cbd5e1;
      font-size: 11px;
      cursor: pointer;

      .material-symbols-outlined {
        font-size: 14px;
      }

      &:hover:not(:disabled) {
        background: rgba(96, 165, 250, 0.18);
        border-color: rgba(96, 165, 250, 0.4);
        color: #fff;
      }

      &:disabled {
        opacity: 0.4;
        cursor: not-allowed;
      }
    }

    .ai-log-toolbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      padding: 8px 16px;
      background: #161a23;
      border-bottom: 1px solid rgba(255, 255, 255, 0.07);
      flex-shrink: 0;
      flex-wrap: wrap;
    }

    .search-box {
      position: relative;
      display: flex;
      align-items: center;
      flex: 1;
      min-width: 220px;
      max-width: 460px;
    }

    .search-icon {
      position: absolute;
      left: 8px;
      font-size: 16px;
      color: #64748b;
      pointer-events: none;
    }

    .search-input {
      width: 100%;
      padding: 5px 28px 5px 30px;
      border-radius: 7px;
      border: 1px solid rgba(255, 255, 255, 0.12);
      background: #0f1218;
      color: #f1f5f9;
      font-size: 12px;
      outline: none;

      &:focus {
        border-color: #60a5fa;
      }

      &::placeholder {
        color: #64748b;
      }
    }

    .clear-search-btn {
      position: absolute;
      right: 4px;
      background: transparent;
      border: none;
      color: #94a3b8;
      cursor: pointer;
      display: flex;
      align-items: center;
      padding: 2px;

      .material-symbols-outlined {
        font-size: 15px;
      }

      &:hover {
        color: #fff;
      }
    }

    .toolbar-right {
      display: flex;
      align-items: center;
      gap: 8px;
    }

    .lines-select-wrap {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 12px;
      color: #94a3b8;
    }

    .lines-select {
      background: #0f1218;
      color: #e2e8f0;
      border: 1px solid rgba(255, 255, 255, 0.14);
      border-radius: 6px;
      padding: 4px 8px;
      font-size: 12px;
      outline: none;
      cursor: pointer;
    }

    .ai-log-body {
      flex: 1;
      overflow: auto;
      padding: 12px 16px;
      background: #0c0e14;
    }

    .ai-log-pre {
      margin: 0;
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 12px;
      line-height: 1.5;
      color: #dbe4f0;
      white-space: pre-wrap;
      word-break: break-word;
    }

    .ai-log-state {
      height: 100%;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 10px;
      color: #94a3b8;
      text-align: center;
      padding: 24px;

      .material-symbols-outlined {
        font-size: 32px;
        opacity: 0.75;
      }

      &.error {
        color: #fca5a5;
      }
    }

    .empty-title {
      font-size: 14px;
      font-weight: 600;
      color: #e2e8f0;

      code {
        font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
        color: #93c5fd;
      }
    }

    .empty-hint {
      font-size: 12.5px;
      max-width: 460px;
      line-height: 1.5;
    }

    .enable-debug-btn {
      margin-top: 6px;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 7px 14px;
      border-radius: 8px;
      border: 1px solid rgba(96, 165, 250, 0.45);
      background: rgba(59, 130, 246, 0.2);
      color: #bfdbfe;
      font-size: 12.5px;
      font-weight: 500;
      cursor: pointer;

      .material-symbols-outlined {
        font-size: 17px;
      }

      &:hover:not(:disabled) {
        background: rgba(59, 130, 246, 0.35);
        color: #fff;
      }
    }

    .ai-log-footer {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 7px 16px;
      background: #161a23;
      border-top: 1px solid rgba(255, 255, 255, 0.07);
      font-size: 11.5px;
      color: #94a3b8;
      flex-shrink: 0;
    }

    .footer-meta {
      display: flex;
      align-items: center;
      gap: 6px;
    }

    .dot {
      opacity: 0.5;
    }

    .match-count {
      color: #93c5fd;
      font-weight: 500;
    }

    @keyframes ai-log-spin {
      from { transform: rotate(0deg); }
      to { transform: rotate(360deg); }
    }

    .spinning {
      animation: ai-log-spin 0.9s linear infinite;
    }
  `],
})
export class AiLogModalComponent {
  public readonly systemService = inject(SystemService);
  private readonly destroyRef = inject(DestroyRef);

  public sessionId = input<string | null>(null);
  public isOpen = input<boolean>(false);
  public isRunning = input<boolean>(false);
  public closed = output<void>();

  private logContainer = viewChild<ElementRef<HTMLElement>>('logContainer');

  public logData = signal<AiIoLogResponse | null>(null);
  public isLoading = signal<boolean>(false);
  public errorMessage = signal<string | null>(null);
  public searchQuery = signal<string>('');
  public lineLimit = signal<number>(800);
  public autoRefresh = signal<boolean>(false);
  public lastUpdated = signal<string>('');
  public copiedPathKind = signal<'file' | 'dir' | null>(null);
  public copiedContent = signal<boolean>(false);

  private pollTimer: ReturnType<typeof setInterval> | null = null;
  private copyResetTimer: ReturnType<typeof setTimeout> | null = null;

  public shortSessionId = computed(() => {
    const sid = this.sessionId();
    if (!sid) return '';
    return sid.length > 8 ? sid.slice(0, 8) : sid;
  });

  public filteredLines = computed(() => {
    const content = this.logData()?.content || '';
    if (!content) return [];
    const q = this.searchQuery().trim().toLowerCase();
    const lines = content.split('\n');
    if (!q) return lines;
    return lines.filter((line) => line.toLowerCase().includes(q));
  });

  public matchedLineCount = computed(() => this.filteredLines().length);

  public filteredContent = computed(() => {
    const lines = this.filteredLines();
    if (this.searchQuery().trim() && lines.length === 0) {
      return '(Không có dòng nào khớp với từ khóa tìm kiếm)';
    }
    return lines.join('\n');
  });

  constructor() {
    effect(() => {
      const open = this.isOpen();
      const sid = this.sessionId();
      if (open && sid) {
        this.autoRefresh.set(this.isRunning());
        this.loadLog(true);
      } else {
        this.stopPolling();
      }
    });

    effect(() => {
      const open = this.isOpen();
      const auto = this.autoRefresh();
      this.stopPolling();
      if (open && auto) {
        this.pollTimer = setInterval(() => this.loadLog(false), 2500);
      }
    });

    this.destroyRef.onDestroy(() => {
      this.stopPolling();
      if (this.copyResetTimer) clearTimeout(this.copyResetTimer);
    });
  }

  @HostListener('document:keydown.escape')
  public onEscape(): void {
    if (this.isOpen()) {
      this.close();
    }
  }

  public close(): void {
    this.stopPolling();
    this.closed.emit();
  }

  public toggleAutoRefresh(): void {
    this.autoRefresh.update((v) => !v);
  }

  public onLineLimitChange(limit: number): void {
    this.lineLimit.set(Number(limit));
    this.loadLog(true);
  }

  public loadLog(scrollAfter = false): void {
    const sid = this.sessionId();
    if (!sid) return;
    this.isLoading.set(true);
    this.errorMessage.set(null);
    this.systemService.fetchAiIoLog(sid, this.lineLimit()).subscribe({
      next: (res) => {
        this.logData.set(res);
        this.isLoading.set(false);
        this.lastUpdated.set(new Date().toLocaleTimeString());
        if (scrollAfter && res.exists) {
          setTimeout(() => this.scrollToBottom(), 0);
        }
      },
      error: (err) => {
        this.errorMessage.set(err?.error?.detail || 'Không tải được file ai_io.log.');
        this.isLoading.set(false);
      },
    });
  }

  public scrollToBottom(): void {
    const el = this.logContainer()?.nativeElement;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }

  public copyPath(kind: 'file' | 'dir'): void {
    const data = this.logData();
    const target = kind === 'file' ? data?.path : data?.session_dir;
    if (!target || typeof navigator === 'undefined' || !navigator.clipboard) return;
    navigator.clipboard.writeText(target).then(() => {
      this.copiedPathKind.set(kind);
      if (this.copyResetTimer) clearTimeout(this.copyResetTimer);
      this.copyResetTimer = setTimeout(() => this.copiedPathKind.set(null), 1600);
    }).catch(() => {});
  }

  public copyLogContent(): void {
    const text = this.filteredContent();
    if (!text || typeof navigator === 'undefined' || !navigator.clipboard) return;
    navigator.clipboard.writeText(text).then(() => {
      this.copiedContent.set(true);
      if (this.copyResetTimer) clearTimeout(this.copyResetTimer);
      this.copyResetTimer = setTimeout(() => this.copiedContent.set(false), 1600);
    }).catch(() => {});
  }

  public enableDebugAiIo(): void {
    this.systemService.toggleDebugAiIo(true).subscribe({
      next: () => this.loadLog(false),
    });
  }

  public formatBytes(bytes: number): string {
    if (!bytes) return '0 B';
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  private stopPolling(): void {
    if (this.pollTimer) {
      clearInterval(this.pollTimer);
      this.pollTimer = null;
    }
  }
}

