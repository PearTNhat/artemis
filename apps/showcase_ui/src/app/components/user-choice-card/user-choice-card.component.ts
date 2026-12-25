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
  Input,
  computed,
  inject,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ChoiceField } from '../../core/models/session.model';
import { AgentService, PendingChoice } from '../../services/agent.service';
import { OptionDetailComponent } from '../option-detail/option-detail.component';

@Component({
  selector: 'app-user-choice-card',
  standalone: true,
  imports: [CommonModule, FormsModule, OptionDetailComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (choice) {
      <div class="user-choice-card" [class.is-stuck]="choice.kind === 'stuck'">
        <div class="uc-header">
          <div class="uc-title-group">
            <span class="material-symbols-outlined uc-icon">
              {{ choice.kind === 'stuck' ? 'help_center' : choice.kind === 'form_options' ? 'check_box' : choice.kind === 'confirm_rules' ? 'rule' : choice.kind === 'confirm_tap' ? 'gpp_maybe' : 'checklist' }}
            </span>
            <div>
              <div class="uc-kicker">
                {{ choice.kind === 'stuck' ? 'AI cần bạn chỉ hướng' : choice.kind === 'confirm_rules' ? 'Xác nhận yêu cầu trước khi chạy' : choice.kind === 'confirm_tap' ? 'AI không chắc nút này có bị cấm không' : 'AI cần bạn chọn' }}
              </div>
              <div class="uc-question">{{ choice.question }}</div>
            </div>
          </div>
          <span class="uc-timer" title="Thời gian đang chờ bạn trả lời">
            ⏳ đang chờ bạn {{ formattedWait() }}
          </span>
        </div>

        @if (choice.reason) {
          <div class="uc-reason">{{ choice.reason }}</div>
        }

        <div class="uc-body">
          @if (screenshotUrl() && !screenshotBroken()) {
            <div class="uc-thumb-wrap">
              <img
                class="uc-thumb"
                [src]="screenshotUrl()!"
                alt="Màn hình hiện tại"
                (error)="screenshotBroken.set(true)"
              />
            </div>
          }

          <div class="uc-options-col">
            @if (manualWaitingMode()) {
              <div class="uc-manual-box">
                <div class="uc-manual-title">✋ Bạn tự thao tác trên điện thoại</div>
                <p class="uc-manual-hint">
                  Hãy bấm trực tiếp trên điện thoại cho tới màn hình bạn muốn, rồi bấm
                  <strong>Tiếp tục</strong> để AI quan sát lại và làm tiếp.
                </p>
                <div class="uc-actions">
                  <button
                    type="button"
                    class="uc-btn-secondary"
                    [disabled]="isSending()"
                    (click)="manualWaitingMode.set(false)"
                  >
                    Quay lại
                  </button>
                  <button
                    type="button"
                    class="uc-btn-primary"
                    [disabled]="isSending()"
                    (click)="submitManual()"
                  >
                    {{ isSending() ? 'Đang gửi...' : 'Tiếp tục' }}
                  </button>
                </div>
              </div>
            } @else {
              <div class="uc-options-list">
                @if (choiceGroups().length) {
                  @for (grp of choiceGroups(); track grp.id) {
                    <div class="uc-group-box">
                      <div class="uc-group-header">
                        <span class="uc-group-title">{{ grp.title || 'Tùy chọn khác' }}{{ grp.required ? ' *' : '' }}</span>
                        <div class="uc-group-meta">
                          @if (grp.rule && grp.rule !== 'required') {
                            <span class="uc-group-rule">{{ grp.rule }}</span>
                          }
                          @if (pickedCount(grp); as count) {
                            <span class="uc-group-count">{{ count }}</span>
                          }
                          @if (!grp.multi_select && isGroupActive(grp.id) && !hasPreselected(grp.options)) {
                            <button
                              type="button"
                              class="uc-group-clear"
                              (click)="clearGroup(grp.id)"
                            >
                              Bỏ chọn
                            </button>
                          }
                        </div>
                      </div>
                      @if (replacedIn() === grp.id) {
                        <div class="uc-group-replaced" role="status">Nhóm này chỉ chọn được 1, lựa chọn trước đã được thay.</div>
                      }
                      <div class="uc-group-options">
                        @for (f of fieldsOf(grp); track f.id) {
                          <div class="uc-extra-note">
                            @if (f.label !== grp.title) {
                              <span class="uc-group-title">{{ f.label }}{{ f.required ? ' *' : '' }}</span>
                            }
                            <textarea
                              class="uc-custom-input"
                              rows="1"
                              maxlength="200"
                              [attr.aria-label]="f.label"
                              [placeholder]="isReplaced(f) ? 'Không cần nhập vì bạn đã chọn mục bên dưới' : 'Nhập chữ, hoặc chọn mục bên dưới'"
                              [disabled]="isReplaced(f)"
                              [ngModel]="fieldText()[f.id] || ''"
                              (ngModelChange)="setFieldText(f.id, $event)"
                            ></textarea>
                          </div>
                        }
                        @for (opt of grp.options; track opt.id) {
                          <label
                            class="uc-option-row"
                            [class.is-selected]="isGroupItemSelected(grp.id, opt.id)"
                            [class.is-unavailable]="opt.unavailable"
                          >
                            @if (grp.multi_select) {
                              <input
                                type="checkbox"
                                [value]="opt.id"
                                [checked]="isGroupItemSelected(grp.id, opt.id)"
                                [disabled]="!!opt.unavailable"
                                (change)="toggleGroupItem(grp.id, opt.id, grp.max_select)"
                              />
                            } @else {
                              <input
                                type="radio"
                                [name]="'uc-opt-' + choice.choice_id + '-' + grp.id"
                                [value]="opt.id"
                                [checked]="isGroupItemSelected(grp.id, opt.id)"
                                [disabled]="!!opt.unavailable"
                                (change)="selectGroupRadio(grp.id, opt.id)"
                              />
                            }
                            <div class="uc-opt-text">
                              <span class="uc-opt-label">{{ opt.id }}. {{ opt.label }}</span>
                              @if (opt.detail) {
                                <span class="uc-opt-detail"><app-option-detail [detail]="opt.detail" /></span>
                              }
                            </div>
                          </label>
                        }
                      </div>
                    </div>
                  }
                } @else {
                  @if (isMulti()) {
                    <div class="uc-multi-hint">
                      Chọn một hoặc nhiều lựa chọn{{ choice.max_select ? ' (tối đa ' + choice.max_select + ')' : '' }}
                    </div>
                  }
                  @for (opt of itemOptions(); track opt.id) {
                    <label
                      class="uc-option-row"
                      [class.is-selected]="isMulti() ? selectedItems().includes(opt.id) : selectedOption() === opt.id"
                      [class.is-unavailable]="opt.unavailable"
                    >
                      @if (isMulti()) {
                        <input
                          type="checkbox"
                          [value]="opt.id"
                          [checked]="selectedItems().includes(opt.id)"
                          [disabled]="!!opt.unavailable"
                          (change)="toggleItem(opt.id)"
                        />
                      } @else {
                        <input
                          type="radio"
                          [name]="'uc-opt-' + choice.choice_id"
                          [value]="opt.id"
                          [checked]="selectedOption() === opt.id"
                          [disabled]="!!opt.unavailable"
                          (change)="selectOption(opt.id)"
                        />
                      }
                      <div class="uc-opt-text">
                        <span class="uc-opt-label">{{ opt.id }}. {{ opt.label }}</span>
                        @if (opt.detail) {
                          <span class="uc-opt-detail"><app-option-detail [detail]="opt.detail" /></span>
                        }
                      </div>
                    </label>
                  }
                }

                @if (freeFields().length) {
                  <div class="uc-group-box uc-extras">
                    @for (f of freeFields(); track f.id) {
                      <div class="uc-extra-note">
                        <span class="uc-group-title">{{ f.label }}{{ f.required ? ' *' : '' }}</span>
                        <textarea
                          class="uc-custom-input"
                          rows="1"
                          maxlength="200"
                          [placeholder]="f.required ? 'Trang ghi bắt buộc' : 'Không bắt buộc, để trống nếu không cần'"
                          [ngModel]="fieldText()[f.id] || ''"
                          (ngModelChange)="setFieldText(f.id, $event)"
                        ></textarea>
                      </div>
                    }
                  </div>
                }

                @if (choice.extras?.note || choice.extras?.quantity) {
                  <div class="uc-group-box uc-extras">
                    @if (choice.extras?.quantity) {
                      <div class="uc-extra-row">
                        <span class="uc-group-title">Số lượng</span>
                        <div class="uc-stepper">
                          <button type="button" aria-label="Giảm số lượng" [disabled]="quantity() <= 1" (click)="changeQuantity(-1)">−</button>
                          <input
                            class="uc-qty"
                            type="number"
                            inputmode="numeric"
                            min="1"
                            max="99"
                            aria-label="Số lượng"
                            [value]="quantity()"
                            (input)="setQuantity($any($event.target).value)"
                            (blur)="$any($event.target).value = quantity()"
                          />
                          <button type="button" aria-label="Tăng số lượng" [disabled]="quantity() >= 99" (click)="changeQuantity(1)">+</button>
                        </div>
                      </div>
                    }
                    @if (choice.extras?.note; as note) {
                      <label class="uc-extra-note">
                        <span class="uc-group-title">{{ note.title || 'Ghi chú' }}</span>
                        @if (note.value) {
                          <span class="uc-note-now">Đang có sẵn: “{{ note.value }}”. Để trống thì giữ nguyên, gõ mới thì thay.</span>
                        }
                        <textarea
                          class="uc-custom-input"
                          rows="2"
                          maxlength="200"
                          [placeholder]="note.hint || ''"
                          [(ngModel)]="noteText"
                        ></textarea>
                      </label>
                    }
                  </div>
                }

                @if (hasSysOption('auto')) {
                <label class="uc-option-row uc-sys" [class.is-selected]="selectedOption() === 'auto'">
                  <input
                    type="radio"
                    [name]="'uc-opt-' + choice.choice_id"
                    value="auto"
                    [checked]="selectedOption() === 'auto'"
                    (change)="selectOption('auto')"
                  />
                  <div class="uc-opt-text">
                    <span class="uc-opt-label">🤖 {{ autoOptionLabel() }}</span>
                  </div>
                </label>
                }

                <label class="uc-option-row uc-sys" [class.is-selected]="selectedOption() === 'custom'">
                  <input
                    type="radio"
                    [name]="'uc-opt-' + choice.choice_id"
                    value="custom"
                    [checked]="selectedOption() === 'custom'"
                    (change)="selectOption('custom')"
                  />
                  <div class="uc-opt-text uc-custom-wrap">
                    <span class="uc-opt-label">✏️ {{ customOptionLabel() }}</span>
                    <textarea
                      class="uc-custom-input"
                      rows="2"
                      placeholder="Nhập yêu cầu cụ thể cho AI..."
                      [(ngModel)]="customText"
                      (focus)="selectOption('custom')"
                    ></textarea>
                  </div>
                </label>

                @if (hasSysOption('manual')) {
                <label class="uc-option-row uc-sys" [class.is-selected]="selectedOption() === 'manual'">
                  <input
                    type="radio"
                    [name]="'uc-opt-' + choice.choice_id"
                    value="manual"
                    [checked]="selectedOption() === 'manual'"
                    (change)="enterManualMode()"
                  />
                  <div class="uc-opt-text">
                    <span class="uc-opt-label">✋ Tôi tự thao tác trên điện thoại</span>
                  </div>
                </label>
                }
              </div>

              @if (errorMsg()) {
                <div class="uc-error">{{ errorMsg() }}</div>
              }

              <div class="uc-actions">
                <button
                  type="button"
                  class="uc-btn-primary"
                  [disabled]="!canSubmit() || isSending()"
                  (click)="submit()"
                >
                  {{ isSending() ? 'Đang gửi...' : nothingChosen() && canSendNothing() ? 'Gửi, không chọn mục nào' : 'Gửi lựa chọn' }}
                </button>
              </div>
            }
          </div>
        </div>
      </div>
    } @else if (resolvedSummary) {
      <div class="user-choice-resolved">
        <span class="material-symbols-outlined uc-done-icon">check_circle</span>
        <span>Bạn đã chọn: <strong>{{ resolvedSummary.summary }}</strong></span>
      </div>
    }
  `,
  styles: [
    `
      .uc-extras {
        display: flex;
        flex-direction: column;
        gap: 12px;
        padding: 12px;
      }
      .uc-extra-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
      }
      .uc-note-now {
        font-size: 12px;
        opacity: 0.8;
      }
      .uc-extra-note {
        display: flex;
        flex-direction: column;
        gap: 6px;
      }
      .uc-stepper {
        display: flex;
        align-items: center;
        gap: 10px;
      }
      .uc-stepper button {
        width: 30px;
        height: 30px;
        border-radius: 50%;
        border: 1px solid #4f7cff;
        background: #fff;
        color: #3b66f5;
        font-size: 18px;
        line-height: 1;
        cursor: pointer;
      }
      .uc-stepper button:disabled {
        opacity: 0.4;
        cursor: default;
      }
      .uc-qty {
        width: 56px;
        padding: 4px 6px;
        text-align: center;
        font-weight: 600;
        font-size: 15px;
        color: #0f172a;
        border: 1px solid #cbd5e1;
        border-radius: 8px;
        background: #fff;
      }
      .user-choice-card {
        margin: 14px 0;
        padding: 16px;
        border-radius: 14px;
        background: linear-gradient(180deg, #ffffff 0%, #f8faff 100%);
        border: 1.5px solid #4f7cff;
        box-shadow: 0 6px 20px rgba(79, 124, 255, 0.12);
        display: flex;
        flex-direction: column;
        gap: 12px;
      }
      .user-choice-card.is-stuck {
        border-color: #f59e0b;
        background: linear-gradient(180deg, #ffffff 0%, #fffbeb 100%);
        box-shadow: 0 6px 20px rgba(245, 158, 11, 0.12);
      }
      .uc-header {
        display: flex;
        align-items: flex-start;
        justify-content: space-between;
        gap: 12px;
        flex-wrap: wrap;
      }
      .uc-title-group {
        display: flex;
        align-items: flex-start;
        gap: 10px;
      }
      .uc-icon {
        color: #3b66f5;
        font-size: 22px;
        margin-top: 2px;
      }
      .user-choice-card.is-stuck .uc-icon {
        color: #d97706;
      }
      .uc-kicker {
        font-size: 11px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        color: #4f7cff;
      }
      .user-choice-card.is-stuck .uc-kicker {
        color: #b45309;
      }
      .uc-question {
        font-size: 15px;
        font-weight: 600;
        color: #0f172a;
        margin-top: 2px;
      }
      .uc-timer {
        font-size: 12px;
        font-weight: 600;
        color: #475569;
        background: #eef2ff;
        padding: 4px 10px;
        border-radius: 999px;
        white-space: nowrap;
      }
      .uc-reason {
        white-space: pre-line;
        font-size: 12.5px;
        color: #475569;
        background: rgba(15, 23, 42, 0.04);
        padding: 8px 10px;
        border-radius: 8px;
      }
      .uc-body {
        display: flex;
        gap: 14px;
        align-items: flex-start;
      }
      .uc-thumb-wrap {
        flex: 0 0 110px;
        border-radius: 10px;
        overflow: hidden;
        border: 1px solid #e2e8f0;
        background: #0f172a;
      }
      .uc-thumb {
        width: 110px;
        height: auto;
        display: block;
      }
      .uc-options-col {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
        gap: 10px;
      }
      .uc-options-list {
        display: flex;
        flex-direction: column;
        gap: 6px;
      }
      .uc-option-row {
        display: flex;
        align-items: flex-start;
        gap: 10px;
        padding: 9px 12px;
        border-radius: 10px;
        border: 1px solid #e2e8f0;
        background: #ffffff;
        cursor: pointer;
        transition: border-color 0.15s, background-color 0.15s;
      }
      .uc-option-row:hover {
        border-color: #93c5fd;
        background: #f8fbff;
      }
      .uc-option-row.is-unavailable {
        opacity: 0.5;
        cursor: not-allowed;
      }
      .uc-option-row.is-selected {
        border-color: #3b66f5;
        background: #eff6ff;
      }
      .uc-multi-hint {
        font-size: 12px;
        color: #475569;
        margin-bottom: 2px;
      }
      .uc-group-box {
        border: 1px solid #e2e8f0;
        border-radius: 10px;
        padding: 10px;
        background: #f8fafc;
        display: flex;
        flex-direction: column;
        gap: 8px;
      }
      .uc-group-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        flex-wrap: wrap;
      }
      .uc-group-title {
        font-size: 13px;
        font-weight: 700;
        color: #0f172a;
      }
      .uc-group-meta {
        display: flex;
        align-items: center;
        gap: 8px;
      }
      .uc-group-rule, .uc-group-count {
        font-size: 11.5px;
        font-weight: 600;
        color: #475569;
        background: #e2e8f0;
        padding: 2px 8px;
        border-radius: 999px;
      }
      .uc-group-replaced {
        font-size: 12px;
        color: #92400e;
        padding: 4px 0;
      }
      .uc-group-clear {
        border: none;
        background: transparent;
        color: #3b66f5;
        font-size: 11.5px;
        font-weight: 600;
        cursor: pointer;
        padding: 0 2px;
      }
      .uc-group-options {
        display: flex;
        flex-direction: column;
        gap: 6px;
      }
      .uc-option-row input[type='checkbox'],
      .uc-option-row input[type='radio'] {
        margin-top: 3px;
      }
      .uc-opt-text {
        display: flex;
        flex-direction: column;
        gap: 2px;
        flex: 1;
        min-width: 0;
      }
      .uc-opt-label {
        font-size: 13.5px;
        font-weight: 600;
        color: #1e293b;
        word-break: break-word;
      }
      .uc-opt-detail {
        font-size: 12px;
        color: #64748b;
      }
      .uc-custom-wrap {
        gap: 6px;
      }
      .uc-custom-input {
        width: 100%;
        box-sizing: border-box;
        padding: 7px 10px;
        border-radius: 8px;
        border: 1px solid #cbd5e1;
        font-family: inherit;
        font-size: 13px;
        resize: vertical;
      }
      .uc-manual-box {
        padding: 12px;
        border-radius: 10px;
        background: #f8fafc;
        border: 1px dashed #64748b;
      }
      .uc-manual-title {
        font-weight: 600;
        font-size: 14px;
        color: #0f172a;
      }
      .uc-manual-hint {
        font-size: 13px;
        color: #475569;
        margin: 6px 0 12px;
      }
      .uc-actions {
        display: flex;
        justify-content: flex-end;
        gap: 8px;
      }
      .uc-btn-primary {
        padding: 8px 16px;
        border-radius: 8px;
        border: none;
        background: #3b66f5;
        color: #ffffff;
        font-weight: 600;
        font-size: 13px;
        cursor: pointer;
      }
      .uc-btn-primary:disabled {
        opacity: 0.5;
        cursor: not-allowed;
      }
      .uc-btn-secondary {
        padding: 8px 14px;
        border-radius: 8px;
        border: 1px solid #cbd5e1;
        background: #ffffff;
        color: #334155;
        font-weight: 500;
        font-size: 13px;
        cursor: pointer;
      }
      .uc-error {
        font-size: 12px;
        color: #dc2626;
      }
      .user-choice-resolved {
        margin: 10px 0;
        padding: 10px 14px;
        border-radius: 10px;
        background: #ecfdf5;
        border: 1px solid #a7f3d0;
        color: #065f46;
        font-size: 13px;
        display: flex;
        align-items: center;
        gap: 8px;
      }
      .user-choice-resolved strong {
        color: #047857;
        font-weight: 700;
      }
      .uc-done-icon {
        font-size: 18px;
      }
    `,
  ],
})
export class UserChoiceCardComponent {
  private agentService = inject(AgentService);
  private destroyRef = inject(DestroyRef);

  private choiceSignal = signal<PendingChoice | null>(null);

  @Input()
  public set choice(value: PendingChoice | null) {
    const prevId = this.choiceSignal()?.choice_id;
    const nextId = value?.choice_id;
    this.choiceSignal.set(value);
    if (prevId !== nextId) {
      this.selectedOption.set('');
      this.selectedItems.set([]);
      this.selectedByGroup.set({});
      this.customText = '';
      this.noteText = '';
      this.fieldText.set({});
      this.quantity.set(value?.extras?.quantity?.value ?? 1);
      this.manualWaitingMode.set(false);
      this.isSending.set(false);
      this.errorMsg.set(null);
      this.screenshotBroken.set(false);
      this.emptyBoxesTold = false;
      this.showPreselected();
    }
  }
  public get choice(): PendingChoice | null {
    return this.choiceSignal();
  }

  @Input() public resolvedSummary: { choice_id: string; summary: string } | null = null;

  public selectedOption = signal<string>('');
  /** Ticked options of a checkbox group (form_options with multi_select). */
  public selectedItems = signal<string[]>([]);
  /** Per-group selected option ids (keyed by group id). */
  public selectedByGroup = signal<Record<string, string[]>>({});
  /** The choose-one group whose earlier pick was just replaced. */
  public readonly replacedIn = signal('');
  public customText: string = '';
  public noteText: string = '';
  public fieldText = signal<Record<string, string>>({});
  public quantity = signal<number>(1);
  public manualWaitingMode = signal<boolean>(false);
  public isSending = signal<boolean>(false);
  public errorMsg = signal<string | null>(null);
  public screenshotBroken = signal<boolean>(false);
  private emptyBoxesTold = false;
  private nowSec = signal<number>(Date.now() / 1000);
  private timerId: any = null;

  public setFieldText(id: string, text: string): void {
    this.fieldText.set({ ...this.fieldText(), [id]: text });
    this.errorMsg.set(null);
  }

  /** Boxes that an option of this group replaces: shown with it, as on the phone. */
  public fieldsOf(group: { options: PendingChoice['options'] }): ChoiceField[] {
    return this.fields().filter((f) => !!f.or_option && group.options.some((o) => o.id === f.or_option));
  }

  public freeFields = computed(() => {
    const inGroups = this.choiceGroups().flatMap((g) => this.fieldsOf(g));
    return this.fields().filter((f) => !inGroups.includes(f));
  });

  /** The option that leaves this box out is chosen. */
  public isReplaced(f: ChoiceField): boolean {
    return !!f.or_option && (this.selectedItems().includes(f.or_option) || this.selectedOption() === f.or_option
      || Object.values(this.selectedByGroup()).some((ids) => ids.includes(f.or_option!)));
  }

  private fields(): ChoiceField[] {
    return this.choiceSignal()?.extras?.fields || [];
  }

  private typed(f: ChoiceField): string {
    return this.isReplaced(f) ? '' : (this.fieldText()[f.id] || '').trim();
  }

  /** What the form marks as required and this answer leaves open; said before anything is sent. */
  private missingAnswer(): string {
    const chosen = new Set([...this.selectedItems(), this.selectedOption(), ...Object.values(this.selectedByGroup()).flat()]);
    const typed = new Set(this.fields().filter((f) => this.typed(f)).map((f) => f.id));
    const empty: string[] = [];
    for (const item of this.choiceSignal()?.required_answers || []) {
      if (item.option_ids.some((i) => chosen.has(i)) || item.field_ids.some((i) => typed.has(i))) continue;
      if (item.may_stay_empty) {
        empty.push(`'${item.label}'`);
        continue;
      }
      const other = this.itemOptions().find((o) => o.id === item.option_ids[0])?.label;
      return item.field_ids.length ? `'${item.label}': nhập chữ hoặc chọn '${other}'.` : `Vui lòng chọn mục '${item.label}'.`;
    }
    if (empty.length && !this.emptyBoxesTold) {
      this.emptyBoxesTold = true;
      return `Trang ghi ${empty.join(', ')} là bắt buộc. Bấm gửi lần nữa nếu bạn vẫn muốn để trống.`;
    }
    return '';
  }

  /** "2/6" for a group that takes several. */
  public pickedCount(group: { id: string; multi_select?: boolean; max_select?: number | null }): string {
    if (!group.multi_select || !group.max_select || group.max_select < 2) return '';
    return `Đã chọn ${(this.selectedByGroup()[group.id] || []).length}/${group.max_select}`;
  }

  public hasPreselected(options: PendingChoice['options']): boolean {
    return options.some((o) => o.selected);
  }

  /** Ticks what the app has already chosen on the phone. */
  private showPreselected(): void {
    const chosen = (o: { selected?: boolean; unavailable?: boolean }) => !!o.selected && !o.unavailable;
    const groups = this.choiceGroups();
    const ids = this.itemOptions().filter(chosen).map((o) => o.id);
    if (!ids.length || this.choiceSignal()?.kind !== 'form_options') return;
    if (groups.length) {
      const byGroup: Record<string, string[]> = {};
      for (const g of groups) {
        const on = g.options.filter(chosen).map((o) => o.id);
        if (on.length) byGroup[g.id] = g.multi_select ? on : on.slice(0, 1);
      }
      this.selectedByGroup.set(byGroup);
      this.selectedOption.set('groups');
    } else if (this.isMulti()) {
      this.selectedItems.set(ids);
      this.selectedOption.set('items');
    } else {
      this.selectedOption.set(ids[0]);
    }
  }

  /** Options the app had chosen that the user unticked; in a choose-one group another pick replaces them. */
  private unticked(keptIds: string[]): string[] {
    const groups = this.choiceGroups();
    const pool = groups.length
      ? groups.filter((g) => g.multi_select).flatMap((g) => g.options)
      : this.isMulti() ? this.itemOptions() : [];
    return pool.filter((o) => o.selected && !o.unavailable && !keptIds.includes(o.id)).map((o) => o.id);
  }

  private hasFields(): boolean {
    return this.fields().length > 0;
  }

  /** A number typed into the quantity box (1-99); anything else keeps the last valid value. */
  public setQuantity(raw: string): void {
    const n = Number.parseInt(String(raw ?? ''), 10);
    if (Number.isFinite(n) && n >= 1 && n <= 99) this.quantity.set(n);
  }

  public changeQuantity(delta: number): void {
    this.quantity.set(Math.min(99, Math.max(1, this.quantity() + delta)));
  }

  /** Adds the note / changed quantity to a picked-options answer; returns them in words. */
  private addExtras(payload: any): string {
    const extras = this.choiceSignal()?.extras;
    const parts: string[] = [];
    if (extras?.quantity && this.quantity() !== extras.quantity.value) {
      payload.quantity = this.quantity();
      parts.push(`Số lượng -> ${payload.quantity}`);
    }
    const values: Array<{ id: string; text: string }> = [];
    for (const f of this.fields()) {
      const text = this.typed(f);
      if (text) {
        values.push({ id: f.id, text });
        parts.push(`${f.label} -> "${text}"`);
      }
    }
    if (values.length) payload.field_values = values;
    const note = this.noteText.trim();
    if (extras?.note && note) {
      payload.note = note;
      parts.push(`Ghi chú -> "${note}"`);
    }
    return parts.join('; ');
  }

  public isMulti(): boolean {
    return !!this.choiceSignal()?.multi_select;
  }

  public choiceGroups = computed(() => {
    const c = this.choiceSignal();
    const opts = (c?.options || []).filter((o) => !o.kind);
    const byId = new Map(opts.map((o) => [o.id, o]));
    if (c?.groups && c.groups.length) {
      return c.groups.map((g) => ({
        id: g.id,
        title: g.title,
        rule: g.rule || '',
        required: !!g.required,
        multi_select: g.multi_select !== false,
        max_select: g.max_select ?? null,
        options: (g.option_ids || [])
          .map((id) => byId.get(id))
          .filter((o): o is NonNullable<typeof o> => Boolean(o)),
      }));
    }
    if (!opts.some((o) => o.group)) {
      return [];
    }
    const order: string[] = [];
    const grouped = new Map<string, { title: string; rule: string; options: typeof opts }>();
    for (const o of opts) {
      const title = (o.group || '').trim();
      if (!grouped.has(title)) {
        order.push(title);
        grouped.set(title, { title, rule: (o.group_rule || '').trim(), options: [] });
      }
      const entry = grouped.get(title)!;
      if (!entry.rule && o.group_rule) {
        entry.rule = o.group_rule.trim();
      }
      entry.options.push(o);
    }
    return order.map((title, idx) => {
      const entry = grouped.get(title)!;
      const first = entry.options[0];
      const nums = Array.from(entry.rule.matchAll(/\d+/g), (m) => Number(m[0]));
      let multi = first?.group_multi_select;
      let maxSel = first?.group_max_select ?? null;
      if (multi === undefined) {
        if (nums.length === 1 && nums[0] === 1) {
          multi = false;
          maxSel = 1;
        } else if (nums.some((n) => n > 1)) {
          multi = true;
          maxSel = Math.max(...nums);
        } else {
          multi = true;
        }
      }
      return {
        id: `g${idx + 1}`,
        title: entry.title,
        rule: entry.rule,
        required: false,
        multi_select: Boolean(multi),
        max_select: maxSel,
        options: entry.options,
      };
    });
  });

  public isGroupActive(groupId: string): boolean {
    return (this.selectedByGroup()[groupId] || []).length > 0;
  }

  public isGroupItemSelected(groupId: string, optionId: string): boolean {
    return (this.selectedByGroup()[groupId] || []).includes(optionId);
  }

  public selectGroupRadio(groupId: string, optionId: string): void {
    const before = this.selectedByGroup()[groupId]?.[0];
    this.replacedIn.set(before && before !== optionId ? groupId : '');
    const next = { ...this.selectedByGroup(), [groupId]: [optionId] };
    this.selectedByGroup.set(next);
    this.selectedItems.set([]);
    this.selectedOption.set('groups');
    this.errorMsg.set(null);
  }

  public clearGroup(groupId: string): void {
    this.replacedIn.set('');
    const copy = { ...this.selectedByGroup() };
    delete copy[groupId];
    this.selectedByGroup.set(copy);
    const hasAny = Object.values(copy).some((arr) => arr.length > 0);
    if (!hasAny && this.selectedOption() === 'groups') {
      this.selectedOption.set('');
    }
    this.errorMsg.set(null);
  }

  public toggleGroupItem(groupId: string, optionId: string, maxSelect?: number | null): void {
    const map = this.selectedByGroup();
    const cur = map[groupId] || [];
    const nextGroup = cur.includes(optionId)
      ? cur.filter((x) => x !== optionId)
      : [...cur, optionId];
    if (maxSelect && nextGroup.length > maxSelect) {
      this.errorMsg.set(`Chỉ được chọn tối đa ${maxSelect} lựa chọn.`);
      return;
    }
    const nextMap = { ...map, [groupId]: nextGroup };
    if (!nextGroup.length) {
      delete nextMap[groupId];
    }
    this.selectedByGroup.set(nextMap);
    this.selectedItems.set([]);
    const hasAny = Object.values(nextMap).some((arr) => arr.length > 0);
    this.selectedOption.set(hasAny ? 'groups' : '');
    this.errorMsg.set(null);
  }

  public toggleItem(id: string): void {
    const cur = this.selectedItems();
    const next = cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id];
    const max = this.choiceSignal()?.max_select;
    if (max && next.length > max) {
      this.errorMsg.set(`Chỉ được chọn tối đa ${max} lựa chọn.`);
      return;
    }
    this.selectedItems.set(next);
    this.selectedOption.set(next.length ? 'items' : '');
    this.errorMsg.set(null);
  }

  public itemOptions = computed(() => {
    return (this.choiceSignal()?.options || []).filter((o) => !o.kind);
  });

  /** System rows (auto / manual) the backend offered; a rules confirmation offers neither. */
  public hasSysOption(kind: 'auto' | 'manual'): boolean {
    const opts = this.choiceSignal()?.options || [];
    if (!opts.some((o) => o.kind)) return true; // older payloads without system rows
    return opts.some((o) => o.kind === kind);
  }

  public customOptionLabel = computed(() => {
    const opt = (this.choiceSignal()?.options || []).find((o) => o.kind === 'custom');
    return opt?.label || 'Yêu cầu khác…';
  });

  public autoOptionLabel = computed(() => {
    const c = this.choiceSignal();
    const autoOpt = (c?.options || []).find((o) => o.kind === 'auto');
    if (autoOpt?.label) return autoOpt.label;
    return c?.kind === 'stuck' ? 'Cho AI thử các hướng trên' : 'Để AI tự chọn';
  });

  public screenshotUrl = computed(() => {
    const c = this.choiceSignal();
    if (!c) return null;
    if (c.screenshot_url) return c.screenshot_url;
    if (!c.session_id || !c.screenshot_path) return null;
    return `/api/tasks/${encodeURIComponent(c.session_id)}/choice/screenshot?c=${encodeURIComponent(c.choice_id)}`;
  });

  public formattedWait = computed(() => {
    const c = this.choiceSignal();
    const created = c?.created_at;
    const baseWait = c?.waiting_seconds ?? 0;
    const secs = created ? Math.max(0, Math.floor(this.nowSec() - created)) : Math.max(0, Math.floor(baseWait));
    const mins = Math.floor(secs / 60);
    const rem = secs % 60;
    return `${mins}:${rem < 10 ? '0' : ''}${rem}`;
  });

  constructor() {
    this.timerId = setInterval(() => {
      this.nowSec.set(Date.now() / 1000);
    }, 1000);
    this.destroyRef.onDestroy(() => {
      if (this.timerId) {
        clearInterval(this.timerId);
        this.timerId = null;
      }
    });
  }

  public selectOption(id: string): void {
    this.selectedOption.set(id);
    if (['auto', 'custom', 'manual'].includes(id)) {
      this.selectedItems.set([]);
      this.selectedByGroup.set({});
    }
    this.errorMsg.set(null);
  }

  public enterManualMode(): void {
    this.selectedOption.set('manual');
    this.selectedItems.set([]);
    this.selectedByGroup.set({});
    this.manualWaitingMode.set(true);
    this.errorMsg.set(null);
  }

  public canSubmit(): boolean {
    const sel = this.selectedOption();
    if (!sel) return this.hasFields() || this.canSendNothing();
    if (sel === 'custom') {
      return this.customText.trim().length > 0;
    }
    if (sel === 'groups') {
      return this.canSendNothing() || Object.values(this.selectedByGroup()).some((arr) => arr.length > 0);
    }
    if (sel === 'fields') {
      return true;
    }
    return true;
  }

  /** A form of checkboxes / groups: the server names the groups that still need a choice. */
  public canSendNothing(): boolean {
    return this.choiceSignal()?.kind === 'form_options' && (this.choiceGroups().length > 0 || this.isMulti());
  }

  public nothingChosen(): boolean {
    const sel = this.selectedOption();
    if (!sel) return this.hasFields() || this.canSendNothing();
    if (!this.canSendNothing()) return false;
    if (sel === 'groups') return !Object.values(this.selectedByGroup()).some((arr) => arr.length > 0);
    return sel === 'items' && !this.selectedItems().length;
  }

  public submit(): void {
    const c = this.choice;
    let sel = this.selectedOption();
    if (this.nothingChosen()) sel = 'fields';
    if (!c || !sel || this.isSending()) return;
    if (sel === 'manual') {
      this.manualWaitingMode.set(true);
      return;
    }
    const missing = ['groups', 'fields'].includes(sel) ? this.missingAnswer() : '';
    if (missing) {
      this.errorMsg.set(missing);
      return;
    }

    let payload: any = {
      session_id: c.session_id || undefined,
      choice_id: c.choice_id,
    };
    let summary = '';
    if (sel === 'auto') {
      payload.type = 'auto';
      summary = this.autoOptionLabel();
    } else if (sel === 'custom') {
      const txt = this.customText.trim();
      if (!txt) {
        this.errorMsg.set('Vui lòng nhập yêu cầu.');
        return;
      }
      payload.type = 'custom';
      payload.text = txt;
      summary = txt;
    } else if (sel === 'groups') {
      const groups = this.choiceGroups();
      const map = this.selectedByGroup();
      const ids: string[] = [];
      const summaryParts: string[] = [];
      for (const grp of groups) {
        const pickedIds = map[grp.id] || [];
        if (!pickedIds.length) continue;
        const pickedOpts = grp.options.filter((o) => pickedIds.includes(o.id));
        for (const o of pickedOpts) {
          if (!ids.includes(o.id)) ids.push(o.id);
        }
        const optText = pickedOpts.map((o) => `${o.id}. ${o.label}`).join(', ');
        summaryParts.push(grp.title ? `${grp.title} -> ${optText}` : optText);
      }
      if (!ids.length) return;
      payload.type = 'options';
      payload.option_ids = ids;
      summary = summaryParts.join('; ');
    } else if (sel === 'fields') {
      payload.type = 'options';
      payload.option_ids = [];
      if (this.canSendNothing()) summary = 'Không chọn mục nào';
    } else if (sel === 'items') {
      const ids = this.selectedItems();
      if (!ids.length) return;
      payload.type = 'options';
      payload.option_ids = ids;
      summary = this.itemOptions()
        .filter((o) => ids.includes(o.id))
        .map((o) => `${o.id}. ${o.label}`)
        .join(', ');
    } else {
      payload.type = 'option';
      payload.option_id = sel;
      const found = this.itemOptions().find((o) => o.id === sel);
      summary = found ? `${found.id}. ${found.label}` : sel;
    }

    if (payload.type === 'options') {
      const off = this.unticked(payload.option_ids);
      if (off.length) {
        payload.unselected_ids = off;
        const names = this.itemOptions().filter((o) => off.includes(o.id)).map((o) => o.label).join(', ');
        summary = `${payload.option_ids.length ? summary + '; ' : ''}Bỏ chọn -> ${names}`;
      }
    }
    if (payload.type === 'option' || payload.type === 'options') {
      const extra = this.addExtras(payload);
      if (extra) summary = summary ? `${summary}; ${extra}` : extra;
    }
    this.sendAnswer(payload, summary);
  }

  public submitManual(): void {
    const c = this.choice;
    if (!c || this.isSending()) return;
    this.sendAnswer(
      {
        session_id: c.session_id || undefined,
        choice_id: c.choice_id,
        type: 'manual',
      },
      'Tôi tự thao tác trên điện thoại'
    );
  }

  private sendAnswer(payload: any, summary: string): void {
    this.isSending.set(true);
    this.errorMsg.set(null);
    this.agentService.answerChoice(payload, summary).subscribe({
      next: () => {
        this.isSending.set(false);
      },
      error: (err) => {
        this.isSending.set(false);
        this.errorMsg.set(err?.error?.detail || 'Không gửi được câu trả lời. Vui lòng thử lại.');
      },
    });
  }
}
