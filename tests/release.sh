#!/usr/bin/env bash
# Exercise the real controller, state file and worker shells with offline services.
set -euo pipefail
cd "$(dirname "$0")/.."
old=release-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-123-1
new=release-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb-124-1
export old new
root=$(mktemp -d)
cleanup() {
    for tag in "$old" "$new"; do
        rm -f -- "$root/$tag/"{rag_deploy.sh,docker-compose.yml,docker-compose.prod.yml}
        rmdir -- "$root/$tag"
    done
    rm -f -- "$root/last-healthy" "$root/last-healthy.next"
    rmdir -- "$root"
}
trap cleanup EXIT
for tag in "$old" "$new"; do
    mkdir "$root/$tag"
    cp rag_deploy.sh docker-compose.yml docker-compose.prod.yml "$root/$tag/"
done

nginx() { [[ "$1" == "-t" ]]; }
curl() {
    if [[ "$*" == *"http://127.0.0.1/api/health" ]]; then
        echo "proxy $IMAGE_TAG" >&2
        if [[ "$scenario" == bad_both || ( "$scenario" == bad_proxy && "$IMAGE_TAG" == "$new" ) ]]; then
            echo '{"status":"degraded"}'
            return 0
        fi
    fi
    echo '{"status":"ok"}'
}
docker() {
    echo "$IMAGE_TAG docker $*" >&2
    [[ "$PWD" == */"$IMAGE_TAG" ]] || return 97
    case "$*" in
        "compose version"|"image inspect ollama/ollama:latest") return 0 ;;
        "image inspect pratik0207/rag-backend:$old") [[ "$scenario" != missing_cache ]] ;;
        "image inspect pratik0207/rag-frontend:$old") return 0 ;;
        "info --format "*) echo / ;;
        "inspect --format "*) echo healthy ;;
        "exec ollama ollama list") printf 'NAME\ngemma2:2b\nnomic-embed-text:latest\n' ;;
        "compose -p rag-agent -f docker-compose.yml -f docker-compose.prod.yml "*)
            case "$*" in
                *" config --quiet") return 0 ;;
                *" config --images")
                    printf '%s\n' "pratik0207/rag-backend:$IMAGE_TAG" "pratik0207/rag-frontend:$IMAGE_TAG" ollama/ollama:latest ;;
                *" pull backend frontend") [[ "$scenario" != failed_pull ]] ;;
                *" up -d --no-build --pull never frontend")
                    [[ "$scenario" != failed_start || "$IMAGE_TAG" != "$new" ]] ;;
                *" up -d --no-build --pull never "*) return 0 ;;
                *" config --services"|*" ps --status running --services")
                    printf 'frontend\nbackend\nollama\n' ;;
                *" ps") return 0 ;;
                *) return 99 ;;
            esac ;;
        *) return 99 ;;
    esac
}
timeout() {
    if [[ "$scenario" == timed_out && "$IMAGE_TAG" == "$new" ]]; then return 124; fi
    command timeout "$@"
}
export -f nginx curl docker timeout

run_case() {
    local tag=$1
    export scenario=$2
    status=0
    output=$(cd "$root/$tag" && IMAGE_TAG="$tag" bash --noprofile --norc -c '
        for stub in docker nginx curl timeout; do
            declare -F "$stub" >/dev/null || exit 98
        done
        source ./rag_deploy.sh --release
    ' 2>&1) || status=$?
    echo "Testing $scenario with $tag"
    [[ "$status" != 98 && "$output" != *" down "* && "$output" != *" build "* ]]
}
trap 'echo "$output" >&2' ERR

run_case "$new" bad_proxy
[[ "$status" != 0 && "$output" == *ROLLBACK_UNAVAILABLE* && ! -e "$root/last-healthy" ]]

run_case "$old" healthy
[[ "$status" == 0 && "$output" == *"proxy $old"* && "$(cat "$root/last-healthy")" == "$old" ]]

run_case "$new" failed_pull
[[ "$status" != 0 && "$output" != *"up -d"* && "$output" != *ROLLBACK_* ]]
[[ "$(cat "$root/last-healthy")" == "$old" ]]

run_case "$new" missing_cache
[[ "$status" != 0 && "$output" == *"Missing cached rollback image"* && "$output" != *"up -d"* ]]
[[ "$(cat "$root/last-healthy")" == "$old" ]]

for failure in failed_start bad_proxy timed_out; do
    run_case "$new" "$failure"
    [[ "$status" != 0 && "$output" == *ROLLBACK_SUCCEEDED* ]]
    [[ "$output" == *"$old docker compose "*"up -d --no-build --pull never frontend"* ]]
    [[ "$output" == *"proxy $old"* && "$(cat "$root/last-healthy")" == "$old" ]]
    [[ "$(grep -c ' pull backend frontend' <<< "$output")" == 1 ]]
done

run_case "$new" bad_both
[[ "$status" != 0 && "$output" == *ROLLBACK_FAILED* && "$output" != *ROLLBACK_SUCCEEDED* ]]
[[ "$(grep -c '^proxy ' <<< "$output")" == 2 && "$(cat "$root/last-healthy")" == "$old" ]]

run_case "$new" healthy
[[ "$status" == 0 && "$(cat "$root/last-healthy")" == "$new" ]]

printf 'invalid-tag\n' > "$root/last-healthy"
run_case "$old" healthy
[[ "$status" != 0 && "$output" == *"Invalid last-healthy"* && "$output" != *"up -d"* ]]
echo "All simulated host deployments passed."
