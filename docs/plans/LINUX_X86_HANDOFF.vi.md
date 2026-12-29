# iDroid Linux `x86_64` — Tiến độ và bàn giao

## Kế hoạch độ mượt Linux x86 (2026-12-29)

- Đã đối chiếu hai handoff với benchmark và giới hạn 4096 mẫu swap.
  [Kế hoạch và tiêu chí nghiệm thu](linux-x86-smoothness.vi.md).
- Đã chạy lại 4 test swipe và 3 test benchmark, đều qua ngoài sandbox
  vì HTTP localhost bị chặn trong sandbox. Chưa đo live hay đổi runtime.
- Tiếp theo làm P1, kiểm tra đích và vòng đời tiến trình trong benchmark.
  P2 cần cửa sổ trace mới. Giữ nguyên cache và ASLR.

## Hiệu chỉnh độ tin cậy benchmark (2026-12-29)

- Các lượt v1–v7 chỉ quan sát JPEG server; không xác nhận app đích hay trang
  Home. Không dùng chúng để khẳng định app mở thành công hoặc tối ưu nhanh hơn.
- Sửa benchmark: p50/p95 dùng nearest-rank; thống kê rõ lượt không đổi ảnh và
  số đích đã xác minh (hiện là 0). Đổi `settle_ms` thành
  `last_observed_change_ms`: ảnh cuối thay đổi không chứng minh UI đã sẵn sàng.
- Ghi thời gian action HTTP chặn; polling chỉ bắt đầu sau action nên có thể bỏ
  lỡ frame trong lúc vuốt. Không gọi chỉ số này input-to-glass hoặc FPS.
- Sửa final diff dùng ảnh cuối thật, không phải ảnh cuối vượt ngưỡng; Home input
  lỗi phải dừng thay vì nuốt lỗi. Ba regression test mới và bốn swipe test qua.
- Chưa đo live trong lượt này, chưa sửa encoder hoặc chứng minh cải thiện tốc độ.
  Chưa có phân loại PSS theo mapping để kết luận phần lớn RAM là heap iOS;
  dung lượng file pool không phải lượng RAM tiết kiệm. Bước tiếp theo cần xác
  nhận giao diện/app đích và đo cùng workload trước/sau, giữ ASLR bật.

## Tiếp nối: sửa điều kiện precache và khả năng build lại

- Thêm fixture gốc `translated_precache_helpers.S`: hai tiến trình con fork
  lần lượt chạy FP division, NEON table lookup, scalar load, SIMD load/add/store
  và LSE atomic addition; kiểm tra kết quả từng bước. Tiến trình cha không chạy
  các block này. Runner bắt buộc cả 7 entry có dịch lần đầu và prehit ở sibling,
  đồng thời kiểm tra chế độ private và fallback khi store không mở được.
- Phát hiện và sửa hai điều kiện loại nhầm TB: `x86_guest_base.index` dùng `-1`
  cho trường hợp không có index; khoảng opcode `ld8u..st` còn chứa nhiều phép
  ALU, cần tách thành `ld8u..ld` và `st8..st`. Trước sửa, các entry bộ nhớ/atomic
  đều dịch lại; sau sửa, cả 7 entry có đúng 1 translation và 1 prehit.
- Patch experimental trước đó lẫn các thay đổi substrate/diagnostic đã có ở
  baseline, nên không áp dụng sạch bằng builder. Đã export lại theo baseline
  của builder và thêm kiểm tra forward-only, không fuzz trước khi copy source.
  Build sạch bằng `scripts/build-qemu-shared-experimental.sh` thành công; cả
  precache và shared RX suite qua trên binary riêng tại
  `build/host-kernel-tools/qemu-shared-run.ruuAhf/build/qemu-aarch64`.
- Test precache qua, bao gồm fixture SMC/fork/4 thread với precache bật rõ ràng.
  Shared RX suite qua: 12 trang thực thi chung, 7 capacity flush trong khi
  sibling vẫn chạy. Store test biên dịch `-Werror` qua. Translation suite thường
  còn 3 lỗi đã biết: 2 biến thể shared-clone và private-files; các mục khác qua
  ngoài sandbox, gồm process-vm I/O (syscall này bị sandbox chặn).
- Báo cáo bị ignore: `build/performance/shared-tb/precache-helpers-review.json`
  và `shared-helpers-review.json`. Chưa restart iPad hay đo A/B hiệu năng cho
  bản sửa này. Bước tiếp theo: kiểm tra phân tách CPU model và signal/unwind,
  rồi mới so sánh live có kiểm soát. Các số liệu này không chứng minh giảm RAM
  hay tăng FPS.
  Hai báo cáo từ build sạch là `precache-helpers-clean-build.json` và
  `shared-helpers-clean-build.json` trong cùng thư mục.
- **Sửa signal/unwind cho `prehit` TB (`2026-12-29`):**
  - Trong `accel/tcg/translate-all.c` (`cpu_restore_state` và `cpu_unwind_state_data`): bổ sung `|| idroid_external_contains((const void *)host_pc)` bên cạnh `in_code_gen_buffer(...)`, giúp QEMU khôi phục đúng guest PC và unwind data khi phát sinh `SIGSEGV`/exception trong TB chạy từ `idroid_external_base`.
  - Kiểm chứng bằng bài test `SIGSEGV` (`sigaction` + `LDR` lỗi tại `0x1000`): cả lần chạy nguội và lần chạy ấm (`prehit`) đều khôi phục chính xác `fault_pc=0x400890` và tiếp tục thực thi (`recovered=1`). `precache_test` và `shared_test` đều pass.

## Prototype trang mã dịch dùng chung giữa tiến trình QEMU

Thiết kế và tiêu chí nghiệm thu: [qemu-shared-translation-cache.md](qemu-shared-translation-cache.md).

- **Lookup trước dịch đã export & tối ưu ánh xạ trang (2026-12-29):**
  - Đã export patch đầy đủ ra `tools/linux_x86/patches/qemu-10.2-shared-tb-experimental.patch`.
  - Bổ sung `idroid_map_lock` (thread-safe) và bảng băm ánh xạ trang O(1) (`idroid_page_hash` / `idroid_mapped_pages`) trong `idroid-shared-tb.c` để nhiều TB trên cùng một trang 4 KiB của store dùng chung một `mmap` / VMA, đồng thời kiểm tra biên trang trước khi đọc payload.
  - Mở rộng `tcg/tcg.c` (`idroid_tcg_cacheable`) cho các op thuần thanh ghi/ALU (`mul`, `movcond`, `setcond`, `extract`, `deposit`, `bswap`, `clz`/`ctz`...) và `qemu_ld`/`qemu_st` khi `guest_base` dùng `%gs` (portable, kiểm tra tại `tcg-target.c.inc`).
  - Mở rộng `idroid_guest_subset` lên 128 byte, hỗ trợ thêm `ADR`/`ADRP`, `CSEL`/`CSINC`/`CSINV`/`CSNEG`, `MADD`/`MSUB`/`MUL`, `LDR`/`STR`/`LDP`/`STP`/`LDUR`/`STUR` (int), `LDR` (literal), `CBZ`/`CBNZ`, `TBZ`/`TBNZ`, giữ fallback cho `B.cond`.
  - Tái cấu trúc `idroid_validate_pre_meta` (SRP) và tái sử dụng `__thread GChecksum *tls_sum` qua `g_checksum_reset()` để loại bỏ cấp phát heap khi kiểm tra SHA-256 trên mỗi prehit.
  - Mở rộng `store.h`/`store.c`: nâng `SHARED_TB_MAX_RECORDS = 32768`, `SHARED_TB_INDEX_SIZE = 65536`; tối ưu `shared_tb_find()` kiểm tra in-memory index và `pread` trực tiếp khi hit (không `flock`/`fstat` ở hot path), thêm test 5.000 records packed store trong `shared_tb_store_test.c` (pass).
  - Tích hợp cờ opt-in `--shared-tb` / `IDROID_SESSION_SHARED_TB=1` vào `tools/linux_x86/linux_session.py` (tạo `shared_tb.pool` `0700`, bật `IDROID_QEMU_PORTABLE_TB=1`, `IDROID_QEMU_PRECACHE=1`, chọn `qemu-shared-build/qemu-aarch64` nếu có); `test_session_lifecycle.py` pass 27/27.
  - Nâng bảng ánh xạ trang trong `idroid-shared-tb.c` lên `8192` trang (32 MiB) + hash `16384` cho đồng bộ với store 32k records; bổ sung bộ đếm tổng kết atomic (`prehit`/`prepublish`/`translate`) gọi từ `linux-user/exit.c:preexit_cleanup()` (trước `_exit`) khi bật `IDROID_QEMU_SHARED_TB_TRACE=1`. Test song song 2 tiến trình ARM64 + lần chạy ấm xác nhận `prehit=0 prepublish=217 translate=1070` -> `prehit=217 prepublish=0 translate=853`.
  - Nâng `default_translation_cache_mib()` trong `tools/linux_x86/linux_session.py` lên `128 MiB` (>= 24 GiB RAM) và `64 MiB` (>= 12 GiB RAM), giữ `16 MiB` cho máy RAM thấp; cập nhật `test_session_lifecycle.py` (27/27 pass) và kiểm tra `test_measure_panel_swipes.py` (4/4 pass).
  - **Chạy thật trên iPadOS GPU NVIDIA (`2026-12-29`):** khởi động `scripts/idroid-x86 session start --root /home/bit01/idroid-ipad/root --gpu` với `IDROID_QEMU_AARCH64=build/host-kernel-tools/qemu-shared-build/qemu-aarch64` và `IDROID_SESSION_SHARED_TB=1` (`-tb-size 128`). Hệ thống boot thành công lên màn hình Home (`1488x2266`, `frames: 44`, `encoder: cpp`).
  - **Giữ ánh xạ bất biến qua `tb_flush` (`2026-12-29`):** sửa `idroid_shared_tb_flush()` trong `idroid-shared-tb.c` để chỉ reset `idroid_external_base` khi đầy `IDROID_MAX_MAPPED_PAGES`, giúp các tiến trình không bị mất mapping khi chuyển parallel context.
  - **Nâng store lên 64k records (64 MiB) & tự động chọn `qemu-shared-build` (`2026-12-29`):**
    - Nâng `SHARED_TB_MAX_RECORDS = 65536`, `SHARED_TB_INDEX_SIZE = 131072` trong `store.h`, và `IDROID_MAX_MAPPED_PAGES = 16384` (64 MiB), `IDROID_PAGE_HASH_SIZE = 32768` trong `idroid-shared-tb.c`.
    - Sửa `scripts/idroid-x86` để khi bật `IDROID_SESSION_SHARED_TB=1` (và chưa đặt `IDROID_QEMU_AARCH64`) thì tự động chọn `build/host-kernel-tools/qemu-shared-build/qemu-aarch64`.
    - Kiểm chứng khởi động bằng lệnh đơn `IDROID_SESSION_SHARED_TB=1 scripts/idroid-x86 session start --root /home/bit01/idroid-ipad/root --gpu`: hơn 120 tiến trình iPadOS chạy trên `qemu-shared-build/qemu-aarch64` với 4–7 mapping `shared_tb.pool` mỗi tiến trình (18 MiB trong 60s đầu), sau đó đã tắt sạch (`Session: STOPPED`).
  - **Đo tài nguyên & chuyển cảnh thực tế (`scripts/benchmark_linux_x86_ipad.py`, `2026-12-29`):**
    - Trên phiên iPadOS GPU NVIDIA chạy thật (`1488×2266`, `IDROID_SESSION_SHARED_TB=1`, `-tb-size 128`), số liệu đo từ `/proc/<pid>/smaps_rollup` và `nvidia-smi`:
      - **Idle tại Home:** `154` tiến trình / `2.352` luồng; tổng **PSS = 18.688,2 MiB (~18,25 GiB)** (`qemu+guest` 18.132,4 MiB, `gpu-host` 503,2 MiB, `panel` 52,6 MiB), RSS 45.067,8 MiB, `Shared_Clean` 20.572,8 MiB, `Shared_Dirty` 6.833,7 MiB, **VRAM = 615 MiB**, Swap 0 MiB; `shared_tb.pool` **30,5 MiB** được map ở **150/154** tiến trình.
      - **Active:** `160` tiến trình / `2.432` luồng; tổng **PSS = 19.457,3 MiB (~19,00 GiB)**, **VRAM = 615 MiB**, `shared_tb.pool` map ở **153/160** tiến trình.
      - **Chuyển cảnh vuốt Home:** `swipe_right_home` ghi nhận `first_change_ms = 466,0 ms`, `settle_ms = 466,0 ms`, `server_frames_delta = 6`. Đã tắt sạch phiên (`Session: STOPPED`).
  - **Khôi phục `goto_ptr` (`lookup_tb_ptr`) & hỗ trợ `B.cond` (`2026-12-29`):**
    - Trong `accel/tcg/cpu-exec.c`: khi bật `idroid_precache`, chỉ giữ `CF_NO_GOTO_TB` và bỏ `CF_NO_GOTO_PTR` để khôi phục nhảy gián tiếp `lookup_tb_ptr` cho `RET`/`BLR`.
    - Trong `idroid-shared-tb.c`: thêm `B.cond` (`0x54000000`) vào `idroid_guest_subset`; cập nhật `translated_precache_fixture.S` thêm `yield` ở nhánh `unsupported_conditional` để giữ test negative (`precache_test` + `shared_test` đều pass).
    - **Đo lại trên phiên iPadOS GPU chạy thật (`ipad-real-benchmark-v2.json`):** mở app Cài đặt (`open_settings_app`) đạt `first_change_ms = 189,2 ms`, `settle_ms = 310,8 ms` (`final_diff = 48,34`); `swipe_left_home` `2318,7 ms` (`final_diff = 30,68`), `swipe_right_home` `1366,5 ms` / `settle 1434,3 ms`. Tài nguyên: `155–156` proc, tổng **PSS = 19.153,6–19.348,3 MiB**, **VRAM = 677 MiB**, `shared_tb.pool = 24,6 MiB` map ở `152–153` proc. Đã tắt sạch (`Session: STOPPED`).
  - **Thử nghiệm giới hạn `tb-size` theo tiến trình (`IDROID_QEMU_BG_TB_MIB`, `2026-12-29`):**
    - Đã thêm cơ chế opt-in `idroid_apply_process_tb_cap` / `idroid_tcg_region_cap` qua `PR_SET_NAME` trong `linux-user/syscall.c` + `tcg/region.c` (chỉ áp dụng khi đặt `IDROID_QEMU_BG_TB_MIB`, giữ mặc định tắt trong `linux_session.py`). Khi bật `IDROID_QEMU_BG_TB_MIB=24` trên boot thật, `launchd` gặp `reboot(0xc00)` / exit `0x5200` trước khi lên màn hình, nên chưa bật mặc định; cần điều tra thêm vì sao `region.total_size` sau `fork` ảnh hưởng `launchd`.
  - **Tối ưu đường miss của `store.c` & thêm `SDIV`/`UDIV` (`2026-12-29`):**
    - Trong `tools/linux_x86/shared_tb/store.c` (`shared_tb_find()`): kiểm tra `fstat(store->fd)` trước khi `open("/proc/self/fd/...")` + `flock(LOCK_SH)` + `close()`; nếu `st.st_size == store->indexed_until` thì trả về `ENOENT` ngay, loại bỏ hàng chục nghìn syscall `open`/`flock`/`close` trên đường miss khi boot.
    - Mở rộng `tcg/tcg.c` (`INDEX_op_divs`, `INDEX_op_divu`, `INDEX_op_rems`, `INDEX_op_remu`) và `idroid_guest_subset` (`SDIV`/`UDIV`). Đã chạy lại `shared_tb_store_test.c`, `test-qemu-precache-experimental.py`, `test-qemu-shared-experimental.py` — tất cả đều pass.
  - **Khôi phục `goto_tb` cho private TBs & thêm SIMD `LDR`/`STR` (`2026-12-29`):**
    - Trong `cpu-exec.c`, `tcg-op.c`, `tcg-target.c.inc`, `translate-all.c`: khi bật `idroid_precache`, chỉ đặt `CF_NO_GOTO_TB` và epilogue di động cho các block precache/shared (`idroid_is_precache_candidate` / `idroid_preload_tb`), còn các block private dùng nguyên `goto_tb` + `goto_ptr` + `(uintptr_t)tb + idx` như QEMU gốc (phân biệt trong `cpu_tb_exec` qua `(ret & ~TB_EXIT_MASK) == 0`).
    - Mở rộng `tcg/tcg.c` (`INDEX_op_qemu_ld2`, `INDEX_op_qemu_st2`) và `idroid_guest_subset` (`(op & 0x3f800000u) == 0x3d000000u` cho SIMD/FP `LDR`/`STR`). `precache_test` + `shared_test` đều pass.
    - **Đo thực tế (`ipad-real-benchmark-v3.json`):** `swipe_left_home` cải thiện `first_change_ms` từ `2318,7 ms` xuống **`482,7 ms`** (`server_frames_delta = 8` so với `2`); `swipe_right_home` `1768,6 ms`, `open_settings_app` `989,2 ms` / `settle 1120,3 ms` (lúc `179` proc đang khởi chạy). Tổng PSS: **21.806,1–22.110,0 MiB**, **VRAM = 679 MiB**, `shared_tb.pool = 24,6 MiB` map ở `172/179` proc. Đã tắt sạch (`Session: STOPPED`).
  - **Đẩy daemon nền sang E-cores trong `scripts/idroid-x86` (`2026-12-29`):**
    - Mở rộng `E_CORES` mặc định trong `scripts/idroid-x86` gồm 18 daemon nền nặng (`chronod`, `PhotosFileProvider`, `mediaanalysisd`, `photoanalysisd`, `duetexpertd`, `knowledge-agent`, `assistantd`, `suggestd`, `searchpartyuseragent`, `corespeechd`, `cloudd`, `bird`, `homed`, `BiomeAgent`, `triald`, `spotlightknowledged`, `mds`, `mds_stores`) để giảm tranh chấp trên P-cores (`0-11`).
    - **Đo ổn định (`ipad-real-benchmark-v4.json`, `200s` sau boot):** số proc ổn định ở `154–155` (`2.429–2.430` threads), tổng **PSS = 19.334,3–19.350,3 MiB**, **VRAM = 808 MiB**, `shared_tb.pool = 29,1 MiB` map ở `151` proc; `swipe_left_home` `1375,6 ms`, `swipe_right_home` `1291,0 ms` (`7` frame). Đã tắt sạch (`Session: STOPPED`).
  - **Mở khóa precache cho block gọi helper / FP / NEON / atomic (`2026-12-29`):**
    - Trong `tcg/i386/tcg-target.c.inc` (`tcg_out_branch`): khi bật `idroid_precache` và block có `CF_NO_GOTO_TB`, phát lệnh `movabs $dest, %r10; call *%r10` (position-independent) thay cho `call rel32` / constant pool, và đánh dấu `idroid_tb_has_helper`.
    - Trong `idroid-shared-tb.c`: thêm `exe_base` (`dlpi_addr`) vào `IdroidPreKey` khi `idroid_tb_has_helper` (để các tiến trình `fork()` từ `launchd` chia sẻ an toàn trong cùng ASLR layout, còn block thuần số nguyên vẫn dùng `exe_base = 0` để chia sẻ qua `exec`), mở rộng `tcg/tcg.c` và `idroid_guest_subset` cho toàn bộ lệnh A64 (trừ `yield`/`svc`). `precache_test` + `shared_test` đều pass.
    - **Kiểm chứng trên iPadOS GPU chạy thật (`ipad-real-benchmark-v5.json`, `180s`):** hệ thống boot ổn định (`153–161` proc), idle **PSS = 18.646,9 MiB** (~18,2 GiB — thấp nhất trong các lượt đo), **VRAM = 615 MiB**, `shared_tb.pool = 20,0 MiB` map ở `150–152` proc. Đã tắt sạch (`Session: STOPPED`).
  - **Đo kiểm soát 6 lượt vuốt (`ipad-real-benchmark-v6.json`, `2026-12-29`):**
    - Nâng cấp `scripts/benchmark_linux_x86_ipad.py` hỗ trợ đo đa lượt (`p50`/`p95`, lấy mẫu `25 ms`).
    - Trên phiên iPadOS GPU chạy thật (`200s` sau boot, `shared_tb.pool` ấm đạt **52,0–52,1 MiB** và map ở **170–171/175** tiến trình): `4/6` lượt vuốt ghi nhận chuyển cảnh (`first_change_p50 = 1829,7 ms`, `p95 = 2410,2 ms`, lượt nhanh nhất `462,7 ms`, trung bình `5,83` frame/lượt, tối đa `17` frame ở lượt 6). Tài nguyên: `173–175` proc / `2.664–2.689` luồng, **PSS = 22.143,2–22.145,2 MiB**, **VRAM = 615–807 MiB**. Đã tắt sạch (`Session: STOPPED`).
  - **Nâng cấp AOT JIT cache lên 512 MiB (`2048 B`/record, `256 B` guest block) & cache bền vững (`2026-12-29`):**
    - Trong `store.h`/`store.c`: nâng `SHARED_TB_MAX_RECORDS = 262144`, `SHARED_TB_INDEX_SIZE = 524288`, `record_size = 2048` (tổng pool tối đa **512 MiB**); cập nhật `shared_tb_store_test.c` (`static SharedTbStore` để tránh tràn stack 8 MiB, `2048` stride — pass).
    - Trong `idroid-shared-tb.c`: nâng `IDROID_MAX_MAPPED_PAGES = 131072` (512 MiB), `IDROID_PAGE_HASH_SIZE = 262144`, `IdroidPreKey.guest[256]`, `tb->size <= 256`. `precache_test` + `shared_test` đều pass.
    - Trong `linux_session.py`: lưu bền vững `shared_tb.pool` tại `work/linux-x86/cache/shared_tb.pool` nếu thư mục tồn tại (`test_session_lifecycle.py` pass 27/27). Thử nghiệm `setarch x86_64 -R` gây `signal 11` ở `launchd` do đổi mmap layout nên đã gỡ bỏ.
    - **Đo thực tế (`ipad-real-benchmark-v7.json`, `185s`):** `work/linux-x86/cache/shared_tb.pool` đạt **62 MiB** cuối lượt (map ở **153–155/158** tiến trình), **PSS = 19.197,0–19.500,6 MiB**, **VRAM = 677–807 MiB**, `first_change_p50 = 1344,0 ms`, `settle_p50 = 1738,5 ms`. Đã tắt sạch (`Session: STOPPED`).
    - **Test warm boot & mở 2 app (`2026-12-29`):** tái sử dụng `work/linux-x86/cache/shared_tb.pool` (tăng từ **62 MiB** lên **74,3 MiB**, map ở **150–152/159** tiến trình), **PSS = 18.919,8–19.421,7 MiB**, **VRAM = 679–743 MiB**; `open_settings` `615,8 ms`, `open_files` `4883,9 ms` / `settle 5347,7 ms` (widget đồng hồ đang load xong trên Home). Đã tắt sạch (`Session: STOPPED`).
  - Đã chạy lại `test-qemu-precache-experimental.py`, `test-qemu-shared-experimental.py` và `shared_tb_store_test.c` (đều qua); trên workload ARM64 biên dịch thật (`gcc -O2 -static`), số block prehit tăng từ 116 lên 217/217 với kết quả đúng.

- **Lookup trước dịch, chưa export:** hai exec QEMU độc lập chạy cùng fixture
  ARM64: lần đầu dịch 13 block và ghi 11 record; lần hai dịch 2 và có 11
  prehit, cả hai in READY. Counter đặt ngay trước `setjmp_gen_code`. Subset
  giới hạn opcode A64 số nguyên cơ bản và IR không helper, địa chỉ host, guest
  memory hay constant pool; key gồm cửa sổ mã, trạng thái, feature host và
  SHA-256 binary. Cần test kết quả, corruption và đo tổng RAM/thời gian.

- **Prototype opt-in:** patch và builder riêng đã export; build độc lập cùng
  runner qua. Hai QEMU độc lập đã thực thi fixture ARM64 sau khi
  mỗi bên tự dịch, sau đó ánh xạ code+search giống hệt từ store bằng RX
  `MAP_SHARED` ở địa chỉ cục bộ ban đầu. Mỗi process có 13 mapping `r-xs`;
  hai trang mẫu cùng inode/offset báo `Shared_Dirty=4 KiB`, `Pss=2 KiB` mỗi
  process. Chưa chứng minh tránh dịch. Dữ liệu và hash ở
  `build/performance/shared-tb/review.json` bị ignore. Fixture SMC/fork và bốn
  luồng, fallback store lỗi, default/tắt, và bảy flush khi sibling vẫn chạy
  đều qua. Chưa kiểm chứng đầy đủ an toàn hoặc tác dụng iPad; không bật mặc định.
  Probe 256 TB một lượt sau index: private PSS 6.279 KiB và cold 3,962 ms,
  prototype 8.439 KiB và 6,909 ms; đây là mẫu tổng hợp nhỏ. Bộ translation
  vẫn exit 1 vì hai biến thể shared-clone và private-files vốn đã lỗi;
  indirect dispatch và các test còn lại qua. Bản store quét tuyến tính trước
  đó làm indirect dispatch timeout; index hiện đã khắc phục trong lượt này.

- Lịch sử: đã bắt đầu store thử nghiệm tại `tools/linux_x86/shared_tb/`: lưu record
  bất biến theo trang với key và bytes do caller cung cấp, đồng bộ bằng flock
  trên open-file description riêng cho từng thao tác. Test host tổng hợp qua
  tám fork và một exec độc lập. Lúc đó chưa nối QEMU hoặc map thực thi.
- Lịch sử: trong checkout QEMU thử nghiệm dưới `build/`, một prototype no-chain trả chỉ
  exit index và dùng epilogue inline đã biên dịch. Probe ARM64 tổng hợp 1.000 TB
  chạy qua trước khi nối RX shared. Binary session iPad không thay đổi.

- Chưa triển khai hoặc bật shared executable TB trong sản phẩm. QEMU gốc
  `tcg_gen_exit_tb` nhúng địa
  chỉ `TranslationBlock`; `cpu_tb_exec` diễn giải giá trị trả về là con trỏ
  metadata. Backend x86 còn nhúng đích helper/epilogue và sửa trực tiếp nhánh
  `goto_tb`; metadata chứa danh sách nhảy, lock và địa chỉ riêng tiến trình.
  `tb_flush__exclusive_or_serial` reset vùng cấp phát trong từng tiến trình;
  invalidation và bảo vệ trang guest cũng hiện cục bộ. MAP_SHARED hay sealed
  memfd đơn lẻ không giải quyết các điều kiện này.
