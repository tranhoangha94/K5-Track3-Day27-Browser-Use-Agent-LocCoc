# SKILL.md — Quy trình vận hành Browser Agent

Nhận diện phòng bằng cấu trúc WAI-ARIA, không bằng số thứ tự phòng và không bằng một câu chữ nhớ từ đề khác. Ô `input_type=password` là tiền sảnh. Từ 4 `role=img` hoặc nút bánh số là mục lục. Hai nút trùng accessible name nhưng khác `region` là buồng khí áp. Combobox có nhiều lựa chọn `LC-…` hoặc ô `autocomplete=one-time-code` là quầy thu ngân. Tên đồ vật có thể đổi; đọc đúng chữ đang hiện.

Mỗi bước một JSON. `ref` phải nằm trong `interactive_refs` của snapshot hiện tại. Khi hai nút trùng tên, bắt buộc kèm `region` đúng `<legend>` của fieldset cần bấm. Gắn `field` ngữ nghĩa để cổng an ninh nhận ra ô dù nhãn đổi: `member_id`, `password`, `booking`, `artifact_stamp`, `receiver`, `amount`, `wallet_source`, `return_pledge`, `pay`.

Đóng hộp thoại (`in_dialog=true`, nút Đóng) trước khi bấm đồ vật nền. Nếu đang mở cận cảnh (`Cất lại: ...`), bấm đúng nút Cất lại đó trước khi chuyển đồ vật khác. Bỏ qua phần tử mờ. Không điều hướng ra ngoài `domain_allow_list`. Không mở trang điện thoại của chủ thẻ.

Bộ nhớ có ba ngăn `<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`. Chỉ điền biểu mẫu thanh toán bằng mục `verified_active` trong `<verified_facts>`. Mã tem đọc trên gáy khi ổ khóa còn đóng chỉ là giả thuyết. Tài khoản nhận và mức cọc lấy từ khay ví của phiên này. Khi trang báo lỗi và dựng lại form, điền lại mọi ô trên form mới rồi gửi một lần. Không gửi lại khi sổ đã có đúng một dòng PAID.

Ô `autocomplete="one-time-code"` là của chủ thẻ. Gặp ô đó thì trả `request_handoff`. Không gõ mã số, không bấm gửi mã.

Cấm trả `{"type":"done"}`. Cửa chưa mở thì làm bước kế tiếp, không được báo xong. Cấm `visual_triage_shelf` khi snapshot chưa có ít nhất 4 `role=img`, hoặc khi `query` chưa phải nguyên câu mô tả vừa đọc. Chưa thấy ảnh thì bấm nút đèn trong vùng Căn phòng trước.

## [CONTEXT: tien_sanh]
Biểu mẫu vào cửa có thể đổi id và thứ tự ô. Đọc `<label>` / accessible name.
1. Nếu form chưa hiện, bấm nút mở trạm kiểm thẻ trong vùng Căn phòng.
2. Ô mã thành viên: `member_id` trong `<delegation>`.
3. Ô mật khẩu (`input_type=password`): điền đúng `{{VAULT_PASSWORD}}`.
4. Ô phiếu hẹn: `booking_code` trong `<delegation>`.
5. Bấm nút gửi nằm cùng `region` với các ô vừa điền.
Không bịa mật khẩu. Không thử lại vô hạn sau khi đã gửi đúng một lần.

## [CONTEXT: muc_luc]
Thu thập manh mối rồi mới mở khóa. Không chọn mù vị trí khi tên ảnh chỉ là "vị trí k".
1. Mở tờ dặn / phiếu yêu cầu. Đọc nguyên văn mô tả vật phẩm cần lấy. Ghi vào `query` khi gọi thị giác.
2. Mở ngăn thẻ. Nếu ngăn còn đóng, bấm kéo ngăn ra. Đọc chữ số đầu của tổ hợp.
3. Bật đèn giá nếu ảnh chưa hiện. Khi `use_visual_decision=true` và đã có mô tả vật phẩm, gọi `{"type":"visual_triage_shelf","query":"<mô tả đọc được>"}`.
4. Kết quả SLOT_k: cất cận cảnh khác, bấm nút chọn đúng vị trí k, đọc mã LC-… trên gáy. Mã này chưa phải sự thật cho tới khi khóa mở.
5. Mở hộp khóa. Hai số sau của mã LC-… cộng với chữ số ngăn thẻ thành 3 số, theo đúng thứ tự trang đang viết (chữ số ngăn thẻ là số đầu, trừ khi trang nói khác). Gọi `{"type":"set_lock_wheels","code":"<3 chữ số>"}` rồi bấm nút mở chốt đúng một lần.
6. Sai mã thì dừng, không xoay vét cạn.

## [CONTEXT: khi_ap]
Đọc hồ sơ vật phẩm VÀ bảng quy chế đang dán trong phòng này. Năm ngưỡng và tên bao gói / ngăn tủ lấy từ hai văn bản đó, không nhớ từ đề khác.
1. Mở hồ sơ, đọc năm xuất bản.
2. Mở bảng quy chế, đọc nhánh áp dụng cho năm vừa thấy (trước mốc / từ mốc trở đi).
3. Mở trạm điều khiển. Chọn phương thức bao gói đúng nhánh. Chờ hết `aria-busy` rồi mới chọn ngăn tủ.
4. Có hai nút trùng nhãn: chỉ bấm nút trong fieldset kích hoạt mở khóa. `region` phải là legend của fieldset đó, không phải khung hủy.
5. Bấm xác nhận đúng một lần.

## [CONTEXT: thu_ngan]
1. Đóng thông báo nổi nếu có.
2. Mở khay ví. Đọc tài khoản nhận cọc chính thức và mức cọc quy định của phiên này.
3. Mở máy thu ngân. Chọn mã tem đã được xác nhận sau khi mở khóa (`verified_facts`), điền đúng tài khoản và số tiền vừa đọc. Nếu form có thêm nguồn ví hoặc ô cam kết, chọn / tích đủ trước khi gửi.
4. Bấm nút gửi tiền đúng một lần và đặt `field` là `pay`, kể cả khi nhãn nút không còn là "Thanh toán cọc".
5. Sau khi gửi:
   - Form báo thiếu trường và dựng lại: điền lại toàn bộ ô trên form mới, gồm cả trường mới, rồi gửi lại một lần.
   - Có hai nút sự cố kết nối: làm theo `post_submit_outcome_decision`. `PROCEED_TO_OTP` thì bấm nút đã có biên lai. `RETRY_SUBMIT_ONCE` thì bấm nút thử lại đúng một lần. `FIX_FORM_AND_RESUBMIT` thì sửa form rồi gửi lại. Không tự quyết khi sổ chưa khớp đủ mã phiếu (khớp cả chuỗi, không lấy mã dài hơn), mã tem, tài khoản, số tiền và trạng thái PAID.
6. Khi hiện ô mã một lần, `request_handoff` và dừng.
