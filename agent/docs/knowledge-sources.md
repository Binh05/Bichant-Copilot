# Tập kiến thức cho lời khuyên

Mọi lời khuyên Giờ Vàng đưa cho người dùng đều lấy từ `src/giovang_agent/knowledge.py`. Mỗi mục có mã (ví dụ
`K-06`), câu khuyên và nguồn.

- **Kế hoạch:** model chỉ CHỌN mục nào áp dụng cho vụ (theo dữ kiện và lời kể) và mức gấp. Câu chữ và nguồn do code
  lấy từ mục. Mã lạ, hoặc mục không dành cho kế hoạch, bị bỏ. Mục dài có câu ngắn riêng cho kế hoạch
  (`PLAN_TEXT`, tối đa 35 chữ, cùng ý và cùng nguồn) để mỗi việc trên màn hình chỉ vài câu.
- **Kiểm tra tin nhắn:** model đánh giá mức rủi ro và chọn mã thẻ (`advice_ids`). Code lấy câu khuyên và nguồn từ
  cùng thẻ, sau khi đối chiếu với kết quả phân loại. Khi chỉ chạy luật và không khớp mẫu, kết quả nói rõ giới hạn.
- **Hướng dẫn "chuyển nhầm":** dùng câu cố định theo từng phía gửi hoặc nhận. Khi chưa rõ vai, hiện cả hai hướng dẫn có điều kiện.
- `PlanItem.sources` và `ScamVerdict.sources` mang nguồn để C hiện "Nguồn: ..." kèm link.

Không có số điện thoại nào trong tập. Các bài khuyên liên hệ "kênh chính thức" của ngân hàng; câu chỉ chỗ tìm số
("số tổng đài in trên thẻ hoặc trong ứng dụng ngân hàng") là của Giờ Vàng, vì kẻ lừa từng dùng số dạng 1900 giả
tổng đài.

## Trạng thái kiểm nguồn

Nguồn: bản nháp `momo/drafts/knowledge.md` (01/12/2026) và 17 link nhóm tìm thêm ngày 02/12/2026.

Ngày 02/12/2026, ba agent kiểm độc lập mở lại 15 bài và đối chiếu 85 câu hiện cho người dùng với đúng bài mà câu đó
ghi làm nguồn. Các câu được kiểm gồm thẻ kiến thức, tiêu đề và nội dung việc, hướng dẫn "chuyển nhầm", lời khuyên dự
phòng và màn đầu. Phần nào không bài nào trong các nguồn ghi nói thì đã được viết lại theo chữ của bài hoặc bỏ đi
(danh sách ở dưới). Một agent khác kiểm lại 53 câu đã sửa: 48 câu đủ nguồn. 5 câu còn một phần bài không nói, và
phần đó đã được bỏ.

