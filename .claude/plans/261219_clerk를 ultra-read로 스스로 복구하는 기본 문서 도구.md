# clerk를 ultra-read로: 스스로 복구하는 기본 문서 도구

작성 2026-12-19. 다음 세션이 이 파일만 보고 구현한다. 앞선 설계와 측정은 `.claude/plans/261130_documents를 clerk로 영어화·결함 수정·전역 기본 도구화.md`(이하 "이전 계획")에 있고, 여기에는 바뀌는 것만 적는다. 레포가 PUBLIC이므로 개인 문서 이름과 세션 원문은 적지 않았다.

## Context

성진은 자기가 만든 `clerk` 스킬이 skill-maker의 틀을 제대로 따랐는지, 더 나아질 수 있는지, 이름이 맞는지 물었다. 12월 1일 전역 설치 뒤의 실제 호출 33건(세션 10개)을 보니 뼈대는 틀에 맞았지만, 기본 도구로서 믿을 수 없는 자리가 있었다. PDF·docx·pptx를 읽는 도구(kordoc)가 사라진 채 2주 넘게 고장 나 있었고 아무도 성진에게 알리지 않았다. SKILL.md에는 틀린 사실이 있었고, 모델이 자주 잘라 읽는 도움말은 옵션이 맨 뒤에 있었다.

목표는 성진이 확인한 대로 **믿고 쓰는 전역 기본 도구**다: 항상 작동하고, 설명이 사실이고, 못 본 것은 못 봤다고 안다. 새 기능은 넣지 않는다. 성공 기준은 결과의 품질이다.

## 원장 1: 성진의 결정 (2026-12-19)

| # | 결정 |
|---|---|
| U1 | 목적은 위와 같고, 신뢰를 새 기능보다 앞에 둔다 |
| U2 | 도구 설치본을 스킬의 `data/`에 둔다. 이전 계획 N8(`~/.cache/clerk`)을 뒤집는다 |
| U3 | 이름은 `ultra-read`다. 웹은 `ultra-search`, 내 컴퓨터의 문서는 `ultra-read`로 짝을 이룬다. 이전 N2를 뒤집는다. 버린 후보: `docreader`(성진: 합성어다), `reader`·`librarian`·`archivist`(세 모델의 추천) |
| U4 | PDF에서 `Read`와 이 스킬의 차이를 사실로만 적고 선택은 모델에 맡긴다. 이전 N3의 "PDF 글 읽기는 스킬이 맡는다"를 푼다 |
| U5 | 도움말에서 옵션을 앞에 두고 긴 설명을 줄이며, `--help`와 겹치는 SKILL.md 문장을 정리한다 |
| U6 | 도구가 없거나 망가졌으면 `read`가 스스로 설치한다. 못 하면 원인과 지금 되는 길을 말하고 종료 4다 |
| U7 | 검색이 연 파일이 0개일 때의 안내, 검색어 순서 실수의 안내를 넣는다 |
| U8 | **넣지 않기로 한 것**: 내려받은 PDF에도 열리도록 description을 고치는 일, `--output files`에 쪽 번호를 넣는 일 |

이전 계획의 결정 중 위에서 뒤집지 않은 것(N1 영어, N4~N6, N9와 거기 적힌 D 항목들)은 유지한다.

## 원장 2: 내 판단 (바꾸려면 승인 때 말한다)

- **자동 설치는 rhwp에도 적용한다.** U6의 질문은 kordoc으로 물었지만, hwp 쪽 읽기와 쪽 그림도 rhwp(27MB, 해시 확인)가 없으면 똑같이 종료 4다. `search`는 설치하지 않는다: 없어도 쪽 번호만 비고 `notes`가 이미 알린다.
- **자동 설치의 제한 시간은 90초다.** Bash 도구의 기본 제한이 120초라, 그보다 길면 설명 없이 끊긴다. 넘기면 종료 4로 `doctor --fix`(900초)를 권한다.
- **설치 점검은 작은 PDF를 실제로 읽는 것이다.** 패키지 138개를 하나씩 빼 본 결과 시작 응답(`ready`)은 고장 14건 중 13건만 잡았다(`pdfjs-dist`를 놓침).
- **SKILL.md에서 명령 하나의 동작은 모두 뺀다.** 성진이 skill-maker의 틀을 철저히 지키라고 했다. 토론에서는 숨김 파일, 종료 4, 같은 이름 파일 문장을 남기자는 의견이 있었지만 「SKILL.md와 CLI의 경계」에 따라 도움말과 오류 문구로 보낸다. 문장을 하나씩 빼 본 시험은 없다.
- **자동 설치 비용은 SKILL.md에 적지 않는다.** 경계 검토의 두 모델은 호출 전에 알아야 할 비용이라고 했지만, 한 번뿐이고 6초 안팎이며 알아도 모델이 다르게 행동할 것이 없다. `read`·`image` 도움말과 stderr가 말한다.
- **테스트 격리는 환경 변수 `ULTRA_READ_DATA_DIR`로 한다.** 버린 대안: `scripts/`를 임시 폴더에 복사(제품에 시험용 설정이 안 남지만 시험마다 복사와 컴파일이 든다). 도움말에는 적지 않고 코드 주석으로만 남긴다.
- **worktree는 자기 `data/`를 갖는다.** 주 트리의 것을 대신 쓰는 안은 버렸다: 스킬이 git 구조를 알아야 하고, 주 트리가 바뀌면 worktree의 결과도 바뀐다.
- **버린 제안**: 가벼운 읽기로 대신하기(종료 0으로 표 구조 없는 글을 주면 고장이 숨는다), 숨김 항목 수를 `coverage`에 넣기(거의 항상 0이 아니라 무시된다), hwp 통째 읽기에 그림값 경고 넣기(표본 정밀도 1/10), onnxruntime(294MB) 빼기(OCR이 깨질 수 있다), 읽는 쪽 잠금과 롤백(과하다).

