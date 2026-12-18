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

import { Component, ChangeDetectionStrategy, NgZone, DestroyRef, inject, computed, effect, signal, ViewChild, ElementRef, OnInit, HostListener } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router } from '@angular/router';

import { FormsModule } from '@angular/forms';
import { AgentStreamComponent } from '../../components/agent-stream/agent-stream.component';
import { ChatInterfaceComponent } from '../../components/chat-interface/chat-interface.component';
import { FloatingVideoPlayerComponent } from '../../components/floating-video-player/floating-video-player.component';
import { AgentService } from '../../services/agent.service';
import { SystemService } from '../../services/system.service';
import { buildSessionSlug, extractSessionIdFromSlug } from '../../utils/session-slug.util';

@Component({
  selector: 'app-workspace',
  standalone: true,
  imports: [
    FormsModule,
    AgentStreamComponent,
    ChatInterfaceComponent,
    FloatingVideoPlayerComponent
],
  templateUrl: './workspace.component.html',
  styleUrl: './workspace.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class WorkspaceComponent implements OnInit {
  public agentService = inject(AgentService);
  public systemService = inject(SystemService);
  private zone = inject(NgZone);
  private destroyRef = inject(DestroyRef);
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private hasSyncedInitialUrl = false;

  constructor() {
    effect(() => {
      const curId = this.agentService.currentSessionId();
      const newChat = this.agentService.newChatMode();

      if (!curId) {
        if (newChat && this.router.url.split('?')[0].startsWith('/workspace/')) {
          this.router.navigate(['/workspace'], { replaceUrl: true });
        }
        return;
      }
      if (curId.startsWith('active-') || curId.startsWith('pending-')) {
        return;
      }

      const currentUrlPath = this.router.url.split('?')[0].split('#')[0];
      const currentParamSlug = currentUrlPath.startsWith('/workspace/')
        ? decodeURIComponent(currentUrlPath.slice('/workspace/'.length))
        : null;
      const currentUrlSessionId = extractSessionIdFromSlug(currentParamSlug);

      const targetSlug = buildSessionSlug(curId);
      if (!targetSlug) return;

      const targetPath = `/workspace/${targetSlug}`;
      if (currentUrlPath === targetPath) {
        this.hasSyncedInitialUrl = true;
        return;
      }

      const shouldReplace = !this.hasSyncedInitialUrl || currentUrlSessionId === curId;
      this.hasSyncedInitialUrl = true;
      this.router.navigate(['/workspace', targetSlug], { replaceUrl: shouldReplace });
    });
  }

  // Default right panel width to 1/3 of the screen (or 450px as fallback)
  public rightPanelWidth = signal<number>(
    typeof window !== 'undefined' ? Math.round(window.innerWidth / 3) : 450
  );
  public isDragging = signal<boolean>(false);
  private dragWidthRafId: number | null = null;
  private pendingDragWidth = 0;

  // Floating Command Bar State. taskInput is backed by a signal so computed
  // expressions (isBarExpanded) genuinely track it under OnPush.
  private taskInputSignal = signal<string>('');
  public get taskInput(): string { return this.taskInputSignal(); }
  public set taskInput(value: string) { this.taskInputSignal.set(value); }
  public isSubmitting = signal<boolean>(false);
  public errorMessage = signal<string | null>(null);
  public successMessage = signal<string | null>(null);
  public selectedProfile = signal<'flash' | 'pro'>('flash');
  public isModelDropdownOpen = signal<boolean>(false);
  public isSwitchingPreset = signal<string | null>(null);

  public toggleModelDropdown(event?: Event): void {
    if (event) {
      event.stopPropagation();
    }
    this.isModelDropdownOpen.update(v => !v);
  }

  public selectPresetFromDropdown(preset: string): void {
    this.isSwitchingPreset.set(preset);
    this.systemService.switchModelPreset(preset).subscribe({
      next: () => {
        this.isSwitchingPreset.set(null);
        setTimeout(() => this.isModelDropdownOpen.set(false), 400);
      },
      error: (err) => {
        this.isSwitchingPreset.set(null);
        console.error('Failed to switch preset:', err);
      }
    });
  }

  @HostListener('document:click')
  public onDocumentClick(): void {
    if (this.isModelDropdownOpen()) {
      this.isModelDropdownOpen.set(false);
    }
  }

  // Expand States (Signals for 0-latency reactivity)
  public isHoveringCard = signal<boolean>(false);
  public isInputFocused = signal<boolean>(false);

  @ViewChild('dockInput') public dockInputRef?: ElementRef<HTMLTextAreaElement>;

  ngOnInit(): void {
    const syncFromUrl = (slugOrId: string | null) => {
      const sid = extractSessionIdFromSlug(slugOrId);
      if (sid && sid !== this.agentService.currentSessionId()) {
        this.hasSyncedInitialUrl = true;
        this.agentService.selectSession(sid, true);
      }
    };

    this.route.paramMap
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((params) => {
        const slug = params.get('sessionSlug');
        if (slug) {
          syncFromUrl(slug);
        }
      });

    this.route.queryParamMap
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((qParams) => {
        const sidParam = qParams.get('session');
        if (sidParam) {
          syncFromUrl(sidParam);
        }
      });

    if (typeof localStorage !== 'undefined') {
      const saved = localStorage.getItem('artemis_selected_profile');
      if (saved === 'flash' || saved === 'pro') {
        this.selectedProfile.set(saved);
      }
    }

    if (!this.systemService.modelConfigEnv()) {
      this.systemService.fetchModelConfigEnv().subscribe();
    }

    // The global ⌘K/Ctrl+K shortcut is registered outside the Angular zone so
    // ordinary typing never schedules an extra change-detection pass.
    this.zone.runOutsideAngular(() => {
      window.addEventListener('keydown', this.onGlobalKeyDown);
    });
    this.destroyRef.onDestroy(() => {
      window.removeEventListener('keydown', this.onGlobalKeyDown);
      this.detachDragListeners();
    });
  }

  /**
   * Set agent architecture profile ('flash' vs 'pro')
   */
  public setProfile(profile: 'flash' | 'pro', event?: MouseEvent): void {
    if (event) {
      event.stopPropagation();
    }
    this.selectedProfile.set(profile);
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem('artemis_selected_profile', profile);
    }
  }

  /**
   * Computed boolean whether the currently viewed task is actively running or paused.
   * Only displays the stop/cancel button when inspecting an active task.
   */
  public isTaskRunning = computed(() => {
    return this.agentService.isCurrentSessionRunning();
  });

  /**
   * Session id explicitly armed by the user for "Chat tiếp" (carry prior task
   * context into a new session). Defaults to null so every new prompt starts
   * as an independent task unless the user opts in.
   */
  public continueFromSessionId = signal<string | null>(null);

  /** Finished session currently viewed that can be continued. */
  public viewableFinishedSessionId = computed<string | null>(() => {
    if (this.agentService.newChatMode() || this.isTaskRunning()) return null;
    const session = this.agentService.currentSession();
    return session && !session.session_id.startsWith('active-') ? session.session_id : null;
  });

  /**
   * The finished task a new message continues: only when the user explicitly
   * selected "Chat tiếp" on the currently viewed finished session.
   */
  public followUpSessionId = computed<string | null>(() => {
    const sid = this.viewableFinishedSessionId();
    return sid && this.continueFromSessionId() === sid ? sid : null;
  });

  /** Switch to independent new-task mode; if already in it, clear view to blank chat. */
  public startNewChat(event?: MouseEvent): void {
    event?.stopPropagation();
    if (this.followUpSessionId()) {
      this.continueFromSessionId.set(null);
      return;
    }
    this.continueFromSessionId.set(null);
    this.agentService.startNewChat();
  }

  /** Opt in to continuing from the currently viewed finished session. */
  public enableFollowUp(event?: MouseEvent): void {
    event?.stopPropagation();
    const sid = this.viewableFinishedSessionId();
    if (!sid) return;
    this.continueFromSessionId.set(sid);
    this.dockInputRef?.nativeElement?.focus();
  }

  public toggleAskOnChoice(event?: Event): void {
    event?.stopPropagation();
    this.agentService.setChoiceMode(!this.agentService.askOnChoice(), this.agentService.askWhenStuck());
  }

  public toggleAskWhenStuck(event?: Event): void {
    event?.stopPropagation();
    this.agentService.setChoiceMode(this.agentService.askOnChoice(), !this.agentService.askWhenStuck());
  }

  /**
   * Dynamic tooltip and label indicating which task will be stopped
   */
  public stopButtonTitle = computed(() => {
    const session = this.agentService.currentSession();
    if (session?.initial_goal) {
      const truncated = session.initial_goal.length > 45
        ? session.initial_goal.substring(0, 42) + '...'
        : session.initial_goal;
      return `Stop current task: "${truncated}"`;
    }
    const curId = this.agentService.currentSessionId();
    if (curId) {
      return `Stop current task (${curId})`;
    }
    return 'Stop current running task';
  });

  /**
   * Computed boolean whether the command bar should be in its expanded state:
   * - Mouse is hovering directly on the command card
   * - Input textarea is focused
   * - User has entered task text (drafting)
   */
  public isBarExpanded = computed(() => {
    return (
      this.isHoveringCard() ||
      this.isInputFocused() ||
      this.taskInput.trim().length > 0
    );
  });

  /**
   * Focus input handler
   */
  public onInputFocus(): void {
    this.isInputFocused.set(true);
  }

  /**
   * Blur input handler
   */
  public onInputBlur(): void {
    this.isInputFocused.set(false);
  }

  /**
   * Click on the resting capsule or dock card to focus textarea
   */
  public onCardClick(event: MouseEvent): void {
    const target = event.target as HTMLElement;
    // Don't steal focus if clicking action buttons or textarea directly
    if (target.closest('button') || target.tagName.toLowerCase() === 'textarea') {
      return;
    }
    this.focusInput();
  }

  /**
   * Focus textarea programmatically
   */
  public focusInput(): void {
    setTimeout(() => {
      this.dockInputRef?.nativeElement?.focus();
    }, 30);
  }

  /**
   * Clear typed task input
   */
  public clearInput(event?: MouseEvent): void {
    if (event) {
      event.stopPropagation();
    }
    this.taskInput = '';
    if (this.dockInputRef?.nativeElement) {
      this.dockInputRef.nativeElement.style.height = 'auto';
      this.dockInputRef.nativeElement.focus();
    }
  }

  /**
   * Auto-resize textarea as user types multi-line tasks
   */
  public onTextareaInput(event: Event): void {
    const textarea = event.target as HTMLTextAreaElement;
    if (!textarea) return;
    textarea.style.height = 'auto';
    const newHeight = Math.min(Math.max(textarea.scrollHeight, 24), 120);
    textarea.style.height = `${newHeight}px`;
  }

  /**
   * Global keyboard shortcut (⌘K or Ctrl+K) to focus input bar from anywhere
   */
  private onGlobalKeyDown = (event: KeyboardEvent): void => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      this.focusInput();
    }
  };

  /**
   * Handle enter key in floating dock textarea
   */
  public onKeyDown(event: KeyboardEvent): void {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      this.submitTask();
    }
  }

  /**
   * Submit a new task instruction or inject guidance into currently running task
   */
  public submitTask(): void {
    const goal = this.taskInput.trim();
    if (!goal || this.isSubmitting()) {
      return;
    }

    if (this.isTaskRunning()) {
      // Live instruction injection into active running task!
      this.isSubmitting.set(true);
      this.errorMessage.set(null);
      this.successMessage.set(null);

      this.agentService.injectInstruction(goal).subscribe({
        next: (res) => {
          this.taskInput = '';
          if (this.dockInputRef?.nativeElement) {
            this.dockInputRef.nativeElement.style.height = 'auto';
          }
          this.isSubmitting.set(false);
          this.successMessage.set(`✓ Đã gửi chỉ dẫn cho AI: "${goal}" (Sẽ thực thi ở bước kế tiếp)`);
          setTimeout(() => {
            this.successMessage.set(null);
          }, 4500);
        },
        error: (err) => {
          console.error('Failed to inject instruction:', err);
          this.isSubmitting.set(false);
          this.errorMessage.set(err.error?.detail || 'Không thể gửi chỉ dẫn vào task đang chạy.');
          setTimeout(() => {
            this.errorMessage.set(null);
          }, 5000);
        }
      });
      return;
    }

    // Normal task execution
    this.isSubmitting.set(true);
    this.errorMessage.set(null);
    this.successMessage.set(null);

    if (this.dockInputRef?.nativeElement) {
      this.dockInputRef.nativeElement.blur();
    }
    this.isInputFocused.set(false);

    const followUpId = this.followUpSessionId();
    this.agentService.runTask(goal, this.selectedProfile(), undefined, undefined, undefined, followUpId).subscribe({
      next: (res) => {
        this.taskInput = '';
        this.continueFromSessionId.set(null);
        if (this.dockInputRef?.nativeElement) {
          this.dockInputRef.nativeElement.style.height = 'auto';
        }
        this.isSubmitting.set(false);
        this.agentService.fetchStatus();
      },
      error: (err) => {
        console.error('Failed to submit task:', err);
        this.isSubmitting.set(false);
        this.errorMessage.set(err.error?.detail || 'The runner is busy. Please wait for current task to finish.');
        setTimeout(() => {
          this.errorMessage.set(null);
        }, 5000);
      }
    });
  }

  /**
   * Stop currently viewed task
   */
  public stopTask(event?: MouseEvent): void {
    if (event) {
      event.stopPropagation();
    }
    if (!this.isTaskRunning()) {
      return;
    }
    const targetSessionId = this.agentService.currentSessionId();
    this.isSubmitting.set(true);
    this.errorMessage.set(null);
    this.agentService.stopTask(targetSessionId, false);
    setTimeout(() => {
      this.isSubmitting.set(false);
    }, 400);
  }

  /**
   * Handle mouse down on resizer bar to start dragging. The move/up listeners
   * are attached only for the duration of the drag and run outside the Angular
   * zone: idle mouse movement over the workspace never triggers change
   * detection, and drag updates are coalesced to one per animation frame.
   */
  public onDragStart(event: MouseEvent): void {
    this.isDragging.set(true);
    event.preventDefault();
    this.zone.runOutsideAngular(() => {
      document.addEventListener('mousemove', this.onMouseMove);
      document.addEventListener('mouseup', this.onMouseUp);
    });
  }

  private onMouseMove = (event: MouseEvent): void => {
    if (!this.isDragging()) {
      return;
    }

    const newWidth = window.innerWidth - event.clientX;
    const minWidth = 250;
    const maxWidth = window.innerWidth - 300;

    // Apply boundary limits to prevent panels from shrinking too much
    if (newWidth >= minWidth && newWidth <= maxWidth) {
      this.pendingDragWidth = newWidth;
      if (this.dragWidthRafId === null) {
        this.dragWidthRafId = requestAnimationFrame(() => {
          this.dragWidthRafId = null;
          this.rightPanelWidth.set(this.pendingDragWidth);
        });
      }
    }
  };

  private onMouseUp = (): void => {
    this.isDragging.set(false);
    this.detachDragListeners();
  };

  private detachDragListeners(): void {
    document.removeEventListener('mousemove', this.onMouseMove);
    document.removeEventListener('mouseup', this.onMouseUp);
    if (this.dragWidthRafId !== null) {
      cancelAnimationFrame(this.dragWidthRafId);
      this.dragWidthRafId = null;
    }
  }
}