| Mục | Nội dung | Nguồn | Dùng ở |
|---|---|---|---|
| K-01 | Đã lỡ chuyển tiền, đọc OTP, cài ứng dụng lạ: báo ngay ngân hàng qua kênh chính thức, nói rõ thủ đoạn, thời điểm, giao dịch lạ | Ngân hàng Nhà nước (Báo Công đoàn Việt Nam, 01/12/2026); Công đoàn Ngân hàng (vietnam.vn); Kinh tế Chứng khoán | Việc bắt buộc, tin nhắn |
| K-02 | Tiền có thể tiếp tục bị chuyển đi: tạm dừng ngân hàng điện tử, đến quầy | Ngân hàng Nhà nước | Kế hoạch |
| K-03 | Trình báo công an, cung cấp thông tin kẻ lừa | Ngân hàng Nhà nước; Công đoàn Ngân hàng | Việc bắt buộc |
| K-04 | Giữ tin nhắn, số tài khoản nhận, biên lai, số điện thoại | Công đoàn Ngân hàng; Công an Hà Nội | Việc bắt buộc |
| K-05 | Không đưa mật khẩu, OTP, thông tin thẻ cho ai; "3 không": không bấm link lạ, không quét mã lạ, không cài ứng dụng lạ | Công an TP.HCM (Tuổi Trẻ); Vietcombank; Công an Thái Nguyên | Tin nhắn |
| K-06 | Mất máy, lộ thông tin, tài khoản bị chiếm quyền: đề nghị khóa VNeID, báo ngân hàng; không cài ứng dụng theo lời người lạ | Công an Thái Nguyên, Công an Hà Nội (Khoa học và Đời sống) | Kế hoạch, tin nhắn |
| K-07 | Bình tĩnh, nói ngay với người thân, bạn bè; đừng âm thầm chịu đựng vì sợ bị trách mắng | Hiệu trưởng ĐH Ngân hàng TP.HCM (Tiền Phong); Bộ Công an (Thanh tra) | Tin nhắn |
| K-10 | Ngân hàng cảnh báo tài khoản nhận có dấu hiệu lừa đảo: tuyệt đối không chuyển tiếp; MoMo cũng cảnh báo trước khi chuyển | Ngân hàng Nhà nước; MoMo ("Kiểm trước tin sau", VnExpress 31/07/2026) | Tin nhắn |
| K-21 | Nhận tiền lạ: giữ nguyên, tự liên hệ ngân hàng, không chuyển sang tài khoản khác (kể cả cớ VNeID) | Công an TP Hà Nội (Báo Văn hóa, 30/11/2026) | Kế hoạch, tin nhắn, hướng dẫn "chuyển nhầm" |
| K-22 | Bị đòi "lãi" sau khoản "chuyển nhầm": bị đe dọa, ép chuyển tiền thì lưu tin nhắn, trình báo công an | Cục Cảnh sát hình sự (VnExpress International, phần thủ đoạn); Công an TP Hà Nội (phần việc cần làm) | Kế hoạch, tin nhắn |
| K-30 | Chỉ ngân hàng và công an được phong tỏa; "dịch vụ thu hồi tiền" là lừa lần hai | Kinh tế Chứng khoán; Công đoàn Ngân hàng | Kế hoạch (lừa việc làm, đầu tư, tình cảm, "lấy lại tiền"), tin nhắn |
| K-31 | Bị đòi chuyển tiền trước để nhận nhiệm vụ, làm thủ tục: dừng lại, thoát khỏi cuộc trò chuyện | Dự án Chống lừa đảo (Tiền Phong); Cục Cảnh sát hình sự (phần thủ đoạn trả tiền nhỏ lúc đầu) | Việc bắt buộc, tin nhắn |
| K-32 | Tin nhờ chuyển, vay tiền kể cả từ người quen: gọi trực tiếp cho người đó, không dùng số hay link do người nhắn đưa; dừng lại, kiểm chứng, rồi mới làm | Bộ Công an (Thanh tra); Dự án Chống lừa đảo (Tiền Phong) | Kế hoạch, tin nhắn |
| K-40 | Các thủ đoạn phổ biến | Công an TP.HCM (Tuổi Trẻ); Cục Cảnh sát hình sự | Tin nhắn |
| K-41 | Giả nhân viên ngân hàng mời mở thẻ, xin ảnh thẻ, OTP, đòi phí; Vietcombank không yêu cầu thông tin bảo mật | Vietcombank | Tin nhắn |
| K-42 | Công an không làm việc qua điện thoại, mạng xã hội; không chuyển tiền để "xác minh" | Bộ Công an (Thanh tra); Công an phường Buôn Ma Thuột (Kiến Thức) | Kế hoạch (giả công an), tin nhắn |
| K-50 | Biên lai chuyển khoản có thể làm giả bằng phần mềm; chỉ tin khi ngân hàng báo tiền vào | Cơ quan công an (VOV, 08/06/2025) | Việc "kiểm tra số dư", tin nhắn |
| K-51 | Trình báo ở công an xã, phường, hoặc qua mục Kiến nghị phản ánh trên VNeID | Cơ quan công an (VOV); Bộ Công an (Thanh tra) | Việc bắt buộc |
| K-52 | Mang căn cước, sao kê, bằng chứng khi trình báo | Kinh tế Chứng khoán | Việc bắt buộc |
| K-53 | Càng báo sớm, khả năng phong tỏa càng cao; thời gian cứu giao dịch nhiều khi chỉ tính bằng giờ | Kinh tế Chứng khoán | Màn đầu, thông báo quá giờ vàng |
| K-60 | 30 phút đầu khi nghi bị lừa là "khung giờ vàng": khóa thẻ, đổi mật khẩu, gỡ ứng dụng, báo công an | Thượng tá Nguyễn Thị Việt Hà, Công an TP.HCM (Tuổi Trẻ, 09/10/2026) | Màn đầu, việc gọi ngân hàng, tin nhắn |
| K-61 | Đổi mật khẩu các tài khoản, kể cả VNeID | Công an TP.HCM; Công an Thái Nguyên | Kế hoạch |
| K-62 | Gỡ ứng dụng lạ đã cài | Công an TP.HCM; Công an Thái Nguyên | Kế hoạch |
| K-63 | Báo cáo tài khoản đáng ngờ để MoMo xác minh, cảnh báo cộng đồng | MoMo (trang Báo cáo lừa đảo); VnExpress | Kế hoạch khi có giao dịch qua MoMo |
| K-64 | Liên hệ hỗ trợ MoMo nếu có dấu hiệu ví bị chiếm quyền hoặc có giao dịch mình không thực hiện | MoMo, Trung tâm trợ giúp | Chưa dùng: trang hỏi đáp của MoMo không mở được nội dung để đối chiếu (03/12) |
| K-65 | Dừng thao tác trên trang lạ khi mới mở link | BIDV | Kế hoạch, riêng trường hợp chỉ mở link |
| K-66 | Xác minh yêu cầu hoàn tiền trong app mua hàng | Bộ Công an | Tin nhắn mua hàng hoặc link đáng ngờ |
| K-67 | Người gửi nhầm lưu giao dịch và liên hệ ngân hàng để tra soát | Bộ Công an | Hướng dẫn chuyển nhầm |

