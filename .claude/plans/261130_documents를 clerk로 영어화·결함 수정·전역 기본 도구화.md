# documents를 clerk로: 영어화·결함 수정·전역 기본 도구화

작성 2026-11-30. 다음 세션이 이 파일만 보고 구현한다. 이전 설계·실측·버린 대안은 `.claude/plans/261104_문서 검색 스킬 제작.md`(이하 "이전 계획")와 PR #1~#4 본문에 있고, 이 계획은 그 위에서 바뀌는 것만 적는다. 스크래치패드는 세션이 끝나면 사라지므로 필요한 사실은 모두 여기 옮겼다.

## Context

`documents` 스킬은 Claude Code의 `Read`·`Grep`이 다루지 못하는 hwp·hwpx·pdf·docx·pptx·xlsx를 같은 명령으로 찾고 읽게 한다. 성진은 이 스킬을 전역에 깔고 `~/.claude/CLAUDE.md`로 이 형식들의 기본 도구로 삼으려 한다. 이번 일은 네 가지다. (1) 모델이 읽는 모든 글과 레포 전체를 영어로 옮긴다. (2) 실사용에서 드러난 조용한 오답과 설치 결함을 고친다. (3) Grep만큼 가볍게 쓰이도록 출력을 다듬는다. (4) 이름을 `clerk`로 바꿔 전역에 설치한다.

성진은 "거의 써 본 적이 없다"고 했지만, 기록을 보면 모델이 11월에 볼트 세션 6개 이상에서 이 스킬을 스스로 썼다. 보도자료 검색, 연준 FSR 69쪽 PDF 읽기, 증안펀드 자료 검색, 공직선거법 검토보고서 읽기였다. `politics` 스킬(Agentic Politics)은 보도자료 찾기·읽기를 전부 이 스킬에 맡긴다. 그 사용에서 결함이 드러났다(원장 3). 성공 기준은 결과의 품질이다.

## 원장 1: 성진의 결정 (2026-11-30)

| # | 결정 |
|---|---|
| N1 | 레포 전체를 영어로 옮긴다: SKILL.md, `--help`, 오류 문구, 출력 안의 문구, 코드 주석·docstring·`성진:` 주석, 테스트(이름 포함), `corpus_check`, `pyproject.toml` 설명. 커밋·PR은 한국어(전역 CLAUDE.md). 이전 D6(한국어)을 뒤집는다 |
| N2 | 이름을 `clerk`로 바꾼다. 성진은 `documents`가 별로라고 봤고 '문서를 다루는 사람' 계열을 원했다. 인증 서비스 Clerk와 이름이 같다는 위험을 듣고 골랐다(검증 3(a)에서 오호출을 잰다) |
| N3 | 경계: 여섯 형식은 찾기와 글 읽기를 스킬이 맡는다. 쪽을 눈으로 보는 일은 스킬 `image`가 맡고, poppler가 있으면 네이티브 `Read`의 PDF 쪽도 된다. md·csv·html·코드, 문서 작성·수정·변환, 웹은 대상 밖이다 |
| N4 | 완성 뒤 `~/.claude/skills/clerk` 전역 링크와 `~/.claude/CLAUDE.md` 한 줄로 기본 도구로 삼는다. 그 줄은 「스킬을 여는 순간」의 이웃 항목처럼 "이럴 때 연다"와 그 이유를 적고, 이유는 사실(rg가 조용히 0건 등)로 쓴다. 조건 없이 "항상"이라고 쓰지 않는다 |
| N5 | 확장: Grep처럼 가벼운 검색 출력(경로만·개수만 모드, 대소문자 무시) |
| N6 | 넣지 않는 것: zip 속 검색, 그림만 있는 쪽 OCR 검색(D2 유지), Read 훅, 오피스 차트 데이터·워드 메모 추출(오피스 파일이 코퍼스에 10개뿐이다. 빠진다는 사실만 도움말에 적는다) |
| N7 | 다른 레포는 각자 PR로 함께 고친다: Agentic Politics의 `documents` 참조, Obsidian 볼트의 `.claude/skills/documents` 링크 |
| N9 | `.claude/plans/`를 git에 올린다(레포는 PUBLIC). 지금 `.gitignore`의 `.claude/*`가 막고 있으므로 `!.claude/plans/`를 더한다. 계획에는 비밀·연락처가 없고 로컬 경로, 볼트 폴더 이름, 공개 보도자료 파일 이름이 있다(2026-11-30 확인). 전역 CLAUDE.md대로 계획 파일은 그 변경의 PR에 넣는다 |
| N8 | 도구 설치본은 `~/.cache/clerk/`에 두고, 주인을 알리는 README를 함께 둔다. skill-maker의 `data/` 규칙에서 벗어난다. 이유: Claude Code Bash 샌드박스는 `.claude/skills` 아래와 `~/.local/share` 쓰기를 막고 `~/.cache`는 허용한다(계획 검토자가 확인). 설치를 아예 못 하는 것이 가끔 다시 설치하는 것보다 나쁘다 |

이전 결정 중 유지: D1(색인·변환물 저장 안 함), D2, D3(대상 형식), D7(범용), D8(같은 명령·같은 결과 모양), D9(네 가지 실제 작업), D10(작업 폴더의 그림 폴더, 이름만 `.clerk/`), D11(상황별 행동을 정하지 않음), D12.

## 원장 2: 내 판단 (바꾸려면 승인 때 말한다)

- **이름·언어 변경을 먼저 하고 고침을 뒤에 한다.** 고침을 한국어로 쓴 뒤 곧바로 번역하는 이중 작업을 피한다. 이름·언어 PR은 동작을 바꾸지 않으므로 시험이 그대로 통과해야 한다.
- **작업은 git worktree에서 한다**(`EnterWorktree` 또는 `git worktree add`). 볼트 링크와 전역 링크는 `~/Coding/docs-find` 작업 트리를 가리키므로, 그 트리에서 브랜치를 바꾸면 이 Mac의 모든 세션이 작업 중인 코드를 쓰게 된다. 메인 트리는 `main`에 두고, PR이 머지될 때마다 `git pull`만 한다.
- **전역 링크는 PR 1 머지 직후에 건다.** 그 순간 볼트의 `documents` 링크가 끊기기 때문이다. 같은 이름 스킬이 docs-find 안의 세션에서 둘로 보일 수 있지만 같은 폴더를 가리키므로 무해하다(검증 3에서 확인).
- **`--glob`은 여러 번 줄 수 있고 합집합이다. `!`로 시작하면 제외다**(rg의 `-g` 관례). 규칙은 「명령 표면」에 적는다.
- **가벼운 출력은 `search --output {documents,files,count}`다**(Grep의 `output_mode`와 같은 갈래). 실제 호출에서 쓰인 `| python3` 후처리를 없애려는 것이다. 그런 파이프는 사전 승인 밖이다.
- **`read --pages all`과 xlsx `read --values-only`를 더한다.** 앞의 것은 hwp 전체를 쪽 머리와 함께 한 번에 읽게 한다. 지금은 `page_count`를 알려는 첫 호출이 더 든다. 뒤의 것은 수식 칸마다 세 번 적혀 한 통합문서가 15.4만 자가 된 사례를 줄인다.
- **버린 제안**: 결과 핸들·추출 캐시는 전체 검색이 18초라 이득이 작고 D1과 부딪힌다. 오피스 쪽 렌더는 엔진이 없다(kordoc render는 빈 상자를 그려 이전에 버렸다). `text`의 hwp 쪽 열은 파일마다 rhwp를 불러 느려진다. 대신 도움말에 그 칸이 비는 이유를 적는다. 중첩 표 표기 통일은 kordoc과 rhwp의 출력 차이일 뿐 오답을 내지 않는다. 전역 링크를 별도 main worktree에 거는 안은, 메인 트리를 main에 두는 것으로 충분해 버린다. Politics 쪽 수집 직후 강제 실행은 아래 「전역 설치」에서 다룬다.
- **SKILL.md는 이전처럼 두 절이다**(머리 문단, 결과가 보여 주지 않는 것). description에 다른 스킬 이름을 쓰지 않는다(skill-maker). 지금 description의 `ultra-search`를 뺀다.