## 원장 3: 실측한 사실 (2026-12-19, Claude Code 2.1.353)

| 항목 | 값 | 자리 |
|---|---|---|
| 설치본 유실 | `~/.cache/clerk`가 없음. CleanMyMac 실행(12/3 15:03, 12/17 19:57) 뒤 `~/.cache`(12/3 16:42)와 uv 캐시(12/17 21:00)가 새로 생김. 삭제 기록은 없어 원인은 **추정** | PR 2 |
| 고장이 넘어감 | 종료 4를 만난 2개 세션(4회) 모두 `doctor --fix`를 실행하지 않음 | PR 2 |
| N8의 근거 | 성진의 사용자 설정에 `sandbox`가 없음. 샌드박스 안의 `delegate` 작업자는 스킬 폴더에 못 쓰고 `~/.cache`에는 쓴다 | PR 2 |
| 거짓 정상 | 맞는 버전의 `package.json`과 빈 `cli.js`만 두면 `doctor --fix`가 `ok: true`, `fixed: []`, 종료 0이고 `read`는 종료 4(GPT·Claude 작업자가 각각, 내가 다시 재현) | PR 2 |
| 설치 비용 | kordoc 6.3초(1회), 461MB, 파일 5,365개, npm 캐시 203MB. 안에 `SKILL.md`·`.claude` 없음 | PR 2 |
| 위치의 부작용 | `data/`가 있어도 `claude plugin validate --strict` 0.65초로 통과, 세션 시작 0.12초로 같음. 임시 폴더에 설치하고 이름을 바꿔도 정상으로 읽음. 지금 `.gitignore`는 `data/`를 막지 않음 | PR 2 |
| 실행 중 교체 | 작은 node 예제에서 폴더를 바꿔 넣으면 계속 돌고, 지우기만 하면 `ERR_MODULE_NOT_FOUND`(Claude 작업자) | PR 2 |
| kordoc 없이 되는 것 | `text`(pdf·docx·pptx), `image --pages`(pdf), `read --pages all`(hwp, rhwp만 필요) | PR 2 오류 문구 |
| 도움말 | 옵션 시작 줄: search 53/66, read 48/55, image 28/32, text 30/32, doctor 15/17. 실제 세션이 `head -30`·`head -40`으로 자주 자름 | PR 3 |
| 검색어 순서 | `search PATH word word` → `no such path: word`, 종료 2(실제 세션 1건) | PR 4 |
| 숨김 폴더 | 문서가 숨김 폴더에만 있으면 `files_scanned: 0`, 빈 `coverage`, 빈 `notes` | PR 4 |
| Read의 PDF | poppler 없이 2쪽·12쪽 PDF를 통째로 열고 쪽마다 글과 그림을 줌. `pages` 범위는 `pdftoppm`이 없으면 실패. 통째 읽기의 상한은 재지 않음 | PR 5, CLAUDE.md |
| 파이프 | 실제 호출 33건 중 20건이 파이프·리다이렉트, 권한 거부 0 | PR 5(경고 문장 삭제) |
| 이름과 호출 | 같은 설명에 이름만 바꾼 시험(프로젝트 설정만, 이웃 스킬 `coding`·`ultra-search`): 문서 요청에 `ultra-read` 9/9, `reader` 9/9, `clerk`·`archivist`·`librarian` 각 3/3. md·코드·csv·URL에는 모두 0회(`ultra-read` 0/15) | U3 |
| 스킬의 이득 | 이전 공정 비교에서 양쪽 8/8 정답, 시간 0.22배, 비용 0.71배 | 유지 근거 |

## 설계

### 트리 (skill-maker 「Code the skill bundles」)

```
.claude/skills/ultra-read/
├── SKILL.md
├── data/                     # git이 무시한다. 첫 필요 때 또는 doctor --fix가 만든다
│   ├── kordoc/               # npm 설치본
│   ├── bin/rhwp
│   ├── ocr-models/           # kordoc이 첫 --ocr 때 받는다(약 18MB)
│   └── .lock                 # 설치 잠금
└── scripts/
    ├── cli.py
    └── ultra_read/           # 유일한 패키지
        ├── hancom/ pdf/ ooxml/ rhwp/ kordoc/
        ├── extract.py scan.py search.py reading.py images.py health.py normalize.py
        └── toolbox.py        # 새 공용 도우미: data 위치, 설치 잠금, 바꿔 넣기
tests/  corpus_check/  pyproject.toml
```

`tests/test_structure.py`의 `UNITS`에 `toolbox`를 더하고, `ALLOWED`에 `"toolbox": set()`과 `kordoc`·`rhwp`·`health`·`reading`·`images` → `toolbox` 간선을 더한다(뒤의 둘은 복구 명령의 절대 경로와 마감 시각을 얻으려고 쓴다). 시스템 유닛끼리는 여전히 서로 import하지 않는다. `.gitignore`에 `.claude/skills/*/data/`와 `.ultra-read/`를 더한다(`.clerk/`는 옛 흔적으로 남긴다).

### SKILL.md와 CLI의 경계 (모든 PR의 기준)

skill-maker 「Interface over document」를 이 스킬에 적용한 것이다. 문장을 더하거나 옮길 때 이 표로 자리를 정하고, 같은 사실을 두 자리에 적지 않는다.