- Việc tiếp theo là tra cache trước khi dịch, thay vì chỉ chia sẻ trang sau
  khi đã dịch cục bộ. Cần chứng minh tính tương thích địa chỉ và trạng thái
  dịch, xử lý metadata/unwind, invalidation và vòng đời; đồng thời giảm chi
  phí căn trang từng TB. Đề xuất snapshot qua `fork` trước đây là phương án
  lịch sử, không phải cơ chế prototype hiện tại.

## Đo nhanh session đang chạy

- Trên session GPU NVIDIA, cache 128 MiB, chạy bốn swipe bằng
  `scripts/measure_panel_swipes.py` với hai ảnh tham chiếu Home cục bộ; cả bốn
  tới đúng trang, thu 222 frame và không lỗi metrics. Thời gian ảnh JPEG server
  thay đổi đầu lần lượt 1308,0 / 557,3 / 232,6 / 333,7 ms; thời gian xác nhận
  trang đích 2721,4 / 1338,0 / 673,5 / 1101,5 ms. Session không bị restart.
- Đây là mẫu nhỏ trên một session, không phải phép đo input-to-glass hay A/B;
  chưa xác định được nguyên nhân độ trễ hoặc tác động của cache. Kết quả nằm
  trong `build/performance/current-swipes.json` bị ignore. Sandbox không thấy
  session hoặc socket host; phép đo được chạy ngoài sandbox.
- Timeline đang bật ghi bốn touch-down từ source đến kết quả xếp hàng HID là
  1,343 / 0,132 / 0,245 / 0,119 ms, đều `queued=1`. Timeline swap đã hết hạn
  mức 4096 mẫu từ trước lượt đo, nên không thể ghép touch với present mới hoặc
  kết luận nguyên nhân phần trễ còn lại. Cần đo lại trong cửa sổ có swap và
  touch cùng đồng hồ; không thay cấu hình cache dựa trên mẫu này.
- Lượt tiếp theo có bốn swipe đúng trang, 177 frame, không lỗi metrics; JPEG
  thay đổi đầu 549,8 / 442,3 / 229,5 / 334,5 ms, xác nhận trang 658,9 /
  1211,9 / 667,7 / 1210,8 ms. Trong toàn cửa sổ 6,685 s (gồm cả nghỉ), delta
  CPU của luồng chính SpringBoard là 4,84 s, schedstat runnable wait 0,003 s;
  hai luồng backboardd dùng 2,60 và 1,53 s CPU. Mẫu chỉ gồm luồng còn sống ở
  cả hai đầu và không phân định phần việc trong từng swipe. Cần lấy stack hoặc
  profile luồng chính và tương quan touch → swap → panel trong một cửa sổ mới
  trước khi chọn tối ưu; chưa triển khai thay đổi hiệu năng từ phép đo này.
- `perf record -e cpu-clock:u` gắn vào SpringBoard bị host từ chối: cấu hình
  `perf_event_paranoid=4` và tiến trình thiếu quyền perf tương ứng. Không thay
  sysctl hoặc quyền hệ thống; chưa có profile phân biệt mã QEMU và mã dịch.

## Probe swipe tái sử dụng và chuyển ứng dụng

- `scripts/measure_panel_swipes.py` nhận hai ảnh tham chiếu cục bộ, đường dẫn
  JSON kết quả và URL panel. Nó xác nhận cảnh đầu và từng trang đích, ghi lỗi
  và metrics thiếu. Polling JPEG chỉ là proxy server, không phải input-to-glass;
  crop và ngưỡng cố định cần kiểm tra với cảnh đã chọn. Timeout socket tính cho
  từng thao tác nên cửa sổ tám giây không phải giới hạn tổng tuyệt đối. Chạy
  `python3 scripts/test_measure_panel_swipes.py` để kiểm tra ảnh tổng hợp và
  HTTP cục bộ. Hai swipe live đều đúng trang, thu 111 frame, không lỗi metrics;
  ảnh tham chiếu nằm trong thư mục ignored.
- Session GPU 128 MiB đã xác nhận bằng ảnh chuỗi Home → Settings General → Home
  → Files Recents → Home → Settings General. Preferences lần mở lại có PID mới,
  nên chưa xác nhận warm launch. Chưa đo chính xác latency mở app hoặc gesture
  app-switcher. Session đã dừng.

## So sánh trace nhẹ (tiếp theo)

- Hai session GPU 64 và 128 MiB dùng cùng binary QEMU, chỉ bật event full
  flush. Mỗi session ghi một flush do parallel context và không ghi flush do
  hết cache trong lượt 20 swipe. Điều này không loại trừ các ảnh hưởng khác
  của dịch mã hay kích thước cache.
- Mỗi lượt có 20/20 swipe tới đúng trang Home theo ảnh tham chiếu cục bộ. Với
  64 MiB, proxy JPEG thay đổi đầu p50/p95 555,5/1314,0 ms; 179 khoảng frame
  trong giây đầu p50/p95 18,71/145,42 ms. Với 128 MiB, số tương ứng là
  337,2/559,7 ms và 602 khoảng frame 17,73/89,28 ms. Polling chạy đồng thời
  với swipe 0,6 s; cửa sổ một giây gồm thêm 0,4 s sau đó. Đây là quan sát
  server, không phải input-to-glass.
- Widget sẵn sàng khác nhau nên mỗi cấu hình mới một session không đủ để quy
  chênh lệch cho cache. PSS idle median lần lượt 18.510 và 20.099 MiB. Không
  đổi mặc định cache. Số đo, ảnh tham chiếu và script thử nghiệm nằm trong
  `build/performance/tcg-reasons/` bị git bỏ qua, không phải fixture không firmware.

## Phân loại flush TCG và lượt vuốt đầu không trace

- `qemu-10.2-tcg-diagnostics.patch` thêm trace chỉ bật khi yêu cầu cho full
  flush do hết vùng cấp phát hoặc chuyển sang parallel context, và đếm theo lô
  các TB bị invalidation riêng lẻ. Event overflow cũ nay cũng ghi lỗi cấp phát
  ở nhánh xếp hàng flush. Yêu cầu flush không nhất thiết tạo một flush: nhiều
  yêu cầu đồng thời có thể được gộp. Các nguồn full flush khác, kể cả plugin,
  vẫn chỉ ghi event `tb_flush` chung; build user-mode đã thử tắt plugin.
- `idroid_translation_batch` đo thời gian elapsed trong `setjmp_gen_code` theo
  lô 1.024 lần thử, tối đa 128 lô mỗi thread và chỉ khi bật trace; event lô
  invalidation có cùng giới hạn. Nó không gồm lookup, cấp phát và mã hóa
  search metadata, có thời gian bị scheduler ngắt, bỏ lô chưa đủ và `fork` có
  thể kế thừa lô thread-local dở. Tổng giữa thread/process không phải tổng đầy
  đủ hay độ trễ thực tế. Không dùng lượt có trace để so A/B hiệu năng.
- Test không firmware phân biệt flush hết cache 16 MiB với flush do pthread
  chuyển parallel context; đối chứng tổng hợp 64 MiB không flush. Trước khi có
  event đếm chính xác flush do cache, boot GPU 64 MiB có trace ghi 165 full
  flush chung, 293 yêu cầu cấp phát thất bại và một marker parallel; không thể
  ghép một-một các yêu cầu và flush. Sau hơn hai phút vẫn ở logo. Log và ảnh
  nằm trong thư mục ignored.
- Session GPU 128 MiB không trace lên Home khoảng 2 phút 08 giây. Sau khi ổn
  định, 20 lượt vuốt đều xác nhận đúng trang bằng ảnh frame server; lượt lặp
  cũng đúng 20/20. Ở lượt lặp, proxy JPEG thay đổi đầu p50/p95 336,9/441,7 ms;
  602 khoảng frame panel trong giây đầu mỗi vuốt p50/p95 17,22/91,45 ms; vuốt
  kéo dài 0,6 s nên cửa sổ gồm 0,4 s sau đó. Polling bắt đầu đồng thời với POST,
  cách nhau khoảng 100 ms cộng thời gian JPEG/HTTP. Đây là quan sát server,
  không phải input-to-glass. PSS idle median 20.768 MiB,
  PSI some p95 0,29%, swap 0; có watchdog widget. Settings đã hiện General,
  chưa đo chính xác thời gian mở. Vuốt giữ trở về Home nên chưa xác minh bộ
  chuyển app. Lượt 64 MiB đầu có PSS idle median 17.126 MiB, PSI và swap 0;
  hai swipe tới đúng trang, lần thứ ba timeout sau tám giây. Widget Home vẫn
  đang tải, sau đó ảnh chuyển trắng trong khi SpringBoard còn sống và watchdog
  widget tiếp tục. Hai trạng thái chưa tương đương và mới một session mỗi cấu
  hình nên chưa đủ căn cứ đổi mặc định.

## Độ trễ HTTP keep-alive của web panel (2026-12-28)

- Bật `TCP_NODELAY` cho mọi kết nối HTTP của web panel, gồm status, metrics,
  network và control. Trước đó chỉ stream MJPEG bật cờ này; các lần ghi header
  và body riêng có thể chờ delayed ACK. Thứ tự input, kiểm tra request và giao
  thức panel giữ nguyên.
- Sáu lượt A/B xen kẽ với panel giả, mỗi lượt 30 request status, metrics và
  touch trên cùng socket loopback giữ kết nối: median mỗi lượt của status từ
  40,65–40,76 ms xuống 0,085–0,092 ms; metrics từ 40,98–41,01 ms xuống
  0,083–0,090 ms; touch từ 0,278–0,397 ms xuống 0,095–0,102 ms. Đây là thời
  gian HTTP khứ hồi, không phải input-to-glass hay thời gian guest phản hồi;
  tác động tới thao tác phụ thuộc cách trình duyệt dùng lại kết nối và tải thật.
- Đã stage panel mới và đo 50 request status trong session GPU: median/p95
  41,038/43,342 ms trước stage và 0,071/0,238 ms sau stage. Hai session khác
  nhau và chưa xác minh guest ready. Session đã dừng; không xác minh được vuốt,
  chuyển app hay hình ảnh vì CUA báo không có truy cập browser cục bộ.
- Integration socket panel 15 test và control 7 test đều PASS. Test mới kiểm
  tra `TCP_NODELAY` trên socket được accept, keep-alive, reconnect và thứ tự
  pha touch, không dựa vào ngưỡng thời gian.
- Hai biến thể băm jump-cache và prototype scanout tám accumulator bị loại vì
  không cải thiện nhất quán trong phép thử tổng hợp; không giữ thay đổi translator
  hay scanout. Timeline P0 đầu cuối, phân loại flush P1 và A/B animation/app
  thực tế vẫn còn mở; kết quả transport chưa chứng minh vuốt mượt hơn.

## Điều tra cache dịch QEMU (qemu-custom, 2026-12-28)

- Thêm `scripts/build-qemu-x86.sh` được Git theo dõi với cờ C/C++ tường minh `-O3 -march=x86-64-v3 -mssse3` và `--disable-plugins`; script bị ignore trong `build/host-kernel-tools/` chuyển tiếp tới đó. QEMU 10.2 rebuild thành công và `vec_helper.c` được compile với đủ ba cờ. Binary cuối không plugin (`a40b6fc34d4054079aa7f162a39c1f68fe2b55fe7baf34f1e70e997793202ef5`) là output build hiện tại bị ignore. Binary bật plugin trước đó (`cc7badd3…`) chỉ giữ trong `qemu-aarch64-v3` bị ignore để điều tra.
- QEMU 10.2 có đường memfd RX/RW trong `tcg/region.c`, nhưng user-mode mặc định `splitwx_enabled=0`, nên đường này không hoạt động theo mặc định. `fork()` kế thừa TB qua ánh xạ anonymous copy-on-write. Các tiến trình anh em độc lập chưa dùng chung TB. Metadata và mã host có tham chiếu riêng theo tiến trình; chỉ xuất bản memfd sẽ không an toàn. Chưa bật Shared Translation Cache xuyên tiến trình.
- Probe không dùng firmware, 131.000 TB: 16 MiB mất 0,420/0,409/0,443 giây, PSS 43.334 KiB; 64 MiB mất 0,447/0,005/0,004 giây, PSS 62.333 KiB; 128 MiB mất 0,391/0,005/0,004 giây, PSS 62.406 KiB. Đây chưa phải A/B mở app.
- Trong sandbox hạn chế, `scripts/idroid-x86 smoke` lỗi `exec validation helper: Broken pipe` và process_vm_rw trả EPERM. Chạy ngoài sandbox, smoke qua (`IDROID_HOST_KERNEL_MACHO_OK`) và process_vm_rw qua. Bộ translation vẫn exit 1 ở ba trường hợp clone/private-file-table đã biết; Darwin dispatch, DC ZVA, mremap zero alias, panel scan, table lookup, indirect dispatch và bốn biến thể JIT cache-line qua.
- Mặc định session chọn 64 MiB khi cả RAM vật lý lẫn giới hạn cgroup cho phép ít nhất 24 GiB; nếu không giữ 16 MiB. CLI hoặc `QEMU_TB_SIZE` tường minh vẫn ưu tiên. Probe sau rebuild với 131.000 TB: 16 MiB 0,415/0,388/0,355 giây, PSS 45.290 KiB; 64 MiB 0,401/0,005/0,005 giây, PSS 63.074 KiB; 128 MiB 0,318/0,005/0,005 giây, PSS 62.958 KiB. Lifecycle test 26/26 và platform test sau regenerate 14/14 qua. Chưa xác minh A/B mở app guest và chạy bền 30 phút.
- Trace QEMU `trace:translate_block,trace:tb_flush` trên cùng workload tổng hợp ba lượt xác nhận 16 MiB tạo 393.772 TB và flush bảy lần, còn 64 MiB tạo 131.259 TB và không flush. Log trace tạm đã xóa sau khi đếm. Kết quả chỉ ra cache churn của TCG trong probe; không đo độ trễ IPC ikernel, GPU hay panel.
- Hai lượt boot guest GPU thật với `--translation-cache-mib 64` thoát trước Home: launchd (pid 1) gọi `reboot(0xc00)` rồi thoát `0x5200` trong cả hai lượt; panel báo 0 frame. Đã dừng session và helper. Không thể đo mở app hay độ trễ frame; không reset Data guest.
- Kiểm chứng tiếp trên cùng trạng thái guest: lượt thứ ba với bản `x86-64-v3` vẫn thoát trước frame; build mới `-O3 -march=native -mssse3` cũng thoát tương tự. Binary staged cũ `055e4322…` tiếp tục chạy và tạo frame đầu 1488×2266. Rebuild tắt module cho SHA256 giống hệt bản v3 nên không giải thích khác biệt. Cần tách tiếp cấu hình/source build; riêng cờ kiến trúc CPU chưa giải thích được lỗi.
- Rebuild với `--disable-plugins` bỏ phụ thuộc `libgmodule` mới và không còn restart launchd ngay. Sau boot chậm, binary cuối lên Home nhìn thấy ở 1488×2266. Files mở cửa sổ, hiện Browse/On My iPad và nhận chạm chuyển sang Gần đây. Settings cold launch hiện cửa sổ đen rồi về Home; log ghi Preferences bị runningboardd kết thúc với watchdog `0x8badf00d`. Panel đạt 258 frame trong lượt này, nhưng chưa đo A/B input-to-glass hoặc chạy bền 30 phút. Đã dừng session sau test. Cấu hình plugin là yêu cầu tương thích build quan sát được; chưa chứng minh nguyên nhân gốc của reboot khi bật plugin.
- Binary cuối không plugin: smoke qua ngoài sandbox. Bộ translation vẫn exit 1 ở cùng ba trường hợp clone/private-file-table; process_vm_rw và các kiểm tra khác nêu trên qua. `CONFIG_PLUGIN` không được định nghĩa và lệnh compile `vec_helper.c` chứa `-O3 -march=x86-64-v3 -mssse3`.

[English](LINUX_X86_HANDOFF.md) | **Tiếng Việt**

> Hai bản ngôn ngữ cần được cập nhật cùng nhau sau mỗi mốc triển khai/kiểm chứng.
> Các mục lịch sử ghi lại trạng thái tại thời điểm thử nghiệm; chúng không phải
> xác nhận tiến trình hoặc cấu hình hiện đang chạy. Ưu tiên mục mới nhất ở đầu tài liệu.

**Quy ước hiện tại:** cập nhật gộp cả hai bản tài liệu Anh/Việt ngay trong cùng
commit feature/fix có `Signed-off-by` (không tách thành commit doc riêng). Không
đưa firmware, ảnh/log guest hoặc build artifacts vào commit.

## Sửa lỗi mất mạng 50% do trùng bit `dns_epoch` với nanosecond lẻ

- **Nguyên nhân gốc**: Trong `resolve4_linux_dns()` (`kernel/bsd_net.cpp`),
  `dns_epoch` XOR `st_mtim.tv_nsec` với `1ull` / `2ull` rồi dùng
  `if (dns_epoch & 1ull)` / `else if (dns_epoch & 2ull)` để chọn đọc
  `network-dns` hay `/etc/resolv.conf`. Khi `tv_nsec` của file `network-dns`
  là số lẻ (50% xác suất), bit 0 bị triệt tiêu khiến cả hai nhánh bị bỏ qua,
  `nservers == 0` và toàn bộ DNS guest bị lỗi (`exit 10` ở
  `test-linux-network-guest.py`).
- **Bản sửa (`kernel/bsd_net.cpp`)**: Tách việc chọn nguồn đọc sang
  `enum class DnsSource { kNone, kNetworkDns, kResolvConf }`, giữ `dns_epoch`
  chỉ dùng cho invalidation cache.
- **Kiểm chứng**:
  - `./scripts/build-linux-x86.sh`: PASS (14/14 C++20 platform tests, `fwprep`,
    `ikernel` ARM64 tĩnh, `p0probe`, **128/128** Python tests).
  - `python3 scripts/test-linux-network-guest.py`: **5/5** lượt liên tiếp PASS
    (`IDROID_GUEST_RESOLVE4_OK` + `IDROID_GUEST_TCP443_OK`).
  - Đã stage qua `./scripts/idroid-x86 install-runtime` và khởi động lại phiên
    live (`ikernel` PID `721936`, `gpu-host` `721929`, `host-audio` `721935`,
    cổng `8080`).

## Phân tích ping/loss khi tải nặng & tối ưu stack `iovec` trong `socket_message()` (`ede63343`)

- **Đối chiếu Speedtest & đường truyền host**:
  - Speedtest trong Safari guest đạt **91.54 Mbps** down / **92.06 Mbps** up,
    ping rảnh **60 ms**, nhưng ping khi tải nặng lên **504 ms / 550 ms**.
  - Đo trực tiếp trên host Linux (`ping 1.1.1.1`): lúc rảnh `21.5 ms` / `0%`
    loss, nhưng khi chạy 4 luồng tải Cloudflare song song tăng lên `36.9 ms`
    / **`13.3%` packet loss** (nhận 13/15 gói) — cho thấy nghẽn/rớt gói vật lý
    của đường truyền khi bão hòa ~92 Mbps, cộng thêm tải CPU TLS/JS của
    `WebKit.Networking` + `WebContent` dưới QEMU tạo ra phần trễ còn lại.
- **Tối ưu (`kernel/bsd_net.cpp`)**: Thay `std::vector<iovec>` cấp phát heap
  trên mỗi lần gọi `socket_message()` (`sendmsg`/`recvmsg`) bằng buffer stack
  16 phần tử (`kStackIovs = 16`), chỉ dùng heap khi `msg_iovlen > 16`.
- **Kiểm chứng**: `./scripts/build-linux-x86.sh` PASS (14/14 C++20 platform
  tests, `fwprep`, `ikernel` ARM64 tĩnh, `p0probe`, **128/128** Python tests);
  đã stage qua `./scripts/idroid-x86 install-runtime` và khởi động lại phiên
  live (`ikernel` PID `713770`, `gpu-host` `713765`, `host-audio` `713769`,
  cổng `8080`).

## Cache DNS cho Linux & đặt `WebKit.Networking`/`idroid-dns` lên P-core (`86d881be`)

- **Chẩn đoán điểm nghẽn**:
  - Socket TCP/UDP của guest kết nối thẳng ra kernel Linux (không đi qua một
    cổng proxy TCP duy nhất), nhưng toàn bộ **DNS** đi qua `idroid-dns`
    (`127.0.0.1:53` / `com.apple.dnssd.service`) → `net.idroid.resolve4` →
    `resolve4_linux_dns()` → `127.0.0.53:53`.
  - Trước đây mỗi lần tra cứu DNS trên Linux đều tạo socket và gọi `connect()`
    thất bại tới `/dev/socket/dnsproxyd` của Android rồi mới rơi về
    `resolve4_linux_dns()`, và hàm này không có cache nên lặp lại thao tác đọc
    `network-dns` + gửi UDP tới `127.0.0.53:53` cho cùng một tên miền.
  - Ngoài ra `com.apple.WebKit.Networking` (xử lý toàn bộ TLS, HTTP/2, QUIC
    của Safari/WKWebView) và `idroid-dns` vẫn chạy trên `0-19` thay vì P-core
    `0-11`.
- **Triển khai (`90e08ed7`)**:
  - Thêm `kernel/dns_cache.h` (`idroid::dns_cache::Cache`, 64 mục LRU, TTL
    15 giây, chỉ cache kết quả dương tính) và tích hợp vào `kernel/bsd_net.cpp`.
    Khóa cache gồm tên miền viết thường + epoch tính từ `mtime`/`size` của
    `network-dns` (hoặc `/etc/resolv.conf`), đồng thời vẫn kiểm tra
    `dns_publisher_alive()` để đổi mạng/ngắt mạng làm mất hiệu lực cache ngay.
  - Kiểm tra `access("/dev/socket/dnsproxyd", F_OK) == 0` trước khi tạo socket
    `dnsproxyd` trong `resolve4()` để bỏ qua syscall thừa trên Linux.
  - Thêm `com.apple.WebKit.Networking,idroid-dns` vào `IDROID_P_CORES` trong
    `scripts/idroid-x86` và cập nhật
    `tests/host/linux_x86/integration/test_session_lifecycle.py`.
- **Kiểm chứng & test trực tiếp**:
  - `tests/host/dnscachetest.cpp` (`g++ -std=c++20 -O2 -Wall -Wextra -Werror`):
    5/5 PASS.
  - `./scripts/build-linux-x86.sh`: PASS (14/14 C++20 platform tests, `fwprep`,
    `ikernel` ARM64 tĩnh, `p0probe`, và **128/128** Python tests).
  - `python3 scripts/test-linux-network-guest.py`: PASS (`IDROID_GUEST_RESOLVE4_OK`
    và `IDROID_GUEST_TCP443_OK`).
  - Phiên live (`ikernel` PID `699548`, `gpu-host` `699540`, `host-audio`
    `699547`, đang chạy cổng `8080`): xác nhận `idroid-dns` (`699774`),
    `MobileSafari` (`704849`), và toàn bộ 4 tiến trình `com.apple.WebKit.*`
    (`704984`, `705172`, `705175`, `705473`) chạy trên **`0-11`**; Safari mở
    `youtube.com` phát video + hiện biểu tượng loa trong 15 giây
    (`frames 1788 -> 2320`).

## Xuất âm thanh guest ra Linux qua PipeWire/ALSA (`87f9214e`)

- **Nguyên nhân trước đó chưa có âm thanh trên Linux**: Rootfs iPadOS chưa cài
  `Library/Audio/Plug-Ins/HAL/iDroidAudio.driver/` (chỉ có `VirtualAudio.plugin`),
  và `LinuxSession` / `scripts/idroid-x86` chưa truyền `--audio-socket` hay
  đọc luồng `IDAU` từ `ikernel`.
- **Triển khai (`87f9214e`)**:
  - Thêm `tools/linux_x86/host_audio.py` kết nối tới `--audio-socket` của
    `ikernel` (tự động reconnect), kiểm tra header `IDAU` 16 byte (`0x55414449`,
    rate, channels, bits), và stream PCM trực tiếp vào `pw-play` (PipeWire,
    ưu tiên) hoặc `aplay` (ALSA dự phòng). Lưu ý: `pw-play` trên PipeWire
    1.0.5 không nhận `--raw`, chỉ dùng `--rate`, `--channels`, `--format`, `-`.
  - Cập nhật `tools/linux_x86/linux_session.py` (thêm `--no-host-audio`, hiển
    thị trong `status`, dọn dẹp khi `stop`) và `scripts/idroid-x86` (`--audio-socket`).
  - Thêm `tests/host/linux_x86/unit/test_host_audio.py` và test tích hợp trong
    `tests/host/linux_x86/integration/test_session_lifecycle.py` (32/32 test
    audio + session + blur PASS).
- **Triển khai & kiểm chứng trực tiếp (`686708` / `686704` / `686706`)**:
  - Cài `iDroidAudio.driver` do iDroid ký từ `build/downloads/iDroid-beta.apk`
    (SHA256 `e7b3dd37f39c2045d9bd909fe11a2337c289ad2a8de03d158c15ecfa643051c1`)
    vào `/home/bit01/idroid-ipad/root/Library/Audio/Plug-Ins/HAL/iDroidAudio.driver/`.
  - Xác nhận `ikernel: audio link on /tmp/idroid-x86-session/audio.sock`,
    `ikernel: speaker: 48000 Hz, 2 channels, 16 bits`, `host-audio.log` sạch
    không lỗi, và `pw-play --rate 48000 --channels 2 --format s16 -` (PID
    `687632`) đang chạy sống trên PipeWire.

## Đối chứng reload Safari/YouTube & đặt WebKit lên P-core (`ac9b0429`)

- **Trạng thái phiên trước (`650036` / `650032`)**: Khi tiếp tục từ mốc
  Google CAPTCHA, `MobileSafari` (`pid 211`, host `655225`) đã bị
  `runningboardd` kết thúc bởi watchdog `0x8badf00d` và màn hình kẹt ở frame
  `6248` (`◀ Safari` nền đen).