## 원장 3: 실측한 사실 (2026-11-30)

출처는 셋이다: 실제 세션 기록(`~/.claude/projects`의 11월 세션 11개), GPT 감사 작업자(gpt-6.2-sol medium, read-only), Claude 실측 작업자(claude-opus-5-5 medium, 실제 코퍼스에서 실행). 계획 검토는 GPT와 Claude 작업자가 각 1회 했다. 실제 코퍼스는 `~/💎Obsidian/🐝Work/📜Press/정부/`(이하 P, 약 10,093개)와 `~/💎Obsidian/🐝Work/🌕Policy/`다. 이전 계획의 `docs/`는 지워졌지만 그 9,590개 파일 이름은 모두 P에 있다.

| 항목 | 값 | 자리 |
|---|---|---|
| `--glob` 반복 | `--glob '2608*' … '2611*'`이 마지막만 적용되어 62개만 보고 0건(실제 세션 3bb562c7). `--glob '26*' --glob '*.pdf'` = `'*.pdf'`만 | PR 2 |
| 여러 경로와 `--glob` | 경로 `[".", "tests/fixtures"]`와 `two_pages*`는 0건, 순서를 뒤집으면 적중. `scan.py` `_Walker.folder`의 `seen_folders`가 다른 루트 기준 대조보다 먼저 폴더를 지운다 | PR 2 |
| 잠금 파일 | `~$…xlsx`가 unreadable(`not_a_document`)로 잡힘 | PR 2 |
| kordoc 사라짐 | `~/.cache/documents/kordoc` 없음 → `read` 종료 4 → `doctor --fix`(11/20, 11/27 등 3세션) | PR 3 |
| 샌드박스 쓰기 | 허용: `.`, `$TMPDIR`, `/tmp/claude`, `~/.npm/_logs`, `~/.cache`. 막힘: `~/.claude/skills`, `<cwd>/.claude/skills`, `~/.local/share`. `~/.npm/_cacache`는 막혔을 가능성(미시험) | N8, npm 캐시도 `~/.cache/clerk` 안으로 |
| poppler | `/opt/homebrew/bin/pdftoppm`이 끊긴 링크(11/22 정리 때 지워짐). 네이티브 `Read`가 PDF에서 `pdftoppm is not installed`로 실패 | SKILL.md 머리 문단, CLAUDE.md 한 줄 |
| 그림값 경고 누락 | `P/금융위원회/260205_…/260204[별첨] ‘26년 자금세탁방지 주요 업무 수행계획.hwp` 3쪽: 표 칸이 비었는데 경고는 `table_may_span_pages`뿐. 같은 이름 PDF(image_area 0.15)도 `warnings: []`. `image --pages 3 --crop 0.52,0.40,0.88,0.52`에서 2025 = 66,998이 보인다 | PR 4 |
| 쪽 어긋남 | 2026 가계부채 쌍 26개 중 8개 다름, 1개는 쪽 밀림: `P/금융위원회/261015_2026년 9월 가계대출 동향(잠정) 및 ｢가계부채 점검회의｣ 개최/`의 hwpx [1,3,5] vs pdf [1,3,4], rhwp 7쪽 vs PDF 6쪽 | PR 4 |
| OCR 실패 | `read --ocr --pages 9`가 `OCR_FAILED: fetch failed`인데 종료 0(샌드박스 네트워크) | PR 4 |
| hwp 쪽 패턴 | `search.py` `_matching_pages`(111~121행)는 변형 패턴으로 쪽을 다시 대조해, 표기 일치 문서에 변형만 있는 쪽을 달 수 있다 | PR 4 |
| xlsx 서식 | `0000` 서식 칸이 `7`로 나온다(GPT 재현). `$#,##0.00`이 `1,234.50`인 것은 이전 성진 주석(통화는 원시값)대로 둔다 | PR 4 |
| 요청 쪽 회계 | kordoc이 1~2쪽 요청에 1쪽만 돌려줘도 경고가 없다(GPT, 가짜 응답으로 재현) | PR 4 |
| 그림 이름 | `images.py`의 결정적 이름과 공유 `.part`가 동시 호출에서 겹칠 수 있다(코드 읽기, 미재현) | PR 5 |
| 출력 | 모델이 `search` JSON을 `| python3 -c`로 자른 호출이 여러 번. xlsx 한 통합문서 154k자. 그림만 있는 쪽에 `[그림]` 수십 줄 | PR 6 |
| 도움말 오류 | `doctor --help`는 kordoc도 PATH에서 찾는다지만 코드는 설치 위치만 본다. `text --help`가 `search --help`에 기댄다(명령별 자족 위반). SKILL.md description이 다른 스킬 이름을 쓴다 | PR 1(번역), PR 7 |
| 정규식 접기 | 패턴을 casefold하면 `\D`가 `\d`로 바뀐다(GPT 재현) | `-i`는 `re.IGNORECASE`로 |
| 속도 | 10,093개 전체 검색 17.9초, `read`·`image` 1초 미만 | 유지 |
| 네이티브 대비 | rg는 문서 적중 0, `Read`는 hwp에서 256KB·바이너리로 실패, PDF는 poppler 없음으로 실패 | 전역 기본화의 근거 |
| 한국어의 쓰임 | 스킬 패키지의 한국어 문자열은 모두 메시지·출력 표지이고 대조에 쓰이는 것은 없다(AST로 확인) | 스킬 폴더 한국어 0줄이 판정 |

## 설계

### 트리 (skill-maker 「Code the skill bundles」, 이름만 바뀜)

```
.claude/skills/clerk/
├── SKILL.md
└── scripts/
    ├── cli.py            # 유일한 진입점. 파서·도움말·분기·종료 코드. PEP 723
    └── clerk/            # 유일한 패키지(stdlib에 clerk 없음)
        ├── hancom/ pdf/ ooxml/ rhwp/ kordoc/   # 남이 소유한 형식·도구
        └── extract.py scan.py search.py reading.py images.py health.py normalize.py
tests/  corpus_check/  pyproject.toml   # 레포 루트, 스킬이 import하지 않는다
~/.cache/clerk/           # README.txt, kordoc/(npm), bin/rhwp, npm-cache/ — doctor --fix가 만든다(N8)
```

`data/`는 없다(N8). `tests/test_structure.py`의 패키지 이름과 허용 import 간선은 그대로 옮긴다(간선 변화 없음). `.gitignore`에 `.clerk/`를 더하고 `.documents/`는 남긴다(옛 흔적). `!.claude/plans/`는 PR 0에서 더한다(N9). `pyproject.toml`의 `pythonpath`와 `corpus_check/__main__.py`의 rhwp 경로(121~122행)를 새 위치로 바꾼다.

### 명령 표면

