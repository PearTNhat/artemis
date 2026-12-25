import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { AgentService, StepDebug, StepDebugAction } from '../../services/agent.service';
import { StepDebugComponent } from './step-debug.component';

describe('StepDebugComponent', () => {
  const action = (over: Partial<StepDebugAction>): StepDebugAction => ({
    tool: 'click', args: { target: 8, note: 'why' }, status: 'success', msg: null, guard: null, no_effect: false,
    this_step: true, form: null, ...over
  });
  const step = (over: Partial<StepDebug>): StepDebug => ({
    step: 4, turn: 2, by_system: false, before: 'a', after: null, model: 'm', tools: ['click'],
    messages: [{ role: 'system', text: 'rules' }, { role: 'screen', text: '[8] Tea' }],
    actions: [action({})], times: { llm_s: 0.8, prep_s: 0.004 }, tokens: {}, events: [], ...over
  });
  const show = (reply: ReturnType<AgentService['fetchStepDebug']>) => {
    TestBed.configureTestingModule({ providers: [{ provide: AgentService, useValue: { fetchStepDebug: () => reply } }] });
    const fixture = TestBed.createComponent(StepDebugComponent);
    fixture.componentRef.setInput('sessionId', 's');
    fixture.componentRef.setInput('step', 4);
    fixture.componentRef.setInput('steps', [1, 4, 9]);
    fixture.detectChanges();
    return { fixture, el: fixture.nativeElement as HTMLElement };
  };

  it('shows what the AI saw, what stopped it and only the times worth reading', () => {
    const { el } = show(of(step({ actions: [action({ status: 'error', guard: 'mis_aimed_tap', msg: 'Tap not sent' })] })));
    expect(el.querySelector('dialog')?.matches(':modal')).toBeTrue();
    expect(el.querySelector('.tag')?.textContent).toBe('Bị chặn');
    expect(el.textContent).toContain('AI mô tả một mục nhưng lại trỏ vào mục khác.');
    expect(el.querySelector('details pre')?.textContent).toBe('[8] Tea');
    expect(el.querySelector('.action pre')?.textContent).toBe('target: 8');
    expect(el.querySelectorAll('.times div').length).toBe(1);
  });

  it('tells a tap the system replaced and a form that is not proved', () => {
    const form = { level: 'UNKNOWN' as const, chosen: 6, tapped: 6, ticked: 5, empty: [], unread: ['Tea'] };
    const { el } = show(of(step({ actions: [action({ guard: 'unasked_add_tap', form })] })));
    expect(el.querySelector('.tag')?.textContent).toBe('Hệ thống làm thay');
    expect(el.querySelector('.form')?.textContent).toContain('chọn 6, đã bấm 6, thấy tick 5');
  });

  it('goes to the neighbouring note and closes', () => {
    const { fixture, el } = show(of(step({})));
    const went: number[] = [];
    let closed = 0;
    fixture.componentInstance.stepChange.subscribe((n) => went.push(n));
    fixture.componentInstance.closed.subscribe(() => closed++);
    el.querySelectorAll<HTMLButtonElement>('header button').forEach((b) => b.click());
    expect(went).toEqual([1, 9]);
    expect(closed).toBe(1);
  });

  it('says when a run has no log, and when the server does not answer', () => {
    expect(show(of(step({ turn: null, actions: [], messages: [] }))).el.textContent).toContain('không ghi log');
    TestBed.resetTestingModule();
    expect(show(throwError(() => new Error('404'))).el.textContent).toContain('khởi động lại server');
  });
});
