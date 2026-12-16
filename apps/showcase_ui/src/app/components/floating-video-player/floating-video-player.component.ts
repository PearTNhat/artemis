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
  Component,
  ChangeDetectionStrategy,
  NgZone,
  inject,
  signal,
  computed,
  ElementRef,
  ViewChild,
  HostListener,
  effect,
  OnDestroy
} from '@angular/core';

import { FormsModule } from '@angular/forms';
import { AgentService } from '../../services/agent.service';
import { StepReplayFrame } from '../../core/models/stream.model';
import { drawActionCoordinatesOnOverlay } from '../../utils/image-overlay.util';
import { getActionIcon } from '../../utils/action-formatter.util';
import { locateTimelineTime, sessionTimeToTimelineTime } from '../../utils/recording-timeline.util';

@Component({
  selector: 'app-floating-video-player',
  standalone: true,
  imports: [FormsModule],
  templateUrl: './floating-video-player.component.html',
  styleUrl: './floating-video-player.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class FloatingVideoPlayerComponent implements OnDestroy {
  public agentService = inject(AgentService);
  private zone = inject(NgZone);

  @ViewChild('videoRef') videoRef?: ElementRef<HTMLVideoElement>;
  @ViewChild('stepImgRef') stepImgRef?: ElementRef<HTMLImageElement>;
  @ViewChild('stepOverlayRef') stepOverlayRef?: ElementRef<HTMLElement>;

  // Playback state signals
  public isPlaying = signal<boolean>(false);
  public playbackRate = signal<number>(1.0);
  public isLooping = signal<boolean>(false);
  public currentTime = signal<number>(0);
  public duration = signal<number>(0);
  public isMuted = signal<boolean>(false);
  public isTheaterMode = signal<boolean>(false);
  public videoLoadError = signal<boolean>(false);
  public liveStreamUrl = signal<string>('/api/stream/device-live');
  public liveStreamError = signal<boolean>(false);
  public activeSegmentIndex = signal<number>(0);
  public currentVideoUrl = computed(() => {
    const segments = this.agentService.activeVideoSegments();
    return segments[this.activeSegmentIndex()]?.url || this.agentService.activeVideoUrl();
  });
  private pendingLocalTime: number | null = null;
  private pendingAutoplay = false;
  private pendingAbsoluteSeek: number | null = null;

  // Step Replay state signals
  public activeStepIndex = signal<number>(0);
  public isStepPlaying = signal<boolean>(false);
  public viewMode = signal<'pre' | 'post'>('pre'); // 'pre' = action preview with coords, 'post' = action result
  public isCardHovered = signal<boolean>(false);
  public isCardPinned = signal<boolean>(false);
  public isCardVisible = computed(() => this.isCardHovered() || this.isCardPinned());
  public isStepImageLoading = signal<boolean>(false);
  public stepImageError = signal<boolean>(false);
  public stepSvgError = signal<boolean>(false);
  public hoveredStepIndex = signal<number | null>(null);
  public isScrubbing = signal<boolean>(false);
  public hoveredVideoPercent = signal<number | null>(null);
  private stepTimer: any = null;

  public stepFrames = computed(() => this.agentService.currentSessionStepFrames());
  public totalStepFrames = computed(() => this.stepFrames().length);
  public currentStepFrame = computed<StepReplayFrame | null>(() => {
    const frames = this.stepFrames();
    const idx = this.activeStepIndex();
    return frames[idx] || null;
  });
  public currentStepImageUrl = computed<string>(() => {
    const frame = this.currentStepFrame();
    if (!frame) return '';
    if (this.viewMode() === 'post' && frame.postImageUrl) {
      return frame.postImageUrl;
    }
    return frame.preImageUrl || frame.imageUrl || '';
  });
  public currentStepSvgUrl = computed<string>(() => {
    const frame = this.currentStepFrame();
    if (!frame) return '';
    if (this.viewMode() === 'post' && frame.postImageUrl) {
      return frame.postSvgUrl || frame.preSvgUrl || frame.svgUrl || '';
    }
    return frame.preSvgUrl || frame.svgUrl || '';
  });
  public showStepSvg = computed<boolean>(() => {
    return !!this.currentStepSvgUrl() && !this.stepSvgError();
  });
  public isDualStepView = computed<boolean>(() => {
    return (
      this.agentService.playerMode() === 'steps' &&
      this.totalStepFrames() > 0 &&
      !this.agentService.isVideoMinimized() &&
      this.showStepSvg()
    );
  });
  public stepSvgPaneLabel = computed<string>(() => {
    const frame = this.currentStepFrame();
    if (this.viewMode() === 'post' && frame?.postSvgUrl) {
      return 'SVG (Post)';
    }
    return 'SVG gửi AI';
  });
  public stepRealPaneLabel = computed<string>(() => {
    return this.viewMode() === 'post' && this.currentStepFrame()?.postImageUrl
      ? 'Ảnh thật (Post)'
      : 'Ảnh thật';
  });
  public stepProgressPercent = computed(() => {
    const total = this.totalStepFrames();
    if (total <= 1) return 0;
    return (this.activeStepIndex() / (total - 1)) * 100;
  });
  public scrubberPreviewIndex = computed<number | null>(() => {
    const hovered = this.hoveredStepIndex();
    if (hovered !== null) return hovered;
    return this.isScrubbing() ? this.activeStepIndex() : null;
  });
  public scrubberPreviewFrame = computed<StepReplayFrame | null>(() => {
    const idx = this.scrubberPreviewIndex();
    if (idx === null) return null;
    return this.stepFrames()[idx] || null;
  });
  public scrubberPreviewPercent = computed<number>(() => {
    const total = this.totalStepFrames();
    const idx = this.scrubberPreviewIndex();
    if (idx === null || total <= 1) return 50;
    const raw = (idx / (total - 1)) * 100;
    return Math.max(12, Math.min(88, raw));
  });
  public videoStepMarkers = computed<Array<{ index: number; stepNumber: number; label: string; time: number; percent: number }>>(() => {
    const dur = this.duration();
    const frames = this.stepFrames();
    if (dur <= 0 || !frames.length) return [];
    const session = this.agentService.currentSession();
    const startTs = session?.start_time;
    if (typeof startTs !== 'number' || !Number.isFinite(startTs)) return [];
    const segments = this.agentService.activeVideoSegments();
    const out: Array<{ index: number; stepNumber: number; label: string; time: number; percent: number }> = [];
    for (let i = 0; i < frames.length; i++) {
      const f = frames[i];
      if (typeof f.timestamp !== 'number' || !Number.isFinite(f.timestamp)) continue;
      const rel = Math.max(0, f.timestamp - startTs);
      const t = Math.max(0, Math.min(dur, sessionTimeToTimelineTime(segments, rel)));
      out.push({
        index: i,
        stepNumber: f.stepNumber || i + 1,
        label: f.actionText || f.title || `Step ${f.stepNumber || i + 1}`,
        time: t,
        percent: (t / dur) * 100,
      });
    }
    return out;
  });
  public activeVideoStep = computed<{ stepNumber: number; label: string } | null>(() => {
    const markers = this.videoStepMarkers();
    if (!markers.length) return null;
    const now = this.currentTime();
    let best = markers[0];
    for (const m of markers) {
      if (m.time <= now + 0.25) {
        best = m;
      } else {
        break;
      }
    }
    return { stepNumber: best.stepNumber, label: best.label };
  });
  public hoveredVideoInfo = computed<{ percent: number; timeLabel: string; stepText: string } | null>(() => {
    const pct = this.hoveredVideoPercent();
    const dur = this.duration();
    if (pct === null || dur <= 0) return null;
    const targetSec = (pct / 100) * dur;
    const markers = this.videoStepMarkers();
    let stepText = '';
    if (markers.length) {
      let best = markers[0];
      for (const m of markers) {
        if (m.time <= targetSec + 0.25) best = m;
        else break;
      }
      stepText = `Step ${best.stepNumber}`;
    }
    return { percent: pct, timeLabel: this.formatTime(targetSec), stepText };
  });

  // Available speed options
  public speedOptions = [0.5, 1.0, 1.5, 2.0, 4.0];

  // Dragging and window positioning state
  public posX = signal<number>(
    typeof window !== 'undefined' ? Math.max(20, window.innerWidth - 420) : 100
  );
  public posY = signal<number>(
    typeof window !== 'undefined' ? Math.max(60, window.innerHeight - 700) : 100
  );
  public effectivePosX = computed<number>(() => {
    const x = this.posX();
    if (typeof window === 'undefined') return x;
    const width = this.isDualStepView() ? 660 : 400;
    const maxLeft = Math.max(10, window.innerWidth - width - 16);
    return Math.max(10, Math.min(x, maxLeft));
  });

  private isDragging = false;
  private dragStartX = 0;
  private dragStartY = 0;
  private initialPosX = 0;
  private initialPosY = 0;

  constructor() {
    // Reset video load error whenever active video URL changes
    effect(
      () => {
        const url = this.agentService.activeVideoUrl();
        const segments = this.agentService.activeVideoSegments();
        this.videoLoadError.set(false);
        this.activeSegmentIndex.set(0);
        this.currentTime.set(0);
        this.duration.set(segments.reduce((sum, segment) => sum + segment.duration, 0));
        this.isPlaying.set(false);
      },
      { allowSignalWrites: true }
    );

    // Reset step playback state only when session actually changes
    let lastTrackedSessionId: string | null = null;
    effect(
      () => {
        const curSessionId = this.agentService.currentSessionId();
        const total = this.totalStepFrames();
        if (curSessionId !== lastTrackedSessionId) {
          lastTrackedSessionId = curSessionId;
          this.activeStepIndex.set(0);
          this.viewMode.set('pre');
          this.pauseStepPlay();
        } else if (total > 0 && this.activeStepIndex() >= total) {
          this.activeStepIndex.set(total - 1);
        }
      },
      { allowSignalWrites: true }
    );

    // Track step screenshot URL changes and reset loading/error state
    effect(() => {
      const url = this.currentStepImageUrl();
      if (url) {
        this.isStepImageLoading.set(true);
        this.stepImageError.set(false);
      } else {
        this.isStepImageLoading.set(false);
      }
    }, { allowSignalWrites: true });

    // Track step SVG URL changes and reset 404 flag for the new step
    effect(() => {
      const svgUrl = this.currentStepSvgUrl();
      this.stepSvgError.set(!svgUrl);
    }, { allowSignalWrites: true });

    // Re-draw overlay whenever activeStepIndex, viewMode, dual-view, or theater mode changes
    effect(() => {
      this.activeStepIndex();
      this.viewMode();
      this.isDualStepView();
      this.isTheaterMode();
      setTimeout(() => this.drawStepOverlay(), 40);
    });

    effect(() => {
      const request = this.agentService.videoSeekRequest();
      if (!request) return;
      this.pendingAbsoluteSeek = request.seconds;
      if (this.agentService.recordingPlaybackStatus() !== 'ready') return;
      const video = this.videoRef?.nativeElement;
      if (video && video.readyState >= 1) {
        const target = this.pendingAbsoluteSeek;
        this.pendingAbsoluteSeek = null;
        this.seekToSessionTime(target, true);
      }
    });

    effect(() => {
      const request = this.agentService.stepSeekRequest();
      if (!request) return;
      this.seekStepFrame(request.index);
    });
  }

  public onLiveStreamError(): void {
    this.liveStreamError.set(true);
  }

  public retryLiveStream(): void {
    this.liveStreamError.set(false);
    this.liveStreamUrl.set(`/api/stream/device-live?t=${Date.now()}`);
  }

  /**
   * Format seconds into mm:ss format
   */
  public formatTime(seconds: number): string {
    if (isNaN(seconds) || seconds < 0) return '00:00';
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    const mStr = mins < 10 ? '0' + mins : String(mins);
    const sStr = secs < 10 ? '0' + secs : String(secs);
    return `${mStr}:${sStr}`;
  }

  /**
   * Progress percentage for timeline scrubber (0 - 100)
   */
  public progressPercent = computed(() => {
    const dur = this.duration();
    if (dur <= 0) return 0;
    return Math.min(100, Math.max(0, (this.currentTime() / dur) * 100));
  });

  /**
   * Start dragging the window from header. The move/up listeners are attached
   * only for the duration of the drag and live outside the Angular zone, so
   * ordinary mouse movement over the page never touches change detection.
   */
  public startDrag(event: MouseEvent): void {
    if (this.isTheaterMode()) return;
    this.isDragging = true;
    this.dragStartX = event.clientX;
    this.dragStartY = event.clientY;
    this.initialPosX = this.effectivePosX();
    this.initialPosY = this.posY();
    event.preventDefault();

    this.zone.runOutsideAngular(() => {
      document.addEventListener('mousemove', this.onDrag);
      document.addEventListener('mouseup', this.stopDrag);
    });
  }

  private onDrag = (event: MouseEvent): void => {
    if (!this.isDragging) return;
    const deltaX = event.clientX - this.dragStartX;
    const deltaY = event.clientY - this.dragStartY;

    const minX = 10;
    const minY = 10;
    const maxX = Math.max(10, window.innerWidth - 240);
    const maxY = Math.max(10, window.innerHeight - 80);

    const targetX = Math.max(minX, Math.min(maxX, this.initialPosX + deltaX));
    const targetY = Math.max(minY, Math.min(maxY, this.initialPosY + deltaY));

    this.posX.set(targetX);
    this.posY.set(targetY);
  };

  private stopDrag = (): void => {
    this.isDragging = false;
    document.removeEventListener('mousemove', this.onDrag);
    document.removeEventListener('mouseup', this.stopDrag);
  };

  @HostListener('window:resize')
  public onResize(): void {
    // Keep window within viewport bounds if window resized
    const maxX = Math.max(10, window.innerWidth - 240);
    const maxY = Math.max(10, window.innerHeight - 80);
    if (this.posX() > maxX) this.posX.set(maxX);
    if (this.posY() > maxY) this.posY.set(maxY);
  }

  @HostListener('window:keydown', ['$event'])
  public onKeyDown(event: KeyboardEvent): void {
    if (!this.agentService.isVideoWindowOpen()) return;

    if (event.key === 'Escape') {
      if (this.isTheaterMode()) {
        this.isTheaterMode.set(false);
      } else {
        this.agentService.closeVideoPlayer();
      }
    }
  }

  /**
   * Video element event handlers
   */
  public onLoadedMetadata(): void {
    const v = this.videoRef?.nativeElement;
    if (v) {
      const segments = this.agentService.activeVideoSegments();
      if (!segments.length) {
        this.duration.set(v.duration || 0);
      }
      this.videoLoadError.set(false);
      v.playbackRate = this.playbackRate();
      v.loop = this.isLooping() && !segments.length;
      v.muted = this.isMuted();
      if (this.pendingAbsoluteSeek !== null) {
        const target = this.pendingAbsoluteSeek;
        this.pendingAbsoluteSeek = null;
        this.seekToSessionTime(target, true);
        // A seek into another finalized segment changes the video source. Let
        // that segment's metadata event apply pendingLocalTime.
        if (this.pendingLocalTime !== null) return;
      }
      if (this.pendingLocalTime !== null) {
        v.currentTime = Math.max(0, Math.min(v.duration || this.pendingLocalTime, this.pendingLocalTime));
        this.pendingLocalTime = null;
      }
      if (this.pendingAutoplay) {
        this.pendingAutoplay = false;
        v.play().catch(() => {});
      }
      if (this.agentService.consumeVideoAutoplay()) {
        this.isMuted.set(true);
        v.muted = true;
        v.play().catch(() => {
          this.isPlaying.set(false);
        });
      }
    }
  }

  public onTimeUpdate(): void {
    const v = this.videoRef?.nativeElement;
    if (v) {
      const segments = this.agentService.activeVideoSegments();
      const segment = segments[this.activeSegmentIndex()];
      this.currentTime.set((segment?.start || 0) + v.currentTime);
      if (!segments.length && v.duration && v.duration !== this.duration()) {
        this.duration.set(v.duration);
      }
    }
  }

  public onPlay(): void {
    this.isPlaying.set(true);
  }

  public onPause(): void {
    this.isPlaying.set(false);
  }

  public onEnded(): void {
    const segments = this.agentService.activeVideoSegments();
    if (segments.length && this.activeSegmentIndex() < segments.length - 1) {
      this.pendingLocalTime = 0;
      this.pendingAutoplay = true;
      this.activeSegmentIndex.update(index => index + 1);
      return;
    }
    if (segments.length && this.isLooping()) {
      this.seek(0, true);
      return;
    }
    this.isPlaying.set(false);
  }

  public onError(): void {
    this.videoLoadError.set(true);
    this.isPlaying.set(false);
  }

  /**
   * Playback actions
   */
  public togglePlay(): void {
    const v = this.videoRef?.nativeElement;
    if (!v) return;
    if (v.paused) {
      v.play().catch(() => {});
    } else {
      v.pause();
    }
  }

  public restart(): void {
    this.seek(0, true);
  }

  /**
   * Seek to a session-relative time (seconds since the task session started,
   * the axis step timestamps and analyzer ranges use). Manifest v2 segments
   * carry real session offsets, so the time lands in the right segment even
   * across scrcpy restart gaps; legacy playlists fall back to the timeline axis.
   */
  public seekToSessionTime(sessionSeconds: number, autoplay = false): void {
    const segments = this.agentService.activeVideoSegments();
    this.seek(sessionTimeToTimelineTime(segments, sessionSeconds), autoplay);
  }

  /** Seek on the back-to-back playlist axis used by the scrubber. */
  public seek(seconds: number, autoplay = false): void {
    const v = this.videoRef?.nativeElement;
    if (!v) return;
    const target = Math.max(0, Math.min(this.duration(), seconds));
    const segments = this.agentService.activeVideoSegments();
    const location = locateTimelineTime(segments, target);
    if (!location) {
      v.currentTime = target;
      if (autoplay) v.play().catch(() => {});
      return;
    }
    const { index, localTime } = location;
    if (index === this.activeSegmentIndex()) {
      v.currentTime = localTime;
      if (autoplay) v.play().catch(() => {});
    } else {
      this.pendingLocalTime = localTime;
      this.pendingAutoplay = autoplay || !v.paused;
      this.activeSegmentIndex.set(index);
    }
    this.currentTime.set(target);
  }

  public onScrub(event: Event): void {
    const input = event.target as HTMLInputElement;
    const targetTime = parseFloat(input.value);
    this.seek(targetTime);
  }

  public setSpeed(rate: number): void {
    this.playbackRate.set(rate);
    const v = this.videoRef?.nativeElement;
    if (v) {
      v.playbackRate = rate;
    }
    if (this.isStepPlaying()) {
      this.scheduleNextStepFrame();
    }
  }

  public toggleLoop(): void {
    const next = !this.isLooping();
    this.isLooping.set(next);
    const v = this.videoRef?.nativeElement;
    if (v) {
      v.loop = next && !this.agentService.activeVideoSegments().length;
    }
  }

  public toggleMute(): void {
    const next = !this.isMuted();
    this.isMuted.set(next);
    const v = this.videoRef?.nativeElement;
    if (v) {
      v.muted = next;
    }
  }

  public toggleTheater(): void {
    this.isTheaterMode.set(!this.isTheaterMode());
  }

  public toggleMinimize(): void {
    this.agentService.isVideoMinimized.set(!this.agentService.isVideoMinimized());
  }

  public openInNewTab(): void {
    const url = this.agentService.activeVideoUrl();
    if (url) {
      window.open(url, '_blank');
    }
  }

  /**
   * Step Replay Controls
   */
  public toggleStepPlay(): void {
    if (this.isStepPlaying()) {
      this.pauseStepPlay();
    } else {
      this.startStepPlay();
    }
  }

  public startStepPlay(): void {
    if (this.totalStepFrames() <= 0) return;
    if (this.activeStepIndex() >= this.totalStepFrames() - 1) {
      this.activeStepIndex.set(0);
    }
    this.isStepPlaying.set(true);
    this.scheduleNextStepFrame();
  }

  public pauseStepPlay(): void {
    this.isStepPlaying.set(false);
    if (this.stepTimer) {
      clearTimeout(this.stepTimer);
      this.stepTimer = null;
    }
  }

  private scheduleNextStepFrame(): void {
    if (this.stepTimer) clearTimeout(this.stepTimer);
    const delay = Math.max(300, 1500 / this.playbackRate());
    this.stepTimer = setTimeout(() => {
      if (!this.isStepPlaying()) return;
      if (this.activeStepIndex() < this.totalStepFrames() - 1) {
        this.activeStepIndex.update((i) => i + 1);
        this.scheduleNextStepFrame();
      } else {
        if (this.isLooping()) {
          this.activeStepIndex.set(0);
          this.scheduleNextStepFrame();
        } else {
          this.pauseStepPlay();
        }
      }
    }, delay);
  }

  public prevStepFrame(): void {
    this.pauseStepPlay();
    this.viewMode.set('pre');
    this.activeStepIndex.update((i) => Math.max(0, i - 1));
  }

  public nextStepFrame(): void {
    this.pauseStepPlay();
    this.viewMode.set('pre');
    this.activeStepIndex.update((i) => Math.min(this.totalStepFrames() - 1, i + 1));
  }

  public seekStepFrame(index: number): void {
    this.viewMode.set('pre');
    this.activeStepIndex.set(Math.max(0, Math.min(this.totalStepFrames() - 1, index)));
  }

  public onStepScrub(event: Event): void {
    const input = event.target as HTMLInputElement;
    const parsed = parseInt(input.value, 10);
    if (!Number.isNaN(parsed)) {
      this.pauseStepPlay();
      this.seekStepFrame(parsed);
    }
  }

  public onStepScrubStart(): void {
    this.isScrubbing.set(true);
    this.pauseStepPlay();
  }

  public onStepScrubEnd(): void {
    this.isScrubbing.set(false);
  }

  public onStepBarMouseMove(event: MouseEvent): void {
    const total = this.totalStepFrames();
    if (total <= 0) return;
    const el = event.currentTarget as HTMLElement | null;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0) return;
    const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    const idx = total <= 1 ? 0 : Math.round(ratio * (total - 1));
    this.hoveredStepIndex.set(idx);
  }

  public onStepBarMouseLeave(): void {
    this.hoveredStepIndex.set(null);
  }

  public onStepBarWheel(event: WheelEvent): void {
    if (this.totalStepFrames() <= 1) return;
    event.preventDefault();
    if (event.deltaY > 0 || event.deltaX > 0) {
      this.nextStepFrame();
    } else if (event.deltaY < 0 || event.deltaX < 0) {
      this.prevStepFrame();
    }
  }

  public onVideoBarMouseMove(event: MouseEvent): void {
    const el = event.currentTarget as HTMLElement | null;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0) return;
    const pct = Math.max(0, Math.min(100, ((event.clientX - rect.left) / rect.width) * 100));
    this.hoveredVideoPercent.set(pct);
  }

  public onVideoBarMouseLeave(): void {
    this.hoveredVideoPercent.set(null);
  }

  public restartStep(): void {
    this.seekStepFrame(0);
    this.startStepPlay();
  }

  public setStepViewMode(mode: 'pre' | 'post', event?: Event): void {
    if (event) event.stopPropagation();
    this.viewMode.set(mode);
    setTimeout(() => this.drawStepOverlay(), 40);
  }

  public toggleStepViewMode(event?: Event): void {
    if (event) event.stopPropagation();
    this.setStepViewMode(this.viewMode() === 'pre' ? 'post' : 'pre');
  }

  public onViewportMouseEnter(): void {
    this.isCardHovered.set(true);
  }

  public onViewportMouseLeave(): void {
    this.isCardHovered.set(false);
  }

  public toggleCardPin(event?: Event): void {
    if (event) event.stopPropagation();
    this.isCardPinned.update((v) => !v);
  }

  public cycleSpeed(): void {
    const current = this.playbackRate();
    const idx = this.speedOptions.indexOf(current);
    const nextIdx = (idx + 1) % this.speedOptions.length;
    this.setSpeed(this.speedOptions[nextIdx]);
  }

  public onStepImageLoad(): void {
    this.isStepImageLoading.set(false);
    this.stepImageError.set(false);
    this.drawStepOverlay();
  }

  public onStepImageError(): void {
    this.isStepImageLoading.set(false);
    this.stepImageError.set(true);
  }

  public onStepSvgLoad(): void {
    this.stepSvgError.set(false);
    setTimeout(() => this.drawStepOverlay(), 30);
  }

  public onStepSvgError(): void {
    this.stepSvgError.set(true);
    setTimeout(() => this.drawStepOverlay(), 30);
  }

  public openSvgInNewTab(): void {
    const url = this.currentStepSvgUrl();
    if (url) {
      window.open(url, '_blank');
    }
  }

  public drawStepOverlay(): void {
    const img = this.stepImgRef?.nativeElement;
    const overlay = this.stepOverlayRef?.nativeElement;
    if (!img || !overlay) return;
    overlay.innerHTML = '';

    // Only draw coordinate overlays when viewing the pre-action screenshot
    if (this.viewMode() === 'post') {
      return;
    }

    const frame = this.currentStepFrame();
    if (!frame || !frame.action) return;

    try {
      drawActionCoordinatesOnOverlay(img, overlay, frame.action);
    } catch (err) {
      console.warn('Failed to draw step coordinates overlay:', err);
    }
  }

  public getStepActionIcon(action: any): string {
    return getActionIcon(action);
  }

  public openImageInNewTab(): void {
    const url = this.currentStepImageUrl() || this.currentStepFrame()?.imageUrl;
    if (url) {
      window.open(url, '_blank');
    }
  }

  public trackStepFrame(index: number, frame: StepReplayFrame): string {
    return frame.stepId || String(index);
  }

  public ngOnDestroy(): void {
    if (this.stepTimer) {
      clearTimeout(this.stepTimer);
      this.stepTimer = null;
    }
    document.removeEventListener('mousemove', this.onDrag);
    document.removeEventListener('mouseup', this.stopDrag);
  }
}