- **Kiểm chứng đối chứng trang JS nặng không CAPTCHA (`663681` / `663679`)**:
  - Khởi động lại sạch và mở Safari: `youtube.com` tải đầy đủ (trình phát
    video, thumbnail, giao diện tiếng Việt) và vượt qua **3 lần reload liên
    tiếp** (`frames 1332 -> 1481 -> 1582 -> 1708`, `dropped=0`) với **0**
    fault/assert `WebContent` hay termination `WebKit` trong `ikernel.log`.
  - Kiểm tra affinity cho thấy `MobileSafari` (`667895`) chạy trên P-core
    `0-11`, nhưng `com.apple.WebKit.WebContent` và `com.apple.WebKit.GPU`
    (là `.appex` nên bị `--p-cores-apps` bỏ qua) vẫn chạy trên `0-19`, dễ trôi
    sang E-core chậm >2× dưới QEMU.
- **Bản sửa (`ac9b0429`)**: Bổ sung `com.apple.WebKit.WebContent,com.apple.WebKit.GPU`
  vào `IDROID_P_CORES` mặc định trong `scripts/idroid-x86` và cập nhật
  `tests/host/linux_x86/integration/test_session_lifecycle.py` (27/27 test tích
  hợp session & blur PASS).
- **Kiểm chứng trực tiếp (`673614` / `673609`, đang chạy ở cổng `8080`)**:
  - Xác nhận `MobileSafari` (`678171`), `com.apple.WebKit.WebContent`
    (`678324`) và `com.apple.WebKit.GPU` (`678535`) đều chạy trên **`0-11`**,
    còn `com.apple.WebKit.Networking` (`678533`) giữ ở `0-19`.
  - Safari tải `youtube.com` sạch (`frames=671`) với **0** fault/termination
    `WebContent` trong `ikernel.log`.
- **Còn lại**: Nghiệm thu tải/reload Google bình thường vẫn cần người dùng tự
  hoàn tất CAPTCHA trong browser guest; `ChronodWidgetExtensionWatchdog`, giới
  hạn flush chỉ qua alias RW, chuyển Wi-Fi vật lý và độ mượt lâu dài vẫn còn mở.

## Tóm tắt công việc hiện tại — đã deploy fix cache line, CAPTCHA chặn nghiệm thu Google

- **Đã bàn giao:** sidebar phải, kế thừa mạng/DNS Linux và probe DNS/TCP443 guest
  độc lập. Những giới hạn mạng/browser đã biết vẫn nằm ở lịch sử bên dưới.
- **Đã sửa:** `acc706bb` đồng bộ I/D cache line QEMU user-mode max về 64 byte,
  khớp commpage Cache64. Regression tự viết chứng minh chạy mã dịch cũ trước
  sửa và chạy đúng sau sửa với cả alias file-backed lẫn mremap RW/RX. Đây là
  bằng chứng sửa substrate; nghiệm thu Safari đầy đủ là cổng riêng.
- **Đã kiểm:** cả bốn biến thể JIT mới qua; smoke Mach-O và probe DNS/TCP443 guest
  qua; toàn bộ 123 test Python Linux qua. Full translation vẫn còn ba lỗi nền
  clone/file-table đã biết; các phần còn lại, gồm regression mới, qua. Không
  tuyên bố toàn bộ mọi test đều qua.
- **Runtime thật:** kernel 650036 / GPU-host 650032; hash binary process khớp
  `055e43220ac49fe2f03652546d8384050faa4c24f94a19f850ea99658b357671`.
  Giữ NVIDIA, cache 256 MiB, encoder cpp, 1488×2266 và mạng Linux.
- **Quan sát guest:** Safari khôi phục một trang challenge; mở favorite Google
  bình thường vẫn thấy CAPTCHA Google. Boot mới có 0 bản ghi fault/breakpoint
  WebContent, 0 bản ghi lỗi vòng đời WebContent và 0 termination WebKit trong
  khoảng quan sát hơn 3 phút sau khi mở Safari. Chưa thể coi đây là xác nhận
  nội dung Google bình thường/reload ổn định vì CAPTCHA đang chặn nghiệm thu.
  Input bàn phím tạm cần hiệu chỉnh; không submit địa chỉ gõ chưa đúng. Không
  hoàn tất hoặc vượt CAPTCHA. Không commit IP/lịch sử tìm kiếm; ảnh/log chỉ ở
  build/webkit-review/ bị ignore.
- **Còn lại:** người dùng hoàn tất challenge trong browser guest bình thường,
  sau đó đo tải/reload Google lặp lại, kiểm fault mới và trang đơn giản đối
  chứng. Giới hạn flush chỉ qua alias RW, watchdog widget, đổi Wi-Fi vật lý và
  độ mượt lâu dài vẫn còn mở.
- **Commit:** điều tra `e3093de9`, bản tóm tắt được yêu cầu `8e5f0a44`, bản sửa
  `acc706bb`, đều có Signed-off-by. Đã dừng input tự động. Mục mới nhất thay thế
  trạng thái trước sửa được lưu ở các checkpoint lịch sử bên dưới.

## Triển khai mới nhất — đã sửa hình học cache JIT; đang đo lại Google

Đã thêm regression tự viết translated_jit_cacheline_test.c. Trước khi sửa code
sản phẩm, maintenance bước 64 thất bại với cả alias shared-file và mremap RW/RX:
vòng 2, offset 32, expected=66 nhưng stale=34, I=D=32. Hai đối chứng theo bước
runtime qua. Patch qemu-10.2-cacheline-64.patch đổi CTR_EL0 user-mode max thành
0x80048004 (I=D=64), khớp commpage Cache64 sẵn có. Không tắt tầng tối ưu JS hay
bỏ assertion.

Rebuild QEMU, cả bốn biến thể regression qua (32 vòng × 16 offset mỗi biến thể).
Full translation suite qua dispatch, process_vm, DC ZVA, mremap alias, panel
scan, table lookup, indirect invalidation và JIT mới; vẫn còn đúng ba lỗi nền
clone/private-file-table đã biết. Probe guest DNS/TCP443 độc lập qua. C compile
-Wall -Wextra -Werror; kiểm apply patch, cú pháp shell và diff qua. Auditor chưa
hỗ trợ C/patch, không tính scan 0 file là thành công.

SHA256 QEMU được chọn:
`055e43220ac49fe2f03652546d8384050faa4c24f94a19f850ea99658b357671`.
Giữ binary cũ tại build/webkit-review/qemu-before-cacheline bị ignore, SHA256
`6f0b7f71e6da44a7db7ed34138678f69096f7d6f1e05620932f7920a0cbb1d80`.
Đã stage runtime, khởi động kernel **650036** / GPU-host **650032**, giữ NVIDIA,
cache dịch 256 MiB, encoder cpp, provider mạng và 1488×2266. Đang kiểm tra lại
Google; milestone này xác nhận sửa substrate, chưa chốt Safari ổn định hoàn toàn.
Xem [RCA/test](webkit-jit-cacheline.vi.md).

## Tóm tắt hiện tại — điều tra Safari/WebKit crash

**Mục tiêu:** sửa WebContent crash khi tải Google, giữ 1488×2266 rồi chạy guest
kiểm tra lại. Theo CodingPlan: tái hiện → test hồi quy → sửa → xác minh; cập
nhật handoff Anh/Việt và commit Signed-off-by sau mỗi mốc. Chỉ push fork/linux,
không gộp branch này vào master/main.

**Đã bàn giao:** sidebar phải responsive (`f54e04e7`), tự kế thừa route/DNS
Ethernet/Wi-Fi Linux (`eb991608`), probe DNS/TCP443 guest độc lập tái lập được
(`f5f2997c`). Đã push cả ba. Safari tải được example.com qua Ethernet. Chưa đo
chuyển Wi-Fi vật lý, DNS libc riêng hoặc độ ổn định browser lâu dài. Lần kiểm
feature gần nhất: 123 test Python Linux, 21 test viewer và bốn script browser qua.

**Runtime:** PID ghi nhận gần nhất kernel 630501 / GPU-host 630497 / viewer
630502 / network provider 630496. NVIDIA, cache dịch 256 MiB, encoder cpp,
1488×2266; kết nối mạng quản lý trong Linux. Trong đợt điều tra crash này chưa
restart, chưa áp runtime patch, chưa gửi input guest tự động mới. Người dùng
đã đồng ý tạm dừng để kiểm tra/restart guest.

**Bằng chứng lỗi:** WebContent dừng tại JSC::JITCode::dfg(), PC 0x19bf59fd4;
process khác fault tại 0x19c16e28c, stack có mã JIT. Test hai ánh xạ tự viết tái
hiện RX+32 chạy mã cũ ngay lần cập nhật thứ hai nếu cache maintenance bước
64 byte. Đối chứng làm mới RX theo bước runtime qua. Commpage ikernel báo
Cache64/line 64 byte nhưng QEMU max hiện có CTR_EL0=0x80038003, I/D line 32 byte.
Đây là sai lệch substrate đã chứng minh, có thể gây crash, **chưa xác nhận đã
sửa Safari**. Giới hạn flush chỉ qua alias RW là vấn đề riêng, không gộp vào fix.

**Bước tiếp theo:** thêm regression lâu dài với alias shared-file và mremap,
xác nhận RED; thêm patch I/D cache line 64 byte hẹp cho user-mode max; rebuild,
xác nhận GREEN và các test substrate/network liên quan. Sau đó deploy giữ
profile hiện tại, tải Google lặp lại, đếm fault WebContent mới và giữ trang đơn
giản làm đối chứng. Không lấy việc tắt tối ưu JavaScript/bỏ assertion làm fix.

**Git tại mốc này:** plan điều tra và hai handoff đã commit `e3093de9`; chưa
thêm fix production hoặc regression lâu dài vào source tracked. Probe thử và
metadata firmware chỉ ở build/webkit-review/ hoặc /tmp. Giữ nguyên những file
bẩn có sẵn không liên quan trong checkout QEMU build. Chi tiết ranh giới/test:
[kế hoạch cache line WebKit](webkit-jit-cacheline.vi.md).

## Điều tra WebKit: tái hiện lệch cache line, chưa chốt sửa Safari

Xác định assertion đầu trong JSC::JITCode::dfg(); lỗi exception sau cũng có frame
JIT. Probe hai ánh xạ tự viết, không firmware, tái hiện RX+32 chạy mã cũ trên
QEMU hiện tại: commpage báo line 64 byte nhưng CTR_EL0 mô tả I/D 32 byte. Bước
maintenance cố định 64 bỏ sót nửa cặp line bản dịch; đối chứng theo bước runtime
qua. Đây là sai lệch L0 cụ thể, chưa phải xác nhận đã sửa Safari. Giới hạn flush
chỉ qua alias RW là vấn đề riêng, không gộp vào bản sửa này.

[Thiết kế/test](webkit-jit-cacheline.vi.md) ghi patch hình học CPU hẹp, đối chứng
RED/GREEN và tiêu chí đo guest. Chưa đổi source sản phẩm hoặc session đang chạy
ở milestone này. Người dùng đã cho phép tạm ngừng để tái hiện và restart.
Metadata firmware/probe binary chỉ ở build/webkit-review/ bị ignore.

## Đã deploy mạng: xác nhận DNS/TCP443 guest và Safari tải được trang

Đã đưa provider và helper DNS có chữ ký của iDroid từ APK local được phép dùng
vào runtime: 59.232 byte, SHA256
`04eb8a60fba68eb0ba5088e6475b07a81383cd5e16819e826efac730f00e8c62`.
Đăng ký qua fwprep, thấy idroid-dns PID **630705**. Đây là helper build sẵn cũ,
không tuyên bố đã build SDK hoặc tương đương đầy đủ source. Backup metadata root,
binary, log và ảnh nằm trong build/ bị ignore hoặc root đã chuẩn bị.

Process thuộc session hiện tại: network **630496**, kernel **630501**, GPU-host
**630497**, viewer **630502**. Giữ NVIDIA, cache dịch 256 MiB, chính sách blur,
encoder cpp và **1488×2266**. API/sidebar thật báo **routed / ethernet / enp4s0 /
resolver_configured=true**. Không thay đổi kết nối/route Ethernet hoặc Wi-Fi
Linux. Một mẫu provider sau 565 giây: CPU 0,0%, RSS 16.136 KiB; không phải
benchmark FPS hoặc overhead tổng quát. Mẫu panel cuối: 3020 frame, đã kết nối,
màn hình bật.

Tách rõ bằng chứng từng lớp:

- DNS và TCP443 native host qua.
- Lệnh opt-in mới `python3 scripts/test-linux-network-guest.py` build Mach-O tự
  viết, không firmware/SDK, bằng GNU arm64 binutils; dùng root/scratch/lease riêng.
  Qua `IDROID_GUEST_RESOLVE4_OK` và `IDROID_GUEST_TCP443_OK`, đích example.com.
  Đây là kiểm tra bridge resolver và TCP443, **không phải TLS, libc getaddrinfo
  hoặc daemon DNS firmware**. Probe thử đầu thiếu một ký tự độ dài tên sysctl,
  tạo lỗi TCP giả và bị loại. Bản commit tính độ dài bằng label assembly và
  kiểm tra IPv4 khác 0 trước khi kết nối.
- Safari firmware thật đã tải và hiển thị trang tài liệu example.com sau khi
  xem ảnh xác nhận địa chỉ đúng rồi mới bấm Go. Chưa chụp độc lập scheme URL;
  không gọi probe TCP là test TLS. Google khôi phục ban đầu cũng hiển thị rồi
  WebContent bị brk/segfault (PC 0x19bf59fd4, 0x19c16e28c). Độ ổn định browser
  vẫn còn lỗi dù trang đơn giản đã tải được. Không vượt cảnh báo chứng chỉ.
- Chưa xác nhận lại Maps hết offline/hiển thị tile trong boot này. Chưa kiểm tra
  độc lập DNS libc, browser lâu dài, mạng chỉ IPv6 hoặc chuyển Ethernet→Wi-Fi
  vật lý. Snapshot Wi-Fi/VPN/direct/offline và chính sách handover có test tự
  động. Wi-Fi host vẫn chưa kết nối theo lựa chọn quản lý mạng trong Linux.

Feature đã qua 123 test Python Linux, 21 test viewer và bốn script browser.
Probe guest cuối qua, compile/audit Python script qua (1 file); audit package
qua 21 file. Assembly đã thực sự assemble/chạy, không tính audit 0 file là qua.
Không tuyên bố animation mượt hơn. Đã dừng input tự động; guest đang ở Safari
trang example.com, người dùng có thể thao tác lại.
Xem [vận hành và giới hạn](linux-network-inheritance.vi.md).

## Feature: tự kế thừa route và DNS Ethernet/Wi-Fi của Linux

Đã viết provider host-network thuộc session, chạy độc lập viewer. Theo dõi
source/route IPv4 thực của Linux, phân biệt Ethernet/Wi-Fi vật lý, giữ VPN/
unknown riêng và ghi atomic đúng hợp đồng network-v4/network-dns hiện có.
POSIX lock được kiểm bằng F_GETLK từ process khác, chặn publisher cũ/trùng.
Khi đổi mạng, xóa resolver cũ trước khi công bố route mới; không thêm DNS public.
Host thực dùng 127.0.0.53 và được giữ nguyên. Có route chưa phải đã xác minh
Internet hoạt động trong guest.

LinuxSession quản lý/dừng provider cả khi web-port=0; đã test rollback, crash
và release lease. Có `--no-host-network` cho debug. Sidebar đọc trạng thái mạng
qua API chỉ loopback, không có endpoint thay đổi kết nối. Package export lazy
để CLI provider đã staging không cần Pillow.

Kiểm tra: **123 test Python Linux x86 qua**, **21 test Python viewer qua**, bốn
script browser input/recovery/location/network qua. Compileall và CodingPlan
audit (21 file, không lỗi/cảnh báo) qua. Đã sửa theo output thực: ip -j -4 address
không có link_type, dùng sysfs device/type để nhận Ethernet. Có test đỏ trước
khi sửa nhận diện và trước khi tách dependency Pillow; test domain bắt thêm lỗi
bool bị coi là IP integer. Người dùng đã cho phép tạm ngừng để cài helper DNS
còn thiếu, restart và kiểm tra Maps/Safari. Chưa đánh dấu Internet guest đã qua
ở commit này. Xem [thiết kế và ma trận test](linux-network-inheritance.vi.md).

## Feature: chuyển điều khiển viewer sang cạnh phải

Đã chuyển toàn bộ phím chức năng, trạng thái kết nối và Location sang cạnh
guest. Guest nằm trong viewport, sidebar cuộn riêng. Giữ handler và độ phân
giải render 1488×2266. Deploy bằng cách thay riêng viewer thuộc session (PID
624285); không restart kernel 612294, không gửi input vào Maps đang chạy.

Kiểm tra browser thật: ở 1280×720, ảnh guest cao 688 px, sidebar rộng 320 px,
trang không tràn dọc; mở các ô tọa độ thủ công vẫn thấy điều khiển. Ở 420×720,
sidebar nằm trong x=236..412, y=8..712, cuộn riêng và chiều rộng trang giữ
420 px. Đã trả viewport về mặc định. Ba script browser input/recovery/location
đều qua. Maps vẫn báo offline; đây là vấn đề tích hợp mạng còn mở trong
[kế hoạch](linux-network-inheritance.vi.md). Người dùng chốt tự dùng mạng
Ethernet/Wi-Fi đang hoạt động; kết nối và quản lý mạng trong Linux.

## Đã deploy location: guest hoạt động; Linux đã cấp quyền, đang chờ tọa độ

Restart theo xác nhận người dùng, giữ NVIDIA GPU, cache dịch 256 MiB, chính
sách blur và **1488×2266**. Kernel/GPU-host hiện tại: **612294 / 612292**.
Viewer port 8080 có điều khiển location mới với `--host-location`. Đã xem ảnh
xác nhận Home; mẫu cuối có 856 frame, encoder cpp. Đây là kiểm tra sẵn sàng,
không phải benchmark tốc độ mở app/animation mới. Đã dừng input tự động;
người dùng có thể thao tác lại.

Cài helper có chữ ký của iDroid từ `assets/daemons/idroid-location` trong APK
đã có sẵn được phép dùng (75.632 byte, SHA256
`524cf2527ba511b60e5354d2e40eec15cb44cbb0ffa087b69ae30e1189e7ae9b`).
Đăng ký bằng `fwprep job -root ...`; xác nhận tiến trình helper **612494** và
locationd **613587**. Đây là binary build sẵn cũ; interface sysctl/entitlement
khớp source hiện tại, nhưng chưa xác nhận CoreLocation đầu-cuối vì chưa có fix
hợp lệ và chưa kiểm tra trong app. Không tuyên bố đã build SDK hay binary hoàn
toàn tương đương source. Binary, backup metadata root và ảnh không vào git.

Đã cài desktop identity riêng `idroid-linux.desktop`. GeoClue ban đầu báo
**Geolocation disabled for UID 1000**. Sau khi người dùng xác nhận riêng, bật
`org.gnome.system.location enabled=true`. Adapter thật hiện mở được và báo
**source=linux, state=no_fix, link_connected=true, delivered=0**. Còn thiếu phép
đo vị trí hợp lệ từ Linux, không còn vướng cài package/quyền tài khoản trước đó.
Không tự điền tọa độ, sửa allowlist hay thêm dịch vụ fallback bên ngoài.

Chế độ thủ công, validation và dừng đã qua test HTTP và socket Unix thật cùng
UID bằng dữ liệu tự tạo, tách khỏi guest. Không đưa vị trí giả vào guest đang
sử dụng. Cộng lần chạy 95 test trước và 1 test transport mới: **96 test Linux
qua**; 21 test Python viewer và ba script browser cũng qua. Bàn phím/chuột,
wireless, camera và mic vẫn là các bước tiếp theo trong
[kế hoạch](linux-host-peripherals.vi.md), chưa được đánh dấu đã triển khai.

## Triển khai location: mặc định Linux, có nhập thủ công bên ngoài

Đã viết domain/port/service, adapter GeoClue duy trì D-Bus và transport IDBT/IDLC
Unix có sẵn. Viewer chọn Linux mặc định hoặc tọa độ WGS84 thủ công, có kết nối
và dừng. Khởi động ở trạng thái tắt, chỉ đăng ký GeoClue khi bật nguồn Linux.
Không lưu tọa độ hoặc trả tọa độ trong API trạng thái. Generation loại kết quả
đến muộn sau khi dừng/đổi nguồn; phép đo cache giữ nguyên timestamp.

Bật tính năng bằng `session start --host-location` với web port khác 0; nối cả
battery socket của kernel và location socket của viewer loopback. Docker remote
mặc định không được điều khiển vị trí host. IDBT đầu tiên giữ chính sách pin AC
mô phỏng hiện tại, không phải số đo pin Linux.

Kiểm tra: **95 test Python Linux x86 qua**, **21 test Python viewer qua**, cả ba
script browser qua; compileall, cú pháp shell, diff check và CodingPlan audit
(14 file, không lỗi/cảnh báo) qua. Đã có test đỏ rồi sửa lỗi số nguyên quá lớn
và lỗi jitter làm timestamp tọa độ cache thay đổi. Người dùng đã cài hai gói
GeoClue; xác nhận đã cài nhưng AvailableAccuracyLevel vẫn bằng 0. Không tự điền
vị trí hay gọi dịch vụ định vị ngoài. Root còn thiếu idroid-location. Người dùng
đã cho phép tạm dừng để deploy/restart; chưa xác nhận CoreLocation trong guest ở
milestone này. Xem [kế hoạch](linux-host-peripherals.vi.md).

## Ngoại vi host: chốt nguồn vị trí và thiết kế triển khai

Người dùng chốt lấy vị trí từ dịch vụ hệ thống Linux, có thêm lựa chọn nhập tọa
độ thủ công bên ngoài guest. Yêu cầu này thay thế lựa chọn chỉ nhập thủ công.
Bàn phím/chuột/camera/mic gắn với host tách riêng Bluetooth.
[Bản thiết kế](linux-host-peripherals.vi.md) ghi hợp đồng, file/class, chiều phụ
thuộc, ma trận kiểm thử và nghiên cứu dịch ARM trước khi sửa code sản phẩm.
Host chưa có camera và GeoClue chưa có fix; kiểm kê chưa phải xác nhận hoạt động
trong guest. Chưa restart hoặc gửi input tự động vào guest trong đợt này.

## Kết quả đang triển khai: thử nghiệm jump-cache (`e5de5bd5`)

- Đã deploy QEMU được chọn, SHA256 `/proc/590925/exe` khớp
  `6f0b7f71e6da44a7db7ed34138678f69096f7d6f1e05620932f7920a0cbb1d80`.
  Kernel 590925 / GPU-host 590923; NVIDIA, policy P-core, code cache dịch/
  surface RAM 256 MiB, cache version 2719, policy blur, 1488×2266, encoder
  cpp. Thay đổi translator được chọn là bảng jump lookup user-mode; fast path
  TBL nhiều register vẫn tạm hoãn.
- Build/stage runtime, Mach-O smoke và kiểm tra live Home/Settings/Files qua.
  Ảnh cuối đã xem là Home. Guest vẫn chạy cổng 8080; đã ngừng input tự động,
  người dùng có thể thao tác lại.

### So Settings bằng script: một tiến trình mới mỗi binary

Endpoint yêu cầu khớp trang General, chạm thật vào About rồi khớp About ổn định,
tránh nhận nhầm snapshot mở app là phản hồi tương tác. So JPEG vùng bên phải,
bỏ status bar, yêu cầu ổn định 0,2 s. Đây vẫn là proxy hình ảnh/tương tác phía
server, không phải input-to-glass trình duyệt.

| Phép đo | QEMU gốc | QEMU jump-cache được chọn |
| --- | ---: | ---: |
| Khớp hình General | 14,309 s | 14,746 s |
| Mở app rồi khớp About sau tương tác | 20,721 s | 20,373 s |
| CPU main thread đã lấy mẫu tới About | 19,086 s | 17,485 s |
| Main thread chờ runqueue | 0,0168 s | 0,0254 s |

- CPU giảm trong cặp này nhưng mở giao diện **chưa** nhanh hơn đáng kể.
  Cold launch Settings vẫn chậm. Khác tuổi boot/hoạt động daemon, chỉ một lượt,
  nên chưa kết luận speedup chung. Người dùng đã đổi trạng thái mạng guest
  giữa các lượt thăm dò trước; không dùng chúng thay cho cặp script cuối.
  Script đo không sửa giá trị Settings guest.
- Một lượt calibration gặp App Store/offline ngoài cảnh dự kiến và đã dừng;
  lượt khác gặp Settings còn khởi tạo. Không dùng hai lượt làm timing evidence.
  Sau khi người dùng tạm dừng lần nữa, đã xem xác nhận General/About reference
  trước phép so script. Ảnh sai cảnh được giữ riêng khỏi kết quả này.
- Files PID 596876 hiển thị Browse/Trên iPad trống. Nội dung đầy đủ xuất hiện
  trong ảnh mốc 12 s, so với 14 s của lượt QEMU cũ trước đó (chụp mỗi hai giây,
  không phải thời điểm ready chính xác). CPU main thread trong cửa sổ quan sát
  9,199 s so với 11,348 s. Hai lượt khác điều kiện boot, chưa phải benchmark
  matched nhiều lần.
- Không thấy kết thúc Preferences/Files hoặc guest/host fault trong cửa sổ log
  quan sát của boot được chọn. Lỗi progressd trước vẫn chưa rõ; việc không lặp
  ở đây không chứng minh TBL gây lỗi. Vẫn có Stocks/WorldClock
  ChronodWidgetExtensionWatchdog và jetsam nền. Chưa sửa hết watchdog/lỗi hình.
- Snapshot panel trước gesture Home cuối: 1653 frame, dropped_frames=0, cpp.
  Không dùng số này kết luận FPS animation hay độ mượt end-to-end.

### RAM và công việc còn lại

- Năm mẫu đầy đủ ở đối chứng boot lâu: median PSS **13.535,51 MiB**, mẫu cuối
  84 process/1579 thread. Năm mẫu đầy đủ ở boot được chọn:
  **19.090,33 MiB**, 133 process/2199 thread. Tập process/tuổi boot khác nhiều,
  không gán chênh PSS cho jump cache. Ngân sách RAM matched **chưa** nghiệm thu.
- Riêng Preferences đều 31 thread: PSS 481,72 → 531,22 MiB. Jump table cấp
  thêm 192 KiB mỗi thread giả lập; phép nhân này không giải thích toàn bộ
  chênh PSS đã thấy. Có tùy chọn compile `-DTB_JMP_CACHE_BITS=12` cho profile nhỏ.
