import { Component, computed, input } from '@angular/core';

const OLD_PRICE = 'giá cũ ';

/** The facts beside an option's name; a price that no longer holds is crossed out, as on the phone. */
@Component({
  selector: 'app-option-detail',
  standalone: true,
  template: `@for (part of parts(); track $index) {{{ $first ? '' : ' · ' }}@if (part.old) {<s title="Giá cũ">{{ part.text }}</s>} @else {{{ part.text }}}}`
})
export class OptionDetailComponent {
  public readonly detail = input<string>('');

  public readonly parts = computed(() =>
    this.detail()
      .replace('already selected', 'đang chọn sẵn')
      .split(' · ')
      .map((text) => ({ old: text.startsWith(OLD_PRICE), text: text.startsWith(OLD_PRICE) ? text.slice(OLD_PRICE.length) : text }))
  );
}
