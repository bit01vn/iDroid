# Boot 60 s · Kết quả S00 và profile S02

Đo ngày 31/12/2026 trên cấu hình Y private 384/80 của [kế hoạch](LINUX_X86_BOOT_60S.md). Chưa đạt 60 s. F là frame đầu encode xong, A/B là frame Home đã xác nhận được publish, U là cận trên observer xác nhận B; thời gian tính từ `result.start_ns`, đơn vị giây. Đây là phép đo hồi quy server, không phải thời điểm browser hiển thị. Ba overlay S00 và bốn lượt S02 đều có đủ hai pha hợp lệ về timing; không coi đó là nghiệm thu sức khỏe hoặc toàn phiên.

| Nhóm | Pha | F | A | B | U |
|---|---|---:|---:|---:|---:|
| Y01 | cold | 18,811 | 83,029 | 91,407 | 91,723 |
| Y02 | cold | 19,708 | 86,342 | 100,344 | 100,973 |
| Y03 | cold | 19,235 | 83,349 | 91,915 | 91,986 |
| Y01 | warm | 19,294 | 73,121 | 77,176 | 77,415 |
| Y02 | warm | 17,928 | 72,789 | 76,643 | 76,876 |
| Y03 | warm | 19,032 | 73,209 | 76,689 | 77,150 |
| F01 | cold | 19,728 | 87,362 | 94,206 | 94,809 |
| F01 | warm | 18,599 | 73,355 | 76,943 | 77,354 |
| P01 | cold | 19,891 | 83,472 | 91,832 | 92,566 |
| P01 | warm | 18,944 | 71,682 | 75,864 | 76,033 |
| C01 | cold | 19,639 | 83,577 | 91,979 | 92,147 |
| C01 | warm | 18,734 | 74,331 | 78,331 | 78,404 |
| P02 | cold | 18,931 | 82,622 | 92,113 | 92,279 |
| P02 | warm | 19,284 | 72,974 | 76,406 | 76,686 |
| C02 | cold | 19,059 | 82,839 | 86,869 | 87,786 |
| C02 | warm | 18,319 | 72,229 | 75,554 | 76,448 |
| D01 | cold | 19,489 | 83,193 | 91,369 | 91,642 |
| D01 | warm | 18,009 | 73,424 | 80,195 | 80,756 |

Median S00 cold F/A/B/U là 19,235/83,349/91,915/91,986 s; max U 100,973 s. Warm là 19,032/73,121/76,689/77,150 s; max U 77,415 s. Median từng cột được tính độc lập; max chỉ trên ba lượt mỗi pha, không phải p95. Median F/A/U đều lệch dưới 5% so với Y lịch sử. Registry snapshot ghi hash nguồn không đổi, nguồn pad-12 và merged pad-13; đây là kiểm tra record, không phải rehash độc lập.

F01 bật dịch vụ host và có record hai bridge trước stop; viewer thấy Home B và route Ethernet host. Chưa kiểm tra độc lập kết nối Internet hay âm thanh, và lượt này chưa đo trình duyệt xác nhận B trong đồng hồ toàn phiên.

## Profile SpringBoard

P01/C01/P02/C02 chạy xen kẽ profile/control. Chênh lệch A tương đối profile so control cold là −0,125% và −0,263%; warm là −3,564% và +1,031%. Cặp warm đầu vượt ngưỡng độ lệch tuyệt đối 3%, nên chưa xác nhận chi phí profile đủ nhỏ; Cặp P03/C03 lấy mẫu 2 s sau đó có A cold 81,777/81,941 s (−0,200%), warm 72,388/71,872 s (+0,718%), dưới 3% ở cả hai pha. Đây là một cặp kiểm tra, chưa phải giới hạn thống kê. Chênh lệch cặp không chứng minh nguyên nhân hay mức tăng tốc.

