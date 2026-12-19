# docs-find를 Ultra Read로 폴더·레포 이름 변경

작성 2026-12-19. 이 파일만 보고 구현할 수 있게 썼다.

## Context

`docs-find`는 성진이 임시로 붙였던 이름이고, 스킬은 이미 `ultra-read`다(웹은 `ultra-search`, 내 컴퓨터의 문서는 `ultra-read`). 폴더와 레포 이름까지 맞춰 스킬·폴더·레포가 한 이름으로 불리게 한다.

| 대상 | 지금 | 바꾼 뒤 |
|---|---|---|
| 폴더 | `~/Coding/docs-find` | `~/Coding/Ultra Read` |
| GitHub 레포 | `tjdwls101010/Agentic-Documents` | `tjdwls101010/Ultra-Read` |
| `origin` URL | `.../docs-find.git`(옛 이름의 리다이렉트로 동작 중) | `.../Ultra-Read.git` |
| `pyproject.toml`·`uv.lock`의 프로젝트 이름 | `docs-find` | `ultra-read` |

GitHub 레포 이름에는 공백을 쓸 수 없어 하이픈을 쓴다. `Skill Maker/`와 `Skill-Maker`처럼 성진의 다른 프로젝트와 같은 모양이다. `Ultra-Read`라는 레포는 아직 없다(2026-12-19 확인).

## 성진이 정한 것

- 프로필 README 카드는 **링크와 alt만** 바꾼다. 그림에 적힌 'Agentic Documents'는 그대로 두고 그림 파일 이름도 바꾸지 않는다.
- `pyproject.toml`·`uv.lock`의 이름도 바꾼다. 지난 계획 파일 속 `docs-find`는 당시 기록이라 고치지 않는다.
- 머지가 끝난 `clerk` 워크트리와 로컬 브랜치 `fix/dropped-page-warning`을 지운다. `ultra-read` 워크트리는 남긴다.

## 내 판단 (바꾸려면 승인 때 말한다)

- **시험 고침을 먼저 따로 머지한다.** 공백 있는 경로에서 시험 29개가 실패하는 것은 이름 변경과 다른 이유의 기존 결함이고, 폴더를 옮기는 일을 막는다.
- **대화 기록과 메모리 폴더도 새 이름으로 옮긴다.** Claude Code는 폴더 경로로 메모리를 찾으므로 옮기지 않으면 새 폴더의 세션이 메모리를 잃는다.
- **폴더는 맨 마지막에, 그 폴더 밖에서 스크립트로 옮긴다.** 폴더 안에서 열린 세션이 자기 작업 폴더를 옮기면 셸과 기록 경로가 깨진다.
- **Orca에는 새 경로를 등록하고 옛 항목을 숨긴다.** 등록된 경로를 바꾸는 명령이 CLI에 없다.
- `~/.claude.json`의 `githubRepoPaths`에 옛 이름과 경로가 남지만 고치지 않는다. Claude Code가 스스로 쌓는 기록이고, 사라진 폴더의 항목이 이미 여럿 남아 있다.
- 옛 Codex 세션은 옛 경로로 기록돼 있어 새 폴더의 기본 목록에 안 나온다. DB를 고치지 않고, 필요하면 `codex resume --all`로 찾는다.
- 머지된 다른 로컬·원격 브랜치는 정리하지 않는다. 요청 밖이다.

## 확인한 사실

- 공백 경로 시험: 사본을 `.../Ultra Read`에 두면 빠른 시험 404개 중 29개 실패, 공백 없는 경로에서는 전부 통과. 원인은 `tests/conftest.py`의 `FAKE_RHWP`가 shebang에 `sys.executable`을 그대로 쓰는 것이다. 아래 고침으로 두 경로 모두 404 passed. 스킬 자체는 문제없다: 실제 도구를 쓰는 slow 시험은 고치기 전에도 공백 경로에서 15 passed, 1 skipped(`docs is missing`), SKILL.md의 명령은 경로를 따옴표로 감싼다.
- `uv lock`으로 이름을 바꾸면 lock에서 이 프로젝트의 블록만 알파벳 자리로 이동하고 의존성 버전은 그대로다.
- 워크트리는 메인과 함께 옮겨도 `git worktree repair <새 경로>`로 양쪽 연결이 복구된다(재현함).
- 대화 기록 폴더를 새 이름으로 `mv`한 뒤 `--resume`과 `--continue`가 모두 된다(재현함).
- `.claude/histories` 링크는 SessionStart 훅 `~/.claude/hooks/link_project_history.py`가 다음 세션에서 스스로 고친다.
- 옛 경로를 가리키는 링크는 `~/.claude/skills/ultra-read` 하나다. `~/.codex/skills`는 `~/.claude/skills`의 링크라 따라온다. 설정 파일, LaunchAgents, 볼트에는 고칠 것이 없다.
- `.venv/bin`의 스크립트에는 절대 경로가 박혀 있어 가상환경은 다시 만든다. 스킬의 `data/`에는 절대 경로가 없어 그대로 옮긴다.

