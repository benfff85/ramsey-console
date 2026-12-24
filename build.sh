#!/bin/sh
# Build the console: the React app (web/dist), then the Spring Boot jar that serves it (target/ramsey-console-0.1.0.jar).
# Maven is not installed system-wide on the M4; a verified 3.9.11 lives in .tools/ (see README.md).
set -e
cd "$(dirname "$0")"
(cd web && { [ -d node_modules ] || npm ci --no-audit --no-fund; } && npm run build)
MVN=${MVN:-$PWD/.tools/apache-maven-3.9.11/bin/mvn}
rm -rf target/classes/static          # or every earlier web bundle stays in the jar
"$MVN" -q -B -DskipTests package
ls -la target/ramsey-console-0.1.0.jar