모두 `uv run "${CLAUDE_SKILL_DIR}/scripts/cli.py" <command> …`이다. 명령별 `--help`는 다른 명령의 도움말에 기대지 않고 혼자 읽혀야 한다. 아래는 바뀌는 것만이고, 나머지 인자·출력·종료 코드는 지금 `cli.py`의 계약 그대로다. 종료 코드: 0 정상, 2 인자 오류, 3 대상 파일을 못 읽음(stdout `{"error": {"code","message"}}`), 4 필요한 도구가 없거나 실패(OCR 실패 포함, stdout 비움), 130 중단. stdout은 결과만 싣고, 진행과 진단은 stderr로 낸다.

**탐색(search·text 공통)**
- 각 PATH가 루트다. 파일의 별칭은 (루트, 루트 기준 상대 경로)다. 파일은 별칭 중 하나라도 "포함 glob이 없거나 그중 하나에 맞고, 제외 glob 어디에도 안 맞는" 것이 있으면 대상이다. 대조는 NFC로 맞춘 상대 경로에 `fnmatchcase`(`*`가 `/`도 넘음)로 한다. `\!`로 시작하면 글자 `!`다.
- 같은 실제 파일은 한 번만 읽는다. 보고 경로는 대상인 별칭 중 문자열이 가장 작은 것이므로 인자 순서와 무관하다. 폴더 중복 제거와 순환 방지는 루트마다 따로 한다. (구현 중 고침, PR 2 GPT 검토: 루트마다 inode 집합을 두면 한 루트 안의 폴더 링크가 폴더 자신의 경로를 가린다. 폴더는 닿는 경로마다 걷고, 지금 경로 위의 조상만 거절해 순환을 막는다. 목록은 inode마다 한 번 읽는다. 대상 판정도 별칭마다 하고, 같은 경로 문자열의 동점은 (경로, 루트, 상대 경로)로 가른다. 끊긴 링크는 범위 안인 것만 링크 identity마다 한 번 보고한다. 잠금 파일 규칙은 파일에만 적용한다.)
- 폴더 안의 숨김 파일과 이름이 `~$`로 시작하는 docx·docm·xlsx·xlsm·pptx·pptm(오피스 잠금 파일)은 세지도 않고 건너뛴다. 인자로 직접 준 파일은 연다.
- `search` summary 맨 앞에 `globs: {"include": [...], "exclude": [...]}`를 둔다.

**`search QUERY [PATH…]`**
- `--glob G` 반복(위 규칙).
- `-i/--ignore-case`: 일반 질의는 표기·변형 패턴 모두 `re.IGNORECASE`로 컴파일하고, `--regex`는 패턴을 바꾸지 않고 플래그만 더한다. 주 질의, `--and`, 파일 이름 대조, 스니펫, hwp 쪽 찾기에 모두 적용한다. 파이썬 규칙대로 `ß`는 `ss`와 맞지 않는다.
- `--output {documents,files,count}`(기본 documents).
  - documents: 지금 모양 그대로에 `globs`만 더한다.
  - files: `{"summary", "files": [{"path","kind","exact","spacing_variants"}], "coverage"}`. 본문에 걸린 파일만 싣는다(이름만 걸린 것은 `summary.filename_only_documents`의 수로만). 정렬은 (−exact, −spacing_variants, path)이고 기본 `--limit`은 500이다. `--offset`·`next_offset`은 이 목록 위에서, `--max-chars`는 `files` 배열의 JSON 크기에 적용하며 최소 한 항목은 낸다. 스니펫을 만들지 않고 rhwp 쪽 작업도 돌리지 않는다. `--snippets`·`--context`는 효과가 없다고 도움말에 적는다.
  - count: `{"summary", "coverage"}`. `returned`는 0, `next_offset`은 null이다.
  - 같은 질의라면 세 모드에서 `files_scanned`, `documents_hit`, `exact_documents`, `spacing_only_documents`, `filename_only_documents`, `by_folder`, coverage가 같다.
  - `--coverage-only`와 documents 밖의 `--output`을 함께 주면 종료 2다.
- hwp·hwpx 쪽: 파일의 exact가 1 이상이면 표기 패턴이 걸린 쪽만 단다. exact가 0(변형만)이면 변형 패턴이 걸린 쪽을 단다. 파일 단위의 대체다.

**`read FILE`**
- `--pages all`(read 전용이고 `image`는 숫자만 받는다): 쪽이 있는 형식(pdf·hwp·hwpx·pptx·xlsx)이면 1..page_count로 풀린다. docx와 HWP 3.x·hml·xls(kordoc 예외 경로)는 종료 2다. hwp·hwpx는 `rhwp.markdown_pages(…, pages=None)` 한 번으로 읽고 `[p.N]`을 붙인다. xlsx는 시트 머리가 지금 그대로다. `--ocr`과 함께 쓸 수 있다(쪽당 비용은 도움말에 있다). 문자 이어 읽기(`--offset`)는 지금 규칙 그대로다.
- `--values-only`(xlsx 전용, 다른 형식은 종료 2): 칸마다 표시값만 낸다. 캐시가 없는 수식 칸은 빈 칸이다. `stale_formula_cache` 경고는 유지한다.
- `--ocr` 실패: kordoc 응답의 실패든 경고의 `OCR_FAILED`든 종료 4로 끝내고 stdout을 비운다. stderr는 원인(네트워크·모델 내려받기 등 kordoc 메시지)을 말하고 `image`를 권한다. (구현 중 고침: kordoc은 OCR이 돌지 못한 쪽과 돌았지만 글을 못 찾은 쪽("OCR 결과 없음")에 같은 코드 OCR_FAILED를 쓴다. 뒤의 것까지 종료 4로 하면 빈 쪽 하나가 다른 쪽의 OCR 글을 모두 버리므로, 메시지로 갈라 뒤의 것은 영어 문구의 경고로 남긴다. 응답 실패는 대상 파일을 못 읽는 사유 코드가 아니면 종료 4다.)
- 새 경고 `page_count_differs`: hwp·hwpx를 읽을 때, rhwp 쪽 수를 알고 지금의 `_same_name_pdf`가 같은 폴더·같은 줄기의 PDF를 정확히 하나 찾았고, pdfium으로 연 그 PDF의 쪽 수가 다르면 낸다. message에 두 쪽 수를 적고, PDF 쪽으로 인용하거나 `image`로 확인하라고 말한다. PDF가 없거나, 여럿이거나, 못 읽으면 내지 않는다. 쪽 수가 같다고 쪽이 대응한다는 뜻은 아니라고 도움말에 적는다.
- 새 경고 `pages_missing`: 요청한 쪽 집합에서 백엔드가 돌려준 쪽 번호(kordoc `pages[].pageNumber`, rhwp 매니페스트 `pages`)를 뺀 것이다. 문자 이어 읽기로 자르기 전에 계산한다. 빈 글로 돌아온 쪽은 빠진 쪽이 아니다.
- `empty_cells_with_images` 조건(쪽마다): 지금 조건(`reading.py` 108~115행: 빈 칸 수 ≥ 2이고 그 쪽에 그림 항목이 있으며, image_area가 없거나 ≥ 0.02이거나 빈 칸 비율 ≥ 0.3) **또는** 새 조건이다. 새 조건은 (그 쪽의 어떤 표에 데이터 행의 빈 칸이 하나 이상 있다) **그리고** (hwp·hwpx 쪽 지정 읽기라면 그 표의 행 안이나 표 바로 뒤의 첫 비어 있지 않은 줄에 그림 표지가 있다, pdf라면 그 쪽 image_area ≥ 0.10이다). hwp·hwpx의 쪽 지정 없는 전체 읽기(kordoc)는 쪽 대응이 없어 경고하지 않는다. `--pages all`로 읽으면 경고가 붙는다고 도움말에 적는다.
  - **구현 중 바뀜(2026-11-30, 성진 결정).** 실측하니 위 규칙으로는 자금세탁방지 두 파일 모두 울리지 않았다: PDF 3쪽은 글자 표가 아예 없고(표가 통째로 그림), hwp는 rhwp가 그림의 면적을 주지 않아 꼬리말 로고와 차트를 못 가른다. 표본(P의 PDF 400개 2,347쪽, hwp·hwpx 400개 2,252쪽, 시드 20261104)에서 울린 쪽을 작업자가 쪽 그림과 글을 대조해 '그림에만 있는 값·문구'로 판정한 정밀도: PDF 면적 ≥ 0.10 단독 12/15, PDF 계획 규칙(빈 칸 표 + 면적 ≥ 0.10) 8/10(새로 40쪽), hwp 계획의 빈 표 규칙(모든 칸이 빈 표로 해석) 1/20(새로 121쪽), hwp 기존 규칙 1/10. 그래서 empty_cells_with_images는 바꾸지 않고, PDF에 새 경고 `images_not_in_text`(그림 면적 ≥ 쪽의 10%, empty_cells_with_images가 이미 붙은 쪽 제외, 새로 262쪽 11.2%)를 더한다. hwp·hwpx에는 새 규칙을 넣지 않고, 기존 규칙이 로고에 자주 울린다는 사실을 도움말에 적는다. 그래서 자금세탁방지 hwp 3쪽은 울리지 않는다(아래 PR 4 판정과 검증 2를 이것으로 읽는다). hwp 쪽의 그림 크기는 rhwp가 그림 배치를 내보낼 때 다시 본다.
