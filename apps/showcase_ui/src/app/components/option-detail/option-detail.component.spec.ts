import { TestBed } from '@angular/core/testing';
import { OptionDetailComponent } from './option-detail.component';

describe('OptionDetailComponent', () => {
  const show = (detail: string): HTMLElement => {
    const fixture = TestBed.createComponent(OptionDetailComponent);
    fixture.componentRef.setInput('detail', detail);
    fixture.detectChanges();
    return fixture.nativeElement;
  };

  it('crosses out the old price only', () => {
    const el = show('37.050 · giá cũ 39.000 · 26 phút');
    expect(Array.from(el.querySelectorAll('s')).map((s) => s.textContent)).toEqual(['39.000']);
    expect(el.textContent?.replace(/\s+/g, ' ').trim()).toBe('37.050 · 39.000 · 26 phút');
  });

  it('leaves an ordinary detail as it is', () => {
    const el = show('+8.000, already selected');
    expect(el.querySelector('s')).toBeNull();
    expect(el.textContent?.trim()).toBe('+8.000, đang chọn sẵn');
  });
});