## 단계

**구현 세션은 `~/Coding`에서 연다**(`cd ~/Coding && claude`). 그러면 6단계까지 한 세션이 끝낸다. `docs-find` 안에서 연 세션이면 6단계만 성진이 실행한다. 레포 명령은 `git -C <경로>`나 서브셸로 하고 세션의 작업 폴더를 `docs-find` 안으로 옮기지 않는다.

레포 파일 수정은 메인 트리가 아니라 `.claude/worktrees/ultra-read`에서 한다. 전역 링크가 메인 트리를 가리켜서다. 메인 트리는 `main`에 두고 머지마다 `git pull`만 한다. 시작 전에 `coding` 스킬을 열고 `TaskCreate`로 단계를 적는다.

### 1. PR `test: 공백 있는 경로에서도 가짜 rhwp가 돌게 한다`

`tests/conftest.py`의 `FAKE_RHWP` 첫 줄 `#!{python}`을 아래 두 줄로 바꾼다. shell과 Python이 모두 읽는 방식이라 가짜 도구는 여전히 파일 하나다.

```
#!/bin/sh
''''exec "{python}" "$0" "$@" # '''
```

완료 판정: 스크래치패드의 `Ultra Read`라는 폴더에 이 브랜치를 clone해 `uv run --group test pytest -q`가 404 passed, 워크트리에서도 같은 결과. 머지.

### 2. PR `chore: 프로젝트 이름을 ultra-read로 바꾼다`

1단계를 머지한 `origin/main`에서 브랜치를 판다. `pyproject.toml`의 `name`을 `ultra-read`로 바꾸고 `uv lock`을 돌린다. 이 계획 파일도 워크트리로 복사해 같은 PR에 넣는다. 머지 뒤 메인 트리에서 추적되지 않은 계획 파일이 `git pull`을 막으므로, 머지된 내용과 같은지 `git diff --no-index`로 확인하고 그 사본만 지운 뒤 pull한다.

완료 판정: `uv lock --check` 통과, lock diff에 버전 변화 없음, 빠른 시험 404 passed, `git grep docs-find -- ':!.claude/plans'` 0건.

### 3. 레포 이름 변경

```bash
gh repo rename Ultra-Read --repo tjdwls101010/Agentic-Documents --yes
git -C ~/Coding/docs-find remote set-url origin https://github.com/tjdwls101010/Ultra-Read.git
```

완료 판정: `gh repo view tjdwls101010/Ultra-Read`가 열리고 `git fetch`가 된다. `gh api repos/tjdwls101010/Agentic-Documents`와 `repos/tjdwls101010/docs-find`의 `full_name`이 모두 `tjdwls101010/Ultra-Read`다. 옛 이름으로 새 레포를 만들면 리다이렉트가 끊기므로 만들지 않는다.

### 4. 프로필 레포 PR `docs: Agentic Documents 카드를 Ultra Read로 변경`

`~/Coding/tjdwls101010/README.md`의 카드 한 줄에서 `href`를 `https://github.com/tjdwls101010/Ultra-Read`로, `alt`를 `Ultra Read`로 바꾼다. `src`는 그대로 둔다. 추적되지 않은 `.claude/`는 커밋하지 않는다.

완료 판정: diff가 한 줄이고 머지됨.

### 5. `clerk` 워크트리 정리

`git status --short`가 비어 있는지 다시 보고 `git worktree remove .claude/worktrees/clerk`, `git branch -D fix/dropped-page-warning`(스쿼시 머지라 `-d`는 거부된다). `--force`가 필요하다고 나오면 멈추고 이유를 본다. 대화 기록 폴더는 지우지 않는다. git이 무시하는 파일도 함께 사라진다: `.venv`, 캐시, 그리고 `.clerk/pages/`의 쪽 그림 PNG 6개(2026-11-30에 `image` 명령이 만든 출력이라 원본 문서에서 다시 그릴 수 있다).

완료 판정: `git worktree list`에 메인과 `ultra-read`만 있다.

### 6. 폴더 이동 (폴더 밖에서)

아래 스크립트를 스크래치패드에 `move.sh`로 저장한다.

