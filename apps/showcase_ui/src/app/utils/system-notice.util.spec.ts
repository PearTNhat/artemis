import { consolidateLogsToBlocks } from './stream-aggregator.util';
import { getSystemBlockNotice, getSystemNotice, isSystemBlockNote } from './system-notice.util';

describe('system notice', () => {
  it('names a held back tap in plain words', () => {
    const notice = getSystemNotice({ extra_metadata: { system_notice: { kind: 'blocked', guard: 'unsourced_text' } } });
    expect(notice?.label).toBe('Hệ thống chặn');
    expect(notice?.reason).toContain('không cung cấp');
  });

  it('tells a corrected tap from a blocked one', () => {
    const notice = getSystemNotice({ extra_metadata: { system_notice: { kind: 'corrected', guard: 'mis_aimed_tap' } } });
    expect(notice?.kind).toBe('corrected');
    expect(notice?.reason).toContain('đã bấm đúng');
  });

  it('says what the AI wanted and what the system tapped instead', () => {
    const taken = {
      kind: 'taken_over',
      guard: 'unasked_comparable_item',
      asked: { action: 'click', target: 'Trà sữa A' },
      done: { action: 'click', target: 'Trà sữa B', by: 'system' }
    };
    const reason = (n: any) => getSystemNotice({ extra_metadata: { system_notice: n } })?.reason;
    expect(reason(taken)).toContain('AI định bấm "Trà sữa A" → hệ thống đã bấm "Trà sữa B".');
    expect(reason(taken)).not.toContain('đã chọn "');
    expect(reason({ ...taken, done: { ...taken.done, by: 'user' } })).toContain('bạn đã bấm "Trà sữa B"');
    expect(reason({ kind: 'corrected', guard: 'mis_aimed_tap', asked: { action: 'click', target: '' }, done: taken.done })).toContain(
      'Hệ thống đã bấm "Trà sữa B".'
    );
    expect(reason({ kind: 'blocked', guard: 'old_cart_tap', asked: taken.asked })).toContain('AI định bấm "Trà sữa A".');
  });

  it('keeps the general sentence for a run without that data', () => {
    const notice = getSystemNotice({ extra_metadata: { system_notice: { kind: 'taken_over', guard: 'unasked_comparable_item' } } });
    expect(notice?.reason).toBe('Hệ thống đã xử lý theo lựa chọn của bạn thay cho cú bấm này.');
  });

  it('says that an action changed nothing', () => {
    const notice = getSystemNotice({ extra_metadata: { system_notice: { kind: 'no_change' } } });
    expect(notice?.label).toBe('Màn không đổi');
    expect(notice?.reason).toContain('không có thay đổi');
  });

  it('says why the system scrolled', () => {
    const scroll = (why?: string) => getSystemNotice({ extra_metadata: { system_notice: { kind: 'scrolled', why } } });
    expect(scroll('read_list')?.reason).toContain('danh sách');
    expect(scroll('close_offer')?.reason).toContain('quảng cáo');
    expect(scroll()).toBeNull();
    expect(getSystemNotice({ extra_metadata: { internal_phase: 'system_scroll' } })).toBeNull();
  });

  it('reads runs recorded before the notice existed, and a guard it does not know', () => {
    expect(getSystemNotice({ action_taken: { _executor_guard: { guard: 'target_moved' } } })?.kind).toBe('blocked');
    expect(getSystemNotice({ extra_metadata: { system_notice: { kind: 'blocked', guard: 'new_one' } } })?.reason).toBeTruthy();
  });

  it('says nothing about an ordinary step or a device error', () => {
    expect(getSystemNotice({ extra_metadata: {}, last_execution_result: { status: 'failed' } })).toBeNull();
    expect(getSystemNotice(undefined)).toBeNull();
  });

  it('says who chose an item the system opened', () => {
    const notice = (who: any) => getSystemNotice({ extra_metadata: { system_notice: {
      kind: 'taken_over', guard: 'unasked_add_tap', asked: { action: 'click', target: 'nút thêm món' },
      done: { action: 'click', target: 'Món A', ...who } } } });
    expect(notice({ by: 'system', picked_by: 'user' })?.reason).toContain('Bạn đã chọn "Món A", hệ thống mở giúp.');
    expect(notice({ by: 'system' })?.reason).not.toContain('Bạn đã chọn');
    expect(notice({ by: 'user', picked_by: 'user' })?.reason).toContain('bạn đã bấm "Món A"');
  });

  it('explains a refused report in the words of the user', () => {
    const notice = (message: string) => getSystemBlockNotice({ payload: { message } });
    const goOn = notice("Not finished yet: the user chose to go on, so the system tapped [21] 'Xác nhận' for you. Look at the new screen");
    expect(goOn.kind).toBe('taken_over');
    expect(goOn.reason).toContain('hệ thống bấm "Xác nhận" giúp');
    expect(notice('Report not accepted yet: this page had more content below. The system').reason).toContain('cuộn xuống');
    expect(notice('Something new').kind).toBe('blocked');
  });

  it('keeps a refused report in the timeline and still drops ordinary logs', () => {
    const log = (name: string, id: string) => ({
      type: 'trace_recorded',
      timestamp: '2026-12-23T03:57:26.000Z',
      data: { trace_id: id, step_id: 's1', type: 'log', name, payload: { message: 'Completion not accepted yet' } }
    });
    const blocks = consolidateLogsToBlocks([log('system_block', 'a'), log('artemis.runtime', 'b')]);
    expect(blocks.length).toBe(1);
    expect(blocks[0].data.generic_tools.map((t: any) => t.trace_id)).toEqual(['a']);
    expect(isSystemBlockNote(blocks[0].data.generic_tools[0])).toBeTrue();
  });
});