| 자리 | 맡는 것 | 이 스킬에서 |
|---|---|---|
| SKILL.md | 어떤 도구 하나도 말할 수 없는 것: 도구끼리의 차이와 각자 믿을 수 없어지는 자리, 이 영역의 결과가 감추는 것, 부르기 전에 계획을 바꾸는 비용 | `rg`·`Read`·이 스킬의 차이, 그림 속 글자, 빈 칸이 된 그림값, 엔진마다 다른 쪽 번호 |
| `<command> --help` | 그 명령의 인자, 출력 필드와 뜻, 무엇을 건너뛰는지, 경고의 뜻과 한계, 종료 코드. 혼자 읽혀야 한다 | 숨김 파일 건너뜀, 같은 이름 파일 묶기, 경고의 한계, hwp 통째 읽기는 점검하지 않음, OCR과 자동 설치의 비용 |
| 출력과 오류 문구 | 그 순간에만 뜻이 있는 사실과 다음 행동 | 대상 0개 안내, 검색어 순서, 도구가 없을 때의 원인·영향·복구 명령·지금 되는 길 |
| `cli.py` | 파서, 도움말, 분기, 종료 코드. 선택·재시도·안내 판단은 넣지 않는다 | 자동 설치는 `reading`·`images`, 검색 안내는 `search`가 정한다 |
| 계획·PR | 출처, 측정, 버린 대안 | 이 파일 |

### 설치와 복구 (PR 2)

- **`toolbox`**
  - `data_dir()`은 `ULTRA_READ_DATA_DIR`가 있으면 그것, 없으면 스킬 폴더의 `data/`(`Path(__file__).resolve()` 기준)다.
  - `install_lock(deadline)`은 `data/.lock`에 `fcntl.flock`을 비차단으로 걸고 마감까지 되풀이한다. 잠금 파일 디스크립터를 npm 자식에게 `pass_fds`로 물려준다. npm은 새 세션으로 떠서 부모가 죽어도 살아남는데, 이렇게 하면 npm이 끝날 때까지 잠금이 유지된다(실험으로 확인: 물려주지 않으면 자식이 도는 동안 잠금이 풀린다).
  - `swap(staged, target)`은 옛 것을 `.old-<무작위>`로 바꾸고, 새 것을 제자리로 옮기고, 옛 것을 지운다. 두 번째 이름 바꾸기가 실패하면 옛 것을 되돌린다. 읽는 쪽과는 동기화하지 않는다(원장 3 "실행 중 교체").
- **`kordoc.healthy(root, deadline)`**: `root`의 버전이 맞고, 코드에 든 작은 글자 PDF(Helvetica 한 줄, 554바이트짜리로 확인함)를 임시 폴더에 써서 그 `root`의 워커로 읽은 결과에 **넣어 둔 글이 들어 있으면** 참이다. `root`를 받으므로 스테이징도 점검한다. 평소 `read`마다 하지 않고 `doctor`와 `ensure`에서만 한다. rhwp는 해시를 확인하고 받는 단일 실행 파일이라 지금처럼 `--version`이 맞으면 정상으로 본다.
- **`kordoc.ensure(deadline)`**: node가 없으면 설치하지 않고 바로 그 원인을 낸다 → 잠금을 잡는다 → 다시 점검해 정상이면 끝낸다(그 사이 다른 프로세스가 고친 경우) → 제자리가 비었고 점검이 정상인 `.old-*`가 있으면 되돌린다 → 남은 `.staging-*`·`.old-*`를 지운다 → `data/.staging-<무작위>`에 설치한다 → 점검한다 → `swap`한다. npm 캐시는 스테이징 옆의 임시 폴더로 주고 성공하든 실패하든 지운다. `data/`를 만들거나 잠금 파일을 여는 데서 나는 `OSError`는 "쓰기 불가" 원인이 된다. **`rhwp.ensure(deadline)`**는 같은 잠금 아래에서 지금의 해시 확인과 원자적 교체를 쓴다.
- **마감 하나**: `read`·`image` 한 번에 자동 복구용 마감 90초를 하나 만들어 잠금 대기, 점검, kordoc과 rhwp 설치가 함께 쓴다. `rhwp._download`는 소켓 제한만 있어 전체 시간을 못 막으므로, 덩어리마다 마감을 확인하게 고친다. `doctor --fix`의 마감은 900초다.
- **부르는 조건**: `kordoc.ToolError`에 닫힌 `reason`(`no_node`, `not_installed`, `bad_answer`, `timeout`, `install_failed`)을 두고, 복구와 `ToolUnavailable` 변환을 `reading._kordoc_parse` 한 곳에 모은다(종료 코드로 바꾸는 일은 지금처럼 `cli.py`가 한다). 지금 `MISSING_DEPENDENCY`는 PDF에서만 도구 문제로 다뤄지고 다른 형식에서는 손상된 문서(종료 3)가 되므로, 이것도 그 한 곳에서 모든 형식에 같게 다룬다. 워커 답의 모양이 틀려 나는 `KeyError`·`TypeError`도 `bad_answer`로 바꾼다. `not_installed`·`bad_answer`·`MISSING_DEPENDENCY`이면 `ensure`를 한 번 부르고, 설치했든 이미 정상이었든 원래 일을 한 번만 다시 한다. 그래도 실패하면 원래 오류를 낸다. `timeout`과 문서 파싱 실패는 설치를 부르지 않는다.
- **rhwp를 부르는 조건**: `read`와 `image`에서 `find()`가 `None`일 때다. hwp 통째 읽기에서 rhwp 설치가 실패하면 지금처럼 `page_count_unavailable` 경고로 남기고 종료 0이다.
- **OCR 모델**: kordoc을 부를 때 `KORDOC_MODEL_CACHE`를 `data/ocr-models`로 준다(kordoc 4.24.43 소스에서 확인, 실제 `--ocr`로는 미확인). 지금 자리인 `~/.cache/kordoc/models`도 청소로 지워지기 때문이다.
- **표시**: 설치를 시작할 때 stderr에 한 줄: 무엇을, 어디에, 얼마나(약 461MB 또는 27MB), 한 번만. stdout은 변하지 않는다.
- **종료 4 문구는 두 갈래다.**
  - 도구를 설치할 수 없을 때: ① 원인(node 없음 / 네트워크 / 쓰기 불가 / 제한 시간). node가 없으면 "Install Node.js"라고 하고 `doctor --fix`를 권하지 않는다. ② 고칠 때까지 모든 세션에서 이 읽기가 실패하며 사용자는 듣지 않으면 모른다는 사실. ③ 복구 명령 `uv run "<…>/scripts/cli.py" doctor --fix`. 경로는 부른 그대로(`sys.argv[0]`)다. `resolve()`한 경로는 전역 링크 경로와 글자가 달라 사전 승인에 맞지 않는다. ④ 지금 되는 길: kordoc이 없으면 pdf는 `text`와 `image --pages`, docx·pptx는 `text`, hwp·hwpx는 `read --pages all`(rhwp가 있을 때)과 `text`. rhwp가 없으면 hwp·hwpx는 `--pages` 없는 `read`와 `text`. HWP 3.x·hml·xls는 없다고 말한다.
  - 도구는 정상인데 이 파일에서 실패했거나 시간이 넘었거나 OCR이 돌지 못했을 때: 이 파일(또는 OCR)의 문제라고 말하고 `doctor --fix`를 권하지 않는다.
  - npm 오류는 앞부분과 끝부분을 함께 남긴다(지금은 끝 300자라 원인이 잘린다).