- `[image]` 접기: 그림 표지만 있는 줄이 이어지면(사이의 빈 줄 허용) `[image ×N]` 한 줄로 접는다. `image_pages`의 수는 그대로다.
- 출력 표지 영어화: `[그림]`→`[image]`, `(빈 시트)`→`(empty sheet)`, `| 행 |`→`| row |`.

**`image FILE`**
- 기본 출력 폴더는 `.clerk/pages/`(자기 무시 `.gitignore` 포함)다.
- 파일 이름은 `<경로·mtime 해시 12>_p0007_<무작위 6 hex>.png`다. 임시 파일은 같은 폴더에 `tempfile`로 만들어 끝나면 이름을 바꾼다. 이전 렌더를 재사용하지 않는다(렌더 0.1~0.7초).
- 기본 폴더에서는 `^[0-9a-f]{12}_.+\.png$`이고 하루 지난 것만 지운다. `--out-dir`에서는 아무것도 지우지 않는다.
- docx·pptx·xlsx는 내장 그림만 꺼낼 뿐 쪽 렌더가 아니라고 도움말에 적는다.

**`text [PATH…]`**: 탐색 규칙이 search와 같다. 도움말에 그 규칙과 접기·이스케이프를 혼자 다 적고, hwp·hwpx 레코드의 단위 칸이 비는 이유도 적는다.

**`doctor [--fix]`**
- 설치 위치는 `~/.cache/clerk/`다. kordoc은 `kordoc/`에 설치하고, npm에는 `npm_config_cache=~/.cache/clerk/npm-cache`를 준다. rhwp는 `bin/rhwp`에 두고, 찾는 순서는 그 자리 다음 PATH의 고정 판이다.
- `--fix`는 `README.txt`도 쓴다: "clerk 스킬의 도구. 지워도 되며 `doctor --fix`가 다시 받는다(약 490MB)." (구현 중 고침: 영어로 쓰고, 실제 설치에서 잰 npm 캐시 203MB를 더해 약 690MB로 적는다. kordoc 461MB, rhwp 27MB.)
- 설치 중 파일시스템 오류(OSError)는 종료 4와 메시지로 바꾼다. 지금은 잡히지 않는다(`kordoc/__init__.py` 141~152행, `rhwp/__init__.py` 170~196행).
- 출력에 `cache_dir`를 더한다. `~/.cache/documents`는 읽지도 지우지도 않는다.

### SKILL.md 구조 (영어, 두 절)

frontmatter:
- `name: clerk`
- `description`: 로컬 HWP/HWPX·PDF·Word·PowerPoint·Excel 파일과 그런 파일이 든 폴더에서 말·수치·사례를 찾고, 있는지 확인하고, 쪽 근거를 달아 읽거나 요약하고, 쪽을 그림으로 볼 때 쓴다. 사용자가 폴더나 문서만 말해도 대상이 이 형식이면 쓴다. 지금의 한국어·영어 트리거를 유지한다. 대상 밖: 웹 페이지와 URL의 파일, 평문(md·csv·html·코드), 문서 작성·수정·변환. 다른 스킬 이름은 쓰지 않는다. Clerk 인증과 헷갈리지 않게 '로컬 문서 파일'을 첫 문장에 둔다.
- `allowed-tools: Bash(uv run "${CLAUDE_SKILL_DIR}/scripts/cli.py" *), Read(./.clerk/**)`

| 절 | 담는 판단 | 자리를 얻은 속성 | 근거 |
|---|---|---|---|
| 머리 문단 | 한 명령으로 여섯 형식을 찾고 읽으며, 섞인 폴더도 한 번에 찾는다. 네이티브 도구는 결과에 드러나지 않게 실패한다: rg·Grep은 이 파일들에서 오류 없이 0건을 내므로 그 0건은 아무것도 말하지 않는다. Read는 hwp·Office를 못 열고, PDF는 poppler가 있어야 열며 10쪽이 넘으면 한 번에 20쪽까지 나눠 읽는다 | Principle over rail(규칙 대신 실패의 모양), Model over machinery(도구가 조용히 잘못 읽는 형식) | 원장 3 네이티브 대비, poppler. Read 도구 명세(최대 20쪽, 10쪽 초과 시 pages 필수) |
| 머리 문단 둘째 | 호출 모양 한 줄. 한 줄로 쓰는 이유: 사전 승인이 명령 글자와 맞으므로 파이프·변수 경로는 권한을 묻는다. 그래서 출력 모드로 줄인다. 계약은 `--help`에 있다 | Interface over document, 호출 전에 알아야 할 비용 | 실제 세션의 `| python3`·`| tail` 파이프 |
| 결과가 보여 주지 않는 것 | (1) 검색은 글자만 본다. 스캔 쪽·차트·그림으로 붙인 표 속 글자는 `coverage`가 비어도 걸리지 않는다. (2) 글자로 읽은 표에서 그림으로 든 값은 빈 칸이 되고 표 모양은 멀쩡하다. 2단·펼침 쪽은 표로 오인돼 문장이 행마다 끊긴다. 두 경고는 휴리스틱이라 표 속 차트를 놓친 적이 있다. 쪽 그림(`image`)에는 보인다. (3) 오피스 차트 값, 워드 메모, 슬라이드 배치는 글자에 없고, 오피스 `image`는 내장 그림만 꺼낸다. (4) hwp·hwpx 쪽은 rhwp 조판이라 같은 이름 PDF와 한 쪽씩 어긋날 수 있고, 어느 쪽도 인쇄된 쪽 번호와 같다고 보장되지 않는다. (5) 같은 이름 파일은 각자 검색되며 내용이 다를 수 있다. (6) OCR은 쪽당 수 초가 들고 도는 중에 멈추기 어렵다 | Colleague over autopilot(결과가 감추는 것), Dense | (1) D2, 글자 없는 PDF 쪽 3.9%, 그림 OCR에만 걸린 `개인정보` 20/623. (2) 바디워시 17쪽, 사례집 27쪽, 자금세탁방지 3쪽. (3) GPT 재현, N6. (4) rhwp 정확 91.2%, 가계대출 쌍, PDF 물리≠인쇄 15.7%. (5) `일등중사`. (6) 이전 측정 |