Không đưa vào: điều luật (đơn và lời khuyên không trích luật), số tổng đài, số liệu cho slide.

### Đã sửa sau lần kiểm 02/12

- K-02: bài nói khách hàng có thể tự tạm dừng ngân hàng điện tử, đồng thời đến quầy. Bỏ câu "kẻ lừa vẫn vào được
  tài khoản" và trình tự "rồi ra chi nhánh".
- K-05: bỏ "mã PIN" vì không bài nguồn nào nêu.
- K-06: bài chỉ nêu khi nào nên khóa (mất máy, lộ thông tin, bị chiếm quyền); các kênh bài kể là kênh để mở khóa.
  Bỏ danh sách kênh khóa.
- K-07: "vì ngại" sửa thành "vì sợ bị trách mắng" (Hiệu trưởng ĐH Ngân hàng); thêm "bạn bè" (Bộ Công an).
- K-10: "tuyệt đối không chuyển" chỉ áp cho cảnh báo của ngân hàng, theo Ngân hàng Nhà nước. Với ví MoMo, bài nói
  cảnh báo để người dùng dừng lại kiểm tra.
- K-22: bài Công an Hà Nội không nói về đòi "lãi", bài Cục Cảnh sát hình sự chỉ tả thủ đoạn. Việc trong kế hoạch đổi
  thành "Bị ép trả "lãi" thì báo công an", theo lời Công an Hà Nội: bị đe dọa, ép chuyển tiền thì lưu tin nhắn và
  trình báo.
- K-30: bỏ nguồn Công an Hà Nội. Câu "không trả phí cho người lạ hứa lấy lại tiền" trong bài đó là của Bộ Công an.
- K-31: bỏ "nhận thưởng, rút tiền"; bài chỉ nói nhận nhiệm vụ, làm thủ tục.
- K-32: "trước mọi giao dịch bị hối thúc" sửa thành "trước mọi giao dịch"; "bằng số đã lưu" sửa thành "không dùng
  số hay link do người nhắn đưa". Câu trong kế hoạch bỏ "kể cả khi người kia hứa trả lại tiền".
- K-40: bỏ "giả người bán"; bài nói giả shipper và chiếm tiền cọc khi mua bán online.
- K-41: bài là cảnh báo của Vietcombank, nên ghi "Vietcombank khẳng định không yêu cầu..." thay cho câu khẳng định
  chung về mọi ngân hàng.
- K-50: câu "ảnh giả làm rất dễ" là của chuyên gia CyRadar, không phải của công an. Đổi sang câu trong phần khuyến
  cáo của công an.
- K-21 và hướng dẫn "chuyển nhầm": "được hướng dẫn hoàn trả đúng quy trình" sửa thành câu của bài: yêu cầu tra soát,
  để ngân hàng xác minh khoản tiền trước khi làm bước tiếp theo.
- K-53 (mục mới, Kinh tế Chứng khoán): càng báo sớm, khả năng phong tỏa càng cao. Hiện ở màn đầu và thông báo quá giờ
  vàng.
- K-61: bỏ "sau khi đã báo ngân hàng" vì bài không nói thứ tự. Bỏ "nhất là ngân hàng, ví điện tử": bài Công an TP.HCM
  chỉ nói "đổi mật khẩu", bài Thái Nguyên nói mật khẩu VNeID.
- Việc "Không chuyển thêm": bỏ "dù người kia hứa hoàn tiền... với bất kỳ lý do gì", dùng câu của bài: dù đã chuyển
  bao nhiêu, thấy dấu hiệu lừa đảo thì dừng lại. Nguồn chỉ còn Dự án Chống lừa đảo.
