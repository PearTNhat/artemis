import { collectStepNotes } from './step-notes.util';

describe('collectStepNotes', () => {
  const note = (text: string, extra: any = {}) => ({ data: { operator_raw_thinking: text, ...extra } });

  it('lists the notes of the AI in step order and says when the system held the step back', () => {
    const blocked = { extra_metadata: { system_notice: { kind: 'blocked', guard: 'mis_aimed_tap' } } };
    const notes = collectStepNotes([
      { step: 5, blocks: [note(' Chọn mục Đồ ăn ')] },
      { step: 6, blocks: [note('Chọn quán', blocked)] },
      { step: 7, blocks: [note('Cuộn', { last_execution_result: { status: 'failed' } })] }
    ]);
    expect(notes).toEqual([
      { step: 5, text: 'Chọn mục Đồ ăn', outcome: '' },
      { step: 6, text: 'Chọn quán', outcome: 'Hệ thống chặn' },
      { step: 7, text: 'Cuộn', outcome: 'Thao tác lỗi' }
    ]);
  });

  it('leaves out steps without a note, lines of the system and work before the first step', () => {
    expect(collectStepNotes([
      { step: 11, blocks: [note(''), { data: undefined }] },
      { step: 37, blocks: [note('[system] Checking for unseen content')] },
      { step: null, blocks: [note('startup')] }
    ])).toEqual([]);
  });
});
