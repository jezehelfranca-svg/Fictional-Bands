@echo off
rem ============================================================================
rem  push_and_deploy_archive.bat
rem  End-to-end update of the Full Archive web app on Cloud Run (Windows cmd.exe):
rem    1. Pre-flight  : required files, releases JSON parse, node --check, tooling
rem    2. Git         : stage ONLY the allow-listed files, commit, push HEAD to origin/main
rem    3. CI sync     : wait for the "Rebuild Fictional-Bands HTML database" workflow,
rem                     fetch origin/main (clean-LF archive/ built by Ubuntu CI)
rem    4. Deploy      : gcloud alpha run deploy from a temp export of origin/main
rem    5. Verify      : Cloud Run service Ready + live /data/catalog-summary.json
rem
rem  Usage:  tools\push_and_deploy_archive.bat [flags]
rem    --dry-run        print exact steps/commands, verify local state, mutate nothing
rem    --skip-push      no git commit/push and no CI wait; deploy local archive\
rem    --skip-deploy    commit/push and wait for CI only (no gcloud deploy/verify)
rem    --message "msg"  custom commit message (avoid double quotes and ! in msg)
rem    --no-pause       do not pause at the end (use when called from scripts)
rem
rem  Exit codes:
rem    0 ok   1 pre-flight/usage error   2 gcloud not installed   3 no active gcloud account
rem    4 git abort (behind origin/main, fetch or push failed)     5 deploy failed
rem    6 live verification failed        7 CI archive not ready (stale archive, not deployed)
rem
rem  Safety: never runs "git add -A" and never stages archive\data\* (locally rebuilt
rem  CRLF drift); the Ubuntu CI rebuilds archive\ with clean LF line endings.
rem ============================================================================
setlocal EnableExtensions EnableDelayedExpansion

rem ---- capture script dir BEFORE any shift (shift also shifts %0 and breaks %~dp0)
set "SCRIPT_DIR=%~dp0"

rem ---- safety constants (must match AGENT_INSTRUCTIONS.md) -------------------
set "PROJECT_ID=gen-lang-client-0740635133"
set "REGION=us-west1"
set "SERVICE=fictional-bands-archive"
set "LIVE_URL=https://fictional-bands-archive-211069753413.us-west1.run.app"
set "REMOTE=origin"
set "TARGET_BRANCH=main"
set "TOTAL_BANDS=2984"
set "CI_WORKFLOW=Rebuild Fictional-Bands HTML database"
set "CI_WAIT_SECS=120"
set "STAGE_LIST=releases/suno_releases.json tools/push_and_deploy_archive.bat tools/build_showcase.py tests/test_build_showcase.py"

set "RC=0"
set "DRY_RUN="
set "SKIP_PUSH="
set "SKIP_DEPLOY="
set "NO_PAUSE="
set "COMMIT_MSG="
set "REPO_PUSHED="
set "WORK="

rem ---- argument parsing ------------------------------------------------------
:parse_args
if "%~1"=="" goto :args_done
if /i "%~1"=="--dry-run" set "DRY_RUN=1" & shift & goto :parse_args
if /i "%~1"=="--skip-push" set "SKIP_PUSH=1" & shift & goto :parse_args
if /i "%~1"=="--skip-deploy" set "SKIP_DEPLOY=1" & shift & goto :parse_args
if /i "%~1"=="--no-pause" set "NO_PAUSE=1" & shift & goto :parse_args
if /i "%~1"=="--message" goto :arg_message
if /i "%~1"=="--help" goto :usage
if /i "%~1"=="-h" goto :usage
if /i "%~1"=="/?" goto :usage
echo ERROR: unknown argument "%~1"
goto :usage_error

:arg_message
if "%~2"=="" echo ERROR: --message needs a value & goto :usage_error
set "COMMIT_MSG=%~2"
shift
shift
goto :parse_args

:usage
echo Usage: tools\push_and_deploy_archive.bat [--dry-run] [--skip-push] [--skip-deploy] [--message "msg"] [--no-pause]
set "NO_PAUSE=1"
goto :finish

:usage_error
echo Usage: tools\push_and_deploy_archive.bat [--dry-run] [--skip-push] [--skip-deploy] [--message "msg"] [--no-pause]
set "RC=1"
set "NO_PAUSE=1"
goto :finish