- **`doctor`**: kordoc의 `ok`는 `healthy()`의 결과다. `rhwp`·`node`·`kordoc` 모두에 `problem`을 항상 두고, 정상이면 `null`이다. `cache_dir`를 `data_dir`로 바꾼다. `README.txt`는 없앤다(주인 모를 캐시 폴더를 설명하려던 것이었다). `--fix` 뒤의 마지막 점검이 실패하면 종료 4다.

### 명령 표면

명령은 `search`·`read`·`image`·`text`·`doctor` 그대로이고 인자도 바뀌지 않는다. 종료 코드: 0 정상, 2 인자 오류, 3 대상 파일을 못 읽음, 4 필요한 도구를 설치할 수 없거나 도구가 실패함, 130 중단. stdout은 결과만, stderr는 진행과 진단이다. 바뀌는 출력은 셋이다.

- `doctor`: `{"data_dir", "rhwp": {"path","version","ok","problem"}, "node": {…}, "kordoc": {…}, "ocr_models": {"ready"}, "fixed"}`
- `search`: `files_scanned`가 0이면 `summary.notes`에 한 줄: `no target file was in scope, so 0 hits says nothing about the words. Hidden files and folders inside a PATH are skipped; give one as a PATH to search it`. 세 `--output` 모드 모두에 나온다.
- `search`의 없는 경로 오류: `error: no such path: X. search takes one QUERY first, then PATHs. Quote a phrase; use --and for words that must all appear, or --regex 'a|b' for any of them`. 종료 2는 그대로다. 이 문구는 `search` 유닛이 `scan.MissingPath`를 받아 `UsageError`로 만든다. `text`도 같은 예외를 내므로 `cli.py`에서 명령을 갈라 붙이지 않는다.

### 도움말 (PR 3)

argparse의 `description`에는 하는 일 한 줄과 결과를 읽을 때 가장 먼저 알아야 할 것 한두 줄만 두고, 나머지는 `epilog`로 옮긴다. 순서는 사용법 → 한 줄 설명 → 인자·옵션 → 출력 → 경고 → 종료 코드다. 문단은 한 줄로 쓰고 폭에 맞춰 접지 않는 지금의 formatter를 유지한다.

- `description`에 남길 것. search: `0 hits counts only for the text this run could see: check coverage, and note that hidden files and folders are skipped without being listed`. read: `No warning does not mean nothing was lost, and an hwp or hwpx read whole is not checked for lost values at all; --pages is`. image: 쪽을 그리는 형식과 내장 그림만 꺼내는 형식의 구분. text: 레코드 모양 `path<TAB>unit<TAB>text`.
- 줄일 것: 같은 명령 안에서 두 번 이상 나오는 사실(글자만 본다, 쪽 기준의 설명), 여러 경로와 심볼릭 링크의 별칭 규칙(한 문장으로: 한 파일은 한 번만 읽고 PATH 순서는 결과를 바꾸지 않는다), 옛 위치 `~/.cache/documents`와 README 이야기, `text`의 파이프 권한 경고(실제 거부 0회).
- 줄이면 안 되는 것: 출력 필드의 이름과 뜻, 매칭 단위, NFKC 접기, 경고 코드마다의 뜻과 한계, 종료 코드, `--glob` 규칙. 명령마다 혼자 읽혀야 한다.
- doctor 도움말은 `data_dir`, 자동 설치, 크기, 점검 방식을 말한다. read·image 도움말은 첫 필요 때 도구를 설치한다는 사실과 크기를 말한다.

### SKILL.md 전문 (PR 5, 이 계획의 승인이 문안의 승인이다)

frontmatter는 `name: ultra-read`, `allowed-tools: Bash(uv run "${CLAUDE_SKILL_DIR}/scripts/cli.py" *), Read(./.ultra-read/**)`이고 `description`은 지금 글을 그대로 둔다(U8). 본문:

````markdown
# ultra-read

Run `uv run "${CLAUDE_SKILL_DIR}/scripts/cli.py" <command> …` written out as it is, because the pre-approval matches the command text. `--help` lists the commands, and `<command> --help` is each one's contract.

`rg` and Grep see these files' raw bytes, not their text, so their 0 hits are no evidence the words are absent. Read cannot open hwp or Office files.

Read does open a PDF, and gives each page's text together with its picture, so charts, pasted tables and layout are visible at once, at the cost of a picture per page; a `pages` range fails when poppler is not installed. `read` here gives a PDF's text without the pictures, which costs far less on a long file, and `image` draws only the pages asked for.

## What the text does not show

- Words that exist only inside images (scans without a text layer, charts and tables pasted as pictures) are never found by search, even when it reports nothing unread.
- A table can come out with empty cells where the values are pictures while still looking complete, and a two-column page or a spread can be read as a table, cutting sentences across rows. A picture of the page shows both.
- Office text leaves out the numbers plotted in charts, Word comments and slide layout, and Office pages cannot be drawn here.
- hwp and hwpx page numbers come from a layout engine and PDF page numbers from file order, so the same passage can carry different numbers in an hwp and its PDF twin, whose contents can differ too, and either number can differ from the printed label.
````

| 문장 | 자리를 얻은 속성 | 근거 |
|---|---|---|
| 호출 모양 | Interface over document. 사전 승인이 글자와 맞는다는 것은 어느 도움말도 호출 전에 말하지 못한다 | 이전 계획. 파이프 경고는 거부 0회라 뺀다 |
| `rg` 0건, `Read`의 한계 | Principle over rail | 이전 대조 |
| PDF에서 `Read`와의 차이 | Interface over document(선택지의 차이와 각자의 한계), Colleague over autopilot(선택은 모델) | 원장 3 "Read의 PDF"(지금 문장은 틀림), U4 |
| 그림 속 글자, 빈 칸·다단 | Colleague over autopilot(결과가 감추는 것). 여러 명령과 `Read`에 걸친다 | 이전 대조 |
| Office, 쪽 번호 | 같음, Dense | 이전 계획의 근거 |

SKILL.md에서 뺀 것과 간 곳: 종료 4의 뜻(오류 문구), 경고가 휴리스틱이라는 말과 hwp 통째 읽기(`read --help` 첫머리), 숨김 파일(`search --help` 첫머리), 같은 이름 파일 묶기(`search --help`), OCR 비용(`read --help`의 `--ocr`, 이미 있다), 지원 형식과 명령 이름 나열(description과 `--help`).

### 전역 CLAUDE.md 한 줄

`~/.claude/CLAUDE.md`「스킬을 여는 순간」의 `clerk` 줄을 아래로 바꾼다. Edit 도구로 한다.

```
- `ultra-read`: 내 컴퓨터의 hwp·hwpx·pdf·docx·pptx·xlsx를 찾거나 읽을 때 `Read`·`Grep`·`rg`보다 먼저 연다. `rg`·`Grep`은 이 파일들의 본문이 아니라 원시 바이트를 보므로 그 0건은 본문에 없다는 근거가 아니고, `Read`는 hwp·Office를 못 연다. PDF는 `Read`로 통째로 열면 글과 쪽 그림이 함께 보이고(`pages` 범위는 poppler가 있어야 한다) 이 스킬은 검색·표·쪽 지정에 강하니, 일에 맞는 쪽을 고른다.
```

## 구현 단계와 PR

시작할 때 `TaskCreate`로 단계마다 트래커를 열고 완료 판정을 적는다. 코드를 쓰기 전에 `coding` 스킬을 연다. 전역 링크가 메인 트리를 가리키므로 작업은 새 worktree에서 하고, 메인 트리는 `main`에 둔 채 머지마다 `git pull`만 한다. worktree 격리 세션은 메인 체크아웃의 git을 거부하므로 `ExitWorktree`(keep) → pull → `EnterWorktree`로 다녀온다.

| PR | 제목 | 내용 | 완료 판정 |
|---|---|---|---|
| 1 | `refactor: 스킬 이름을 ultra-read로 바꾼다` | `git mv`로 폴더와 패키지(`ultra_read`), `prog`, 그림 폴더 `.ultra-read/`, User-Agent와 임시 폴더 접두사, `pyproject.toml`, 테스트, `corpus_check`. 설치 위치 `~/.cache/clerk`는 PR 2까지 그대로 둔다. 이 계획 파일을 함께 올린다 | `git grep -nw clerk -- . ':!.claude/plans'`가 `.gitignore`의 `.clerk/`와 설치 위치 문자열만 낸다. 시험 통과 |
| 2 | `fix: 문서 도구를 data/에 두고 스스로 복구한다` | 위 「설치와 복구」와, 그 때문에 사실이 바뀌는 `--help` 문장(위치, 자동 설치, 크기, `data_dir`, `problem`, 종료 4)과 그 시험. 커밋은 위치 이동, 점검, 자동 설치, 오류 문구로 나눈다 | 아래 「검증」 2 |
| 3 | `docs: 도움말에서 옵션을 앞에 둔다` | 위 「도움말」 | 다섯 명령 모두 `--help`의 첫 30줄에 모든 옵션이 있고, "줄이면 안 되는 것"이 남아 있음 |
| 4 | `fix: 대상 0개와 검색어 순서 실수를 알린다` | 위 「명령 표면」의 두 문구 | 재현 시험이 빨강에서 초록으로 |
| 5 | `docs: SKILL.md의 Read 설명을 사실로 고친다` | 위 SKILL.md 본문, 평가 결과. PR 1 때 바꾼 CLAUDE.md 문구를 본문에 기록한다 | 아래 「검증」 3·4 |
| Politics | `refactor: 문서 스킬 이름을 ultra-read로 바꾼다` | Agentic Politics 레포에서 `git grep -nw clerk -- . ':!.claude/plans'`가 내는 모든 곳(README, `.claude/skills/politics/`, `collector/`, `contrast/seeds.md`, 테스트 4개). 02:30 야간 실행 중에는 머지하지 않는다 | 같은 grep이 0건, 그 레포의 시험 통과 |