빼는 것(이전 계획과 같은 이유):
- 0건이면 어디까지 확인할지, 어느 쌍둥이를 믿을지, 언제 그림을 볼지(D11)
- 동의어·표기 변형을 넓히라는 말, 차트 값을 추정이라 말하라는 말(대조에서 이미 잘한다)
- 측정값과 경위(PR 본문)
- 특정 폴더의 사정(D7)

`page_basis`의 뜻, `exact`와 변형, 출력 모드, `--glob` 문법은 `--help`가 말한다.

전체 문안은 구현 중에 쓴다. 다른 모델 계열이 먼저 여섯 속성으로 검토하고, 그다음 **성진이 전체를 승인한다.** 승인 뒤 문구가 바뀌면 다시 승인받는다.

### 전역 설치, CLAUDE.md, 다른 레포

1. PR 1 머지 직후: 메인 트리에서 `git pull`, 그다음 `ln -s /Users/seongjin/Coding/docs-find/.claude/skills/clerk ~/.claude/skills/clerk`, 그다음 `doctor`로 도구가 보이는지 확인한다. PR 1은 설치 위치를 바꾸지 않으므로 이때 도구는 아직 `~/.cache/documents`에 있고, `~/.cache/clerk`는 PR 3 머지 뒤 `doctor --fix`로 채운다(구현 중 고침: 처음 문구는 PR 1 직후 `~/.cache/clerk`를 채운다고 해 PR 3과 어긋났다).
2. 같은 날 Obsidian 볼트 PR로 `.claude/skills/documents` 링크(git 추적 중)를 지운다. 볼트에는 작업 트리 변경이 많으므로 그 삭제만 스테이징한다. 볼트의 `.claude/worktrees/*`에 남는 끊긴 링크는 건드리지 않는다.
3. 같은 날 Agentic Politics PR로 `documents`를 `clerk`로 바꾼다(2026-11-30 grep 기준). 그 레포의 CLAUDE.md와 시험 규칙을 따르고, 야간 실행(`nightly`) 중에는 머지하지 않는다.
   - `README.md:28`, `collector/cli.py:61`
   - `collector/press/__init__.py:21`: `읽는법`의 `documents search`를 `clerk search`로, "대조 단위"는 영어 도움말의 용어로 바꾼다.
   - `.claude/skills/politics/SKILL.md:40`, `.claude/skills/politics/scripts/cli.py:48,61,68,71`
   - `.claude/skills/politics/scripts/politics/press/__init__.py:1,169`
   - `.claude/skills/politics/scripts/politics/live/__init__.py:1,64,93,95`
   - `.claude/skills/politics/scripts/politics/archive/__init__.py:1`, `.claude/skills/politics/scripts/politics/archive/record.py:1`
   - `.claude/skills/politics/scripts/politics/koreakr/site.py:339`
   - `contrast/seeds.md:78,85,89`
   - 테스트 `tests/test_archive.py`, `test_skill_md.py`, `test_press_cli.py`, `test_skill_cli.py`
   - `.claude/plans/`의 옛 계획은 이력이라 고치지 않는다.
   - 머지 전에 `rg -n documents`로 다시 훑어 목록과 대조한다.
   - 살아 있는 `수집상태.json`의 `읽는법`은 다음 02:30 야간 실행이 새 문구로 다시 쓴다. 그때까지 최대 하루 동안 옛 이름이 남는다. 같은 시점에 politics SKILL.md는 이미 `clerk`를 말하므로 이 차이는 받아들인다.
4. `~/.claude/CLAUDE.md`의 「스킬을 여는 순간」에 한 줄을 넣는다. 이 파일은 샌드박스 쓰기 금지 목록에 있으므로 Bash가 아니라 Edit 도구로 넣고 성진의 승인 프롬프트를 거친다. 레포 밖이라 PR에 들지 않으므로, 넣은 문구와 전후 측정을 PR 7 본문과 완료 보고에 적는다. 초안:

```
- `clerk`: hwp·hwpx·pdf·docx·pptx·xlsx를 찾거나 읽을 때 `Read`·`Grep`·`rg`보다 먼저 연다. `rg`·`Grep`은 이 파일들에서 오류 없이 0건을 내므로 그 0건은 본문에 없다는 근거가 아니고, `Read`는 hwp·Office를 못 열며 PDF는 poppler가 있어야 열고 한 번에 20쪽까지다.
```

## 구현 단계

시작할 때 `TaskCreate`로 아래 단계마다 트래커를 열고 `description`에 완료 판정을 적는다. 코드를 쓰기 전에 `coding` 스킬을 연다. 시험은 `uv run --group test pytest -q`(빠른 것)와 `-m slow`(진짜 rhwp·kordoc, 도구가 없으면 skip되므로 먼저 `doctor`로 도구를 확인하고 skip 수를 기록)다. 고침은 재현 시험을 먼저 빨갛게 만든다. 각 단계는 자기 PR이 들여온 계약만 검증한다(아래 「검증」의 PR별 명령).