:args_done
rem ---- repo root, resolved from this script location (works in any clone/worktree)
pushd "%SCRIPT_DIR%.." 2>nul
if errorlevel 1 echo ERROR: cannot resolve repo root from "%SCRIPT_DIR%.." & set "RC=1" & goto :finish
set "REPO_PUSHED=1"
set "REPO=!CD!"
set "WORK=%TEMP%\fb_archive_deploy_%RANDOM%%RANDOM%"
mkdir "%WORK%" 2>nul
set "EXPORT_DIR=%WORK%\src"

echo ============================================================
echo  Fictional-Bands Archive : push + CI sync + Cloud Run deploy
echo ============================================================
echo  Repo root   : %REPO%
echo  Project     : %PROJECT_ID%   Region: %REGION%   Service: %SERVICE%
echo  Live URL    : %LIVE_URL%
echo  Git target  : %REMOTE%/%TARGET_BRANCH%
if defined DRY_RUN echo  Mode        : DRY-RUN  (no git changes, no deploy)
if defined SKIP_PUSH echo  Flag        : --skip-push
if defined SKIP_DEPLOY echo  Flag        : --skip-deploy
echo.

rem ============================================================================
rem  STEP 1 : PRE-FLIGHT
rem ============================================================================
echo [1/5] Pre-flight checks
set "PF_FAIL="
for %%F in (releases\suno_releases.json server.mjs package.json .gcloudignore) do if not exist "%%F" echo   [FAIL] missing required file: %%F & set "PF_FAIL=1"
if defined PF_FAIL set "RC=1" & goto :finish
echo   [ OK ] required files present: releases\suno_releases.json, server.mjs, package.json, .gcloudignore

set "PY="
python -I -c "import sys" >nul 2>&1 && set "PY=python"
if not defined PY py -3 -I -c "import sys" >nul 2>&1 && set "PY=py -3"
if not defined PY echo   [FAIL] python not found on PATH & set "RC=1" & goto :finish

%PY% -I -c "import json,sys;r=json.load(open(sys.argv[1],encoding='utf-8'))['releases'];print(len(r),sum(len(t['takes']) if t.get('takes') else (1 if t.get('suno_url') else 0) for b in r.values() for t in b.values()))" "releases\suno_releases.json" > "%WORK%\counts.txt" 2> "%WORK%\counts.err"
if errorlevel 1 echo   [FAIL] releases\suno_releases.json did not parse cleanly & type "%WORK%\counts.err" & set "RC=1" & goto :finish
set "COUNTS="
set /p COUNTS=<"%WORK%\counts.txt"
set "BANDS="
set "TAKES="
for /f "tokens=1,2" %%A in ("!COUNTS!") do set "BANDS=%%A" & set "TAKES=%%B"
if not defined TAKES echo   [FAIL] could not read band/take counts from releases json & set "RC=1" & goto :finish
echo   [ OK ] releases\suno_releases.json parses: !BANDS! bands / !TAKES! takes  ^(catalog total %TOTAL_BANDS%^)

where node >nul 2>&1
if errorlevel 1 echo   [FAIL] node not found on PATH & set "RC=1" & goto :finish
node --check server.mjs > "%WORK%\node.out" 2>&1
if errorlevel 1 echo   [FAIL] node --check server.mjs & type "%WORK%\node.out" & set "RC=1" & goto :finish
echo   [ OK ] node --check server.mjs: syntax OK

git rev-parse --is-inside-work-tree >nul 2>&1
if errorlevel 1 echo   [FAIL] not inside a git work tree & set "RC=1" & goto :finish
set "CUR_BRANCH="
for /f "delims=" %%B in ('git rev-parse --abbrev-ref HEAD') do set "CUR_BRANCH=%%B"
set "HEAD_SHA="
for /f "delims=" %%B in ('git rev-parse HEAD') do set "HEAD_SHA=%%B"
echo   [ OK ] git branch: !CUR_BRANCH!  HEAD: !HEAD_SHA:~0,10!

rem ---- tooling for steps 3-5 (checked now so we fail BEFORE pushing) ----------
set "GH_OK="
if not defined SKIP_PUSH where gh >nul 2>&1 && set "GH_OK=1"
if not defined SKIP_PUSH if defined GH_OK echo   [ OK ] gh CLI found: CI wait enabled
if not defined SKIP_PUSH if not defined GH_OK echo   [WARN] gh CLI not found: CI wait skipped, local archive\ will be deployed

