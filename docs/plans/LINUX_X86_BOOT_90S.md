# Linux x86_64 — kế hoạch giảm thời gian boot xuống ≤90 giây

**Đang triển khai. Nghiệm thu T11 (5+5 xen kẽ) đã PASS Cold A (`5/5`, median `86,156 s`), Warm A (`5/5`, median `74,199 s`), Warm B (`5/5`, median `78,561 s`) và `memory.events.max = 0` (`10/10` pha Y); chỉ còn Cold B (`0/5`, median `94,720 s`, thiếu `4,720 s`) và kiểm tra UI thủ công.** Đọc [handoff pha 45–47](LINUX_X86_HANDOFF.md)
và AGENTS.md. Dùng kế hoạch này cho mốc 90 giây trước khi quay lại
[kế hoạch 30 giây](LINUX_X86_BOOT_30S.md). Phạm vi là Ubuntu native, i5-13500,
iPadOS đã khởi tạo Data, NVIDIA, độ phân giải gốc, panel native, QEMU private.
Tách riêng migration, resume, Android và WSL.


### Trạng thái hiện tại · tiếp tục T16

T16 bị ngắt khi workspace hết credit, nhưng phần còn thiếu đã được chạy
riêng trong `/tmp/b90.resume.FfKGSs/run` dưới scope 16 GiB/16 CPU. Nguồn
firmware được staging chỉ đọc; `registry-refresh.json` xác nhận nguồn vẫn
pad‑12 và không đổi hash, còn merged overlay là pad‑13 với registry SHA256
`7257eed6745330a4ae87ab7778bd0d6f12c0b862df86564b0e9252c88e40ed95`.

Smoke UI hoàn chỉnh: Settings hiển thị ổn định ở ảnh t+20 và t+30 s; vuốt
từ cạnh dưới trở về Home; vuốt ngang sang trang Home thứ hai rồi vuốt ngược
trở lại trang đầu. Ảnh và metadata nằm trong
`build/boot90/resume-smoke/`. Scope kết thúc inactive/dead, không còn guest
process, mount hoặc listener của run.