| # | 단계 | 완료 판정 |
|---|---|---|
| 0 | PR 0: main에서 `.gitignore`에 `!.claude/plans/`를 더하고 이전 계획 `261104_문서 검색 스킬 제작.md`를 올려 머지한다. 그다음 worktree를 만들고, `doctor`로 도구 상태를 기록하고, 원장 3의 재현 명령을 지금 코드로 다시 돌린다 | `git check-ignore .claude/plans/x.md`가 아무것도 내지 않고 `.claude/settings.local.json`은 여전히 무시됨. PR 0 머지. 재현 결과를 트래커에 적음 |
| 1 | `git mv`로 스킬 폴더·패키지 이름 변경, import·`pyproject.toml`·구조 시험·`.gitignore` 수정 | 동작 변화 없이 빠른·느린 시험과 구조 시험 통과 |
| 2 | 영어화: `cli.py` 도움말 전부(명령별 자족, 「원장 3」의 도움말 오류 고침, `_ARGPARSE_KOREAN`과 `__name__` 한국어 삭제), 오류·경고·notes·출력 문구, 주석·docstring·`성진:`→`Seongjin:`, 테스트 이름·주석·메시지, `corpus_check`. SKILL.md는 지금 내용을 옮기기만 한다 | `rg '[가-힣]' .claude/skills/clerk`가 SKILL.md description의 한국어 트리거 낱말 말고는 아무것도 내지 않음(구현 중 고침: 「SKILL.md 구조」가 description에 지금의 한국어 트리거를 유지하라고 하므로 그 낱말은 남긴다. 한국어로 말하는 사용자의 요청과 맞물리는 시험 재료와 같은 성격이다). `tests/`·`corpus_check/`에서는 한국어가 문자열 리터럴(문서 본문·질의 같은 시험 재료) 안에만 있음. 스크래치패드에 `tokenize`로 COMMENT·NAME 토큰과 docstring의 한국어를 찾는 일회용 검사를 짜서 0건 확인. 시험 통과. `--help`를 실제로 출력해 줄바꿈 확인 |
| — | PR 1 머지 → 「전역 설치」 1~3 | 전역 링크로 `clerk`가 다른 폴더 세션의 스킬 목록에 뜸. 볼트·Politics PR 머지 |
| 3 | 탐색 고침(PR 2) | 원장 3의 재현 둘과 잠금 파일이 빨강→초록. 시험: 루트 순서 둘, 심링크 별칭, 제외만 준 glob, `\!`, 직접 준 `~$` 파일은 열림, `text`도 같음 |
| 4 | 설치 위치(PR 3) | 임시 HOME에서 시험(PATH에 rhwp 있음·없음 두 경우): 빈 `~/.cache/clerk`에서 `doctor --fix`가 복구하고 README가 생기며 `read`가 돈다. 쓰기 불가 폴더에서 종료 4와 메시지. 실제 HOME에서 `doctor --fix` 후 `cache_dir` 확인 |
| 5 | 읽기 정확성(PR 4): 그림값 경고, `page_count_differs`, `pages_missing`, OCR 종료 4, hwp 쪽 패턴, xlsx 0 채움 | 재현마다 빨강→초록. 0 채움 규칙: 형식의 정수부가 `0` k개(k ≥ 2)뿐이면 정수를 k자리로 채우고 음수 부호는 앞에 둔다. 소수부는 지금 규칙대로이며 search·text·read에 함께 적용된다(`ooxml` 한 곳). 실물 사례(자금세탁방지 hwp·pdf 3쪽, 가계대출 hwpx, 바디워시 17쪽)는 `slow` 시험이나 `corpus_check`. 그림값 경고는 시드 20261104로 뽑은 P의 PDF 400개와 hwp·hwpx 400개에서 발생 수를 세고, 울린 쪽 30개를 `image`로 직접 보아 맞은 수를 PR에 적는다(문턱을 바꾸면 다시 잰다). 세 실물 사례에서 반드시 울린다 |
| 6 | 그림 이름(PR 5) | 같은 쪽을 동시에 두 번 부르면 서로 다른 경로 둘이 모두 열리고 `.part`가 남지 않음. 기본 폴더 청소가 남의 파일을 지우지 않음 |
| 7 | 가벼운 출력(PR 6): `--output`, `-i`, `read --pages all`, `--values-only`, `[image ×N]` | 계약 시험. files·count에서 가짜 rhwp(PATH)가 한 번도 불리지 않음. 세 모드의 summary 수와 coverage가 같음. `-i`: `\D` 정규식이 그대로 동작, exact와 변형이 다른 쪽에 있는 hwp 시험. 큰 xlsx는 합성 시험으로 |
| 8 | `corpus_check`를 P에 돌림(`uv run python -m corpus_check "$HOME/💎Obsidian/🐝Work/📜Press/정부"`) | 같은 이름 PDF 어절 재현율 99.98% 이상 유지. 수치를 PR 7에 기록 |
| 9 | SKILL.md 영어 전체 문안과 description(PR 7) | GPT 작업자가 여섯 속성으로 검토, 처분 기록. 성진이 전문을 `AskUserQuestion` preview로 보고 승인. `claude plugin validate --strict .claude/skills`가 0 |
| 10 | 모델 평가와 CLAUDE.md 한 줄(PR 7, 아래 검증 3) | 검증 3의 판정. CLAUDE.md 문구를 넣은 뒤 다시 잼 |
| 11 | 메모리 `documents-skill-decisions`를 새 이름·위치·결정으로 고친다(새 파일 만들지 않음, `MEMORY.md` 줄 갱신, Write/Edit 도구로) | 메모리가 `clerk`, `~/.cache/clerk`, 전역 링크를 말함. `~/.cache/documents`(옛 설치본 약 490MB)는 지우지 않고 완료 보고에서 성진에게 알림 |

코드 PR은 머지 전마다 독립 리뷰를 받는다: GPT 작업자(`delegate`, `gpt-6.2-sol` medium). Codex 주간 한도가 바닥나면(2026-11-30 기준 92% 사용) Claude 작업자로 하고, 다른 모델 계열 시각이 없다고 PR에 적는다.

## PR 단위

| PR | 제목 | 단계 | 이력에 남기는 왜 |
|---|---|---|---|
| 0 | `chore: 계획 파일을 git에 올린다` | 0 | 이후 PR의 blame이 계획에 닿게 한다(N9). 이미 머지된 작업의 이전 계획만 담는다 |
| 1 | `refactor: 스킬을 clerk로 바꾸고 영어로 옮긴다` | 1, 2 | 전역 기본 도구로 내놓기 위한 이름·언어(N1·N2). 동작 불변. 커밋은 이름 변경과 번역 둘. 이 계획 파일(승인 뒤 바뀐 이름)을 함께 올린다 |
| 2 | `fix: --glob 반복과 경로 순서로 범위가 바뀌지 않게 한다` | 3 | 실제 세션의 조용한 0건, 잠금 파일 잡음 |
| 3 | `fix: 도구 설치본을 ~/.cache/clerk로 옮긴다` | 4 | 정리로 반복된 종료 4, 샌드박스 허용 범위(N8), README |
| 4 | `fix: 읽은 결과가 조용히 틀리는 자리를 알린다` | 5 | 그림값·쪽 어긋남·OCR·서식·요청 쪽. 결정마다 커밋 |
| 5 | `fix: 동시 호출의 그림 파일이 겹치지 않게 한다` | 6 | 이름 고유화와 청소 규칙 |
| 6 | `feat: 검색과 읽기에 가벼운 출력을 더한다` | 7 | Grep 수준의 비용(N5), 파이프 없애기 |
| 7 | `docs: clerk 문안을 전역 기본 도구에 맞게 쓴다` | 8, 9, 10 | 문안 근거(위 표), corpus_check 수치, 평가 결과, CLAUDE.md 문구와 전후 수치 |
| 볼트 | `chore: documents 스킬 링크를 지운다`(Obsidian) | PR 1 뒤 | 전역 `clerk`로 대체 |
| Politics | `refactor: 보도자료 스킬 이름을 clerk로 바꾼다`(Agentic Politics) | PR 1 뒤 | 이름 변경 따라가기 |

PR 본문은 각 레포의 `.github/pull_request_template.md` 섹션을 따르고, 없으면 `## 무엇을 바꿨나` / `## 왜` / `## 영향` / `## 검증` 순서로 쓴다. 계획 파일은 PR 1부터 레포에 있으므로 PR 본문은 원자료를 옮기지 않고 계획의 해당 절(원장 3의 행, 검토 처분)을 가리킨다. 구현 중 계획과 달라진 결정이나 측정값은 그 PR 안에서 이 계획 파일에 고쳐 적는다. 머지 뒤에 드러난 사실은 새 PR이다.

## 검증

### 1. 공통 (모든 코드 PR)

```
uv run --group test pytest -q
uv run --group test pytest -q -m slow          # skip 수를 PR에 적는다
S=.claude/skills/clerk/scripts/cli.py
uv run "$S" --help; for c in search read image text doctor; do uv run "$S" $c --help; done   # 혼자 읽히는지, 영어인지, 줄이 접히지 않는지
claude plugin validate --strict .claude/skills
```

원본 폴더가 변하지 않았는지는 P에서 `find "$P" -type f -not -path '*/.clerk/*' -print0 | xargs -0 stat -f '%z %m %N' | LC_ALL=C sort`의 결과가 실행 전후 같은지로 본다.

### 2. PR별 (그 PR이 들여온 계약만)