set "GCLOUD="
set "GACCT="
if defined SKIP_DEPLOY goto :tooling_done
call :find_gcloud
if defined GCLOUD goto :gcloud_found
echo   [WARN] gcloud is NOT installed ^(not on PATH, %%LOCALAPPDATA%%, or Program Files^)
echo          Install : winget install Google.CloudSDK
echo          Login   : gcloud auth login
echo          Then    : gcloud components install alpha --quiet
if defined DRY_RUN goto :tooling_done
set "RC=2"
goto :finish
:gcloud_found
echo   [ OK ] gcloud found: !GCLOUD!
call "!GCLOUD!" auth list --filter=status:ACTIVE "--format=value(account)" > "%WORK%\acct.txt" 2>nul
set /p GACCT=<"%WORK%\acct.txt"
if defined GACCT echo   [ OK ] active gcloud account: !GACCT!
if defined GACCT goto :tooling_done
echo   [WARN] no active gcloud account. Run: gcloud auth login
if defined DRY_RUN goto :tooling_done
set "RC=3"
goto :finish
:tooling_done
echo.

rem ============================================================================
rem  STEP 2 : SAFE GIT STAGE, COMMIT, PUSH
rem ============================================================================
set "PUSHED_SHA=!HEAD_SHA!"
set "CI_RESULT=skipped"
if defined SKIP_PUSH echo [2/5] Git stage/commit/push: SKIPPED ^(--skip-push^) & echo. & goto :step3

echo [2/5] Safe git stage, commit and push

rem -- refuse if something outside the allow-list is already staged
set "FOREIGN="
for /f "delims=" %%S in ('git diff --cached --name-only') do (
  set "KNOWN="
  for %%A in (%STAGE_LIST%) do if /i "%%S"=="%%A" set "KNOWN=1"
  if not defined KNOWN echo   [FAIL] already staged outside allow-list: %%S & set "FOREIGN=1"
)
if defined FOREIGN echo          Unstage it ^(git restore --staged ^<path^>^) and re-run. & set "RC=4" & goto :finish

rem -- origin/main must be an ancestor of HEAD (never push a non-fast-forward)
if defined DRY_RUN goto :git_check_local
git fetch %REMOTE% %TARGET_BRANCH% >nul 2>&1
if errorlevel 1 echo   [FAIL] git fetch %REMOTE% %TARGET_BRANCH% failed & set "RC=4" & goto :finish
echo   [ OK ] fetched %REMOTE%/%TARGET_BRANCH%
goto :git_ancestor
:git_check_local
echo   [DRY-RUN] would run: git fetch %REMOTE% %TARGET_BRANCH%   ^(dry-run uses the existing local %REMOTE%/%TARGET_BRANCH% ref^)
:git_ancestor
git rev-parse --verify -q %REMOTE%/%TARGET_BRANCH% >nul 2>&1
if errorlevel 1 echo   [FAIL] ref %REMOTE%/%TARGET_BRANCH% not found locally & set "RC=4" & goto :finish
git merge-base --is-ancestor %REMOTE%/%TARGET_BRANCH% HEAD
if not errorlevel 1 echo   [ OK ] %REMOTE%/%TARGET_BRANCH% is an ancestor of HEAD ^(fast-forward push is safe^) & goto :git_stage
echo   [WARN] %REMOTE%/%TARGET_BRANCH% has commits that are NOT in HEAD ^(HEAD is behind or diverged^).
echo          Merge or rebase %REMOTE%/%TARGET_BRANCH% into this branch first.
if defined DRY_RUN echo   [DRY-RUN] a real run would ABORT here with exit code 4. & goto :git_stage
set "RC=4"
goto :finish

:git_stage
set "TO_STAGE="
for %%F in (%STAGE_LIST%) do call :check_stage_file "%%F"
if not defined TO_STAGE echo   [INFO] none of the allow-listed files have changes.
if defined TO_STAGE echo   [INFO] files to stage ^(archive\data\* CRLF drift is intentionally NOT staged^):
if defined TO_STAGE for %%F in (!TO_STAGE!) do echo            %%F

if defined TO_STAGE for %%F in (!TO_STAGE!) do call :run git add -- "%%F"
if defined DRY_RUN goto :git_commit_dry

