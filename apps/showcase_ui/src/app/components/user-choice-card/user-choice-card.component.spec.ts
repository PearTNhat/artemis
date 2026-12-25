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
    expect(submitBtn.disabled).toBeFalse(); // an empty form can be sent; the server names the groups it needs
    expect(submitBtn.textContent).toContain('không chọn mục nào');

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

  it('sends an empty form_options answer but never an empty pick', () => {
    const agentSpy = { answerChoice: jasmine.createSpy('answerChoice').and.returnValue(of({ ok: true })) };
    TestBed.resetTestingModule();
    TestBed.configureTestingModule({
      imports: [HostComponent],
      providers: [{ provide: AgentService, useValue: agentSpy }]
    });
    const fixture = TestBed.createComponent(HostComponent);
    const base = { session_id: 's', question: 'q', multi_select: true, options: [{ id: '1', label: 'Jelly' }] };
    fixture.componentInstance.choice.set({ ...base, choice_id: 'c1', kind: 'pick_item' } as any);
    fixture.detectChanges();
    const card = fixture.debugElement.children[0].componentInstance as UserChoiceCardComponent;
    expect(card.canSubmit()).toBeFalse();
    fixture.componentInstance.choice.set({ ...base, choice_id: 'c2', kind: 'form_options' } as any);
    fixture.detectChanges();
    card.submit();
    expect(agentSpy.answerChoice).toHaveBeenCalledWith(
      { session_id: 's', choice_id: 'c2', type: 'options', option_ids: [] },
      'Không chọn mục nào'
    );
  });

  it('shows the note box and stepper only when offered and sends what the user changed', () => {
    const agentSpy = TestBed.inject(AgentService) as any;
    spyOn(agentSpy, 'answerChoice').and.returnValue(of({ ok: true }));
    const fixture = TestBed.createComponent(HostComponent);
    const base: any = {
      choice_id: 'c_x1', session_id: 's', kind: 'form_options', question: '?', multi_select: true,
      options: [{ id: '1', label: 'A', group: 'G' }],
      groups: [{ id: 'g1', title: 'G', multi_select: false, option_ids: ['1'] }]
    };
    fixture.componentInstance.choice.set(base);
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.uc-extras')).toBeNull();

    fixture.componentInstance.choice.set({
      ...base, choice_id: 'c_x2',
      extras: { note: { title: 'Thêm lưu ý cho quán', hint: 'h' }, quantity: { value: 1 } }
    });
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('input.uc-qty').value).toBe('1');
    const card = fixture.debugElement.children[0].componentInstance as UserChoiceCardComponent;
    card.selectGroupRadio('g1', '1');
    card.setQuantity('5'); // typed
    card.setQuantity('abc'); // ignored
    expect(card.quantity()).toBe(5);
    card.changeQuantity(-3);
    card.noteText = ' ít đá ';
    card.submit();
    expect(agentSpy.answerChoice).toHaveBeenCalledWith(
      { session_id: 's', choice_id: 'c_x2', type: 'options', option_ids: ['1'], quantity: 2, note: 'ít đá' },
      'G -> 1. A; Số lượng -> 2; Ghi chú -> "ít đá"'
    );
  });

  it('tells what the note box holds and keeps it when the user types nothing', () => {
    const agentSpy = TestBed.inject(AgentService) as any;
    spyOn(agentSpy, 'answerChoice').and.returnValue(of({ ok: true }));
    const fixture = TestBed.createComponent(HostComponent);
    fixture.componentInstance.choice.set({
      choice_id: 'c_n', session_id: 's', kind: 'form_options', question: '?', multi_select: true,
      options: [{ id: '1', label: 'A', group: 'G' }],
      groups: [{ id: 'g1', title: 'G', multi_select: false, option_ids: ['1'] }],
      extras: { note: { title: 'Lưu ý', value: 'ít đá' } }
    } as any);
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.uc-note-now').textContent).toContain('ít đá');
    const card = fixture.debugElement.children[0].componentInstance as UserChoiceCardComponent;
    card.selectGroupRadio('g1', '1');
    card.submit();
    expect(agentSpy.answerChoice.calls.mostRecent().args[0].note).toBeUndefined();
  });

  describe('a text box and the switch that leaves it out', () => {
    const open = (required = true) => {
      const fixture = TestBed.createComponent(HostComponent);
      fixture.componentInstance.choice.set({
        choice_id: 'c_box', session_id: 'sess-1', kind: 'form_options', question: '?', multi_select: true,
        options: [
          { id: '1', label: 'Không áp dụng', group: 'Thông tin khác' },
          { id: '2', label: 'Ở sảnh', group: 'Giao' },
          { id: '3', label: 'Khác', group: 'Giao' }
        ],
        groups: [
          { id: 'g1', title: 'Thông tin khác', rule: 'x', required, multi_select: true, option_ids: ['1'] },
          { id: 'g2', title: 'Giao', rule: 'required', required, multi_select: false, option_ids: ['2', '3'] }
        ],
        extras: { fields: [
          { id: 'f1', label: 'Thông tin khác', required, or_option: '1' },
          { id: 'f2', label: 'Tên', required: false }
        ] },
        required_answers: required ? [
          { label: 'Thông tin khác', option_ids: ['1'], field_ids: ['f1'] },
          { label: 'Giao', option_ids: ['2', '3'], field_ids: [] }
        ] : [{ label: 'Tên', option_ids: [], field_ids: ['f2'], may_stay_empty: true }]
      } as PendingChoice);
      fixture.detectChanges();
      const comp = fixture.debugElement.children[0].componentInstance as UserChoiceCardComponent;
      const sent = spyOn(TestBed.inject(AgentService), 'answerChoice').and.returnValue(of({ ok: true }) as any);
      return { fixture, comp, sent };
    };

    it('stand together in one group, the other boxes below', () => {
      const { fixture } = open();
      const groups = fixture.nativeElement.querySelectorAll('.uc-group-box');
      expect(groups[0].querySelector('.uc-group-options').firstElementChild.querySelector('textarea')).toBeTruthy();
      expect(groups[0].querySelector('.uc-group-title').textContent).toContain('Thông tin khác *');
      expect(groups[2].querySelectorAll('textarea').length).toBe(1);
      expect(groups[2].textContent).toContain('Tên');
      expect(groups[1].textContent).not.toContain('required');
    });

    it('locks the box while the switch is chosen and sends no text for it', async () => {
      const { fixture, comp, sent } = open();
      comp.setFieldText('f1', 'tầng 3');
      comp.toggleGroupItem('g1', '1', null);
      comp.selectGroupRadio('g2', '3');
      comp.setFieldText('f2', 'An');
      fixture.detectChanges();
      await Promise.resolve();
      fixture.detectChanges();
      expect(fixture.nativeElement.querySelector('.uc-group-options textarea').disabled).toBeTrue();
      comp.submit();
      expect(sent.calls.mostRecent().args[0].option_ids).toEqual(['1', '3']);
      expect(sent.calls.mostRecent().args[0].field_values).toEqual([{ id: 'f2', text: 'An' }]);
    });

    it('names what is still open before anything is sent', () => {
      const { comp, sent } = open();
      comp.selectGroupRadio('g2', '2');
      comp.submit();
      expect(comp.errorMsg()).toContain("nhập chữ hoặc chọn 'Không áp dụng'");
      comp.clearGroup('g2');
      comp.setFieldText('f1', 'tầng 3');
      comp.submit();
      expect(comp.errorMsg()).toContain("'Giao'");
      expect(sent).not.toHaveBeenCalled();
      comp.selectGroupRadio('g2', '2');
      comp.submit();
      expect(sent.calls.mostRecent().args[0].field_values).toEqual([{ id: 'f1', text: 'tầng 3' }]);
    });

    it('says once that a required box of its own is empty, then sends', () => {
      const { comp, sent } = open(false);
      comp.submit();
      expect(comp.errorMsg()).toContain("'Tên'");
      expect(sent).not.toHaveBeenCalled();
      comp.submit();
      expect(sent).toHaveBeenCalled();
    });

    it('counts the picks of a group that takes several', () => {
      const { comp } = open();
      const group = { id: 'g1', multi_select: true, max_select: 6 };
      expect(comp.pickedCount(group)).toBe('Đã chọn 0/6');
      comp.toggleGroupItem('g1', '1', 6);
      expect(comp.pickedCount(group)).toBe('Đã chọn 1/6');
      expect(comp.pickedCount({ ...group, max_select: null })).toBe('');
    });
  });

  describe('a group that takes one', () => {
    it('says that a second pick replaced the first, not on the first pick', () => {
      const fixture = TestBed.createComponent(HostComponent);
      fixture.componentInstance.choice.set({
        choice_id: 'one', question: 'Chọn đá', kind: 'form_options', allow_custom: true,
        options: [{ id: '1', label: 'Đá riêng', group: 'Đá' }, { id: '2', label: 'Ít đá', group: 'Đá' }],
        groups: [{ id: 'g1', title: 'Đá', rule: 'Tối đa 1', multi_select: false, option_ids: ['1', '2'] }]
      } as PendingChoice);
      fixture.detectChanges();
      const comp = fixture.debugElement.children[0].componentInstance as UserChoiceCardComponent;
      const hint = () => fixture.nativeElement.querySelector('.uc-group-replaced');
      comp.selectGroupRadio('g1', '1');
      fixture.detectChanges();
      expect(hint()).toBeNull();
      comp.selectGroupRadio('g1', '2');
      fixture.detectChanges();
      expect(hint().textContent).toContain('chỉ chọn được 1');
      comp.clearGroup('g1');
      fixture.detectChanges();
      expect(hint()).toBeNull();
    });
  });

  describe('options the app has already chosen', () => {
    const card = (): PendingChoice => ({
      choice_id: 'c_pre',
      session_id: 'sess-1',
      kind: 'form_options',
      question: '?',
      options: [
        { id: '1', label: 'Cay', group: 'Gà' },
        { id: '2', label: 'Không cay', group: 'Gà' },
        { id: '3', label: 'Pepsi', group: 'Nước', detail: 'already selected', selected: true },
        { id: '4', label: 'Lipton', group: 'Nước' },
        { id: '5', label: 'Tương ớt', group: 'Thêm', detail: '+2.000, already selected', selected: true },
        { id: '6', label: 'Tương cà', group: 'Thêm' }
      ],
      groups: [
        { id: 'g1', title: 'Gà', rule: 'Chọn 1', multi_select: false, option_ids: ['1', '2'] },
        { id: 'g2', title: 'Nước', rule: '', multi_select: false, option_ids: ['3', '4'] },
        { id: 'g3', title: 'Thêm', rule: '', multi_select: true, option_ids: ['5', '6'] }
      ]
    } as PendingChoice);

    const open = () => {
      const fixture = TestBed.createComponent(HostComponent);
      fixture.componentInstance.choice.set(card());
      fixture.detectChanges();
      const comp = fixture.debugElement.children[0].componentInstance as UserChoiceCardComponent;
      const sent = spyOn(TestBed.inject(AgentService), 'answerChoice').and.returnValue(of({ ok: true }) as any);
      return { fixture, comp, sent };
    };

    it('shows them ticked and sends them along with a new pick', () => {
      const { fixture, comp, sent } = open();
      const inputs = Array.from(fixture.nativeElement.querySelectorAll('.uc-group-options input')) as HTMLInputElement[];
      expect(inputs.map((i) => i.checked)).toEqual([false, false, true, false, true, false]);
      expect(fixture.nativeElement.textContent).toContain('đang chọn sẵn');
      expect(fixture.nativeElement.textContent).not.toContain('already selected');
      comp.selectGroupRadio('g1', '2');
      comp.submit();
      expect(sent.calls.mostRecent().args[0].option_ids).toEqual(['2', '3', '5']);
      expect(sent.calls.mostRecent().args[0].unselected_ids).toBeUndefined();
    });

    it('says which one the user unticked, not a choose-one option that was replaced', () => {
      const { comp, sent } = open();
      comp.selectGroupRadio('g2', '4');
      comp.toggleGroupItem('g3', '5', null);
      comp.submit();
      expect(sent.calls.mostRecent().args[0].option_ids).toEqual(['4']);
      expect(sent.calls.mostRecent().args[0].unselected_ids).toEqual(['5']);
    });
  });
});