- Ưu tiên tiếp: profile binary được chọn để xác minh lookup/sinh mã còn tốn
  bao nhiêu, đo lặp cùng tuổi boot/tập process và soak trước khi thay thuật toán
  dispatch rộng hơn. Endpoint tương tác Settings vẫn khoảng 20 s; chưa đánh
  dấu đạt mục tiêu mượt hoặc tăng watchdog timeout để làm qua.
- Evidence cuối, script, ảnh, mẫu RAM và perf data riêng vẫn ignored tại
  `build/performance/jump-cache/` và `build/performance/app-launch-review/`.
  Source/test patch và hai bản ngôn ngữ có commit Signed-off-by trên `linux`.

## Candidate được chọn: mở rộng jump lookup, giữ hành vi TBL gốc

- Tạm hoãn SSSE3 nhiều bảng: có lợi throughput tổng hợp nhưng chưa chứng minh
  mở app nhanh hơn; lỗi progressd ở runtime mới chưa giải thích được sau một
  lượt QEMU cũ không lỗi. Khôi phục patch một bảng gốc; giữ test mở rộng và
  benchmark để điều tra tiếp. Không gọi mức giảm toán tử 33–48% là lợi ích
  app đang được triển khai.
- Thêm `qemu-10.2-user-jump-cache.patch`: jump lookup user-mode 4096 → 16384
  entry, giữ tag/hash/invalidation, default system-mode 4096 và tùy chọn compile
  `-DTB_JMP_CACHE_BITS=12` cho profile ít RAM. Áp dụng cùng các patch hiện có
  lên QEMU 10.2.0 trước build.
- Thêm test tự viết `translated_indirect_dispatch_test.c`, đăng ký runner và
  cleanup. Checksum indirect call, invalidation khi ghi sau execute, thay
  MAP_FIXED và fork-private code đều qua baseline/candidate. `--benchmark`
  xuất timing cold/warm; regression không dùng timing assertion.
- So riêng với QEMU gốc, 12 lượt xen kẽ mỗi binary, cùng fixture ARM64/host
  CPU 0: warm median với 64/1024/4096/16384 target thay đổi
  **-1,0%/+1,1%/+4,0%/-22,7%**. Tập lớn giảm 115,924 → 89,660 ms;
  ghi đầy đủ tradeoff tập nhỏ. Cold median 16384 target: 50,303 → 50,760 ms,
  không có lợi cold codegen. Mọi checksum khớp. Cần đo live trước kết luận app.
- Regression translation còn ba lỗi clone/private-files đã biết; process_vm,
  DC ZVA, mremap, scanout, TBL và dispatch mới qua. Shell syntax/whitespace,
  reverse-apply hai patch qua. Thêm guard override cuối cho binary giống byte:
  `6f0b7f71e6da44a7db7ed34138678f69096f7d6f1e05620932f7920a0cbb1d80`.
- RAM đối chứng cũ: năm mẫu đầy đủ, median PSS 13.535,51 MiB; mẫu cuối
  84 process/1579 thread. Cấp phát thêm theo số thread này khoảng 296 MiB.
  Phải đối chiếu tập process/tuổi boot khi so PSS; chưa nghiệm thu RAM matched.
- Ở mốc này candidate đã build, chưa deploy. Evidence:
  `build/performance/jump-cache/`; thử nghiệm gộp TBL trước giữ riêng tại
  `with-multi-table/`.

## Profile CPU: lookup translation block là nút thắt mở app đã đo được

- Người dùng chạy profiler sudo chỉ đọc vì agent không nâng quyền qua được
  hạn chế perf/no_new_privs. Thu main thread Settings 580421 trên QEMU cũ đối
  chứng (kernel 575005), 20 s, cycles:u ở 99 Hz, không mất mẫu. Profile/report
  ignored tại `build/performance/app-launch-review/`; không đổi cấu hình bảo mật.
- Mẫu phẳng: QEMU native 70,33%, mã JIT 23,95%, GLib 3,10%, libc 2,50%.
  `helper_lookup_tb_ptr` 14,57%, `qht_lookup_custom` 9,72%, `tb_lookup_cmp`
  2,93%: **27,22%** ở dispatch/lookup block. Sinh mã cũng tốn thời gian:
  liveness_pass_1 6,56%, tcg_reg_alloc_op 3,22%, tcg_gen_code 2,40%.
  Đây là mẫu main thread, không phải hạch toán toàn hệ thống.
- Lượt đối chứng không có lỗi progressd trong cửa sổ quan sát; một lượt chưa
  chứng minh hoặc loại trừ hồi quy TBL. Giữ lỗi trước ở trạng thái chưa rõ.
  Không dùng lượt có profiler làm A/B latency.
- Thử nghiệm L0 tiếp theo có giới hạn: direct jump cache QEMU hiện chỉ 4096
  entry mỗi CPU. Thử 16384 cho user-mode, giữ tag, atomic publication,
  hash/invalidation và default system emulation. Code cache dịch vẫn 256 MiB;
  giữ nguyên độ phân giải/watchdog. Phần cấp phát thêm 192 KiB mỗi thread
  giả lập, khoảng 388 MiB với 2070 thread guest đã đếm; cần đo RAM thực tế.
- File/hợp đồng: patch QEMU mới tại `tools/linux_x86/patches/`, test tổng hợp
  tự viết `translated_indirect_dispatch_test.c` tại `tests/host/linux_x86/`,
  đăng ký trong `scripts/test-linux-x86-translation.sh`. Không đổi link/syscall.
  Ma trận: checksum indirect call, timing warm/cold theo số target, self-modify
  code, thay MAP_FIXED, fork isolation, regression translation hiện có.
  Benchmark trước, chỉ giữ nếu có lợi đo được và RAM trong giới hạn, rồi đo app.

## Kiểm tra live đầu tiên cho QEMU TBL/TBX (`ae2740b1`)

- Cài QEMU mới nguyên tử qua `idroid-x86 install-runtime`, Mach-O smoke qua,
  restart kernel 567538 / GPU-host 567536 bằng runtime binaries. SHA256 của
  `/proc/567538/exe` khớp `8d30d607...a8ba2`. Giữ NVIDIA, P-core placement,
  cache/surface RAM 256 MiB, cờ blur và 1488×2266. Home đã hiển thị sau boot.
- Settings mới PID 572099 hiển thị General trong ảnh 16 s; tại 14 s còn đen.
  Lượt binary cũ cũng có General đầy đủ tại 16 s. Main-thread CPU/runqueue
  trong khoảng quan sát 22 s: mới 18,037/0,048 s, cũ 15,848/0,015 s.
  Chưa chứng minh mở app nhanh hơn.
- Files mới PID 573663 có Browse và “Trên iPad trống” tại 20 s. Main-thread
  CPU/runqueue 10,191/0,024 s, cũ 11,348/0,261 s. Điều kiện boot/daemon khác
  nhau nên chưa gán khác biệt cho helper. Không app nào bị kết thúc trong cửa
  sổ quan sát; panel cpp, dropped_frames=0. Không sửa file hoặc giá trị Settings.
- Boot mới vẫn có Stocks/WorldClock ChronodWidgetExtensionWatchdog và jetsam
  nền. ClassKit `progressd` bị SIGSEGV khi mở Settings. Quan hệ với thay đổi
  này **chưa xác định**; không gọi runtime sạch lỗi. Bước tiếp kiểm tra đối
  chứng bằng QEMU cũ.
- ASan+UBSan trên helper trích nguyên hàm cũng qua đủ 147.456 ca. Ảnh, mẫu,
  log và checksum live ignored tại `build/performance/app-launch-review/`.
  Timing thuộc server/khoảng quan sát, không phải input-to-glass hoặc FPS.

## Kiểm chứng tối ưu TBL/TBX nhiều register; chưa deploy ở mốc này

- Mở rộng patch helper QEMU 10.2 SSSE3 hiện có cho 2–4 register bằng mask
  high-nibble tách biệt và PSHUFB. Giữ đường chuyên biệt một register và scalar
  fallback. Giữ đúng vòng V31→V0, alias input và xóa upper của D-form.
  Không patch framework guest.
- Bổ sung test translated toàn bộ index tại `translated_table_lookup_test.c`
  và benchmark không firmware `translated_table_lookup_benchmark.c` trong
  `tests/host/linux_x86/`. Compile với
  `aarch64-linux-gnu-gcc -O2 -static -Wall -Wextra -Werror`, chạy cùng binary
  trên QEMU cũ/mới. Benchmark xuất tám dòng JSON checksum/timing, 10 triệu
  thao tác mỗi ca; timing không dùng làm assertion trong CI.
- Chạy xen kẽ hai binary, 12 lượt mỗi bản, host CPU 0. Median giảm:
  TBL/TBX hai bảng **40,4%/33,6%**, ba bảng **35,0%/32,9%**, bốn bảng
  **35,0%/48,1%**. Mọi cặp checksum khớp. Control một bảng thay đổi
  -0,6%/+1,2%. Đây là timing toán tử tổng hợp, không phải speedup mở app.
- Helper production trích nguyên hàm vào harness native qua 147.456 ca với
  cả `-mno-ssse3` và `-mssse3`; test ARM64 translated qua trên QEMU cũ/mới.
  Reverse-apply patch check và rebuild QEMU qua.
- Suite Python Linux x86 đủ 69/69 qua. Translation ngoài sandbox ở cả hai
  binary còn cùng hai lỗi shared-clone và lỗi private-files; process_vm,
  DC ZVA, mremap, scanout, table lookup qua. Lượt sandbox đầu chặn thêm
  process_vm nên không dùng làm kết quả regression host. Lệnh unittest
  discover ban đầu tìm thấy 0 test; đã chạy lại đủ 23 module/69 test tường minh.
- SHA256 QEMU mới:
  `8d30d607d0799697f11b5d974fd9614ef68940b1072773ec7eddb3ad390a8ba2`;
  binary cũ/runtime:
  `130111d19bd8862a65031ae452c904909d38488a234523f62d7b43da2750babc`.
  Ở mốc này session cũ vẫn chạy; bước tiếp deploy và kiểm thử guest.
- Evidence ignored tại `build/performance/table-lookup/`: `summary.json`,
  các mẫu xen kẽ, helper harness và regression logs.

## Review tiếp độ chậm mở app: số đo CPU và kế hoạch translator có giới hạn

- Tái hiện cold launch Settings với Preferences mới (559451). Trong khoảng
  22 s đầu, main thread dùng 15,848 s CPU, chỉ chờ runqueue 0,015 s. Ảnh tại
  10 s còn đen; tại 20 s có General. Đây là khoảng quan sát, không phải thời
  điểm app-ready chính xác.
- Lượt chẩn đoán riêng gửi SIG30 chỉ tới main thread cho thấy guest tiến triển
  qua nhiều framework. Không dùng lượt có lấy stack để so latency. Host chặn
  perf/strace attach; giữ nguyên quyền hệ thống. Một lượt trước không thực sự
  kết thúc Preferences vì collector chỉ liệt kê con của một thread launchd;
  đó là lượt warm, loại khỏi kết luận cold launch. Đã sửa collector truy vấn
  toàn bộ process có launchd là parent.
- Review thấy tối ưu SSSE3 TBL/TBX hiện chỉ hỗ trợ một bảng 16 byte. Trường
  hợp 2–4 bảng còn chọn register từng byte bằng scalar. Đây là chi phí translator
  có thể đo/tối ưu; **chưa** xác nhận là nguyên nhân chính Settings chậm.
- Kế hoạch: giữ ở L0, mở rộng patch QEMU hiện có tại
  `tools/linux_x86/patches/qemu-10.2-tbl-ssse3.patch`. Chọn mỗi bảng 16 byte bằng
  PSHUFB và mask index tách biệt, đọc đủ input trước khi ghi destination, giữ
  fallback không SSSE3. Không đổi hợp đồng link/syscall, firmware, độ phân giải,
  dung lượng cache hay watchdog.
- Ma trận test: toàn bộ index byte, 1–4 register, TBL/TBX, D/Q, alias
  destination/index/table, bảng vòng V31→V0, xóa upper D-form, benchmark hai
  translator có checksum. Mở rộng test substrate tổng hợp sẵn có, chạy regression
  translation, rồi đo lại mở app. Không suy speedup app từ microbenchmark helper.
- Dữ liệu thô ignored tại `build/performance/app-launch-review/`.

## Triển khai GPU runtime sau merge (`libreims_vgpu.so` cache `2719` + `gpu-host` shm RPC) và reboot toàn bộ

- Đã build incremental offline toàn bộ GPU stack sau merge từ
  `build/sync-main/src/{reims-vgpu,metal2vulkan}` (`reims-vgpu` tại `9ddba41` có
  `pool_add_fd`, `metal2vulkan` tại `2c6ba9e` với cache version **2719**, preload
  hot render-record manifest và cache dịch mã giới hạn trong RAM) bằng toolchain
  riêng `nightly-2026-11-03` và `build/gpu-sysroot`.
- Đã build lại `gpu-host` qua `./scripts/build-linux-gpu-host.sh` với GCC mặc
  định `-Wall -Wextra -Werror` (sạch hoàn toàn sau bản sửa `kernel/gpu_shm_rpc.h`
  ở `56e7f868`), stage `gpu-host`, `reims-vgpu-compile` và `libreims_vgpu.so`
  vào `~/.local/share/idroid-x86/runtime/{bin,lib}`, chạy
  `./scripts/idroid-x86 install-runtime`, và reboot toàn bộ phiên GPU live
  (`ikernel` PID `549389`, `gpu-host` PID `549387`, NVIDIA ICD,
  `GPU-host P-cores: 0-11`, cache/surface RAM 256 MiB, 1488×2266, encoder `cpp`,
  đang chạy tại `http://127.0.0.1:8080`).
- **Kiểm chứng trực tiếp**:
  - Xác nhận **10 kênh Shared-Memory SPSC GPU RPC** (`/memfd:idroid-gpu-rpc`)
    đang hoạt động trong `/proc/549387/maps`, thay thế round-trip socket `AF_UNIX`
    cho lệnh GPU có thứ tự.
  - Xác nhận Home và ứng dụng render sạch (`dropped_frames=0`, không lỗi hình)
    ở lượt boot đầu tiên sau khi nâng cache lên `2719`:
    - **Files** (`553775`, `0-11`): đổi frame đầu `203.1 ms`, ổn định `12.45 s`
      (`119` frames, `med_encode=4.21 ms`, `med_queue=0.057 ms`).
    - **Notes / MobileNotes** (`554253`, `0-11`): đổi frame đầu `203.7 ms`,
      ổn định `13.20 s` (`97` frames; bao gồm dịch shader lần đầu cho cache
      `2719`); `StocksWidget`/`WorldClockWidget` giữ trên `12-19`.
    - **Files (warm)**: đổi frame đầu `203.1 ms`, ổn định `3.38 s` (`75` frames).
- **Ghi chú**: Lượt boot đầu tiên trên cache `2719` tạo mới cache shader/render
  record; các lần mở app/reboot sau sẽ hưởng lợi từ cache `2719` và preload đã
  lưu. Thời gian cold launch hiện vẫn bị chi phối chính bởi dịch JIT lần đầu của
  `qemu-aarch64` trên từng tiến trình.

## Đặt E-core tổng quát cho widget (`--e-cores-widgets`) và cửa sổ readahead mở app (`--launch-readahead-ms`) (`21ed18c1`)

- **Đặt toàn bộ `.appex` widget/poster/intents lên E-core (`--e-cores-widgets`)**:
  - Kiểm tra thực tế cho thấy hơn 10 extension `.appex` widget/poster/intents vẫn
    chạy trên `0-19` (tranh P-core lúc boot và lúc mở app) vì không nằm trong danh
    sách cứng 8 mục `--e-cores` của `scripts/idroid-x86`.
  - Thêm `launch_boost::is_background_widget_extension()` trong `kernel/launch_boost.h`
    và cờ `--e-cores-widgets` trong `kernel/main.cpp`, `kernel/proc.h`, `kernel/proc.cpp`.
    Khớp `WidgetRenderer_*` và các `.appex/` có tên chứa `Widget`, `Poster` hoặc
    `Intents`, không ảnh hưởng extension tương tác (bàn phím, share sheet, FileProvider).
    `--p-cores` và `--e-cores` tường minh vẫn có ưu tiên cao hơn.
  - Thu gọn `IDROID_E_CORES` mặc định trong `scripts/idroid-x86` còn `chronod` và
    bật `--e-cores-widgets`.
- **Cấu hình cửa sổ readahead khi mở app (`--launch-readahead-ms`)**:
  - `LaunchFileWindow` trong `kernel/readahead.h` trước đây cố định `1500 ms`
    (`kLaunchWindowNs`), hết hạn trước khi cold launch dưới QEMU (10–17 s) kịp
    `mmap` `Assets.car`, font và gói tài nguyên.
  - Thêm `readahead::set_launch_window_ms()` (giới hạn `[0, 60000]` ms, giữ mặc
    định `1500 ms` và trần ngân sách `24 MiB`) cùng cờ `--launch-readahead-ms`
    trong `kernel/main.cpp`; `scripts/idroid-x86` đặt `IDROID_LAUNCH_READAHEAD_MS`
    mặc định `15000`.
- **Kiểm chứng**:
  - `tests/host/cputopotest.cpp` (`g++ -std=c++20 -O2 -Wall -Wextra -Werror`):
    PASS (4 test mới cho `is_background_widget_extension` / `select_exec_cluster`).
  - `tests/host/readaheadtest.cpp` (`g++ -std=c++20 -O2 -Wall -Wextra -Werror -Wno-unused-function`):
    PASS (5 test mới cho cấu hình/kẹp biên/tắt cửa sổ readahead).
  - `./scripts/build-linux-x86.sh`: PASS — 14/14 C++20 platform tests, `fwprep`
    native, `ikernel` ARM64 tĩnh, `p0probe`, và 69/69 Python tests.
  - Phiên GPU live (`ikernel` PID `408527`, `gpu-host` PID `408524`, NVIDIA ICD,
    `GPU-host P-cores: 0-11`, cache/surface RAM 256 MiB, 1488×2266, encoder `cpp`):
    - Xác nhận tự động đặt E-core (`12-19`) cho `CollectionsPoster`,
      `MercuryPosterExtension`, `PhotosPosterProvider`, `FindMyWidgetItems`,
      `HealthBalanceWidget`, `StocksWidget`, `WorldClockWidget` và `chronod`.
    - Xác nhận đặt P-core (`0-11`) và render sạch (`dropped_frames=0`):
      **Files** (`413594`, đổi frame đầu `202.9 ms`, ổn định `12.45 s`, `105` frames),
      **Notes / MobileNotes** (`414041`, đổi frame đầu `203.0 ms`, ổn định `10.49 s`,
      `97` frames), và **Files warm** (đổi frame đầu `203.0 ms`, ổn định `3.08 s`,
      `73` frames; phiên đang chạy sống ở `605` frames trên cổng `8080`).
- **Giới hạn**: Quan sát một lượt sau triển khai, chưa chạy cặp A/B đối xứng nên
  không khẳng định phần trăm tăng tốc.

## Kiểm chứng trực tiếp trên guest cho `--p-cores-apps` và P-core của `gpu-host`

- Đã stage `ikernel` và `fwprep` mới bằng `./scripts/idroid-x86 install-runtime`
  và qua bài test Mach-O live (`./scripts/idroid-x86 smoke` →
  `IDROID_HOST_KERNEL_MACHO_OK pid=100`, `cpu_topo: 20 CPUs (12 P, 8 E)`).
- Trước khi dừng phiên cũ, đã xác nhận `gpu-host` PID `312569` có affinity
  `0-19` và `ikernel` PID `312573` vẫn dùng danh sách cứng
  `--p-cores SpringBoard,backboardd,Preferences,Files`.
- Khởi động phiên GPU live mới (`--gpu --translation-cache-mib 256 --surface-ram 256`,
  NVIDIA ICD, 1488×2266, encoder `cpp`):
  - Xác nhận `gpu-host` được pin vào **`0-11`** (`taskset -cp` và
    `idroid-x86 status`: `GPU-host P-cores: 0-11`), `SpringBoard` và
    `backboardd` trên **`0-11`**, còn `chronod`/`WorldClockWidget`/
    `StocksWidget`/`WidgetRenderer_` trên **`12-19`**.
  - Xác nhận `--p-cores-apps` tự động đặt P-core (không còn tên app cứng trong
    `--p-cores`) và render đủ giao diện cho 4 app khác nhau, `dropped_frames=0`,
    trung vị encode ~`4.15–4.78 ms` / queue ~`0.053–0.059 ms`:
    - **Calculator** (phiên 1, PID `393810`): `cpus_allowed=0-11`, đổi frame đầu
      `205.0 ms`, render đầy đủ giao diện (`20×30 = 600`).
    - **Settings / Preferences** (phiên 1, PID `394824`): `cpus_allowed=0-11`,
      đổi frame đầu `203.8 ms`, ổn định đầy đủ `Cài đặt chung` ở `17.14 s`
      (`121` frames).
    - **Files** (phiên 2, PID `404187`): `cpus_allowed=0-11`, đổi frame đầu
      `203.1 ms`, ổn định đầy đủ ở `12.90 s` (`138` frames); mở lại (warm):
      đổi frame đầu `202.8 ms`, ổn định ở `2.93 s` (`68` frames).
    - **Notes / MobileNotes** (phiên 2, PID `404618`): `cpus_allowed=0-11`,
      đổi frame đầu `204.1 ms`, ổn định đầy đủ ở `9.88 s` (`89` frames).
  - Các daemon nền sinh ra lúc mở app (`splashboardd`, `diskarbitrationd`,
    `localspeechrecognition`, `DesktopServicesHelper`, `contentlinkingd`,
    `findmylocated`, `accountsd`) vẫn giữ nguyên trên `0-19` đúng như thiết kế.
- **Ghi nhận lỗi & hướng tiếp theo**:
  - Ở phiên 1 (`388521`/`388519`), gửi `/api/key {"name":"home"}` khi thoát
    Settings làm đứng khung hình ở frame `997` (dump stack cho thấy luồng chính
    `SpringBoard` và một luồng `backboardd` cùng đang chờ `mach_msg2_trap`). Đã
    khởi động lại sạch sang phiên 2 (`399740`/`399738`); thao tác vuốt cạnh dưới
    về Home hoạt động ổn định qua Files, Notes và Files warm (`1079` frames,
    đang chạy sống tại cổng `8080`).
  - Nhiều `.appex` widget chưa nằm trong `--e-cores` (`PhotosPosterProvider`,
    `FindMyWidgetItems`, `TipsWidget`, `RemindersWidget`, `CalendarWidgetExtension`,
    `PhotosReliveWidget`, `WeatherWidget`, `GeneralMapsWidget`) vẫn chạy trên
    `0-19`; bước tiếp theo nên bổ sung chính sách E-core tổng quát cho widget/extension.
  - Đây là số đo quan sát sau triển khai, chưa có cặp A/B cùng kịch bản với bản
    cũ nên không khẳng định phần trăm tăng tốc. Ảnh chụp kiểm chứng lưu tại
    `build/performance/pcore-apps-test/` (git-ignored).

## Cải thiện độ mượt khi mở app: đặt toàn bộ foreground app và `gpu-host` lên P-core (`56e7f868`)

- **Đặt toàn bộ foreground app lên P-core tổng quát (`--p-cores-apps`)**: Trước
  đây `scripts/idroid-x86` cố định `--p-cores SpringBoard,backboardd,Preferences,Files`,
  khiến mọi app foreground khác (Safari, Photos, Notes, Calendar, Clock, Maps,
  Games, IPA người dùng cài, v.v.) không nằm trong `--p-cores`. Các app này chỉ
  được `launch_boost` trên luồng chính trong 1.5 giây (còn luồng phụ bị
  `CloneGuard` trả về toàn bộ CPU), nên quá trình cold launch và animation dưới
  `qemu-aarch64` dễ trôi sang E-core chậm hơn >2 lần.
  - Thêm cờ `--p-cores-apps` trong `kernel/main.cpp`, `kernel/proc.h`,
    `kernel/proc.cpp` và hàm thuần chọn cụm `launch_boost::select_exec_cluster()`
    trong `kernel/launch_boost.h`. Thứ tự ưu tiên: `--p-cores` tường minh đứng
    đầu, tiếp đến `--e-cores` tường minh, sau đó `--p-cores-apps` đưa mọi
    foreground `.app` bundle (`launch_boost::should_boost(path, spawned_as_app())`)
    lên P-core mà vẫn giữ `.appex`, widget renderer và dịch vụ nền ngoài P-core.
  - Cập nhật `scripts/idroid-x86` bỏ danh sách cố định `Preferences,Files`
    (`IDROID_P_CORES` mặc định còn `SpringBoard,backboardd`) và truyền
    `--p-cores-apps`.
- **Đặt `gpu-host` lên P-core trên host Linux lai P/E**: Mốc M24 từng ghi nhận
  `gpu-host` chạy trên E-core CPU 14 (Intel Core i5-13500) khi dịch shader và
  gửi lệnh GPU.
  - Thêm `tools/linux_x86/host_cpu_topology.py` theo đúng quy tắc chọn nguồn tần
    số đồng nhất, chênh lệch cụm ≥10%, tối thiểu 2 P-core và giao với tập CPU
    được phép giống `kernel/cpu_topo.h`. Kiểm tra trực tiếp trên host trả về
    `0-11`.
  - Cập nhật `tools/linux_x86/linux_session.py` áp dụng affinity P-core cho
    `gpu-host` trên host lai (có thể tắt bằng `IDROID_GPU_HOST_P_CORES=0`) và
    hiển thị `GPU-host P-cores` trong lệnh `status`.
- **Gỡ lỗi GCC `-Werror` cho header GPU shared-memory RPC upstream**: Sửa lỗi
  `-Werror=class-memaccess` tại `kernel/gpu_shm_rpc.h` (`shm_rpc_init`) bằng
  `memset(static_cast<void*>(rpc), 0, offsetof(ShmRpc, req_ring))`. Đã kiểm tra
  compile sạch với `g++ -std=c++17/-std=c++20 -Wall -Wextra -Werror`.