Các số sau chỉ là **luồng chính** SpringBoard trong những khoảng mẫu đầy đủ nằm trong toàn cửa sổ F→A, không ngoại suy phần thiếu. Runtime, runqueue và phần dư tính trên cùng phần được phủ; phần dư chưa được phân loại. Wchan chỉ là snapshot, không chứng minh tiến trình đánh thức hay phụ thuộc.

| Profile | Pha | F→A | Phủ mẫu | Runtime | Runqueue | Phần dư |
|---|---|---:|---:|---:|---:|---:|
| P01 | cold | 63,582 | 63,019 (99,11%) | 38,858 | 8,062 | 16,099 |
| P01 | warm | 52,738 | 52,011 (98,62%) | 33,213 | 4,305 | 14,492 |
| P02 | cold | 63,690 | 63,030 (98,96%) | 38,296 | 7,618 | 17,115 |
| P02 | warm | 53,689 | 52,030 (96,91%) | 33,684 | 4,830 | 13,516 |

D01 bật chẩn đoán TCG riêng. File SpringBoard mỗi pha có 512 batch được ghi trước A, tương ứng 524.288 translation; tổng elapsed của batch cold 4,003 s, warm 3,881 s. Đây là record có giới hạn, không đầy đủ và elapsed của các luồng có thể chồng lấn, không phải wall time. Không có record capacity flush trong hai file đã chạm 512 record không chứng minh không có flush; chưa xác lập provenance source chính xác của binary. PID được nối với danh tính process lấy mẫu, không chứng minh liên tục toàn bộ vòng đời.

D03 chạy trên binary chẩn đoán riêng (`qemu-tcg-diag-build`, `perf_event_paranoid=4`) để tách CPU luồng chính SpringBoard trong `[F, A]` (chỉ tính snapshot nằm trong cửa sổ, TSC wall-clock):
- Cold (phủ `96,39%`, `52,863 s` TSC wall): `exec_s` `28,280 s` (`53,50%`), `translate_s` `8,649 s` (`16,36%`), `syscall_s` `15,622 s` (`29,55%`, gồm chờ bị chặn), `lookup_s` `0,149 s`, `flush_s` `0,156 s` (`0` serial / `2` queued), `inv_s` `0,006 s`.
- Warm (phủ `95,66%`, `45,360 s` TSC wall): `exec_s` `23,914 s` (`52,72%`), `translate_s` `7,552 s` (`16,65%`), `syscall_s` `13,628 s` (`30,04%`), `lookup_s` `0,132 s`, `flush_s` `0,126 s` (`0` serial / `2` queued), `inv_s` `0,006 s`.
- Kết luận: lookup, capacity flush và invalidation trực tiếp `<0,32 s` (chưa đo chi phí dịch lại gián tiếp nếu tăng/giảm flush).