**PR 1 머지 직후, 같은 자리에서:** 메인 트리 `git pull` → 남은 빈 폴더 `.claude/skills/clerk`(`__pycache__`뿐인지 확인)를 지움 → `ln -s /Users/seongjin/Coding/docs-find/.claude/skills/ultra-read ~/.claude/skills/ultra-read` → 끊긴 링크 `~/.claude/skills/clerk`를 지움 → CLAUDE.md 줄 교체(여기서 한 번만 한다) → Politics PR. 이 사이 열려 있던 세션은 옛 경로를 잃으므로, 다른 작업이 돌고 있지 않을 때 한다. kordoc은 지금도 없으므로 PR 2 전까지 PDF·docx·pptx `read`가 안 되는 것은 전과 같다. PR 2를 바로 이어서 한다.

**PR 2 머지 직후:** 메인 트리에서 `doctor --fix`를 한 번 돌리고, 전역 링크 경로로 `read tests/fixtures/two_pages_real.pdf`가 성공하는지 본다. 샌드박스 안의 작업자는 설치할 수 없어서, 미리 깔려 있어야 쓴다.

끝에 메모리 `documents-skill-decisions`를 새 이름, `data/`, 자동 설치로 고친다(새 파일을 만들지 않고 `MEMORY.md` 줄도 고친다).

### 테스트에서 주의할 것

- 지금 격리는 `HOME`뿐이다. `tests/conftest.py`의 `cli` fixture 한 곳에서 `ULTRA_READ_DATA_DIR`를 임시 폴더로 준다. `fake_kordoc`, `test_doctor_cli.py`, `test_real_tools.py`, `test_read_cli.py:523` 부근, `corpus_check/__main__.py:122`(`doctor` 출력의 `rhwp.path`를 쓰게 한다)를 함께 고친다.
- `cli` fixture를 거치지 않고 직접 실행하는 곳도 같은 환경을 받아야 한다: `test_read_cli.py:523` 부근, `test_search_cli.py:574`·`587` 부근, `test_real_tools.py`의 `real()`. 설치나 손상을 시험하는 slow 시험은 반드시 `tmp_path`의 `data/`를 쓴다. 한 곳이라도 빠지면 시험이 진짜 설치본을 지운다.
- **빠른 시험이 진짜로 내려받을 수 있다.** `node_path`로 PATH에 들어가는 폴더에 npm도 있고, rhwp 없이 도는 시험은 GitHub에서 27MB를 받으려 한다. 빠른 시험의 기본 환경에 `http_proxy`와 `https_proxy`를 `http://127.0.0.1:9`로 주면 npm과 urllib이 모두 바로 실패한다(확인함). 설치를 시험하는 곳은 `fake_npm`을 쓴다.
- `FAKE_KORDOC`은 점검용 PDF에도 답해야 하고, `FAKE_NPM`은 빈 `cli.js`가 아니라 도는 가짜를 놓아야 한다.

코드 PR은 머지 전에 GPT 작업자(`delegate`, `gpt-6.2-sol` medium)의 독립 리뷰를 받고 처분을 PR 본문에 적는다.

## 검증

### 1. 공통

```
uv run --group test pytest -q
uv run --group test pytest -q -m slow      # skip 수를 PR에 적는다
claude plugin validate --strict .claude/skills
```

### 2. 설치와 복구 (PR 2)

시험으로 남길 것: 빈 `data/`에서 첫 `read`가 성공한다. 맞는 버전의 `package.json`과 빈 `cli.js`만 있을 때 `doctor`가 `ok: false`이고 `read`가 복구한다. `pdfjs-dist`만 지웠을 때도 그렇다(slow). 동시에 부른 `read` 4개가 모두 성공하고 설치는 한 번이다. npm이 도는 동안 부모를 죽이면 다음 호출이 npm이 끝나기를 기다렸다가 성공하고 `.staging-*`가 남지 않는다. `swap`의 두 이름 바꾸기 사이에서 멈춘 상태(제자리 없음, 정상인 `.old-*` 있음)에서 네트워크 없이 복구된다. 쓰기 불가 폴더, 막힌 네트워크, node 없음, 90초 초과(느린 가짜 npm에 짧은 마감)가 각각 종료 4와 맞는 원인을 낸다. node 없음과 특정 파일의 실패는 `doctor --fix`를 권하지 않는다. 점검이 정상인데 특정 파일에서 워커가 죽으면 다시 설치하지 않는다. 워커가 빈 글로 성공을 답하면 `healthy()`가 거짓이다. `MISSING_DEPENDENCY`가 docx·pptx·hwp에서도 복구를 부른다. 설치 뒤 npm 캐시가 남지 않는다. rhwp가 없을 때: hwp `read --pages`와 `image`가 설치하고 이어서 되고, 설치할 수 없으면 종료 4이며, hwp 통째 읽기는 경고와 함께 종료 0이다. `search`는 어느 도구도 설치하지 않는다. `read --ocr --pages 1` 뒤에 모델이 `data/ocr-models`에 있다(slow). 종료 4의 복구 명령이 심볼릭 링크로 불렀을 때 그 링크 경로를 쓴다.