- **Kiểm chứng**:
  - `tests/host/cputopotest.cpp` (`g++ -std=c++20 -O2 -Wall -Wextra -Werror`):
    PASS (gồm 7 test mới cho `select_exec_cluster` và kiểm tra topology thật
    `total=20 heterogeneous=1 p=12 e=8`).
  - `./scripts/build-linux-x86.sh`: PASS — C++20 platform tests, `fwprep` native,
    `ikernel` ARM64 tĩnh, `p0probe`, và 69/69 Python unit/integration tests
    (gồm `test_host_cpu_topology.py`, `test_gpu_blur_startup.py` và các test
    affinity `gpu-host` + `--p-cores-apps` mới trong `test_session_lifecycle.py`).
  - `scripts/test_web_panel_bridge.py`: 14/14 PASS.
- **Giới hạn & bước tiếp theo**:
  - Chưa triển khai lại binary mới lên phiên guest sống và chưa đo lại A/B thời
    gian mở app thực tế; cần chạy `./scripts/idroid-x86 install-runtime`, restart
    phiên và đo lại thời gian mở các app.
  - `work/src/reims-vgpu` hiện vẫn giữ patch trước merge (chưa có `pool_add_fd`),
    nên để build `gpu-host` mới kèm GPU shared-memory RPC cần cập nhật patch
    trong `work/src/reims-vgpu` và build lại `libreims_vgpu.so` trước.

## Đồng bộ upstream vào branch `linux`

- Đã tạo branch `linux` từ checkpoint `port/linux-x86` (`5f41acb8`).
  Upstream dùng `main`, không có `master`; local `main` đã fast-forward tới
  `e3aeb396`. Merge giữ lịch sử Linux riêng và đã xử lý đủ 7 conflict.
  Remote đích là `fork` → `bit01vn/iDroid`; chỉ push branch `linux`.
- Giữ Linux syscall dispatch/register adapters cùng pthread cancellation mới,
  Android guards và GPU RPC/shared pool upstream. Dọn nhiễu CRLF/LF; giữ patch
  dual-source cuối series và tăng runtime cache lên **2719** sau upstream 2718.
- Đã qua: build kernel ARM64 + Mach-O smoke, 14 platform tests, pthread cancel
  test bằng Clang, 121 Python tests, 2 Node scripts, fwprep test/vet/build,
  58 GPU floor tests và kiểm tra lại cả hai GPU patch series. Hai fixture lỗi
  thời điểm merge đã sửa và kiểm chứng lại; CodingPlan audit đều qua.
- GPU-host syntax qua Clang. GCC `-Werror` còn vướng `class-memaccess` trong
  header shared-memory mới; chưa coi default GPU-host build hoặc toàn bộ GPU
  suite là xanh. Chưa build/deploy Rust GPU library mới hay restart guest.
  Các số đo runtime bên dưới thuộc binary trước merge, không phải kết quả đo lại.
