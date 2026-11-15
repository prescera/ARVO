#!/usr/bin/env bash
# Start ARVO worker VMs (standard, not Spot: Spot n2 capacity in asia-south1 was preempted within minutes).
# Usage:
#   deploy/gcp/launch.sh pilot 50          # reproduce: 1 VM, random sample of 50 IDs
#   deploy/gcp/launch.sh full 8            # reproduce: 8 VMs over all IDs (input/ids.txt)
#   deploy/gcp/launch.sh locate-pilot 20   # locate: 1 VM, 20 random reproduced IDs
#   deploy/gcp/launch.sh locate 4 1        # locate wave 1: 4 VMs over reproduced IDs so far
#   deploy/gcp/launch.sh locate 8 2        # locate wave 2: 8 VMs over IDs reproduced since wave 1
# The locate modes take their IDs from gs://$BUCKET/results/ (status "reproduced") at launch time.
set -euo pipefail
cd "$(dirname "$0")"
source ./config.sh
KIND=${1:?usage: launch.sh pilot|full|locate-pilot|locate <n>}; N=${2:?}

MODE=reproduce
reproduced_ids() {
    gcloud storage cat "gs://$BUCKET/results/*.json" | sed 's/}{/}\n{/g' |
        python3 -c 'import sys,json; [print(r["localId"]) for r in map(json.loads, filter(str.strip, sys.stdin)) if r["status"]=="reproduced"]'
}
case "$KIND" in
    pilot)
        IDS_OBJ=pilot-ids.txt; VMS=1
        gcloud storage cat "gs://$BUCKET/input/ids.txt" | shuf -n "$N" --random-source=<(yes) |
            gcloud storage cp - "gs://$BUCKET/input/$IDS_OBJ" ;;
    full)
        IDS_OBJ=ids.txt; VMS=$N ;;
    locate-pilot)
        MODE=locate; IDS_OBJ=locate-pilot-ids.txt; VMS=1
        reproduced_ids | shuf -n "$N" --random-source=<(yes) | gcloud storage cp - "gs://$BUCKET/input/$IDS_OBJ" ;;
    locate)
        # Optional 3rd arg: wave number. Each wave gets only reproduced IDs not listed in an
        # earlier wave, so later waves never overlap work still running on earlier VMs.
        MODE=locate; WAVE=${3:-1}; IDS_OBJ=locate-ids-w$WAVE.txt; VMS=$N; KIND=locate-w$WAVE
        PREV=$(for f in $(gcloud storage ls "gs://$BUCKET/input/locate-ids-w*.txt" 2>/dev/null | grep -v "w$WAVE.txt"); do gcloud storage cat "$f"; done)
        # STEAL=1: after the new IDs, also take earlier waves' IDs in reverse order, so these VMs
        # work towards the earlier VMs (which go forwards) and the two meet in the middle.
        { reproduced_ids | grep -vxF -f <(echo "$PREV"; echo "__none__") || true
          if [ "${STEAL:-0}" = 1 ]; then echo "$PREV" | grep . | tac || true; fi; } | gcloud storage cp - "gs://$BUCKET/input/$IDS_OBJ"
        echo "wave $WAVE: $(gcloud storage cat "gs://$BUCKET/input/$IDS_OBJ" | wc -l) IDs" ;;
    *) echo "unknown kind $KIND"; exit 1 ;;
esac

for ((i = 0; i < VMS; i++)); do
    NAME="arvo-$KIND-$i"
    gcloud compute instances create "$NAME" --project "$PROJECT_ID" --zone "$ZONE" \
        --machine-type "$MACHINE_TYPE" --provisioning-model STANDARD --maintenance-policy MIGRATE \
        --image-family ubuntu-2404-lts-amd64 --image-project ubuntu-os-cloud \
        --boot-disk-size "${DISK_GB}GB" --boot-disk-type pd-balanced \
        --service-account "$SA_EMAIL" --scopes cloud-platform \
        --metadata-from-file startup-script=worker-startup.sh \
        --metadata "arvo-mode=$MODE,arvo-bucket=$BUCKET,arvo-image-prefix=$AR_HOST/$PROJECT_ID/$AR_REPO/arvo,arvo-ids=$IDS_OBJ,arvo-shard=$i,arvo-shards=$VMS,arvo-jobs=$JOBS_PER_VM,arvo-timeout=$ISSUE_TIMEOUT"
done
echo "Started $VMS VM(s) in mode $MODE over gs://$BUCKET/input/$IDS_OBJ"
echo "Each VM powers itself off when its shard is done (gs://$BUCKET/workers/<host>.$MODE.done)"
