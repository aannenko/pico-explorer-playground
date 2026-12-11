@echo off
setlocal
cd /d "%~dp0.."
set "out=pico\displays\shared\_icons_data.py"
set "python=.venv\Scripts\python.exe"
if not exist "%python%" set "python=python"
"%python%" tools\icons-to-p4.py --in assets --out "%out%"
set "exit_code=%errorlevel%"
rem Names each icon whose record differs from git's index, as diff lines: -old, +new.  Python, not findstr, which
rem can't read a line over 8,191 characters, as a large icon's record is.
if %exit_code%==0 git --no-pager diff --no-color --no-ext-diff -U0 -- "%out%" | "%python%" -c "import re, sys; [print(sign + name) for sign, name in re.findall(r'^([-+]) +b.*  # (\S+)$', sys.stdin.read(), re.M)]"
pause
exit /b %exit_code%