- Đã tạo commit merge có Signed-off-by **`a2d7e95c`** (hai parent:
  `5f41acb8` và `e3aeb396`), push thành công lên
  [bit01vn/iDroid:linux](https://github.com/bit01vn/iDroid/tree/linux). Local
  `linux` đã track `fork/linux`. Không push `main` hoặc ghi đè branch.
- Chi tiết xung đột, kiểm thử, giới hạn và quy trình sync tiếp theo:
  [LINUX_X86_BRANCH.vi.md](LINUX_X86_BRANCH.vi.md).

## Kết quả runtime thường sau commit 50382a65

- Đã restart bằng launcher chính, không wrapper QEMU/GPU-host, không trace
  draws và không Vulkan validation layer. Kernel 312573 / gpu-host 312569;
  cmdline xác nhận đủ 4 system-env; NVIDIA, cache/surface RAM 256 MiB,
  1488×2266, encoder cpp. Guest vẫn đang chạy tại cổng web 8080.
- Đóng Files và Settings mới mở, rồi Games từ đa nhiệm: ảnh nền vẫn mờ đúng,
  chưa tái hiện nền xanh/sọc ở các thao tác này. Files và Settings có thumbnail
  thật sau khi app render; Camera/Games cũ có lúc vẫn đen. Không coi các thẻ
  đen hoặc toàn bộ lỗi đồ họa là đã xử lý.
- Settings đen ở mẫu 10 s, hiện Cài đặt chung ở 30/60 s; PID Preferences
  318364 giữ nguyên qua ba mốc. Sau đó vào được Giới thiệu. Không có
  Preferences watchdog/0x8badf00d trong cửa sổ quan sát; vẫn có watchdog
  ChronodWidgetExtension. Chưa kết luận lỗi Settings watchdog đã hết.
- Có 2 lượt raw ban đầu 214/92 frame không thấy xanh trội, nhưng cửa sổ
  chúng kết thúc trước thao tác đóng tương ứng; không dùng để chứng minh
  thao tác đóng đã sạch. Lượt cuối khởi động recorder và đóng Games trong
  cùng script: 278 frame/20 s, không frame nào vượt heuristic xanh; kiểm
  timestamp xác nhận capture kéo dài qua thao tác đóng. Heuristic không
  phát hiện mọi kiểu corruption. Ảnh sau đóng cũng được kiểm tra trực tiếp.
- Phép đo Home đầu bị ngắt exit 143 sau 4 lượt, lưu riêng dữ liệu dở dang.
  Đã chạy lại tách khỏi phiên lệnh, từ trang Home 2, đủ 6/6 lượt đổi ảnh và
  ổn định lại. Proxy first-changed JPEG: p50 291.45 ms, p95 318.72 ms.
  223 frame trong các cửa sổ 2 s đầu: encode p50/p95 4.37/7.72 ms,
  queue 0.056/0.092 ms, receive-to-encode-done 4.43/7.77 ms; dropped
  pending-frame delta 0. Frame interval p50/p95 20.21/114.71 ms, có cả idle
  sau gesture nên không quy ra FPS animation hoặc input-to-photon.
- Đây là số đo sau sửa, không có baseline đồng điều kiện để kết luận phần
  trăm tăng tốc. Cold launch vẫn chậm, proxy phản hồi còn khoảng 0.3 s;
  không gọi hệ thống đã mượt hoàn toàn. Không giảm resolution/hiệu ứng.
- Toàn bộ evidence giữ trong
  build/performance/current-error/deployed-render-blurs/, bộ đo hoàn tất ở
  measured-pages/{page-trials.json,page-summary.json,measurement.log}.
  Không đưa log/ảnh/raw/firmware vào git. 61 test Python Linux x86 và
  CodingPlan Issue Fix Gate đã qua cho thay đổi launcher ở commit trên.

### Bước tiếp theo có bằng chứng dẫn đường

1. Đo chuỗi thời gian input của cùng gesture: panel-touch trong
   kernel/hostlink.cpp, IDTM/mach_time_of và HID enqueue trong kernel/iokit.cpp,
   rồi present/scanout và encode. Tách ngưỡng nhận gesture/độ trễ quan sát
   JPEG khỏi thời gian thực chờ trong guest; chưa tối ưu tiếp bằng phỏng đoán.
2. Điều tra cold launch 10–30 s và ChronodWidgetExtension watchdog; đối chiếu
   IPC/stack và memory pressure. RLIMIT_NICE vẫn 0, chưa sửa bảo mật host
   hoặc tăng cache/pool để che vấn đề.
3. ASTC unsupported và các thẻ/widget đen còn cần RCA/test riêng. Ba lỗi
   surface GPU suite đã ghi ở dưới vẫn mở; không tuyên bố toàn bộ GPU test xanh.

## Triển khai policy blur vào launcher Linux GPU

- Cô lập chỉ 4 cờ CA chọn render-pass blur (không đổi RenderBox, precompiled
  pipelines, compressed CG images hay vibrancy): Files mở có thanh điều
  hướng, thumbnail Files hiện nội dung; vuốt đóng vẫn giữ nền đúng.
  Phiên 302678/302676; ảnh/log ở render-blurs-guest. Trace không có backdrop
  compute, có blur fragment passes. Đây vẫn là blur trên GPU.
- Đã sửa scripts/idroid-x86::_session-run để truyền 4 cờ qua --system-env
  cho GPU session. Software branch giữ policy cũ. Giữ 1488×2266, không bỏ
  frame xanh hay che lỗi bằng ảnh cũ. Không sửa shader/Vulkan capabilities.
- Test mới thực thi shell launcher qua translator ghi argv: trước sửa
  4 subtest thiếu flag đều RED; sau sửa 3 test GREEN, gồm scope toàn guest,
  software isolation và giữ nguyên lựa chọn RenderBox/pipelines khác.
- Full suite Python Linux x86 qua; shell syntax, Python compile, CodingPlan
  Issue Fix Gate qua. Audit test mới: 1 file, 0 errors/0 warnings; shell không
  được parser SOLID hỗ trợ nên chỉ ghi nhận sh -n, không gọi files=0 là đã
  audit toàn source. RCA/plan: linux-x86-gpu-blur-startup-rca.json.
- Giới hạn: chưa xác định lỗi instruction-level bên trong compute blur;
  bản sửa này khôi phục policy tương thích bị bỏ sót ở composition root.
  Các widget/thumbnail đen và ASTC unsupported còn tồn tại. Chưa có bằng
  chứng hết watchdog hoặc cải thiện latency theo nhân quả.
- Tiếp theo restart runtime qua launcher đã sửa, bỏ wrapper/trace/validation
  để kiểm tra hành vi thật và đo cadence; chưa coi bước deploy này hoàn tất.

## So sánh nhóm compatibility CA/RB: tín hiệu tích cực

- Phiên 8 cờ CA/RB đóng thẻ Files, Settings khôi phục vẫn giữ nền mờ đúng.
  Đã mở lại Settings, chờ đến khi thấy đầy đủ Cài đặt chung, về Home, vào
  đa nhiệm và đóng chính Settings vừa mở: close-reopened-settings.jpg nền
  vẫn đúng. Chưa coi một phiên/ba thao tác là chứng minh hết corruption.
- Trace backboardd đã đổi sang narrow_blur_*_frag_lph, downsample_4_frag_lph,
  variable_blur_downsample_frag_lph, không còn backdrop_capture_compute và
  variable_blur_downsample_compute. Đây là render passes trên GPU, vẫn giữ
  hiệu ứng blur và resolution, không tắt animation.
- Widget và thumbnail đa nhiệm vẫn có ô đen, ASTC toàn màn hình vẫn bị từ
  chối. Settings khởi động chậm hơn 10 giây; chưa có phép đo latency hợp lệ.
  Chưa tuyên bố sửa watchdog hay app-opening performance.
- Tiếp theo cô lập 4 cờ chọn blur/backdrop/copy-mip/downsample render passes,
  bỏ 4 cờ còn lại khỏi wrapper thử để tránh chuyển RenderBox sang CPU nếu
  không cần. Chỉ tích hợp launcher sau khi phép thử này được kiểm chứng.
- Test NVIDIA bổ sung: heap_alias 9/9 và attachment_views qua. Surface
  suite 14 qua/3 lỗi: 2 ca fault-injection báo vkSignalSemaphore lặp value
  (VUID-03258), 1 ca đếm external-image 3 thay vì 2. Không sửa expectation,
  không liên hệ các lỗi này với corruption khi chưa có bằng chứng. Logs ở
  gpu-test/surface-validated.log; runner dừng trước các suite còn lại.

## Phép thử compatibility env trên Linux GPU

- Chỉ thêm CA_DISABLE_COMPRESSED_CG_IMAGES=1 qua wrapper QEMU chẩn đoán,
  kernel 287713 / gpu-host 287711; xác minh flag trong cmdline launchd.
  Vẫn có ASTC4x4LDR 1488×2266 bị từ chối, InvalidResource và màn hình app
  đen trong lần mở Files. Cờ này một mình không đủ; chưa đưa vào production.
- Log/state/ảnh lần thử ở build/performance/current-error/no-compressed-guest.
  Người dùng cũng thao tác trong phiên này, vì vậy không dùng làm benchmark
  latency hoặc khẳng định đã lặp đúng hoàn toàn kịch bản đóng Files ban đầu.
- Đã boot tiếp kernel 295758 / gpu-host 295755 với 8 compatibility env CA/RB
  từ scripts/boot-gpu.sh qua wrapper riêng trong build, giữ các biến khác
  như phiên trước. Chưa thêm gpu-not cameracaptured để không gộp thay đổi
  camera vào phép thử. Đây vẫn là thử cấu hình, chưa phải bản sửa đã xác nhận.

## Tái hiện đóng Files dưới Vulkan validation

- Guest chẩn đoán kernel 281844 / gpu-host 281840, surface RAM 256 MiB,
  cache 256 MiB, NVIDIA, 1488×2266. Xác minh libVkLayer_khronos_validation
  đã nạp trong /proc/281840/maps; layer log hoạt động.
- Người dùng cho tạm dừng input. Đã mở Files, vào đa nhiệm bằng swipe ngắn
  giữ rồi nhả, sau đó đóng thẻ Files. Ảnh switcher-released.jpg nền bình
  thường; close-files-5.jpg nền xanh/vỡ. Artifacts và UTC thao tác trong
  build/performance/current-error/validated-guest/.
- Recorder bắt raw lỗi sequence 1188/1193/1194, xanh trội ~30%. Validation
  chỉ có false positive renderPass-09652 đã biết; chưa phát hiện sync VUID
  mới trong lần tái hiện. Không kết luận từ đó GPU hoàn toàn đúng.
- Trace nền compositor sample BGR10_XR (554) IOSurface 372×567. Surface 71
  không có GPU writes ghi nhận tại snapshot. Đọc-only RAM của nó và decode
  BGR10XR với pitch 1504 cũng thấy cùng hình xanh/vỡ, nên cần lần nguồn tạo
  snapshot/CPU pixels, thay vì chỉ tập trung shader compositing cuối.
- Review tìm thấy Linux GPU launcher chưa truyền các compatibility env
  đang có trong scripts/boot-gpu.sh, đặc biệt CA_DISABLE_COMPRESSED_CG_IMAGES.
  Điều này phù hợp việc ASTC thumbnail bị từ chối, nhưng chưa chứng minh là
  nguyên nhân nền lỗi. Bước tiếp thử riêng flag này qua wrapper chẩn đoán,
  cùng capture/gesture; chưa sửa production trước phép thử.

## Validation layer đã kiểm chứng trên NVIDIA

- Build Khronos VVL vulkan-sdk-1.4.363.0 hoàn tất exit 0, Werror,
  cài riêng build/vulkan-validation/install. Không đổi hệ thống.
- Chạy không có UNVALIDATED: 5/5 test validation helper qua, gồm xác nhận
  layer tool version 363, cố ý API sai maxLod và hazard hai fill không
  barrier (chỉ record, không submit). Vì vậy đã xác minh log và sync
  validation hoạt động, không suy từ việc không thấy lỗi.
- Chạy lại fetch 23/23, real_size_renders 4/4, extended_range 18 qua/1
  ignored với layer và sync validation: đều qua. Có VUID renderPass-09652
  thuộc false positive của VVL <=363 đã được upstream M2V ghi nhận/lọc sẵn;
  không thêm ignore hay thay expectation trong lượt này.
- Logs: build/performance/current-error/gpu-test/*-validated.log và
  validation-proof.log. Các suite tổng hợp vẫn chưa tái hiện lỗi guest.
- Bước tiếp: reboot phiên chẩn đoán với layer đã kiểm chứng + trace draws,
  trả surface RAM về 256 MiB do phép thử 1024 không sửa lỗi. Giữ resolution
  1488×2266 và cache 256 MiB. Không dùng phiên trace để so FPS sản phẩm.

## Phép thử pool IOSurface và công cụ validation

- Đã thử pool IOSurface 1024 MiB (mặc định của gpu-host) thay vì 256 MiB,
  chỉ đổi biến dung lượng pool, cùng cache/NVIDIA/renderer/resolution.
  Kernel 273071, gpu-host 273069. Ảnh surface1024/current.jpg vẫn vỡ nền đa
  nhiệm với sọc/ô màu trong lúc đóng app. Không coi tăng pool là bản sửa,
  chưa có bằng chứng hết pool 256 là nguyên nhân. Chưa đổi default sản phẩm.
- Layer Ubuntu 1.3.275 đã được thử riêng dưới build. Nó báo không hiểu
  Vulkan pNext/format mới, thông báo đổ stderr thay log helper mong đợi.
  Vì vậy test exit=0 với layer cũ không được coi là chứng nhận validation
  sạch. Không sửa test expectation hay tắt kiểm tra để làm xanh.
- Endpoint tải SDK/kho LunarG trả HTTP 403 từ môi trường này. Đã chuyển sang
  build nguồn Khronos tag vulkan-sdk-1.4.363.0, commit 15c64e73db67 (đúng
  phiên bản tài liệu M2V), cùng known-good deps và Werror. Build riêng dưới
  build/vulkan-validation, giới hạn 3 jobs, không cài hệ thống. Đang build,
  chưa dùng layer cũ trên guest để quy lỗi theo các cảnh báo không tương thích.

## Kết quả test Vulkan độc lập

- LLVM 18 không đọc được fixture `captures(none)`; đây là lỗi môi trường,
  không phải RED của corruption. Đã lấy LLVM 21.1.8 từ apt.llvm.org/noble,
  kiểm SHA256 theo package metadata, giải nén riêng build/llvm-21, không đổi
  compiler hệ thống và không sửa fixture cho vừa assembler cũ.
- Với LLVM 21, test cơ bản pass. Toàn suite fetch trên NVIDIA GTX 1660 Ti
  23/23 qua; real_size_renders 4/4 qua (gồm 2560×1600 và tự sample attachment
  qua view); extended_range 18 qua/1 ignored có sẵn, gồm XR blend MRT và
  4x MSAA qua input attachments. Không chạy ca ignored/hazard ngoài phạm vi.
- Các test này dùng UNVALIDATED=1 vì host chưa có Khronos layer, nên không
  xác nhận không có VUID/synchronization errors. Logs trong
  build/performance/current-error/gpu-test/; chưa có test độc lập tái hiện
  corruption của guest. Không nới expected result hoặc capability để làm xanh.
- Raw frame lỗi cùng các test độc lập qua hướng việc điều tra tiếp về đường
  tích hợp IOSurface/tài nguyên/chuyển cảnh, chưa chứng minh component cụ thể.
  Chưa đổi code GPU sau test vì chưa có RCA và reproduction test phù hợp.

## Bằng chứng mới trong phiên GPU chẩn đoán

- Người dùng xác nhận vuốt đóng app nào cũng có thể bị. Khi người dùng tiếp
  tục thao tác Cài đặt, đã ngừng gửi input tự động, chỉ ghi panel đọc-only.
- Recorder 120 giây bắt thêm 3 frame lỗi sequence 2336/2341/2342, ~73% pixel
  có xanh trội bất thường. Raw PNG/RGBA và metadata ở
  `build/performance/current-error/repro/`. Cùng cấu hình GPU vừa reboot cũng
  tái hiện, không phải JPEG cache giữ ảnh từ phiên cũ.
- Log warn chỉ rõ ASTC4x4LDR format 204 texture 520×520 usage ShaderRead bị
  runtime từ chối Conversion, rồi RefusedObjectNamed và command buffer
  InvalidResource. Runtime hiện có decoder ASTC thuần trong translator nhưng
  không tạo decoded twin cho texture không có ASTC native. Chưa chứng minh
  lỗi ASTC này là nguyên nhân trực tiếp của corruption nền đa nhiệm.
- Cảnh báo guest GPU address không giữ pin/no Shared pool cũng có mặt. Đây
  là hạn chế đã mô tả trong code host, chưa đủ để quy lỗi; không thay giả
  capability, Vulkan limits hay sửa shader theo tên.
- Đang build/chạy test GPU tổng hợp có sẵn
  every_device_orders_each_fetching_draw_after_the_draws_before_it trên NVIDIA,
  m2v_gpu cfg, LLVM 18 và SPIRV tools riêng trong build. Không có Khronos
  validation layer, test dùng tùy chọn UNVALIDATED=1 được dự án hỗ trợ và sẽ
  báo rõ giới hạn. Chưa coi test đang build là đã pass hoặc RED của lỗi này.

## Chẩn đoán frame lỗi khi vuốt đóng ứng dụng

- Commit viewer/handoff trước đó `f9e26b6f` đã tạo với DCO bit01
  <bit01.vn@gmail.com>.
- Người dùng làm rõ trigger là vuốt đóng ứng dụng trong đa nhiệm, sau mô tả
  ban đầu về vuốt Home. Đã chụp trạng thái đa nhiệm với nền xanh/hoa văn lặp.
- Lần bắt tiếp theo lấy được frame RGBA lỗi trực tiếp từ TCP panel, sequence
  14675, 1488×2266. Encoder cũ và mới tạo JPEG giống từng byte trên chính
  buffer lỗi. Ảnh encoder cũ cũng xanh. Bằng chứng nằm trong
  `build/performance/current-error/corrupt/`. Lỗi có từ trước bước JPEG,
  cần phân biệt tiếp GPU/IOSurface/scanout, không quy cho SIMD resampler.
- Đã lưu toàn bộ log/state của phiên lỗi trong pre-diagnostic-boot, rồi boot
  cùng cấu hình GPU/NVIDIA/cache 256 MiB/surface RAM 256 MiB với
  `REIMS_VGPU_LOG=warn`. Không đổi resolution, shader hay Vulkan limits.
  Phiên chẩn đoán kernel 259071, gpu-host 259069. Đang chờ boot để lấy lý do
  lệnh GPU thất bại. Chưa sửa shader/render path khi chưa có test tái hiện.

## Lỗi vỡ hình vừa được báo lại

- Người dùng báo lỗi, đã đọc trực tiếp viewer, không gửi input. Ảnh
  `build/performance/current-error/screen.jpg` xác nhận nền đa nhiệm bị vỡ
  thành ô xanh/hoa văn lặp. Không coi lỗi đồ họa này là đã xử lý.
- Viewer vẫn connected, encoder cpp, dropped_frames=0; encode ~4 ms và
  queue ~0.04–0.06 ms ở snapshot. GPU vẫn có pipeline refused của WidgetRenderer_
  primitive_color_fragment và command-buffers-failed-invalid-resource tăng.
  Chưa đủ bằng chứng để gán đúng lỗi nền đa nhiệm cho pipeline widget đó.
- Đã lấy RGBA trực tiếp qua panel TCP, encode cùng buffer bằng thư viện cũ/mới,
  JPEG giống từng byte. Tuy nhiên lúc lấy raw, guest đã về Home và hình không
  còn vỡ. Kết quả này xác minh codec trên frame Home, chưa chứng minh tầng gây
  corruption ở thời điểm đa nhiệm. Cần bắt raw ngay trong trạng thái lỗi.
- Theo yêu cầu mới, tạo commit có DCO sau mỗi lần cập nhật theo mốc công việc.
  Commit đầu đóng gói các sửa viewer đã kiểm chứng và ghi rõ giới hạn trên;
  không đưa log, ảnh, firmware hay artifacts build vào git.

## Review animation và chuyển app

- Mốc đầu lượt này là HEAD 193eaf44 (M24), working tree sạch, guest kernel
  233980/gpu-host 233977, cache 256 MiB, NVIDIA, guest giữ 1488×2266.
- Review PanelBridge phát hiện TOCTOU giữa kiểm tra connection generation và
  publication JPEG. Reconnect có thể chen vào, khiến frame cũ được công bố
  trong phiên mới. Test barrier tái hiện RED frames=1 thay vì 0. Đã giữ
  generation guard xuyên suốt publication, GREEN cùng toàn bộ 20 test panel.
- Metrics dùng encoder.name không có trong FrameEncoder, khiến C++ bị gắn
  nhãn pillow. Test so status/metrics RED cpp khác pillow, đã sửa dùng backend.
- perf bị host từ chối (perf_event_paranoid=4). Không đổi giới hạn host.
  Chưa có thêm profile đủ để quy lỗi hot loop guest cho một hàm cụ thể.
- Prototype SIMD đã giữ JPEG giống từng byte. Đã triển khai resampling SSE4.1
  theo CPU capability, scalar fallback giữ nguyên trên ARM/CPU khác. Header
  bilinear_row.h tách thuật toán khỏi libjpeg. Bản final đo xen kẽ 32 lần mỗi
  bản, gradient median 4.24 → 3.26 ms, noise 5.92 → 5.02 ms (1488×2266).
  Không đổi kích thước, quality hoặc rounding. Đây là stage encode, chưa phải
  bằng chứng giảm input-to-glass hay tăng tốc luồng chính guest.
- Test resampler 240 trường hợp có guard, cạnh/chiều lẻ/weights 0–256 qua
  native, ASan+UBSan ngoài sandbox và scalar ARM64/QEMU. Native ABI/JPEG
  6/6 qua, tổng suite panel/receive/encoder 30/30 qua. Audit CodingPlan source
  resampling, bridge và test bridge đều không lỗi/cảnh báo, diff check qua.
- Bổ sung queue_ms và receive_to_encode_done_ms để đo riêng chờ encoder,
  dùng chung CLOCK_MONOTONIC với encode_ms. Test timestamp giả xác nhận
  queue 2 ms, encode 5 ms, receive-to-done 7 ms. Các lỗi cleanup socket có
  debug log, chỉ bắt OSError thay vì nuốt mọi exception. CodingPlan Issue Fix
  Gate qua cả RED/GREEN race + backend, full panel regression và static check.
- Suite Linux x86 mới qua 58/58, hai test browser ownership/recovery qua.
- Người dùng tạm dừng input để đo. Guest đang hoàn tất đổi sang tiếng Việt
  theo thao tác người dùng trước đó. Các lượt sai cảnh/đang đổi ngôn ngữ đã
  loại và giữ riêng before-wrong-scene, before-language-switch. Baseline mới
  bắt đầu sau khi Home tiếng Việt hiển thị, chờ thêm 30 giây. Widget còn đen
  và log WidgetRenderer_ có primitive_color_fragment status 1 từ trước bản
  viewer này, chưa quy được nguyên nhân đầy đủ, không coi đó là lỗi đã sửa.
  Đã stage viewer PID 252601 bằng LinuxSession identity/lock, kernel/gpu-host
  không restart. Chỉ stage panel package + native encoder. Backup tại
  build/performance/animation-review/viewer-backup, metadata staged-viewer.json.
- Lượt live encoder median/p95 7.40/10.88 → 5.61/7.89 ms. Queue median/p95
  0.070/0.164 ms, receive-to-encode-done 5.69/8.10 ms. Raw recv 4.78/8.77 →
  4.34/7.95 ms. Chưa có bằng chứng encoder là nguyên nhân chính của giật.
- Lượt vuốt trước 10/10 có proxy p50/p95 368/793 ms; sau 9/10, p50/p95
  311/1006 ms, một timeout. Số frame sau thấp hơn rõ. Không công bố đây là
  cải thiện end-to-end. Các transition 3 giây chưa đảm bảo app hiện xong trước
  hành động tiếp theo, nhiều ảnh còn Home/placeholder. Bộ này chỉ giữ để chẩn
  đoán, không dùng làm benchmark thời gian mở app.
- Đổi ngôn ngữ làm SpringBoard restart sang PID 244828 và app khởi tạo lại.
  Settings PID 250924 bị watchdog namespace 0xa/code 0x8badf00d. Đây là lỗi
  runtime còn tồn tại, không coi là đã sửa. Host MemAvailable ~7.8 GiB, PSI
  memory avg10=0, avg60~0.02; chưa có bằng chứng host swap là nút thắt chính.
- Sample CPU 2 giây có BackgroundShortcutRunner ~194%, SpringBoard ~128%,
  Preferences ~111%, Files ~103%, JournalWidgets/WeatherWidget ~100% mỗi bên.
  BackgroundShortcutRunner được phép 0–19; các UI chính 0–11. Log kernel ghi
  QoS niceness off vì RLIMIT_NICE=0, nên không thể phân tầng nice rồi restore
  không đặc quyền. Không thay đổi RLIMIT_NICE hay perf_event_paranoid.
  Stack helper nền giữ ở background-stacks.log. Chưa quy CPU-bound vào một
  hàm guest cụ thể, cần sample guest-running trước khi sửa thuật toán kernel.

### Kết luận và trạng thái cuối lượt review

- Đã triển khai native encoder mới và PanelBridge sửa lifecycle vào viewer
  PID 252601. Kernel/gpu-host giữ 233980/233977. Guest vẫn 1488×2266, encoder
  C++ được cả status và metrics báo đúng, dropped_frames=0 tại snapshot cuối.
- Microbenchmark xen kẽ cùng pixels xác nhận encode giảm ~15–23% tùy dữ liệu,
  JPEG đầu ra giống từng byte. Đây là cải thiện stage viewer, chưa chứng minh
  tăng FPS/giảm giật của guest. File live-summary.json giữ số đo thô, không
  dùng làm kết luận A/B animation vì guest đổi ngôn ngữ, restart app và các
  transition chưa ổn định. Các ảnh kiểm tra có lúc sai cảnh, nên cũng chưa
  công bố thời gian app-ready cho lượt này. Không dùng HTTP 204 thay nghiệm thu.
- Cuối lượt thấy Photo Booth với dialog dịch vụ vị trí thay vì Home dự kiến.
  Đã ngừng gửi input, giữ nguyên màn hình/quyết định dialog, không ép về Home.
  Chưa xác định hết input ngoài kịch bản và các sự kiện đang xếp hàng.
- Đã qua 58 test Linux x86, 30 test panel/encoder, 2 test browser. C++ -Werror,
  scalar ARM64/QEMU, ASan+UBSan và audit strict các file đổi đều qua.
  CodingPlan Issue Fix Gate qua, manifest reconnect-rca.json và fix-gate.log.
- Ưu tiên tiếp theo là đo QoS/runnable wait và stack guest-running khi bị
  tranh CPU, rồi sửa chính sách tổng quát theo QoS/capability nếu có bằng
  chứng. Không thêm danh sách ghim tên app hoặc tăng cache hàng loạt để che
  watchdog. Cần điều tra riêng pipeline widget primitive_color_fragment và
  Settings watchdog sau đổi locale. Bản này chưa giải quyết hai vấn đề đó.

## Mốc GPU và CPU topology (lịch sử)

- **M24 (P-core/E-core placement + async 1-slot PanelBridge encoder + `TCP_NODELAY` trên `/stream.mjpg`):**
  - Benchmark `probe_translation_cache.py --cache-mib 64` trên Intel Core i5-13500 (`12 P` CPUs `0-11`, `8 E` CPUs `12-19`) xác nhận vòng lặp warm `qemu-aarch64` trên E-core (`7.33 ms`) chậm hơn **>2×** so với P-core (`3.40 ms`), trong khi live `backboardd` (CPU 15), worker `SpringBoard` (CPU 18) và `gpu-host` (CPU 14) chạy trên E-core còn widget nền (`RemindersWidget`, `HomeWidgetLockS`, `chronod`, ...) chiếm 4+ core.
  - Đã bật `--home-cores`, `--p-cores SpringBoard,backboardd,Preferences,Files` và `--e-cores chronod,WidgetRenderer_Default,RemindersWidget,HomeWidgetLockScreen,HomeEnergyWidget,JournalWidgets,StocksWidget,WorldClockWidget` trong [scripts/idroid-x86](../../scripts/idroid-x86) (tôn trọng biến môi trường `IDROID_P_CORES`/`IDROID_E_CORES`, không sửa firmware).
  - Đã tách luồng nhận TCP khỏi luồng encode JPEG bất đồng bộ **1-slot latest-frame** trong [docker/idroid_web_panel/panel_bridge.py](../../docker/idroid_web_panel/panel_bridge.py) (bỏ frame trung gian khi encoder chậm, không chặn input/POWER, hủy frame tồn khi reconnect) và bật `TCP_NODELAY` cho `/stream.mjpg` trong [docker/web-panel.py](../../docker/web-panel.py).
  - **Kết quả đo live GPU (`ikernel PID 233980`, `gpu-host PID 233977`, NVIDIA ICD, cache `256 MiB`):**
    - `SpringBoard`, `backboardd`, `Preferences`, `Files` đều ghim `Cpus_allowed_list: 0-11` (P-cores); `chronod` ghim `12-19` (E-cores).
    - **Mở app:** `Settings` (`Preferences`) spawn `0.30s` / hiện giao diện **`3.82s`** (0 watchdog); `Files` bắt đầu animation **`0.68s`** / hiện giao diện **`0.79s`**.
    - **10 lượt vuốt Home:** `first_changed_p50_ms` `290.9 ms` → **`286.5 ms`**, `p95` `671.1 ms` → **`643.9 ms`**; số frame/1s tăng trung bình `27.0` → **`28.8`** (đỉnh **`36` FPS**, `dropped_frames=0`); `active_intervals` `p50=20.5 ms`, `p95=81.1 ms` (so với `20.6 / 84.1 ms`).
    - **Nhận định gốc:** Đo với `duration=0.10s` vs `0.35s` cho thấy độ trễ ~250 ms đầu khi vuốt nằm ở luồng chính `SpringBoard` (`~94%` 1 P-core dưới QEMU TCG xử lý UIKit gesture + layout + CoreAnimation commit), không nằm ở GPU (`1.32 ms`), `hostlink::scan()` (`4.33 ms`), hay JPEG encoder (`5.4 ms`).
  - **Kiểm thử:** `18/18` `test_web_panel*.py` (gồm 2 test mới cho 1-slot drop + reconnect discard) và `18/18` `test_session_lifecycle.py` (gồm `test_session_forwards_hybrid_core_placement_flags_to_ikernel`) **PASS**.

- GPU fix đã commit tại metal2vulkan `57560cb497f6`, Signed-off-by bit01
  <bit01.vn@gmail.com>, Upstream-Status Pending. Đã xuất patch qua
  `scripts/gpu-sources.sh save metal2vulkan`, series hiện 93 patches.
- Native lib/worker/gpu-host đã build và stage thành công. Guest kernel 205385,
  gpu-host 205383 đã lên Home, wallpaper và dock trong suốt hiển thị được,
  frame vẫn 1488×2266. Ảnh `build/performance/response-code/gpu/fixed/home-ready.jpg`.
  Lỗi backboardd MaxFragmentDualSrcAttachments cũ không lặp trong cửa sổ đo.
- 10 lần vuốt Home, nghỉ 3 giây giữa lượt, first-changed-JPEG proxy p50
  308.3 ms, p95 656.0 ms. CPU stamped trước đó 435.6/880.2 ms, nhưng khác
  renderer/wallpaper nên chỉ là so sánh tham khảo một lượt. Không phải phép
  đo browser input-to-glass. Trong cửa sổ 1 giây sau mỗi gesture ghi 21–32
  frame thay đổi. Khoảng cách giữa các frame trong cùng cửa sổ p50 19.3 ms,
  p95 96.6 ms. Recv RGBA p50/p95 3.55/5.64 ms, encode 5.44/10.05 ms.
  Đây là thời gian stage server, không gồm browser display. Vẫn có giật,
  chưa đạt mục tiêu phản hồi ≤100 ms.
- RCA CPU topology phát hiện `init()` cắt cpufreq ở 16 policies, máy này có
  20 policies nên classifier thiếu coverage và trả homogeneous. Điều này
  làm launch_boost mất P-core mask. Test discovery dùng sysfs giả 20 CPU
  (12 P + 8 E) chạy production init, RED trả 20 P/0 E. Đã thay mảng 16 bằng
  vùng heap theo ncpu, GREEN đúng 12 P/8 E trên native và ARM64/QEMU.
  cputopotest hiện có cũng qua. Đăng ký test mới trong test-host.sh.
  Kernel đã build thành công. Audit CodingPlan không có lỗi, cpu_topo.h có
  cảnh báo ngân sách độ dài file 366 dòng. Compile test với -Wall -Wextra
  -Werror qua. Test-host shell syntax và diff whitespace qua.
- GPU kernel cũ đã mở Settings General, Preferences PID 213455 giữ nguyên
  trong 16 mẫu/32 giây, log delta không có watchdog/abort. Thử chạm About
  chưa thấy đổi màn sau 5 giây nên chưa nghiệm thu điều hướng đó.
  Files PID 214432 giữ nguyên qua 32 giây, hiển thị Recents/No Recents và
  nhận touch chuyển Browse/On My iPad is Empty thành công.
  Cây guest + gpu-host 135 process có PSS 18.79 GiB, host dùng swap ~1.93 GiB,
  memory PSI avg10/60/300 đều 0. Giới hạn ngân sách RAM ban đầu vẫn chưa đạt.
  Đã stage/restart kernel topology mới, PID 215115, gpu-host 215113.
  Log runtime xác nhận `cpu_topo: 20 CPUs (12 P, 8 E)`.
  Suite Linux x86 chạy lại qua 57/57, panel 24/24. Test panel cần chạy ngoài
  sandbox để socket local không bị EPERM. CodingPlan Issue Fix Gate cho
  CPU topology qua reproduction + cputopotest regression + static check.
  RCA manifest `build/performance/response-code/cpu-topology-rca.json`.
  Đã xác nhận Home hiển thị đầy đủ. VRAM gpu-host 557 MiB.
  Sau Home ổn định 60 giây, đo 10 lượt vuốt mới dưới gpu/topology.
  Proxy first-changed-JPEG p50 290.9 ms/p95 671.1 ms; số frame trong
  cửa sổ 1 giây 23–33; khoảng cách frame nội cửa sổ p50 20.6 ms/p95 84.1 ms.
  So với GPU trước 308.3/656.0 ms, chưa đủ bằng chứng topology làm Home
  nhanh hơn ổn định. Tác dụng launch_boost cần phép đo mở app riêng.
  SHA256 kernel và lib GPU built/staged khớp, manifest runtime-binaries.json.
  Boot vẫn có jetsam daemon và ChronodWidgetExtensionWatchdog của widget
  WorldClock/Stocks, chưa giải quyết toàn bộ watchdog hệ thống.
  Log kernel/gpu-host của lượt trước đã lưu trong gpu/fixed.

- Trên kernel topology mới, Settings Preferences PID 219953 giữ nguyên qua
  16 mẫu/32 giây và log delta không có watchdog. General → About đã hiển thị
  thành công khi chờ 10 giây sau touch. Chưa đo chính xác thời gian điều hướng,
  không dùng timeout quan sát đó làm latency. Ảnh và samples ở gpu/topology.

- Files trên kernel mới PID 220660 giữ nguyên qua 16 mẫu/32 giây, hiển thị
  Browse/On My iPad is Empty. Log delta không có watchdog hoặc signal kill
  cho Settings/Files trong cửa sổ này. Chưa nghiệm thu 5 lần cold launch mỗi
  app hoặc chạy bền 30 phút như ngưỡng kế hoạch.

- Kiểm tra 15 ảnh khi vuốt, đã xem các mốc ~351/595/838 ms. Chưa thấy
  sọc hay vỡ hình rõ trong ba ảnh này, không coi là nghiệm thu mọi chuyển cảnh.
  Ảnh moving-*.jpg và thời điểm moving.json giữ ở gpu/topology.
- Snapshot cuối toàn bộ cây guest + GPU PSS 16.87 GiB, không thiếu PID khi
  đọc smaps. Host swap dùng ~1.94 GiB, memory PSI avg10/60/300 đều 0. Khác
  snapshot trước về thời điểm và số process, chưa chứng minh mức giảm do
  topology hoặc đạt ngân sách RAM trung vị. Không đổi cache mặc định CLI.
- Log cuối gpu-host không có MaxFragmentDualSrcAttachments/Metal failed to
  build render pipeline cũ. Guest còn chạy kernel 215115/gpu-host 215113,
  NVIDIA ICD tường minh, cache 256 MiB, encoder C++, frame 1488×2266.
  Guest để ở Home, web viewer http://127.0.0.1:8080.
- Phạm vi kiểm chứng GPU vẫn có giới hạn. Floor 58/58 và clippy qua, toàn bộ
  runtime 424 pass/2 ignored/1 fail one_path tại source không đổi. Suite
  translation còn shared-clone (hai biến thể) và private-files thất bại như
  baseline trước sửa QEMU. Không đánh dấu toàn bộ dự án xanh.

## Bước tối ưu kế tiếp sau lượt GPU

1. Thu cùng đồng hồ timeline nhận touch, enqueue/dequeue HID, guest xử lý event,
   submit/present và nhận JPEG để định vị phần trễ còn lại ~300 ms. Chỉ thêm
   instrumentation giới hạn dung lượng khi có test, không đổi watchdog.
2. Lặp ba lượt cùng cảnh/renderer và chạy bền 30 phút. Lượt hiện tại mới là
   smoke + 10 gesture mỗi kernel, chưa đủ đánh dấu đạt ngưỡng kế hoạch.
3. Đo cache/working set theo tiến trình và thời điểm jetsam trước khi đổi mặc
   định cache. 256 MiB đang là cấu hình thử, chưa chứng minh đạt ngân sách
   RAM trung vị +10% qua các lượt cùng tải.
4. Kiểm tra ảnh giữa chuyển động và những lỗi còn lại theo pipeline cụ thể.
   Input attachments không có coherent tile ordering vẫn có giới hạn đã ghi
   trong README upstream. Không dùng việc hết pipeline refusal để kết luận
   mọi trường hợp render đều đúng.

Các mục dưới đây giữ lịch sử thử nghiệm, gồm cả các cấu hình đã hoàn tác.

## Lịch sử triển khai fallback GPU

- Lỗi duyệt tự động hết credits ở bước cài Rust đã hết sau yêu cầu tiếp tục.
  Rust nightly-2026-11-03 được cài trong build/toolchains, không đổi Rust hệ thống.
- Test RED mới tại `metal2vulkan-runtime/src/tests/floor.rs` mô hình hóa device
  có feedback loop và dualSrcBlend=true nhưng limit dual-source=1 < output=8.
  Mục tiêu chọn input attachments sẵn có để cho phép XR blend fallback, vẫn
  giữ feedback-loop feature cho trường hợp planes không làm inputs được.
- Kế hoạch chỉ thay capability selection ở floor.rs, cập nhật mô tả runtime,
  và tăng RUNTIME_VERSION. Không đổi guard Vulkan limit hoặc mã shader theo tên.
  Test RED đã xác nhận; sau sửa, 58/58 test floor qua. Chạy toàn bộ runtime
  cho 424 pass, 2 ignored, 1 fail one_path ở các đoạn device.rs/render.rs có sẵn
  (vendor branches và env diagnostics), không nằm trong diff của bản sửa.
  Đã tăng RUNTIME_VERSION 2717 → 2718 và cập nhật README.
  Rust release build đã tới SDL, đang bổ sung headers Wayland/EGL trong sysroot
  riêng dưới build để giữ desktop backend, không disable nó để né lỗi build.
  Đã bổ sung cả X11/Xcursor/XInput2/XRandR theo build check của reims-vgpu-window.
  Script tái hiện build native nằm ở
  `build/performance/response-code/gpu/build-native-reims.sh`, dùng toolchain
  và sysroot build/gpu-sysroot/root. Build chạy nền với PID/log/exit-status,
  vì phiên lệnh trước bị SIGTERM trong khi compile. Chỉ cargo clean gói SDL
  trong target mới tạo của lượt này, không đụng runtime đang chạy.
  Native Rust release build đã hoàn tất exit=0 trong 3m49s, tạo lib 188 MiB
  và compiler 15 MiB. CARGO_TARGET_DIR=work/src/reims-vgpu/target phải được
  truyền khi chạy scripts/build-linux-gpu-host.sh để không lấy lại lib cũ.
- Probe thư viện cũ trên NVIDIA đã xác nhận feedback_loop=true,
  render_pass_inputs=false, tile_image_color_read=false, raster_order=false.
  Probe thư viện mới trên cùng NVIDIA xác nhận render_pass_inputs=true,
  feedback_loop=true, tile_image_color_read=false, raster_order=false. Probe
  trước/sau đều thoát sạch. Log floor-before.log/floor-after.log giữ trong build.
  C++ gpu-host đã rebuild thành công, đã stage lib/worker/runtime và restart
  GPU: kernel PID 205385, gpu-host 205383. Trong cửa sổ đầu 77 giây,
  backboardd chưa lặp lại pipeline refusal/abort cũ, VRAM 264 MiB (trước 99).
  Sau đó đã lên Home và nghiệm thu 10 lượt vuốt như mục mới nhất ở trên.
  Clippy runtime --lib --no-deps -D warnings qua. Bổ sung test giữ nguyên
  đường coherent tile-image, test floor vẫn 58/58 qua.
- Người dùng cung cấp email DCO bit01.vn@gmail.com; tên ký dự kiến dùng tài khoản
  bit01 như đã thông báo. Commit/export đã hoàn tất ở mục mới nhất.

## Lịch sử lần GPU thất bại trước bản sửa

- Đã có bundle chính thức, guest đã tạo context/compile pipeline qua NVIDIA
  (gpu-host PID 164168, VRAM từ 77 lên 99 MiB, có socket guest nối).
- GPU boot chưa đạt. Backboardd abort lặp lại với “Metal failed to build render
  pipeline”, shader `buffer_image_blit_frag_lph`. Translator từ chối
  MaxFragmentDualSrcAttachments required=2, available=1.
- Đã đối chiếu source: guard cũng kiểm tra số attachment mà shader ghi khi
  dual-source được dùng. Đây không phải bằng chứng “đếm nhầm hai nguồn”.
  Không bỏ guard hay nâng giả giới hạn thiết bị.
- NVIDIA có attachmentFeedbackLoopLayout, dynamic rendering local read và
  fragmentShaderPixelInterlock. Runtime hiện chọn feedback-loop dynamic
  rendering, không chọn render-pass input attachments khi raster_order=false.
  Đang kiểm tra khả năng dùng fallback XR blend có sẵn qua input attachments.
- Đã rollback sang CPU tối ưu, guest PID 168842, vẫn 1488×2266/cache 256 MiB.
  Giữ log GPU dưới build để chẩn đoán; không để runtime crash-loop.

## Hướng GPU được mở lại nhờ artifact phát hành

- Người dùng xác nhận không có Mac/bundle và yêu cầu giữ nguyên độ phân giải.
  Đã kiểm tra APK release thay vì coi thiếu SDK local là blocker cuối cùng.
- `scripts/build-apk.sh` đóng bundle iOS vào assets/gpu. Release stable
  v0.12.0 có source lock khác, không dùng tùy tiện.
- Beta chính thức từ [GitHub releases](https://github.com/tiann/iDroid/releases/tag/beta)
  được API báo tên 0.12.0-407-g97075175. GPU source lock beta trùng repo,
  reims-vgpu 3b899cbdf39314775630789ea9969b660c89e82a và metal2vulkan
  2d78d33a4aeacb7a25ba39c3d42dea265a008d6a.
- Đã tải APK vào build/downloads và đối chiếu đúng SHA256 API
  `8078272ab3f66068a1e06c0e84e621e13f332866d3c3e5680f82d1ba7e44340c`.
  Đã trích riêng assets/gpu/reims-graphics.bundle vào
  `build/gpu/bundle/reims-graphics.bundle`. File xác nhận Mach-O arm64e,
  iPhoneOS, minimum 26.0, wire-version-3; host header RGFX_VERSION=3.
  Không cần Mac local cho lượt thử này. Đang restart với --gpu và overlay,
  không commit binary hay sửa rootfs. NVIDIA ICD được chọn tường minh.
- Đo viewer timestamp trên cùng guest CPU trước chuyển GPU, chia batch
  3+3+4, đủ 10/10 có JPEG thay đổi. p50/p95 435,6/880,2 ms so với
  516,4/792,6 ms trước timestamp. p50 giảm nhưng p95 tăng, khác thời điểm,
  chưa có bằng chứng cải thiện ổn định. Giữ timestamp vì bảo toàn thời gian
  sự kiện theo giao thức, không tuyên bố đã giải quyết độ trễ render.

## Tối ưu tiếp, giữ nguyên độ phân giải theo lựa chọn người dùng

- Giữ 1488×2266 và cache runtime 256 MiB. Đang tối ưu mã scanout.
- Benchmark đúng hàm scan sản xuất, 30 mẫu sau 3 lần làm nóng, frame
  1488×2266, chạy ARM64 qua QEMU hiện tại. Baseline median 12,511 ms,
  p95 13,321 ms. Lệnh và dữ liệu trong `build/performance/response-code/`.
- QEMU hiện tại dịch TBL/TBX bằng helper simd_tblx. Mỗi frame scanout gọi
  tra bảng cho mọi vector 16 byte để đổi BGRA thành RGBA.
- Kế hoạch sửa riêng phép swizzle tại `kernel/hostlink.cpp`. Dùng REV32
  và EXT 1 byte để đưa R,G,B về đúng vị trí, sau đó giữ alpha luôn 255.
  Không đổi hash, wire format, stride, độ phân giải hay đường RGBA16F.
  Phương án REV32/EXT bị compiler gộp lại thành TBL nên chỉ đạt 12,32 ms,
  đã thay bằng dịch 16 bit hai chiều và mask 0x00ff00ff.
  Benchmark median/p95 đạt **4,317/4,371 ms**, checksum không đổi, giảm
  khoảng 65,5% median so với baseline 12,511/13,321 ms.
  Disassembly xác nhận SHL/USHR/BIT thay cho TBL trong scan.
  Đây mới là thời gian scanout, chưa phải độ trễ tương tác toàn hệ thống.
- Bổ sung kế hoạch tăng tốc QEMU TBL/TBX một bảng 16 byte bằng PSHUFB
  trên build host có SSSE3. Các trường hợp khác giữ helper cũ. Giữ nguyên
  nghĩa index ngoài bảng, TBX, D/Q và alias register. Test tổng hợp tại
  `tests/host/linux_x86/translated_table_lookup_test.c` đã qua bản cũ.
  Bản vá xuất vào `tools/linux_x86/patches/`, nguồn QEMU chỉ nằm trong build.
  Test đã qua: đủ 256 index, TBL/TBX, D/Q, destination alias table/index,
  D-form clear upper lane, và trường hợp bảng hai register dùng fallback.
  QEMU đã rebuild. Workload TBL cùng binary guest chạy QEMU cũ/mới cho
  median 12,600 → 5,761 ms, checksum không đổi. Scan lane arithmetic cho
  median lặp lại 4,299 ms. Patch reverse-check thành công trên source build.
  Đã stage cả QEMU và kernel mới, guest PID 156260, cache 256 MiB,
  panel 27042, viewer 8080, giữ nguyên 1488×2266. Home đã được xác minh bằng ảnh.
  Bộ translation sau tối ưu vẫn có các lỗi shared-clone/private-files đã ghi
  trước đó. Process-vm, DC ZVA, mremap, scanout và table-lookup đều qua.
  Settings đã mở được sau thay đổi, Preferences host PID 159319 còn sống
  qua cửa sổ 32,5 giây, ảnh có nội dung trang AutoFill & Passwords. Không có
  termination Preferences trong log lượt này. Có jetsam/watchdog của widget,
  nên không gọi phiên này là không có lỗi toàn hệ thống.
  Đang trở về Home và đo với thời gian nghỉ 3 giây giữa vuốt.
- Kiểm tra tiếp đường input. Viewer chưa gửi IDTM trước IDTC, nên thời
  gian touch được gán lúc xử lý trong guest. Bổ sung timestamp host monotonic
  cho mỗi down/move/up/cancel bằng record IDTM đã có trong hợp đồng L10/L16,
  gộp timestamp và touch trong một lần send_raw để giữ thứ tự. Không đổi API HTTP.
  File sửa `docker/idroid_web_panel/panel_bridge.py`, test integration TCP/HTTP
  `scripts/test_web_panel_bridge.py`. Mục tiêu giữ spacing khi input bị dồn,
  chưa có số đo để coi đây là nguyên nhân toàn bộ độ trễ.
  Test HTTP thiếu IDTM đã RED rồi GREEN. Bộ panel 24/24 qua sau cập nhật,
  hai test Node pointer/recovery qua. Viewer đã stage và restart riêng,
  PID 161380, guest vẫn PID 156260, encoder C++.
- Lượt Home sau tối ưu kernel/QEMU (trước thêm timestamp), nghỉ 3 giây
  giữa vuốt, đạt 10/10 có JPEG đổi, p50/p95 516,4/792,6 ms. Có 256 frame
  trong ring lọc khoảng đo. Không so phần trăm với lượt cũ nghỉ 1 giây.
  Lượt timestamp đầu bị SIGTERM sau sáu ảnh, chưa có JSON kết quả hoàn chỉnh,
  không dùng để kết luận. Viewer và guest còn sống. Đang chạy lại từng batch
  ngắn có ghi tiến độ từng lượt để tránh mất mẫu.
- Lượt probe đầu tại `response-code/live-before/swipe.json` chạy nhầm trên
  trang Date & Time của Settings, đã loại khỏi so sánh độ mượt Home.
  Phải xác nhận ảnh Home trước mọi lượt đo lại.
- `scripts/test_panel_scan.py` được mở rộng kiểm tra chính xác từng byte
  ở các width 1/15/16/17/31/32/33/1488, nhiều hàng có padding và alpha khác
  nhau. Mục tiêu benchmark giảm ít nhất 15% trên cùng host trước khi deploy.

## Kết quả trên runtime đã sửa scanout

- Bản sửa hash scanout đã build và triển khai. Cache 256 MiB mở được Settings
  **5/5 tiến trình mới** cùng một phiên boot, không tăng watchdog, có trang
  General và điều hướng About. Cache 64 MiB trên cùng kernel vẫn watchdog.
- Vuốt ở 256 MiB có JPEG thay đổi **10/10 lượt**, p50 405,7 ms, p95 693,6 ms,
  so với 7/10 và p50 602,3 ms ở lượt 64 MiB sau sửa. Mỗi cấu hình chỉ một
  lượt đo, khác trạng thái widget/cache, chưa coi là kết luận A/B thống kê.
  Độ trễ này tới JPEG server và có thể lẫn animation trước, chưa đo browser.
- Ring riêng lượt 256 MiB có 67 frame, encode p50/p95 7,81/12,34 ms,
  receive 4,99/8,84 ms. Interval p50/p95 234/398 ms chứa cả khoảng nghỉ
  giữa vuốt, không dùng để tuyên bố FPS. Trải nghiệm còn chậm, chưa đạt
  mục tiêu 100 ms hay 30 FPS của kế hoạch.
- Cache 256 MiB làm tăng PSS lên khoảng 18,8 GiB và host SwapUsed khoảng
  1,8 GiB ở máy RAM 32 GiB. Chưa đổi mặc định CLI vì chưa đạt ngân sách RAM.
  Runtime giữ 256 MiB để người dùng kiểm tra, Metal vẫn thiếu bundle arm64e.
- Đã xác minh ảnh cuối là Home, giữ guest chạy tại 127.0.0.1:8080.
  Cấu hình và checksum cuối ở `build/performance/settings-render-256/final-runtime.json`.
- Regression scanout qua trước/sau RED/GREEN. Full translation suite còn
  lỗi shared-clone và private-files trên QEMU hiện có, không báo tất cả PASS.
  Các lỗi này chưa chứng minh là nguyên nhân Settings hay lỗi render còn lại.

## Điều tra Settings và frame bị bỏ khi vuốt

- Preferences mới PID 137092 có ba mẫu main thread đi từ vòng Mach receive,
  qua SettingsHost/SiriSetup/Foundation, rồi tới cây layout UIKit/SwiftUICore.
  Các mẫu khác nhau, chưa chứng minh deadlock hoặc một IPC bị mất.
  Artifact tại `build/performance/settings-render-rca/`.
- `perf` bị host chặn với perf_event_paranoid=4. Không đổi cấu hình host.
- RCA scanout xác nhận một lỗi độc lập. Nhánh NEON của `hostlink::scan`
  XOR các vùng v0/v2 và v1/v3 trước khi băm. Hai ảnh 16 pixel có màu phẳng
  khác nhau cho cùng hash. Bên gửi bỏ frame khi hash trùng, gây giữ ảnh cũ.
- RED bằng `python3 scripts/test_panel_scan.py` chạy đúng hàm scan trích từ
  mã sản xuất qua cross-compiler và QEMU, thất bại với
  `PANEL_SCAN_CHANGED_FRAME_SUPPRESSED`.
- Kế hoạch sửa tại `kernel/hostlink.cpp`, giữ bốn accumulator hiện có,
  đưa từng vùng vào FNV theo thứ tự thay vì XOR mất dữ liệu trước băm.
  Không đổi wire format, pixel conversion hay hành vi Settings. Test
  `scripts/test_panel_scan.py` kiểm tra ảnh ổn định, ảnh đổi màu và RGBA đầu ra.
  GREEN đã qua, kernel build thành công và runtime đã restart với PID 138073,
  cùng cache 64 MiB và encoder C++. Đang chờ Home để thử lại.
- Bộ translation chạy ngoài sandbox có process_vm, DC ZVA, mremap alias và
  scan regression PASS. Các test shared-clone (hai biến thể) và private-files
  vẫn FAIL trên QEMU hiện có. Không báo toàn bộ suite PASS.
- Guest sau sửa ở cache 64 MiB vẫn watchdog Settings, host PID 141242,
  guest PID 182. Scanout fix không giải quyết được cold launch này.
- Thử lại 10 vuốt với kernel mới. 7/10 có JPEG thay đổi, p50 602,3 ms,
  lớn nhất/p95 987,9 ms, 3 timeout 2 giây. Ring lọc riêng khoảng thử có 86
  frame, encode p50/p95 5,18/9,73 ms, receive 3,65/5,69 ms. Một lượt mỗi bản,
  khác trạng thái widget nên chưa kết luận mức cải thiện. Lỗi bỏ frame đã được
  sửa bằng regression tổng hợp, trải nghiệm guest vẫn chưa đạt.
- Đang thử riêng cache 256 MiB (guest PID 142273) để kiểm tra chi phí dịch
  lại mã. Không tăng timeout watchdog và không đổi cache mặc định.
  Boot 45 giây, 14 mẫu, PSS p50/p95 14.075/15.932 MiB, PSI some avg10
  p50/p95 0,04/0,51%, swap tiến trình 0 MiB. Đây là cửa sổ boot khác pha
  nên không so trực tiếp với PSS idle của cache 64 MiB.
- Cache 256 MiB đã có kết quả khác biệt. Preferences host PID 145187 hiện
  trang General ở mẫu 16,2 giây, còn sống qua 32,5 giây và hơn một phút.
  Chạm About sau đó đã hiện trang thông tin thiết bị. Không có termination
  của Preferences trong log lượt này. Artifact tại
  `build/performance/settings-render-256/`.
- Đọc bộ đếm tb_flush_count của QEMU qua /proc/PID/mem bị host từ chối
  quyền, dù biết offset từ symbol/disassembly của bản QEMU tự build.
  Không sửa quyền ptrace host. Vì vậy mới có tương quan cache lớn với mở
  app thành công, chưa có phép đo trực tiếp chứng minh cache flush là cơ chế.
- Hoàn tất **5/5 lượt mở mới Settings** ở 256 MiB. Host PID lần lượt
  145187, 146311, 146538, 146804, 147142. Mỗi lượt quan sát 32,5 giây,
  có ảnh trang General, tiến trình còn sống, không có watchdog Preferences
  trong log từng lượt. Giữa lượt gửi SIGTERM riêng Preferences (đang chỉ đọc),
  rồi trở về Home. Lượt đầu còn xác minh điều hướng General → About.
  Các lượt chung một phiên boot, chưa phải 5 cold boot. Không đổi mặc định CLI.
- Phiên hiện tại PID 142273 dùng cache 256 MiB. Lệnh khởi động lại để giữ
  cấu hình đã kiểm tra là `idroid-x86 session start --root /home/bit01/idroid-ipad/root --translation-cache-mib 256 --panel-port 27042 --web-port 8080`.
  Cần dùng đường dẫn QEMU, ikernel và helper trong runtime qua các biến
  IDROID_QEMU_AARCH64, IDROID_IKERNEL, IDROID_EXEC_HELPER như lượt triển khai.
  Chưa xác minh 128 hoặc 192 MiB có đủ thay thế cho 256 MiB hay không.
- Chi phí cache 256 MiB cần lưu ý. Mẫu repeated-settings 20 giây cho PSS
  p50/p95 18.779,72/18.841,21 MiB, khoảng 21% trên mẫu app-launch 64 MiB
  trước đó, khác thời điểm và tập tiến trình. Host MemAvailable 9.719 MiB,
  SwapUsed 1.829 MiB, PSI avg10 0%. Tổng Swap trong smaps là 11.809 MiB
  có thể cộng trùng các trang shared, không dùng số này làm swap vật lý.
  Chưa đạt mục tiêu tăng PSS tối đa 10% của kế hoạch. Cần cân nhắc thử 128/192
  MiB trước khi chọn mặc định cho máy ít RAM.
- Đo scheduler trên lần mở Settings sau sửa scanout. Trong 11,25 giây,
  main thread chạy 10,56 giây CPU và chỉ chờ runqueue 0,010 giây.
  Không có dump stack trong lượt này. Đây là bằng chứng CPU-bound ở cửa sổ đo,
  không xác định được hàm tốn CPU nếu thiếu profiler.
- Microbenchmark memcpy 150 lần frame 1488×2266 mất 0,418 s với CPU max,
  0,400 s với SVE tắt. Một lượt này chưa đủ kết luận lợi ích, không đổi CPU flags.

## Triển khai runtime và kiểm tra guest tiếp nối

- Đã chạy `idroid-x86 install-runtime` ngoài sandbox. Checksum kernel build và
  runtime trùng `a7d946e755b2282ee9be35cb598890c7ae8010c0943ab082ac6568eb72444b60`.
- Đính chính trạng thái trước đây. Sandbox không thấy đầy đủ tiến trình/socket
  host nên báo STOPPED, nhưng ngoài sandbox phiên PID 112569 vẫn chạy từ build
  trong repo, cache 64 MiB. Đã stop phiên này theo yêu cầu triển khai và restart.
- Phiên mới PID 131453 dùng QEMU từ runtime ext4, kernel runtime, cache 64 MiB,
  panel 27042, viewer 8080, encoder C++. Chưa bật GPU do thiếu bundle arm64e.
  Argv thực xác nhận `--guest-env CA_DISABLE_ASYNCHRONOUS=1` từ launcher hiện có.
  Giữ cấu hình này khi đo, không coi đây là thử nghiệm A/B của cờ đó.
- Home đã xuất hiện sau khoảng 3 phút. Một số widget trắng, wallpaper đen.
  Đã yêu cầu một stack dump SpringBoard bằng SIG30 trong giai đoạn boot,
  có thể làm chậm vài giây. Log có watchdog WidgetRenderer, DockFolderViewService
  và WorldClockWidget. Không gọi đây là boot sạch watchdog.
- Đo boot-to-idle 60 giây bằng `scripts/measure_linux_x86.py`, 24 mẫu procfs.
  PSS p50 16.565,36 MiB / p95 16.982,09 MiB, swap guest theo procfs 0 MiB,
  memory PSI some avg10 0%. Chỉ có một frame trong cửa sổ này.
  Artifact tại `build/performance/runtime-verification-idle/`.
- Đã thử 10 vuốt ngang, mỗi vuốt 350 ms, chờ JPEG thay đổi tối đa 2 giây,
  lấy ảnh vùng giữa màn hình để bỏ status bar/dock. 7/10 lượt có thay đổi,
  từ 93 đến 1.811 ms, 3/10 timeout. Ảnh có vùng xám và màn hình đen trong
  animation. Đây là phản hồi JPEG server có thể bị ảnh hưởng bởi animation
  trước đó, chưa phải độ trễ input-to-display hoặc một mẫu FPS hợp lệ.
- Ring panel sau vuốt có 86 frame kể từ boot, encode p50 5,75 ms / p95
  khoảng 10 ms, receive p50 3,95 ms / p95 khoảng 9,1 ms. Ring chứa cả idle
  và boot nên không dùng interval toàn ring để tính FPS khi cuộn.
  `/api/metrics` báo encoder=pillow do đọc thuộc tính `name` không tồn tại,
  trong khi `/api/status` và argv xác nhận C++. Dùng status để xác nhận backend.
- Artifact ảnh, log thử mở app, raw timing và checksum được lưu dưới
  `build/performance/runtime-verification/`.
- **Settings FAIL trong một lượt cold launch.** Preferences host PID 135646,
  guest PID 204 có mặt từ mẫu 2,1 giây đến 22,3 giây, biến mất ở mẫu 24,4 giây.
  Không thấy cửa sổ Settings trong các ảnh. Log xác nhận RunningBoard PID 26
  kết thúc với namespace 0xa, code 0x8badf00d. Xem Settings.log và Settings.json.
- **Files mở được trong một lượt.** Ảnh 6,1 giây đã có cửa sổ trắng trong
  animation, ảnh 26,4 giây có toolbar Recents/Shared/Browse. Chạm Recents sau
  lượt quan sát hiển thị trạng thái chọn và nội dung “On My iPad is Empty”.
  Sau khi chờ tiếp, Recents hiện đầy đủ “No Recents” và hướng dẫn tài liệu
  vừa mở sẽ xuất hiện tại đây. Process host PID 135959 tên **Files**, không phải DocumentsApp nên bộ lọc tên
  trong Files.json không bắt được. Đã đối chiếu bằng ps con của launchd và ảnh.
  Không có log termination của Files trong cửa sổ kiểm tra. Chưa thử đọc/ghi file
  và chưa đạt ma trận 5 lần mở mỗi app.
- Phản hồi JPEG trong 7 lượt vuốt có thay đổi có p50 602,7 ms, p95 1.811,1 ms,
  cộng 3 timeout ở 2 giây. Kết quả chưa đạt mục tiêu tương tác, không quy đổi
  thành độ trễ màn hình trình duyệt. Không có cơ sở tuyên bố 30/60 FPS.
- Mẫu 15 giây khi thử app cho PSS p50 15.543,95 MiB, p95 15.686,23 MiB,
  PSI 0%, swap tiến trình guest 0 MiB. Ring 256 frame kể từ trước cửa sổ đo
  cho encode p50 4,81 / p95 9,41 ms và receive 3,41 / 5,30 ms. Không coi
  ring này là toàn bộ frame sinh riêng trong 15 giây. Artifact tại
  `build/performance/runtime-verification-apps/`.
- Ưu tiên tiếp theo là timeline cold launch Preferences và nguyên nhân lỗi
  render khi vuốt. Metal vẫn chưa được kiểm thử vì thiếu bundle arm64e.
  Chưa có số đo A/B để kết luận bản sửa staging làm nhanh guest.
  Giữ cache runtime 64 MiB, không đổi mặc định CLI, trở về Home sau thử.

## Review tiếp nối tại `429e5b4d`

Đã sửa hai lỗi với test thất bại trước bản sửa.

- `PanelRuntime.stage` chỉ cài thư viện khi nguồn tồn tại, không dọn bản cũ.
  LinuxSession chọn encoder theo file đích nên có thể nạp bản không còn được đóng gói.
  Sửa tại tầng staging, unlink file cũ và giữ nguyên mapping của tiến trình đang chạy.
- `LinuxProcessSampleSource` cộng số liệu đọc được rồi coi đó là tổng khi có
  tiến trình không đọc được smaps. Sửa tại adapter, trả giá trị thiếu cho cả
  PSS/RSS/Swap cùng lý do khi dữ liệu không đầy đủ.
- Phạm vi file gồm hai module trên và hai test integration tương ứng.
  Hợp đồng stage vẫn trả tuple entrypoint/encoder tùy chọn. Metric thiếu vẫn dùng
  `PerformanceSample(value=None, missing_reason=...)`. Không đổi chiều phụ thuộc.
- RED đã xác minh bằng hai suite integration, 7 test, 4 assertion thất bại đúng
  lỗi. GREEN sau sửa, 7/7 test qua. Test encoder xác nhận mapping cũ vẫn đọc được
  sau unlink và stage lặp lại thành công. Test procfs xác nhận thiếu một tiến
  trình sẽ không công bố tổng RAM thấp giả.
- Review audit phát hiện `MetricSummary` và `SummarizePerformanceRun` cùng file.
  Đã chuyển kiểu kết quả sang `domain/value_objects/metric_summary.py`, giữ import
  cũ khả dụng qua module use case. Audit strict qua 34 file, 0 lỗi, 0 cảnh báo.
- Suite Linux x86 qua 57/57 test sau hai bản sửa. Test thống kê qua 2/2 sau
  tách kiểu dữ liệu. Diff không có lỗi whitespace.
- Chưa triển khai vào runtime hay đo lại guest. Các thay đổi tăng độ tin cậy
  staging và số đo, chưa có bằng chứng tăng FPS. Bước tiếp theo xác minh đường
  Metal guest và timeline mở Settings trên phiên bản runtime thực tế.
- Phát hiện cũ về build bỏ 18 test đã được xử lý trong HEAD hiện tại.

## Kế hoạch cải thiện độ mượt

Xem [kế hoạch đo và tối ưu Linux x86](LINUX_X86_PERFORMANCE_PLAN.md).
Đã đo trên host tại `a7caa90f` cùng working tree hiện tại. Trung vị encode
C++ 4,283 ms, Pillow 16,292 ms. Probe mã lặp QEMU cho thấy cache 64 MiB có
lợi khi chạy lại cùng khối mã, tăng PSS khoảng 18,5 MiB so với 16 MiB trong
một tiến trình thử. Chưa có số đo tương tác guest. Phiên đang dừng, chưa đổi
cache mặc định, kernel, runtime hay rootfs.

**Mốc kế tiếp** — Kiểm tra đúng bản runtime và encoder đang nạp, đo Home
với cache 16 MiB rồi tái hiện riêng việc mở Settings và Files. Ghi số liệu
trước và sau mỗi thay đổi vào mục này.

## Review Linux x86 tại `a7caa90f` và các thay đổi chưa commit

- Tại thời điểm review, `./scripts/idroid-x86 status` báo **STOPPED**. Rootfs
  `~/idroid-ipad/root` tồn tại nhưng thiếu `System/Library/Extensions/reims-graphics.bundle`.
  Chưa xác minh Metal từ guest hay việc mở app trong lượt này.
- Khi triển khai, cập nhật mục này sau mỗi mốc với thay đổi, lệnh kiểm thử,
  kết quả và phần chưa xác minh. Ghi riêng kết quả trên host và trong guest.

### Phát hiện khi review (chưa sửa mã)

1. **P1 — Chọn sai driver có thể chặn GPU.** Với thư mục tạm chỉ chứa
   `asahi_icd.json` và `lvp_icd.json` từ máy này, [bộ chọn ICD](../../tools/linux_x86/application/use_cases/select_linux_vulkan_icd_use_case.py#L104)
   chọn Asahi theo tên và [session](../../tools/linux_x86/linux_session.py#L223)
   ép `VK_ICD_FILENAMES` về một file. Kiểm tra riêng từng file bằng
   `env -u DISPLAY -u WAYLAND_DISPLAY VK_ICD_FILENAMES="$file" vulkaninfo --summary`
   cho thấy Asahi trả `ERROR_INITIALIZATION_FAILED`, LVP thấy llvmpipe.
   Fallback M15 chỉ xét tên file. Cần test máy có nhiều ICD, xác minh thiết bị
   thực trước khi ép driver và giữ lựa chọn tường minh của người dùng.
2. **P2 — Viewer có thể thoát khi cài lại.** Trong thư mục tạm, stage với
   `libidroid-panel-encoder.so` giả chứa ba byte `old`, rồi stage lại khi
   nguồn đã bỏ thư viện. [PanelRuntime.stage](../../tools/linux_x86/panel_runtime.py#L32)
   trả `None` cho encoder nhưng vẫn giữ file đích. [LinuxSession](../../tools/linux_x86/linux_session.py#L248)
   truyền file này qua `--native-encoder`. Viewer thoát mã 1 với `file too short`.
   Cần test nâng cấp từ bản có encoder sang bản chỉ dùng Pillow.
3. **P2 — Thiếu 18 test trong lệnh build.** [Bước 5](../../scripts/build-linux-x86.sh#L42)
   liệt kê thủ công, bỏ qua 15 test lifecycle và 3 test panel runtime.
   Nên chạy đủ hai suite này trong build.

### Kiểm chứng trên host

- `PYTHONPATH=. python3 -m unittest $(find tests/host/linux_x86 -name 'test_*.py' | sort)` qua 46/46.
- `ctest --test-dir build/linux-x86_64/platform-tests --output-on-failure` qua 14/14 trên binary có sẵn.
- `python3 -m unittest scripts/test_{web_panel,web_panel_bridge,frame_encoder,native_panel_encoder,panel_receive}.py`
  qua 23/23 khi chạy ngoài sandbox do socket bị chặn trong sandbox.
  Hai test Node `test_web_panel_browser.js` và `test_web_panel_recovery.js` đều qua.
- CodingPlan `audit_solid_and_completeness.py --target tools/linux_x86 --strict --fail-on-warn`
  kiểm tra 29 file, 0 lỗi, 0 cảnh báo. Chưa build lại hoặc boot guest.
- Trước khi commit, kiểm tra `git diff --ignore-space-at-eol --stat` và
  `git status --short`. Nhiều file chỉ khác cuối dòng. Package
  `docker/idroid_web_panel/` và các module ICD mới vẫn chưa được Git theo dõi.

### Ghi nhận từ các phiên trước

> Chẩn đoán tiếp theo xác nhận **Preferences bị watchdog**: RunningBoard gọi
> `terminate_with_payload(370, 0xa, 0x8badf00d, 0)`. Stack cho thấy luồng chính
> chờ ulock/libdispatch trong khởi tạo UIKit và luồng khác chờ IPC
> BoardServices/UIKitServices. Chưa xác định nguyên nhân khiến yêu cầu không
> hoàn tất; chưa có bản sửa mở app được xác minh. Đã sửa C++ để log thường giữ
> namespace/code thay vì chỉ “signal 9”, test native/ARM64 và build kernel qua,
> nhưng chưa áp dụng kernel vào phiên đang chạy. Xem
> [app-watchdog-diagnosis.md](app-watchdog-diagnosis.md). Mọi cấu hình log tạm đã
> được khôi phục và viewer 8081 đang hiển thị Home.

> Kiểm tra tiếp nối trên phiên chạy lúc 06:55–07:02 UTC cho thấy thông tin
> “0 fault / mở app bình thường” bên dưới chưa đủ để kết luận trạng thái hiện tại.
> Viewer mới xác nhận ban đầu là logo Apple, sau đó Home xuất hiện. Settings và
> Files đều tạo tiến trình nhưng không hiện cửa sổ rồi bị RunningBoard kết thúc
> bằng signal 9. Chưa xác định nguyên nhân render/watchdog/cache.
>
> Đã sửa đóng gói viewer ext4 (package Python, HTML, C++ library), thay file nguyên
> tử và lỗi tùy chọn cache bị lệnh cuối ép về 16 MiB. Viewer phụ 8081, PID 54113,
> đang chạy từ ext4 và báo `encoder=cpp`. Mặc định cache vẫn 16 MiB. Xem
> [panel-runtime-packaging.md](panel-runtime-packaging.md) cho test, ảnh và sự cố
> test staging đã được khôi phục. Phiên guest không khởi động lại trong lượt này.

- **Branch:** `port/linux-x86` (tách từ `main`)
- **Kiến trúc hiện tại:** Chạy trực tiếp `ikernel` (`arm64`) trên **host Linux `x86_64` kernel (Ubuntu 24.04 WSL 2)** thông qua patched `qemu-aarch64` (user-mode, **không cần ARM64 VM**) + Pre-thread native `x86_64` `exec-validation-helper`, đi kèm CLI kiểu Waydroid ([idroid-x86](../../scripts/idroid-x86)). Toàn bộ runtime binaries được tự động stage sang **WSL native ext4** (`~/.local/share/idroid-x86/runtime/bin`) để tránh hoàn toàn độ trễ 9P/DrvFs của `/mnt/c`.
- **Chuẩn code:** `CodingPlan` Clean Architecture + SOLID (`audit_solid_and_completeness.py --strict --fail-on-warn`: 0 errors, 0 warnings), mọi commit có DCO `Signed-off-by:`.
- **Kết quả boot trước đây:** iPadOS `27.2.1` (`iPad14,1` / `24B156`) đã boot sạch **0 fault, 0 jetsam thrash** tới **Home Screen đầy đủ** (`1488×2266`, Clock/News/Weather widgets, FaceTime, Files, Reminders, Maps, Settings, Safari, Dock đầy đủ), RAM vật lý thực tế (Total PSS) **3.68 GiB** đúng ngân sách 4 GiB của iPad mini 6 thật (giảm từ `11.33 GiB` + `3.8 GiB` swap).

---

## 1. Các mốc triển khai (snapshot lịch sử khi M15 chưa commit)

Các nhãn “uncommitted” và “this commit” bên dưới được giữ từ nhật ký gốc;
chúng mô tả snapshot đó, không phải trạng thái Git hiện tại.

| Mốc | Commit | Nội dung chính | Trạng thái kiểm chứng |
| --- | --- | --- | --- |
| **M1** | `c5e3f59d` | L0/L1 Platform Seam chuẩn SOLID (`kernel/platform/**`, 18 files) + 14 C++20 host tests (`tests/host/platform/**`) | 14/14 C++20 `ctest` PASS (Clang 23 Win + GCC 13.3 Linux), SOLID audit 0 err / 0 warn |
| **M2** | `e4ba9029` | `LinuxArm64UcontextAdapter`, `tools/linux_x86/**` orchestrator (13 Python tests), và [build-linux-x86.sh](../../scripts/build-linux-x86.sh) | 13/13 Python `unittest` PASS, `aarch64-linux-gnu-g++` check PASS |
| **M3** | `9229d1d7` | Nối platform seam vào `kernel/trap.cpp` & `kernel/commpage.h`; thêm cờ target CPU (`-ldar`, `-nopauth`, `-nolse2`, `-softpacga`) và `-ikernel none` vào `tools/fwprep` | Linux `x86_64` + Linux `arm64` + Android NDK 30 `arm64-v8a` `[57/57]` + Go tests PASS |
| **M4** | `f51a1fd8` | Inclusive `--syscall-user-dispatch` ([qemu-10.2-inclusive-syscall-dispatch.patch](../../tools/linux_x86/patches/qemu-10.2-inclusive-syscall-dispatch.patch)) + Pre-thread `exec-validation-service` (`kernel/exec_validation_*`, `tools/exec_validation_server.cpp`) | [test-exec-validation-service.sh](../../scripts/test-exec-validation-service.sh) PASS (native + translated + proc validator RED/GREEN) |
| **M5** | `9342678b` | CLI kiểu Waydroid [idroid-x86](../../scripts/idroid-x86) + clean-room `arm64e` Mach-O smoke test (`SyntheticMachoFixtureWriterAdapter`, 17 Python tests) | Live `./scripts/idroid-x86 smoke` PASS (`IDROID_HOST_KERNEL_MACHO_OK pid=100`, `exit 0`) |
| **M6** | `fabc1af6` | Thêm [idroid-x86-ikernel](../../scripts/idroid-x86-ikernel) + `idroid-x86 init --ipsw`; fix QEMU 10.2.0 `plugins/core.c:292` bằng `--disable-plugins` và `-cpu max,pauth=off` | Cài IPSW `iPad14,1` (`24B156`) trong `1m16s` (chạy `/sbin/newfs_apfs` thật trong `1.225s`); boot `launchd` → `fsck` → 20+ daemons |
| **M7** | `87198869` | Fix 2 root causes chặn boot GUI bằng 2 patch QEMU 10.2.0 ([qemu-10.2-process-vm-rw.patch](../../tools/linux_x86/patches/qemu-10.2-process-vm-rw.patch) + [qemu-10.2-dcz-64.patch](../../tools/linux_x86/patches/qemu-10.2-dcz-64.patch)) + 2 regression tests (`translated_process_vm_rw_test.c`, `translated_dcz_blocksize_test.c`) | **ZERO FAULTS** toàn hệ thống iPadOS 27.2.1; `backboardd` mở `127.0.0.1:27042` và đẩy live Home Screen **1488×2266** (1,463+ frames) lên `http://127.0.0.1:8080` |
| **M8** | `ec1fcc50` | Đồng bộ `_COMM_PAGE_MEMORY_SIZE` (`0x038`) về `4 GiB` thật (`identity::physical_memory_bytes()`), thêm `device_memory::effective_pressure_kb`, và siết `-tb-size 16` (16 MiB TCG JIT cache/tiến trình) | `DEVICE_MEMORY_PROFILE_OK` + `smoke` PASS; RAM thực tế giảm từ **11.33 GiB** xuống **3.15–3.68 GiB** (swap `75 MiB`) |
| **M9** | `ae8b2f4b` | Tự động stage toàn bộ runtime binaries (`qemu-aarch64`, `ikernel`, `exec-validation-helper`, `fwprep`, `web-panel.py`) sang WSL native ext4 (`~/.local/share/idroid-x86/runtime/bin`, lệnh `idroid-x86 install-runtime`); fix jetsam level-0 thrashing trong `kernel/proc.cpp` (scale áp lực 4 GiB theo tỷ lệ host availability thay vì cộng gộp overhead JIT QEMU làm `avail_kb = 0` và giết `containermanagerd_system` / chặn mở app) | 100% tiến trình chạy từ `/home/bit01/.local/share/idroid-x86/runtime/bin`; **0 fault, 0 jetsam thrash**, Total PSS **3.68 GiB** (78 tiến trình), host WSL còn `11 GiB` available |
| **M10** | `fbceaa57` | Port & build host GPU stack cho Linux `x86_64`: `libreims_vgpu.so` (188M, fix sysroot `EGL` + `libdecor-0` cho `sdl3-sys`), `reims-vgpu-compile` (14M), và [gpu-host](../../gpu/host/gpu-host.cpp) (6.2M, tách `#ifdef __ANDROID__` khỏi [display_out.hpp](../../gpu/host/display_out.hpp)) qua [build-linux-gpu-host.sh](../../scripts/build-linux-gpu-host.sh) | `reims-device-direct` (`REIMS_CREATE status=0`) và `gpu-host -v --surface-ram 128` (`wire 3, region 1024 MiB, listening`) PASS trên `llvmpipe` (Vulkan 1.4.318) |
| **M11** | `3bd6cb1e` | Nối `--gpu` và `--surface-ram` vào [linux_session.py](../../tools/linux_x86/linux_session.py) + [idroid-x86](../../scripts/idroid-x86) (tự động launch/dừng `gpu-host`, chờ `gpu.sock`, truyền `--gpu` vào `ikernel`) | Session `--gpu` chạy live (`ikernel PID 378`, `gpu-host PID 376`, `encoder=cpp`, `connected: true`, `0` fault). **Ghi chú:** vẫn cần `reims-graphics.bundle` (`arm64e`) trong `/System/Library/Extensions/` của rootfs để guest Metal driver mở context tới `gpu-host` |
| **M12** | `eeb59ce7` | Hạ trần `ondemand_pct` của `shed_levels()` từ `30%` xuống tối đa `18%` trong [proc.cpp](../../kernel/proc.cpp) + regression test trong [procmemorypressuretest.cpp](../../tests/host/procmemorypressuretest.cpp) | `procmemorypressuretest` PASS (`ondemand_pct=18 budget=0` ở `28%` RAM trống trên máy 4 GiB), hết vòng lặp jetsam giết widget/`MercuryPosterExtension` |
| **M13** | `4fbfe072` | Dọn `scratch/.ikernel-shm` trong `stop()` và trước `start()` của [linux_session.py](../../tools/linux_x86/linux_session.py) | Tránh giữ `.ikernel-shm` cũ giữa các lần `session stop`/`start`; boot live `ikernel PID 6496` |
| **M14** | `2137ceb9` | Dọn toàn bộ tiến trình con `setsid()` gắn với `--scratch` của session trong `LinuxSession._terminate_scratch_processes()` ([linux_session.py](../../tools/linux_x86/linux_session.py)), bỏ gọi trùng `stage_native_runtime 0` trong `_session-run` ([idroid-x86](../../scripts/idroid-x86)), và thêm test [test_stop_terminates_setsid_descendants](../../tests/host/linux_x86/integration/test_session_lifecycle.py) | Fix dứt điểm `launchd` crash `BUG IN CLIENT OF LIBPLATFORM: asl fd already initialized` (`0x18c3a4268`) do `logd` mồ côi giữ `/var/run/syslog` sống qua các lần restart: `12/12` `test_session_lifecycle.py` PASS; live boot 25s `0` crash và `session stop` dọn sạch `0` process / `0` socket `syslog` |
| **M15** | *(uncommitted)* | Thay hardcode `lvp_icd.json` trong [linux_session.py](../../tools/linux_x86/linux_session.py) bằng tầng chọn Vulkan ICD chuẩn SOLID (`VulkanIcdSelectionResult`, `VulkanIcdManifestCatalogPort`, `SelectLinuxVulkanIcdUseCase`, `FilesystemVulkanIcdManifestCatalogAdapter`) nối qua [linux_x86_micro_vm_container.py](../../tools/linux_x86/composition/linux_x86_micro_vm_container.py): tôn trọng `VK_ICD_FILENAMES` nếu set tay → ưu tiên `nvidia_icd.json` → hardware ICD khác → tự fallback `lvp_icd.json`. Sửa stub thiếu `ExecValidationService` trong [test_gpu_host_pidfd.py](../../tests/host/test_gpu_host_pidfd.py). Rebuild toàn bộ Linux `x86_64` + `arm64` + `gpu-host` + `vulkan-probe` + `exec-validation-helper` trên Ubuntu 24.04 native `ext4` (`/home/bit01/Documents/iDroid`) | `14/14` C++20 `platform-tests`, `46/46` `tests/host/linux_x86` Python tests, `12/12` `tests/host/test_gpu_*.py`, `./scripts/idroid-x86 smoke` (`IDROID_HOST_KERNEL_MACHO_OK pid=100`), và E2E `gpu-host` với `nvidia_icd.json` đều PASS. Sau reboot Ubuntu 24.04: NVIDIA GTX 1660 Ti (`595.112.07`, Vulkan `1.4.329`, `HARDWARE_TRANSFER_OK 0.129 ms`); `idroid-x86 install-runtime` OK; `idroid-x86 init` giải nén IPSW `iPad14,1` (`24B156`) vào `/home/bit01/idroid-ipad/root` trong **42s**; `session start --gpu` chạy live (`ikernel PID 6747`, `gpu-host PID 6745` đang giữ `77 MiB` VRAM trên GTX 1660 Ti qua `/usr/share/vulkan/icd.d/nvidia_icd.json`, `web-panel` `connected: true`, `encoder=cpp`). **Ghi chú:** vẫn cần `reims-graphics.bundle` (`arm64e`) trong `/home/bit01/idroid-ipad/root/System/Library/Extensions/` để guest Metal driver kết nối tới `gpu-host` |
| **M16** | *(uncommitted)* | Fix lỗi thiếu CPU wallpaper/app fallback cho `iPad14,1` (`padCacheUUID = a9b5c49dec3a39079f126fb734da05a1`): (1) Trong [tools/fwprep/cache.go](../../tools/fwprep/cache.go), bật `padCPU: true` cho `+[PUIImageOnDiskFormat defaultFormat]` (`0x1B409055C`, dùng PNG thay ASTC để tránh nền wallpaper đen), 4 patch `QuartzCore` RGBA8 (`0x1843BA9B8`, `0x1843BA9D4`, `0x1846BCAD0`, `0x1846BCAEC`), và 4 patch `WeatherUI` (`0x204EF2CE0`, `0x204EB8A9C`, `0x2051E8F9C`, `0x2051E9018`), đồng thời xuất `idroid-cpu-apps` cho cả `padCacheUUID`; (2) Trong [kernel/loader.cpp](../../kernel/loader.cpp), đổi `needs_cpu_apps()` từ `identity::phone()` sang `identity::ios()`; (3) Thêm regression test `TestPadCPUOverlayIncludesWallpaperAndAppFallbacks` trong [tools/fwprep/cache_test.go](../../tools/fwprep/cache_test.go) | `TestPadCPUOverlayIncludesWallpaperAndAppFallbacks` RED → GREEN; `build-linux-x86.sh` (`14/14` C++20 + `28/28` Python + `fwprep` + `ikernel`) PASS; `fwprep job -root /home/bit01/idroid-ipad/root` xuất đủ `idroid-cpu` (6 words) và `idroid-cpu-apps` (7 words); live boot `ikernel` xác nhận áp dụng đủ cả `idroid-cpu`, `idroid-always` và `idroid-cpu-apps` |
| **M17** | *(uncommitted)* | Fix lỗi `./scripts/idroid-x86 show-full-ui` gọi `tools/panel.py 127.0.0.1 27042` sai tham số (in docstring và thoát mã 1) trong [scripts/idroid-x86](../../scripts/idroid-x86): `cmd_show_ui()` luôn in `http://127.0.0.1:<web.port>` và tự mở trình duyệt qua `xdg-open` khi có `DISPLAY`/`WAYLAND_DISPLAY`; thêm regression test `test_show_full_ui_opens_web_url_instead_of_invalid_panel_args` trong [test_session_lifecycle.py](../../tests/host/linux_x86/integration/test_session_lifecycle.py) | `16/16` `test_session_lifecycle.py` PASS (RED → GREEN) |
| **M18** | `233d7fda` | Triển khai [LINUX_X86_PERFORMANCE_PLAN.md](LINUX_X86_PERFORMANCE_PLAN.md) (P0a + P2 + Mục 4 CodingPlan): (1) Chạy benchmark P0a (`test_native_panel_encoder.py --benchmark`: Pillow `23.415 ms` vs C++ `4.698 ms`; `probe_translation_cache.py`: `16 MiB` ~`397 ms` / `41.9 MiB PSS`, `32 MiB` ~`422 ms` / `59.4 MiB PSS`, `64 MiB` lượt 2–3 giảm còn `9.4–10.0 ms` / `54.8 MiB PSS`); (2) Bổ sung `test_panel_runtime.py`, `test_session_lifecycle.py` và 3 bộ test đo hiệu năng mới vào bước 5 của [build-linux-x86.sh](../../scripts/build-linux-x86.sh); (3) Xây dựng module đo chuẩn SOLID (`PerformanceSample`, `PerformanceSampleSource`, `SummarizePerformanceRun`, `LinuxProcessSampleSource`) + `PanelBridge.metrics_snapshot()` (`GET /api/metrics`, giữ nguyên `/api/status`) + CLI [measure_linux_x86.py](../../scripts/measure_linux_x86.py) xuất `build/performance/<run>/{samples.jsonl,summary.json}`; (4) Đo A/B P2 trên `iPad14,1` (`16 MiB` vs `64 MiB`, `20` lần vuốt) | `build-linux-x86.sh`: `14/14` C++20 + `54/54` Python tests PASS; `test_web_panel_bridge.py` + `test_web_panel.py`: `15/15` PASS. **So sánh A/B P2 (`build/performance/`):** ở **`16 MiB`**, sau `150s` chỉ lên được `1` frame (chưa tới Home trong cửa sổ đo, `total_pss_mib=9,359 MiB`, `139` tiến trình); ở **`64 MiB`**, lên Home và xuất `24` frame trong `20s` vuốt (`frame_interval_ms` `p50=32.24 ms`, `p95=3511.83 ms`, `panel_encode_ms` `p50=8.86 ms`, `panel_recv_ms` `p50=6.48 ms`, `total_pss_mib=15,547 MiB`, `swap=0.00 MiB`, `PSI=0.00%`). **Quyết định:** Dùng `--translation-cache-mib 64` trên máy 31 GiB RAM (giữ mặc định `16 MiB` trong script cho máy RAM thấp); giới hạn còn lại là CPU rendering `backboardd` khi chưa có `reims-graphics.bundle` (`arm64e`) để chạy GPU NVIDIA |
| **M19** | `ba3a56c4` | **P0b RCA & Fix SwiftUI `AttributeGraph` crash (`mremap(old_size=0)` trong QEMU 10.2.0):** Phát hiện `target_mremap()` trong `linux-user/mmap.c` của QEMU 10.2.0 từ chối `old_size == 0` bằng `ENOMEM`, làm `vm::share_at()` của `ikernel` thất bại và ép `mach_vm_remap(..., copy=FALSE)` rơi về copy — gây crash `AttributeGraph precondition failure: attribute failed to set an initial value` trên `Preferences` và các SwiftUI Widget. Thêm patch thứ 4 [qemu-10.2-mremap-zero-alias.patch](../../tools/linux_x86/patches/qemu-10.2-mremap-zero-alias.patch), regression test [translated_mremap_zero_alias_test.c](../../tests/host/linux_x86/translated_mremap_zero_alias_test.c) vào [test-linux-x86-translation.sh](../../scripts/test-linux-x86-translation.sh), rebuild và stage `qemu-aarch64` | `translated_mremap_zero_alias_test.c` chuyển **RED** (`errno=12`) → **GREEN** (`TRANSLATED_MREMAP_ZERO_ALIAS_OK`); `idroid-x86 smoke` PASS; trên live boot iPadOS `27.2.1` (`64 MiB`): **Files** mở cửa sổ hoàn chỉnh (`Recents / Shared / Browse`) và phản hồi chạm; lỗi `AttributeGraph` giảm về **`0`** toàn hệ thống. **Giới hạn còn lại:** `Preferences` (Settings) không còn crash `AttributeGraph`, nhưng cold-launch SwiftUI trên QEMU CPU vẫn chạm ngưỡng watchdog `20s` (`0x8badf00d`) |
| **M20** | `9ab63453` | Thêm cờ `--battery-ac` vào [kernel/main.cpp](../../kernel/main.cpp) và `battery::default_ac_charging_report()` trong [kernel/battery.h](../../kernel/battery.h) / [kernel/battery.cpp](../../kernel/battery.cpp) (100%, `kStatusCharging`, `plugged=1`, `present=1`, `4200 mV`, `500 mA`, `5000 mAh`), truyền `--battery-ac` trong [scripts/idroid-x86](../../scripts/idroid-x86) để giả lập Linux luôn hiển thị pin **100% và đang sạc** (không ảnh hưởng Android khi dùng `--battery-socket`); thêm unit test `test_default_ac_charging_report` trong [tests/host/batterytest.cpp](../../tests/host/batterytest.cpp) | `batterytest` chạy dưới `qemu-aarch64` **PASS**; `build-linux-x86.sh` (`14/14` C++20 + `54/54` Python) PASS; live `ikernel.log` xác nhận `ikernel: battery: 100%, external power, status 2, 4200 mV, 500 mA, 5000 mAh, 1 cycles` |
| **M21** | `d2abcac4` | Nghiệm thu **P1 (Viewer)**, **P4 (45-min soak)** và chốt **P0b RCA (`Preferences` 2-sample stack)** trên phiên `64 MiB` (`ikernel PID 94700`, `build/performance/p4-soak-45m/`) | **Soak 45 phút PASS:** `33,348` frames, **`AttributeGraph=0`**, **`guest_fault=0`**, `total_pss_mib=12,334.66 MiB` (`107` proc, giảm so với `15.5 GiB` lúc boot), `swap=0.00 MiB`, `PSI=0.00%`; **P1 Viewer:** `panel_encode_ms` `p50=4.69 ms / p95=5.37 ms`, `panel_recv_ms` `p50=3.02 ms / p95=3.54 ms` (`n=256`, không nghẽn viewer); Home hiển thị pin xanh **`100`** đang sạc và widget **Calendar** hoàn chỉnh. **P0b `Preferences`:** 2 mẫu stack cách nhau 4s xác nhận không deadlock/lặp vô hạn (chuyển từ Mach IPC sang SwiftUI/UIKit), nhưng cold-launch SwiftUI trên QEMU TCG vượt ngưỡng watchdog 20s (`0x8badf00d`). **P3 GPU guest:** đang chờ `reims-graphics.bundle` (`arm64e`, build trên macOS/Xcode) để đưa vào `/System/Library/Extensions/` |
| **M22** | `3e7eaa78` | Tối ưu build `qemu-aarch64` cho CPU Intel Core i5-13500 (`--disable-debug-info --disable-qom-cast-debug --disable-stack-protector --extra-cflags="-O3 -march=native"`), đo lại `probe_translation_cache.py` và kiểm chứng mở `Preferences` | Binary giảm từ `36 MB` → **`8.5 MB`**; `probe_translation_cache.py --cache-mib 64`: Pass 1 giảm `472.6 ms` → **`368.9 ms` (-22%)**, Pass 2 giảm `10.0 ms` → **`5.3 ms` (-47%)**, Pass 3 giảm `9.4 ms` → **`6.7 ms` (-29%)**. `Preferences` vẫn chạm watchdog 20s (`0x8badf00d`) khi chạy thuần QEMU TCG CPU (không sửa/tắt watchdog theo kế hoạch); cần `reims-graphics.bundle` (`arm64e`) để offload render sang GPU NVIDIA GTX 1660 Ti |
| **M23** | *(this commit)* | Thêm virtual overlay `--gpu-bundle DIR` trong [kernel/path.h](../../kernel/path.h), [kernel/path.cpp](../../kernel/path.cpp) và [kernel/main.cpp](../../kernel/main.cpp) để ánh xạ `/System/Library/Extensions/reims-graphics.bundle` ra thư mục host bên ngoài mà **không sửa đổi rootfs iOS/iPadOS**; tự động phát hiện `IDROID_GPU_BUNDLE` → `~/.local/share/idroid-x86/runtime/reims-graphics.bundle` → `build/gpu/bundle/reims-graphics.bundle` và truyền `--gpu-bundle` trong [scripts/idroid-x86](../../scripts/idroid-x86); thêm unit test trong [tests/host/pathtest.cpp](../../tests/host/pathtest.cpp) và integration test trong [tests/host/linux_x86/integration/test_session_lifecycle.py](../../tests/host/linux_x86/integration/test_session_lifecycle.py) | `pathtest` dưới `qemu-aarch64` **PASS** (`ok virtual gpu bundle resolve/strip_root`, `ok virtual gpu bundle sibling boundary`, `pathtest: all ok`); `build-linux-x86.sh` (`14/14` C++20 + `55/55` Python, gồm `test_gpu_bundle_directory_is_forwarded_to_ikernel_without_modifying_root`) **PASS**; `idroid-x86 install-runtime` & `idroid-x86 smoke` (`IDROID_HOST_KERNEL_MACHO_OK pid=100`) **PASS** |

---

## 2. Các patch QEMU 10.2.0 & Cờ Build/Runtime Bắt Buộc

Mọi patch áp dụng từ root của checkout QEMU `v10.2.0` (`698104725efad4b29079d857dfdebbd804e34c99`):

1. **[qemu-10.2-inclusive-syscall-dispatch.patch](../../tools/linux_x86/patches/qemu-10.2-inclusive-syscall-dispatch.patch)**
   - Thêm `PR_SYS_DISPATCH_INCLUSIVE_ON` (`2`) vào `PR_SET_SYSCALL_USER_DISPATCH` để chỉ `svc #0x80` trong `[kGuestLo, guest_hi)` đi qua `SIGSYS` vào `ikernel`.
2. **[qemu-10.2-process-vm-rw.patch](../../tools/linux_x86/patches/qemu-10.2-process-vm-rw.patch)**
   - Implement `TARGET_NR_process_vm_readv` & `TARGET_NR_process_vm_writev` trong `linux-user/syscall.c` (QEMU 10.2.0 gốc trả `-ENOSYS`, khiến `memobj::make_entry` zero-fill firehose buffer và gây crash `libdispatch` trên 19 daemon).
3. **[qemu-10.2-dcz-64.patch](../../tools/linux_x86/patches/qemu-10.2-dcz-64.patch)**
   - Đổi `cpu->dcz_blocksize = 7` (512B) → `4` (64B) trong `aarch64_max_tcg_initfn` (`target/arm/tcg/cpu64.c`) để khớp `dc zva` 64B của `arm64e` `dyld`/`bzero >= 32 KiB` (tránh ghi đè stack gây `SIGSEGV` trên `SpringBoard` + 8 daemon).
4. **[qemu-10.2-mremap-zero-alias.patch](../../tools/linux_x86/patches/qemu-10.2-mremap-zero-alias.patch)**
   - Hỗ trợ alias shared mapping khi old_size=0, xem regression M19.
5. **Tối ưu TBL/TBX trên host x86 SSSE3 (bổ sung):**
   - [qemu-10.2-tbl-ssse3.patch](../../tools/linux_x86/patches/qemu-10.2-tbl-ssse3.patch)
     tăng tốc helper khi table_len=16. Chỉ build có `__SSSE3__` mới dùng nhánh
     này. Build hiện tại dùng `-march=native` trên i5-13500. Build không có SSSE3
     và bảng nhiều register giữ nguyên thuật toán cũ.
   - Chạy `translated_table_lookup_test.c` và bộ translation test trước deploy.
6. **Cờ build & runtime bắt buộc trong baseline ban đầu:**
   Các mục mới hơn ghi thử nghiệm 64/256 MiB; baseline lịch sử này không phải
   cấu hình cache triển khai mới nhất.
   - `--target-list=aarch64-linux-user --disable-plugins` (tránh assert `plugins/core.c:292` sau `fork()`).
   - `-cpu max,pauth=off -tb-size 16` (khớp `fwprep -nopauth`, giữ SME `tpidr2_el0` cho `pthread_exit`, và giới hạn TCG JIT cache 16 MiB/tiến trình).

---

## 3. Môi trường & Artifacts trên WSL 2 (`Ubuntu-24.04 x86_64`)

- **Native Linux ext4 runtime (được `scripts/idroid-x86` tự động sync & thực thi):**
  `~/.local/share/idroid-x86/runtime/bin/{qemu-aarch64,ikernel,exec-validation-helper,fwprep,web-panel.py}`
- **Build outputs trong repo:**
  - `build/host-kernel-tools/qemu-user-build/qemu-aarch64`
  - `build/linux-arm64/ikernel`
  - `build/native-exec-validation/exec-validation-helper`
  - `build/linux-x86_64/fwprep`
- **Rootfs iPadOS 27.2.1 (`iPad14,1` / `24B156`) trên ext4 native của WSL 2:**
  - Root: `/home/bit01/idroid-ipad/root`
  - Disk APFS (`NXSB`): `/home/bit01/idroid-ipad/disks/disk0s1` (128G sparse)
  - IPSW nguồn trên Windows: `C:\Users\bit01\Downloads\iPad_Fall_2021_27.2.1_24B156_Restore.ipsw`

### Lệnh chạy nhanh & kiểm thử (trong `wsl -d Ubuntu-24.04`)

```sh
# Ubuntu native dùng /home/bit01/Documents/iDroid. Trên WSL dùng đường dẫn sau
cd /mnt/c/Users/bit01/Documents/Projects/iDroid

# Đồng bộ binaries mới build sang WSL native ext4 (~/.local/share/idroid-x86/runtime/bin)
./scripts/idroid-x86 install-runtime

# Build & chạy unit tests (C++20 + Python + Go) + substrate tests + live Mach-O smoke
./scripts/build-linux-x86.sh
sh scripts/test-linux-x86-translation.sh ~/.local/share/idroid-x86/runtime/bin/qemu-aarch64
./scripts/idroid-x86 smoke

# Khởi động / kiểm tra / dừng session iPadOS live
./scripts/idroid-x86 session start --root /home/bit01/idroid-ipad/root --panel-port 27042 --web-port 8080
./scripts/idroid-x86 status
curl -s http://127.0.0.1:8080/api/status
# Web UI (từ trình duyệt Windows): http://127.0.0.1:8080
# Native GUI (WSLg): ./scripts/idroid-x86 show-full-ui
./scripts/idroid-x86 session stop
```

---

## 4. Vấn đề và công việc tiếp nối đã ghi trước đây

Các ưu tiên này thuộc handoff cũ; kết quả mới hơn ở trên thay thế thông tin
về bundle còn thiếu hoặc việc mở app chưa được xác minh.

### Ưu tiên 1 — Xác minh mở app và wallpaper

- Theo [chẩn đoán watchdog](app-watchdog-diagnosis.md), kiểm tra lại Settings và
  Files với kernel có log namespace/code. Đối chiếu stack và IPC trước khi
  watchdog kết thúc tiến trình. Xác nhận cửa sổ nhận touch và hiển thị nội dung.
- Trong working tree, `needs_cpu_apps()` đã dùng `identity::ios()` và
  `saveCPUOverlay()` đã ghi `cpuAppsFile` cho iPad. Kiểm tra overlay thực tế
  trong rootfs và kết quả render wallpaper. Nguyên nhân nền đen vẫn chưa được xác nhận.
- M13 và M14 đã xử lý dọn scratch và tiến trình con. Khi kiểm thử reboot,
  kiểm tra trạng thái migration được giữ lại.

### Ưu tiên 2 — Xác minh Metal trong guest

- M10, M11 và M15 đã có kết quả phía host. Kiểm tra việc đóng gói
  `reims-graphics.bundle` cho arm64e và xác nhận guest tạo context, gửi lệnh
  tới `gpu-host` và hiển thị frame. Theo dõi riêng lỗi chọn ICD ở trên.
- Presenter Wayland dùng DMA-BUF vẫn là bước sau theo [hợp đồng GPU](../contracts/gpu.md).