rem -- commit only if the staged diff is non-empty
git diff --cached --quiet
if not errorlevel 1 echo   [INFO] staged diff is empty: nothing to commit & goto :git_push
set "MSG=!COMMIT_MSG!"
if not defined MSG set "MSG=Record Suno releases (!BANDS!/%TOTAL_BANDS%, !TAKES! takes) and archive deploy script"
> "%WORK%\commit_msg.txt" echo(!MSG!
git commit -F "%WORK%\commit_msg.txt"
if errorlevel 1 echo   [FAIL] git commit failed & set "RC=4" & goto :finish
for /f "delims=" %%B in ('git rev-parse HEAD') do set "PUSHED_SHA=%%B"
echo   [ OK ] committed !PUSHED_SHA:~0,10!: !MSG!
goto :git_push

:git_commit_dry
set "MSG=!COMMIT_MSG!"
if not defined MSG set "MSG=Record Suno releases (!BANDS!/%TOTAL_BANDS%, !TAKES! takes) and archive deploy script"
echo   [DRY-RUN] would run: git commit -F ^<msgfile^>   with message: !MSG!

:git_push
call :run git push %REMOTE% HEAD:%TARGET_BRANCH%
if errorlevel 1 echo   [FAIL] git push %REMOTE% HEAD:%TARGET_BRANCH% failed & set "RC=4" & goto :finish
if not defined DRY_RUN echo   [ OK ] pushed HEAD to %REMOTE%/%TARGET_BRANCH%
echo.

rem ============================================================================
rem  STEP 3 : SYNC CLEAN-LF archive\ FROM CI
rem ============================================================================
:step3
set "DEPLOY_MODE=local"
if defined SKIP_PUSH echo [3/5] CI archive sync: SKIPPED ^(--skip-push^), deploy mode = local archive\ & goto :step3_local
echo [3/5] Wait for CI "%CI_WORKFLOW%" and sync clean-LF archive\ from %REMOTE%/%TARGET_BRANCH%
if not defined GH_OK echo   [WARN] gh CLI unavailable: using local archive\ & goto :step3_local
if defined DRY_RUN goto :step3_dry
goto :ci_start

:step3_dry
echo   [DRY-RUN] would run: gh run list --workflow "%CI_WORKFLOW%" --branch %TARGET_BRANCH% --json databaseId,status,conclusion,headSha
echo   [DRY-RUN]            poll every 5s up to %CI_WAIT_SECS%s for the run whose headSha is the pushed commit
echo   [DRY-RUN] would run: git fetch %REMOTE% %TARGET_BRANCH%
echo   [DRY-RUN] would verify %REMOTE%/%TARGET_BRANCH%:archive/data/catalog-summary.json reports !BANDS! bands / !TAKES! takes
echo   [DRY-RUN] deploy mode = export of %REMOTE%/%TARGET_BRANCH% ^(clean LF^) into %%TEMP%%\fb_archive_deploy_*\src
set "DEPLOY_MODE=origin"
echo.
goto :step4

:ci_start
set /a "WAITED=0"
set "CI_RESULT=none"
:ci_loop
gh run list --workflow "%CI_WORKFLOW%" --branch %TARGET_BRANCH% --limit 10 --json databaseId,status,conclusion,headSha > "%WORK%\runs.json" 2> "%WORK%\gh.err"
if errorlevel 1 echo   [WARN] gh run list failed ^(not authenticated?^): & type "%WORK%\gh.err" & set "CI_RESULT=gh-error" & goto :ci_done
%PY% -I -c "import json,sys;rs=json.load(open(sys.argv[1],encoding='utf-8'));m=[r for r in rs if r.get('headSha')==sys.argv[2]];print(m[0]['databaseId'],m[0]['status'],m[0].get('conclusion') or '-') if m else print('none')" "%WORK%\runs.json" "!PUSHED_SHA!" > "%WORK%\ci.txt" 2>nul
set "CI_LINE="
set /p CI_LINE=<"%WORK%\ci.txt"
set "CI_ID="
set "CI_ST="
set "CI_CON="
for /f "tokens=1,2,3" %%A in ("!CI_LINE!") do set "CI_ID=%%A" & set "CI_ST=%%B" & set "CI_CON=%%C"
if /i "!CI_ID!"=="none" echo   [WAIT] !WAITED!s: no workflow run for !PUSHED_SHA:~0,10! yet
if /i not "!CI_ID!"=="none" if defined CI_ST echo   [WAIT] !WAITED!s: run !CI_ID! status=!CI_ST! conclusion=!CI_CON!
if /i "!CI_ST!"=="completed" goto :ci_completed
if !WAITED! GEQ %CI_WAIT_SECS% goto :ci_timeout
ping -n 6 127.0.0.1 >nul
set /a "WAITED+=5"
goto :ci_loop

:ci_completed
if /i "!CI_CON!"=="success" set "CI_RESULT=success" & goto :ci_done
set "CI_RESULT=failed"
echo   [FAIL] CI run !CI_ID! concluded: !CI_CON!   ^(gh run view !CI_ID! --log-failed^)
goto :ci_done

:ci_timeout
set "CI_RESULT=timeout"
echo   [WARN] CI did not finish within %CI_WAIT_SECS%s ^(run !CI_ID!^); will verify archive state directly.

:ci_done
if /i "!CI_RESULT!"=="failed" if defined SKIP_DEPLOY echo   [WARN] CI failed; archive on %REMOTE%/%TARGET_BRANCH% may be stale. & goto :ci_fetch
if /i "!CI_RESULT!"=="failed" set "RC=7" & goto :finish
:ci_fetch
if /i "!CI_RESULT!"=="gh-error" goto :step3_local
git fetch %REMOTE% %TARGET_BRANCH% >nul 2>&1
if errorlevel 1 echo   [FAIL] git fetch %REMOTE% %TARGET_BRANCH% failed & set "RC=4" & goto :finish
echo   [ OK ] fetched %REMOTE%/%TARGET_BRANCH% after CI

rem -- guard: never deploy a stale archive/ (CI must have rebuilt it for our counts)
git show %REMOTE%/%TARGET_BRANCH%:archive/data/catalog-summary.json > "%WORK%\remote_summary.json" 2>nul
%PY% -I -c "import json,sys;m=json.load(open(sys.argv[1],encoding='utf-8')).get('meta',{});print(m.get('bandsWithSuno'),m.get('totalSunoTakes'))" "%WORK%\remote_summary.json" > "%WORK%\remote_counts.txt" 2>nul
set "RCOUNTS="
set /p RCOUNTS=<"%WORK%\remote_counts.txt"
echo   [INFO] %REMOTE%/%TARGET_BRANCH% archive reports: !RCOUNTS!   expected: !BANDS! !TAKES!
if "!RCOUNTS!"=="!BANDS! !TAKES!" echo   [ OK ] archive\ on %REMOTE%/%TARGET_BRANCH% is in sync with releases json & set "DEPLOY_MODE=origin" & goto :step3_done
if defined SKIP_DEPLOY echo   [WARN] archive\ on %REMOTE%/%TARGET_BRANCH% not in sync yet ^(CI state: !CI_RESULT!^). & goto :step3_done
echo   [FAIL] archive\ on %REMOTE%/%TARGET_BRANCH% is stale ^(CI state: !CI_RESULT!^); refusing to deploy old data.
echo          Re-run this script in a minute: it is idempotent and will pick up the finished CI run.
set "RC=7"
goto :finish

:step3_local
set "DEPLOY_MODE=local"
if exist "archive\data\index.js" echo   [ OK ] local archive\data\index.js present & goto :step3_done
if defined DRY_RUN echo   [DRY-RUN] archive\data\index.js missing: would run: %PY% tools\build_database.py & goto :step3_done
echo   [INFO] archive\data\index.js missing: running tools\build_database.py
%PY% tools\build_database.py
if errorlevel 1 echo   [FAIL] tools\build_database.py failed & set "RC=1" & goto :finish

:step3_done
echo.

rem ============================================================================
rem  STEP 4 : CLOUD RUN DEPLOY
rem ============================================================================
:step4
if defined SKIP_DEPLOY echo [4/5] Cloud Run deploy: SKIPPED ^(--skip-deploy^) & echo [5/5] Live verification: SKIPPED ^(--skip-deploy^) & echo. & goto :summary
echo [4/5] Cloud Run deploy ^(mode: !DEPLOY_MODE!^)

if /i "!DEPLOY_MODE!"=="origin" goto :prep_origin
set "DEPLOY_DIR=%REPO%"
goto :deploy_ready

:prep_origin
if defined DRY_RUN echo   [DRY-RUN] would export %REMOTE%/%TARGET_BRANCH% ^(package.json server.mjs .gcloudignore archive firebase-applet-config.json if tracked^)
if defined DRY_RUN echo   [DRY-RUN]            via: git archive --format=zip ... then extract into %%TEMP%%\fb_archive_deploy_*\src
if defined DRY_RUN set "DEPLOY_DIR=%%TEMP%%\fb_archive_deploy_*\src" & goto :deploy_ready
set "EXTRA_PATHS="
git cat-file -e %REMOTE%/%TARGET_BRANCH%:firebase-applet-config.json >nul 2>&1 && set "EXTRA_PATHS=firebase-applet-config.json"
git archive --format=zip -o "%WORK%\src.zip" %REMOTE%/%TARGET_BRANCH% package.json server.mjs .gcloudignore archive !EXTRA_PATHS!
if errorlevel 1 echo   [FAIL] git archive of %REMOTE%/%TARGET_BRANCH% failed & set "RC=5" & goto :finish
mkdir "%EXPORT_DIR%"
%PY% -I -c "import zipfile,sys;zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "%WORK%\src.zip" "%EXPORT_DIR%"
if errorlevel 1 echo   [FAIL] could not extract the export & set "RC=5" & goto :finish
if not exist "%EXPORT_DIR%\archive\data\index.js" echo   [FAIL] export has no archive\data\index.js & set "RC=5" & goto :finish
set "DEPLOY_DIR=%EXPORT_DIR%"
echo   [ OK ] exported clean %REMOTE%/%TARGET_BRANCH% to %EXPORT_DIR%

:deploy_ready
echo   Deploy source dir : !DEPLOY_DIR!
if defined GCLOUD echo   gcloud executable : !GCLOUD!
if not defined GCLOUD echo   gcloud executable : ^(NOT INSTALLED - dry-run only^)
echo   Command           :
echo     set CLOUDSDK_CORE_INTERACTIVE_UX_STYLE=OFF
echo     call gcloud alpha run deploy %SERVICE% --project="%PROJECT_ID%" --billing-project="%PROJECT_ID%" --source . --no-build --base-image=nodejs22 --run-upload --region="%REGION%" --allow-unauthenticated --labels=managed-by=antigravity --quiet
if defined DRY_RUN echo   [DRY-RUN] deploy NOT executed.& echo. & goto :step5

set "CLOUDSDK_CORE_INTERACTIVE_UX_STYLE=OFF"
pushd "!DEPLOY_DIR!"
call "!GCLOUD!" alpha run deploy %SERVICE% --project="%PROJECT_ID%" --billing-project="%PROJECT_ID%" --source . --no-build --base-image=nodejs22 --run-upload --region="%REGION%" --allow-unauthenticated --labels=managed-by=antigravity --quiet
set "DEPLOY_RC=!errorlevel!"
popd
if not "!DEPLOY_RC!"=="0" echo   [FAIL] gcloud alpha run deploy exited with !DEPLOY_RC! ^(if "alpha" is missing: gcloud components install alpha^) & set "RC=5" & goto :finish
echo   [ OK ] deploy command finished
echo.

rem ============================================================================
rem  STEP 5 : POST-DEPLOY LIVE VERIFICATION
rem ============================================================================
:step5
echo [5/5] Live verification
if defined DRY_RUN goto :step5_dry

call "!GCLOUD!" run services describe %SERVICE% --project="%PROJECT_ID%" --billing-project="%PROJECT_ID%" --region="%REGION%" --format=json --quiet > "%WORK%\service.json" 2> "%WORK%\service.err"
if errorlevel 1 echo   [FAIL] gcloud run services describe failed & type "%WORK%\service.err" & set "RC=6" & goto :finish
%PY% -I -c "import json,sys;s=json.load(open(sys.argv[1],encoding='utf-8'))['status'];c=[x for x in s.get('conditions',[]) if x.get('type')=='Ready'];print('Ready='+(c[0].get('status') if c else 'unknown'),s.get('url'))" "%WORK%\service.json" > "%WORK%\ready.txt" 2>nul
set "READY_LINE="
set /p READY_LINE=<"%WORK%\ready.txt"
echo   Service status    : !READY_LINE!
findstr /C:"Ready=True" "%WORK%\ready.txt" >nul && goto :ready_ok
echo   [FAIL] service is not Ready=True
set "RC=6"
goto :finish
:ready_ok

set /a "TRIES=0"
:live_loop
set /a "TRIES+=1"
%PY% -I -c "import json,sys,urllib.request as u;m=json.load(u.urlopen(sys.argv[1]+'/data/catalog-summary.json?cb='+sys.argv[2],timeout=30)).get('meta',{});print(m.get('bandsWithSuno'),m.get('totalSunoTakes'),m.get('approvedSunoTracks'))" "%LIVE_URL%" "%RANDOM%" > "%WORK%\live.txt" 2> "%WORK%\live.err"
set "LIVE_LINE="
set /p LIVE_LINE=<"%WORK%\live.txt"
set "LB="
set "LT="
set "LA="
for /f "tokens=1,2,3" %%A in ("!LIVE_LINE!") do set "LB=%%A" & set "LT=%%B" & set "LA=%%C"
if defined LA if "!LB!"=="!BANDS!" if "!LT!"=="!TAKES!" goto :live_ok
if !TRIES! LSS 4 echo   [WAIT] live shows !LIVE_LINE! ^(expected !BANDS! !TAKES!^), retrying in 10s & ping -n 11 127.0.0.1 >nul & goto :live_loop
echo   [FAIL] live catalog-summary.json mismatch: got "!LIVE_LINE!" expected bands=!BANDS! takes=!TAKES!
if exist "%WORK%\live.err" type "%WORK%\live.err"
set "RC=6"
goto :finish

:live_ok
echo   Live %LIVE_URL%/data/catalog-summary.json
echo     bandsWithSuno      : !LB!
echo     totalSunoTakes     : !LT!
echo     approvedSunoTracks : !LA!
echo   [ OK ] live site matches releases json
echo.
goto :summary

:step5_dry
echo   [DRY-RUN] would run: gcloud run services describe %SERVICE% --project="%PROJECT_ID%" --billing-project="%PROJECT_ID%" --region="%REGION%" --format=json --quiet
echo   [DRY-RUN] would fetch %LIVE_URL%/data/catalog-summary.json and print bandsWithSuno / totalSunoTakes / approvedSunoTracks
echo   [DRY-RUN] expected live values: bandsWithSuno=!BANDS! totalSunoTakes=!TAKES!
echo.

:summary
echo ============================================================
if defined DRY_RUN (echo  DRY-RUN complete: nothing was committed, pushed or deployed.) else (echo  Done: !BANDS! bands / !TAKES! takes. CI state: !CI_RESULT!.)
echo ============================================================
goto :finish

rem ============================================================================
rem  SUBROUTINES
rem ============================================================================
:run
if defined DRY_RUN goto :run_dry
%*
exit /b %errorlevel%
:run_dry
echo   [DRY-RUN] would run: %*
exit /b 0

:check_stage_file
rem %~1 = repo-relative path; append to TO_STAGE when it exists and has changes
if not exist "%~1" exit /b 0
set "CHG="
for /f "delims=" %%L in ('git status --porcelain -- "%~1"') do set "CHG=1"
if defined CHG set "TO_STAGE=!TO_STAGE! %~1"
exit /b 0

:find_gcloud
for /f "delims=" %%G in ('where gcloud.cmd 2^>nul') do if not defined GCLOUD set "GCLOUD=%%G"
if not defined GCLOUD if exist "%LOCALAPPDATA%\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd" set "GCLOUD=%LOCALAPPDATA%\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd"
if not defined GCLOUD if exist "%ProgramFiles%\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd" set "GCLOUD=%ProgramFiles%\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd"
if not defined GCLOUD if exist "%ProgramFiles(x86)%\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd" set "GCLOUD=%ProgramFiles(x86)%\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd"
exit /b 0

rem ============================================================================
rem  EXIT: always clean the temp work/export directory
rem ============================================================================
:finish
if defined REPO_PUSHED popd
if defined WORK if exist "%WORK%" rmdir /s /q "%WORK%" 2>nul
echo Exit code: %RC%
if not defined NO_PAUSE pause
endlocal & exit /b %RC%