Lượt cold một boot dùng native GPU, references-current và refresh pad‑13;
đã xác nhận B, không lỗi poll, dừng collector và hoàn tất soak 300 s sau B.
A xác nhận 101,971 s, B xác nhận 116,433 s (cận trên B 116,538 s), nên
mục tiêu 90 s vẫn chưa đạt. Chi tiết và lệnh ở
`build/boot90/resume-smoke/README.md`. Đây là một lượt smoke, không thay cho
T11 nghiệm thu độc lập 5 overlay mỗi nhánh. T14 stack symbolization đã được
mở lại bằng ipsw v3.1.764. Hai local-only đầu ra là
`build/boot90/resume-symbols/T14-stack45-symbols.txt` và
`build/boot90/resume-symbols/T14-stack65-symbols.txt`. Dùng cache no-locals
tạo từ bản sao header và các phần cache nguồn được giữ nguyên; toàn bộ cache
phân tích nằm trong ignored `build/boot90/resume-symbols/no-local-symbols/`.
Archive công cụ ở `/tmp/idroid-ipsw-3.1.764.tar.gz` có SHA256
`8b34108444db320ac4d715a0b7ece5bd92e9725309a09eb7f1bbd566567c5581`.
Tài liệu upstream mô tả đọc dyld cache, tra symbol và tùy chọn `--no-locals`
trong [ipsw dyld guide](https://blacktop.github.io/ipsw/docs/guides/dyld/).

Ở snapshot 45 s, các tên public nhận ra chuỗi BaseBoard settings diff,
FrontBoardServices diff và SpringBoard scene/window connection. Snapshot 65 s
đi qua UIKitCore/CoreAutoLayout constraint lowering và ControlCenterUI
`viewDidLoad`, tiếp tục vào SpringBoard scene connection. Cache no-locals chỉ
cho các tên public; nhiều địa chỉ vẫn là `func_<address>` và không có locals,
file hay line. Đây là hai snapshot ở hai thời điểm, không chỉ ra một hàm nguồn
cụ thể để sửa hay nguyên nhân gốc; chưa đề xuất source fix. Không lặp bg‑TB64
hay GPU-any-core như cải thiện tốc độ vì các phép thử trước không cho thấy lợi
ích. Riêng layout của native private QEMU cũng đã được kiểm tra: user-mode
`CPUJumpCache` dùng `TB_JMP_CACHE_BITS=14` (16.384 entries), tổng 262.160 B
mỗi thread gồm mảng entries và `rcu_head`; việc symbol hóa không đổi cấu hình
cache này.

## Thử nghiệm tiếp theo sau khi hoàn tất smoke

- Tiếp tục từ b68376de bằng GPT‑6 Luna. Cleanup và smoke Home/Settings đã
  hoàn tất trong f23cd53f; symbol hóa T14 được ghi ở dacd0ce9.
- Không lặp tối ưu jump cache cũ. DWARF của binary native hiện dùng xác nhận
  `sizeof(CPUJumpCache)=262160`, tương ứng 16384 entry, cùng cờ O3/native.
- Plugin lấy mẫu PC có build riêng, kiểm tra comm, fork đa thread và cap log
  đã qua fixture. Một lượt guest dừng trước frame đầu do launchd yêu cầu
  reboot; không thu được profile hữu ích. Không dùng lượt này làm kết quả
  hiệu năng. Mã có range dẫn xuất từ firmware chỉ nằm trong build bị ignore.
- PGO trước đây không có dữ liệu do đường thoát `_exit`. Fixture GCC 13.3
  xác minh `__gcov_dump` ghi bộ đếm cha/con vào thư mục `%p` riêng. Các lượt
  đầu không thấy marker trên stderr, nhưng đó chưa chứng minh hook không
  chạy: watcher sau đó xác nhận fd1/fd2 của SpringBoard là `/dev/null`.
  Trước đó cũng đã sửa detector từ CPU-index/host-leader sang atomic nhận
  diện trên mọi thread. Không quy nguyên nhân chỉ cho bộ lọc khi chưa đủ
  dữ liệu. Binary SpringBoard được xác minh đúng SHA instrumented.
- Lượt PGO run5 đã tạo 227 gcda trong thư mục PID 218. NSpid của tiến trình
  khớp PID này và `gcov-dump` đọc được counter `runs=1`. Dữ liệu huấn luyện
  và provenance nằm trong `build/boot90/pgo-data/t17-gcc13-20261231/`.
  Đây là bằng chứng pipeline ghi dữ liệu hoạt động, chưa phải tăng tốc.
- Bản dùng thử đầu tiên báo `coverage-mismatch` ở `qemu_opts_print_help` vì
  configure-use tắt PIE và `-march=native` có tham số cache khác nhau giữa
  P/E core. Build PIE và cache Alder Lake cố định (L1 32 KiB) khớp phần lớn
  translation units, nhưng `cpu_loop` có 25 arc trong profile gen và 26 khi
  use do hook instrument-only chỉ có ở bản gen. Không tắt cảnh báo mismatch:
  partial PGO loại đúng `cpu_loop.c` khỏi profile-use; 74 file thiếu profile
  vẫn phát cảnh báo và các mismatch khác vẫn lỗi. O3 control dùng cùng source,
  GCC 13.3, PIE và tham số cache. Hash hai binary và lệnh build được lưu cùng
  artifacts T17.
- Cặp đầu: partial PGO A/B `99,042/107,857 s`; control `99,670/114,822 s`.
  Cả hai A quá 90 s. PGO có B sớm hơn 6,1% ở cặp này. Cặp đảo thứ tự: control2
  A/B `96,862/110,191 s`, soak 30 s hoàn tất; PGO2 chỉ phát một frame logo
  Apple, không xác nhận A hoặc B trong 180 s và không vào soak. Ảnh cuối đã
  được kiểm tra; observer có 0 lỗi poll, panel sampler ghi 6 lỗi request.
  Đây là kết quả không lặp lại,
  không đủ để nhận PGO tăng tốc. Không chạy thêm lượt và không chọn binary PGO.
  CSV, metrics, ảnh, log, hash `/proc` của SpringBoard và chứng cứ registry
  pad‑12 nguồn không đổi/pad‑13 overlay nằm trong
  `build/boot90/pgo-data/t17-gcc13-fixed32/benchmarks/`. Cold A vẫn chưa đạt
  90 s.

## Prototype cache page flags sau khi agent hết credit

Các agent Luna tiếp tục dừng do workspace hết credit sau khi build ba bản
control/cache/verify. Primary sửa fixture SIGILL để xóa PSTATE.BTYPE khi
resume sau BTI fault, rồi build lại đúng bản range-cache (DWARF xác nhận
start/last, thay vì binary exact-page cũ). Ba fixture QEMU BTI/MTE và
fixture thay đổi mapping chạy thành công trên cả ba binary, tổng 12 tổ hợp.
Fixture mới kiểm tra thêm vị trí/loại signal, mprotect split/BTI clear,
munmap + MAP_FIXED, fork, NX và concurrent mprotect. Mã ở
`tests/host/linux_x86/translated_page_flags_cache_test.c`.

Patch `tools/linux_x86/patches/qemu-10.2-page-flags-cache.patch` chỉ có tác
dụng khi build với `-DIDROID_PAGEFLAGS_CACHE`; thêm
`-DIDROID_PAGEFLAGS_CACHE_VERIFY` để đối chiếu mỗi hit với interval tree.
Patch chưa được thêm vào builder mặc định. Các thay đổi page flags được
bracket bằng sequence dưới mmap lock; cache TLS giữ bản sao start/last/flags,
không giữ pointer node. Reader snapshot có read barrier trước recheck.

Binary control/cache/verify và logs ở `build/boot90/pageflags-proto/`.
Lượt cold đầu dùng range-cache, profile tắt, pad‑13 overlay, quota/RAM như
baseline, đã hoàn tất. CSV tại `build/boot90/pageflags-proto/boot-cache-report.csv`:
frame encode 20,310 s, A confirmed 98,453 s, B confirmed 110,767 s, B upper
111,718 s. Start/stop/collector đều 0, xác nhận B và soak 30 s. Nguồn không
đổi; scope inactive, không còn listener 19601–19603 hoặc mount của run.
Đây chỉ một lượt cold, warm không được yêu cầu. Chưa có cặp đối chứng cho
range-cache nên không tuyên bố tăng tốc; kết quả nằm trong dao động trước.
Cold ≤90 s vẫn chưa đạt. Bản mặc định vẫn giữ nguyên. Bài test không thay
thế kiểm chứng concurrency trên mọi host.

Đối chứng lạnh kế tiếp chạy control A rồi cache A dưới scope 16 GiB / 16 CPU,
profile tắt, references-current, pad‑13 refresh, TB/surface 128 MiB và timeout
180 s. Hash QEMU control/cache lần lượt là
`83a31bcb45a53b51cdf2710e6fd6a5b9863d8e57c3163f85e4dab2117d4719a9` và
`40b91a7e62944edee012e146b6c46ccc77e351c9b455bc0d989c34b929353465`. Control A
publish A tại 98,366 s nhưng không xác nhận B; sau ba swipe retry, ảnh cuối ở
`/tmp/b90.flags.WcJWN3/run/cold/last-unmatched.jpg` là App Library. First frame
poll 20,840 s, 0 lỗi poll. Cache A xác nhận A 98,943 s, B 112,960 s, B upper
113,179 s và hoàn tất soak 30 s; CSV ở
`build/boot90/pageflags-proto/boot-cache-A-report.csv`. Control report không hợp
lệ ở `build/boot90/pageflags-proto/boot-control-A-report.csv`, nên không có
delta matched. Cache A chậm hơn khoảng 0,5% so với lượt cache trước (98,453 s);
không chạy cặp đảo chiều. Chi tiết runtime nằm trong
`build/boot90/pageflags-proto/controlled-cold-attempts.md` (ignored artifact).

Cả hai registry proof giữ nguyên nguồn pad‑12 (`source_read_only=true`) và tạo
overlay pad‑13 cùng SHA256 `7257eed6745330a4ae87ab7778bd0d6f12c0b862df86564b0e9252c88e40ed95`.
`memory.events.max` delta lần lượt 9556/8504, OOM/kill 0, CPU throttle 64,0/61,2 s;
không có swap counter trong summary. GPU-host log kết thúc `quiesced (not clean)`
ở cả hai, không có device-lost/fatal/panic/segfault. Control ikernel log ghi
72 lần jetsam shed, 10 signal-9 exit và 4 `asd` abort-with-payload; cache ghi
60, 9 và 12. Không có SpringBoard mention; lượt cache đầu không giữ raw
ikernel/GPU log để so sánh. Sau cleanup không còn QEMU/ikernel, mount run hoặc
listener 19601/19603; launch lock đã thả.

Observer có opt-in `--home-retry-fresh-frame`, chỉ hợp lệ cùng
`--observe-home`. Mỗi swipe lưu identity frame làm baseline; retry cần một frame
A mới hơn baseline, có `published_ns` sau khi swipe trước hoàn tất, rồi giữ A
ổn định đủ khoảng `stable_scene_seconds`. Frame A cũ/đứng yên và frame không
phân loại được không kích hoạt retry; B tiếp tục đi qua xác nhận ổn định hiện
tại. Mặc định legacy giữ nguyên. So sánh lạnh tương lai cần bật flag ở cả hai
nhánh; không diễn giải lại CSV và kết quả B của lượt trước theo giao thức mới.

## Tiến độ và bằng chứng hiện tại · 2026-12-31

- T00, T01, T02a, T02b và phần triển khai/kiểm thử giả procfs của T04a đã xong.
  Bộ validator/observer/collector/TCG gần nhất: 78 pass, 2 skip trong 8,636 s
  với `PYTHONPATH=scripts python3 -m unittest scripts.test_validate_async_ui scripts.test_validate_async_firmware scripts.test_report_boot90 scripts.test_boot90_sampler scripts.test_collect_linux_x86_ui_soak scripts.test_qemu_tcg_diagnostics`.
- T03 hoàn tất với ba cặp cold/warm và sáu phase report hợp lệ. CSV đầy đủ ở
  `build/boot90/T03-baseline-all.csv`; thống kê ở
  `build/boot90/T03-baseline-summary.md`. Median A xác nhận là 129,633 s cold
  và 125,989 s warm; median B xác nhận là 138,597 s cold và 135,561 s warm.
  Cả sáu A/B đều quá 90 s; mục tiêu chưa đạt. Các lượt dùng web port 19603,
  references-current, soak sau B và profile tắt.
- Tham chiếu hiện tại ở `build/boot90/references-current/`, từ phiên riêng
  `/tmp/b90-ref4.hraYb7/run`, có `source_read_only=true`, kích thước 720×1096,
  stream `361e4ad5c65847f9b1af100942fc6994`, generation 12, revisions 693/756.
  A hash `fcbde1ec993baa315a1d646f0b7eb7a3971c1a00c855921b641e577585e07b37`;
  B hash `0e8dd7c1eaad8d7df713b0baabbe918982bb330ea8d3bd20454387b11ea11e0c`.
  Manifest and capture provenance are local-only build artifacts.
- Earlier T03 attempts exposed the panel-audio/web-port collision and a
  `/proc/<pid>/stat` exit race; fixes are in `eef731ca` and `f7f5e078`.
  The stale black-background references from the failed fourth attempt were
  replaced by the current independently captured pair.
- `memory.events.max` tăng trong cả ba lượt cold (+1577, +2375, +1257) và
  không tăng ở lượt warm; `oom`, `oom_kill` và `oom_group_kill` đều bằng 0.
  Đỉnh memory là 16 GiB. Giữ thông tin này khi so sánh tiếp theo.
- T04b hoàn tất một cặp profile cold/warm; bảng chi tiết ở
  `build/boot90/T04b-profile-summary.md`. So với median T03, A cold chậm
  0,346 s (0,267%), A warm nhanh 3,299 s (2,62%). Không pha nào có hồi quy A
  quá 3%, nhưng một cặp chưa đủ kết luận sampler trung tính.
- T05 chẩn đoán đã xong với một cặp profile-on/TCG. Kết quả chi tiết ở
  `build/boot90/T05-tcg-profile-summary.md` và
  `build/boot90/T05-tcg-frame-A-analysis.md`. Từ CSV và JSON thô: cold A/B
  xác nhận 128,936/138,043 s (B upper 138,606 s); warm 126,493/139,779 s
  (B upper 140,319 s). Cả hai pha đều quá 90 s.
- Trong cửa sổ cold frame→A 84,549 s, SpringBoard PID 169 đạt cap 512 bản ghi
  tại t0+52,330 s, khoảng 8 s sau frame 1. Không có `capacity_flush` trước
  cap; hành vi sau cap chưa biết nên chưa có bằng chứng đổi TB size. Leader có
  trạng thái R trong 43 mẫu, S trong 41; `futex_do_wait` xuất hiện ở 40 mẫu.
  Đây là wait site, chưa xác định dependency. TID này là candidate cho một lần
  bounded guest-stack diagnostic; chưa có runtime optimization.
- `perf` không chạy được: `perf_event_paranoid` là 4 và không có event khả dụng
  kể cả khi chạy elevated. Không đổi sysctl. Mục tiêu ≤90 s chưa đạt.
- T05 capacity follow-up dùng QEMU chẩn đoán với ngưỡng process-wide 448 batch
  dịch và hai quota 32 record cho flush tuần tự/queued. Fixture pthread ép
  queued flush sau khi batch quota đầy; test cũng xác nhận quota reset sau fork.
  Một cold boot tại `build/boot90/process-diag-baseline/` ghi 31.041 batch
  dịch và 70 flush queued trên 261 PID file; không PID nào chạm quota 32 cho
  queued flush. Có 9 PID chạm quota 448 batch. Không có flush tuần tự được ghi.
  Chưa thu host PID → tên guest process nên không gán số liệu cho SpringBoard.
  Đây là chẩn đoán instrumented, không dùng làm perf acceptance. A/B xác nhận
  96,760/110,005 s (B upper 110,654 s); soak 30 s sau B hoàn tất. Cgroup 16 GiB
  chạm giới hạn ở mẫu gần 60 s và ghi 8.726 sự kiện `max` gần A, nhưng không có
  OOM. `memory.swap.current` và `memory.stat` không còn đọc được sau khi scope
  kết thúc; telemetry đã lưu trong `process-diag-baseline/evidence.json`.
- T03, T05 và T07 dùng registry iPad cũ `pad-12`; T08 xác nhận nguồn vẫn giữ
  `pad-12`, còn DeviceTree là SHA256
  `0138a7c96e591a897d7a6e388cef1a69f8aea178a996c4f29578c20b5d7a5d90`.
  Bản fwprep hiện tại tạo `pad-13` từ DeviceTree đó và bỏ chuỗi
  `ext-display-subsystem`. Validator hỗ trợ refresh opt-in chỉ trong merged
  overlay từ commit `ea475c98`; bằng chứng stamp/hash và source trước/sau nằm
  trong `registry-refresh.json`. Nguồn giữ nguyên hash.
- T09 candidate ở `/tmp/b90.registry-candidate.eIhtYw/run`, dùng refresh
  registry và xóa cache MobileGestalt cùng lúc:
  `scripts/report_boot90.py` trên raw artifacts cho frame encode cold/warm
  19,888/18,962 s và frame poll 20,862/19,831 s. A confirmed publication là
  96,983/89,004 s; B confirmed publication là 110,364/103,497 s; B readiness
  upper bound là 111,237/103,498 s. Cả hai pha xác nhận B, soak và
  start/stop/collector đều thành công, không có poll error. Chỉ một A warm
  nằm dưới 90 s, còn B confirmed vẫn quá 90 s; đây chưa phải nghiệm thu và
  không tách được ảnh hưởng refresh registry khỏi cache MobileGestalt. Soak
  không chứng minh browser presentation hay phản hồi vuốt chính xác. Source
  stamp/hash vẫn `pad-12` và khớp trước/sau candidate; kết quả overlay là
  `pad-13`, registry SHA256
  `7257eed6745330a4ae87ab7778bd0d6f12c0b862df86564b0e9252c88e40ed95`.
- T09 profile-on cặp dùng cùng refresh `pad-13`; bảng chuẩn là
  `build/boot90/T09-profile-report.csv`, phần diễn giải ở
  `build/boot90/T09-profile-summary.md`. A confirmed cold/warm là
  99,390/88,032 s; B confirmed 111,145/96,509 s; B upper bound
  111,965/97,019 s. Cả hai phase hợp lệ, soak xong và xác nhận B. Chỉ A warm
  của một cặp profile-on dưới 90 s; không phải nghiệm thu. So với cặp
  profile-off T09, A cold muộn 2,407 s và A warm sớm 0,971 s; một cặp không
  đủ tách nhiễu hay kết luận về profile.
- T10 X/Y và Y/X hoàn tất theo thứ tự X1,Y1,Y2,X2. Tổng hợp chuẩn ở
  `build/boot90/T10-all.csv` và `build/boot90/T10-summary.md`. Y là refresh
  registry sang `pad-13` cộng cache MobileGestalt clear; hai lần Y xác nhận
  registry nguồn không đổi và chuỗi `ext-display-subsystem` vắng trong merged.
  Median `A_confirmed` cold X/Y là 130,262/98,502 s (Y−X −31,759 s); warm
  124,788/88,119 s (−36,669 s). Median `B_confirmed` Y vẫn là 113,176 s cold
  và 102,677 s warm, đều quá 90 s; cả hai Y warm A đều dưới 90 s. Y cải
  thiện A cùng chiều ở cả hai cặp,
  nhưng treatment gộp hai tác động, cold A còn quá 90 s và đây chưa phải
  nghiệm thu độc lập; tiếp tục T11 lặp lại 5 overlay mỗi nhánh.
- T06 mask probe được lưu với tên artifact `T11-mask-*`, nhưng không phải
  nghiệm thu T11. Scope báo `AllowedCPUs=0-15`, quota 16 CPU và memory 16 GiB;
  guest process thực tế vẫn có `Cpus_allowed_list=0-19`, GPU-host giữ `0-11`,
  còn các file effective cpuset/quota/memory không thấy được trong namespace.
  Vì mask hiệu lực chưa được chứng minh, loại phép đo này khỏi so sánh CPU
  placement. Không đổi cgroup delegation hay host sysctl.
- T11 nghiệm thu độc lập vẫn pending; T12 là một phép thử 64 MiB khác và
  không thay thế 5 overlay mỗi nhánh theo yêu cầu nghiệm thu.
- T12 `--bg-tb-mib 64` profile-on cặp chi tiết ở
  `build/boot90/T12-bg64-summary.md` và
  `build/boot90/T12-bg64-report.csv`. So với T09 profile-on cùng pad-13,
  `A_confirmed` chậm 5,174 s cold (+5,2%) và 3,508 s warm (+4,0%); cold/warm
  là 104,564/91,540 s, cả hai đều quá 90 s. B confirmed là 117,287/102,102 s.
  Mức 64 MiB giảm anon/swap được lấy mẫu nhưng làm latency xấu hơn; giữ đây
  là phép thử bộ nhớ, không dùng làm tối ưu boot. Không đổi runtime mặc định.
- T13 `--gpu-host-any-core` không cải thiện latency: report ở
  `build/boot90/T13-gpuany-report.csv`, tóm tắt ở
  `build/boot90/T13-gpuany-summary.md`. So với T09 profile-on cùng pad-13,
  `A_confirmed` muộn 0,269 s cold và 0,873 s warm; `B_confirmed` muộn
  1,888/5,745 s. GPU-host leader thực sự có mask `0-19` trong mọi mẫu,
  SpringBoard leader vẫn `0-11`. Loại `--gpu-host-any-core` như treatment
  tăng tốc boot; giữ cờ opt-in để đo affinity trong thí nghiệm riêng. T13 là
  một cặp profile-on, không đủ làm kết luận hiệu năng lặp lại.
- Mã và regression tests: `777f695b`, `6b80ccd4`, `3465bc40`, `caf05cdc`,
  `ed76fd61`, `d34f7239`, `7cbfcb5f`, `d7741512`, `eef731ca`, `f7f5e078`,
  `8b4d855d`, `eadbea5c`, `b25de929`, `043ba673`, `9c139fdc`.

## Cách giao việc cho GPT‑6 Luna

Sao chép đoạn sau vào phiên mới và thay mã việc.

> Đọc AGENTS.md và docs/plans/LINUX_X86_BOOT_90S.md. Thực hiện đúng một việc T00.
> Đọc đầu vào của việc đó, kiểm tra git status và kết quả bước trước. Nếu thiếu
> bằng chứng, chỉ hoàn thành phần kiểm thử độc lập và ghi rõ phần bị chặn.
> Với thay đổi mã, viết test tái hiện trước, sửa nhỏ nhất, chạy lại test.
> Giữ mặc định sản phẩm. Ghi biên bản theo mẫu cuối file. Không tự chuyển sang
> việc khác, không commit nếu chưa được yêu cầu.

Mỗi ô chỉ đánh dấu sau khi có bằng chứng. Với T05–T09, hoàn thành một phép
thử dù kết quả âm cũng được đánh dấu, ghi rõ giữ hay loại. Không yêu cầu
một phiên vừa sửa QEMU vừa sửa kernel. Tách công việc đo khỏi sửa hành vi.

## Định nghĩa đạt và khoảng cách

Giữ chỉ tiêu của handoff là **A xác nhận ≤90,000 giây**. Ngoài ra báo riêng
**B xác nhận ≤90,000 giây** cho mục tiêu Home tương tác. Nếu chỉ A đạt,
ghi “Home hiển thị đạt, tương tác chưa đạt”. B phải thành công trong mọi lượt.
Không dùng logo, đồng hồ web, exit 0 hay một lần thấy A để kết luận.

| Pha 45, O3 native | Frame 1 theo poll | A xác nhận | B xác nhận | Cần giảm tới A / B |
|---|---:|---:|---:|---:|
| Cold | 44,87 | 129,09 | 148,43 | 39,09 / 58,43 s |
| Warm | 43,87 | 125,11 | 139,62 | 35,11 / 49,62 s |

Mỗi hàng là một quan sát lịch sử. Nếu frame đầu vẫn ở 45 s thì còn 45 s
cho cả đoạn tới A, so với khoảng 84 s cold hiện tại. Để cả B đạt, thử phân
bổ 38 s đến frame 1, 40 s đến A và 12 s đến B. Đây là ngân sách để chọn
đoạn cần khảo sát, không phải dự báo mức cải thiện.

Trong từng thư mục cold hoặc warm, lấy t0 từ result.json/start_ns. Tính
(t_ns − t0)/1e9 trước khi làm tròn. Dùng observation.json, trường
a.confirmed.published_ns và b.confirmed.published_ns. Đối chiếu với
home_verification trong result.json. Báo thêm home_appearance_ns (A đầu tiên)
và home_response_ns (cận trên quan sát B). Kiểm tra outcome b_confirmed,
cùng stream và generation, revision tăng từ A đến B. Tách first_frame_s
theo poll khỏi mốc encode của collector. Không trộn hai nguồn khi so sánh.

## T00–T03 · Khóa phép đo trước khi tối ưu

- [x] **T00 · Kiểm kê, không boot.** Chạy khối dưới ở gốc repo bằng Bash.
  Lưu revision, diff liên quan, topology, phiên bản driver, SHA256 các binary,
  ảnh chuẩn và từng file bundle vào build/boot90/. Xác minh hai ảnh đúng trang,
  cùng kích thước, khác nhau và lấy từ phiên độc lập đã kiểm tra. Nếu thư mục
  tạm hết hạn, dùng cặp chuẩn cục bộ đã xác thực khác và khóa lại baseline.
  Không đưa ảnh, firmware, log thô vào Git. Kiểm tra nguồn không có phiên
  đang ghi, cổng trống và đủ dung lượng. Binary có sẵn có thể cũ hơn HEAD.

```bash
git status --short
git rev-parse HEAD
lscpu -e=CPU,CORE,SOCKET,ONLINE,MAXMHZ
nvidia-smi --query-gpu=name,driver_version --format=csv
mkdir -p build/boot90
bin="$HOME/.local/share/idroid-x86/runtime/bin"
qemu="$PWD/build/host-kernel-tools/qemu-native-o3-build/qemu-aarch64"
ik="$PWD/build/sealed-tsd-candidate/ikernel"
bundle="$PWD/build/gpu/bundle/reims-graphics.bundle"
refs="$PWD/build/boot90/references-current"
sha256sum "$qemu" "$ik" "$bin"/{exec-validation-helper,gpu-host,libidroid-panel-encoder.so} \
  build/host-kernel-tools/shared-tb-writer "$refs"/{a,b}-confirmed.jpg
find "$bundle" -type f -exec sha256sum {} + | sort
PYTHONPATH=scripts python3 -m unittest scripts/test_{validate_async_ui,observe_private_home,collect_linux_x86_ui_soak}.py
```

- [x] **T01 · Báo cáo chỉ đọc.** Tạo scripts/report_boot90.py và
  scripts/test_report_boot90.py. CLI nhận một hoặc nhiều thư mục lượt chạy,
  in CSV mỗi pha một dòng, kể cả pha thiếu. Cột run, phase, connected,
  frame_poll, frame_encode, A_first, A_confirmed, B_confirmed, B_upper,
  frame_to_A, A_to_B, valid, reason. Đọc metrics.jsonl.summary.json theo
  schema thực của scripts/collect_linux_x86_ui_soak.py. Để trống mốc phụ
  thiếu. Kiểm tra t0 hai file khớp, thời gian tăng hợp lệ, không vượt end_ns,
  start_exit/collector_exit/stop_exit đều 0, soak_completed true, không error.
  Phân biệt lỗi đo với vượt 90 s. Test JSON tổng hợp cho đúng 90 s, 90 s + 1 ns,
  đảo mốc, đổi stream/generation, thiếu B, timeout, collector -9 và thiếu warm.
  Đối chiếu thủ công bằng đoạn dưới, dự kiến 129.75 và 152.53 nếu mẫu còn.

```bash
python3 - "$refs" <<'PY'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
r, o = [json.loads((p / f'{n}.json').read_text()) for n in ('result','observation')]
assert r['start_ns'] == o['start_ns']
for page in ('a','b'):
    print(page, round((o[page]['confirmed']['published_ns']-r['start_ns'])/1e9, 2))
PY
```

- [x] **T02a · Dọn trùng có kiểm thử.** Trong scripts/validate_async_ui.py
  có ba định nghĩa run_home_observer và hai đoạn kiểm tra reference.
  So sánh từng bản với bản cuối đang chạy, giữ nguyên hành vi bản cuối.
  Test thiếu ảnh và xác nhận retry 3 s, interval 0,5 s, stable 1 s.
  Chạy lại bộ T00 và test T01. Không đổi ngưỡng nhận dạng.
- [x] **T02b · Soak thật sau B.** observe_boot hiện đặt soak_end từ frame
  đầu rồi gọi observer đồng bộ. Khi observer trả về, hạn soak có thể đã qua.
  Thêm cờ opt-in mới `--soak-after-b` yêu cầu --observe-home và loại trừ
  --require-home-marker. Khi bật, chỉ đặt soak_end sau b_confirmed hợp lệ,
  quá deadline hoặc thiếu B phải fail và vẫn chạy finally. Dùng đồng hồ giả
  kiểm tra frame 45, B 140, soak 30 thì dừng sớm nhất 170. Test B timeout,
  đổi stream khi soak, tiến trình chết, cleanup và đường mặc định. Ghi thời
  điểm bắt đầu/kết thúc soak. Giữ kiểm tra giới hạn log và tài nguyên.
- [x] **T03 · Baseline mới.** Sau T02b, chạy lệnh sau 3 lần độc lập, mỗi
  lần tạo out mới trong cùng shell đã khai báo T00. Cold là overlay mới,
  warm là boot thứ hai cùng overlay. Không xóa page cache máy. Không dùng
  session đang chạy. Nếu systemd hoặc namespace lỗi, lưu stderr và sửa
  môi trường trước khi đo. Giữ nguyên mọi kiểm tra an toàn của validator.

```bash
out="$(mktemp -d /tmp/b90.XXXXXX)/run"
systemd-run --user --scope -p MemoryMax=16G -p CPUQuota=1600% \
  python3 scripts/validate_async_ui.py --mode private --boots 2 \
  --source "$HOME/idroid-ipad/root" --output "$out" --qemu "$qemu" --ikernel "$ik" \
  --helper "$bin/exec-validation-helper" --gpu-host "$bin/gpu-host" \
  --gpu-bundle "$bundle" --panel-encoder "$bin/libidroid-panel-encoder.so" \
  --writer "$PWD/build/host-kernel-tools/shared-tb-writer" \
  --panel-port 19601 --web-port 19603 --tb-mib 128 --surface-mib 128 \
  --boot-seconds 180 --soak-seconds 30 --boot-metrics --observe-home \
  --reference-a "$refs/a-confirmed.jpg" --reference-b "$refs/b-confirmed.jpg" \
  --soak-after-b
python3 scripts/report_boot90.py "$out"
```

Keep web port 19603 separate from the panel's implicit audio port 19602
(`panel + 1`). The validator reserves all three ports before a run.

Lệnh T03 phụ thuộc hai tiện ích mới T01 và T02b. Để tái hiện harness cũ,
bỏ cờ cuối và lệnh report, dùng đoạn Python T01 cho từng pha. Không trộn
kết quả cũ với baseline mới. Báo median, min, max riêng cold và warm. Nếu
A lệch lịch sử >10%, kiểm tra hash, cấu hình, tải máy và log trước T04.

## T04–T09 · Chọn thay đổi từ số đo

- [x] **T04a · Định vị thời gian.** Thêm bộ lấy mẫu Python opt-in cho
  collector và test bằng procfs giả. Mỗi 1 s ghi monotonic_ns, cpu.stat,
  memory.events, memory.current, memory.swap.current, cpu.pressure của cgroup
  đang chạy. Trong namespace, ánh xạ PID theo log exec và cmdline, phân biệt
  PID tái sử dụng bằng starttime. Với SpringBoard, backboardd, asd và
  gpu-host, ghi delta utime+stime chia SC_CLK_TCK, schedstat theo TID
  (runtime, runqueue wait), nice, CPU và Cpus_allowed_list. Bỏ qua PID vừa
  thoát, đánh dấu số mẫu thiếu. Giới hạn file 16 MiB và dừng cùng collector.
  Không cộng CPU toàn process với CPU từng thread.
- [x] **T04b · Phân tích.** Chạy profile cold/warm, chia cửa sổ t0→connect,
  connect→frame, frame→A, A→B. In top 5 TID, CPU/s, chờ runnable, số lần
  restart và delta throttled_usec từng đoạn. Đối chiếu một cặp không profile.
  Nếu A lệch >3% lặp lại và giảm tần suất. Pha 45 ghi 82,83 CPU-s trong
  85 s cho cả SpringBoard, chưa chứng minh một thread chiếm hết. Throttling
  toàn cgroup cũng không quy đổi trực tiếp thành giây boot tiết kiệm được.
- [x] **T05 · Nhánh CPU bận, ưu tiên nếu một TID chạy ≥80% đoạn frame→A.**
  Lấy mẫu riêng tiến trình SpringBoard bằng perf ở 99 Hz trong đoạn này,
  ví dụ `perf record -F 99 -p "$pid" -o "$out/sb.data" -- sleep 30`
  với PID nhìn từ nơi chạy perf. Kiểm tra PID và starttime trước/sau.
  Dùng `perf report --stdio -i "$out/sb.data"`. Ghi tỷ trọng TCG dịch,
  lookup, helper, JIT, syscall và unknown. Nếu thiếu quyền hoặc JIT không
  có symbol, dùng counter opt-in theo process trong bản QEMU chẩn đoán,
  tổng hợp mỗi 5 s, không log từng TB. Đếm lookup, miss, dịch lại, flush,
  tổng thời gian dịch. Không gán unknown cho dịch mã. Chọn đúng một nhánh.
  - **T05a** Nếu thấy flush lặp trước A, thử riêng --tb-mib 192 so với
    128, giữ bg mặc định. Loại nếu áp lực bộ nhớ tăng hoặc flush không giảm.
  - **T05b** Nếu lookup nóng, đọc mục “jump-cache experiment” trong handoff,
    kiểm tra kích thước hiện hành trong nguồn build. Thử một mức tiếp theo
    trên binary riêng, đo miss/triệu lookup và RSS. Không đổi invalidation.
  - **T05c** Nếu một helper nóng, viết fixture so sánh đầu ra với QEMU gốc
    gồm biên, alias và dữ liệu ngẫu nhiên seed cố định. Chỉ tối ưu helper
    đó trong patch riêng dưới tools/linux_x86/patches/. Nếu chủ yếu là JIT
    chưa phân loại, dừng sửa mã, thu profile chi tiết hơn. Không suy diễn
    từ tốc độ microbenchmark sang Home.
  `--tcg-diagnostics` nay dành 448 bản ghi cho dịch mã và 64 bản cho capacity
  flush, gồm tối đa 32 cho từng nhánh tuần tự/queued. Cold run xác nhận flush
  queued xảy ra trong toàn hệ thống, nhưng chưa có PID→SpringBoard mapping.
  **T05a hoàn tất (`build/boot90/T05a-tb256-bg96.md`, `build/boot90/T05a-tb384-bg80.md`):** trên `PRIO` (`cc695920`), phát hiện `idroid_apply_process_tb_cap` bỏ qua `mib >= 128`, nên chuyển sang `--tb-mib 256 --bg-tb-mib 96` (Cold A `86,074 s`, Warm A/B `74,428 / 82,012 s`, `SB_mCPU` `43,58 / 37,19 s`) và `--tb-mib 384 --bg-tb-mib 80` (Cold A `86,117 s` / `frame_to_A 65,120 s`, Warm A/B `74,424 / 81,328 s`, `SB_mCPU` `40,26 / 35,42 s`, `max_mem 15,25 / 15,08 GiB`, `sheds 85 / 35`, `ev_max = 0`, `swap = 0,0 MiB`). Cả Cold A và Warm A/B đều đã xuống dưới 90 s; sẵn sàng chuyển sang T11 nghiệm thu 5+5.
- [x] **T06 · Nhánh chờ CPU.** Nếu TID chính chờ runnable ≥5 s và trùng
  cửa sổ throttling, thử giới hạn scope T03 bằng thuộc tính AllowedCPUs
  gồm 12 luồng P và 4 lõi E theo topology thực. Xác minh tập CPU hiệu lực
  của từng vai trò và không có mask rỗng. Giữ CPUQuota 1600%. Không coi
  12 luồng P là 12 lõi vật lý. Nếu wait giảm mà A chậm, loại cấu hình.
  inner() lọc biến IDROID_ và QEMU_, không dựa vào export bên ngoài.
  `taskset -c 0-15` (`/tmp/b90.t06.xBf4di/run` vs control `/tmp/b90.check.8DDqT1/run`; chi tiết `build/boot90/T06-taskset16.md`) loại bỏ throttling (~51 s → 2,6 ms cold; ~36,9 s → 0,2 ms warm), nhưng `A_confirmed` chỉ đổi 98,732 → 97,344 s cold (−1,4%) và 86,352 → 85,815 s warm (−0,6%), dưới ngưỡng 3%; cold A/B vẫn >90 s.
  Loại làm tối ưu boot, giữ mặc định sản phẩm; tiếp theo T07 (`/usr/libexec/asd` abort-loops: 8 cold / 11 warm) và T09 (`A→B` swipe retries).
- [x] **T07 · Nhánh daemon.** Đếm exec → abort → restart của /usr/libexec/asd
  theo PID trong ikernel.log trước A. Đối chiếu GS namespace 1024 code 1
  với request và reply ngay trước abort. Nếu chưa đủ dấu vết, thêm log
  opt-in giới hạn theo process và operation trong bản chẩn đoán. Chỉ sửa
  khi có bằng chứng về sai lệch giao diện, sau khi đọc docs/architecture.md
  và tests/abi/README.md. Viết regression test trả lời đúng cả trường hợp
  lỗi. Không nuốt abort, giả thành công hoặc tắt daemon. Đo số restart,
  CPU và A. Nếu không ảnh hưởng A, ghi nhận riêng là sửa ổn định.
  Hoàn tất (`e9a17d05`, biên bản `build/boot90/T07-asd-daemon.md`): `asd` abort 8–12 lần/lượt (`0,44–1,58 s` CPU trước A). Đã thêm chuyển tiếp cờ chẩn đoán opt-in có kiểm tra `IkernelDiagnosticArgsPolicy` (`--ikernel-diag-args` / `IDROID_SESSION_IKERNEL_DIAG_ARGS`) và chạy truy vết `--only asd --log missing,path,caller,trap` (`/tmp/b90.t07-asd-trace.20261231/run/cold/ikernel.log:9797-9813`): ngay trước `abort_with_payload(1024, 0x1, "GS")`, `asd` gửi truy vấn Keychain `genp` (`com.apple.asd`/`asd.uuid.data.a`) tới `securityd` (task 46), gọi `AppleKeyStore` selector 11 & 7 (đều đã triển khai tại `kernel/iokit.cpp:7901-7931`) và nhận `-25291` (`errSecNotAvailable`) từ `securityd`. Không phải sai lệch ABI `ikernel`; tuân thủ quy tắc T07 không nuốt abort, không giả thành công Keychain và không tắt daemon.
- [x] **T08 · Nhánh chờ dịch vụ.** Nếu TID chính ít chạy và ít chờ runnable,
  đối chiếu các khoảng nghỉ dài nhất với IPC, timer và service restart.
  Ghi 3 khoảng lớn nhất kèm client, server, thời điểm gửi/nhận. Chỉ thử
  bỏ demotion của một server có bằng chứng đang chặn SpringBoard. Xác nhận
  nice thực qua /proc. Không hạ ưu tiên toàn bộ .appex, dasd, geod, sharingd
  vì pha 45 từng tăng A lên 149,78 s. Nếu khoảng chờ là timer hợp lệ,
  giữ nguyên và tìm việc độc lập có thể làm sớm hơn.
  Phân tích `metrics.boot90-profile.jsonl` trên `/tmp/b90.check.8DDqT1/run` và `/tmp/b90.t06.xBf4di/run` (`build/boot90/T08-service-wait.md`): TID chính SpringBoard chạy CPU 68,3–72,3% trong `frame_encode→A_confirmed`, không có khoảng nghỉ dài chờ dịch vụ sau `t=29 s` (chỉ có 2–3 khoảng 1–3 s ở `t=18–29 s` khi `backboardd`/`gpu-host` khởi tạo frame đầu). Ngược lại, Cold boot mất ~10–12 s ở cửa sổ `t=49–65 s` do chạm trần 16 GiB (`memory.events.max = 9.932` / 9.566, swap 2,3 GiB) trên binary `build/sealed-tsd-candidate/ikernel` cũ (`Dec 30 18:55`, thiếu 5 commit kernel của `HEAD` ở `build/linux-arm64/ikernel`).
- [x] **T09 · Đo riêng A→B và trước frame 1.** Từ observation.json tính
  thời gian A→swipe đầu, số retry, swipe→B đầu, B đầu→xác nhận. Đối chiếu
  revision và tải backboardd/SpringBoard. Nếu chậm sau swipe, áp dụng T05
  hoặc T08 vào đúng đoạn đó. Nếu trước frame chiếm tỷ lệ lớn hơn sau tối ưu,
  dựng timeline launchd, SpringBoard exec, GPU đầu, connect và encode đầu.
  Tìm một phụ thuộc nối tiếp có thể chạy sớm, kiểm tra thứ tự khởi tạo và
  rollback khi lỗi. Không giảm độ phân giải, đổi ảnh chuẩn, bỏ xác nhận,
  tăng tốc đồng hồ, bỏ job hoặc sửa firmware để đạt số đo.
  Tổng hợp 8 lượt (`b90.check`, `b90.t06`, `b90.t10-y1`, `b90.t10-y2` cold/warm; chi tiết `build/boot90/T09-ab-and-preframe1.md`): `A→B` mất `11,4–14,7 s` (2–3 lần swipe cách nhau ~4,1 s khi frame mới vẫn phân loại là A; `SpringBoard` dùng ~15–17 CPU-s và `backboardd` ~11–13 CPU-s). Trước Frame 1 (`18,8–20,9 s`): `first_connected_s` cố định `11,79–11,81 s` (`connection_generation=12`, do `hostlink::start()` khởi chạy lazy tại `kernel/iokit.cpp:7220` + sleep retry 1,0 s của `docker/idroid_web_panel/panel_bridge.py:215`), tiếp theo `7,0–9,0 s` đến `first_frame_s`. Xác minh `hostlink::start()` chạy trên detached thread (`kernel/hostlink.cpp:1740-1762`), không block boot hay tạo frame của guest.

## T10–T11 · Quyết định giữ, loại và nghiệm thu

- [x] **T10 · Mỗi thay đổi một phép so sánh.** X là baseline gần nhất,
  Y chỉ khác một biến. Chạy X,Y rồi Y,X, mỗi ký hiệu là một lệnh T03
  đủ cold/warm, tắt profile. So riêng từng pha, lấy delta Y−X trong mỗi
  cặp. Chỉ đưa vào vòng dài nếu A giảm cùng chiều cả hai cặp và median
  giảm ≥3% ở cả hai pha, B không chậm quá 3%. Với thay đổi dành riêng cho
  tương tác, đảo vai trò A và B. Nếu nhiễu lớn hơn mức giảm, thêm hai cặp
  đảo thứ tự. Loại khi vẫn chưa rõ. Giữ manifest X để rollback bằng cách
  chọn lại binary/cờ cũ. Đo lại tổ hợp đã giữ, không cộng số giây từng thử nghiệm.
  Không quay lại async Patch 22, LTO, PGO hoặc thay compiler nếu thiếu bằng
  chứng mới. Pha 46 async chỉ có một frame trong 180 s. X/Y/Y/X hoàn tất;
  treatment Y là registry refresh cộng MobileGestalt cache clear. A cải thiện
  nhất quán, nhưng cold median 98,502 s và B median >90 s ở cả hai pha.
  Đợt chuẩn hóa `HEAD` `build/linux-arm64/ikernel` + 3 policy SOLID (`cc695920`: `WidgetSheddingPolicy`, `JetsamCapacityPolicy`, `ExecPriorityPolicy`; chi tiết `build/boot90/T10-head-solid-policies.md`) loại bỏ hoàn toàn `memory.events.max` (`9.932 → 0`) và swap (`2.297 MiB → 0`) ở cold, xóa treo 10 s `futex_do_wait` (`HEAD` 106,77/94,42 s → `PRIO` 97,679 s cold / **84,899 s warm**; B 111,111 s cold / 99,805 s warm). Thử nghiệm phụ `BootDaemonSheddingPolicy` làm chậm cold `97,68 → 108,68 s` và warm `84,90 → 88,89 s` (tăng throttling `56,1 → 71,0 s`) nên đã loại và rollback về `cc695920`.
- [ ] **T11 · Nghiệm thu độc lập.** Chạy scripts/build-linux-x86.sh nếu
  sửa kernel/launcher, test T00–T02 và nếu sửa QEMU chạy
  `PYTHONPATH=scripts python3 -m unittest discover -s scripts -p 'test_qemu_*.py'`
  sau khi kiểm tra test trỏ đúng binary. Ghi rõ test skip. Chạy 5 overlay
  X và 5 overlay Y xen kẽ, mỗi overlay cold rồi warm. Báo từng lượt,
  median, max, số lượt ≤90 s trên 5 mỗi pha. Y cần 5/5 cold và 5/5 warm
  cho từng chỉ tiêu công bố. Không bỏ lượt timeout. Mọi lượt Y cần đủ B,
  soak 30 s sau B, không disconnect, không crash mới, không watchdog mới,
  delta memory.events max/oom/oom_kill bằng 0. Kiểm tra thủ công một phiên
  riêng mở Settings, về Home, vuốt hai chiều và xem hình có lỗi không.
  Nếu chưa đạt, ghi số giây còn thiếu theo pha và quay T04 trên baseline
  tốt nhất. Nếu đạt, ghi kết quả ở đầu handoff kèm hash và phạm vi kiểm chứng.
  Đã chạy 5+5 xen kẽ (`build/boot90/T11-5x5-acceptance.md`, `build/boot90/T11-5x5-all.csv`, `/tmp/b90.t11-gate.20261231/{X1..Y5}`): Y (`PRIO` `cc695920` + `--tb-mib 384 --bg-tb-mib 80`) **PASS** Cold A (`5/5`, median `86,156 s`, max `86,426 s` vs X `99,633 s`), **PASS** Warm A (`5/5`, median `74,199 s`, max `78,108 s` vs X `89,741 s`), **PASS** Warm B (`5/5`, median `78,561 s`, max `84,488 s` vs X `102,625 s`), **PASS** memory/soak/crash/watchdog (`memory.events.max = 0`, `oom = 0`, `oom_kill = 0`, `20/20` valid, `0` poll errors/crashes). Chỉ còn Cold B `0/5` (median `94,720 s`, max `95,413 s`, thiếu `4,720 s` median / `5,413 s` max) và kiểm tra UI thủ công trên Y.

### Biên bản sau mỗi phiên

Lưu cục bộ ở build/boot90/Txx-runID.md. Chỉ chuyển số liệu tổng hợp vào docs.

```text
Mã việc / revision / phiên bản binary / biến duy nhất đã đổi
Lệnh đã chạy / thư mục kết quả / test pass, fail, skip
Pha | frame | A | B | A→B | CPU TID chính | wait | throttle | memory.events
Bằng chứng ủng hộ hoặc bác bỏ giả thuyết
Quyết định giữ, loại hoặc bị chặn / cách rollback
Việc tiếp theo / file và test cần đọc / số giây còn thiếu
```
