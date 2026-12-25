#!/bin/sh
# Run a Python script of this plugin with the first interpreter that starts
# and is Python 3.9 or newer. The session's PATH can give an interpreter that
# is older or that does not start, such as that of an active virtual
# environment.
# Usage: sh run_python.sh <script> [arguments...]
# Exit: the exit code of the script, or 1 when no interpreter passes.

MIN_MINOR=9

# The check reads no stdin, so the script gets all of the hook input.
usable() {
    [ -x "$1" ] && "$1" -I -S -c "import sys; sys.exit(sys.version_info < (3, $MIN_MINOR))" </dev/null >/dev/null 2>&1
}

# Each python3 of the PATH in order, and then the folders of RUN_PYTHON_DIRS.
old_ifs=$IFS
IFS=:
for folder in $PATH ${RUN_PYTHON_DIRS-/opt/homebrew/bin:/usr/local/bin:/usr/bin}; do
    IFS=$old_ifs
    if usable "$folder/python3"; then
        exec "$folder/python3" -I "$@"
    fi
done
IFS=$old_ifs

# A venv of an old Python can hide a newer one that has only a versioned name.
for minor in 14 13 12 11 10 9; do
    found=$(command -v "python3.$minor" 2>/dev/null) && usable "$found" && exec "$found" -I "$@"
done

# uv keeps its interpreters outside the PATH.
if command -v uv >/dev/null 2>&1; then
    found=$(uv python find ">=3.$MIN_MINOR" </dev/null 2>/dev/null) && usable "$found" && exec "$found" -I "$@"
fi

echo "${1##*/}: no Python 3.$MIN_MINOR or newer starts. The PATH is $PATH. Install Python 3.$MIN_MINOR or newer, or put it on the PATH." >&2
exit 1
