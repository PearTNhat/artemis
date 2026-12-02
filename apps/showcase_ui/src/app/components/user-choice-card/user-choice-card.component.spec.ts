import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';

import { AgentService, PendingChoice } from '../../services/agent.service';
import { UserChoiceCardComponent } from './user-choice-card.component';

@Component({
  standalone: true,
  imports: [UserChoiceCardComponent],
  template: `<app-user-choice-card [choice]="choice()"></app-user-choice-card>`
})
class HostComponent {
  choice = signal<PendingChoice | null>(null);
}

describe('UserChoiceCardComponent', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [HostComponent],
      providers: [
        {
          provide: AgentService,
          useValue: {
            answerChoice: () => of({ ok: true })
          }
        }
      ]
    }).compileComponents();
  });

  it('recomputes options, screenshot, and system labels when choice changes across prompts', () => {
    const fixture = TestBed.createComponent(HostComponent);
    const host = fixture.componentInstance;

    // 1. First prompt: confirm_rules
    host.choice.set({
      choice_id: 'c_rules',
      session_id: 'sess-1',
      kind: 'confirm_rules',
      question: 'Mình hiểu yêu cầu của bạn như sau — đúng chưa?',
      options: [
        { id: '1', label: 'Đúng, bắt đầu chạy' },
        { id: 'custom', label: 'Sửa lại (ghi điều cần thêm / bỏ / đổi)…', kind: 'custom' }
      ]
    });
    fixture.detectChanges();

    let labels = Array.from(fixture.nativeElement.querySelectorAll('.uc-opt-label')).map(
      (el: any) => el.textContent.trim()
    );
    expect(labels).toContain('1. Đúng, bắt đầu chạy');
    expect(labels.some((t: string) => t.includes('Sửa lại'))).toBeTrue();
    expect(fixture.nativeElement.querySelector('img.uc-thumb')).toBeNull();

    // 2. Prompt resolved -> null
    host.choice.set(null);
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.user-choice-card')).toBeNull();

    // 3. Second prompt: form_options with 6 items and screenshot
    host.choice.set({
      choice_id: 'c_form',
      session_id: 'sess-1',
      kind: 'form_options',
      question: 'Bạn muốn chọn mức đường và đá nào cho ly trà sữa của mình?',
      reason: 'Chọn đường và đá',
      multi_select: true,
      screenshot_path: 'screen.png',
      options: [
        { id: '1', label: '100 % Ngọt' },
        { id: '2', label: '50% Ngọt' },
        { id: '3', label: 'Đá Bình Thường' },
        { id: '4', label: 'Ít Đá' },
        { id: '5', label: 'Đá Riêng' },
        { id: '6', label: 'Không Đá' },
        { id: 'auto', label: 'Để AI tự chọn', kind: 'auto' },
        { id: 'custom', label: 'Yêu cầu khác…', kind: 'custom' },
        { id: 'manual', label: 'Tôi tự thao tác trên điện thoại', kind: 'manual' }
      ]
    });
    fixture.detectChanges();

    labels = Array.from(fixture.nativeElement.querySelectorAll('.uc-opt-label')).map(
      (el: any) => el.textContent.trim()
    );
    expect(labels).toContain('1. 100 % Ngọt');
    expect(labels).toContain('2. 50% Ngọt');
    expect(labels).toContain('6. Không Đá');
    expect(labels.some((t: string) => t.includes('Đúng, bắt đầu chạy'))).toBeFalse();
    expect(labels.some((t: string) => t.includes('Yêu cầu khác'))).toBeTrue();
    expect(fixture.nativeElement.querySelector('img.uc-thumb')?.getAttribute('src')).toContain(
      '/api/tasks/sess-1/choice/screenshot?c=c_form'
    );
  });

  it('renders grouped form_options with verbatim rules, enforces radio/max caps, and allows leaving a group unselected', () => {
    const agentSpy = {
      answerChoice: jasmine.createSpy('answerChoice').and.returnValue(of({ ok: true }))
    };
    TestBed.resetTestingModule();
    TestBed.configureTestingModule({
      imports: [HostComponent],
      providers: [{ provide: AgentService, useValue: agentSpy }]
    });

    const fixture = TestBed.createComponent(HostComponent);
    const host = fixture.componentInstance;

    host.choice.set({
      choice_id: 'c_grouped',
      session_id: 'sess-2',
      kind: 'form_options',
      question: 'Chọn mức đá và topping',
      multi_select: true,
      groups: [
        { id: 'g1', title: 'Mức Đá', rule: 'Pick 1', multi_select: false, max_select: 1, option_ids: ['1', '2'] },
        { id: 'g2', title: 'Topping', rule: 'Optional, max 2', multi_select: true, max_select: 2, option_ids: ['3', '4', '5'] }
      ],
      options: [
        { id: '1', label: 'Đá vừa', group: 'Mức Đá', group_rule: 'Pick 1' },
        { id: '2', label: 'Đá ít', group: 'Mức Đá', group_rule: 'Pick 1' },
        { id: '3', label: 'Bánh flan', detail: '+8.000', group: 'Topping', group_rule: 'Optional, max 2' },
        { id: '4', label: 'Trân châu 3Q', detail: '+7.000', group: 'Topping', group_rule: 'Optional, max 2' },
        { id: '5', label: 'Thạch dừa', detail: '+5.000', group: 'Topping', group_rule: 'Optional, max 2' },
        { id: 'auto', label: 'Để AI tự chọn', kind: 'auto' },
        { id: 'custom', label: 'Yêu cầu khác…', kind: 'custom' }
      ]
    });
    fixture.detectChanges();

    const titles = Array.from(fixture.nativeElement.querySelectorAll('.uc-group-title')).map((el: any) =>
      el.textContent.trim()
    );
    const rules = Array.from(fixture.nativeElement.querySelectorAll('.uc-group-rule')).map((el: any) =>
      el.textContent.trim()
    );
    expect(titles).toEqual(['Mức Đá', 'Topping']);
    expect(rules).toEqual(['Pick 1', 'Optional, max 2']);

    const submitBtn: HTMLButtonElement = fixture.nativeElement.querySelector('.uc-btn-primary');
    expect(submitBtn.disabled).toBeTrue(); // Nothing pre-selected

    // Select radio option '1' in Mức Đá and leave Topping completely blank -> valid submit
    const card = fixture.debugElement.children[0].componentInstance as UserChoiceCardComponent;
    card.selectGroupRadio('g1', '1');
    fixture.detectChanges();
    expect(submitBtn.disabled).toBeFalse();

    // Try picking 3 toppings when max_select=2 -> blocked on 3rd
    card.toggleGroupItem('g2', '3', 2);
    card.toggleGroupItem('g2', '4', 2);
    card.toggleGroupItem('g2', '5', 2);
    fixture.detectChanges();
    expect(card.errorMsg()).toContain('tối đa 2');

    card.submit();
    expect(agentSpy.answerChoice).toHaveBeenCalledWith(
      { session_id: 'sess-2', choice_id: 'c_grouped', type: 'options', option_ids: ['1', '3', '4'] },
      'Mức Đá -> 1. Đá vừa; Topping -> 3. Bánh flan, 4. Trân châu 3Q'
    );
  });
});
