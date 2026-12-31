#!/usr/bin/env bash
# Run on a disposable Linux machine with an idle pair of cores. The admin
# creates the partition. Only the unprivileged account touches the results.
set -euo pipefail
if (( EUID != 0 || $# < 6 )); then
  echo "usage: sudo bash readiness/qualify.sh USER CPU,CPU OUTPUT PYTHON relay|replay|calibration|comparison|window|memory|aggregate|v2 ARGS... or probe relay|replay" >&2
  exit 2
fi
user=$1
cpus=$2
out=$3
python=$4
shift 4
uid=$(id -u "$user")
gid=$(id -g "$user")
[[ $uid != 0 && $cpus =~ ^[0-9]+,[0-9]+$ && $python == /* && $out == /* ]]
home=$(getent passwd "$user" | cut -d: -f6)
as_user=(setpriv --reuid="$uid" --regid="$gid" --init-groups --no-new-privs
         env -i HOME="$home" PATH=/usr/bin:/bin LANG=C.UTF-8 LD_LIBRARY_PATH="$home/native/lib")
host=readiness/qualification_host.py
root=/sys/fs/cgroup
partition=$root/commitment-bench
[[ $(wc -l </proc/swaps) -eq 1 ]]
for controller in cpu cpuset memory; do
  grep -qw "$controller" "$root/cgroup.subtree_control"
done
cores=$("${as_user[@]}" "$python" "$host" "$cpus")
[[ $cores =~ ^[0-9]+(,[0-9]+)+$ ]]
mkdir "$partition"
watcher=
worker=
cleanup() {
  if [[ -n $worker ]]; then
    echo 1 >"$partition/cgroup.kill"
    wait "$worker" || true
  fi
  if [[ -n $watcher ]]; then
    kill "$watcher" 2>/dev/null || true
    wait "$watcher" || true
  fi
  # The analyser can outlive the Python process while cgroup.kill drains.
  for i in {1..100}; do
    if grep -qx 'populated 0' "$partition/cgroup.events"; then break; fi
    sleep 0.1
  done
  rmdir "$partition"
}
trap cleanup EXIT
echo 0 >"$partition/memory.swap.max"
echo "$cores" >"$partition/cpuset.cpus"
echo isolated >"$partition/cpuset.cpus.partition"
[[ $(cat "$partition/cpuset.cpus.partition") == isolated ]]
"${as_user[@]}" mkdir -m 700 "$out"
watch_args=()
if [[ $1 == memory || $1 == aggregate ]]; then
  watch_args+=(--memory)
fi
"${as_user[@]}" "$python" "$host" "$cpus" --watch "$out" "${watch_args[@]}" &
watcher=$!
for i in {1..100}; do
  kill -0 "$watcher"
  if [[ -s $out/monitor.jsonl ]]; then break; fi
  sleep 0.1
done
[[ -s $out/monitor.jsonl ]]
(
  echo "$BASHPID" >"$partition/cgroup.procs"
  if [[ $1 == probe ]]; then
    exec "${as_user[@]}" taskset -c "$cpus" "$python" "$host" "$cpus" --probe "$out" --workload "$2"
  fi
  if [[ $1 == v2 ]]; then
    [[ $# == 5 ]]
    exec "${as_user[@]}" taskset -c "$cpus" "$python" -u readiness/v2_replay.py "$out" "$2" --run "$3" "$4" "$5"
  fi
  if [[ $1 == aggregate ]]; then
    shift
    exec "${as_user[@]}" taskset -c "$cpus" "$python" -u readiness/aggregate_replay.py "$out" --run "$@"
  fi
  if [[ $1 == memory ]]; then
    shift
    exec "${as_user[@]}" taskset -c "$cpus" "$python" -u readiness/replay_memory.py "$out" --run "$@"
  fi
  if [[ $1 == window ]]; then
    shift
    exec "${as_user[@]}" taskset -c "$cpus" "$python" -u readiness/window_trial.py "$out" --run "$@"
  fi
  exec "${as_user[@]}" taskset -c "$cpus" "$python" -u readiness/qualification.py "$out" "$@"
) &
worker=$!
status=0
wait -n -p finished "$worker" "$watcher" || status=$?
if [[ $finished == "$watcher" ]]; then
  watcher=
  echo "Monitor stopped during measurement" >&2
  exit 1
fi
worker=
(( status == 0 )) || exit "$status"
"${as_user[@]}" touch "$out/done"
wait "$watcher"
watcher=
if [[ $1 == probe ]]; then
  "${as_user[@]}" "$python" "$host" "$cpus" --check-probe "$out" --workload "$2"
elif [[ $1 == v2 ]]; then
  "${as_user[@]}" "$python" readiness/v2_replay.py "$out" "$2"
elif [[ $1 == aggregate ]]; then
  "${as_user[@]}" "$python" readiness/aggregate_replay.py "$out" --export
elif [[ $1 == memory ]]; then
  "${as_user[@]}" "$python" readiness/replay_memory.py "$out" --export
elif [[ $1 == window ]]; then
  "${as_user[@]}" "$python" readiness/window_trial.py "$out" --export
else
  "${as_user[@]}" "$python" readiness/qualification.py "$out" report --export
fi