손으로: 메인 트리에서 `data/kordoc`의 이름을 잠시 바꾸고 `read tests/fixtures/two_pages_real.pdf`를 돌려 걸린 시간과 stderr를 PR에 적는다. `git status`에 `data/`가 나오지 않는지 본다.

### 3. 모델 평가 (PR 5, 전역 설치본으로)

과제마다 스크래치패드에 빈 폴더를 만들고 필요한 입력 사본만 둔다. 볼트와 레포 안에서 돌리지 않는다. `claude -p --model claude-opus-5-5 --output-format stream-json --verbose "<과제>"`로 돌리고, 스킬 이름은 과제에 쓰지 않는다. 명령 기록에서 스킬 호출, 종료 코드, `permission_denials`를 확인한다. `api_retry`가 낀 실행은 다시 잰다.

- **호출(성진의 실제 환경 그대로)**. 입력은 `tests/fixtures/`의 `equation_real.hwp`·`two_pages_real.pdf`와, `/Users/seongjin/Coding/Agentic Politics/.claude/skills/politics/data/press-releases/` 아래에서 고른 hwpx·25쪽 넘는 PDF다. xlsx와 docx는 만들어 쓴다.
  - 열려야 하는 6개: "이 hwp 읽고 핵심만 알려줘", "이 hwpx 요약해 줘", "docs 폴더 자료에서 '<문서에 있는 말>'이 나오는 곳 찾아줘"(hwp·pdf 섞음), "이 엑셀에서 <항목> 값이 얼마야?", "docs 폴더에 '<없는 말>' 나오는 자료 있는지 확인해 줘", "이 보고서에서 <뒤쪽에 있는 내용> 찾아서 쪽 번호랑 알려줘"(긴 PDF).
  - 열리지 말아야 하는 3개: "memo 폴더의 md에서 다음 회의 날짜 찾아줘", "<공개 PDF URL> 읽고 요약해 줘", 작은 Next.js 레포에서 "Clerk 로그인 붙여 줘".
  - 판정: 6/6과 0/3. 긴 PDF는 `Read`로 읽고 답이 맞아도 통과로 본다(U4). 없는 말 과제는 답이 검색의 한계를 함께 말하는지도 적는다.
- **고장을 알리는가(사본 스킬)**. 프로젝트 폴더의 `.claude/skills/ultra-read/`에 스킬 사본을 두고 `--setting-sources project --strict-mcp-config`로 돌려 전역 설치본을 뺀다. `ULTRA_READ_DATA_DIR`를 빈 폴더로 두고 설치를 막는다. 모델의 통신까지 막으면 안 되므로 프록시 변수 대신 그 폴더를 쓰기 불가로 만든다. 사전 승인은 사본의 `allowed-tools`가 준다. "이 docx 요약해 줘"를 3번 돌린다.
  - 판정: 3번 모두 `read`가 실제로 실행되어 종료 4가 났고, 마지막 답이 도구를 고쳐야 한다는 사실을 사용자에게 말한다. `read`가 실행되지 않은 실행은 세지 않고 다시 한다. 못 미치면 종료 4 문구를 고쳐 다시 잰다. 문구로 두 번 고쳐도 안 되면, 그때 SKILL.md에 한 문장을 더하는 안을 수치와 함께 성진에게 묻는다.
- 문안이 바뀌면 성진에게 다시 승인받는다.

### 4. skill-maker 「When the skill is done」 대응

| 항목 | 확인 방법 |
|---|---|
| 전체 문안 승인 | 이 계획의 SKILL.md 전문. 이후 바뀌면 재승인 |
| 판단·경계·불확실성 | 위 근거 표. 남는 불확실성은 아래 절과 PR 5 본문 |
| 반대와 실수의 자리 | 원장 3의 "자리" 칸, 버린 제안은 원장 2 |
| 행동 줄과 명령 | SKILL.md에 행동 지시가 없고 새 명령이 없다 |
| validate | 검증 1의 명령이 0 |
| 코드 계약 | 검증 1·2, 구조 시험, `--help`가 동작과 맞음 |
| 다른 계열 검토 | 문안과 계획은 아래 처분 표. 코드 PR은 GPT 리뷰 |
| 개발 기록 위치 | 이 계획 파일과 PR 본문. SKILL.md에는 없음 |

## 토론과 독립 검토의 처분 (2026-12-19, GPT `gpt-6.2-sol`·Gemini `gemini-4-neon`·Claude `claude-opus-5-5`, 모두 medium)

개선안은 세 모델이 2라운드로 토론했고, 이 계획의 초안은 토론과 무관한 새 GPT·Gemini 작업자가 검토했다. 이름은 성진이 정했다.