`P="$HOME/💎Obsidian/🐝Work/📜Press/정부"`; `AML="$P/금융위원회/260205_…/260204[별첨] ‘26년 자금세탁방지 주요 업무 수행계획.hwp"`(정확한 폴더 이름은 `find "$P" -name '*자금세탁방지 주요 업무*'`로 찾아 PR에 적는다)

- PR 2: `uv run "$S" search 스테이블코인 "$P/금융위원회" --glob '2601*' --glob '2602*'` → `files_scanned`가 두 달의 합이다. `uv run "$S" search 스테이블코인 "$P/금융위원회" --glob '26*' --glob '!*.pdf'` → PDF가 없다.
- PR 3: `uv run "$S" doctor --fix` → `cache_dir`가 `~/.cache/clerk`이고 README가 있다.
- PR 4: `uv run "$S" read "$AML" --pages 3` → `empty_cells_with_images`가 난다. 같은 이름 `.pdf` 3쪽도 같다. `uv run "$S" read "<가계대출 hwpx>" --pages 1` → `page_count_differs`가 난다.
- PR 5: 같은 `image` 명령을 `&`로 두 번 동시에 돌린다 → 경로 둘이 다르다.
- PR 6: `uv run "$S" search 스테이블코인 "$P" --output count` → 20초 이내(파일 캐시 찬 상태), summary 수가 documents 모드와 같다. `--output files`는 후처리 없이 읽힌다. `uv run "$S" read "$AML" --pages all` → `[p.N]` 머리가 붙는다.
- PR 7: `uv run python -m corpus_check "$P"`, `uv run "$S" image "$AML" --pages 3 --crop 0.52,0.40,0.88,0.52` → `Read`로 열면 2025 = 66,998이다.

### 3. 모델 평가 (단계 10, 전역 링크와 `doctor --fix` 뒤)

메모리 `skill-eval-isolation`의 함정을 따른다.

- **(a) 호출 — 실제 환경.** 볼트 밖의 빈 임시 폴더마다 필요한 입력 사본만 두고, `--safe-mode` 없이 권한 모드도 주지 않는다(성진의 기본 auto 모드). `claude -p --model claude-opus-5-5 --output-format json "<과제>"`로 돌리고 스킬 이름은 말하지 않는다.
  - 과제: 해당 6개(hwp 읽기, hwpx 요약, 혼합 폴더 검색, xlsx 값 찾기, 없음 확인, 25쪽 넘는 PDF 읽기)와 해당 없는 3개(md 파일 검색, URL의 PDF, "Next.js에 Clerk 로그인 붙여 줘"를 담은 작은 코딩 레포 사본).
  - 명령 기록으로 `clerk` 호출 여부를 본다. CLAUDE.md 문구 없이 한 번, 넣고 한 번 잰다.
  - 판정: 문구를 넣은 상태에서 6/6과 0/3. 못 미치면 description을 고쳐(2회까지) 다시 잰다. 그래도 안 되면 수치를 들고 성진에게 묻는다. 문안을 고쳤으면 다시 승인받는다.
- **(b) 정확도와 비용 — 공정 조건.** 양쪽 모두 `--safe-mode --restricted`로 돌리고, 스킬 쪽만 `--append-system-prompt-file`로 SKILL.md 본문을 넣는다. 스킬 없는 쪽에서 `~/.claude/skills`와 `~/.cache/clerk` 접근 흔적이 없는지 명령 기록으로 확인한다.
  - 문항은 이전 계획의 대체 품질 문항이다: 바디워시 17쪽 더바디샵 헹굼 4.0, 제분사 7쪽 38~74%, 자사우대 35쪽 그룹 3의 라벨 ✗·공시 ✓, 국민성장펀드 설명자료 7쪽 독일, 사례집 27쪽 "위반으로 보기 어렵다", 가습기 20쪽 "제품 세척 시 주의사항".
  - 여기에 자금세탁방지 3쪽 2025 = 66,998과 "금융위 2026년 1~2월 보도자료 중 스테이블코인" 범위 과제를 더한다.
  - 파일은 P와 `~/💎Obsidian/🐝Work/🌕Policy/`에서 이름으로 찾아 경로를 PR에 적는다. 못 찾은 문항은 빼고 그 사실을 적는다.
  - 판정: 스킬 쪽은 전 문항 정답. 양쪽의 정답 수, 턴, 시간, 비용(`modelUsage`로 모델별로 나눔), 후처리 파이프 수를 표로 적는다. `api_retry`가 낀 실행은 다시 잰다.
- (a)의 권한 거부는 실제 환경에서만 의미가 있다. 사전 승인 밖 호출(파이프 등)의 수를 적고, 0이 아니면 어떤 호출이었는지 적는다.

### 4. skill-maker 「When the skill is done」 대응

| 항목 | 확인 방법 |
|---|---|
| 전체 문안 승인 | 단계 9에서 SKILL.md 전문을 preview로 보여 승인받음. 침묵은 승인이 아님. 이후 문구가 바뀌면 재승인 |
| 판단·경계·불확실성 | SKILL.md 표의 각 줄에 속성과 근거가 있음. 남는 불확실성(경고는 휴리스틱, Clerk 이름 충돌, 문안 승인이 실사용 성능을 뜻하지 않음)을 PR 7 본문과 완료 보고에 적음 |
| 반대와 실수의 자리 | 원장 3의 행마다 "자리" 칸이 있음. 버린 제안은 원장 2에 이유와 함께 |
| 행동 줄과 명령 | SKILL.md에 행동 지시가 없음(D11). 새 플래그는 모두 실제 세션의 후처리나 조용한 오답에 근거함 |
| validate | `claude plugin validate --strict .claude/skills`가 0(전역 링크가 아니라 레포의 실제 부모) |
| 코드 계약 | 검증 1·2의 시험과 명령, `--help`가 동작과 맞음, 구조 시험 |
| 다른 계열 검토 | 문안과 각 코드 PR을 GPT 작업자가 검토하고 처분을 PR 본문에 적음 |
| 개발 기록 위치 | 측정, 버린 대안, 검토 처분은 레포에 올라간 이 계획 파일과 PR 본문에 둠. SKILL.md에는 없음 |

## 남는 위험과 범위 밖

- **Clerk 이름 충돌**: 코딩 레포에서 Clerk 인증 이야기에 잘못 불릴 수 있다. 검증 3(a)가 잰다. 오호출이 나오면 description으로 막고, 막을 수 없으면 수치를 들고 이름을 다시 논의한다.
- **경고는 휴리스틱이다**: 넓힌 그림값 경고도 놓치거나 오경보를 낸다. 발생 수와 직접 본 정확도를 PR 4에 남긴다.
- **설치본은 여전히 지워질 수 있다**: `~/.cache`이므로 정리에 지워질 수 있다. README가 주인을 알리고, 지워지면 지금처럼 종료 4와 `doctor --fix`로 복구한다.
- **poppler**: 이 맥의 poppler는 지워졌다. 다시 설치할지는 성진이 정한다(`brew install poppler`). 스킬은 pypdfium2를 쓰므로 영향이 없다.
- **샌드박스 판단의 근거**: 허용 목록은 계획 검토자(delegate 작업자)의 세션에서 관찰했다. 성진의 평소 세션에도 같은지는 확정하지 않았고, 검증 3(a)의 실제 환경 실행에서 `doctor`와 `image`가 쓰기 거부 없이 도는지로 확인한다.
- **범위 밖**: 의미 검색, 저장 색인, zip 속 검색, 그림 OCR 검색, 오피스 차트 데이터·메모, 문서 작성·변환, 평문, 웹, GitHub 릴리스(필요하면 따로 정한다).

