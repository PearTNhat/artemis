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

/**
 * What the system did with a call of the AI (L-272): held it back, sent it to another target, or did something
 * else in its place. Written by `artemis/agents/flash/block_notice.py`.
 */
export interface SystemNotice {
  kind: 'blocked' | 'corrected' | 'taken_over' | 'scrolled' | 'no_change';
  label: string;
  reason: string;
}

const LABELS: Record<SystemNotice['kind'], string> = {
  blocked: 'Hệ thống chặn',
  corrected: 'Hệ thống sửa đích',
  taken_over: 'Hệ thống làm thay',
  scrolled: 'Hệ thống tự cuộn',
  no_change: 'Màn không đổi'
};

const REASONS_TO_SCROLL: Record<string, string> = {
  read_list: 'Cuộn để đọc thêm các mục trong danh sách trước khi hỏi bạn.',
  more_items: 'Cuộn để tìm thêm mục theo yêu cầu của bạn.',
  read_skipped: 'Cuộn ngược lại để đọc phần vừa bị lướt qua.',
  find_pick: 'Cuộn tới mục đã chọn.',
  find_box: 'Cuộn tới ô cần điền.',
  close_offer: 'Đóng bảng quảng cáo app tự hiện ra.'
};

const REASONS: Record<string, string> = {
  pending_form_selections: 'Còn lựa chọn của bạn chưa được chọn hoặc chưa xác nhận trên máy.',
  pending_form_extras: 'Ghi chú hoặc số lượng của bạn chưa được điền.',
  mis_aimed_tap: 'AI mô tả một mục nhưng lại trỏ vào mục khác.',
  unpicked_form_option: 'AI định chọn một lựa chọn mà bạn không chọn.',
  wrong_group_pick_tap: 'Lựa chọn này bạn chọn ở nhóm khác.',
  declined_option_tap: 'Bạn đã từ chối lựa chọn này.',
  unasked_comparable_item: 'Có nhiều mục giống nhau mà bạn chưa chọn, hoặc AI bấm khác mục bạn đã chọn.',
  unasked_add_tap: 'AI định thêm một món mà bạn chưa chọn.',
  unasked_form_tap: 'Form còn lựa chọn mà bạn chưa được hỏi.',
  goal_pick: 'AI bấm khác mục mà yêu cầu của bạn chỉ ra.',
  typing_behind_offer: 'Bảng quảng cáo đang che trang này nên chưa gõ chữ vào đó; phải đóng bảng trước.',
  offer_panel: 'Danh sách này nằm trong bảng quảng cáo app tự hiện ra, không phải thứ bạn yêu cầu, nên không chọn trong đó.',
  required_field_tap: 'Form còn mục bắt buộc chưa điền.',
  old_cart_tap: 'Giỏ hàng có món từ trước lần chạy này.',
  unsourced_text: 'AI định gõ nội dung mà bạn không cung cấp.',
  typing_target: 'AI định gõ chữ vào chỗ không phải ô nhập.',
  own_query_field_tap: 'AI bấm lại vào ô đã gõ xong.',
  query_drift_tap: 'Dòng AI bấm không khớp với chữ đã tìm.',
  system_permission_tap: 'Hộp thoại quyền của máy phải do bạn quyết định.',
  commitment_block: 'Nút này có thể đặt hàng, thanh toán hoặc xoá dữ liệu.',
  intermediate_commitment_stop: 'AI dừng trước khi tới bước cuối.',
  rule_check_tap: 'Thao tác này có thể trái với quy tắc của bạn.',
  target_moved: 'Màn hình đã đổi sau khi AI nhìn, nên không bấm theo màn cũ.',
  repeated_tap: 'AI bấm lặp lại mà màn hình không đổi.',
  dead_end_tap: 'Đường này đã đi rồi và phải quay lại.',
  under_bottom_bar: 'Mục này đang bị thanh dưới đáy che.',
  clipped_bottom_retap: 'Mục này đang bị thanh dưới đáy che.',
  tap_under_banner: 'Một thông báo đang che chỗ cần bấm.',
  nameless_card_tap: 'Tên món chưa hiện trên màn nên chưa biết đang bấm món nào.',
  only_readable_card: 'Các món khác chưa hiện tên nên chưa so sánh được.',
  unseen_target_tap: 'Mục AI muốn bấm chưa có trên màn.',
  disabled_or_edge_target: 'Mục này đang bị khoá hoặc nằm sát mép màn.'
};