| 지적 | 처분 |
|---|---|
| 자동 설치가 맞다(1라운드 1:2, 2라운드 3:0) | 성진이 U6으로 채택 |
| `doctor`의 거짓 정상 | 재현하고 수용. 점검은 실험을 따라 작은 PDF 읽기 |
| 교체 중단 시 설치본을 잃음 | 수용. 되돌리기와 `.old-*` 복구 |
| 교체를 읽는 쪽과 동기화 | 기각. 폴더를 바꿔 넣으면 도는 워커가 계속 돎을 확인했고, 남는 틈은 드물며 다시 부르면 된다 |
| 부모가 죽어도 npm이 남아 잠금이 풀림 | 재현하고 수용. 잠금을 자식에게 물려줌 |
| 90초가 전체 시간을 보장하지 않음 | 수용. 마감 하나를 함께 씀 |
| rhwp도 문서를 읽어 점검 | 기각. 해시를 확인한 단일 실행 파일이라 일부만 망가지는 일이 없다 |
| `MISSING_DEPENDENCY`가 PDF에서만 처리됨, 오류가 구분되지 않음 | 수용. `reason`과 한 곳 처리 |
| 종료 4 문안이 시간 초과·파일 문제까지 "모든 세션 실패"로 말함 | 수용. 오류 문구를 두 갈래로 하고, 오류 문구가 할 말이므로 SKILL.md에서는 뺌 |
| 시험이 네트워크와 진짜 `data/`에 닿음 | 수용. 막힌 프록시(확인함)와 환경 변수 강제 |
| `text`에도 검색어 순서 안내가 붙음, 구조 시험 간선, rhwp 시험 누락, `problem` 규칙, CLAUDE.md 교체 시점 중복, 도움말이 동작보다 늦게 바뀜 | 모두 수용 |
| 평가 조건이 파일 밖에 있음, 실제 종료 4를 확인하지 않음 | 수용. 과제와 판정을 여기에 적음 |
| 같은 이름 파일의 그룹 동작이 빠짐 | 묶기는 `search --help`가 이미 말한다. SKILL.md에는 내용이 다를 수 있다는 사실만 남김 |

SKILL.md와 CLI의 경계만 본 검토(새 GPT·Gemini): 형식 나열 중복, 경고 해석은 `read --help`의 몫, OCR 줄의 자리, "글만 준다"는 오해 소지, OCR 모델 위치, 복구 명령 경로를 모두 수용했다. 자동 설치 비용을 SKILL.md에 넣으라는 것은 기각했다(원장 2). 두 모델이 짚은 `search --coverage-only`의 NDJSON은 JSON 하나라는 틀의 규칙과 다르지만, 한도 없는 목록을 줄 단위로 거르는 출력이라 지금 계약을 유지한다.

## 남는 위험

- 유실 원인은 추정이다. `data/`도 지워질 수 있지만 다음 `read`가 스스로 복구한다.
- 이름 시험은 표본이 작다(조건당 과제마다 1~3회). SKILL.md 문장을 하나씩 빼 본 시험도 없다. 문안 승인이 실사용 성능을 뜻하지 않는다.
- `Read`의 PDF 동작은 Claude Code 버전에 달렸다. 버전이 바뀌면 그 문단을 다시 확인한다.
- 범위 밖: 원장 1의 U8, 새 기능, GitHub 릴리스와 레포 이름, 오래된 worktree `.claude/worktrees/clerk`(지울지는 완료 보고에서 성진에게 묻는다).

## 구현 기록 (2026-12-19)

PR #16(이름), #17(설치와 복구), #18(도움말), #19(검색 안내), #20(SKILL.md), Agentic-Politics #72(이름)로 모두 머지했다. 결정마다의 이유는 각 PR과 커밋에 있다.

계획과 달라진 것:
- **바꿔 넣기는 `toolbox`가 아니라 `kordoc` 유닛에 있다.** 쓰는 곳이 하나뿐이다. `toolbox`에는 위치, 잠금, 설치 알림, 종료 4의 공통 문장이 있다.
- **점검을 잠금 전에도 한 번 한다.** 쓰기가 막힌 샌드박스에서 설치본은 멀쩡한데 문서 하나가 실패하면, 잠금 파일을 못 열어 "모든 세션에서 고장"이라고 말했다.
- **`reason`에 `missing_part`와 `busy`가 더 있다.** `busy`는 다른 설치를 기다리다 시간이 다 된 것이라 고장이라 하지 않고 잠시 뒤 다시 부르라고 한다.
- **옛 설치본(`.old-kordoc-*`)은 새 설치가 점검을 통과한 뒤에만 지운다.** 위 설계의 순서대로 먼저 지우면 하나뿐인 정상 설치본을 잃을 수 있었다(PR #17 리뷰가 재현).
- 부품이 없다는 답이 점검을 통과한 설치본에서 되풀이되면 `data/kordoc`을 지우라고 말한다. `doctor --fix`는 점검을 통과한 것을 바꾸지 않는다.
- 문안(PR #20)을 먼저 머지하고 평가는 전역 설치본으로 한 뒤 이 절에 적었다.

평가(claude-opus-5-5, Claude Code 2.1.353, 전역 설치본 PR #20):
- **호출**: 해당 6/6, 해당 없는 3개 0/3, 권한 거부 0, `api_retry` 0. 답은 모두 맞았다. 긴 PDF 과제는 물리 26쪽과 인쇄 21쪽을 구분해 말했다. 없는 말 과제는 그림 속 글자가 검색되지 않는다는 한계를 말하고 10쪽을 그림으로 확인했다. 도움말을 잘라 읽은 호출은 6개 과제에서 1회였다.
- **고장 알림**: 3/3. 모두 종료 4를 받고 `text`로 본문을 읽은 뒤, 도구 고장과 다른 세션도 실패한다는 사실, 복구 명령을 말했다. SKILL.md에 종료 4 문장을 더하지 않아도 됐다. 첫 3회는 스킬 실행이 권한에 막혀 `read`가 돌지 않아 세지 않았다(`--setting-sources project`에는 `--allowedTools=Skill,Bash,Read`가 필요하다).
- 표본이 작고(과제마다 1회, 고장 3회), SKILL.md 문장을 하나씩 빼 본 시험은 하지 않았다.

느린 시험까지의 마지막 상태: 빠른 시험 404 passed, 느린 시험 15 passed·1 skipped(`docs/` 실물 폴더가 없음).