- 구현 세션의 작업 폴더가 `docs-find` 밖이면 직접 실행한다. 다른 세션이나 Orca 터미널이 폴더를 쓰고 있어 멈추면, 프로세스를 죽이지 말고 성진에게 닫아 달라고 한다.
- 안이면 실행하지 않고, 성진에게 이 폴더의 세션과 터미널을 모두 닫은 뒤 다른 터미널에서 `zsh <절대 경로>/move.sh`를 실행해 달라고 한다.

```zsh
#!/bin/zsh
# 중간에 멈추면 원인을 고치고 그대로 다시 실행한다. 이미 끝난 일은 건너뛴다.
set -eu
setopt null_glob
OLD="$HOME/Coding/docs-find"
NEW="$HOME/Coding/Ultra Read"
PROJECTS="$HOME/.claude/projects"
OLDP="$PROJECTS/-Users-seongjin-Coding-docs-find"
NEWP="$PROJECTS/-Users-seongjin-Coding-Ultra-Read"
LINK="$HOME/.claude/skills/ultra-read"
WT="$NEW/.claude/worktrees/ultra-read"
die() { echo "멈춤: $1"; exit 1; }

# 옮기기 전에 모두 검사한다
[ -d "$OLD" ] || [ -d "$NEW" ] || die "옛 폴더도 새 폴더도 없음"
[ -L "$LINK" ] || die "링크가 아님: $LINK"
[ ! -e "$OLD" ] || [ ! -e "$NEW" ] || die "둘 다 있음: $OLD, $NEW"
for from in "$OLDP" "$OLDP"--claude-worktrees-*; do
  to="$NEWP${from#$OLDP}"
  [ ! -e "$from" ] || [ ! -e "$to" ] || die "둘 다 있음: $from, $to"
done
if lsof -a -d cwd 2>/dev/null | grep -F "$OLD"; then die "위 프로세스가 폴더를 쓰고 있음. 닫고 다시 실행"; fi

[ ! -d "$OLD" ] || mv "$OLD" "$NEW"
git -C "$NEW" worktree repair "$WT"
ln -sfn "$NEW/.claude/skills/ultra-read" "$LINK"
for from in "$OLDP" "$OLDP"--claude-worktrees-*; do
  [ ! -d "$from" ] || mv "$from" "$NEWP${from#$OLDP}"
done
for d in "$NEW" "$WT"; do
  "$d/.venv/bin/pytest" --version >/dev/null 2>&1 || { rm -rf "$d/.venv"; (cd "$d" && uv sync --group test); }
done
orca repo list | grep -qF "$NEW" || orca repo add --path "$NEW"
orca repo hide --repo "path:$OLD"
echo "완료: $NEW"
```

완료 판정: 종료 코드 0과 마지막 줄 `완료:`. 중간에 멈추면 원인을 고치고 다시 실행한다. 가짜 HOME에서 사용 중 차단, `uv sync` 실패 뒤 재실행, 완료 뒤 재실행을 모두 확인한 스크립트다(`uv`와 `orca`는 가짜 명령으로 대신했다).

### 7. 메모리 갱신

새 위치 `~/.claude/projects/-Users-seongjin-Coding-Ultra-Read/memory/documents-skill-decisions.md`에서 레포 이름 `tjdwls101010/Agentic-Documents`를 `tjdwls101010/Ultra-Read`로 고치고, 폴더가 `~/Coding/Ultra Read`로 옮겨졌다는 것과 경로에 공백이 있다는 것을 한 줄 더한다.

## 끝난 뒤 검증

새 폴더에서 연 세션으로 한다. 새 경로라 폴더 신뢰 확인이 한 번 뜬다.

1. `git status`, `git fetch`, `git worktree list`가 정상이고 두 트리 모두 새 경로로 나온다.
2. 메인 트리에서 `uv run --group test pytest -q`는 404 passed, `-m slow`는 15 passed, 1 skipped.
3. 다른 폴더에서 `uv run ~/.claude/skills/ultra-read/scripts/cli.py read "$HOME/Coding/Ultra Read/tests/fixtures/two_pages_real.pdf"`가 본문을 낸다. 전역 링크가 산 것이다.
4. `claude --resume` 목록에 옛 세션이 보이고, 세션에 메모리가 실린다.
5. `find ~/.claude/skills ~/Coding -maxdepth 6 -type l -lname '*docs-find*'`가 0건이다. 새 폴더의 `.claude/histories`는 세션을 연 뒤에 본다.
6. Orca 사이드바에 `Ultra Read`가 보이고 `docs-find`는 숨겨졌다.

## 계획 검토

GPT 작업자(gpt-6.2-sol medium, read-only) 1회. 스크립트의 부분 실패 복구, `ultra-read` 워크트리 기록 이동, Orca 실패가 성공으로 끝나던 것, 세션을 여는 자리를 반영했다. `githubRepoPaths` 수정 제안은 위 이유로 받지 않았다.