D04 (sampler `CLOCK_THREAD_CPUTIME_ID` 200 Hz trên `SpringBoard` luồng chính trong `[F, A]` cold, phủ `96,10%`, `8.034` mẫu, `0` overflow, `4,87%` `other` chưa phân loại):
- `jit`: `32,51%` (`2.612`); `qemu`: `62,62%` (`5.031`). Bảng `top_functions` thuộc `cumulative_through_a` (`8.165` mẫu, `qemu = 5.111`, chỉ `3.416` mẫu nằm trong top-32 và `1.695` mẫu bị cắt do giới hạn top-32, gom nhóm 64 byte): `helper_lookup_tb_ptr` `16,73%`, `interval_tree_iter_first` `5,65%`, `qht_lookup_custom` `4,74%`, `tb_htable_lookup` `0,92%`, `arm_get_tb_cpu_state` `0,73%`, `curr_cflags` `0,64%` (`interval_tree_iter_first` và `qht_lookup_custom` là hàm dùng chung, chưa quy toàn bộ cho nhánh gián tiếp).
- `Z1` (`CPUJumpCache` 2-way, `Z1_01` tắt profile): Cold `20,942 / 86,578 / 94,515 / 94,738 s`, Warm `19,339 / 74,737 / 78,322 / 79,100 s` — không cải thiện so với Y, loại bỏ theo S07.
- `Z2` (`exec_page_cache` opt-in `IDROID_QEMU_EXEC_PAGE_CACHE=1`, `Z2_01` tắt profile): Cold `20,845 / 85,479 / 94,508 / 94,631 s`, Warm `19,290 / 74,505 / 78,348 / 78,446 s` — **INCONCLUSIVE / INVALID** (bị `filtered_session_environment()` lọc mất `IDROID_QEMU_EXEC_PAGE_CACHE=1`).
- `Z2` chạy lại hợp lệ (`Z2_02`, `--exec-page-cache`, xác nhận `exec_page_cache=1` trong `effective_config`, tắt profile): Cold `19,945 / 81,677 / 90,595 / 90,890 s`, Warm `19,296 / 74,347 / 77,285 / 78,185 s` so với đối chứng `Y04` (`91,577 s` cold / `77,114 s` warm) — chênh `-0,75%` cold / `+1,39%` warm, **REJECTED** theo S07.
- `E01` (`D03/cold/session/tcg-diagnostics/`): Trong đúng cửa sổ `[F, A]` (`64,120 s`), có `192` PID, `22.980.608` translations, `230,074 s` tổng `translation_batch` elapsed (không dùng tỷ lệ lệch cửa sổ `41,6%` từ `356,377 s` cả phiên / `857,08 s` F→A). Tỷ lệ trùng lặp TB thực tế giữa các tiến trình là `INSUFFICIENT_EVIDENCE` (log batch thiếu PC/mapping identity).
- `Z3` (`qemu-10.2-hybrid-shared-jit.patch`): Bản PoC `12123228` làm `fsck` quay `99,9%` CPU tại `0x180600d48` và thiếu `encode_search`/mapping identity/`PROT_EXEC`/taint. Sau khi sửa correctness trên `qemu-z3-fixed` (regression `5/5` PASS, `launchd` + `fsck` qua bình thường, first frame `21,85–22,87 s`), Gate 5 Home A vẫn timeout `>100–120 s` (chậm hơn `Y` `83,3 s`) nên **REJECTED** về throughput và giữ default OFF.
- `F02` (`--syscall-profile`): Lần đo đầu (`pid 175`) dùng `CLOCK_MONOTONIC` wall time (gồm chờ bị chặn). Lần đo sửa `F02_CPU` (`CLOCK_THREAD_CPUTIME_ID`, `SpringBoard` `pid 178`, checkpoint `150.000` traps toàn tiến trình): `4,906 s` CPU (`851,084 s` wall); `Z4` tạm hoãn (`DEFERRED`).

Mốc spawn thực của SpringBoard/backboardd và GPU submit đầu chưa xác định khi không có timestamp nguồn; thời điểm process được sampler thấy không phải thời điểm spawn. Không quy phần dư cho futex hay một dịch vụ cụ thể.

## Thứ tự điều tra tiếp

1. Giữ nhịp profile 2 s cho chẩn đoán kế tiếp, báo sai số và đối chiếu control khi thay đổi tải hoặc cấu hình.
2. Profile CPU luồng chính SpringBoard trên Y: riêng runtime được phủ cold đã khoảng 38–39 s, lớn hơn ngân sách F→A 35 s. Phân loại guest đã dịch, dịch TCG, lookup/helper và ikernel; chỉ chọn hướng khi có chi phí nóng và trần tiết kiệm đo được.
3. Phân loại 13–17 s phần dư được phủ và 4–8 s runqueue theo cửa sổ, worker và bằng chứng đánh thức; đối chiếu shed/respawn, I/O, swap và PSI. Không cộng các nhánh song song hoặc coi toàn bộ thời gian chờ là có thể thu hồi.
4. Kiểm tra capacity/invalidation bằng counter có phạm vi và độ bao phủ xác minh được; D01 chưa đủ để quyết định tăng TB. Đo F→A và U sau mỗi thay đổi riêng, giữ Y làm control.