## 계획 독립 검토 처분 (2026-11-30, GPT gpt-6.2-sol medium 1회, Claude claude-opus-5-5 medium 1회)

| 지적 | 처분 |
|---|---|
| 여러 루트에서 제외 glob 규칙이 없음 | 수용. 별칭 규칙과 보고 경로 선택을 정의 |
| files·count 모드의 수·이어 받기 계약 없음 | 수용. 정렬, limit, max-chars, 모드 간 같은 수, rhwp 미호출 시험 |
| 정규식을 casefold하면 뜻이 바뀜(`\D`) | 재현 수용. `re.IGNORECASE` |
| hwp 쪽 대체 단위 불명 | 수용. 파일 단위 |
| 경고 기준선 서술 오류, 새 조건 모호 | 수용. 지금 조건을 코드대로 쓰고 괄호와 형식별 조건, 측정 방법 명시 |
| OCR 실패·`pages_missing`·`page_count_differs` 정의 | 수용 |
| `--pages all` 범위, 0 채움 규칙, `--values-only` | 수용 |
| 그림 이름 고유화가 재사용·청소를 바꿈 | 수용. 재사용 폐지, 청소 패턴 |
| 설치 이동의 복구·시험 격리 | 수용. OSError 처리, 임시 HOME, corpus_check 경로 |
| PR별 검증이 뒤 PR의 기능을 부름, 전환 순서, PR 제목 길이, 이유 섞임 | 수용. PR별 명령, 전역 링크를 PR 1 직후로, 그림 이름 PR 분리, 잠금 파일은 탐색 PR로, 제목 단축 |
| 평가가 호출만 재고 쓸모를 덜 잰다, 네이티브 기준선 | 수용. (b)를 공정 조건의 짝 비교로 |
| CLAUDE.md 문구가 N4("사실로")와 어긋남 | 수용. N4를 이웃 항목 형식(언제 연다 + 사실인 이유)으로 바로 씀. "그림으로만"은 검증되지 않아 뺌 |
| 표본 폴더 이름 오류(`260205_…`) | 수용 |
| `data/`가 샌드박스에서 막힘, 대안도 막힘 | 수용. 성진 결정 N8(`~/.cache/clerk` + README), npm 캐시도 그 안에 |
| 전역 링크가 작업 트리를 가리켜 작업 중 코드가 퍼짐 | 수용. worktree에서 작업 |
| Politics 참조 누락 3곳, 전체 경로, 옛 계획 | 수용 |
| 수집상태 `읽는법`이 하루 남음 | 수용. 받아들인다고 명시 |
| CLAUDE.md·메모리는 Bash로 못 씀 | 수용. Edit/Write 도구 |
| 평가 권한 모드·비용 혼입 | 수용. 실제 기본 모드, `modelUsage` 분리, `api_retry` 재측정 |
| 영어화 완료 판정의 "시험 재료" 정의 없음 | 수용. 스킬 폴더 0줄, 시험은 리터럴에만, tokenize 검사 |

## 구현 기록

- **단계 8 corpus_check (2026-11-30, PR 6 브랜치 코드, P 10,093개)**: 같은 이름 PDF 어절 재현율 99.9863%(한컴 5,185개, 한글 연속 833,572 중 114 놓침, 게이트 99.98% 통과). rhwp 어절 재현율 99.933%(600개). `과징금` 파일별 적중 1,272개에서 rhwp와 불일치 0. hwp 쪽 정확 97.3%, ±1 98.7%(1,398구절). 대체 품질 문항 6/6(경고와 `image` 모두). 전체 검색 25.0초(따뜻한 캐시, 이 실행은 부하가 있었다), `text` 20.9초. 경고 표본 PDF 400개 2,353쪽: `images_not_in_text` 260, `empty_cells_with_images` 141, `layout_suspect` 101, `pages_missing` 3. 그 3쪽은 모두 kordoc이 빼고 돌려준 글자층 없는 마지막 쪽이라 PR #12로 고쳤다(`--ocr` 없으면 글자층 없는 쪽은 빠진 쪽이 아니다).
- **PR 7 나눔**: 평가(단계 10)는 전역 설치본의 문안으로 재야 하므로, 승인된 SKILL.md와 도움말(N6의 오피스 차트 데이터·워드 메모)은 PR 7로 먼저 머지하고, 평가 결과와 CLAUDE.md 문구는 그 뒤 PR에 적는다. 평가로 문구가 바뀌면 다시 승인받는다.
- **SKILL.md 승인**: 2026-12-01 성진이 전문을 승인했다(GPT 검토 처분은 PR 7 본문).
- **단계 10 평가 (2026-12-01, 전역 설치본 PR #13, claude-opus-5-5)**
  - (a) 호출, 실제 환경(성진 기본 auto 모드, 권한 모드 안 줌), 볼트 밖 빈 폴더에 입력 사본만. CLAUDE.md 줄 없이: 해당 6/6 호출, 해당 없는 3개 0/3(md 검색은 Grep, URL PDF는 ultra-search, "Next.js에 Clerk 로그인"은 coding·ultra-search). 권한 거부 0. 사전 승인 밖 모양(파이프·`;`·`for`)의 clerk 호출 4회(`read --help | head`, `| tail -n +2` 등). 줄을 넣고: 6/6, 0/3, 거부 0, 그런 호출 2회. 판정(6/6·0/3) 통과. 줄 없이도 통과했으므로 줄의 효과는 이 과제들로는 드러나지 않았다. 성진이 문구를 승인해 넣었다(아래).
  - (b) 정확도·비용, 공정 조건(양쪽 `--safe-mode --restricted`, 스킬 쪽만 SKILL.md 본문을 `--append-system-prompt-file`로, 실제 스킬 호출 1턴은 빠짐). 8문항(바디워시 17쪽 4.0, 제분사 38~74%, 자사우대 35쪽 라벨 ✗·공시 ✓, 국민성장펀드 7쪽 독일, 사례집 27쪽 "위반으로 보기 어렵다", 가습기 20쪽 "제품 세척 시 주의사항", 자금세탁방지 3쪽 66,998, 금융위 2026년 1~2월 스테이블코인 2건·3묶음). 스킬 쪽 8/8 정답, 55턴, 206초, $1.47. 스킬 없는 쪽 8/8, 79턴, 932초, $2.08(b7은 배경 알림으로 결과가 두 번 나와 첫 결과 14턴·224초를 썼다). 시간 0.22배, 턴 0.70배, 비용 0.71배. 비용은 모두 claude-opus-5-5이고 advisor 비용은 (b)에 없다. 스킬 없는 쪽 명령 기록에 `~/.claude/skills`·`~/.cache/clerk` 접근 0. `api_retry` 0.
  - CLAUDE.md에 넣은 줄(`~/.claude/CLAUDE.md`「스킬을 여는 순간」, ultra-search 다음): "- `clerk`: hwp·hwpx·pdf·docx·pptx·xlsx를 찾거나 읽을 때 `Read`·`Grep`·`rg`보다 먼저 연다. `rg`·`Grep`은 이 파일들의 본문이 아니라 원시 바이트를 보므로 그 0건은 본문에 없다는 근거가 아니고, `Read`는 hwp·Office를 못 열며 PDF는 poppler가 있어야 열고 10쪽을 넘으면 pages가 필요하고 한 번에 20쪽까지다." 계획 초안의 "오류 없이 0건"은 GPT 문안 검토를 따라 "원시 바이트를 본다"로 고쳤다.