/** Why this guard steps in, in plain words. */
export const guardReason = (guard: string): string => REASONS[guard] || UNKNOWN;

const CORRECTED = 'AI trỏ nhầm chỗ, hệ thống đã bấm đúng mục mà AI mô tả.';
const TAKEN_OVER = 'Hệ thống đã xử lý theo lựa chọn của bạn thay cho cú bấm này.';
const UNKNOWN = 'Hệ thống chưa cho thực hiện thao tác này.';

const VERBS: Record<string, string> = {
  click: 'bấm',
  long_press: 'nhấn giữ',
  click_sequence: 'bấm lần lượt',
  input_text: 'gõ chữ vào',
  swipe: 'vuốt trên'
};

function deed(part: any): string {
  const verb = VERBS[part?.action];
  const target = String(part?.target || '').trim();
  return verb && target ? `${verb} "${target}"` : '';
}

/** "AI định bấm X → hệ thống đã bấm Y"; empty for what was not recorded. */
function whatHappened(noted: any): string {
  const asked = deed(noted?.asked);
  const done = deed(noted?.done);
  const who = noted?.done?.by === 'user' ? 'bạn' : 'hệ thống';
  if (noted?.kind === 'taken_over' && who === 'hệ thống' && done && noted.done.picked_by === 'user') {
    return `Bạn đã chọn "${String(noted.done.target).trim()}", hệ thống mở giúp.` + (asked ? ` Trước đó AI định ${asked}.` : '');
  }
  if (asked && done) return `AI định ${asked} → ${who} đã ${done}.`;
  if (done) return `${who === 'bạn' ? 'Bạn' : 'Hệ thống'} đã ${done}.`;
  return asked ? `AI định ${asked}.` : '';
}

/** The notice of a step; runs recorded before L-272 carry the executor's guard on the action only. */
export function getSystemNotice(step: any): SystemNotice | null {
  const noted = step?.extra_metadata?.system_notice;
  const old = step?.action_taken?._executor_guard;
  if (noted?.kind === 'scrolled') {
    const why = REASONS_TO_SCROLL[noted.why];
    return why ? { kind: 'scrolled', label: LABELS.scrolled, reason: why } : null;
  }
  if (noted?.kind === 'no_change') {
    return { kind: 'no_change', label: LABELS.no_change, reason: 'Đã gửi thao tác, nhưng màn hình không có thay đổi nào nhìn thấy được.' };
  }
  const guard: string = noted?.guard || old?.guard || '';
  if (!guard) return null;
  const kind: SystemNotice['kind'] = noted?.kind in LABELS ? noted.kind : 'blocked';
  const known = whatHappened(noted);
  const why =
    kind === 'corrected' ? CORRECTED : kind === 'taken_over' && !(known && REASONS[guard]) ? TAKEN_OVER : REASONS[guard] || UNKNOWN;
  return { kind, label: LABELS[kind], reason: known ? `${known} ${why}` : why };
}

/** A refused "the task is done": a log trace, because no action was sent. */
export function isSystemBlockNote(tool: any): boolean {
  return tool?.type === 'log' && tool?.name === 'system_block';
}

export function getSystemBlockDetail(tool: any): string {
  return String(tool?.payload?.message || '');
}

/** The refused report in the user's words; the message itself is written for the model. */
export function getSystemBlockNotice(tool: any): SystemNotice {
  const message = getSystemBlockDetail(tool);
  const tapped = message.match(/the user chose to go on, so the system tapped (?:\[\d+\] )?'(.+?)' for you/);
  if (tapped) {
    return {
      kind: 'taken_over',
      label: LABELS.taken_over,
      reason: `Chưa tới điểm dừng. Bạn đã chọn "Đi tiếp", nên hệ thống bấm "${tapped[1]}" giúp và AI làm tiếp.`
    };
  }
  const reason = message.startsWith('Report not accepted yet: this page had more content below')
    ? 'Trang còn phần bên dưới mà AI chưa xem. Hệ thống đã cuộn xuống để AI xem nốt rồi mới báo xong.'
    : message.includes("the user's form choices are not all applied yet")
      ? 'Còn lựa chọn của bạn chưa được chọn trên máy.'
      : 'Hệ thống chưa chấp nhận lời báo xong, AI phải kiểm tra hoặc làm tiếp.';
  return { kind: 'blocked', label: LABELS.blocked, reason };
}