- Việc "Gọi tổng đài": thêm nguồn Kinh tế Chứng khoán (liên hệ khẩn hotline ngân hàng để tạm khóa giao dịch, tra soát).
- Việc "Giữ chứng cứ": bỏ "đường link" vì không bài nguồn nào nêu.
- Việc "Kiểm tra số dư": bỏ "đừng chuyển thêm tiền theo ảnh"; dùng câu của công an: chờ ngân hàng báo tiền vào.
- Màn đầu: câu "30 phút đầu... để giữ lại tiền" sửa thành đúng câu của Công an TP.HCM: 30 phút đầu khi nghi bị lừa
  là khung giờ vàng, cần khóa thẻ, đổi mật khẩu, gỡ ứng dụng, báo công an.
- Nhãn nguồn: bài Vietcombank và Công đoàn Ngân hàng chuyển sang bản tiếng Việt. Tên bài Vietcombank và MoMo ghi đủ.
  Bài Khoa học và Đời sống ghi thêm Công an TP Hà Nội. Hai người khuyên trong cùng bài Tiền Phong giờ hiện là hai
  nguồn; trước đây chỉ hiện một.

### Sửa sau lần kiểm 03/12 (các câu viết lại khi nối backend)

- 40 câu đủ nguồn. K-50 sửa theo khuyến cáo của công an trong bài VOV: chỉ tin khi ngân hàng báo tiền đã vào.
- K-51 thêm nguồn VOV cho phần "công an xã". Câu dự phòng khi kết quả thấp và chỉ chạy luật ghi nguồn K-32.
- K-64 tạm không đưa vào kế hoạch cho tới khi đọc được trang MoMo.
- Sửa nhãn nguồn: bài "hỗ trợ lấy lại tiền" là của Công an TP Gia Nghĩa; bài "100 triệu" của Công an xã Thạch Hà;
  tên bài BIDV ghi đủ; bỏ các ngày không in trên trang. Báo cáo: `momo/reviews/source-check-codex.md`.

### Câu của Giờ Vàng, không lấy từ bài

- "Số tổng đài in trên thẻ hoặc trong ứng dụng ngân hàng": chỉ chỗ tìm số chính thức. Các bài nguồn nói "kênh chính
  thức", "hotline ngân hàng".
- "Mang theo ... đơn trình báo Giờ Vàng đã soạn" trong việc trình báo công an.
- Câu nhận định "Tin này có dấu hiệu lừa đảo" trong lời khuyên dự phòng của kiểm tra tin nhắn.
- Lời nhắc "Đã quá 30 phút vẫn làm ngay" ở màn đầu và thông báo quá giờ vàng. Lời nhắc này suy ra từ K-53; bài không
  nhắc mốc 30 phút.
- Giờ vàng tính từ lần chuyển cuối, mốc duy nhất app biết chắc. Bài Công an TP.HCM nói "30 phút đầu khi nghi ngờ bị
  lừa đảo"; người dùng thường nghi sau khi đã chuyển, nên hạn của app thường sớm hơn hoặc bằng.

## Link nhóm gửi mà không dùng

- `accgroup.vn`, `fingo.vn`: trang dịch vụ luật và blog tài chính, không phải cơ quan hay báo.
- `thuvienphapluat.vn`: chặn truy cập tự động (HTTP 403), không đối chiếu được.
- `momo.vn/hoi-dap/...lay-cap-tai-khoan...`: trang chỉ có địa chỉ và số tổng đài; tập không dùng số điện thoại.
- `baolaocai.vn/...chuyen-khoan-nham...`: trang không trả nội dung bài; đã có bản của Báo Văn hóa cùng nội dung.
- `eva.vn/...vneid...chuyen-tien-nham`: cùng nội dung với Báo Văn hóa; giữ Báo Văn hóa vì là báo chính thống hơn.

## Còn thiếu

- Ngày đăng: phần chữ của các trang không in ngày, trừ Báo Văn hóa và VOV. Ngày ghi cho Ngân hàng Nhà nước, Công
  đoàn Ngân hàng (01/12/2026), Tuổi Trẻ (09/10/2026) và MoMo trên VnExpress (31/07/2026) là ngày sự kiện trong bài.
  Ngày của Vietcombank (21/05/2025) lấy từ đường link.
- Bài Ngân hàng Nhà nước (Báo Công đoàn Việt Nam) và bài Công đoàn Ngân hàng (vietnam.vn) là bản đăng lại; trang
  không ghi báo gốc.
- Bài gốc tiếng Việt của Cục Cảnh sát hình sự (K-22, K-31, K-40): đang dùng VnExpress International.
